"""Vietnam Enterprise/Procurement & Academic Co-Author Structured Connectors (Public OSINT only)."""

from __future__ import annotations

import re
from typing import Any, Optional

import httpx

from app.connectors.document_reader import fetch_and_inspect_document, fetch_page_structured
from app.connectors.web_search import WebSearchConnector
from app.core.normalizer import normalize_text

_MST_NUM_RE = re.compile(r"\b(\d{10}(?:-\d{3})?)\b")
_QD_RE = re.compile(r"\b(\d{1,5}/Q[ĐD]-[A-ZĐ0-9\-]+)\b", re.IGNORECASE)
_MONEY_RE = re.compile(r"\b(\d{1,3}(?:[.,]\d{3}){2,5}(?:\s*(?:VNĐ|VND|đồng|tỷ|triệu))?)\b", re.IGNORECASE)
_ORCID_RE = re.compile(r"(\d{4}-\d{4}-\d{4}-\d{3}[\dX])", re.IGNORECASE)


async def lookup_vn_enterprise_public(
    query: str,
    *,
    db_path: Optional[Any] = None,
) -> dict[str, Any]:
    """Extract structured VN enterprise profile (MST, legal rep, address, status) from public registries."""
    clean_q = (query or "").strip()
    if not clean_q:
        return {"ok": False, "error": "Empty enterprise query"}

    mst_match = _MST_NUM_RE.search(clean_q)
    search_q = (
        f'"{mst_match.group(1)}" (site:masothue.com OR site:hosocongty.vn)'
        if mst_match
        else f'"{clean_q}" (site:masothue.com OR site:hosocongty.vn OR "mã số thuế")'
    )
    ws_doc = await WebSearchConnector(db_path).collect(search_q, max_results=6, region="vn")
    hits = ws_doc.metadata.get("results") or []

    parsed: dict[str, Any] = {
        "query": clean_q,
        "tax_id": mst_match.group(1) if mst_match else "",
        "company_name": "",
        "legal_rep": "",
        "status": "",
        "address": "",
        "issued_date": "",
        "source_urls": [str(h.get("url") or "") for h in hits[:4] if h.get("url")],
    }

    target_url = next(
        (str(h.get("url")) for h in hits if any(d in str(h.get("url") or "").lower() for d in ("masothue.com", "hosocongty.vn"))),
        hits[0].get("url", "") if hits else "",
    )
    if target_url:
        page = await fetch_page_structured(target_url, target_terms=[clean_q, "Mã số thuế", "Người đại diện", "Địa chỉ"], max_excerpts=16)
        if page.get("ok"):
            parsed["inspected_url"] = page.get("url")
            parsed["title"] = page.get("title", "")
            if not parsed["company_name"] and parsed["title"]:
                parsed["company_name"] = re.sub(r"^(?:\d{10}(?:-\d{3})?\s*-\s*)", "", parsed["title"]).split("|")[0].split("- Mã số thuế")[0].strip()
            for row in page.get("table_rows") or []:
                if len(row) >= 2:
                    k_norm = normalize_text(row[0])
                    val = " ".join(row[1:]).strip()
                    if "ma so thue" in k_norm and not parsed["tax_id"]:
                        m_id = _MST_NUM_RE.search(val)
                        if m_id:
                            parsed["tax_id"] = m_id.group(1)
                    elif "nguoi dai dien" in k_norm or "dai dien phap luat" in k_norm:
                        parsed["legal_rep"] = val[:120]
                    elif "tinh trang" in k_norm:
                        parsed["status"] = val[:120]
                    elif "dia chi" in k_norm:
                        parsed["address"] = val[:240]
                    elif "ngay hoat dong" in k_norm or "ngay cap" in k_norm:
                        parsed["issued_date"] = val[:60]

            # Regex fallback over clean excerpts
            blob = "\n".join(str(ex.get("line") or "") for ex in (page.get("excerpts") or []))
            if not parsed["tax_id"]:
                m_id = _MST_NUM_RE.search(blob)
                if m_id:
                    parsed["tax_id"] = m_id.group(1)

    suggested_nodes = []
    suggested_edges = []
    if parsed.get("company_name"):
        suggested_nodes.append({"label": parsed["company_name"], "type": "Org", "summary": f"MST {parsed.get('tax_id', '')}"})
    if parsed.get("legal_rep") and parsed.get("company_name"):
        suggested_nodes.append({"label": parsed["legal_rep"], "type": "Person"})
        suggested_edges.append(
            {
                "source_label": parsed["legal_rep"],
                "target_label": parsed["company_name"],
                "relation": "LEGAL_REPRESENTATIVE",
                "evidence_quote": f"MST {parsed.get('tax_id', '')} · {parsed.get('status', '')}".strip(" ·"),
                "source_url": parsed.get("inspected_url") or (parsed["source_urls"][0] if parsed["source_urls"] else ""),
            }
        )

    return {
        "ok": True,
        "enterprise": parsed,
        "suggested_nodes": suggested_nodes,
        "suggested_edges": suggested_edges,
        "search_hits": [{"title": h.get("title", ""), "url": h.get("url", ""), "snippet": h.get("snippet", "")[:200]} for h in hits[:5]],
    }


