"""Source URL Authority Classification, Live Health Auditing & Junk-Link Pruning."""

from __future__ import annotations

import asyncio
import json
import re
from typing import Any, Optional
from urllib.parse import urlparse

import httpx

from app.core.evidence_vault import EvidenceVault
from app.core.graph_store import GraphStore

_OFFICIAL_DOMAINS = (
    "chinhphu.vn",
    "quochoi.vn",
    "moh.gov.vn",
    "dav.gov.vn",
    "ssc.gov.vn",
    "vista.gov.vn",
    "vienkiemnghiem.gov.vn",
    "nifm.org.vn",
    "medinet.gov.vn",
    "nih.gov",
    "ncbi.nlm.nih.gov",
    "orcid.org",
    "openalex.org",
    "doi.org",
    "who.int",
    "worldbank.org",
    "courtlistener.com",
    "sec.gov",
)

_PRESS_ACADEMIC_DOMAINS = (
    "tuoitre.vn",
    "vnexpress.net",
    "thanhnien.vn",
    "nhandan.vn",
    "dantri.com.vn",
    "vietnamnet.vn",
    "vnanet.vn",
    "sggp.org.vn",
    "danviet.vn",
    "nld.com.vn",
    "tienphong.vn",
    "vietstock.vn",
    "cafef.vn",
    "tinnhanhchungkhoan.vn",
    "ovid.com",
    "scholar.google.com",
    "medpharmres.com",
    "jprdi.vn",
    "tapchikiemnghiem.vn",
    "tapchiyhoctphcm.vn",
    "duocdienvietnam.com",
    "vietnamhoinhap.vn",
    "springer.com",
    "sciencedirect.com",
    "nature.com",
    "ieee.org",
)

_AGGREGATOR_NOISY_DOMAINS = (
    "masothue.com",
    "hosocongty.vn",
    "tratencongty.com",
    "dauthau.asia",
    "scribd.com",
    "studocu.vn",
    "studocu.com",
    "pdfcoffee.com",
    "123docz.net",
    "tailieu.vn",
    "facebook.com",
    "fb.com",
    "linkedin.com",
    "tiktok.com",
    "pinterest.com",
    "instagram.com",
    "threads.net",
)

_SOFT_404_RE = re.compile(
    r"(404\s*(not\s*found|error|page)|không\s*tìm\s*thấy\s*trang|trang\s*không\s*tồn\s*tại|domain\s*for\s*sale|buy\s*this\s*domain|parked\s*free)",
    re.I,
)
_BOT_WALL_RE = re.compile(
    r"(checking\s+your\s+browser|just\s+a\s+moment|attention\s+required|cloudflare|verify\s+you\s+are\s+human|log\s*in\s*or\s*sign\s*up)",
    re.I,
)


def _normalize_url_key(url: str) -> str:
    return str(url or "").strip().split("#", 1)[0].rstrip("/").lower()


def _host_matches(host: str, domain: str) -> bool:
    return host == domain or host.endswith(f".{domain}")


def classify_source_url(url: str) -> dict[str, Any]:
    """Classify a source URL into authority tier and rank (1=official, 5=junk)."""
    raw = str(url or "").strip()
    if not raw or not raw.lower().startswith(("http://", "https://")):
        return {
            "tier": "junk",
            "tier_rank": 5,
            "hostname": "",
            "reason": "Non-HTTP or internal scheme",
        }
    try:
        parsed = urlparse(raw)
        host = (parsed.hostname or "").lower().lstrip("www.")
        full_lower = raw.lower()
    except Exception:
        return {"tier": "junk", "tier_rank": 5, "hostname": "", "reason": "Malformed URL"}

    if not host or host in ("localhost", "127.0.0.1", "0.0.0.0"):
        return {"tier": "junk", "tier_rank": 5, "hostname": host, "reason": "Local/empty host"}

    # Redirect wrappers & cache stubs
    if (
        (_host_matches(host, "google.com") and parsed.path in ("/goto", "/url"))
        or (_host_matches(host, "bing.com") and parsed.path.startswith("/ck/"))
        or _host_matches(host, "webcache.googleusercontent.com")
        or "r.search.yahoo.com" in full_lower
    ):
        return {
            "tier": "junk",
            "tier_rank": 5,
            "hostname": host,
            "reason": "Search redirect/cache wrapper",
        }

    if (
        host.endswith(".gov.vn")
        or host.endswith(".edu.vn")
        or host.endswith(".gov")
        or host.endswith(".edu")
        or host.endswith(".ac.uk")
        or any(_host_matches(host, d) for d in _OFFICIAL_DOMAINS)
    ):
        return {
            "tier": "official",
            "tier_rank": 1,
            "hostname": host,
            "reason": "Government, university, or official registry",
        }

    if any(_host_matches(host, d) for d in _PRESS_ACADEMIC_DOMAINS):
        return {
            "tier": "press",
            "tier_rank": 2,
            "hostname": host,
            "reason": "Mainstream press or peer-reviewed journal",
        }

    if any(_host_matches(host, d) for d in _AGGREGATOR_NOISY_DOMAINS):
        return {
            "tier": "aggregator",
            "tier_rank": 4,
            "hostname": host,
            "reason": "Third-party mirror/aggregator or social platform",
        }

    return {
        "tier": "general",
        "tier_rank": 3,
        "hostname": host,
        "reason": "Public web source",
    }


