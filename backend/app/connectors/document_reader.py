"""Deep Public Document Reader (PDF & Excel/XLSX) for Stalker++ OSINT Agents.

Downloads publicly accessible `.pdf` / `.xlsx` documents (strictly size-capped, no auth bypass)
and extracts exact matching lines/rows around target names, student IDs, or exact birth dates.
"""

from __future__ import annotations

import asyncio
import html as html_lib
import io
import json
import re
import ssl
from typing import Any, Optional
from urllib.parse import urljoin

import httpx

from app.core.document_cache import (
    DocumentCache,
    detect_column_headers_from_lines,
    hash_bytes,
)
from app.core.normalizer import normalize_text

MAX_DOC_BYTES = 25 * 1024 * 1024  # 25 MB safety ceiling
_OCR_PAGE_MARKER_RE = re.compile(r"^---\s*\[Trang\s+(\d+)(?:-(\d+))?\]\s*---$", re.IGNORECASE)
_OCR_MODELS: tuple[str, ...] = (
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-3.1-flash-lite-preview",
)


def _slice_pdf_pages(pdf_bytes: bytes, start_page: int = 1, end_page: int = 5) -> tuple[bytes, int, int, int]:
    """Slice a 1-based inclusive page range from PDF bytes using pypdf without external binaries."""
    from pypdf import PdfReader, PdfWriter

    reader = PdfReader(io.BytesIO(pdf_bytes))
    total_pages = len(reader.pages)
    if total_pages <= 0:
        return b"", 0, 0, 0
    s = max(1, min(int(start_page or 1), total_pages))
    e = max(s, min(int(end_page or total_pages), total_pages))
    writer = PdfWriter()
    for idx in range(s - 1, e):
        writer.add_page(reader.pages[idx])
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue(), s, e, total_pages


def _merge_ocr_page_ranges(existing: list[Any], new_range: list[int]) -> list[list[int]]:
    """Merge sorted 1-based inclusive page intervals `[start, end]` for cache coverage tracking."""
    intervals: list[list[int]] = []
    for item in list(existing or []) + ([new_range] if new_range else []):
        if isinstance(item, (list, tuple)) and len(item) == 2:
            a, b = int(item[0]), int(item[1])
            if a > 0 and b >= a:
                intervals.append([a, b])
    if not intervals:
        return []
    intervals.sort(key=lambda x: (x[0], x[1]))
    merged: list[list[int]] = [intervals[0]]
    for cur in intervals[1:]:
        if cur[0] <= merged[-1][1] + 1:
            merged[-1][1] = max(merged[-1][1], cur[1])
        else:
            merged.append(cur)
    return merged


def _is_range_covered(covered: list[Any], start_page: int, end_page: int) -> bool:
    """Return True if `[start_page, end_page]` falls completely inside any cached OCR interval."""
    for item in covered or []:
        if isinstance(item, (list, tuple)) and len(item) == 2:
            if int(item[0]) <= start_page and end_page <= int(item[1]):
                return True
    return False


async def _ocr_pdf_chunked_gemini(
    pdf_bytes: bytes,
    target_terms: list[str],
    db_path: Any,
    *,
    start_page: int = 1,
    end_page: Optional[int] = None,
    max_ocr_pages: int = 15,
    chunk_size: int = 5,
    client: Optional[httpx.AsyncClient] = None,
) -> tuple[str, dict[str, Any]]:
    """OCR a large scanned PDF in 5-page chunks via Gemini PDF inline_data without Poppler/MuPDF."""
    import base64
    from pypdf import PdfReader
    from app.core.key_pool import IntegrationStore, is_zero_cloud_ai_mode
    from app.core.llm_provider import GeminiProvider

    if db_path is None or not pdf_bytes:
        return "", {}
    try:
        o_store = IntegrationStore(db_path)
        o_cfg = o_store.get_local_config()
        if is_zero_cloud_ai_mode(o_cfg.active_mode):
            return "", {}
        o_key = o_store.acquire_key("gemini")
        if not o_key or not o_key.get("api_key"):
            return "", {}
        reader = PdfReader(io.BytesIO(pdf_bytes))
        total_pages = len(reader.pages)
    except Exception:
        return "", {}

    if total_pages <= 0:
        return "", {}

    safe_limit = max(1, min(int(max_ocr_pages or 15), 30))
    s = max(1, min(int(start_page or 1), total_pages))
    raw_end = int(end_page) if end_page is not None else min(total_pages, s + safe_limit - 1)
    e = max(s, min(total_pages, raw_end, s + safe_limit - 1))

    ranges: list[tuple[int, int]] = []
    cur = s
    step = max(1, int(chunk_size or 5))
    while cur <= e:
        ce = min(e, cur + step - 1)
        sub_bytes, cs, ce, _ = _slice_pdf_pages(pdf_bytes, cur, ce)
        if len(sub_bytes) > 6_000_000 and (ce - cs + 1) > 2:
            mid = cs + (ce - cs) // 2
            ranges.append((cs, mid))
            ranges.append((mid + 1, ce))
        else:
            ranges.append((cs, ce))
        cur = ce + 1

    term_hint = ", ".join(target_terms[:4]) if target_terms else "danh sách, bảng biểu, thông tin nhân thân và chức vụ"
    sem = asyncio.Semaphore(2)
    api_key = o_key["api_key"]
    pinned_model: list[str] = []

    async def _ocr_one_range(cs: int, ce: int) -> tuple[int, int, str, str]:
        sub_bytes, real_s, real_e, _ = _slice_pdf_pages(pdf_bytes, cs, ce)
        if not sub_bytes or len(sub_bytes) > 8_000_000:
            return cs, ce, "", ""
        pdf_b64 = base64.b64encode(sub_bytes).decode("ascii")
        ocr_prompt = (
            f"Trích xuất chính xác toàn bộ văn bản/bảng trong các trang {real_s} đến {real_e} của tài liệu PDF scan này "
            f"(ưu tiên giữ nguyên tiêu đề cột và các dòng liên quan tới: {term_hint}). "
            "Mỗi dòng bảng viết trên 1 dòng ngăn cách bởi dấu ' | ', không bịa đặt."
        )
        candidates = (pinned_model[0],) if pinned_model else _OCR_MODELS
        async with sem:
            for om in candidates:
                try:
                    txt = await GeminiProvider(api_key, om, timeout=45.0).analyze_image_and_text(
                        ocr_prompt, pdf_b64, mime_type="application/pdf", client=client
                    )
                    if txt and len(txt.strip()) >= 15:
                        if not pinned_model:
                            pinned_model.append(om)
                        return real_s, real_e, txt.strip(), om
                except Exception:
                    continue
        return cs, ce, "", ""

    chunk_results = await asyncio.gather(*(_ocr_one_range(rs, re_) for rs, re_ in ranges))
    ok_chunks = [c for c in sorted(chunk_results, key=lambda x: x[0]) if c[2]]
    if not ok_chunks:
        return "", {}

    sections = [f"--- [Trang {cs}-{ce}] ---\n{txt}" for cs, ce, txt, _ in ok_chunks]
    used_model = next((m for _, _, _, m in ok_chunks if m), _OCR_MODELS[0])
    return "\n\n".join(sections), {
        "ocr_used": True,
        "ocr_model": used_model,
        "ocr_pages_range": f"{s}-{e}",
        "ocr_chunks": len(ok_chunks),
        "ocr_range_pair": [s, e],
    }


