"""Dupin Classified Intelligence Dossier PDF Exporter (AI-Synthesized + ReportLab Unicode).

Generates authentic, print-grade Classified Intelligence Case Files (`Hồ sơ Tin Mật`):
- Uses the user's configured Gemini API Key Pool (with automatic key rotation & model fallback)
  to synthesize raw dossier facts, chat reports, 8D Knowledge Graph entities/edges, and deep-read
  excerpts into a structured Intelligence Brief with clickable `[SRC-XX]` provenance links.
- Respects `is_zero_cloud_ai_mode()` and falls back gracefully to deterministic local synthesis
  when no Cloud AI key is configured or reachable.
- Renders a strict Intelligence Dossier PDF (A4, Unicode Vietnamese Serif + Monospace typography,
  crimson classification banners, double-rule official memo header, red verification stamp box,
  subtle diagonal watermark, structured tables, and clickable source hyperlinks).
"""

from __future__ import annotations

import io
import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional
from xml.sax.saxutils import escape as xml_escape

import httpx
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    HRFlowable,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from app.core.exporters import redact_pii
from app.core.key_pool import IntegrationStore, is_zero_cloud_ai_mode
from app.core.schemas import GraphSnapshot

# Color palette — Strict Intelligence Dossier (Ink Black, Slate Hairline, Crimson Stamp, Navy Link)
INK_BLACK = colors.HexColor("#111111")
CHARCOAL = colors.HexColor("#2B2B2B")
MUTED_GRAY = colors.HexColor("#555555")
BORDER_DARK = colors.HexColor("#222222")
BORDER_LIGHT = colors.HexColor("#CCCCCC")
BG_PAPER_TINT = colors.HexColor("#F6F6F2")
BG_HEADER_ROW = colors.HexColor("#1C1F24")
CRIMSON = colors.HexColor("#8B0000")
CRIMSON_TINT = colors.HexColor("#FDF4F4")
LINK_NAVY = colors.HexColor("#0B4F8A")
WATERMARK_GRAY = colors.HexColor("#EEEEEE")

_FONTS_REGISTERED = False
_SERIF = "Helvetica"
_SERIF_BOLD = "Helvetica-Bold"
_SERIF_ITALIC = "Helvetica-Oblique"
_MONO = "Courier"
_MONO_BOLD = "Courier-Bold"