def collect_workspace_sources(store: GraphStore, workspace_id: str) -> list[dict[str, Any]]:
    """Collect, deduplicate, enrich, and tier-sort all URLs cited in a workspace."""
    items = store.list_dossier_items(workspace_id)
    snap = store.get_graph(workspace_id)
    msgs = store.list_chat_messages(workspace_id)
    vault_snaps = EvidenceVault(store.db_path).list_snapshots(workspace_id)

    vault_by_url: dict[str, dict[str, Any]] = {}
    for vs in vault_snaps:
        for cand in (vs.get("canonical_url"), vs.get("source_url")):
            k = _normalize_url_key(str(cand or ""))
            if k and k not in vault_by_url:
                vault_by_url[k] = vs

    by_key: dict[str, dict[str, Any]] = {}

    def _add(raw_url: Optional[str], label: str, origin: str) -> None:
        u = str(raw_url or "").strip()
        if not u or u.startswith("user://") or u.startswith("manual://"):
            return
        key = _normalize_url_key(u)
        if not key:
            return
        entry = by_key.get(key)
        if entry is None:
            cls = classify_source_url(u)
            vs = vault_by_url.get(key)
            entry = {
                "url": u,
                "key": key,
                "hostname": cls["hostname"],
                "tier": cls["tier"],
                "tier_rank": cls["tier_rank"],
                "tier_reason": cls["reason"],
                "origins": [],
                "labels": [],
                "ref_count": 0,
                "live_status": "unchecked",
                "http_status": None,
                "page_title": "",
                "snapshot_view_url": vs.get("view_url") if vs else "",
                "sha256_short": vs.get("sha256_short") if vs else "",
            }
            by_key[key] = entry
        entry["ref_count"] += 1
        if origin not in entry["origins"]:
            entry["origins"].append(origin)
        clean_lbl = str(label or "").strip()
        if clean_lbl and clean_lbl not in entry["labels"]:
            entry["labels"].append(clean_lbl)

    for d in items:
        _add(d.get("source_url"), str(d.get("field_key") or ""), "Dossier")
    if snap:
        for e in snap.edges:
            _add(e.source_url, e.relation, "Graph")
    for m in msgs:
        pl = m.get("payload") or {}
        for s in (pl.get("discovered_sources") or pl.get("sources") or []):
            if isinstance(s, dict):
                _add(s.get("url"), str(s.get("title") or ""), "Report")

    out = list(by_key.values())
    out.sort(key=lambda x: (x["tier_rank"], -x["ref_count"], x["hostname"]))
    return out