async def extract_vn_procurement_records(
    query_or_url: str,
    *,
    bidder_name: str = "",
    db_path: Optional[Any] = None,
) -> dict[str, Any]:
    """Parse VN public tender results from direct PDF/XLSX/portal URLs or public procurement search."""
    raw = (query_or_url or "").strip()
    if not raw:
        return {"ok": False, "error": "Empty query or URL"}

    terms = [t for t in [bidder_name.strip(), raw if not raw.startswith("http") else ""] if t]
    records: list[dict[str, Any]] = []
    by_year: dict[str, int] = {}

    def _parse_line(line: str, url: str) -> None:
        qd = _QD_RE.search(line)
        yr_m = re.search(r"\b(201\d|202\d)\b", line)
        mon = _MONEY_RE.search(line)
        yr = yr_m.group(1) if yr_m else "unknown"
        by_year[yr] = by_year.get(yr, 0) + 1
        records.append(
            {
                "decision_no": qd.group(1) if qd else "",
                "year": yr,
                "amount_hint": mon.group(1) if mon else "",
                "line": line[:260],
                "source_url": url,
            }
        )

    if raw.startswith(("http://", "https://")):
        low = raw.lower().split("?")[0]
        if low.endswith((".pdf", ".xlsx", ".xls")):
            doc = await fetch_and_inspect_document(raw, target_terms=terms or ["QĐ", "trúng thầu"], db_path=db_path, exact_word=True, max_excerpts=20)
            for ex in doc.get("excerpts") or []:
                _parse_line(str(ex.get("line") or ""), raw)
            return {"ok": bool(doc.get("ok")), "mode": "document", "url": raw, "record_count": len(records), "by_year": by_year, "records": records}
        page = await fetch_page_structured(raw, target_terms=terms or ["QĐ", "trúng thầu"], exact_word=True, max_excerpts=20)
        for row in page.get("table_rows") or []:
            _parse_line(" | ".join(row), raw)
        for ex in page.get("excerpts") or []:
            _parse_line(str(ex.get("line") or ""), raw)
        return {"ok": bool(page.get("ok")), "mode": "webpage", "url": raw, "document_links": page.get("document_links", []), "record_count": len(records), "by_year": by_year, "records": records}

    search_q = f'"{raw}" (site:dauthau.asia OR site:dav.gov.vn OR site:gov.vn) ("trúng thầu" OR "KQTT" OR "QĐ")'
    ws_doc = await WebSearchConnector(db_path).collect(search_q, max_results=8, region="vn")
    hits = ws_doc.metadata.get("results") or []
    for h in hits:
        _parse_line(f"{h.get('title', '')} — {h.get('snippet', '')}", str(h.get("url") or ""))
    return {"ok": True, "mode": "search", "query": raw, "record_count": len(records), "by_year": by_year, "records": records}


