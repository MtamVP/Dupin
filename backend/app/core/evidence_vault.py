"""Immutable SHA-256 Chain-of-Custody Evidence Vault for Public OSINT Snapshots."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
from pathlib import Path
import re
import sqlite3
from typing import Any, Optional
import uuid
import xml.etree.ElementTree as ET

import httpx

from app.core.document_cache import DocumentCache, canonicalize_url, hash_url
from app.core.live_events import live_event_hub

MAX_VAULT_BYTES = 15 * 1024 * 1024  # 15 MB safety cap
_PUBMED_URL_RE = re.compile(r"pubmed\.ncbi\.nlm\.nih\.gov/(\d{5,12})", re.IGNORECASE)


async def _fetch_pubmed_official_record(
    pmid: str,
    client: Optional[httpx.AsyncClient] = None,
    timeout: float = 15.0,
) -> Optional[tuple[bytes, str, str]]:
    """Fetch official PubMed metadata + abstract via NCBI E-utilities when pubmed web returns HTTP 203 bot interstitial."""
    clean_pmid = str(pmid or "").strip()
    if not clean_pmid.isdigit():
        return None
    esum_url = f"https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi?db=pubmed&id={clean_pmid}&retmode=json"
    efetch_url = f"https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?db=pubmed&id={clean_pmid}&retmode=xml"

    async def _query(c: httpx.AsyncClient) -> Optional[tuple[bytes, str, str]]:
        r_sum = await c.get(esum_url)
        if r_sum.status_code != 200:
            return None
        doc = (r_sum.json().get("result") or {}).get(clean_pmid)
        if not isinstance(doc, dict) or not doc.get("title"):
            return None
        title = str(doc.get("title") or "").strip()
        journal = str(doc.get("fulljournalname") or doc.get("source") or "").strip()
        pubdate = str(doc.get("pubdate") or "").strip()
        authors = ", ".join(str(a.get("name") or "") for a in (doc.get("authors") or []) if a.get("name"))
        doi = ""
        for aid in doc.get("articleids") or []:
            if aid.get("idtype") == "doi":
                doi = str(aid.get("value") or "")
                break

        abstract_parts: list[str] = []
        try:
            r_xml = await c.get(efetch_url)
            if r_xml.status_code == 200 and r_xml.text.strip().startswith("<"):
                root = ET.fromstring(r_xml.text)
                for ab in root.findall(".//AbstractText"):
                    lbl = ab.attrib.get("Label", "").strip()
                    txt = "".join(ab.itertext()).strip()
                    if txt:
                        abstract_parts.append(f"{lbl}: {txt}" if lbl else txt)
        except Exception:
            pass

        lines = [
            f"PMID: {clean_pmid}",
            f"Title: {title}",
            f"Authors: {authors}" if authors else "",
            f"Journal: {journal} ({pubdate})" if journal or pubdate else "",
            f"DOI: {doi}" if doi else "",
            f"Official URL: https://pubmed.ncbi.nlm.nih.gov/{clean_pmid}/",
            f"Verified Source: NCBI E-utilities ({esum_url})",
            "",
            "Abstract:",
            "\n".join(abstract_parts) if abstract_parts else "(No abstract returned)",
        ]
        body = "\n".join(ln for ln in lines if ln is not None).strip() + "\n"
        return body.encode("utf-8"), "text/plain; charset=utf-8", title

    try:
        if client is not None:
            return await _query(client)
        async with httpx.AsyncClient(timeout=timeout) as temp_client:
            return await _query(temp_client)
    except Exception:
        return None

_MIME_TO_EXT: dict[str, str] = {
    "text/html": ".html",
    "application/xhtml+xml": ".html",
    "application/pdf": ".pdf",
    "text/plain": ".txt",
    "application/json": ".json",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": ".xlsx",
}


def _infer_ext(mime_type: str, source_url: str, raw_bytes: bytes) -> str:
    clean_mime = (mime_type or "").split(";", 1)[0].strip().lower()
    if clean_mime in _MIME_TO_EXT:
        return _MIME_TO_EXT[clean_mime]
    path_low = (source_url or "").split("?", 1)[0].lower()
    if raw_bytes[:4] == b"%PDF" or path_low.endswith(".pdf"):
        return ".pdf"
    if path_low.endswith(".xlsx") or raw_bytes[:2] == b"PK":
        return ".xlsx"
    if path_low.endswith(".json"):
        return ".json"
    if "html" in clean_mime or b"<html" in raw_bytes[:512].lower():
        return ".html"
    return ".txt" if "text" in clean_mime else ".bin"


def _infer_mime_from_ext(ext: str, fallback: str = "application/octet-stream") -> str:
    rev = {
        ".html": "text/html; charset=utf-8",
        ".pdf": "application/pdf",
        ".txt": "text/plain; charset=utf-8",
        ".json": "application/json",
        ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    }
    return rev.get(ext.lower(), fallback or "application/octet-stream")


class EvidenceVault:
    """Content-addressed local snapshot vault ensuring offline proof persistence."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.vault_dir = self.db_path.parent / "evidence_vault"
        self.vault_dir.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=20.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA busy_timeout=10000;")
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS evidence_snapshots (
                    id TEXT PRIMARY KEY,
                    workspace_id TEXT NOT NULL,
                    url_hash TEXT NOT NULL,
                    source_url TEXT NOT NULL,
                    content_sha256 TEXT NOT NULL,
                    mime_type TEXT NOT NULL,
                    title TEXT NOT NULL DEFAULT '',
                    filename TEXT NOT NULL,
                    size_bytes INTEGER NOT NULL DEFAULT 0,
                    captured_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_evidence_ws_url
                ON evidence_snapshots (workspace_id, url_hash);
                """
            )

    def _format_row(self, row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
        d = dict(row)
        csha = str(d.get("content_sha256") or "")
        d["sha256_short"] = csha[:12]
        d["view_url"] = f"/api/evidence/file/{d['id']}"
        d["canonical_url"] = canonicalize_url(d.get("source_url") or "")
        return d

    def archive_bytes(
        self,
        workspace_id: str,
        source_url: str,
        raw_bytes: bytes,
        *,
        mime_type: str = "text/html",
        title: str = "",
    ) -> dict[str, Any]:
        """Store raw evidence bytes with SHA-256 deduplication and emit live SSE event."""
        clean_ws = str(workspace_id or "").strip()
        clean_url = str(source_url or "").strip()
        if not clean_ws or not clean_url:
            raise ValueError("workspace_id and source_url are required")
        if len(raw_bytes) > MAX_VAULT_BYTES:
            raise ValueError("Evidence payload exceeds 15 MB vault limit")

        u_hash = hash_url(clean_url)
        c_sha = hashlib.sha256(raw_bytes).hexdigest()
        ext = _infer_ext(mime_type, clean_url, raw_bytes)
        clean_mime = _infer_mime_from_ext(ext, mime_type)
        fname = f"{c_sha}{ext}"
        target_path = (self.vault_dir / fname).resolve()
        if target_path.parent != self.vault_dir.resolve():
            raise ValueError("Invalid vault target path")
        if not target_path.exists():
            target_path.write_bytes(raw_bytes)

        with self._connect() as conn:
            existing = conn.execute(
                """
                SELECT * FROM evidence_snapshots
                WHERE workspace_id = ? AND url_hash = ? AND content_sha256 = ?
                LIMIT 1
                """,
                (clean_ws, u_hash, c_sha),
            ).fetchone()
            if existing:
                out = self._format_row(existing)
                out["deduplicated"] = True
                return out

            snap_id = uuid.uuid4().hex[:16]
            now_iso = datetime.now(timezone.utc).isoformat()
            conn.execute(
                """
                INSERT INTO evidence_snapshots (
                    id, workspace_id, url_hash, source_url, content_sha256,
                    mime_type, title, filename, size_bytes, captured_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    snap_id,
                    clean_ws,
                    u_hash,
                    clean_url,
                    c_sha,
                    clean_mime,
                    str(title or "")[:240],
                    fname,
                    len(raw_bytes),
                    now_iso,
                ),
            )
            row = conn.execute(
                "SELECT * FROM evidence_snapshots WHERE id = ?",
                (snap_id,),
            ).fetchone()

        assert row is not None
        out = self._format_row(row)
        out["deduplicated"] = False
        live_event_hub.publish(
            "evidence_archived",
            {
                "snapshot_id": out["id"],
                "source_url": clean_url,
                "sha256_short": out["sha256_short"],
                "size_bytes": out["size_bytes"],
            },
            workspace_id=clean_ws,
        )
        return out

    async def archive_url(
        self,
        workspace_id: str,
        url: str,
        *,
        title: str = "",
        client: Optional[httpx.AsyncClient] = None,
        timeout: float = 20.0,
    ) -> dict[str, Any]:
        """Download a public URL (with legacy SSL & DocumentCache fallback) and archive SHA-256 snapshot."""
        from app.connectors.document_reader import _make_legacy_ssl_context

        clean_url = str(url or "").strip()
        if not clean_url.startswith(("http://", "https://")):
            return {"ok": False, "url": clean_url, "error": "Unsupported URL scheme"}

        headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Dupin-EvidenceVault/1.0"}

        async def _get(c: httpx.AsyncClient) -> httpx.Response:
            return await c.get(clean_url, headers=headers, follow_redirects=True)

        resp: Optional[httpx.Response] = None
        fetch_err = ""
        try:
            if client is not None:
                resp = await _get(client)
            else:
                try:
                    async with httpx.AsyncClient(timeout=timeout, verify=False) as temp_client:
                        resp = await _get(temp_client)
                except Exception as ssl_exc:
                    if "dh_key_too_small" in str(ssl_exc).lower() or "ssl" in str(ssl_exc).lower():
                        async with httpx.AsyncClient(timeout=timeout, verify=_make_legacy_ssl_context()) as leg_client:
                            resp = await _get(leg_client)
                    else:
                        raise
        except Exception as exc:
            fetch_err = str(exc)[:160]

        if resp is not None and resp.status_code == 200 and resp.content:
            raw = resp.content[:MAX_VAULT_BYTES]
            ctype = resp.headers.get("content-type", "text/html")
            snap = self.archive_bytes(
                workspace_id,
                clean_url,
                raw,
                mime_type=ctype,
                title=title or clean_url,
            )
            return {"ok": True, "source": "live_fetch", "snapshot": snap}

        # Fallback 1: Official NCBI E-utilities API when pubmed.ncbi.nlm.nih.gov serves HTTP 203 anti-bot interstitial
        pm_m = _PUBMED_URL_RE.search(clean_url)
        if pm_m:
            pm_rec = await _fetch_pubmed_official_record(pm_m.group(1), client=client, timeout=min(timeout, 15.0))
            if pm_rec is not None:
                pm_bytes, pm_mime, pm_title = pm_rec
                snap = self.archive_bytes(
                    workspace_id,
                    clean_url,
                    pm_bytes,
                    mime_type=pm_mime,
                    title=title or pm_title or f"PubMed PMID {pm_m.group(1)}",
                )
                return {"ok": True, "source": "ncbi_eutilities_official", "snapshot": snap}

        # Fallback 2: archive cached extracted text from DocumentCache if origin is unreachable/HTTP error
        cached = DocumentCache(self.db_path).get_by_url(clean_url, allow_stale=True)
        if cached and cached.get("extracted_text"):
            snap = self.archive_bytes(
                workspace_id,
                clean_url,
                str(cached["extracted_text"]).encode("utf-8"),
                mime_type="text/plain; charset=utf-8",
                title=title or f"[Cached] {clean_url}",
            )
            return {"ok": True, "source": "document_cache_fallback", "snapshot": snap}

        status_msg = f"HTTP {resp.status_code}" if resp is not None else (fetch_err or "Fetch failed")
        return {"ok": False, "url": clean_url, "error": status_msg}

    def list_snapshots(self, workspace_id: str, limit: int = 100) -> list[dict[str, Any]]:
        safe_lim = max(1, min(int(limit or 100), 300))
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM evidence_snapshots
                WHERE workspace_id = ?
                ORDER BY captured_at DESC
                LIMIT ?
                """,
                (workspace_id, safe_lim),
            ).fetchall()
        return [self._format_row(r) for r in rows]

    def get_snapshot(self, snapshot_id: str) -> Optional[dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM evidence_snapshots WHERE id = ?",
                (snapshot_id,),
            ).fetchone()
        return self._format_row(row) if row else None

    def resolve_snapshot_file(self, snapshot_id: str) -> Optional[tuple[Path, str, str]]:
        """Return `(safe_file_path, mime_type, download_filename)` if snapshot exists inside vault_dir."""
        snap = self.get_snapshot(snapshot_id)
        if not snap:
            return None
        fname = Path(str(snap.get("filename") or "")).name
        if not fname:
            return None
        vault_root = self.vault_dir.resolve()
        target = (vault_root / fname).resolve()
        if target.parent != vault_root or not target.is_file():
            return None
        return target, str(snap.get("mime_type") or "application/octet-stream"), fname