def _extract_full_text_from_pdf(pdf_bytes: bytes, max_pages: int = 120) -> tuple[str, dict[str, Any]]:
    """Extract full plain-text lines (with page markers) and metadata from a PDF for persistent caching."""
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(pdf_bytes))
    total_pages = len(reader.pages)
    all_lines: list[str] = []
    total_chars = 0
    header_hint = ""

    for page_idx in range(min(total_pages, max_pages)):
        try:
            page_text = reader.pages[page_idx].extract_text() or ""
        except Exception:
            continue
        total_chars += len(page_text.strip())
        lines = [ln.strip() for ln in page_text.splitlines() if ln.strip()]
        if page_idx == 0 and lines and not header_hint:
            header_hint = " | ".join(lines[:4])[:240]
        all_lines.extend(lines)

    is_scanned = total_pages > 0 and total_chars < 40
    col_headers = detect_column_headers_from_lines(all_lines)
    return "\n".join(all_lines), {
        "doc_type": "pdf",
        "total_pages": total_pages,
        "scanned_pages_detected": is_scanned,
        "header_hint": header_hint,
        "column_headers": col_headers,
    }


def _extract_full_text_from_xlsx(xlsx_bytes: bytes) -> tuple[str, dict[str, Any]]:
    """Extract all non-empty rows and detected column headers from an Excel workbook for persistent caching."""
    from openpyxl import load_workbook

    wb = load_workbook(io.BytesIO(xlsx_bytes), read_only=True, data_only=True)
    sheet_names = list(wb.sheetnames)
    all_lines: list[str] = []
    detected_headers: list[str] = []

    for sname in sheet_names[:10]:
        ws = wb[sname]
        headers: list[str] = []
        for row in ws.iter_rows(values_only=True):
            vals = [str(c).strip() if c is not None else "" for c in row]
            non_empty = [v for v in vals if v]
            if not non_empty:
                continue
            row_joined = " | ".join(non_empty)
            if not headers and len(non_empty) >= 2 and any(
                h in row_joined.lower() for h in ("họ", "tên", "mssv", "mã", "ngày sinh", "lớp", "name", "id")
            ):
                headers = [v for v in vals if v]
                if not detected_headers:
                    detected_headers = headers[:16]
                all_lines.append(" | ".join(headers))
                continue
            if headers:
                pairs = [
                    f"{headers[i] if i < len(headers) else f'Col{i+1}'}: {vals[i]}"
                    for i in range(len(vals))
                    if vals[i]
                ]
                all_lines.append(" · ".join(pairs))
            else:
                all_lines.append(row_joined)
    wb.close()
    return "\n".join(all_lines), {
        "doc_type": "xlsx",
        "sheets": sheet_names,
        "scanned_pages_detected": False,
        "header_hint": " | ".join(detected_headers)[:240] if detected_headers else "",
        "column_headers": detected_headers,
    }


def _make_legacy_ssl_context() -> ssl.SSLContext:
    """Create a permissive SSL context that handles legacy .gov.vn servers (e.g. DH_KEY_TOO_SMALL)."""
    ctx = ssl.create_default_context()
    try:
        ctx.set_ciphers("DEFAULT@SECLEVEL=1")
    except Exception:
        pass
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


def _term_matches_text(orig: str, norm_t: str, raw_low: str, norm_line: str, exact_word: bool = False) -> bool:
    """Match a search term against text, optionally enforcing word boundaries (prevents 'sala' matching 'mesalazine')."""
    if exact_word:
        o_low = orig.lower()
        if o_low and re.search(rf"(?<!\w){re.escape(o_low)}(?!\w)", raw_low):
            return True
        if norm_t and re.search(rf"(?<!\w){re.escape(norm_t)}(?!\w)", norm_line):
            return True
        return False
    return bool((norm_t and norm_t in norm_line) or (orig.lower() in raw_low))


def _line_passes_column_filter(line: str, column_filter: Optional[dict[str, str]], exact_word: bool = False) -> bool:
    """Check `ColName: Value · ColName2: Value2` formatted rows against a `{col_substr: val_substr}` filter."""
    if not column_filter:
        return True
    parts = [p.strip() for p in line.split(" · ") if ":" in p]
    if not parts:
        # Fallback for PDF lines without explicit 'Col: Val' formatting
        return True
    kv_pairs = []
    for p in parts:
        k, v = p.split(":", 1)
        kv_pairs.append((normalize_text(k), k.strip().lower(), normalize_text(v), v.strip().lower()))
    for want_col, want_val in column_filter.items():
        wc_norm = normalize_text(want_col)
        wc_low = str(want_col or "").strip().lower()
        wv_orig = str(want_val or "").strip()
        wv_norm = normalize_text(wv_orig)
        matched_col = False
        for k_norm, k_low, v_norm, v_low in kv_pairs:
            if (wc_norm and wc_norm in k_norm) or (wc_low and wc_low in k_low):
                if _term_matches_text(wv_orig, wv_norm, v_low, v_norm, exact_word=exact_word):
                    matched_col = True
                    break
        if not matched_col:
            return False
    return True


def extract_matching_excerpts_from_text(
    full_text: str,
    target_terms: list[str],
    *,
    max_excerpts: int = 12,
    exact_word: bool = False,
    column_filter: Optional[dict[str, str]] = None,
) -> list[dict[str, Any]]:
    """Match target_terms locally against cached extracted_text lines (0 ms, 0 API tokens).

    Supports `exact_word=True` (word-boundary matching so 'SALA' never matches 'Mesalazin')
    and `column_filter={"Nhà thầu": "SALA"}` for structured Excel/table rows.
    """
    tokens = _build_search_tokens(target_terms)
    if (not tokens and not column_filter) or not full_text:
        return []
    lines = [ln.strip() for ln in full_text.splitlines() if ln.strip()]
    excerpts: list[dict[str, Any]] = []
    current_page = 1
    for line_idx, line in enumerate(lines):
        pm = _OCR_PAGE_MARKER_RE.match(line)
        if pm:
            current_page = int(pm.group(1))
            continue
        if column_filter and not _line_passes_column_filter(line, column_filter, exact_word=exact_word):
            continue
        norm_line = normalize_text(line)
        raw_low = line.lower()
        if tokens:
            matched_terms = [
                orig
                for orig, norm_t in tokens
                if _term_matches_text(orig, norm_t, raw_low, norm_line, exact_word=exact_word)
            ]
            if not matched_terms:
                continue
        else:
            matched_terms = list(column_filter.values()) if column_filter else []
        start_i = max(0, line_idx - 1)
        end_i = min(len(lines), line_idx + 2)
        context_block = " \n ".join(lines[start_i:end_i])
        excerpts.append(
            {
                "page": current_page,
                "matched_terms": matched_terms,
                "line": line[:500],
                "context": context_block[:850],
            }
        )
        if len(excerpts) >= max_excerpts:
            break
    return excerpts


def _build_search_tokens(target_terms: list[str]) -> list[tuple[str, str]]:
    """Return list of (original_term, normalized_term) sorted longest-first."""
    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    for t in target_terms:
        clean = str(t or "").strip()
        if len(clean) < 3:
            continue
        norm = normalize_text(clean)
        key = norm or clean.lower()
        if key not in seen:
            seen.add(key)
            out.append((clean, key))
    out.sort(key=lambda pair: len(pair[1]), reverse=True)
    return out