async def fetch_academic_coauthor_network(
    author_name: str,
    *,
    orcid: str = "",
    max_works: int = 25,
    client: Optional[httpx.AsyncClient] = None,
    timeout: float = 12.0,
) -> dict[str, Any]:
    """Query OpenAlex Authors + Works API to build co-author collaboration graph & year-by-year affiliations."""
    clean_name = (author_name or "").strip()
    orcid_m = _ORCID_RE.search(orcid or clean_name)
    if not clean_name and not orcid_m:
        return {"ok": False, "error": "Author name or ORCID required"}

    headers = {"User-Agent": "DupinOSINT/4.0 (https://github.com/stalker-pp; public-osint)"}

    async def _run(c: httpx.AsyncClient) -> dict[str, Any]:
        if orcid_m:
            oid = orcid_m.group(1).upper()
            r_au = await c.get(f"https://api.openalex.org/authors/https://orcid.org/{oid}", headers=headers)
            au = r_au.json() if r_au.status_code == 200 else None
        else:
            r_au = await c.get("https://api.openalex.org/authors", params={"search": clean_name, "per-page": "3"}, headers=headers)
            results = (r_au.json().get("results") or []) if r_au.status_code == 200 else []
            au = results[0] if results else None

        if not isinstance(au, dict) or not au.get("id"):
            return {"ok": False, "error": f"Author not found in OpenAlex: {clean_name or orcid}"}

        short_id = str(au["id"]).rsplit("/", 1)[-1]
        safe_works = max(5, min(int(max_works or 25), 50))
        r_wk = await c.get(
            "https://api.openalex.org/works",
            params={"filter": f"author.id:{short_id}", "per-page": str(safe_works), "sort": "publication_year:desc"},
            headers=headers,
        )
        works = (r_wk.json().get("results") or []) if r_wk.status_code == 200 else []

        coauthor_map: dict[str, dict[str, Any]] = {}
        pubs_by_year: dict[str, int] = {}
        aff_years: dict[str, list[int]] = {}
        for aff in au.get("affiliations") or []:
            inst = str((aff.get("institution") or {}).get("display_name") or "").strip()
            yrs = [int(y) for y in (aff.get("years") or []) if isinstance(y, int)]
            if inst:
                aff_years[inst] = sorted(yrs)

        recent_works: list[dict[str, Any]] = []
        for wk in works:
            yr = str(wk.get("publication_year") or "unknown")
            pubs_by_year[yr] = pubs_by_year.get(yr, 0) + 1
            if len(recent_works) < 10:
                recent_works.append(
                    {
                        "title": str(wk.get("title") or "")[:180],
                        "year": wk.get("publication_year"),
                        "doi": str(wk.get("doi") or ""),
                        "cited_by_count": int(wk.get("cited_by_count") or 0),
                    }
                )
            for auth in wk.get("authorships") or []:
                a_obj = auth.get("author") or {}
                cid = str(a_obj.get("id") or "")
                cname = str(a_obj.get("display_name") or "").strip()
                if not cid or cid == au["id"] or not cname:
                    continue
                insts = [str(ins.get("display_name") or "").strip() for ins in (auth.get("institutions") or []) if ins.get("display_name")]
                entry = coauthor_map.setdefault(
                    cid,
                    {
                        "openalex_id": cid.rsplit("/", 1)[-1],
                        "name": cname,
                        "orcid": str(a_obj.get("orcid") or ""),
                        "shared_works": 0,
                        "institutions": [],
                    },
                )
                entry["shared_works"] += 1
                for ins_name in insts:
                    if ins_name not in entry["institutions"]:
                        entry["institutions"].append(ins_name)

        top_coauthors = sorted(coauthor_map.values(), key=lambda x: x["shared_works"], reverse=True)[:15]
        return {
            "ok": True,
            "author_profile": {
                "openalex_id": short_id,
                "display_name": str(au.get("display_name") or clean_name),
                "orcid": str(au.get("orcid") or ""),
                "works_count": int(au.get("works_count") or 0),
                "cited_by_count": int(au.get("cited_by_count") or 0),
                "h_index": int((au.get("summary_stats") or {}).get("h_index") or 0),
                "affiliations_by_year": aff_years,
            },
            "publications_by_year": dict(sorted(pubs_by_year.items(), reverse=True)),
            "coauthors": top_coauthors,
            "recent_works": recent_works,
        }

    try:
        if client is not None:
            return await _run(client)
        async with httpx.AsyncClient(timeout=timeout) as temp_client:
            return await _run(temp_client)
    except Exception as exc:
        return {"ok": False, "error": str(exc)[:200]}