async def _probe_single_source(
    entry: dict[str, Any],
    sem: asyncio.Semaphore,
    client: Optional[httpx.AsyncClient],
    timeout: float,
) -> None:
    if entry["tier"] == "junk":
        entry["live_status"] = "dead"
        entry["page_title"] = entry["tier_reason"]
        return

    from app.connectors.document_reader import _make_legacy_ssl_context

    url = entry["url"]
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126.0.0.0 Safari/537.36"}

    async def _fetch(c: httpx.AsyncClient) -> httpx.Response:
        return await c.get(url, headers=headers, follow_redirects=True)

    async with sem:
        resp: Optional[httpx.Response] = None
        err_msg = ""
        try:
            if client is not None:
                resp = await _fetch(client)
            else:
                try:
                    async with httpx.AsyncClient(timeout=timeout, verify=False, trust_env=False) as c:
                        resp = await _fetch(c)
                except Exception as ssl_exc:
                    if "dh_key_too_small" in str(ssl_exc).lower() or "ssl" in str(ssl_exc).lower():
                        async with httpx.AsyncClient(
                            timeout=timeout, verify=_make_legacy_ssl_context(), trust_env=False
                        ) as lc:
                            resp = await _fetch(lc)
                    else:
                        raise
        except Exception as exc:
            err_msg = str(exc)[:90]

        if resp is None:
            entry["live_status"] = "dead"
            entry["page_title"] = err_msg or "Unreachable"
            return

        code = resp.status_code
        entry["http_status"] = code
        ctype = (resp.headers.get("content-type") or "").lower()
        title = ""
        body_head = ""
        if "text" in ctype or "html" in ctype or not ctype:
            body_head = resp.text[:4000]
            m = re.search(r"<title[^>]*>(.*?)</title>", body_head, re.I | re.S)
            if m:
                title = re.sub(r"\s+", " ", m.group(1)).strip()[:110]
        else:
            title = f"[{ctype.split(';')[0].strip()} · {max(1, len(resp.content) // 1024)} KB]"

        entry["page_title"] = title
        if code in (203, 401, 403, 429) or (title and _BOT_WALL_RE.search(title)):
            entry["live_status"] = "bot_blocked"
        elif code >= 400 or (title and _SOFT_404_RE.search(title)) or (body_head and _SOFT_404_RE.search(body_head[:1200])):
            entry["live_status"] = "dead"
        elif 200 <= code < 400:
            entry["live_status"] = "alive"
        else:
            entry["live_status"] = "dead"


async def audit_workspace_sources(
    store: GraphStore,
    workspace_id: str,
    *,
    check_live: bool = False,
    max_probe: int = 40,
    timeout: float = 5.5,
    client: Optional[httpx.AsyncClient] = None,
) -> dict[str, Any]:
    """Audit authority tiers and (optionally) live HTTP health of all URLs in a workspace."""
    sources = collect_workspace_sources(store, workspace_id)
    if check_live and sources:
        sem = asyncio.Semaphore(10)
        targets = sources[: max(1, min(max_probe, 60))]
        await asyncio.gather(*(_probe_single_source(s, sem, client, timeout) for s in targets))

    by_tier: dict[str, int] = {}
    by_health: dict[str, int] = {}
    for s in sources:
        by_tier[s["tier"]] = by_tier.get(s["tier"], 0) + 1
        by_health[s["live_status"]] = by_health.get(s["live_status"], 0) + 1

    return {
        "workspace_id": workspace_id,
        "total": len(sources),
        "checked_live": check_live,
        "counts_by_tier": by_tier,
        "counts_by_health": by_health,
        "sources": sources,
    }


def prune_workspace_source_urls(
    store: GraphStore,
    workspace_id: str,
    urls: list[str],
) -> dict[str, Any]:
    """Remove noisy/dead source URL references cleanly while keeping dossier facts intact."""
    targets = {_normalize_url_key(u) for u in (urls or []) if _normalize_url_key(u)}
    if not targets:
        return {"ok": True, "workspace_id": workspace_id, "removed_refs": 0}

    removed = 0
    with store._connect() as conn:
        for row in conn.execute(
            "SELECT id, source_url FROM dossier_items WHERE workspace_id = ? AND source_url != ''",
            (workspace_id,),
        ).fetchall():
            if _normalize_url_key(row["source_url"]) in targets:
                conn.execute("UPDATE dossier_items SET source_url = '' WHERE id = ?", (row["id"],))
                removed += 1

        for row in conn.execute(
            "SELECT id, source_url FROM edges WHERE workspace_id = ? AND source_url != ''",
            (workspace_id,),
        ).fetchall():
            if _normalize_url_key(row["source_url"]) in targets:
                conn.execute("UPDATE edges SET source_url = '' WHERE id = ?", (row["id"],))
                removed += 1

        for row in conn.execute(
            "SELECT id, payload_json FROM chat_messages WHERE workspace_id = ? AND payload_json IS NOT NULL",
            (workspace_id,),
        ).fetchall():
            try:
                pl = json.loads(row["payload_json"])
            except Exception:
                continue
            changed = False
            for k in ("sources", "discovered_sources"):
                if isinstance(pl.get(k), list):
                    before = len(pl[k])
                    pl[k] = [
                        s
                        for s in pl[k]
                        if not (isinstance(s, dict) and _normalize_url_key(str(s.get("url") or "")) in targets)
                    ]
                    if len(pl[k]) != before:
                        removed += before - len(pl[k])
                        changed = True
            if changed:
                conn.execute(
                    "UPDATE chat_messages SET payload_json = ? WHERE id = ?",
                    (json.dumps(pl, ensure_ascii=False), row["id"]),
                )

    return {"ok": True, "workspace_id": workspace_id, "removed_refs": removed}