def extract_matching_rows_from_pdf(
    pdf_bytes: bytes,
    target_terms: list[str],
    max_pages: int = 120,
    max_excerpts: int = 6,
) -> dict[str, Any]:
    """Parse text layer of a PDF and return exact matching lines + surrounding row context."""
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(pdf_bytes))
    total_pages = len(reader.pages)
    tokens = _build_search_tokens(target_terms)

    excerpts: list[dict[str, Any]] = []
    total_chars = 0
    header_hint = ""

    for page_idx in range(min(total_pages, max_pages)):
        try:
            page_text = reader.pages[page_idx].extract_text() or ""
        except Exception:
            continue
        total_chars += len(page_text.strip())
        lines = [ln.strip() for ln in page_text.splitlines() if ln.strip()]
        if page_idx == 0 and lines and not header_hint:
            header_hint = " | ".join(lines[:4])[:240]

        for line_idx, line in enumerate(lines):
            norm_line = normalize_text(line)
            raw_low = line.lower()
            matched_terms = [
                orig
                for orig, norm_t in tokens
                if (norm_t and norm_t in norm_line) or (orig.lower() in raw_low)
            ]
            if not matched_terms:
                continue

            start_i = max(0, line_idx - 1)
            end_i = min(len(lines), line_idx + 2)
            context_block = " \n ".join(lines[start_i:end_i])
            excerpts.append(
                {
                    "page": page_idx + 1,
                    "matched_terms": matched_terms,
                    "line": line[:400],
                    "context": context_block[:700],
                }
            )
            if len(excerpts) >= max_excerpts:
                break
        if len(excerpts) >= max_excerpts:
            break

    is_scanned = total_pages > 0 and total_chars < 40
    return {
        "doc_type": "pdf",
        "total_pages": total_pages,
        "scanned_pages_detected": is_scanned,
        "header_hint": header_hint,
        "excerpts": excerpts,
    }


def extract_matching_rows_from_xlsx(
    xlsx_bytes: bytes,
    target_terms: list[str],
    max_excerpts: int = 8,
) -> dict[str, Any]:
    """Parse an Excel workbook and return matching rows mapped against detected column headers."""
    from openpyxl import load_workbook

    wb = load_workbook(io.BytesIO(xlsx_bytes), read_only=True, data_only=True)
    tokens = _build_search_tokens(target_terms)
    excerpts: list[dict[str, Any]] = []
    sheet_names = list(wb.sheetnames)

    for sname in sheet_names[:10]:
        ws = wb[sname]
        headers: list[str] = []
        for row_idx, row in enumerate(ws.iter_rows(values_only=True), start=1):
            vals = [str(c).strip() if c is not None else "" for c in row]
            non_empty = [v for v in vals if v]
            if not non_empty:
                continue
            row_joined = " | ".join(non_empty)
            if not headers and len(non_empty) >= 2 and any(
                h in row_joined.lower() for h in ("họ", "tên", "mssv", "mã", "ngày sinh", "lớp", "name", "id")
            ):
                headers = vals
                continue

            norm_row = normalize_text(row_joined)
            raw_low = row_joined.lower()
            matched_terms = [
                orig
                for orig, norm_t in tokens
                if (norm_t and norm_t in norm_row) or (orig.lower() in raw_low)
            ]
            if not matched_terms:
                continue

            if headers:
                pairs = [
                    f"{headers[i] or f'Col{i+1}'}: {vals[i]}"
                    for i in range(min(len(headers), len(vals)))
                    if vals[i]
                ]
                formatted = " · ".join(pairs)
            else:
                formatted = row_joined

            excerpts.append(
                {
                    "sheet": sname,
                    "row": row_idx,
                    "matched_terms": matched_terms,
                    "line": formatted[:500],
                    "context": formatted[:700],
                }
            )
            if len(excerpts) >= max_excerpts:
                break
        if len(excerpts) >= max_excerpts:
            break

    wb.close()
    return {
        "doc_type": "xlsx",
        "sheets": sheet_names,
        "scanned_pages_detected": False,
        "header_hint": "",
        "excerpts": excerpts,
    }


_DYNAMIC_DOC_URL_HINTS: tuple[str, ...] = (
    "/storage/download",
    "/downloadfile",
    "/download/",
    "/download",
    "/getfile",
    "/viewfile",
    "/attachments/",
    "/attachment/",
    "/tai-file",
    "/file-download",
    "static2.vietstock.vn",
    "cafef1.mediacdn.vn",
)


def is_inspectable_document_url(url: str) -> bool:
    """Detect both direct `.pdf`/`.xlsx` URLs AND dynamic click-to-download PDF endpoints."""
    raw_low = (url or "").lower()
    path_low = raw_low.split("?")[0]
    if path_low.endswith((".pdf", ".xlsx")):
        return True
    if ".edu." in raw_low and any(seg in raw_low for seg in ("/uploads/", "/files/", "download")):
        return True
    if any(hint in raw_low for hint in _DYNAMIC_DOC_URL_HINTS):
        return True
    if "file=" in raw_low and ".pdf" in raw_low:
        return True
    return False


