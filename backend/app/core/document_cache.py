"""Persistent 2-Table Content-Addressable Document & OCR Cache (Dupin v3 — Phase 1).

Architecture (per DUPIN_MASTER_PLAN.md):
- Table 1: `document_url_cache` (PK: `url_hash` = SHA-256 of canonical URL)
  Checked BEFORE any outbound HTTP request to skip redundant fetches and enable
  stale fallback when origin portals return HTTP 503 / 403 / timeout.
- Table 2: `content_parse_cache` (PK: `content_sha256` = SHA-256 of raw file/image bytes)
  Deduplicates expensive PDF / XLSX / Vision OCR parsing when multiple URLs serve the
  exact same binary content, and stores `column_headers` so Local Evidence Snapshot
  excerpts always pin table headers above deep row slices.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from pathlib import Path
from typing import Any, Optional
from urllib.parse import unquote

from app.core.normalizer import normalize_text

DEFAULT_STATIC_TTL_SECONDS = 30 * 24 * 3600  # 30 days for PDFs, XLSX, class-roster images
DEFAULT_DYNAMIC_TTL_SECONDS = 7 * 24 * 3600  # 7 days for HTML portal pages
MAX_STORED_TEXT_CHARS = 1_500_000


def canonicalize_url(url: str) -> str:
    return unquote((url or "").strip()).rstrip("/").lower()


def hash_url(url: str) -> str:
    return hashlib.sha256(canonicalize_url(url).encode("utf-8")).hexdigest()


def hash_bytes(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def detect_column_headers_from_lines(lines: list[str]) -> list[str]:
    """Detect the most plausible table header row from extracted document lines."""
    header_markers = (
        "stt",
        "họ",
        "tên",
        "ngày sinh",
        "mssv",
        "mã sv",
        "mã số",
        "lớp",
        "giới tính",
        "dân tộc",
        "nơi sinh",
        "ngành",
        "trường",
        "email",
        "name",
        "student id",
        "dob",
        "class",
    )
    for ln in lines[:25]:
        clean = ln.strip()
        if not clean or len(clean) > 220:
            continue
        low = clean.lower()
        hits = sum(1 for m in header_markers if m in low)
        if hits >= 2:
            if "|" in clean:
                cols = [c.strip() for c in clean.split("|") if c.strip()]
            elif "\t" in clean:
                cols = [c.strip() for c in clean.split("\t") if c.strip()]
            else:
                cols = [clean]
            if cols:
                return cols[:16]
    return []


def build_evidence_snapshot(
    extracted_text: str,
    query_terms: list[str],
    column_headers: Optional[list[str]] = None,
    window: int = 10,
) -> dict[str, Any]:
    """Build a ±window line local evidence snapshot around the best matching line, pinning column_headers."""
    lines = [ln.rstrip() for ln in (extracted_text or "").splitlines() if ln.strip()]
    headers = list(column_headers or []) or detect_column_headers_from_lines(lines)
    if not lines:
        return {
            "column_headers": headers,
            "matched_line_index": None,
            "matched_term": "",
            "total_lines": 0,
            "window_start": 0,
            "window_end": 0,
            "lines": [],
        }

    clean_terms = [t.strip() for t in query_terms if t and len(t.strip()) >= 2]
    clean_terms.sort(key=len, reverse=True)

    best_idx: Optional[int] = None
    best_term = ""
    for term in clean_terms:
        nt = normalize_text(term)
        tl = term.lower()
        for idx, ln in enumerate(lines):
            if (tl and tl in ln.lower()) or (nt and nt in normalize_text(ln)):
                best_idx = idx
                best_term = term
                break
        if best_idx is not None:
            break

    if best_idx is None:
        start_i = 0
        end_i = min(len(lines), max(1, window * 2))
    else:
        start_i = max(0, best_idx - window)
        end_i = min(len(lines), best_idx + window + 1)

    return {
        "column_headers": headers,
        "matched_line_index": best_idx,
        "matched_term": best_term,
        "total_lines": len(lines),
        "window_start": start_i + 1,
        "window_end": end_i,
        "lines": [
            {
                "line_number": i + 1,
                "text": lines[i][:500],
                "is_match": i == best_idx,
            }
            for i in range(start_i, end_i)
        ],
    }


class DocumentCache:
    """SQLite-backed 2-table persistent document & OCR cache shared across workspaces."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=15.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA busy_timeout=10000;")
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS content_parse_cache (
                    content_sha256 TEXT PRIMARY KEY,
                    doc_type TEXT NOT NULL,
                    extracted_text TEXT NOT NULL,
                    metadata_json TEXT NOT NULL DEFAULT '{}',
                    created_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS document_url_cache (
                    url_hash TEXT PRIMARY KEY,
                    url TEXT NOT NULL,
                    content_sha256 TEXT NOT NULL,
                    etag TEXT NOT NULL DEFAULT '',
                    http_status INTEGER NOT NULL DEFAULT 200,
                    created_at REAL NOT NULL,
                    expires_at REAL NOT NULL,
                    FOREIGN KEY (content_sha256) REFERENCES content_parse_cache(content_sha256)
                );

                CREATE INDEX IF NOT EXISTS idx_doc_url_content_sha
                    ON document_url_cache(content_sha256);

                CREATE VIRTUAL TABLE IF NOT EXISTS content_parse_fts USING fts5(
                    content_sha256 UNINDEXED,
                    doc_type UNINDEXED,
                    header_hint,
                    extracted_text
                );
                """
            )
            # One-time backfill for historical cached documents missing from FTS5 index
            missing = conn.execute(
                """
                SELECT content_sha256, doc_type, extracted_text, metadata_json
                FROM content_parse_cache
                WHERE content_sha256 NOT IN (SELECT content_sha256 FROM content_parse_fts)
                """
            ).fetchall()
            for row in missing:
                try:
                    hint = str(json.loads(row["metadata_json"] or "{}").get("header_hint") or "")
                except Exception:
                    hint = ""
                conn.execute(
                    "INSERT INTO content_parse_fts (content_sha256, doc_type, header_hint, extracted_text) VALUES (?, ?, ?, ?)",
                    (row["content_sha256"], row["doc_type"], hint, row["extracted_text"]),
                )

    def get_by_url(self, url: str, *, allow_stale: bool = False) -> Optional[dict[str, Any]]:
        """Look up parsed document by canonical URL hash BEFORE making any network request."""
        uh = hash_url(url)
        now = time.time()
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT u.url_hash, u.url, u.content_sha256, u.etag, u.http_status,
                       u.created_at AS url_created_at, u.expires_at,
                       c.doc_type, c.extracted_text, c.metadata_json,
                       c.created_at AS content_created_at
                FROM document_url_cache u
                JOIN content_parse_cache c ON u.content_sha256 = c.content_sha256
                WHERE u.url_hash = ?
                """,
                (uh,),
            ).fetchone()
        if not row:
            return None
        is_stale = float(row["expires_at"]) < now
        if is_stale and not allow_stale:
            return None
        try:
            meta = json.loads(row["metadata_json"] or "{}")
        except Exception:
            meta = {}
        return {
            "url_hash": row["url_hash"],
            "url": row["url"],
            "content_sha256": row["content_sha256"],
            "etag": row["etag"] or "",
            "http_status": int(row["http_status"]),
            "doc_type": row["doc_type"],
            "extracted_text": row["extracted_text"],
            "metadata": meta,
            "is_stale": is_stale,
            "created_at": float(row["url_created_at"]),
            "expires_at": float(row["expires_at"]),
        }

    def get_by_content_hash(self, content_sha256: str) -> Optional[dict[str, Any]]:
        """Look up already-parsed text/OCR by raw content SHA-256 (cross-URL deduplication)."""
        if not content_sha256:
            return None
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT content_sha256, doc_type, extracted_text, metadata_json, created_at
                FROM content_parse_cache
                WHERE content_sha256 = ?
                """,
                (content_sha256,),
            ).fetchone()
        if not row:
            return None
        try:
            meta = json.loads(row["metadata_json"] or "{}")
        except Exception:
            meta = {}
        return {
            "content_sha256": row["content_sha256"],
            "doc_type": row["doc_type"],
            "extracted_text": row["extracted_text"],
            "metadata": meta,
            "created_at": float(row["created_at"]),
        }

    def put(
        self,
        *,
        url: str,
        content_sha256: str,
        doc_type: str,
        extracted_text: str,
        metadata: Optional[dict[str, Any]] = None,
        etag: str = "",
        http_status: int = 200,
        ttl_seconds: Optional[int] = None,
    ) -> None:
        """Persist successful parse/OCR output into both tables. Never call on 429/timeout/error."""
        clean_text = (extracted_text or "").strip()
        if not url or not content_sha256 or not clean_text or http_status != 200:
            return
        if len(clean_text) > MAX_STORED_TEXT_CHARS:
            clean_text = clean_text[:MAX_STORED_TEXT_CHARS]

        now = time.time()
        if ttl_seconds is None:
            ttl_seconds = (
                DEFAULT_DYNAMIC_TTL_SECONDS if doc_type == "html_table" else DEFAULT_STATIC_TTL_SECONDS
            )
        meta_obj = dict(metadata or {})
        if "column_headers" not in meta_obj:
            meta_obj["column_headers"] = detect_column_headers_from_lines(clean_text.splitlines())

        uh = hash_url(url)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO content_parse_cache (content_sha256, doc_type, extracted_text, metadata_json, created_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(content_sha256) DO UPDATE SET
                    doc_type = excluded.doc_type,
                    extracted_text = excluded.extracted_text,
                    metadata_json = excluded.metadata_json,
                    created_at = excluded.created_at
                """,
                (
                    content_sha256,
                    doc_type,
                    clean_text,
                    json.dumps(meta_obj, ensure_ascii=False),
                    now,
                ),
            )
            conn.execute("DELETE FROM content_parse_fts WHERE content_sha256 = ?", (content_sha256,))
            conn.execute(
                "INSERT INTO content_parse_fts (content_sha256, doc_type, header_hint, extracted_text) VALUES (?, ?, ?, ?)",
                (content_sha256, doc_type, str(meta_obj.get("header_hint") or ""), clean_text),
            )
            conn.execute(
                """
                INSERT INTO document_url_cache (url_hash, url, content_sha256, etag, http_status, created_at, expires_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(url_hash) DO UPDATE SET
                    url = excluded.url,
                    content_sha256 = excluded.content_sha256,
                    etag = excluded.etag,
                    http_status = excluded.http_status,
                    created_at = excluded.created_at,
                    expires_at = excluded.expires_at
                """,
                (uh, url.strip(), content_sha256, etag or "", int(http_status), now, now + ttl_seconds),
            )

    def link_url_to_existing_content(
        self,
        *,
        url: str,
        content_sha256: str,
        doc_type: str = "pdf",
        etag: str = "",
        http_status: int = 200,
        ttl_seconds: Optional[int] = None,
    ) -> None:
        """Link a new URL to an already-cached content_sha256 without re-parsing."""
        now = time.time()
        if ttl_seconds is None:
            ttl_seconds = (
                DEFAULT_DYNAMIC_TTL_SECONDS if doc_type == "html_table" else DEFAULT_STATIC_TTL_SECONDS
            )
        uh = hash_url(url)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO document_url_cache (url_hash, url, content_sha256, etag, http_status, created_at, expires_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(url_hash) DO UPDATE SET
                    url = excluded.url,
                    content_sha256 = excluded.content_sha256,
                    etag = excluded.etag,
                    http_status = excluded.http_status,
                    created_at = excluded.created_at,
                    expires_at = excluded.expires_at
                """,
                (uh, url.strip(), content_sha256, etag or "", int(http_status), now, now + ttl_seconds),
            )

    def get_best_snapshot_entry(self, url: str, query_terms: list[str]) -> Optional[dict[str, Any]]:
        """Return the best cached entry for Local Evidence Snapshot (falling back to child vision_ocr rows for portal pages)."""
        entry = self.get_by_url(url, allow_stale=True)
        clean_terms = [t.strip() for t in query_terms if t and len(t.strip()) >= 2]

        def _has_term_hit(text: str) -> bool:
            if not clean_terms or not text:
                return False
            low = text.lower()
            norm = normalize_text(text)
            return any((t.lower() in low) or (normalize_text(t) in norm) for t in clean_terms)

        if entry is not None and (entry["doc_type"] != "html_table" or _has_term_hit(entry["extracted_text"])):
            return entry

        # If this URL is a portal HTML page whose roster lives in cached class-roster OCR images, surface the matching OCR table!
        canon_parent = canonicalize_url(url)
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT u.url_hash, u.url, u.content_sha256, u.etag, u.http_status,
                       u.created_at AS url_created_at, u.expires_at,
                       c.doc_type, c.extracted_text, c.metadata_json
                FROM document_url_cache u
                JOIN content_parse_cache c ON u.content_sha256 = c.content_sha256
                WHERE c.doc_type = 'vision_ocr'
                """
            ).fetchall()
        for r in rows:
            try:
                meta = json.loads(r["metadata_json"] or "{}")
            except Exception:
                meta = {}
            if canonicalize_url(str(meta.get("parent_portal_url") or "")) != canon_parent:
                continue
            if _has_term_hit(r["extracted_text"]):
                return {
                    "url_hash": r["url_hash"],
                    "url": r["url"],
                    "content_sha256": r["content_sha256"],
                    "etag": r["etag"] or "",
                    "http_status": int(r["http_status"]),
                    "doc_type": r["doc_type"],
                    "extracted_text": r["extracted_text"],
                    "metadata": meta,
                    "is_stale": float(r["expires_at"]) < time.time(),
                    "created_at": float(r["url_created_at"]),
                    "expires_at": float(r["expires_at"]),
                }
        return entry

    def stats(self) -> dict[str, Any]:
        with self._connect() as conn:
            url_cnt = conn.execute("SELECT COUNT(*) FROM document_url_cache").fetchone()[0]
            content_cnt = conn.execute("SELECT COUNT(*) FROM content_parse_cache").fetchone()[0]
            by_type_rows = conn.execute(
                "SELECT doc_type, COUNT(*) AS cnt FROM content_parse_cache GROUP BY doc_type"
            ).fetchall()
            total_chars = conn.execute(
                "SELECT COALESCE(SUM(LENGTH(extracted_text)), 0) FROM content_parse_cache"
            ).fetchone()[0]
        return {
            "url_entries": int(url_cnt),
            "unique_contents": int(content_cnt),
            "by_doc_type": {r["doc_type"]: int(r["cnt"]) for r in by_type_rows},
            "total_cached_chars": int(total_chars),
        }

    def clear(self, doc_type: Optional[str] = None) -> dict[str, int]:
        with self._connect() as conn:
            if doc_type:
                shas = [
                    r[0]
                    for r in conn.execute(
                        "SELECT content_sha256 FROM content_parse_cache WHERE doc_type = ?",
                        (doc_type,),
                    ).fetchall()
                ]
                deleted_urls = 0
                if shas:
                    placeholders = ",".join("?" for _ in shas)
                    deleted_urls = conn.execute(
                        f"DELETE FROM document_url_cache WHERE content_sha256 IN ({placeholders})",
                        shas,
                    ).rowcount
                deleted_contents = conn.execute(
                    "DELETE FROM content_parse_cache WHERE doc_type = ?", (doc_type,)
                ).rowcount
                conn.execute("DELETE FROM content_parse_fts WHERE doc_type = ?", (doc_type,))
            else:
                deleted_urls = conn.execute("DELETE FROM document_url_cache").rowcount
                deleted_contents = conn.execute("DELETE FROM content_parse_cache").rowcount
                conn.execute("DELETE FROM content_parse_fts")
        return {
            "deleted_urls": int(deleted_urls or 0),
            "deleted_contents": int(deleted_contents or 0),
        }

    def search_hybrid(
        self,
        query: str,
        *,
        limit: int = 12,
        exact_word: bool = False,
    ) -> list[dict[str, Any]]:
        """Hybrid search (FTS5 bm25 + accent-normalized scan) across all cached PDF/XLSX/OCR documents."""
        import re as _re
        from app.connectors.document_reader import extract_matching_excerpts_from_text

        clean_q = (query or "").strip()
        if len(clean_q) < 2:
            return []
        safe_lim = max(1, min(int(limit or 12), 40))

        raw_words = [w for w in _re.split(r"[^\wÀ-Ỹà-ỹ]+", clean_q) if len(w) >= 2]
        if not raw_words:
            raw_words = [clean_q]
        norm_words = [normalize_text(w) for w in raw_words if normalize_text(w)]
        fts_tokens = [w.replace('"', "") for w in raw_words[:8] if w.replace('"', "")]
        fts_expr = " OR ".join(f'"{t}"' for t in fts_tokens)

        candidates: dict[str, dict[str, Any]] = {}
        with self._connect() as conn:
            if fts_expr:
                try:
                    fts_rows = conn.execute(
                        """
                        SELECT f.content_sha256, f.doc_type, f.header_hint, c.extracted_text,
                               bm25(content_parse_fts) AS rank_score,
                               (SELECT u.url FROM document_url_cache u WHERE u.content_sha256 = f.content_sha256 ORDER BY u.created_at DESC LIMIT 1) AS source_url
                        FROM content_parse_fts f
                        JOIN content_parse_cache c ON f.content_sha256 = c.content_sha256
                        WHERE content_parse_fts MATCH ?
                        ORDER BY rank_score ASC
                        LIMIT ?
                        """,
                        (fts_expr, safe_lim * 2),
                    ).fetchall()
                    for r in fts_rows:
                        csha = str(r["content_sha256"])
                        candidates[csha] = {
                            "content_sha256": csha,
                            "doc_type": r["doc_type"],
                            "header_hint": r["header_hint"] or "",
                            "extracted_text": r["extracted_text"],
                            "source_url": r["source_url"] or "",
                            "bm25": round(abs(float(r["rank_score"] or 0.0)), 4),
                        }
                except sqlite3.OperationalError:
                    pass

            # Accent-insensitive supplement so unaccented Vietnamese queries still hit accented OCR text
            if len(candidates) < safe_lim and norm_words:
                all_rows = conn.execute(
                    """
                    SELECT c.content_sha256, c.doc_type, c.extracted_text, c.metadata_json,
                           (SELECT u.url FROM document_url_cache u WHERE u.content_sha256 = c.content_sha256 ORDER BY u.created_at DESC LIMIT 1) AS source_url
                    FROM content_parse_cache c
                    ORDER BY c.created_at DESC
                    LIMIT 250
                    """
                ).fetchall()
                for r in all_rows:
                    csha = str(r["content_sha256"])
                    if csha in candidates:
                        continue
                    txt = str(r["extracted_text"] or "")
                    norm_txt = normalize_text(txt[:250_000])
                    if all(nw in norm_txt for nw in norm_words) or (len(norm_words) > 1 and any(nw in norm_txt for nw in norm_words)):
                        try:
                            hint = str(json.loads(r["metadata_json"] or "{}").get("header_hint") or "")
                        except Exception:
                            hint = ""
                        candidates[csha] = {
                            "content_sha256": csha,
                            "doc_type": r["doc_type"],
                            "header_hint": hint,
                            "extracted_text": txt,
                            "source_url": r["source_url"] or "",
                            "bm25": 0.5,
                        }

        search_terms = [clean_q] + [w for w in raw_words if w.lower() != clean_q.lower()]
        hits: list[dict[str, Any]] = []
        for item in candidates.values():
            excerpts = extract_matching_excerpts_from_text(
                item["extracted_text"],
                search_terms,
                max_excerpts=3,
                exact_word=exact_word,
            )
            if not excerpts:
                continue
            top = excerpts[0]
            norm_line = normalize_text(top["line"])
            term_coverage = sum(1 for nw in norm_words if nw in norm_line)
            score = round(term_coverage * 2.0 + len(excerpts) * 0.5 + min(3.0, item["bm25"] * 0.15), 3)
            hits.append(
                {
                    "content_sha256": item["content_sha256"],
                    "sha256_short": item["content_sha256"][:12],
                    "doc_type": item["doc_type"],
                    "source_url": item["source_url"],
                    "header_hint": item["header_hint"],
                    "score": score,
                    "matched_terms": top["matched_terms"],
                    "page": top.get("page", 1),
                    "excerpt": top["line"],
                    "context": top["context"],
                    "match_count_in_doc": len(excerpts),
                }
            )
        hits.sort(key=lambda h: float(h["score"]), reverse=True)
        return hits[:safe_lim]