def _register_unicode_fonts() -> tuple[str, str, str, str, str]:
    """Register Unicode Vietnamese-capable Serif & Monospace TTF fonts (Linux DejaVu or Windows Times/Courier)."""
    global _FONTS_REGISTERED, _SERIF, _SERIF_BOLD, _SERIF_ITALIC, _MONO, _MONO_BOLD
    if _FONTS_REGISTERED:
        return _SERIF, _SERIF_BOLD, _SERIF_ITALIC, _MONO, _MONO_BOLD

    candidates = [
        # Linux / Docker (fonts-dejavu-core): DejaVuSerif + DejaVuSans have 100% Vietnamese glyph coverage
        (
            "DupinSerif",
            "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Italic.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        ),
        # Windows native Times New Roman + Courier New (100% Vietnamese Unicode coverage)
        (
            "DupinSerifWin",
            "C:/Windows/Fonts/times.ttf",
            "C:/Windows/Fonts/timesbd.ttf",
            "C:/Windows/Fonts/timesi.ttf",
            "C:/Windows/Fonts/cour.ttf",
            "C:/Windows/Fonts/courbd.ttf",
        ),
        # Windows fallback Arial + Consolas
        (
            "DupinSansWin",
            "C:/Windows/Fonts/arial.ttf",
            "C:/Windows/Fonts/arialbd.ttf",
            "C:/Windows/Fonts/ariali.ttf",
            "C:/Windows/Fonts/consola.ttf",
            "C:/Windows/Fonts/consolab.ttf",
        ),
    ]

    for prefix, reg, bold, ital, mono, mono_b in candidates:
        if Path(reg).exists() and Path(bold).exists():
            try:
                pdfmetrics.registerFont(TTFont(f"{prefix}", reg))
                pdfmetrics.registerFont(TTFont(f"{prefix}-Bold", bold))
                _SERIF = f"{prefix}"
                _SERIF_BOLD = f"{prefix}-Bold"
                if Path(ital).exists():
                    pdfmetrics.registerFont(TTFont(f"{prefix}-Italic", ital))
                    _SERIF_ITALIC = f"{prefix}-Italic"
                else:
                    _SERIF_ITALIC = _SERIF
                if Path(mono).exists():
                    pdfmetrics.registerFont(TTFont(f"{prefix}-Mono", mono))
                    _MONO = f"{prefix}-Mono"
                else:
                    _MONO = _SERIF
                if Path(mono_b).exists():
                    pdfmetrics.registerFont(TTFont(f"{prefix}-MonoBold", mono_b))
                    _MONO_BOLD = f"{prefix}-MonoBold"
                else:
                    _MONO_BOLD = _SERIF_BOLD
                _FONTS_REGISTERED = True
                return _SERIF, _SERIF_BOLD, _SERIF_ITALIC, _MONO, _MONO_BOLD
            except Exception:
                continue

    _FONTS_REGISTERED = True
    return _SERIF, _SERIF_BOLD, _SERIF_ITALIC, _MONO, _MONO_BOLD


def _build_source_registry(
    snapshot: GraphSnapshot,
    dossier_items: list[dict[str, Any]],
    chat_messages: list[dict[str, Any]],
    deep_docs: list[dict[str, Any]],
    clean_fn: Any,
    verified_only: bool = False,
) -> tuple[list[dict[str, str]], dict[str, str]]:
    """Collect deduplicated verified source URLs and assign stable `[SRC-01]`..`[SRC-NN]` codes."""
    registry: list[dict[str, str]] = []
    url_to_code: dict[str, str] = {}
    verified_urls = {
        str(it.get("source_url") or "").strip().rstrip("/").lower()
        for it in dossier_items
        if it.get("source_url")
    }

    def _add(url: str, title: str = "") -> Optional[str]:
        u = str(url or "").strip()
        if not u.startswith(("http://", "https://")):
            return None
        key = u.rstrip("/").lower()
        if key in url_to_code:
            return url_to_code[key]
        code = f"SRC-{len(registry) + 1:02d}"
        url_to_code[key] = code
        registry.append(
            {
                "code": code,
                "url": clean_fn(u),
                "raw_url": u,
                "title": clean_fn(title.strip() or u[:90]),
            }
        )
        return code

    for it in dossier_items:
        _add(it.get("source_url", ""), f"{it.get('field_key', '')}: {str(it.get('field_value', ''))[:70]}")

    for msg in chat_messages:
        payload = msg.get("payload") or {}
        if isinstance(payload, dict):
            for s in payload.get("sources") or []:
                if isinstance(s, dict):
                    _add(s.get("url", ""), s.get("title", ""))

    for d in deep_docs:
        _add(d.get("url", ""), d.get("title", ""))

    for n in snapshot.nodes:
        for c in n.claims:
            c_key = str(c.source_url or "").strip().rstrip("/").lower()
            if verified_only and c_key not in verified_urls:
                continue
            _add(c.source_url, f"{n.label} — {c.key}")
    for e in snapshot.edges:
        e_key = str(e.source_url or "").strip().rstrip("/").lower()
        if verified_only and e_key and e_key not in verified_urls:
            continue
        _add(e.source_url, f"{e.relation}")

    return registry, url_to_code


def _extract_json_object(raw_text: str) -> Optional[dict[str, Any]]:
    """Robustly extract a JSON object from an LLM response (handles markdown code fences)."""
    txt = (raw_text or "").strip()
    if not txt:
        return None
    m_fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", txt, flags=re.DOTALL | re.IGNORECASE)
    if m_fence:
        txt = m_fence.group(1).strip()
    else:
        start = txt.find("{")
        end = txt.rfind("}")
        if start != -1 and end > start:
            txt = txt[start : end + 1]
    try:
        parsed = json.loads(txt)
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        return None


def _build_fallback_brief(
    snapshot: GraphSnapshot,
    dossier_items: list[dict[str, Any]],
    chat_messages: list[dict[str, Any]],
    registry: list[dict[str, str]],
    url_to_code: dict[str, str],
    clean_fn: Any,
) -> dict[str, Any]:
    """Deterministic local intelligence brief when no Cloud AI key is available or Zero-Cloud Mode is active."""
    ws_name = clean_fn(snapshot.workspace.name)
    primary = [it for it in dossier_items if not str(it.get("subject_name") or "").strip()]
    related = [it for it in dossier_items if str(it.get("subject_name") or "").strip()]

    summary_lines = [
        f"Hồ sơ này tổng hợp toàn bộ dữ liệu công khai (Public OSINT) đã được xác thực cho chuyên đề \"{ws_name}\", "
        f"bao gồm {len(dossier_items)} mục hồ sơ đã ghim, {len(snapshot.nodes)} thực thể, {len(snapshot.edges)} liên kết "
        f"và {len(registry)} nguồn dẫn chứng độc lập."
    ]
    if primary:
        top_facts = "; ".join(f"{clean_fn(it['field_key'])}: {clean_fn(it['field_value'])}" for it in primary[:4])
        summary_lines.append(f"Các thông tin cốt lõi của mục tiêu chính đã xác thực gồm: {top_facts}.")
    if related:
        rel_names = sorted({clean_fn(it["subject_name"]) for it in related})
        summary_lines.append(f"Hồ sơ đồng thời ghi nhận {len(rel_names)} đối tượng liên quan: {', '.join(rel_names)}.")

    key_findings: list[dict[str, Any]] = []
    disambiguation: list[dict[str, str]] = []
    for it in dossier_items:
        fk = clean_fn(it.get("field_key", ""))
        fv = clean_fn(it.get("field_value", ""))
        src = str(it.get("source_url") or "").strip().rstrip("/").lower()
        code = url_to_code.get(src, "")
        if "loại trừ" in fk.lower() or "trùng tên" in fk.lower():
            disambiguation.append({"excluded_entity": fk, "reason": fv, "source_ref": code})
        else:
            subj = clean_fn(it.get("subject_name", ""))
            title = f"{subj} — {fk}" if subj else fk
            key_findings.append(
                {
                    "code": f"F-{len(key_findings) + 1:02d}",
                    "title": title,
                    "detail": fv,
                    "confidence": "ĐÃ XÁC THỰC",
                    "source_refs": [code] if code else [],
                }
            )

    return {
        "classification_code": "TỐI MẬT // LƯU HÀNH NỘI BỘ",
        "case_subject": ws_name,
        "confidence_rating": "CAO — XÁC THỰC ĐA NGUỒN" if len(registry) >= 3 else "TRUNG BÌNH",
        "executive_summary": summary_lines,
        "key_findings": key_findings[:12],
        "chronology": [],
        "disambiguation_notes": disambiguation,
        "analyst_assessment": (
            "Báo cáo được biên tập trực tiếp từ dữ liệu đã xác thực trong Dupin Knowledge Graph & Dossier "
            "(chế độ tổng hợp cục bộ, không gọi Cloud AI). Mọi nhận định đều gắn kèm mã nguồn [SRC-XX] để kiểm chứng độc lập."
        ),
        "_ai_engine": "Local Deterministic Synthesizer",
    }


def compile_unified_case_bundle(
    snapshot: GraphSnapshot,
    dossier_items: list[dict[str, Any]],
    chat_messages: list[dict[str, Any]],
    deep_docs: list[dict[str, Any]],
    redact: bool = False,
) -> dict[str, Any]:
    """Consolidate ALL investigation artifacts (entire chat history + MCP reports + Dossier + 8D Graph + Deep Docs)
    into a single unified JSON bundle ready for AI synthesis (via API key pool) or external MCP Agents.
    """
    clean = redact_pii if redact else (lambda x: str(x or ""))
    registry, url_to_code = _build_source_registry(snapshot, dossier_items, chat_messages, deep_docs, clean)
    tz_vn = timezone(timedelta(hours=7))
    now_vn = datetime.now(tz_vn)
    file_no = f"DPN-{now_vn.strftime('%Y%m%d')}-{snapshot.workspace.id[:8].upper()}"

    conversation_turns: list[dict[str, Any]] = []
    for idx, m in enumerate(chat_messages, 1):
        content = clean(str(m.get("content") or "")).strip()
        if not content:
            continue
        payload = m.get("payload") or {}
        turn_sources = []
        if isinstance(payload, dict):
            for s in payload.get("sources") or []:
                if isinstance(s, dict) and s.get("url"):
                    code = url_to_code.get(str(s["url"]).strip().rstrip("/").lower(), "")
                    turn_sources.append({"code": code, "title": clean(s.get("title", "")), "url": clean(s["url"])})
        conversation_turns.append(
            {
                "turn": idx,
                "role": m.get("role", "assistant"),
                "content": content,
                "sources": turn_sources,
            }
        )

    node_map = {n.id: n.label for n in snapshot.nodes}
    return {
        "file_no": file_no,
        "workspace_id": snapshot.workspace.id,
        "case_title": f"Hồ sơ Tổng hợp — {clean(snapshot.workspace.name)}",
        "workspace_name": clean(snapshot.workspace.name),
        "compiled_at": now_vn.strftime("%d/%m/%Y %H:%M UTC+7"),
        "redacted": redact,
        "stats": {
            "chat_turns": len(conversation_turns),
            "dossier_items": len(dossier_items),
            "entities": len(snapshot.nodes),
            "relationships": len(snapshot.edges),
            "deep_documents": len(deep_docs),
            "verified_sources": len(registry),
        },
        "dossier_items": [
            {
                "subject_name": clean(it.get("subject_name") or "") or "Mục tiêu chính",
                "subject_relation": clean(it.get("subject_relation") or ""),
                "field_key": clean(it.get("field_key", "")),
                "field_value": clean(it.get("field_value", "")),
                "source_code": url_to_code.get(str(it.get("source_url") or "").strip().rstrip("/").lower(), ""),
                "source_url": clean(it.get("source_url", "")),
            }
            for it in dossier_items
        ],
        "graph_entities": [
            {
                "label": clean(n.label),
                "type": n.type,
                "confidence": round(float(n.confidence), 2),
                "claims": [
                    {
                        "category": c.category.value,
                        "key": c.key,
                        "value": clean(str(c.value)),
                        "source_code": url_to_code.get(str(c.source_url or "").strip().rstrip("/").lower(), ""),
                    }
                    for c in n.claims
                    if c.key not in ("stylometry_vector", "temporal_activity_signature")
                ],
            }
            for n in snapshot.nodes
        ],
        "graph_relationships": [
            {
                "source": clean(node_map.get(e.source_id, e.source_id)),
                "relation": e.relation,
                "target": clean(node_map.get(e.target_id, e.target_id)),
                "evidence_quote": clean(e.evidence_quote),
                "source_code": url_to_code.get(str(e.source_url or "").strip().rstrip("/").lower(), ""),
            }
            for e in snapshot.edges
        ],
        "conversation_digest": conversation_turns,
        "deep_read_documents": deep_docs,
        "source_registry": registry,
    }


async def synthesize_ai_intelligence_brief(
    snapshot: GraphSnapshot,
    dossier_items: list[dict[str, Any]],
    chat_messages: list[dict[str, Any]],
    deep_docs: list[dict[str, Any]],
    db_path: Path,
    redact: bool = False,
) -> tuple[dict[str, Any], list[dict[str, str]], dict[str, str]]:
    """Use the user's configured Gemini API Key Pool to synthesize ALL investigation data into a Classified Intelligence Brief."""
    clean = redact_pii if redact else (lambda x: str(x or ""))
    registry, url_to_code = _build_source_registry(snapshot, dossier_items, chat_messages, deep_docs, clean)

    fallback = _build_fallback_brief(snapshot, dossier_items, chat_messages, registry, url_to_code, clean)
    if is_zero_cloud_ai_mode(db_path):
        return fallback, registry, url_to_code

    key_store = IntegrationStore(db_path)
    # Build grounded input packet consolidating ALL turns (user prompts + MCP/Deep-ReAct reports) + Dossier + 8D Graph
    dossier_lines = []
    for it in dossier_items[:40]:
        src_code = url_to_code.get(str(it.get("source_url") or "").strip().rstrip("/").lower(), "")
        subj = f"[{clean(it.get('subject_name', ''))}] " if it.get("subject_name") else "[Mục tiêu chính] "
        dossier_lines.append(f"- {subj}{clean(it.get('field_key', ''))}: {clean(it.get('field_value', ''))} ({src_code})")

    node_map = {n.id: n.label for n in snapshot.nodes}
    edge_lines = []
    for e in snapshot.edges[:30]:
        s_lbl = clean(node_map.get(e.source_id, e.source_id))
        t_lbl = clean(node_map.get(e.target_id, e.target_id))
        src_code = url_to_code.get(str(e.source_url or "").strip().rstrip("/").lower(), "")
        edge_lines.append(f"- {s_lbl} --[{e.relation}]--> {t_lbl} ({src_code}): {clean(e.evidence_quote[:160])}")

    # Consolidate ALL conversation turns chronologically (bounded cleanly to ~14,000 chars total)
    report_chunks: list[str] = []
    total_chars = 0
    for idx, m in enumerate(chat_messages, 1):
        role_lbl = "YÊU CẦU NGƯỜI DÙNG" if m.get("role") == "user" else "BÁO CÁO ĐIỀU TRA"
        txt = clean(str(m.get("content") or "")).strip()
        if not txt:
            continue
        snippet = txt[:3200]
        if total_chars + len(snippet) > 14000:
            break
        report_chunks.append(f"[Lượt {idx} · {role_lbl}]\n{snippet}")
        total_chars += len(snippet)

    source_catalog = "\n".join(f"[{r['code']}] {r['title']} -> {r['url']}" for r in registry[:40])

    prompt = f"""Bạn là Chuyên viên Phân tích Tình báo Nguồn mở (Senior OSINT Intelligence Analyst).
Nhiệm vụ: Biên tập toàn bộ dữ liệu đã xác thực dưới đây thành **HỒ SƠ TIN MẬT** bằng tiếng Việt chuẩn mực, lạnh lùng, khách quan, súc tích kiểu hồ sơ tình báo / điều tra tài chính chuyên nghiệp.

NGUYÊN TẮC BẮT BUỘC:
1. TUYỆT ĐỐI KHÔNG BỊA ĐẶT bất kỳ sự kiện, ngày tháng, con số hay cáo buộc nào không có trong dữ liệu đầu vào.
2. Mọi phát hiện và mốc thời gian PHẢI gắn đúng mã nguồn `[SRC-XX]` lấy từ DANH MỤC NGUỒN bên dưới.
3. TUYỆT ĐỐI KHÔNG dùng emoji, KHÔNG viết kiểu quảng cáo/AI sáo rỗng. Văn phong hành chính — tình báo sắc bén, trung lập pháp lý.
4. Trả về DUY NHẤT một đối tượng JSON hợp lệ (không thêm chữ bên ngoài JSON) theo cấu trúc sau:
{{
  "classification_code": "TỐI MẬT // LƯU HÀNH NỘI BỘ",
  "case_subject": "Tên ngắn gọn đối tượng / vụ việc chính",
  "confidence_rating": "CAO — XÁC THỰC ĐA NGUỒN",
  "executive_summary": [
    "Đoạn 1 tóm tắt bản chất vụ việc & kết luận chính...",
    "Đoạn 2 tóm tắt các phát hiện trọng yếu & mức độ liên quan..."
  ],
  "key_findings": [
    {{
      "code": "F-01",
      "title": "Tiêu đề phát hiện ngắn gọn",
      "detail": "Nội dung chi tiết có ngày tháng, con số cụ thể, khách quan.",
      "confidence": "CAO",
      "source_refs": ["SRC-01", "SRC-02"]
    }}
  ],
  "chronology": [
    {{
      "date": "DD/MM/YYYY hoặc MM/YYYY",
      "event": "Mô tả ngắn gọn, chính xác sự kiện",
      "entity": "Đối tượng liên quan",
      "source_ref": "SRC-01"
    }}
  ],
  "disambiguation_notes": [
    {{
      "excluded_entity": "Tên đối tượng trùng tên đã loại trừ",
      "reason": "Lý do loại trừ rõ ràng (khác năm sinh / địa bàn / ngành nghề)",
      "source_ref": "SRC-03"
    }}
  ],
  "analyst_assessment": "Nhận định nghiệp vụ tổng kết (3-4 câu): đánh giá độ tin cậy, khoảng trống dữ liệu công khai (nếu có) và khuyến nghị hướng xác minh tiếp theo."
}}

=== TÊN HỒ SƠ ===
{clean(snapshot.workspace.name)}

=== HỒ SƠ ĐÃ XÁC NHẬN (DOSSIER) ===
{chr(10).join(dossier_lines) or "(Trống)"}

=== QUAN HỆ ĐỒ THỊ 8 CHIỀU ===
{chr(10).join(edge_lines) or "(Trống)"}

=== BÁO CÁO PHÂN TÍCH TRONG PHIÊN ===
{chr(10).join(report_chunks) or "(Trống)"}

=== DANH MỤC NGUỒN ĐÃ ĐÁNH SỐ ===
{source_catalog or "(Trống)"}
"""

    candidate_models = ("gemini-3-flash-preview", "gemini-3.1-flash-lite-preview")
    tried_keys: set[str] = set()

    for _ in range(3):
        key_rec = key_store.acquire_key("gemini")
        if not key_rec or key_rec["id"] in tried_keys:
            break
        tried_keys.add(key_rec["id"])
        api_key = key_rec["api_key"]
        rate_limited_all = True

        for model_name in candidate_models:
            endpoint = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={api_key}"
            body = {
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {
                    "temperature": 0.15,
                    "responseMimeType": "application/json",
                },
            }
            try:
                async with httpx.AsyncClient(timeout=35.0) as client:
                    resp = await client.post(endpoint, json=body)
                if resp.status_code == 429:
                    continue
                rate_limited_all = False
                if resp.status_code in (400, 401, 403):
                    key_store.report_key_error(key_rec["id"], auto_disable=(resp.status_code in (401, 403)))
                    break
                if resp.status_code >= 500:
                    continue
                data = resp.json()
                parts = (
                    ((data.get("candidates") or [{}])[0].get("content") or {}).get("parts")
                    or []
                )
                text_out = "".join(str(p.get("text") or "") for p in parts)
                parsed = _extract_json_object(text_out)
                if parsed and parsed.get("executive_summary"):
                    parsed["_ai_engine"] = f"Gemini ({model_name})"
                    return parsed, registry, url_to_code
            except Exception:
                rate_limited_all = False
                continue

        if rate_limited_all:
            key_store.report_key_error(key_rec["id"], is_rate_limit=True, cooldown_sec=60.0)

    return fallback, registry, url_to_code


def _esc(text: Any) -> str:
    return xml_escape(str(text or "").strip())


def _render_source_ref_links(refs: list[str], code_to_url: dict[str, str]) -> str:
    """Turn `['SRC-01', 'SRC-02']` into clickable ReportLab `<a href="...">` tags."""
    tags: list[str] = []
    for ref in refs:
        c = str(ref or "").strip().upper().strip("[]")
        if not c:
            continue
        url = code_to_url.get(c)
        if url:
            tags.append(f'<a href="{_esc(url)}" color="#0B4F8A"><u>[{_esc(c)}]</u></a>')
        else:
            tags.append(f"[{_esc(c)}]")
    return " ".join(tags)


class _ClassifiedCanvasMixin:
    """Draws classified running headers, footers, page numbers, and diagonal watermark on every page."""

    def __init__(
        self,
        file_no: str,
        classification: str,
        serif_bold: str,
        mono: str,
        mono_bold: str,
    ) -> None:
        self.file_no = file_no
        self.classification = classification
        self.serif_bold = serif_bold
        self.mono = mono
        self.mono_bold = mono_bold

    def draw_chrome(self, canvas: Any, doc: Any) -> None:
        canvas.saveState()
        w, h = A4
        margin_x = 18 * mm

        # 1. Subtle diagonal watermark in the center
        canvas.saveState()
        canvas.translate(w / 2.0, h / 2.0)
        canvas.rotate(42)
        canvas.setFont(self.serif_bold, 36)
        canvas.setFillColor(WATERMARK_GRAY)
        canvas.drawCentredString(0, 0, "CONFIDENTIAL • DUPIN OSINT")
        canvas.restoreState()

        # 2. Top classification banner + double rule
        top_y = h - 13 * mm
        canvas.setFont(self.mono_bold, 8)
        canvas.setFillColor(CRIMSON)
        canvas.drawString(margin_x, top_y, self.classification)
        canvas.setFillColor(CHARCOAL)
        canvas.setFont(self.mono, 7.5)
        canvas.drawRightString(w - margin_x, top_y, f"FILE NO: {self.file_no}")

        canvas.setStrokeColor(INK_BLACK)
        canvas.setLineWidth(1.1)
        canvas.line(margin_x, top_y - 2.5 * mm, w - margin_x, top_y - 2.5 * mm)
        canvas.setLineWidth(0.35)
        canvas.line(margin_x, top_y - 3.6 * mm, w - margin_x, top_y - 3.6 * mm)

        # 3. Bottom rule + footer + page counter
        bot_y = 12 * mm
        canvas.setStrokeColor(INK_BLACK)
        canvas.setLineWidth(0.5)
        canvas.line(margin_x, bot_y + 4.5 * mm, w - margin_x, bot_y + 4.5 * mm)
        canvas.setFont(self.mono_bold, 7.2)
        canvas.setFillColor(CRIMSON)
        canvas.drawString(margin_x, bot_y + 1.2 * mm, "CONFIDENTIAL // PUBLIC OSINT VERIFIED — KHÔNG PHÁT TÁN TRÁI PHÉP")
        canvas.setFillColor(CHARCOAL)
        canvas.setFont(self.mono, 7.5)
        canvas.drawRightString(w - margin_x, bot_y + 1.2 * mm, f"TRANG {doc.page}")

        canvas.restoreState()


def render_classified_dossier_pdf(
    snapshot: GraphSnapshot,
    dossier_items: list[dict[str, Any]],
    brief: dict[str, Any],
    registry: list[dict[str, str]],
    url_to_code: dict[str, str],
    redact: bool = False,
    verified_only: bool = False,
) -> bytes:
    """Render the synthesized Intelligence Brief + Verified Dossier + 8D Graph into a Classified PDF."""
    clean = redact_pii if redact else (lambda x: str(x or ""))
    serif, serif_bold, serif_ital, mono, mono_bold = _register_unicode_fonts()

    tz_vn = timezone(timedelta(hours=7))
    now_vn = datetime.now(tz_vn)
    file_no = f"DPN-{now_vn.strftime('%Y%m%d')}-{snapshot.workspace.id[:8].upper()}"
    classification = str(brief.get("classification_code") or "TỐI MẬT // LƯU HÀNH NỘI BỘ").upper()
    code_to_url = {r["code"]: r["raw_url"] for r in registry}

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=21 * mm,
        bottomMargin=20 * mm,
        title=f"Classified Intelligence Dossier — {clean(snapshot.workspace.name)}",
        author="Dupin OSINT Intelligence Workbench",
    )

    styles = getSampleStyleSheet()
    st_agency = ParagraphStyle("Agency", parent=styles["Normal"], fontName=mono_bold, fontSize=8, leading=11, textColor=MUTED_GRAY)
    st_doc_title = ParagraphStyle("DocTitle", parent=styles["Normal"], fontName=serif_bold, fontSize=15.5, leading=20, textColor=INK_BLACK, spaceAfter=2)
    st_doc_sub = ParagraphStyle("DocSub", parent=styles["Normal"], fontName=serif_ital, fontSize=9.5, leading=13, textColor=CHARCOAL)
    st_stamp_title = ParagraphStyle("StampTitle", parent=styles["Normal"], fontName=mono_bold, fontSize=8.5, leading=11, alignment=TA_CENTER, textColor=CRIMSON)
    st_stamp_sub = ParagraphStyle("StampSub", parent=styles["Normal"], fontName=mono, fontSize=7.2, leading=9.5, alignment=TA_CENTER, textColor=CRIMSON)
    st_section = ParagraphStyle("Section", parent=styles["Normal"], fontName=serif_bold, fontSize=10.5, leading=14, textColor=INK_BLACK, spaceBefore=10, spaceAfter=4)
    st_body = ParagraphStyle("Body", parent=styles["Normal"], fontName=serif, fontSize=9.3, leading=13.5, textColor=INK_BLACK, alignment=TA_JUSTIFY, spaceAfter=4)
    st_bullet = ParagraphStyle("Bullet", parent=styles["Normal"], fontName=serif, fontSize=9.1, leading=13, textColor=INK_BLACK, leftIndent=6, spaceAfter=4)
    st_cell = ParagraphStyle("Cell", parent=styles["Normal"], fontName=serif, fontSize=8.3, leading=11.2, textColor=INK_BLACK)
    st_cell_bold = ParagraphStyle("CellBold", parent=styles["Normal"], fontName=serif_bold, fontSize=8.3, leading=11.2, textColor=INK_BLACK)
    st_cell_hdr = ParagraphStyle("CellHdr", parent=styles["Normal"], fontName=mono_bold, fontSize=7.8, leading=10.5, textColor=colors.white)
    st_mono_cell = ParagraphStyle("MonoCell", parent=styles["Normal"], fontName=mono, fontSize=7.8, leading=10.5, textColor=CHARCOAL)
    st_src = ParagraphStyle("SrcLine", parent=styles["Normal"], fontName=serif, fontSize=8.0, leading=11.0, textColor=CHARCOAL, leftIndent=4, spaceAfter=3)

    usable_w = A4[0] - 36 * mm
    story: list[Any] = []

    # --- 1. OFFICIAL CLASSIFIED MEMORANDUM HEADER + RED STAMP BOX ---
    left_hdr = [
        Paragraph("DUPIN MULTI-AGENT OSINT INTELLIGENCE WORKBENCH", st_agency),
        Paragraph("HỒ SƠ PHÂN TÍCH TÌNH BÁO NGUỒN MỞ", st_doc_title),
        Paragraph(f"Chuyên đề: {_esc(brief.get('case_subject') or clean(snapshot.workspace.name))}", st_doc_sub),
    ]
    stamp_status = "ĐÃ CHE PII (REDACTED)" if redact else "BẢN ĐẦY ĐỦ • ĐÃ KIỂM CHỨNG"
    stamp_box = Table(
        [
            [Paragraph("TÀI LIỆU MẬT", st_stamp_title)],
            [Paragraph(stamp_status, st_stamp_sub)],
            [Paragraph(now_vn.strftime("%d/%m/%Y %H:%M UTC+7"), st_stamp_sub)],
        ],
        colWidths=[48 * mm],
    )
    stamp_box.setStyle(
        TableStyle(
            [
                ("BOX", (0, 0), (-1, -1), 1.4, CRIMSON),
                ("INNERGRID", (0, 0), (-1, -1), 0.3, CRIMSON),
                ("BACKGROUND", (0, 0), (-1, -1), CRIMSON_TINT),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ]
        )
    )
    hdr_tbl = Table([[left_hdr, stamp_box]], colWidths=[usable_w - 50 * mm, 50 * mm])
    hdr_tbl.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 0),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    story.append(hdr_tbl)
    story.append(Spacer(1, 3 * mm))

    # --- 2. METADATA CONTROL BLOCK ---
    meta_rows = [
        [
            Paragraph("MÃ HỒ SƠ", st_cell_bold),
            Paragraph(_esc(file_no), st_mono_cell),
            Paragraph("MỨC ĐỘ TIN CẬY", st_cell_bold),
            Paragraph(_esc(brief.get("confidence_rating") or "CAO"), st_mono_cell),
        ],
        [
            Paragraph("THỰC THỂ / LIÊN KẾT", st_cell_bold),
            Paragraph(f"{len(snapshot.nodes)} thực thể · {len(snapshot.edges)} liên kết", st_mono_cell),
            Paragraph("NGUỒN DẪN CHỨNG", st_cell_bold),
            Paragraph(f"{len(registry)} nguồn công khai đã xác thực", st_mono_cell),
        ],
        [
            Paragraph("BỘ TỔNG HỢP AI", st_cell_bold),
            Paragraph(_esc(brief.get("_ai_engine") or "Dupin AI"), st_mono_cell),
            Paragraph("PHẠM VI PHÁP LÝ", st_cell_bold),
            Paragraph("Public OSINT Only (Không dữ liệu kín)", st_mono_cell),
        ],
    ]
    meta_tbl = Table(meta_rows, colWidths=[34 * mm, 53 * mm, 34 * mm, usable_w - 121 * mm])
    meta_tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), BG_PAPER_TINT),
                ("BOX", (0, 0), (-1, -1), 0.8, BORDER_DARK),
                ("INNERGRID", (0, 0), (-1, -1), 0.35, BORDER_LIGHT),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ("LEFTPADDING", (0, 0), (-1, -1), 5),
                ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ]
        )
    )
    story.append(meta_tbl)
    story.append(Spacer(1, 3 * mm))

    def _add_section_header(title: str) -> None:
        story.append(Paragraph(_esc(title), st_section))
        story.append(HRFlowable(width="100%", thickness=1.0, color=INK_BLACK, spaceBefore=0, spaceAfter=5))

    # --- SECTION I: EXECUTIVE INTELLIGENCE BRIEF ---
    _add_section_header("I. TÓM TẮT ĐIỀU HÀNH (EXECUTIVE INTELLIGENCE BRIEF)")
    exec_paras = brief.get("executive_summary") or []
    if isinstance(exec_paras, str):
        exec_paras = [exec_paras]
    for p in exec_paras:
        p_txt = clean(p).strip()
        if p_txt:
            # Auto-link any inline [SRC-XX] references inside executive summary
            def _repl_src(m: re.Match[str]) -> str:
                code = m.group(1).upper()
                u = code_to_url.get(code)
                return f'<a href="{_esc(u)}" color="#0B4F8A"><u>[{code}]</u></a>' if u else f"[{code}]"

            p_html = re.sub(r"\[(SRC-\d{2})\]", _repl_src, _esc(p_txt))
            story.append(Paragraph(p_html, st_body))

    # --- SECTION II: KEY VERIFIED FINDINGS ---
    findings = brief.get("key_findings") or []
    if findings:
        _add_section_header("II. CÁC PHÁT HIỆN TRỌNG YẾU ĐÃ XÁC THỰC (VERIFIED KEY FINDINGS)")
        for idx, f in enumerate(findings, 1):
            if not isinstance(f, dict):
                continue
            f_code = _esc(f.get("code") or f"F-{idx:02d}")
            f_title = _esc(clean(f.get("title", "")))
            f_detail = _esc(clean(f.get("detail", "")))
            f_conf = _esc(f.get("confidence") or "CAO")
            refs_html = _render_source_ref_links(f.get("source_refs") or [], code_to_url)
            line = (
                f'<font color="#8B0000"><b>[{f_code}]</b></font> '
                f'<b>{f_title}</b> <font color="#555555">({f_conf})</font>: '
                f"{f_detail}"
            )
            if refs_html:
                line += f" — {refs_html}"
            story.append(Paragraph(line, st_bullet))

    # --- SECTION III: CHRONOLOGICAL TIMELINE ---
    chronology = brief.get("chronology") or []
    if chronology:
        _add_section_header("III. DÒNG THỜI GIAN SỰ VIỆC (CHRONOLOGICAL TIMELINE)")
        t_rows = [
            [
                Paragraph("THỜI GIAN", st_cell_hdr),
                Paragraph("SỰ KIỆN ĐÃ KIỂM CHỨNG", st_cell_hdr),
                Paragraph("ĐỐI TƯỢNG", st_cell_hdr),
                Paragraph("NGUỒN", st_cell_hdr),
            ]
        ]
        for ev in chronology[:20]:
            if not isinstance(ev, dict):
                continue
            ref_html = _render_source_ref_links([ev.get("source_ref", "")], code_to_url)
            t_rows.append(
                [
                    Paragraph(_esc(clean(ev.get("date", ""))), st_mono_cell),
                    Paragraph(_esc(clean(ev.get("event", ""))), st_cell),
                    Paragraph(_esc(clean(ev.get("entity", ""))), st_cell_bold),
                    Paragraph(ref_html or "—", st_cell),
                ]
            )
        t_tbl = Table(t_rows, colWidths=[24 * mm, usable_w - 82 * mm, 38 * mm, 20 * mm], repeatRows=1)
        t_tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), BG_HEADER_ROW),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, BG_PAPER_TINT]),
                    ("BOX", (0, 0), (-1, -1), 0.7, BORDER_DARK),
                    ("INNERGRID", (0, 0), (-1, -1), 0.3, BORDER_LIGHT),
                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                    ("LEFTPADDING", (0, 0), (-1, -1), 4),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ]
            )
        )
        story.append(t_tbl)
        story.append(Spacer(1, 2 * mm))

    # --- SECTION IV: VERIFIED DOSSIER & 8D ENTITY LINKS ---
    _add_section_header("IV. HỒ SƠ ĐỐI TƯỢNG & MA TRẬN LIÊN KẾT 8 CHIỀU")
    if dossier_items:
        d_rows = [
            [
                Paragraph("ĐỐI TƯỢNG", st_cell_hdr),
                Paragraph("TRƯỜNG THÔNG TIN", st_cell_hdr),
                Paragraph("GIÁ TRỊ ĐÃ XÁC THỰC", st_cell_hdr),
                Paragraph("NGUỒN", st_cell_hdr),
            ]
        ]
        for it in dossier_items:
            subj = clean(it.get("subject_name") or "").strip() or "Mục tiêu chính"
            fk = clean(it.get("field_key", ""))
            fv = clean(it.get("field_value", ""))
            src_code = url_to_code.get(str(it.get("source_url") or "").strip().rstrip("/").lower(), "")
            ref_html = _render_source_ref_links([src_code], code_to_url) if src_code else "Thủ công"
            d_rows.append(
                [
                    Paragraph(_esc(subj), st_cell_bold),
                    Paragraph(_esc(fk), st_cell_bold),
                    Paragraph(_esc(fv), st_cell),
                    Paragraph(ref_html, st_cell),
                ]
            )
        d_tbl = Table(d_rows, colWidths=[30 * mm, 36 * mm, usable_w - 86 * mm, 20 * mm], repeatRows=1)
        d_tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), BG_HEADER_ROW),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, BG_PAPER_TINT]),
                    ("BOX", (0, 0), (-1, -1), 0.7, BORDER_DARK),
                    ("INNERGRID", (0, 0), (-1, -1), 0.3, BORDER_LIGHT),
                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                    ("LEFTPADDING", (0, 0), (-1, -1), 4),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ]
            )
        )
        story.append(d_tbl)
        story.append(Spacer(1, 3 * mm))

    if snapshot.edges:
        node_map = {n.id: n.label for n in snapshot.nodes}
        e_rows = [
            [
                Paragraph("THỰC THỂ NGUỒN", st_cell_hdr),
                Paragraph("QUAN HỆ", st_cell_hdr),
                Paragraph("THỰC THỂ ĐÍCH", st_cell_hdr),
                Paragraph("NGUỒN", st_cell_hdr),
            ]
        ]
        for e in snapshot.edges:
            s_lbl = clean(node_map.get(e.source_id, e.source_id))
            t_lbl = clean(node_map.get(e.target_id, e.target_id))
            src_code = url_to_code.get(str(e.source_url or "").strip().rstrip("/").lower(), "")
            ref_html = _render_source_ref_links([src_code], code_to_url) if src_code else "—"
            e_rows.append(
                [
                    Paragraph(_esc(s_lbl), st_cell_bold),
                    Paragraph(_esc(e.relation), st_mono_cell),
                    Paragraph(_esc(t_lbl), st_cell_bold),
                    Paragraph(ref_html, st_cell),
                ]
            )
        e_tbl = Table(e_rows, colWidths=[40 * mm, usable_w - 102 * mm, 42 * mm, 20 * mm], repeatRows=1)
        e_tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), BG_HEADER_ROW),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, BG_PAPER_TINT]),
                    ("BOX", (0, 0), (-1, -1), 0.7, BORDER_DARK),
                    ("INNERGRID", (0, 0), (-1, -1), 0.3, BORDER_LIGHT),
                    ("TOPPADDING", (0, 0), (-1, -1), 3.5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
                    ("LEFTPADDING", (0, 0), (-1, -1), 4),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ]
            )
        )
        story.append(e_tbl)
        story.append(Spacer(1, 2 * mm))

    from app.core.exporters import _extract_verified_claims

    v_claims = _extract_verified_claims(snapshot, dossier_items, verified_only=verified_only)
    if v_claims:
        c_rows = [
            [
                Paragraph("THỰC THỂ 8D", st_cell_hdr),
                Paragraph("ĐẶC TRƯNG", st_cell_hdr),
                Paragraph("GIÁ TRỊ ĐÃ XÁC THỰC", st_cell_hdr),
                Paragraph("NGUỒN", st_cell_hdr),
            ]
        ]
        for vc in v_claims[:25]:
            src_code = url_to_code.get(str(vc.get("source_url") or "").strip().rstrip("/").lower(), "")
            ref_html = _render_source_ref_links([src_code], code_to_url) if src_code else "—"
            c_rows.append(
                [
                    Paragraph(_esc(clean(vc["entity"])), st_cell_bold),
                    Paragraph(_esc(f"{vc['category']}:{vc['key']}"), st_mono_cell),
                    Paragraph(_esc(clean(vc["value"])), st_cell),
                    Paragraph(ref_html, st_cell),
                ]
            )
        c_tbl = Table(c_rows, colWidths=[34 * mm, 36 * mm, usable_w - 90 * mm, 20 * mm], repeatRows=1)
        c_tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), BG_HEADER_ROW),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, BG_PAPER_TINT]),
                    ("BOX", (0, 0), (-1, -1), 0.7, BORDER_DARK),
                    ("INNERGRID", (0, 0), (-1, -1), 0.3, BORDER_LIGHT),
                    ("TOPPADDING", (0, 0), (-1, -1), 3.5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
                    ("LEFTPADDING", (0, 0), (-1, -1), 4),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ]
            )
        )
        story.append(c_tbl)
        story.append(Spacer(1, 2 * mm))

    # --- SECTION V: DISAMBIGUATION & ANALYST ASSESSMENT ---
    disamb = brief.get("disambiguation_notes") or []
    assessment = clean(brief.get("analyst_assessment") or "").strip()
    if disamb or assessment:
        _add_section_header("V. LOẠI TRỪ TRÙNG TÊN & NHẬN ĐỊNH NGHIỆP VỤ (NEGATIVE VETOS & ASSESSMENT)")
        for item in disamb:
            if not isinstance(item, dict):
                continue
            ref_html = _render_source_ref_links([item.get("source_ref", "")], code_to_url)
            line = (
                f'<font color="#8B0000"><b>[LOẠI TRỪ]</b></font> '
                f'<b>{_esc(clean(item.get("excluded_entity", "")))}</b>: '
                f'{_esc(clean(item.get("reason", "")))}'
            )
            if ref_html:
                line += f" — {ref_html}"
            story.append(Paragraph(line, st_bullet))
        if assessment:
            story.append(Spacer(1, 2 * mm))
            story.append(Paragraph(f"<b>Nhận định tổng kết:</b> {_esc(assessment)}", st_body))

    # --- SECTION VI: VERIFIED SOURCE REGISTRY (CLICKABLE LINKS) ---
    if registry:
        _add_section_header("VI. PHỤ LỤC NGUỒN DẪN CHỨNG (VERIFIED SOURCE REGISTRY)")
        for r in registry:
            code = _esc(r["code"])
            title = _esc(r["title"][:110])
            url_disp = _esc(r["url"])
            url_href = _esc(r["raw_url"])
            story.append(
                Paragraph(
                    f'<b>[{code}]</b> {title}<br/>'
                    f'<a href="{url_href}" color="#0B4F8A"><u>{url_disp}</u></a>',
                    st_src,
                )
            )

    chrome = _ClassifiedCanvasMixin(file_no, classification, serif_bold, mono, mono_bold)
    doc.build(story, onFirstPage=chrome.draw_chrome, onLaterPages=chrome.draw_chrome)
    return buf.getvalue()