async def fetch_and_inspect_document(
    url: str,
    target_terms: list[str],
    timeout: float = 25.0,
    client: Optional[httpx.AsyncClient] = None,
    db_path: Optional[Any] = None,
    exact_word: bool = False,
    column_filter: Optional[dict[str, str]] = None,
    max_excerpts: int = 12,
    start_page: Optional[int] = None,
    end_page: Optional[int] = None,
    max_ocr_pages: int = 15,
) -> dict[str, Any]:
    """Download a public PDF/XLSX (with 2-table persistent cache + chunked multi-page OCR + legacy SSL) and extract matching rows."""
    clean_url = url.strip()
    if not clean_url.startswith(("http://", "https://")):
        return {"ok": False, "url": clean_url, "error": "Unsupported URL scheme", "excerpts": []}

    safe_max = max(1, min(int(max_excerpts or 12), 50))
    safe_ocr_pages = max(1, min(int(max_ocr_pages or 15), 30))
    explicit_page_range = start_page is not None or end_page is not None

    def _requested_bounds(total_pages: int) -> tuple[int, int]:
        s = max(1, int(start_page or 1))
        if total_pages > 0:
            s = min(s, total_pages)
            raw_e = int(end_page) if end_page is not None else min(total_pages, s + safe_ocr_pages - 1)
            e = max(s, min(total_pages, raw_e, s + safe_ocr_pages - 1))
        else:
            raw_e = int(end_page) if end_page is not None else s + safe_ocr_pages - 1
            e = max(s, min(raw_e, s + safe_ocr_pages - 1))
        return s, e

    doc_cache = DocumentCache(db_path) if db_path is not None else None
    stale_entry: Optional[dict[str, Any]] = None
    partial_cached_entry: Optional[dict[str, Any]] = None
    if doc_cache is not None:
        fresh = doc_cache.get_by_url(clean_url, allow_stale=False)
        if fresh is not None:
            meta = fresh.get("metadata") or {}
            req_s, req_e = _requested_bounds(int(meta.get("total_pages") or 0))
            covered = meta.get("ocr_pages_covered") or []
            needs_more_ocr = (
                explicit_page_range
                and bool(meta.get("scanned_pages_detected"))
                and not _is_range_covered(covered, req_s, req_e)
            )
            if not needs_more_ocr:
                excerpts = extract_matching_excerpts_from_text(
                    fresh["extracted_text"],
                    target_terms,
                    max_excerpts=safe_max,
                    exact_word=exact_word,
                    column_filter=column_filter,
                )
                return {
                    "ok": True,
                    "url": clean_url,
                    "doc_type": fresh["doc_type"],
                    "total_pages": meta.get("total_pages", 0),
                    "sheets": meta.get("sheets", []),
                    "scanned_pages_detected": bool(meta.get("scanned_pages_detected")),
                    "ocr_used": bool(meta.get("ocr_used")),
                    "ocr_pages_covered": covered,
                    "header_hint": meta.get("header_hint", ""),
                    "column_headers": meta.get("column_headers", []),
                    "excerpts": excerpts,
                    "cache_hit": True,
                    "served_from_stale_cache": False,
                }
            partial_cached_entry = fresh
        else:
            stale_entry = doc_cache.get_by_url(clean_url, allow_stale=True)

    def _build_stale_fallback(entry: dict[str, Any]) -> dict[str, Any]:
        meta = entry.get("metadata") or {}
        excerpts = extract_matching_excerpts_from_text(
            entry["extracted_text"],
            target_terms,
            max_excerpts=safe_max,
            exact_word=exact_word,
            column_filter=column_filter,
        )
        return {
            "ok": True,
            "url": clean_url,
            "doc_type": entry["doc_type"],
            "total_pages": meta.get("total_pages", 0),
            "sheets": meta.get("sheets", []),
            "scanned_pages_detected": bool(meta.get("scanned_pages_detected")),
            "ocr_used": bool(meta.get("ocr_used")),
            "ocr_pages_covered": meta.get("ocr_pages_covered", []),
            "header_hint": meta.get("header_hint", ""),
            "column_headers": meta.get("column_headers", []),
            "excerpts": excerpts,
            "cache_hit": True,
            "served_from_stale_cache": True,
        }

    req_headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Dupin-ResearchBot/3.0"}
    if stale_entry and stale_entry.get("etag"):
        req_headers["If-None-Match"] = stale_entry["etag"]

    async def _download(c: httpx.AsyncClient) -> httpx.Response:
        return await c.get(clean_url, headers=req_headers, follow_redirects=True)

    try:
        if client is not None:
            resp = await _download(client)
        else:
            try:
                async with httpx.AsyncClient(timeout=timeout, verify=False) as temp_client:
                    resp = await _download(temp_client)
            except Exception as ssl_exc:
                if "dh_key_too_small" in str(ssl_exc).lower() or "ssl" in str(ssl_exc).lower():
                    async with httpx.AsyncClient(timeout=timeout, verify=_make_legacy_ssl_context()) as leg_client:
                        resp = await _download(leg_client)
                else:
                    raise
        if resp.status_code == 304 and stale_entry is not None:
            return _build_stale_fallback(stale_entry)
        if resp.status_code != 200:
            fallback_src = partial_cached_entry or stale_entry
            if fallback_src is not None and resp.status_code in (403, 429, 500, 502, 503, 504):
                return _build_stale_fallback(fallback_src)
            return {
                "ok": False,
                "url": clean_url,
                "error": f"HTTP {resp.status_code}",
                "excerpts": [],
            }
        raw = resp.content
        if len(raw) > MAX_DOC_BYTES:
            return {
                "ok": False,
                "url": clean_url,
                "error": "Document exceeds 25 MB safety limit",
                "excerpts": [],
            }
        etag_val = resp.headers.get("etag", "")
        csha = hash_bytes(raw)
        if doc_cache is not None:
            existing_content = doc_cache.get_by_content_hash(csha)
            if existing_content is not None:
                meta = dict(existing_content.get("metadata") or {})
                merged_text = existing_content["extracted_text"]
                covered = list(meta.get("ocr_pages_covered") or [])
                req_s, req_e = _requested_bounds(int(meta.get("total_pages") or 0))
                need_incremental_ocr = (
                    explicit_page_range
                    and bool(meta.get("scanned_pages_detected"))
                    and not _is_range_covered(covered, req_s, req_e)
                )
                if need_incremental_ocr and db_path is not None:
                    new_txt, ocr_meta = await _ocr_pdf_chunked_gemini(
                        raw,
                        target_terms,
                        db_path,
                        start_page=req_s,
                        end_page=req_e,
                        max_ocr_pages=safe_ocr_pages,
                        client=client,
                    )
                    if new_txt:
                        merged_text = f"{merged_text}\n\n{new_txt}".strip() if merged_text else new_txt
                        covered = _merge_ocr_page_ranges(covered, ocr_meta.get("ocr_range_pair") or [req_s, req_e])
                        meta["ocr_used"] = True
                        meta["ocr_model"] = ocr_meta.get("ocr_model", meta.get("ocr_model", ""))
                        meta["ocr_pages_covered"] = covered
                        meta["ocr_pages_range"] = ocr_meta.get("ocr_pages_range", "")
                        doc_cache.put(
                            url=clean_url,
                            content_sha256=csha,
                            doc_type="pdf_ocr",
                            extracted_text=merged_text,
                            metadata=meta,
                            etag=etag_val,
                        )
                        excerpts = extract_matching_excerpts_from_text(
                            merged_text,
                            target_terms,
                            max_excerpts=safe_max,
                            exact_word=exact_word,
                            column_filter=column_filter,
                        )
                        return {
                            "ok": True,
                            "url": clean_url,
                            "doc_type": "pdf_ocr",
                            "total_pages": meta.get("total_pages", 0),
                            "sheets": meta.get("sheets", []),
                            "scanned_pages_detected": bool(meta.get("scanned_pages_detected")),
                            "ocr_used": True,
                            "ocr_model": meta.get("ocr_model", ""),
                            "ocr_pages_covered": covered,
                            "header_hint": meta.get("header_hint", ""),
                            "column_headers": meta.get("column_headers", []),
                            "excerpts": excerpts,
                            "cache_hit": False,
                            "served_from_stale_cache": False,
                        }

                doc_cache.link_url_to_existing_content(
                    url=clean_url,
                    content_sha256=csha,
                    doc_type=existing_content["doc_type"],
                    etag=etag_val,
                )
                excerpts = extract_matching_excerpts_from_text(
                    merged_text,
                    target_terms,
                    max_excerpts=safe_max,
                    exact_word=exact_word,
                    column_filter=column_filter,
                )
                return {
                    "ok": True,
                    "url": clean_url,
                    "doc_type": existing_content["doc_type"],
                    "total_pages": meta.get("total_pages", 0),
                    "sheets": meta.get("sheets", []),
                    "scanned_pages_detected": bool(meta.get("scanned_pages_detected")),
                    "ocr_used": bool(meta.get("ocr_used")),
                    "ocr_pages_covered": covered,
                    "header_hint": meta.get("header_hint", ""),
                    "column_headers": meta.get("column_headers", []),
                    "excerpts": excerpts,
                    "cache_hit": True,
                    "served_from_stale_cache": False,
                }

        ctype = resp.headers.get("content-type", "").lower()
        low_path = clean_url.lower().split("?")[0]
        if "pdf" in ctype or low_path.endswith(".pdf") or raw[:4] == b"%PDF":
            if doc_cache is not None:
                full_text, meta = _extract_full_text_from_pdf(raw)
                doc_kind = "pdf"
                # Chunked Gemini PDF OCR fallback when PDF is image-scanned (handles 30-50+ page scans)
                if meta.get("scanned_pages_detected") and db_path is not None:
                    try:
                        ocr_txt, ocr_meta = await _ocr_pdf_chunked_gemini(
                            raw,
                            target_terms,
                            db_path,
                            start_page=int(start_page or 1),
                            end_page=end_page,
                            max_ocr_pages=safe_ocr_pages,
                            client=client,
                        )
                        if ocr_txt:
                            full_text = ocr_txt
                            doc_kind = "pdf_ocr"
                            meta["doc_type"] = "pdf_ocr"
                            meta["ocr_used"] = True
                            meta["ocr_model"] = ocr_meta.get("ocr_model", "")
                            meta["ocr_pages_range"] = ocr_meta.get("ocr_pages_range", "")
                            meta["ocr_chunks"] = ocr_meta.get("ocr_chunks", 0)
                            if ocr_meta.get("ocr_range_pair"):
                                meta["ocr_pages_covered"] = _merge_ocr_page_ranges(
                                    meta.get("ocr_pages_covered", []),
                                    ocr_meta["ocr_range_pair"],
                                )
                    except Exception:
                        pass
                if full_text and (not meta.get("scanned_pages_detected") or meta.get("ocr_used")):
                    doc_cache.put(
                        url=clean_url,
                        content_sha256=csha,
                        doc_type=doc_kind,
                        extracted_text=full_text,
                        metadata=meta,
                        etag=etag_val,
                    )
                excerpts = extract_matching_excerpts_from_text(
                    full_text,
                    target_terms,
                    max_excerpts=safe_max,
                    exact_word=exact_word,
                    column_filter=column_filter,
                )
                return {"ok": True, "url": clean_url, **meta, "doc_type": doc_kind, "excerpts": excerpts, "cache_hit": False}
            parsed = extract_matching_rows_from_pdf(raw, target_terms, max_excerpts=safe_max)
            return {"ok": True, "url": clean_url, **parsed, "cache_hit": False}
        if "spreadsheet" in ctype or low_path.endswith(".xlsx") or raw[:2] == b"PK":
            if doc_cache is not None:
                full_text, meta = _extract_full_text_from_xlsx(raw)
                if full_text:
                    doc_cache.put(
                        url=clean_url,
                        content_sha256=csha,
                        doc_type="xlsx",
                        extracted_text=full_text,
                        metadata=meta,
                        etag=etag_val,
                    )
                excerpts = extract_matching_excerpts_from_text(
                    full_text,
                    target_terms,
                    max_excerpts=safe_max,
                    exact_word=exact_word,
                    column_filter=column_filter,
                )
                return {"ok": True, "url": clean_url, **meta, "excerpts": excerpts, "cache_hit": False}
            parsed = extract_matching_rows_from_xlsx(raw, target_terms, max_excerpts=safe_max)
            return {"ok": True, "url": clean_url, **parsed, "cache_hit": False}
        return {"ok": False, "url": clean_url, "error": "Not a PDF/XLSX binary", "excerpts": []}
    except Exception as exc:
        if stale_entry is not None:
            return _build_stale_fallback(stale_entry)
        return {
            "ok": False,
            "url": clean_url,
            "error": re.sub(r"\s+", " ", str(exc))[:160],
            "excerpts": [],
        }


_EMBEDDED_LINK_ATTR_RE = re.compile(
    r"""(?:href|src|data)\s*=\s*["']([^"'\s<>]{4,400})["']""",
    re.IGNORECASE,
)
_GDRIVE_FILE_RE = re.compile(
    r"https?://drive\.google\.com/file/d/([a-zA-Z0-9_-]{16,64})",
    re.IGNORECASE,
)
_ROSTER_DOB_RE = re.compile(r"\b(\d{1,2}[/\-.]\d{1,2}[/\-.](?:19[5-9]\d|20[0-2]\d))\b")
_ROSTER_CLASS_RE = re.compile(r"\b(\d{1,2}[A-Z]{1,3}\d{1,2}|(?:DH|K|CQ|CLC)\d{2}[A-Z]{2,5}\d{1,4})\b")
_ROSTER_FULLNAME_RE = re.compile(
    r"\b([A-ZÀ-Ỹ][a-zà-ỹ]+(?:[ \t]+[A-ZÀ-Ỹ][a-zà-ỹ]+){1,4})\b"
)


def extract_embedded_document_links(base_url: str, html_text: str, max_links: int = 5) -> list[str]:
    """Discover public PDF/XLSX/Drive document links embedded inside an HTML portal or article page."""
    from urllib.parse import urljoin, urlparse

    if not html_text:
        return []

    found: list[str] = []
    seen: set[str] = set()

    # 1. Direct href/src/data links inside <a>, <iframe>, <embed>, <object>
    for raw_ref in _EMBEDDED_LINK_ATTR_RE.findall(html_text):
        ref = raw_ref.strip().replace("&amp;", "&")
        if ref.startswith(("javascript:", "mailto:", "tel:", "#")):
            continue
        abs_url = urljoin(base_url, ref)
        parsed = urlparse(abs_url)
        if parsed.scheme not in ("http", "https"):
            continue
        host_low = (parsed.hostname or "").lower()
        if host_low in ("localhost", "127.0.0.1", "0.0.0.0", "::1") or host_low.startswith(("10.", "192.168.")):
            continue

        # Convert Google Drive viewer links inside iframes/anchors into direct public download URLs
        gd_m = _GDRIVE_FILE_RE.search(abs_url)
        if gd_m:
            abs_url = f"https://drive.google.com/uc?export=download&id={gd_m.group(1)}"
        elif not is_inspectable_document_url(abs_url):
            continue

        if abs_url not in seen:
            seen.add(abs_url)
            found.append(abs_url)
            if len(found) >= max_links:
                break

    # 2. Fallback scan for bare Google Drive file links in scripts/JSON blobs
    if len(found) < max_links:
        for fid in _GDRIVE_FILE_RE.findall(html_text):
            dl_url = f"https://drive.google.com/uc?export=download&id={fid}"
            if dl_url not in seen:
                seen.add(dl_url)
                found.append(dl_url)
                if len(found) >= max_links:
                    break

    return found


_ROSTER_IMAGE_URL_RE = re.compile(
    r"https?://[^\s\"'<>]+\.(?:png|jpg|jpeg|webp)(?:\?[^\s\"'<>]*)?",
    re.IGNORECASE,
)
_ROSTER_CLASS_IMG_HINT_RE = re.compile(
    r"(?:^|[/_-])((?:10|11|12|[6-9])[a-z]{1,3}\d{0,2})(?:[_.-]|$)",
    re.IGNORECASE,
)


def extract_roster_image_links(
    base_url: str,
    html_text: str,
    grade_hint: Optional[int] = None,
    max_images: int = 16,
) -> list[str]:
    """Extract class-roster slide images (e.g. `12a10_...png` on *.hcm.edu.vn portals) while filtering out banners/logos."""
    if not html_text:
        return []
    raw_urls = _ROSTER_IMAGE_URL_RE.findall(html_text)
    candidates: list[str] = []
    seen: set[str] = set()
    skip_markers = (
        "advertising",
        "anh_dai_dien",
        "logohcm",
        "logo",
        "banner",
        "bia-web",
        "bia_web",
        "icon",
        "favicon",
        "avatar",
        "share",
        "vlib.png",
        "cosodulieunganh",
    )
    class_matched: list[str] = []
    other_matched: list[str] = []
    for u in raw_urls:
        clean_u = u.strip().rstrip("\"',;)")
        low_u = clean_u.lower()
        if any(sk in low_u for sk in skip_markers):
            continue
        base_path = low_u.split("?")[0]
        if base_path in seen:
            continue
        fname = base_path.rsplit("/", 1)[-1]
        m_cls = _ROSTER_CLASS_IMG_HINT_RE.search(fname)
        is_generic_roster_img = any(
            k in low_u for k in ("uploadimages/news", "tailen/anh", "danh-sach", "ds-")
        )
        if not m_cls and not is_generic_roster_img:
            continue
        if grade_hint is not None:
            if m_cls:
                if not m_cls.group(1).startswith(str(grade_hint)):
                    continue
                seen.add(base_path)
                class_matched.append(clean_u.split("?")[0])
                continue
            # Skip non-class cover thumbnails when we already have explicit class-named images
            seen.add(base_path)
            other_matched.append(clean_u.split("?")[0])
            continue
        seen.add(base_path)
        if m_cls:
            class_matched.append(clean_u.split("?")[0])
        else:
            other_matched.append(clean_u.split("?")[0])
    ordered = class_matched if class_matched else other_matched
    return ordered[:max_images]


async def scan_roster_portal_page(
    url: str,
    target_terms: list[str],
    birth_year: Optional[int] = None,
    db_path: Optional[Any] = None,
    timeout: float = 10.0,
    max_ocr_images: int = 12,
    client: Optional[httpx.AsyncClient] = None,
) -> dict[str, Any]:
    """Deep-inspect a school/org roster HTML portal page across ALL 3 formats:
    1. Inline HTML tables (like THCS Nguyen Gia Thieu's 1.6 MB HTML table)
    2. Embedded PDF/XLSX/Google Drive attachments
    3. Embedded class-roster slide images (`12a10.png`...) via batched Gemini Vision OCR!
    """
    import base64
    from app.connectors.web_fetcher import clean_html_to_text

    clean_url = (url or "").strip()
    out: dict[str, Any] = {
        "ok": False,
        "url": clean_url,
        "title": "",
        "attachments": [],
        "html_excerpts": [],
        "ocr_excerpts": [],
        "scanned_image_count": 0,
        "cache_hits": 0,
    }
    if not clean_url.startswith(("http://", "https://")):
        return out

    doc_cache = DocumentCache(db_path) if db_path is not None else None
    html_body = ""
    title = ""
    clean_txt = ""
    final_url = clean_url
    cached_img_urls_all: list[str] = []

    # 0. Pre-network URL cache lookup for the portal HTML page
    cached_portal = doc_cache.get_by_url(clean_url, allow_stale=False) if doc_cache is not None else None
    stale_portal = (
        doc_cache.get_by_url(clean_url, allow_stale=True)
        if (doc_cache is not None and cached_portal is None)
        else None
    )

    async def _get(c: httpx.AsyncClient, u: str, extra_headers: Optional[dict[str, str]] = None) -> httpx.Response:
        hdrs = {"User-Agent": "Dupin-ResearchBot/2.0 (+public-osint)"}
        if extra_headers:
            hdrs.update(extra_headers)
        return await c.get(u, headers=hdrs, follow_redirects=True)

    try:
        if cached_portal is not None:
            meta = cached_portal.get("metadata") or {}
            title = str(meta.get("title") or "")
            clean_txt = cached_portal["extracted_text"]
            out["ok"] = True
            out["title"] = title
            out["attachments"] = list(meta.get("attachments") or [])
            cached_img_urls_all = list(meta.get("image_urls") or [])
            out["cache_hits"] += 1
        else:
            extra_h = {"If-None-Match": stale_portal["etag"]} if (stale_portal and stale_portal.get("etag")) else None
            resp = None
            try:
                if client is not None:
                    resp = await _get(client, clean_url, extra_h)
                else:
                    async with httpx.AsyncClient(timeout=timeout, verify=False) as temp_c:
                        resp = await _get(temp_c, clean_url, extra_h)
            except Exception:
                resp = None

            if resp is not None and resp.status_code == 200:
                html_body = resp.text[:2_500_000]
                final_url = str(resp.url)
                title, clean_txt, _ = clean_html_to_text(html_body)
                out["ok"] = True
                out["title"] = title
                out["attachments"] = extract_embedded_document_links(final_url, html_body, max_links=5)
                cached_img_urls_all = extract_roster_image_links(final_url, html_body, grade_hint=None, max_images=32)
                if doc_cache is not None and clean_txt.strip():
                    doc_cache.put(
                        url=clean_url,
                        content_sha256=hash_bytes(html_body.encode("utf-8", errors="ignore")),
                        doc_type="html_table",
                        extracted_text=clean_txt,
                        metadata={
                            "title": title,
                            "attachments": out["attachments"],
                            "image_urls": cached_img_urls_all,
                            "column_headers": detect_column_headers_from_lines(clean_txt.splitlines()),
                        },
                        etag=resp.headers.get("etag", ""),
                    )
            elif stale_portal is not None and (
                resp is None or resp.status_code in (304, 403, 429, 500, 502, 503, 504)
            ):
                meta = stale_portal.get("metadata") or {}
                title = str(meta.get("title") or "")
                clean_txt = stale_portal["extracted_text"]
                out["ok"] = True
                out["title"] = title
                out["attachments"] = list(meta.get("attachments") or [])
                cached_img_urls_all = list(meta.get("image_urls") or [])
                out["cache_hits"] += 1
            else:
                return out

        # 1. Check inline HTML tables directly for target_terms
        norm_txt = normalize_text(clean_txt)
        for term in target_terms:
            nt = normalize_text(term)
            if not nt or len(nt) < 4:
                continue
            pos = norm_txt.find(nt)
            if pos >= 0:
                raw_pos = clean_txt.lower().find(term.lower())
                anchor = raw_pos if raw_pos >= 0 else min(pos, max(0, len(clean_txt) - 1))
                snippet_line = clean_txt[max(0, anchor - 90) : anchor + 170].strip()
                out["html_excerpts"].append(
                    {
                        "page": 1,
                        "matched_terms": [term],
                        "line": snippet_line,
                        "context": snippet_line,
                    }
                )
                break

        # 2. If no inline HTML text hit and no PDF/XLSX attachment, inspect embedded class-roster images via cached Vision OCR!
        if not out["html_excerpts"] and not out["attachments"] and db_path is not None:
            grade_hint: Optional[int] = None
            yr_m = re.search(r"(20\d{2})\s*[-–]\s*(20\d{2})", f"{title} {clean_url}")
            if birth_year and yr_m:
                start_yr = int(yr_m.group(1))
                est_grade = start_yr - int(birth_year) - 5  # e.g., 2024 - 2007 - 5 = 12
                if 6 <= est_grade <= 12:
                    grade_hint = est_grade

            if html_body:
                img_urls = extract_roster_image_links(final_url, html_body, grade_hint=grade_hint, max_images=max_ocr_images)
                if not img_urls and grade_hint is not None:
                    img_urls = extract_roster_image_links(final_url, html_body, grade_hint=None, max_images=max_ocr_images)
            else:
                if grade_hint is not None:
                    img_urls = [
                        u
                        for u in cached_img_urls_all
                        if (_ROSTER_CLASS_IMG_HINT_RE.search(u.rsplit("/", 1)[-1]) or None)
                        and _ROSTER_CLASS_IMG_HINT_RE.search(u.rsplit("/", 1)[-1]).group(1).startswith(str(grade_hint))
                    ][:max_ocr_images] or cached_img_urls_all[:max_ocr_images]
                else:
                    img_urls = cached_img_urls_all[:max_ocr_images]

            if img_urls:
                from app.core.key_pool import IntegrationStore, is_zero_cloud_ai_mode
                from app.core.llm_provider import GeminiProvider

                int_store = IntegrationStore(db_path)
                zero_cloud_mode = is_zero_cloud_ai_mode(int_store.get_local_config().active_mode)
                pool_api_keys: list[str] = []
                if not zero_cloud_mode:
                    active_keys = [k for k in int_store.list_keys("gemini") if k.get("enabled")]
                    seen_k_ids: set[str] = set()
                    for _ in range(max(1, len(active_keys))):
                        ko = int_store.acquire_key("gemini")
                        if ko and ko["id"] not in seen_k_ids and ko.get("api_key"):
                            seen_k_ids.add(ko["id"])
                            pool_api_keys.append(ko["api_key"])

                transcribe_prompt = (
                    "Transcribe ALL student rows visible in this class roster image as plain text, "
                    "one row per line using '|' between columns (e.g. Class | STT | Full Name | DOB | Gender). "
                    "Put the table column header row on line 1. Reply ONLY with the plain-text table rows."
                )

                def _match_ocr_text(img_u: str, ocr_text: str) -> Optional[dict[str, Any]]:
                    matches = extract_matching_excerpts_from_text(ocr_text, target_terms, max_excerpts=1)
                    if not matches:
                        return None
                    fname = img_u.rsplit("/", 1)[-1]
                    hit_line = matches[0]["line"]
                    return {
                        "page": 1,
                        "matched_terms": matches[0]["matched_terms"],
                        "line": f"[{fname}] {hit_line}",
                        "context": f"Ảnh danh sách lớp ({img_u}): {hit_line}",
                        "image_url": img_u,
                    }

                async def _ocr_one(idx: int, img_u: str) -> Optional[dict[str, Any]]:
                    # 2a. Check URL cache first -> 0 network, 0 Vision API tokens!
                    if doc_cache is not None:
                        cached_img = doc_cache.get_by_url(img_u, allow_stale=True)
                        if cached_img is not None:
                            out["cache_hits"] += 1
                            return _match_ocr_text(img_u, cached_img["extracted_text"])

                    if not pool_api_keys:
                        return None
                    api_key = pool_api_keys[idx % len(pool_api_keys)]
                    try:
                        async with httpx.AsyncClient(timeout=15.0, verify=False) as ic:
                            ir = await ic.get(img_u, follow_redirects=True)
                            if ir.status_code != 200 or len(ir.content) < 4000 or len(ir.content) > 4_000_000:
                                return None
                            img_sha = hash_bytes(ir.content)
                            # 2b. Check content_sha256 cache -> reuse OCR across duplicate URLs!
                            if doc_cache is not None:
                                dup_ocr = doc_cache.get_by_content_hash(img_sha)
                                if dup_ocr is not None:
                                    doc_cache.link_url_to_existing_content(
                                        url=img_u,
                                        content_sha256=img_sha,
                                        doc_type="vision_ocr",
                                        etag=ir.headers.get("etag", ""),
                                    )
                                    out["cache_hits"] += 1
                                    return _match_ocr_text(img_u, dup_ocr["extracted_text"])

                            b64 = base64.b64encode(ir.content).decode("ascii")
                            mime = ir.headers.get("content-type", "image/png").split(";")[0].strip() or "image/png"
                            ans = await GeminiProvider(api_key, "gemini-3.5-flash-lite", timeout=25.0).analyze_image_and_text(
                                transcribe_prompt, b64, mime_type=mime
                            )
                            ans_clean = (ans or "").strip()
                            if ans_clean and len(ans_clean) >= 12:
                                if doc_cache is not None:
                                    doc_cache.put(
                                        url=img_u,
                                        content_sha256=img_sha,
                                        doc_type="vision_ocr",
                                        extracted_text=ans_clean,
                                        metadata={
                                            "parent_portal_url": clean_url,
                                            "column_headers": detect_column_headers_from_lines(ans_clean.splitlines()),
                                        },
                                        etag=ir.headers.get("etag", ""),
                                    )
                                return _match_ocr_text(img_u, ans_clean)
                    except Exception:
                        return None
                    return None

                sem = asyncio.Semaphore(min(6, max(2, len(pool_api_keys) * 2 if pool_api_keys else 4)))

                async def _guarded(idx: int, u_item: str) -> Optional[dict[str, Any]]:
                    async with sem:
                        return await _ocr_one(idx, u_item)

                ocr_results = await asyncio.gather(*(_guarded(i, u) for i, u in enumerate(img_urls)), return_exceptions=True)
                out["scanned_image_count"] = len(img_urls)
                for r_item in ocr_results:
                    if isinstance(r_item, dict):
                        out["ocr_excerpts"].append(r_item)
        return out
    except Exception:
        return out


async def fetch_page_and_find_attachments(
    url: str,
    timeout: float = 8.0,
    max_links: int = 4,
    client: Optional[httpx.AsyncClient] = None,
) -> list[str]:
    """Fetch a public HTML page (e.g., school/org roster article) and extract embedded PDF/XLSX links."""
    clean_url = (url or "").strip()
    if not clean_url.startswith(("http://", "https://")):
        return []
    if is_inspectable_document_url(clean_url):
        return [clean_url]

    async def _get(c: httpx.AsyncClient) -> httpx.Response:
        return await c.get(
            clean_url,
            headers={"User-Agent": "Dupin-ResearchBot/2.0 (+public-osint)"},
            follow_redirects=True,
        )

    try:
        if client is not None:
            resp = await _get(client)
        else:
            async with httpx.AsyncClient(timeout=timeout, verify=False) as temp_client:
                resp = await _get(temp_client)
        if resp.status_code != 200:
            return []
        ctype = resp.headers.get("content-type", "").lower()
        if "pdf" in ctype or "spreadsheet" in ctype:
            return [clean_url]
        if "html" not in ctype and "text" not in ctype:
            return []
        html_body = resp.text[:1_500_000]
        return extract_embedded_document_links(str(resp.url), html_body, max_links=max_links)
    except Exception:
        return []


def extract_roster_candidates_from_excerpts(
    excerpts: list[dict[str, Any]],
    partial_name: str,
) -> list[dict[str, Any]]:
    """Expand partial names into structured candidate identities from matched PDF/XLSX table rows.

    Example row: '12A13 13 Trần Thị Minh Ngọc 18/12/2007' matched by 'Minh Ngọc'
    -> {'full_name': 'Trần Thị Minh Ngọc', 'birth_date': '18/12/2007', 'class_code': '12A13', ...}
    """
    partial_norm = normalize_text(partial_name)
    if not partial_norm:
        return []

    candidates: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, str]] = set()

    for ex in excerpts:
        line = str(ex.get("line") or "").strip()
        if not line:
            continue

        # Find the capitalized name span in this row that matches the partial target name
        # using structured matching (Type A Surname+Given, Type B Middle+Given, and AMBIGUOUS_SURNAME_MIDDLE union!)
        from app.pipeline.query_planner import match_candidate_name_structured

        best_full_name = ""
        for m in _ROSTER_FULLNAME_RE.finditer(line):
            cand = m.group(1).strip()
            cand_norm = normalize_text(cand)
            if len(cand.split()) >= 2 and (
                partial_norm in cand_norm
                or match_candidate_name_structured(cand, partial_name)["matched"]
            ):
                if len(cand) > len(best_full_name):
                    best_full_name = cand

        if not best_full_name:
            continue

        dob_m = _ROSTER_DOB_RE.search(line)
        birth_date = ""
        birth_year: Optional[int] = None
        if dob_m:
            raw_d = dob_m.group(1)
            parts = re.split(r"[/\-.]", raw_d)
            if len(parts) == 3 and all(p.isdigit() for p in parts):
                d_i, m_i, y_i = int(parts[0]), int(parts[1]), int(parts[2])
                if 1 <= d_i <= 31 and 1 <= m_i <= 12:
                    birth_date = f"{d_i:02d}/{m_i:02d}/{y_i}"
                    birth_year = y_i

        cls_m = _ROSTER_CLASS_RE.search(line)
        class_code = cls_m.group(1) if cls_m else ""

        sid_m = re.search(r"\b(\d{7,12})\b", line)
        student_id = sid_m.group(1) if sid_m else ""

        dedup_key = (normalize_text(best_full_name), birth_date or class_code)
        if dedup_key in seen_keys:
            continue
        seen_keys.add(dedup_key)

        candidates.append(
            {
                "full_name": best_full_name,
                "birth_date": birth_date,
                "birth_year": birth_year,
                "class_code": class_code,
                "student_id": student_id,
                "page": ex.get("page"),
                "row_line": line[:240],
            }
        )

    return candidates


async def fetch_page_structured(
    url: str,
    target_terms: Optional[list[str]] = None,
    *,
    exact_word: bool = False,
    max_excerpts: int = 12,
    timeout: float = 20.0,
) -> dict[str, Any]:
    """Fetch a public webpage with browser headers + legacy SSL fallback and extract:
    1) Clean visible text excerpts around target_terms (or page head if no terms),
    2) HTML tables (rows of cells),
    3) Embedded downloadable document links (.pdf, .xlsx, .xls, .docx),
    4) Embedded <script> JSON snippets matching target_terms (ideal for procurement portals like dauthau.asia/medibase.vn).
    """
    clean_url = (url or "").strip()
    if not clean_url.startswith(("http://", "https://")):
        return {"ok": False, "url": clean_url, "error": "Unsupported URL scheme"}

    terms = [str(t).strip() for t in (target_terms or []) if str(t).strip()]
    safe_max = max(1, min(int(max_excerpts or 12), 40))
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        ),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "vi-VN,vi;q=0.9,en-US;q=0.8,en;q=0.7",
    }

    try:
        try:
            async with httpx.AsyncClient(timeout=timeout, verify=False, max_redirects=10) as client:
                resp = await client.get(clean_url, headers=headers, follow_redirects=True)
        except Exception as ssl_exc:
            if "dh_key_too_small" in str(ssl_exc).lower() or "ssl" in str(ssl_exc).lower():
                async with httpx.AsyncClient(
                    timeout=timeout, verify=_make_legacy_ssl_context(), max_redirects=10
                ) as client:
                    resp = await client.get(clean_url, headers=headers, follow_redirects=True)
            else:
                raise
    except Exception as exc:
        return {"ok": False, "url": clean_url, "error": str(exc)[:260]}

    if resp.status_code != 200:
        return {"ok": False, "url": str(resp.url), "status_code": resp.status_code, "error": f"HTTP {resp.status_code}"}

    raw_html = resp.text[:3_000_000]
    final_url = str(resp.url)
    title_m = re.search(r"<title[^>]*>(.*?)</title>", raw_html, flags=re.I | re.S)
    title = html_lib.unescape(re.sub(r"\s+", " ", title_m.group(1))).strip() if title_m else ""

    # 1. Extract downloadable document links (.pdf, .xlsx, .xls, .docx)
    doc_links: list[str] = []
    seen_links: set[str] = set()
    for m in re.finditer(r'(?:href|src)=["\']([^"\']+?\.(?:pdf|xlsx|xls|docx)(?:\?[^"\']*)?)["\']', raw_html, flags=re.I):
        abs_u = urljoin(final_url, html_lib.unescape(m.group(1).strip()).replace("\\", "/"))
        if abs_u not in seen_links:
            seen_links.add(abs_u)
            doc_links.append(abs_u)
            if len(doc_links) >= 25:
                break

    # 2. Extract embedded <script> JSON snippets matching target_terms
    script_json_hits: list[str] = []
    if terms:
        tokens = _build_search_tokens(terms)
        for sm in re.finditer(r"<script[^>]*>(.*?)</script>", raw_html, flags=re.I | re.S):
            body = sm.group(1)
            if len(body) < 40:
                continue
            body_low = body.lower()
            body_norm = normalize_text(body[:200_000])
            for orig, norm_t in tokens:
                if _term_matches_text(orig, norm_t, body_low, body_norm, exact_word=exact_word):
                    pos = body_low.find(orig.lower())
                    if pos < 0:
                        pos = 0
                    snippet = re.sub(r"\s+", " ", body[max(0, pos - 350) : pos + 1400]).strip()
                    script_json_hits.append(snippet)
                    break
            if len(script_json_hits) >= 6:
                break

    # 3. Extract HTML tables (rows of cell values, filtered by target_terms if provided)
    tables_out: list[list[str]] = []
    tokens = _build_search_tokens(terms) if terms else []
    for tr_m in re.finditer(r"<tr[^>]*>(.*?)</tr>", raw_html, flags=re.I | re.S):
        cells = [
            html_lib.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", c))).strip()
            for c in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", tr_m.group(1), flags=re.I | re.S)
        ]
        cells = [c for c in cells if c]
        if not cells:
            continue
        row_str = " | ".join(cells)
        if tokens:
            r_low = row_str.lower()
            r_norm = normalize_text(row_str)
            if not any(_term_matches_text(o, nt, r_low, r_norm, exact_word=exact_word) for o, nt in tokens):
                continue
        tables_out.append(cells[:16])
        if len(tables_out) >= safe_max:
            break

    # 4. Clean visible text excerpts
    no_scripts = re.sub(r"<script[^>]*>.*?</script>|<style[^>]*>.*?</style>", " ", raw_html, flags=re.I | re.S)
    visible = html_lib.unescape(re.sub(r"<[^>]+>", "\n", no_scripts))
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in visible.splitlines() if ln.strip()]
    clean_text = "\n".join(lines)
    if terms:
        excerpts = extract_matching_excerpts_from_text(clean_text, terms, max_excerpts=safe_max, exact_word=exact_word)
    else:
        excerpts = [{"page": 1, "matched_terms": [], "line": ln[:400], "context": ln[:400]} for ln in lines[:safe_max]]

    return {
        "ok": True,
        "url": final_url,
        "title": title,
        "text_length": len(clean_text),
        "document_links": doc_links,
        "table_rows": tables_out,
        "script_json_hits": script_json_hits,
        "excerpts": excerpts,
    }
