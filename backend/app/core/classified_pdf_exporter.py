"""Dupin Case-File Dossier Exporter (Chuyên án 0 → 9 Architecture).

Unified anti-hallucination, chronological case-file synthesis & multi-format rendering engine
for PDF (AI-synthesized & Local), Print-Ready A4 HTML, Word (.docx), and Markdown (.md).

Core Editorial & Epistemic Rules:
1. Strict source-grounded synthesis: ONLY use facts, numbers, dates, and URLs present in the
   workspace input. NEVER fabricate numbers, dates, legal verdicts, or external events.
2. Three-tier epistemic labeling:
   - `[SỰ THẬT]`: Direct fact backed by a cited `[SRC-XX]` source.
   - `[SUY LUẬN]`: Logical inference ONLY when explicitly anchored in concrete numbers/documents;
     otherwise omit inference and move to `[CẦN XÁC MINH]`.
   - `[CẦN XÁC MINH]`: Unverified leads, missing documents, open legal outcomes, or unconfirmed homonyms.
3. Zero duplication: Each event appears once in its best section; other sections cross-reference.
4. Zero fake security stamps (uses "Tài liệu nội bộ – dựa trên nguồn công khai"), zero personal
   contact leaks (email/phone/ext omitted from narrative), and zero machine-readable 8D raw dumps.
5. Reconciles conflicting metrics in Section 5 and flags internal discrepancies in Section 8.
"""

from __future__ import annotations

import html as html_lib
import io
import json
import re
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional
from xml.sax.saxutils import escape as xml_escape

import httpx
from reportlab.lib import colors
from reportlab.lib.enums import TA_JUSTIFY, TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    HRFlowable,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from app.core.exporters import _extract_verified_claims, redact_pii
from app.core.key_pool import IntegrationStore, is_zero_cloud_ai_mode
from app.core.schemas import GraphSnapshot

# Restrained Editorial Case-File Palette (Max 2 accent colors: Deep Slate Navy + Muted Crimson)
NAVY = colors.HexColor("#1E3A5F")
NAVY_SOFT = colors.HexColor("#F1F5F9")
CRIMSON = colors.HexColor("#9B2C2C")
INK = colors.HexColor("#1A202C")
SLATE = colors.HexColor("#475569")
MUTED = colors.HexColor("#5C6B7A")
BORDER = colors.HexColor("#CBD5E1")
PAPER_ALT = colors.HexColor("#F8FAFC")

# Epistemic badge colors (subtle, accessible)
FACT_BG = colors.HexColor("#E6F4EA")
FACT_FG = colors.HexColor("#1E6B3A")
INFER_BG = colors.HexColor("#FEF7E0")
INFER_FG = colors.HexColor("#8A5300")
VERIFY_BG = colors.HexColor("#FCE8E6")
VERIFY_FG = colors.HexColor("#9B2C2C")

DOCUMENT_LABEL = "Tài liệu nội bộ – dựa trên nguồn công khai"

_CONTACT_KEY_PATTERNS = (
    "email",
    "phone",
    "sđt",
    "sdt",
    "điện thoại",
    "dien thoai",
    "máy lẻ",
    "may le",
    "liên hệ công vụ",
    "lien he cong vu",
    "work_email",
    "work_phone",
    "public_phone",
)

_FONTS_REGISTERED = False
_SANS = "Helvetica"
_SANS_BOLD = "Helvetica-Bold"
_SANS_ITALIC = "Helvetica-Oblique"


def _is_personal_contact_item(field_key: str, field_value: str = "") -> bool:
    """Detect dedicated personal/work contact fields (email/phone/ext) that should be omitted from case narrative."""
    fk = str(field_key or "").strip().lower()
    if any(p in fk for p in _CONTACT_KEY_PATTERNS):
        return True
    fv = str(field_value or "").strip()
    if re.fullmatch(r"[\w.+-]+@[\w.-]+\.[a-z]{2,}", fv, flags=re.IGNORECASE):
        return True
    if re.fullmatch(r"(?:\+84|0)\d[\d.\-\s]{7,13}(?:\s*\(ext\s*\d+\))?", fv, flags=re.IGNORECASE):
        return True
    return False


def _register_unicode_fonts() -> tuple[str, str, str]:
    """Register clean Unicode Vietnamese-capable Sans-Serif TTF fonts (DejaVuSans on Linux, Arial/Segoe on Windows)."""
    global _FONTS_REGISTERED, _SANS, _SANS_BOLD, _SANS_ITALIC
    if _FONTS_REGISTERED:
        return _SANS, _SANS_BOLD, _SANS_ITALIC

    candidates = [
        # Linux / Docker (fonts-dejavu-core): 100% Vietnamese glyph coverage
        (
            "DupinCaseSans",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Oblique.ttf",
        ),
        # Windows native Segoe UI / Arial (100% Vietnamese Unicode coverage)
        (
            "DupinCaseSegoe",
            "C:/Windows/Fonts/segoeui.ttf",
            "C:/Windows/Fonts/segoeuib.ttf",
            "C:/Windows/Fonts/segoeuii.ttf",
        ),
        (
            "DupinCaseArial",
            "C:/Windows/Fonts/arial.ttf",
            "C:/Windows/Fonts/arialbd.ttf",
            "C:/Windows/Fonts/ariali.ttf",
        ),
    ]

    for prefix, reg, bold, ital in candidates:
        if Path(reg).exists() and Path(bold).exists():
            try:
                pdfmetrics.registerFont(TTFont(prefix, reg))
                pdfmetrics.registerFont(TTFont(f"{prefix}-Bold", bold))
                _SANS = prefix
                _SANS_BOLD = f"{prefix}-Bold"
                if Path(ital).exists():
                    pdfmetrics.registerFont(TTFont(f"{prefix}-Italic", ital))
                    _SANS_ITALIC = f"{prefix}-Italic"
                else:
                    _SANS_ITALIC = _SANS
                _FONTS_REGISTERED = True
                return _SANS, _SANS_BOLD, _SANS_ITALIC
            except Exception:
                continue

    _FONTS_REGISTERED = True
    return _SANS, _SANS_BOLD, _SANS_ITALIC


def _infer_source_org(url: str) -> str:
    """Derive a clean publication/agency name from a URL for Section 9 Appendix."""
    u = str(url or "").lower()
    mapping = [
        ("ssc.gov.vn", "UBCKNN (SSC)"),
        ("hsx.vn", "HOSE"),
        ("hnx.vn", "HNX"),
        ("sbsc.com.vn", "Sacombank-SBS"),
        ("vietstock.vn", "Vietstock"),
        ("cafef.vn", "CafeF"),
        ("cafef1.mediacdn.vn", "CafeF / BCTC"),
        ("vnexpress.net", "VnExpress"),
        ("dantri.com.vn", "Báo Dân Trí"),
        ("thanhnien.vn", "Báo Thanh Niên"),
        ("tuoitre.vn", "Báo Tuổi Trẻ"),
        ("tinnhanhchungkhoan.vn", "Tin Nhanh Chứng Khoán"),
        ("sggp.org.vn", "SGGP Đầu Tư Tài Chính"),
        ("congthuong.vn", "Báo Công Thương"),
        ("phs.vn", "Chứng khoán Phú Hưng (PHS)"),
        ("bmsc.com.vn", "Chứng khoán Bảo Minh (BMSC)"),
        ("ey.com", "EY Việt Nam"),
        ("thuvienphapluat.vn", "Thư Viện Pháp Luật"),
        ("masothue.com", "Mã Số Thuế"),
        ("medinet.gov.vn", "Sở Y tế TP.HCM"),
        ("gov.vn", "Cổng TTĐT Cơ quan Nhà nước"),
    ]
    for dom, name in mapping:
        if dom in u:
            return name
    m = re.search(r"https?://(?:www\.)?([^/]+)", u)
    return m.group(1) if m else "Nguồn công khai"


def _build_source_registry(
    snapshot: GraphSnapshot,
    dossier_items: list[dict[str, Any]],
    chat_messages: list[dict[str, Any]],
    deep_docs: list[dict[str, Any]],
    clean_fn: Any,
    verified_only: bool = False,
    omit_contact_only: bool = True,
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
        clean_title = clean_fn(title.strip() or u[:90])
        # Never expose raw email/phone inside source titles
        if omit_contact_only:
            clean_title = re.sub(r"[\w.+-]+@[\w.-]+\.[a-z]{2,}", "[đã ẩn liên hệ]", clean_title, flags=re.I)
            clean_title = re.sub(r"\b(?:\+84|0)\d[\d.\-\s]{7,12}\b", "[đã ẩn SĐT]", clean_title)
        registry.append(
            {
                "code": code,
                "url": clean_fn(u),
                "raw_url": u,
                "title": clean_title,
                "org": _infer_source_org(u),
            }
        )
        return code

    for it in dossier_items:
        if omit_contact_only and _is_personal_contact_item(it.get("field_key", ""), it.get("field_value", "")):
            continue
        _add(it.get("source_url", ""), f"{it.get('field_key', '')}")

    for msg in chat_messages:
        payload = msg.get("payload") or {}
        if isinstance(payload, dict):
            for s in payload.get("sources") or []:
                if isinstance(s, dict):
                    s_title = str(s.get("title") or "")
                    if omit_contact_only and _is_personal_contact_item(s_title):
                        continue
                    _add(s.get("url", ""), s_title)

    for d in deep_docs:
        _add(d.get("url", ""), d.get("title", ""))

    for n in snapshot.nodes:
        for c in n.claims:
            if omit_contact_only and _is_personal_contact_item(c.key, str(c.value)):
                continue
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


def _normalize_label(raw: Any) -> str:
    s = str(raw or "").strip().upper()
    if "SUY" in s:
        return "SUY LUẬN"
    if "XÁC MINH" in s or "XAC MINH" in s or "CHƯA" in s:
        return "CẦN XÁC MINH"
    return "SỰ THẬT"


def _build_fallback_brief(
    snapshot: GraphSnapshot,
    dossier_items: list[dict[str, Any]],
    chat_messages: list[dict[str, Any]],
    registry: list[dict[str, str]],
    url_to_code: dict[str, str],
    clean_fn: Any,
    verified_only: bool = False,
) -> dict[str, Any]:
    """Deterministic local Chuyên án 0 → 9 brief (zero Cloud AI calls, strictly source-grounded)."""
    ws_name = clean_fn(snapshot.workspace.name)
    filtered_items = [
        it for it in dossier_items if not _is_personal_contact_item(it.get("field_key", ""), it.get("field_value", ""))
    ]
    primary = [it for it in filtered_items if not str(it.get("subject_name") or "").strip()]
    related = [it for it in filtered_items if str(it.get("subject_name") or "").strip()]

    def _ref_for(url: str) -> list[str]:
        code = url_to_code.get(str(url or "").strip().rstrip("/").lower(), "")
        return [code] if code else []

    # 1. Quick summary
    quick_summary: list[dict[str, Any]] = [
        {
            "label": "SỰ THẬT",
            "text": (
                f"Phạm vi hồ sơ: Tổng hợp dữ liệu công khai (Public OSINT) đã kiểm chứng cho chuyên đề "
                f"\"{ws_name}\", gồm {len(filtered_items)} mục hồ sơ đã ghim và {len(registry)} nguồn dẫn chứng độc lập."
            ),
            "source_refs": [registry[0]["code"]] if registry else [],
        }
    ]
    for it in primary[:3]:
        fk = clean_fn(it.get("field_key", ""))
        fv = clean_fn(it.get("field_value", ""))
        if "loại trừ" in fk.lower() or "trùng tên" in fk.lower() or "cần xác minh" in fk.lower():
            continue
        quick_summary.append({"label": "SỰ THẬT", "text": f"{fk}: {fv}", "source_refs": _ref_for(it.get("source_url", ""))})

    if related:
        rel_names = sorted({clean_fn(it["subject_name"]) for it in related})
        quick_summary.append(
            {
                "label": "SỰ THẬT",
                "text": f"Các nhân vật / tổ chức liên quan được ghi nhận trong bộ nguồn: {', '.join(rel_names[:8])}.",
                "source_refs": _ref_for(related[0].get("source_url", "")),
            }
        )
    quick_summary.append(
        {
            "label": "CẦN XÁC MINH",
            "text": "Chế độ biên tập cục bộ (không gọi Cloud AI): các nhận định tổng hợp chỉ phản ánh trực tiếp dữ kiện đã lưu và không thực hiện suy luận mở rộng.",
            "source_refs": [],
        }
    )

    # 2. Personnel / Entity map
    personnel_map: list[dict[str, Any]] = []
    seen_people: set[str] = set()
    for it in related:
        sname = clean_fn(it.get("subject_name", "")).strip()
        if not sname or sname.lower() in seen_people:
            continue
        seen_people.add(sname.lower())
        srel = clean_fn(it.get("subject_relation", "")).strip() or "Đối tượng liên quan"
        grp = (
            "Người thân (dữ kiện tách biệt)"
            if any(k in srel.lower() for k in ("cha", "mẹ", "vợ", "chồng", "anh", "em", "con", "người thân"))
            else ("Tổ chức & bên ngoài liên quan" if any(k in sname.lower() for k in ("ctcp", "công ty", "ngân hàng", "kiểm toán", "tổ chức", "sở")) else "Nhân sự liên quan")
        )
        personnel_map.append(
            {
                "group": grp,
                "name": sname,
                "role": srel,
                "period": "Theo nguồn",
                "key_action": f"{clean_fn(it.get('field_key', ''))}: {clean_fn(it.get('field_value', ''))[:220]}",
                "legal_status": "Theo dữ kiện nguồn công khai",
                "source_refs": _ref_for(it.get("source_url", "")),
            }
        )

    # 3. Timeline (extracted from items containing DD/MM/YYYY or MM/YYYY dates)
    timeline_events: list[dict[str, Any]] = []
    date_re = re.compile(r"\b(\d{2}/\d{2}/\d{4}|\d{2}/\d{4}|(?:19|20)\d{2})\b")
    for it in filtered_items:
        fk = clean_fn(it.get("field_key", ""))
        fv = clean_fn(it.get("field_value", ""))
        if "loại trừ" in fk.lower() or "trùng tên" in fk.lower():
            continue
        m_dt = date_re.search(f"{fk} {fv}")
        if m_dt:
            timeline_events.append(
                {
                    "date": m_dt.group(1),
                    "event": f"{fk}: {fv[:240]}",
                    "actors": clean_fn(it.get("subject_name", "")) or "Mục tiêu chính",
                    "source_refs": _ref_for(it.get("source_url", "")),
                }
            )
    timeline_phases = (
        [
            {
                "phase_title": "Diễn biến sự kiện có mốc thời gian trong hồ sơ",
                "summary": "Tổng hợp các mốc thời gian có nguồn trực tiếp đã được lưu trong phiên điều tra.",
                "events": timeline_events[:18],
            }
        ]
        if timeline_events
        else []
    )

    # 4. Mechanisms / Key Issues (non-disambiguation related items with metrics)
    mechanisms: list[dict[str, Any]] = []
    for idx, it in enumerate(related[:6], 1):
        fk = clean_fn(it.get("field_key", ""))
        fv = clean_fn(it.get("field_value", ""))
        mechanisms.append(
            {
                "code": f"4.{idx}",
                "title": fk,
                "label": "SỰ THẬT",
                "description": fv[:260],
                "operation": "Ghi nhận trực tiếp từ dữ liệu hồ sơ đã kiểm chứng.",
                "metrics": "Xem chi tiết trong nội dung mô tả & Mục 5.",
                "actors": clean_fn(it.get("subject_name", "")) or "Đối tượng liên quan",
                "source_refs": _ref_for(it.get("source_url", "")),
            }
        )

    # 5. Reconciliation metrics (include verified 8D claims cleanly so verified_only=True preserves confirmed claims!)
    reconciliation_metrics: list[dict[str, Any]] = []
    v_claims = _extract_verified_claims(snapshot, dossier_items, verified_only=verified_only)
    for vc in v_claims[:20]:
        if _is_personal_contact_item(vc.get("key", ""), str(vc.get("value", ""))):
            continue
        reconciliation_metrics.append(
            {
                "metric": f"{clean_fn(vc['entity'])} — {clean_fn(vc['key'])}",
                "period": "Theo nguồn",
                "value": clean_fn(vc["value"]),
                "scope": "Dữ kiện đã kiểm chứng",
                "source_refs": _ref_for(vc.get("source_url", "")),
            }
        )

    # 6. Target profile
    confirmed_facts: list[dict[str, Any]] = []
    disamb_parts: list[str] = []
    unverified_leads: list[dict[str, Any]] = []
    for it in primary:
        fk = clean_fn(it.get("field_key", ""))
        fv = clean_fn(it.get("field_value", ""))
        refs = _ref_for(it.get("source_url", ""))
        fk_l = fk.lower()
        if "loại trừ" in fk_l or "trùng tên" in fk_l:
            disamb_parts.append(fv)
        elif "chưa xác minh" in fk_l or "cần tách bạch" in fk_l or "manh mối" in fk_l:
            unverified_leads.append({"text": f"{fk}: {fv}", "source_refs": refs})
        else:
            confirmed_facts.append({"text": f"{fk}: {fv}", "source_refs": refs})

    target_profile = {
        "has_target": bool(primary),
        "name": ws_name,
        "short_bio": "",
        "career_milestones": "",
        "confirmed_facts": confirmed_facts[:12],
        "unproven_items": [
            "Các nội dung không xuất hiện trong nguồn dẫn chứng công khai không được suy diễn hoặc quy kết."
        ],
        "disambiguation_note": " ".join(disamb_parts),
        "unverified_leads": unverified_leads,
    }

    return {
        "document_label": DOCUMENT_LABEL,
        "case_subject": ws_name,
        "confidence_rating": "Cao (dữ kiện có nguồn trực tiếp)" if len(registry) >= 3 else "Trung bình (cần bổ sung nguồn)",
        "quick_summary": quick_summary,
        "personnel_map": personnel_map,
        "timeline_phases": timeline_phases,
        "mechanisms": mechanisms,
        "reconciliation_metrics": reconciliation_metrics,
        "target_profile": target_profile,
        "assessment": {
            "established_facts": (
                f"Toàn bộ {len(filtered_items)} mục hồ sơ và {len(registry)} nguồn dẫn chứng đã được tổng hợp trực tiếp "
                "từ kho bằng chứng công khai của Dupin mà không thêm dữ kiện bên ngoài."
            ),
            "grounded_inferences": (
                "Chế độ tổng hợp cục bộ không tự sinh suy luận mở rộng; sử dụng chế độ AI Tổng hợp để phân tích liên kết có căn cứ số liệu."
            ),
            "verification_gaps": (
                "Cần tiếp tục bổ sung văn bản gốc của cơ quan chức năng đối với các tình tiết còn thiếu mốc thời gian hoặc kết quả xử lý cuối cùng."
            ),
        },
        "review_points": [
            {
                "item": "Phạm vi tổng hợp cục bộ",
                "detail": "Bản xuất cục bộ giữ nguyên từng mục dữ kiện đã ghim; kiểm tra chéo ngày tháng và số liệu khi có nhiều báo cáo khác kỳ.",
            }
        ],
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
    registry, url_to_code = _build_source_registry(
        snapshot, dossier_items, chat_messages, deep_docs, clean, omit_contact_only=False
    )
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
        "case_title": f"Hồ sơ Chuyên án — {clean(snapshot.workspace.name)}",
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
        "conversation_turns": conversation_turns,
        "dossier_items": [
            {
                "subject_name": clean(it.get("subject_name") or "").strip() or "Mục tiêu chính",
                "subject_relation": clean(it.get("subject_relation") or ""),
                "field_key": clean(it.get("field_key", "")),
                "field_value": clean(it.get("field_value", "")),
                "source_url": clean(it.get("source_url", "")),
                "source_code": url_to_code.get(str(it.get("source_url") or "").strip().rstrip("/").lower(), ""),
                "note": clean(it.get("note", "")),
            }
            for it in dossier_items
        ],
        "entities": [
            {
                "label": clean(n.label),
                "type": n.type,
                "confidence": n.confidence,
                "claims": [
                    {
                        "category": c.category.value,
                        "key": c.key,
                        "value": clean(str(c.value)),
                        "polarity": c.polarity,
                        "confidence": c.confidence,
                        "source_url": clean(c.source_url),
                        "source_code": url_to_code.get(str(c.source_url or "").strip().rstrip("/").lower(), ""),
                    }
                    for c in n.claims
                    if c.key not in ("stylometry_vector", "temporal_activity_signature")
                ],
            }
            for n in snapshot.nodes
        ],
        "relationships": [
            {
                "source": clean(node_map.get(e.source_id, e.source_id)),
                "relation": e.relation,
                "target": clean(node_map.get(e.target_id, e.target_id)),
                "status": e.status,
                "confidence": e.confidence,
                "source_url": clean(e.source_url),
                "source_code": url_to_code.get(str(e.source_url or "").strip().rstrip("/").lower(), ""),
            }
            for e in snapshot.edges
        ],
        "deep_read_documents": deep_docs,
        "source_registry": [{"code": r["code"], "title": r["title"], "url": r["url"]} for r in registry],
    }


async def synthesize_ai_intelligence_brief(
    snapshot: GraphSnapshot,
    dossier_items: list[dict[str, Any]],
    chat_messages: list[dict[str, Any]],
    deep_docs: list[dict[str, Any]],
    db_path: Optional[Path] = None,
    redact: bool = False,
) -> tuple[dict[str, Any], list[dict[str, str]], dict[str, str]]:
    """Synthesize a strict Chuyên án 0 → 9 Case-File Brief using Gemini (>= 3.1-flash-lite) with anti-hallucination guardrails."""
    clean = redact_pii if redact else (lambda x: str(x or ""))
    registry, url_to_code = _build_source_registry(
        snapshot, dossier_items, chat_messages, deep_docs, clean, omit_contact_only=True
    )

    if db_path is None:
        return _build_fallback_brief(snapshot, dossier_items, chat_messages, registry, url_to_code, clean), registry, url_to_code

    key_store = IntegrationStore(db_path)
    if is_zero_cloud_ai_mode(key_store.get_local_config().active_mode):
        return _build_fallback_brief(snapshot, dossier_items, chat_messages, registry, url_to_code, clean), registry, url_to_code

    # Filter out personal contact items before feeding to AI
    dossier_lines: list[str] = []
    for it in dossier_items[:45]:
        if _is_personal_contact_item(it.get("field_key", ""), it.get("field_value", "")):
            continue
        subj = clean(it.get("subject_name") or "").strip()
        rel = clean(it.get("subject_relation") or "").strip()
        prefix = f"[{subj}{f' ({rel})' if rel else ''}] " if subj else "[Mục tiêu chính] "
        code = url_to_code.get(str(it.get("source_url") or "").strip().rstrip("/").lower(), "")
        ref_tag = f" [{code}]" if code else ""
        dossier_lines.append(f"- {prefix}{clean(it.get('field_key', ''))}: {clean(it.get('field_value', ''))}{ref_tag}")

    node_map = {n.id: n.label for n in snapshot.nodes}
    edge_lines = []
    for e in snapshot.edges[:30]:
        s_lbl = clean(node_map.get(e.source_id, e.source_id))
        t_lbl = clean(node_map.get(e.target_id, e.target_id))
        code = url_to_code.get(str(e.source_url or "").strip().rstrip("/").lower(), "")
        edge_lines.append(f"- {s_lbl} --({e.relation})--> {t_lbl}" + (f" [{code}]" if code else ""))

    report_chunks: list[str] = []
    total_chars = 0
    for idx, m in enumerate(chat_messages, 1):
        role_lbl = "YÊU CẦU NGƯỜI DÙNG" if m.get("role") == "user" else "BÁO CÁO ĐIỀU TRA"
        txt = clean(str(m.get("content") or "")).strip()
        if not txt:
            continue
        # Strip raw personal emails/phones from narrative input so AI won't echo them
        txt = re.sub(r"[\w.+-]+@[\w.-]+\.[a-z]{2,}", "[đã lược email]", txt, flags=re.I)
        txt = re.sub(r"\b(?:\+84|0)\d[\d.\-\s]{7,12}\b", "[đã lược SĐT]", txt)
        snippet = txt[:3200]
        if total_chars + len(snippet) > 15000:
            break
        report_chunks.append(f"[Lượt {idx} · {role_lbl}]\n{snippet}")
        total_chars += len(snippet)

    source_catalog = "\n".join(f"[{r['code']}] ({r['org']}) {r['title']} -> {r['url']}" for r in registry[:45])

    prompt = f"""Bạn là Biên tập viên Hồ sơ Điều tra Tài chính & OSINT chuyên nghiệp.
Nhiệm vụ: Tái cấu trúc toàn bộ dữ liệu đầu vào dưới đây thành một **HỒ SƠ CHUYÊN ÁN** gọn, đọc tuần tự theo mạch thời gian (khung 0 → 9), tiếng Việt chuẩn mực, khách quan.

NGUYÊN TẮC BẮT BUỘC CHỐNG ẢO GIÁC (VI PHẠM LÀ HỎNG HỒ SƠ):
1. CHỈ DÙNG DỮ KIỆN CÓ TRONG ĐẦU VÀO. Tuyệt đối không bịa số liệu, không bịa ngày tháng, không tự thêm kiến thức ngoài.
2. Mọi sự kiện, con số và dòng timeline PHẢI gắn đúng mã `["SRC-XX"]` từ DANH MỤC NGUỒN.
3. KHÔNG ĐƯỢC SUY LUẬN CẢM TÍNH / HALLUCINATE:
   - Nhãn `"SỰ THẬT"`: Chỉ dùng khi có nguồn trực tiếp trong đầu vào.
   - Nhãn `"SUY LUẬN"`: CHỈ được dùng khi có số liệu cụ thể hoặc chuỗi văn bản xác thực làm căn cứ (BẮT BUỘC ghi rõ `căn cứ: ...` kèm mã nguồn). Nếu thiếu số liệu/dẫn chứng trực tiếp, KHÔNG suy luận mà chuyển sang `"CẦN XÁC MINH"`.
   - Nhãn `"CẦN XÁC MINH"`: Dùng cho mọi khoảng trống dữ liệu, kết quả tố tụng chưa công khai, hoặc nhân vật trùng tên chưa đủ căn cứ đồng nhất.
4. KHÔNG KẾT TỘI CÁ NHÂN: Không viết kiểu "rút lui có tính toán", "giao dịch nội gián" khi nguồn chỉ ghi xử phạt hành chính CBTT hoặc miễn nhiệm. Hành vi của người thân trình bày tách biệt, tuyệt đối không gán cho mục tiêu chính.
5. MỖI SỰ KIỆN CHỈ TRÌNH BÀY CHI TIẾT MỘT LẦN ở mục phù hợp nhất; các chỗ khác chỉ tóm gọn 1 dòng và ghi `(xem 4.x)`. Mỗi ô bảng tối đa 2 câu ngắn gọn.
6. TUYỆT ĐỐI KHÔNG đưa email, SĐT, máy lẻ nội bộ, hay dữ liệu máy đọc 8D (`stylometry`, `technical_artifact`) vào nội dung. Không dùng từ "TỐI MẬT" hay dấu mật giả.
7. Khi cùng 1 chỉ số tài chính có nhiều giá trị khác nhau (ví dụ lỗ lũy kế trước/sau kiểm toán, riêng lẻ/hợp nhất), LIỆT KÊ ĐẦY ĐỦ vào `reconciliation_metrics` kèm mốc thời gian + phạm vi + nguồn; tuyệt đối không tự chọn 1 số.
8. Liệt kê các mâu thuẫn ngày tháng, số liệu lệch hoặc điểm cần kiểm chứng vào `review_points` (Mục 8).

Trả về DUY NHẤT một đối tượng JSON hợp lệ (không thêm chữ bên ngoài JSON) theo cấu trúc sau:
{{
  "case_subject": "Tên chuyên án ngắn gọn, trung lập",
  "confidence_rating": "Cao đối với mốc tài chính/quản lý · Trung bình/Thấp đối với phần chưa có văn bản công khai",
  "quick_summary": [
    {{"label": "SỰ THẬT", "text": "1-2 câu súc tích trả lời ai / chuyện gì / khi nào / hậu quả...", "source_refs": ["SRC-01"]}}
  ],
  "personnel_map": [
    {{
      "group": "Ban điều hành / HĐQT / Người thân (tách biệt) / Tổ chức & bên ngoài",
      "name": "Họ tên hoặc Tên tổ chức",
      "role": "Vai trò ngắn gọn",
      "period": "MM/YYYY – MM/YYYY",
      "key_action": "Hành vi / sự kiện chính (tối đa 2 câu, không lặp chi tiết đã ở Mục 4)",
      "legal_status": "Tình trạng pháp lý đúng theo nguồn (ghi rõ nếu chưa có văn bản khởi tố)",
      "source_refs": ["SRC-01"]
    }}
  ],
  "timeline_phases": [
    {{
      "phase_title": "GĐ1 (YYYY–YYYY): Tên giai đoạn",
      "summary": "Đúng 2 câu tóm tắt bối cảnh giai đoạn.",
      "events": [
        {{"date": "DD/MM/YYYY hoặc MM/YYYY", "event": "Sự kiện ngắn gọn (tối đa 2 câu)", "actors": "Nhân vật/tổ chức", "source_refs": ["SRC-01"]}}
      ]
    }}
  ],
  "mechanisms": [
    {{
      "code": "4.1",
      "title": "Tên cơ chế / vấn đề chính",
      "label": "SỰ THẬT",
      "description": "Mô tả ngắn gọn (1-2 câu)",
      "operation": "Cách vận hành cụ thể (1-2 câu)",
      "metrics": "Các số liệu đã xác thực (bắt buộc có số)",
      "actors": "Nhân vật / tổ chức liên quan",
      "source_refs": ["SRC-01", "SRC-02"]
    }}
  ],
  "reconciliation_metrics": [
    {{"metric": "Tên chỉ số", "period": "Mốc thời gian", "value": "Giá trị chính xác", "scope": "Riêng lẻ / Hợp nhất / Trước hay sau soát xét", "source_refs": ["SRC-01"]}}
  ],
  "target_profile": {{
    "has_target": true,
    "name": "Tên đối tượng trọng tâm (nếu có)",
    "short_bio": "Lý lịch ngắn (KHÔNG email/SĐT)",
    "career_milestones": "Chức vụ theo mốc thời gian",
    "confirmed_facts": [
      {{"text": "Dữ kiện đã có nguồn xác nhận (tối đa 2 câu)", "source_refs": ["SRC-01"]}}
    ],
    "unproven_items": [
      "Điểm chưa có bằng chứng hoặc chưa có văn bản công khai (ghi rõ ranh giới)"
    ],
    "disambiguation_note": "Gộp 1 đoạn ngắn các trường hợp trùng tên đã loại trừ.",
    "unverified_leads": [
      {{"text": "Manh mối chưa đủ căn cứ đồng nhất (tách khỏi kết luận)", "source_refs": ["SRC-16"]}}
    ]
  }},
  "assessment": {{
    "established_facts": "Tóm tắt các sự thật đã xác lập có nguồn trực tiếp [SRC-XX].",
    "grounded_inferences": "Chỉ nêu suy luận có căn cứ số liệu/văn bản cụ thể kèm [SRC-XX]; không suy diễn cảm tính.",
    "verification_gaps": "Các khoảng trống dữ liệu và đầu việc cần xác minh thêm."
  }},
  "review_points": [
    {{"item": "Tên điểm cần rà soát / mâu thuẫn nội bộ", "detail": "Giải thích chênh lệch ngày tháng, số liệu hoặc điểm cần thận trọng."}}
  ]
}}

=== TÊN CHUYÊN ĐỀ ===
{clean(snapshot.workspace.name)}

=== HỒ SƠ ĐÃ XÁC NHẬN (DOSSIER) ===
{chr(10).join(dossier_lines) or "(Trống)"}

=== QUAN HỆ THỰC THỂ ===
{chr(10).join(edge_lines) or "(Trống)"}

=== NHẬT KÝ & BÁO CÁO PHIÊN ĐIỀU TRA ===
{chr(10).join(report_chunks) or "(Trống)"}

=== DANH MỤC NGUỒN ĐÃ ĐÁNH SỐ ===
{source_catalog or "(Trống)"}
"""

    # Enforce user model floor: minimum gemini-3.1-flash-lite-preview (never 2.0/2.5)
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
                    "temperature": 0.1,
                    "responseMimeType": "application/json",
                },
            }
            try:
                async with httpx.AsyncClient(timeout=55.0) as client:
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
                parts = (((data.get("candidates") or [{}])[0].get("content") or {}).get("parts") or [])
                text_out = "".join(str(p.get("text") or "") for p in parts)
                parsed = _extract_json_object(text_out)
                if parsed and (parsed.get("quick_summary") or parsed.get("executive_summary")):
                    parsed["document_label"] = DOCUMENT_LABEL
                    parsed["_ai_engine"] = f"Gemini ({model_name})"
                    return parsed, registry, url_to_code
            except Exception:
                rate_limited_all = False
                continue

        if rate_limited_all:
            key_store.report_key_error(key_rec["id"], is_rate_limit=True, cooldown_sec=60.0)

    return _build_fallback_brief(snapshot, dossier_items, chat_messages, registry, url_to_code, clean), registry, url_to_code


def _esc(text: Any) -> str:
    return xml_escape(str(text or "").strip())


def _render_source_ref_links(refs: list[str], code_to_url: dict[str, str]) -> str:
    """Turn `['SRC-01', 'SRC-02']` into clickable ReportLab `<a href="...">` tags."""
    tags: list[str] = []
    for ref in refs or []:
        c = str(ref or "").strip().upper().strip("[]")
        if not c:
            continue
        url = code_to_url.get(c)
        if url:
            tags.append(f'<a href="{_esc(url)}" color="#1E3A5F"><b>[{_esc(c)}]</b></a>')
        else:
            tags.append(f"[{_esc(c)}]")
    return " ".join(tags)


def _linkify_inline_refs_rl(text: str, code_to_url: dict[str, str]) -> str:
    """Convert inline `[SRC-XX]` markers in escaped prose to clickable ReportLab links."""
    escaped = _esc(text)
    return re.sub(
        r"\[(SRC-\d+)\]",
        lambda m: _render_source_ref_links([m.group(1)], code_to_url),
        escaped,
    )


def _badge_rl(label: str) -> str:
    norm = _normalize_label(label)
    if norm == "SUY LUẬN":
        return '<font color="#8A5300"><b>[SUY LUẬN]</b></font>'
    if norm == "CẦN XÁC MINH":
        return '<font color="#9B2C2C"><b>[CẦN XÁC MINH]</b></font>'
    return '<font color="#1E6B3A"><b>[SỰ THẬT]</b></font>'


def _make_table(rows: list[list[Any]], col_widths: list[float], header_bg: Any = NAVY) -> Table:
    tbl = Table(rows, colWidths=col_widths, repeatRows=1)
    tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), header_bg),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, PAPER_ALT]),
                ("BOX", (0, 0), (-1, -1), 0.6, BORDER),
                ("INNERGRID", (0, 0), (-1, -1), 0.35, BORDER),
                ("TOPPADDING", (0, 0), (-1, -1), 3.8),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3.8),
                ("LEFTPADDING", (0, 0), (-1, -1), 4.5),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4.5),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ]
        )
    )
    return tbl


def render_classified_dossier_pdf(
    snapshot: GraphSnapshot,
    dossier_items: list[dict[str, Any]],
    brief: dict[str, Any],
    registry: list[dict[str, str]],
    url_to_code: dict[str, str],
    redact: bool = False,
    verified_only: bool = False,
) -> bytes:
    """Render the unified Chuyên án 0 → 9 Case-File PDF (A4, Unicode Sans-Serif, Navy+Crimson, zero fake stamps)."""
    clean = redact_pii if redact else (lambda x: str(x or ""))
    sans, sans_bold, sans_ital = _register_unicode_fonts()

    tz_vn = timezone(timedelta(hours=7))
    now_vn = datetime.now(tz_vn)
    file_no = f"DPN-{now_vn.strftime('%Y%m%d')}-{snapshot.workspace.id[:8].upper()}"
    case_subject = clean(brief.get("case_subject") or snapshot.workspace.name)
    code_to_url = {r["code"]: r["raw_url"] for r in registry}

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=13 * mm,
        rightMargin=13 * mm,
        topMargin=17 * mm,
        bottomMargin=16 * mm,
        title=f"Hồ sơ Chuyên án — {case_subject}",
        author="Dupin OSINT Intelligence Workbench",
    )

    styles = getSampleStyleSheet()
    st_label = ParagraphStyle("CaseLabel", parent=styles["Normal"], fontName=sans_bold, fontSize=8, textColor=CRIMSON, leading=11)
    st_title = ParagraphStyle("CaseTitle", parent=styles["Normal"], fontName=sans_bold, fontSize=14.5, textColor=NAVY, leading=18.5, spaceAfter=4)
    st_sec = ParagraphStyle("CaseSec", parent=styles["Normal"], fontName=sans_bold, fontSize=10.5, textColor=NAVY, leading=14, spaceBefore=10, spaceAfter=4, keepWithNext=True)
    st_sub = ParagraphStyle("CaseSub", parent=styles["Normal"], fontName=sans_bold, fontSize=9.2, textColor=NAVY, leading=12.5, spaceBefore=7, spaceAfter=3, keepWithNext=True)
    st_body = ParagraphStyle("CaseBody", parent=styles["Normal"], fontName=sans, fontSize=8.6, textColor=INK, leading=12.5, alignment=TA_JUSTIFY, spaceAfter=4)
    st_desc = ParagraphStyle("CaseDesc", parent=styles["Normal"], fontName=sans, fontSize=8.4, textColor=SLATE, leading=12, spaceAfter=4, keepWithNext=True)
    st_bullet = ParagraphStyle("CaseBullet", parent=styles["Normal"], fontName=sans, fontSize=8.6, textColor=INK, leading=12.6, leftIndent=8, firstLineIndent=-8, spaceAfter=4, alignment=TA_JUSTIFY)
    st_cell_hdr = ParagraphStyle("CaseCellHdr", parent=styles["Normal"], fontName=sans_bold, fontSize=7.6, textColor=colors.white, leading=10)
    st_cell = ParagraphStyle("CaseCell", parent=styles["Normal"], fontName=sans, fontSize=7.8, textColor=INK, leading=10.8)
    st_cell_b = ParagraphStyle("CaseCellB", parent=styles["Normal"], fontName=sans_bold, fontSize=7.8, textColor=INK, leading=10.8)
    st_cell_date = ParagraphStyle("CaseCellDt", parent=styles["Normal"], fontName=sans_bold, fontSize=7.7, textColor=NAVY, leading=10.5)
    st_url = ParagraphStyle("CaseUrl", parent=styles["Normal"], fontName=sans, fontSize=7.1, textColor=NAVY, leading=9.8)

    usable_w = A4[0] - 26 * mm
    story: list[Any] = []

    def _add_sec(title: str) -> None:
        story.append(Paragraph(_esc(title), st_sec))
        story.append(HRFlowable(width="100%", thickness=1.1, color=NAVY, spaceAfter=4))

    # --- 0. TRANG BÌA (GỌN ĐẦU TRANG 1) ---
    story.append(HRFlowable(width="100%", thickness=2.6, color=NAVY, spaceAfter=4))
    story.append(Paragraph(_esc(DOCUMENT_LABEL.upper()), st_label))
    story.append(Paragraph(_esc(f"HỒ SƠ CHUYÊN ÁN: {case_subject}"), st_title))

    meta_rows = [
        [
            Paragraph("Mã hồ sơ", st_cell_b),
            Paragraph(_esc(file_no), st_cell),
            Paragraph("Ngày lập", st_cell_b),
            Paragraph(_esc(now_vn.strftime("%d/%m/%Y %H:%M UTC+7")), st_cell),
        ],
        [
            Paragraph("Phạm vi dữ liệu", st_cell_b),
            Paragraph("Chỉ nguồn công khai (Public OSINT)" + (" · Đã che PII" if redact else ""), st_cell),
            Paragraph("Số nguồn & Bộ biên tập", st_cell_b),
            Paragraph(_esc(f"{len(registry)} nguồn · {brief.get('_ai_engine', 'Dupin')}"), st_cell),
        ],
        [
            Paragraph("Độ tin cậy tổng thể", st_cell_b),
            Paragraph(_esc(brief.get("confidence_rating", "Cao — xác thực đa nguồn")), st_cell),
            Paragraph("Quy ước nhãn", st_cell_b),
            Paragraph(f"{_badge_rl('SỰ THẬT')} · {_badge_rl('SUY LUẬN')} · {_badge_rl('CẦN XÁC MINH')}", st_cell),
        ],
    ]
    meta_tbl = Table(meta_rows, colWidths=[30 * mm, usable_w * 0.5 - 30 * mm, 32 * mm, usable_w * 0.5 - 32 * mm])
    meta_tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (0, -1), NAVY_SOFT),
                ("BACKGROUND", (2, 0), (2, -1), NAVY_SOFT),
                ("BACKGROUND", (1, 0), (1, -1), PAPER_ALT),
                ("BACKGROUND", (3, 0), (3, -1), PAPER_ALT),
                ("BOX", (0, 0), (-1, -1), 0.6, BORDER),
                ("INNERGRID", (0, 0), (-1, -1), 0.35, BORDER),
                ("TOPPADDING", (0, 0), (-1, -1), 3.5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
                ("LEFTPADDING", (0, 0), (-1, -1), 5),
                ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ]
        )
    )
    story.append(meta_tbl)
    story.append(Spacer(1, 3 * mm))

    # --- 1. KẾT LUẬN NHANH ---
    _add_sec("1. Kết luận nhanh")
    q_items = brief.get("quick_summary") or [
        {"label": "SỰ THẬT", "text": p, "source_refs": []} for p in (brief.get("executive_summary") or [])
    ]
    for q in q_items[:7]:
        if isinstance(q, str):
            q = {"label": "SỰ THẬT", "text": q, "source_refs": []}
        refs_html = _render_source_ref_links(q.get("source_refs") or [], code_to_url)
        line = f"• {_badge_rl(q.get('label', 'SỰ THẬT'))} {_linkify_inline_refs_rl(clean(q.get('text', '')), code_to_url)}"
        if refs_html:
            line += f" {refs_html}"
        story.append(Paragraph(line, st_bullet))

    # --- 2. BẢN ĐỒ NHÂN VẬT / TỔ CHỨC ---
    personnel = brief.get("personnel_map") or []
    if personnel:
        story.append(PageBreak())
        _add_sec("2. Bản đồ nhân vật và tổ chức liên quan")
        grouped: dict[str, list[dict[str, Any]]] = {}
        for row in personnel:
            if not isinstance(row, dict):
                continue
            grp = str(row.get("group") or "Nhân vật & tổ chức liên quan").strip()
            grouped.setdefault(grp, []).append(row)
        for grp_name, rows in grouped.items():
            story.append(Paragraph(_esc(grp_name), st_sub))
            t_rows = [
                [
                    Paragraph("Tên", st_cell_hdr),
                    Paragraph("Vai trò", st_cell_hdr),
                    Paragraph("Giai đoạn", st_cell_hdr),
                    Paragraph("Hành vi / sự kiện chính", st_cell_hdr),
                    Paragraph("Tình trạng pháp lý", st_cell_hdr),
                    Paragraph("Nguồn", st_cell_hdr),
                ]
            ]
            for r in rows:
                refs_html = _render_source_ref_links(r.get("source_refs") or [], code_to_url) or "—"
                t_rows.append(
                    [
                        Paragraph(_esc(clean(r.get("name", ""))), st_cell_b),
                        Paragraph(_esc(clean(r.get("role", ""))), st_cell),
                        Paragraph(_esc(clean(r.get("period", ""))), st_cell),
                        Paragraph(_linkify_inline_refs_rl(clean(r.get("key_action", "")), code_to_url), st_cell),
                        Paragraph(_esc(clean(r.get("legal_status", ""))), st_cell),
                        Paragraph(refs_html, st_cell),
                    ]
                )
            story.append(_make_table(t_rows, [27 * mm, 29 * mm, 21 * mm, usable_w - 130 * mm, 35 * mm, 18 * mm]))
            story.append(Spacer(1, 2 * mm))

    # --- 3. DÒNG THỜI GIAN THEO GIAI ĐOẠN ---
    phases = brief.get("timeline_phases") or []
    if phases:
        _add_sec("3. Dòng thời gian diễn biến theo giai đoạn")
        for ph in phases:
            if not isinstance(ph, dict):
                continue
            story.append(Paragraph(_esc(clean(ph.get("phase_title", ""))), st_sub))
            if ph.get("summary"):
                story.append(Paragraph(_esc(clean(ph.get("summary", ""))), st_desc))
            evs = ph.get("events") or []
            if evs:
                t_rows = [
                    [
                        Paragraph("Ngày / Mốc", st_cell_hdr),
                        Paragraph("Sự kiện", st_cell_hdr),
                        Paragraph("Nhân vật / Tổ chức", st_cell_hdr),
                        Paragraph("Nguồn", st_cell_hdr),
                    ]
                ]
                for ev in evs:
                    if not isinstance(ev, dict):
                        continue
                    refs_html = _render_source_ref_links(ev.get("source_refs") or [], code_to_url) or "—"
                    t_rows.append(
                        [
                            Paragraph(_esc(clean(ev.get("date", ""))), st_cell_date),
                            Paragraph(_linkify_inline_refs_rl(clean(ev.get("event", "")), code_to_url), st_cell),
                            Paragraph(_esc(clean(ev.get("actors", ""))), st_cell),
                            Paragraph(refs_html, st_cell),
                        ]
                    )
                story.append(_make_table(t_rows, [25 * mm, usable_w - 83 * mm, 39 * mm, 19 * mm]))
                story.append(Spacer(1, 2 * mm))

    # --- 4. CÁC CƠ CHẾ / VẤN ĐỀ CHÍNH ---
    mechanisms = brief.get("mechanisms") or []
    if mechanisms:
        _add_sec("4. Các cơ chế và vấn đề trọng yếu")
        for idx, m in enumerate(mechanisms[:6], 1):
            if not isinstance(m, dict):
                continue
            m_code = clean(m.get("code") or f"4.{idx}")
            m_title = clean(m.get("title") or "")
            refs_html = _render_source_ref_links(m.get("source_refs") or [], code_to_url) or "—"
            card_rows = [
                [
                    Paragraph(f"<b>{_esc(m_code)}. {_esc(m_title)}</b> &nbsp; {_badge_rl(m.get('label', 'SỰ THẬT'))}", st_cell_b),
                    Paragraph("", st_cell),
                ],
                [Paragraph("<b>Mô tả</b>", st_cell), Paragraph(_linkify_inline_refs_rl(clean(m.get("description", "")), code_to_url), st_cell)],
                [Paragraph("<b>Cách vận hành</b>", st_cell), Paragraph(_linkify_inline_refs_rl(clean(m.get("operation", "")), code_to_url), st_cell)],
                [Paragraph("<b>Số liệu</b>", st_cell), Paragraph(_linkify_inline_refs_rl(clean(m.get("metrics", "")), code_to_url), st_cell_b)],
                [Paragraph("<b>Nhân vật liên quan</b>", st_cell), Paragraph(_esc(clean(m.get("actors", ""))), st_cell)],
                [Paragraph("<b>Nguồn</b>", st_cell), Paragraph(refs_html, st_cell)],
            ]
            c_tbl = Table(card_rows, colWidths=[31 * mm, usable_w - 31 * mm])
            c_tbl.setStyle(
                TableStyle(
                    [
                        ("SPAN", (0, 0), (1, 0)),
                        ("BACKGROUND", (0, 0), (1, 0), NAVY_SOFT),
                        ("LINEBEFORE", (0, 0), (0, -1), 2.5, NAVY),
                        ("BOX", (0, 0), (-1, -1), 0.5, BORDER),
                        ("INNERGRID", (0, 1), (-1, -1), 0.3, BORDER),
                        ("TOPPADDING", (0, 0), (-1, -1), 3.5),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
                        ("LEFTPADDING", (0, 0), (-1, -1), 5),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                        ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ]
                )
            )
            story.append(c_tbl)
            story.append(Spacer(1, 2.5 * mm))

    # --- 5. BẢNG SỐ LIỆU ĐỐI CHIẾU ---
    metrics = brief.get("reconciliation_metrics") or []
    # Guarantee verified_only claims are represented if fallback/AI didn't include them
    if verified_only and not metrics:
        for vc in _extract_verified_claims(snapshot, dossier_items, verified_only=True)[:20]:
            if _is_personal_contact_item(vc.get("key", ""), str(vc.get("value", ""))):
                continue
            code = url_to_code.get(str(vc.get("source_url") or "").strip().rstrip("/").lower(), "")
            metrics.append(
                {
                    "metric": f"{vc['entity']} — {vc['key']}",
                    "period": "Theo nguồn",
                    "value": vc["value"],
                    "scope": "Dữ kiện đã kiểm chứng",
                    "source_refs": [code] if code else [],
                }
            )
    if metrics:
        _add_sec("5. Bảng số liệu và dữ kiện đối chiếu theo mốc")
        m_rows = [
            [
                Paragraph("Chỉ số / Hạng mục", st_cell_hdr),
                Paragraph("Mốc thời gian", st_cell_hdr),
                Paragraph("Giá trị", st_cell_hdr),
                Paragraph("Phạm vi / Ghi chú", st_cell_hdr),
                Paragraph("Nguồn", st_cell_hdr),
            ]
        ]
        for mt in metrics:
            if not isinstance(mt, dict):
                continue
            refs_html = _render_source_ref_links(mt.get("source_refs") or [], code_to_url) or "—"
            m_rows.append(
                [
                    Paragraph(_esc(clean(mt.get("metric", ""))), st_cell_b),
                    Paragraph(_esc(clean(mt.get("period", ""))), st_cell_date),
                    Paragraph(_esc(clean(mt.get("value", ""))), st_cell_b),
                    Paragraph(_esc(clean(mt.get("scope", ""))), st_cell),
                    Paragraph(refs_html, st_cell),
                ]
            )
        story.append(_make_table(m_rows, [38 * mm, 24 * mm, 46 * mm, usable_w - 127 * mm, 19 * mm]))
        story.append(Spacer(1, 2 * mm))

    # --- 6. HỒ SƠ ĐỐI TƯỢNG TRỌNG TÂM ---
    tp = brief.get("target_profile") or {}
    if isinstance(tp, dict) and tp.get("has_target"):
        _add_sec(f"6. Hồ sơ đối tượng trọng tâm: {clean(tp.get('name') or case_subject)}")
        bio_parts = []
        if tp.get("short_bio"):
            bio_parts.append(f"<b>Lý lịch ngắn:</b> {_linkify_inline_refs_rl(clean(tp['short_bio']), code_to_url)}")
        if tp.get("career_milestones"):
            bio_parts.append(f"<b>Chức vụ theo mốc:</b> {_linkify_inline_refs_rl(clean(tp['career_milestones']), code_to_url)}")
        if bio_parts:
            bio_tbl = Table([[Paragraph("<br/>".join(bio_parts), st_cell)]], colWidths=[usable_w])
            bio_tbl.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, -1), PAPER_ALT),
                        ("BOX", (0, 0), (-1, -1), 0.5, BORDER),
                        ("TOPPADDING", (0, 0), (-1, -1), 5),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                        ("LEFTPADDING", (0, 0), (-1, -1), 6),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                    ]
                )
            )
            story.append(bio_tbl)
            story.append(Spacer(1, 2 * mm))

        conf_list = tp.get("confirmed_facts") or []
        unpr_list = tp.get("unproven_items") or []
        if conf_list or unpr_list:
            left_lines = []
            for cf in conf_list:
                if isinstance(cf, dict):
                    r_h = _render_source_ref_links(cf.get("source_refs") or [], code_to_url)
                    left_lines.append(f"• {_badge_rl('SỰ THẬT')} {_linkify_inline_refs_rl(clean(cf.get('text', '')), code_to_url)} {r_h}")
                else:
                    left_lines.append(f"• {_badge_rl('SỰ THẬT')} {_esc(clean(cf))}")
            right_lines = [f"• {_badge_rl('CẦN XÁC MINH')} {_esc(clean(u))}" for u in unpr_list]
            two_tbl = Table(
                [
                    [
                        Paragraph('<font color="#1E6B3A"><b>Đã có nguồn xác nhận</b></font>', st_cell_b),
                        Paragraph('<font color="#9B2C2C"><b>Chưa có bằng chứng / Không kết luận</b></font>', st_cell_b),
                    ],
                    [
                        Paragraph("<br/>".join(left_lines) or "—", st_cell),
                        Paragraph("<br/>".join(right_lines) or "—", st_cell),
                    ],
                ],
                colWidths=[usable_w * 0.5, usable_w * 0.5],
            )
            two_tbl.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (0, 0), FACT_BG),
                        ("BACKGROUND", (1, 0), (1, 0), VERIFY_BG),
                        ("BOX", (0, 0), (-1, -1), 0.5, BORDER),
                        ("INNERGRID", (0, 0), (-1, -1), 0.35, BORDER),
                        ("TOPPADDING", (0, 0), (-1, -1), 4.5),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 4.5),
                        ("LEFTPADDING", (0, 0), (-1, -1), 5.5),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 5.5),
                        ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ]
                )
            )
            story.append(two_tbl)
            story.append(Spacer(1, 2 * mm))

        if tp.get("disambiguation_note"):
            story.append(
                Paragraph(
                    f"<b>Loại trừ trùng tên:</b> {_linkify_inline_refs_rl(clean(tp['disambiguation_note']), code_to_url)}",
                    st_body,
                )
            )
        for ul in tp.get("unverified_leads") or []:
            if isinstance(ul, dict):
                r_h = _render_source_ref_links(ul.get("source_refs") or [], code_to_url)
                story.append(
                    Paragraph(
                        f"{_badge_rl('CẦN XÁC MINH')} <b>Liên hệ chưa xác minh:</b> "
                        f"{_linkify_inline_refs_rl(clean(ul.get('text', '')), code_to_url)} {r_h}",
                        st_body,
                    )
                )

    # --- 7. ĐÁNH GIÁ TỔNG HỢP (3 CẤP ĐỘ) ---
    assess = brief.get("assessment") or {}
    if isinstance(assess, dict) and any(assess.values()):
        _add_sec("7. Đánh giá tổng hợp (tách 3 cấp độ chứng cứ)")
        a_rows = [
            [Paragraph("Phân loại", st_cell_hdr), Paragraph("Nội dung đánh giá", st_cell_hdr)],
            [
                Paragraph(f"{_badge_rl('SỰ THẬT')}<br/><b>Sự thật đã xác lập</b>", st_cell),
                Paragraph(_linkify_inline_refs_rl(clean(assess.get("established_facts", "")), code_to_url) or "—", st_cell),
            ],
            [
                Paragraph(f"{_badge_rl('SUY LUẬN')}<br/><b>Suy luận có căn cứ</b>", st_cell),
                Paragraph(_linkify_inline_refs_rl(clean(assess.get("grounded_inferences", "")), code_to_url) or "—", st_cell),
            ],
            [
                Paragraph(f"{_badge_rl('CẦN XÁC MINH')}<br/><b>Khoảng trống cần xác minh</b>", st_cell),
                Paragraph(_linkify_inline_refs_rl(clean(assess.get("verification_gaps", "")), code_to_url) or "—", st_cell),
            ],
        ]
        story.append(_make_table(a_rows, [40 * mm, usable_w - 40 * mm]))
        story.append(Spacer(1, 2 * mm))

    # --- 8. ĐIỂM CẦN RÀ SOÁT ---
    reviews = brief.get("review_points") or []
    if reviews:
        _add_sec("8. Điểm cần rà soát (mâu thuẫn nội bộ & điểm cần thận trọng)")
        r_rows = [[Paragraph("Hạng mục rà soát", st_cell_hdr), Paragraph("Phân tích & cách xử lý", st_cell_hdr)]]
        for rv in reviews:
            if isinstance(rv, dict):
                r_rows.append(
                    [
                        Paragraph(_esc(clean(rv.get("item", ""))), st_cell_b),
                        Paragraph(_linkify_inline_refs_rl(clean(rv.get("detail", "")), code_to_url), st_cell),
                    ]
                )
        story.append(_make_table(r_rows, [48 * mm, usable_w - 48 * mm]))
        story.append(Spacer(1, 2 * mm))

    # --- 9. PHỤ LỤC NGUỒN DẪN CHỨNG ---
    _add_sec(f"9. Phụ lục nguồn dẫn chứng ({len(registry)} nguồn)")
    if registry:
        s_rows = [
            [
                Paragraph("Mã", st_cell_hdr),
                Paragraph("Tiêu đề tóm lược", st_cell_hdr),
                Paragraph("Cơ quan / Báo", st_cell_hdr),
                Paragraph("URL", st_cell_hdr),
            ]
        ]
        for r in registry:
            s_rows.append(
                [
                    Paragraph(f"<b>[{_esc(r['code'])}]</b>", st_cell_date),
                    Paragraph(_esc(r["title"][:110]), st_cell),
                    Paragraph(_esc(r.get("org") or _infer_source_org(r["raw_url"])), st_cell),
                    Paragraph(f'<a href="{_esc(r["raw_url"])}" color="#1E3A5F">{_esc(r["url"])}</a>', st_url),
                ]
            )
        story.append(_make_table(s_rows, [16 * mm, 62 * mm, 32 * mm, usable_w - 110 * mm]))
    else:
        story.append(Paragraph("Chưa có URL nguồn công khai nào được ghi nhận.", st_body))

    def _draw_chrome(canvas: Any, _doc: Any) -> None:
        w, h = A4
        canvas.saveState()
        if canvas.getPageNumber() > 1:
            canvas.setFont(sans, 7.5)
            canvas.setFillColor(MUTED)
            canvas.drawString(13 * mm, h - 10.5 * mm, DOCUMENT_LABEL)
            canvas.drawRightString(w - 13 * mm, h - 10.5 * mm, case_subject[:55])
            canvas.setStrokeColor(BORDER)
            canvas.setLineWidth(0.5)
            canvas.line(13 * mm, h - 12.5 * mm, w - 13 * mm, h - 12.5 * mm)

        canvas.setStrokeColor(BORDER)
        canvas.setLineWidth(0.5)
        canvas.line(13 * mm, 12.5 * mm, w - 13 * mm, 12.5 * mm)
        canvas.setFont(sans, 7.5)
        canvas.setFillColor(MUTED)
        canvas.drawString(13 * mm, 8.5 * mm, f"Mã hồ sơ: {file_no} · Dupin OSINT")
        canvas.setFont(sans_bold, 7.5)
        canvas.setFillColor(NAVY)
        canvas.drawRightString(w - 13 * mm, 8.5 * mm, f"Trang {canvas.getPageNumber()}")
        canvas.restoreState()

    doc.build(story, onFirstPage=_draw_chrome, onLaterPages=_draw_chrome)
    return buf.getvalue()


def render_case_dossier_html(
    snapshot: GraphSnapshot,
    dossier_items: list[dict[str, Any]],
    brief: dict[str, Any],
    registry: list[dict[str, str]],
    url_to_code: dict[str, str],
    redact: bool = False,
    verified_only: bool = False,
) -> str:
    """Render a self-contained A4 Print-Ready HTML Case-File (Chuyên án 0 → 9) with badge pills & @page numbering."""
    clean = redact_pii if redact else (lambda x: str(x or ""))
    esc = lambda x: html_lib.escape(clean(x))
    tz_vn = timezone(timedelta(hours=7))
    now_vn = datetime.now(tz_vn)
    file_no = f"DPN-{now_vn.strftime('%Y%m%d')}-{snapshot.workspace.id[:8].upper()}"
    case_subject = esc(brief.get("case_subject") or snapshot.workspace.name)
    code_to_url = {r["code"]: r["raw_url"] for r in registry}

    def _badge_html(lbl: str) -> str:
        n = _normalize_label(lbl)
        cls = "b-infer" if n == "SUY LUẬN" else ("b-verify" if n == "CẦN XÁC MINH" else "b-fact")
        return f'<span class="badge {cls}">{n}</span>'

    def _refs_html(refs: list[str]) -> str:
        out = []
        for r in refs or []:
            c = str(r or "").strip().upper().strip("[]")
            if not c:
                continue
            u = code_to_url.get(c)
            if u:
                out.append(f'<a class="src-ref" href="{html_lib.escape(u)}" target="_blank" rel="noopener">[{c}]</a>')
            else:
                out.append(f'<span class="src-ref">[{html_lib.escape(c)}]</span>')
        return " ".join(out)

    def _linkify_html(txt: str) -> str:
        return re.sub(r"\[(SRC-\d+)\]", lambda m: _refs_html([m.group(1)]), esc(txt))

    # 1. Quick summary
    q_items = brief.get("quick_summary") or []
    summary_li = "".join(
        f"<li>{_badge_html(q.get('label', 'SỰ THẬT'))} {_linkify_html(q.get('text', ''))} {_refs_html(q.get('source_refs') or [])}</li>"
        for q in q_items[:7]
        if isinstance(q, dict)
    )

    # 2. Personnel
    p_html = ""
    personnel = brief.get("personnel_map") or []
    if personnel:
        grouped: dict[str, list[dict[str, Any]]] = {}
        for r in personnel:
            if isinstance(r, dict):
                grouped.setdefault(str(r.get("group") or "Nhân vật & tổ chức liên quan"), []).append(r)
        parts = ['<div class="page-break"></div><h2 class="sec-head">2. Bản đồ nhân vật và tổ chức liên quan</h2>']
        for grp, rows in grouped.items():
            trs = "".join(
                f"<tr><td><strong>{esc(r.get('name', ''))}</strong></td><td>{esc(r.get('role', ''))}</td>"
                f"<td class='nowrap'>{esc(r.get('period', ''))}</td><td>{_linkify_html(r.get('key_action', ''))}</td>"
                f"<td>{esc(r.get('legal_status', ''))}</td><td>{_refs_html(r.get('source_refs') or []) or '—'}</td></tr>"
                for r in rows
            )
            parts.append(
                f"<h3 class='subhead'>{esc(grp)}</h3><table class='data-table'><thead><tr>"
                f"<th style='width:15%'>Tên</th><th style='width:17%'>Vai trò</th><th style='width:12%'>Giai đoạn</th>"
                f"<th style='width:27%'>Hành vi / sự kiện chính</th><th style='width:19%'>Tình trạng pháp lý</th><th style='width:10%'>Nguồn</th>"
                f"</tr></thead><tbody>{trs}</tbody></table>"
            )
        p_html = "".join(parts)

    # 3. Timeline
    t_html = ""
    phases = brief.get("timeline_phases") or []
    if phases:
        parts = ['<h2 class="sec-head">3. Dòng thời gian diễn biến theo giai đoạn</h2>']
        for ph in phases:
            if not isinstance(ph, dict):
                continue
            trs = "".join(
                f"<tr><td class='nowrap col-date'>{esc(ev.get('date', ''))}</td><td>{_linkify_html(ev.get('event', ''))}</td>"
                f"<td>{esc(ev.get('actors', ''))}</td><td>{_refs_html(ev.get('source_refs') or []) or '—'}</td></tr>"
                for ev in (ph.get("events") or [])
                if isinstance(ev, dict)
            )
            parts.append(
                f"<h3 class='subhead'>{esc(ph.get('phase_title', ''))}</h3>"
                + (f"<p class='phase-desc'>{esc(ph.get('summary', ''))}</p>" if ph.get("summary") else "")
                + f"<table class='data-table'><thead><tr><th style='width:15%'>Ngày / Mốc</th><th style='width:52%'>Sự kiện</th>"
                f"<th style='width:22%'>Nhân vật / Tổ chức</th><th style='width:11%'>Nguồn</th></tr></thead><tbody>{trs}</tbody></table>"
            )
        t_html = "".join(parts)

    # 4. Mechanisms
    m_html = ""
    mechanisms = brief.get("mechanisms") or []
    if mechanisms:
        cards = []
        for idx, m in enumerate(mechanisms[:6], 1):
            if not isinstance(m, dict):
                continue
            cards.append(
                f"<div class='mech-card'><div class='mech-head'><span class='mech-num'>{esc(m.get('code') or f'4.{idx}')}</span> "
                f"<span>{esc(m.get('title', ''))}</span> {_badge_html(m.get('label', 'SỰ THẬT'))}</div>"
                f"<dl class='mech-dl'>"
                f"<dt>Mô tả</dt><dd>{_linkify_html(m.get('description', ''))}</dd>"
                f"<dt>Cách vận hành</dt><dd>{_linkify_html(m.get('operation', ''))}</dd>"
                f"<dt>Số liệu</dt><dd><strong>{_linkify_html(m.get('metrics', ''))}</strong></dd>"
                f"<dt>Nhân vật liên quan</dt><dd>{esc(m.get('actors', ''))}</dd>"
                f"<dt>Nguồn</dt><dd>{_refs_html(m.get('source_refs') or []) or '—'}</dd>"
                f"</dl></div>"
            )
        m_html = f'<h2 class="sec-head">4. Các cơ chế và vấn đề trọng yếu</h2>{"".join(cards)}'

    # 5. Reconciliation metrics
    metrics = brief.get("reconciliation_metrics") or []
    f_html = ""
    if metrics:
        trs = "".join(
            f"<tr><td><strong>{esc(mt.get('metric', ''))}</strong></td><td class='nowrap col-date'>{esc(mt.get('period', ''))}</td>"
            f"<td><strong>{esc(mt.get('value', ''))}</strong></td><td>{esc(mt.get('scope', ''))}</td>"
            f"<td>{_refs_html(mt.get('source_refs') or []) or '—'}</td></tr>"
            for mt in metrics
            if isinstance(mt, dict)
        )
        f_html = (
            '<h2 class="sec-head">5. Bảng số liệu và dữ kiện đối chiếu theo mốc</h2>'
            '<table class="data-table"><thead><tr><th style="width:23%">Chỉ số / Hạng mục</th><th style="width:13%">Mốc</th>'
            '<th style="width:27%">Giá trị</th><th style="width:25%">Phạm vi / Ghi chú</th><th style="width:12%">Nguồn</th></tr></thead>'
            f"<tbody>{trs}</tbody></table>"
        )

    # 6. Target profile
    tp = brief.get("target_profile") or {}
    tp_html = ""
    if isinstance(tp, dict) and tp.get("has_target"):
        conf_li = "".join(
            f"<li>{_badge_html('SỰ THẬT')} {_linkify_html(c.get('text', ''))} {_refs_html(c.get('source_refs') or [])}</li>"
            for c in (tp.get("confirmed_facts") or [])
            if isinstance(c, dict)
        )
        unpr_li = "".join(f"<li>{_badge_html('CẦN XÁC MINH')} {esc(u)}</li>" for u in (tp.get("unproven_items") or []))
        unv_boxes = "".join(
            f"<div class='note-box'>{_badge_html('CẦN XÁC MINH')} <strong>Liên hệ chưa xác minh:</strong> "
            f"{_linkify_html(u.get('text', ''))} {_refs_html(u.get('source_refs') or [])}</div>"
            for u in (tp.get("unverified_leads") or [])
            if isinstance(u, dict)
        )
        tp_html = (
            f'<h2 class="sec-head">6. Hồ sơ đối tượng trọng tâm: {esc(tp.get("name") or snapshot.workspace.name)}</h2>'
            + (
                f"<div class='profile-box'><strong>Lý lịch ngắn:</strong> {_linkify_html(tp.get('short_bio', ''))}<br/>"
                f"<strong>Chức vụ theo mốc:</strong> {_linkify_html(tp.get('career_milestones', ''))}</div>"
                if (tp.get("short_bio") or tp.get("career_milestones"))
                else ""
            )
            + f"<table class='two-col-table'><thead><tr><th class='ok-h'>Đã có nguồn xác nhận</th>"
            f"<th class='no-h'>Chưa có bằng chứng / Không kết luận</th></tr></thead>"
            f"<tbody><tr><td><ul>{conf_li or '<li>—</li>'}</ul></td><td><ul>{unpr_li or '<li>—</li>'}</ul></td></tr></tbody></table>"
            + (
                f"<div class='profile-box'><strong>Loại trừ trùng tên:</strong> {_linkify_html(tp.get('disambiguation_note', ''))}</div>"
                if tp.get("disambiguation_note")
                else ""
            )
            + unv_boxes
        )

    # 7. Assessment
    assess = brief.get("assessment") or {}
    a_html = ""
    if isinstance(assess, dict) and any(assess.values()):
        a_html = (
            '<h2 class="sec-head">7. Đánh giá tổng hợp (tách 3 cấp độ chứng cứ)</h2>'
            '<table class="data-table"><thead><tr><th style="width:22%">Phân loại</th><th>Nội dung đánh giá</th></tr></thead><tbody>'
            f"<tr><td>{_badge_html('SỰ THẬT')}<div class='assess-lbl'>Sự thật đã xác lập</div></td><td>{_linkify_html(assess.get('established_facts', ''))}</td></tr>"
            f"<tr><td>{_badge_html('SUY LUẬN')}<div class='assess-lbl'>Suy luận có căn cứ</div></td><td>{_linkify_html(assess.get('grounded_inferences', ''))}</td></tr>"
            f"<tr><td>{_badge_html('CẦN XÁC MINH')}<div class='assess-lbl'>Khoảng trống cần xác minh</div></td><td>{_linkify_html(assess.get('verification_gaps', ''))}</td></tr>"
            "</tbody></table>"
        )

    # 8. Review points
    reviews = brief.get("review_points") or []
    r_html = ""
    if reviews:
        trs = "".join(
            f"<tr><td style='width:28%'><strong>{esc(rv.get('item', ''))}</strong></td><td>{_linkify_html(rv.get('detail', ''))}</td></tr>"
            for rv in reviews
            if isinstance(rv, dict)
        )
        r_html = (
            '<h2 class="sec-head">8. Điểm cần rà soát (mâu thuẫn nội bộ &amp; điểm cần thận trọng)</h2>'
            '<table class="data-table"><thead><tr><th style="width:28%">Hạng mục rà soát</th><th>Phân tích &amp; cách xử lý</th></tr></thead>'
            f"<tbody>{trs}</tbody></table>"
        )

    # 9. Source appendix
    src_trs = "".join(
        f"<tr><td class='nowrap col-date'>[{r['code']}]</td><td>{esc(r['title'])}</td>"
        f"<td class='nowrap'>{esc(r.get('org') or _infer_source_org(r['raw_url']))}</td>"
        f"<td class='url-cell'><a href='{html_lib.escape(r['raw_url'])}' target='_blank' rel='noopener'>{esc(r['url'])}</a></td></tr>"
        for r in registry
    )

    return f"""<!DOCTYPE html>
<html lang="vi">
<head>
<meta charset="utf-8"/>
<title>Hồ sơ Chuyên án — {case_subject}</title>
<style>
  @page {{
    size: A4 portrait;
    margin: 15mm 12mm 15mm 12mm;
    @top-left {{ content: "{DOCUMENT_LABEL}"; font-family: "Segoe UI", Arial, sans-serif; font-size: 7.5pt; color: #5C6B7A; }}
    @top-right {{ content: "Dupin OSINT · {file_no}"; font-family: "Segoe UI", Arial, sans-serif; font-size: 7.5pt; color: #5C6B7A; }}
    @bottom-left {{ content: "Mã hồ sơ: {file_no}"; font-family: "Segoe UI", Arial, sans-serif; font-size: 7.5pt; color: #5C6B7A; }}
    @bottom-right {{ content: "Trang " counter(page) " / " counter(pages); font-family: "Segoe UI", Arial, sans-serif; font-size: 7.5pt; font-weight: 600; color: #1E3A5F; }}
  }}
  @page :first {{ @top-left {{ content: none; }} @top-right {{ content: none; }} }}
  * {{ box-sizing: border-box; }}
  body {{ font-family: "Segoe UI", "Inter", Arial, sans-serif; font-size: 9.2pt; line-height: 1.48; color: #1A202C; margin: 0; background: #E2E8F0; padding: 18px 0; }}
  .doc-wrap {{ max-width: 210mm; margin: 0 auto; background: #FFFFFF; padding: 16mm 13mm; box-shadow: 0 2px 14px rgba(15,23,42,0.12); }}
  .toolbar {{ display: flex; justify-content: flex-end; margin-bottom: 10px; }}
  .btn {{ background: #1E3A5F; color: #FFFFFF; border: none; padding: 6px 14px; font-size: 12px; border-radius: 3px; cursor: pointer; font-weight: 600; }}
  .cover-banner {{ border-top: 4px solid #1E3A5F; border-bottom: 1px solid #CBD5E1; padding: 10px 0 8px 0; margin-bottom: 10px; }}
  .doc-label {{ font-size: 8pt; font-weight: 700; letter-spacing: 0.05em; text-transform: uppercase; color: #9B2C2C; margin-bottom: 3px; }}
  h1.case-title {{ font-size: 16pt; line-height: 1.25; color: #1E3A5F; margin: 0 0 8px 0; }}
  .meta-grid {{ width: 100%; border-collapse: collapse; font-size: 8.4pt; }}
  .meta-grid td {{ padding: 4px 8px; border: 1px solid #E2E8F0; background: #F8FAFC; }}
  .meta-grid td.k {{ font-weight: 600; color: #1E3A5F; width: 18%; background: #F1F5F9; }}
  .legend-bar {{ display: flex; gap: 14px; flex-wrap: wrap; font-size: 8pt; color: #475569; background: #F8FAFC; border: 1px solid #E2E8F0; padding: 5px 10px; margin: 8px 0 10px 0; border-radius: 3px; }}
  h2.sec-head {{ font-size: 11.2pt; color: #1E3A5F; border-bottom: 1.5px solid #1E3A5F; padding-bottom: 3px; margin: 14px 0 7px 0; page-break-after: avoid; }}
  h3.subhead {{ font-size: 9.5pt; color: #1E3A5F; margin: 10px 0 4px 0; page-break-after: avoid; }}
  p.phase-desc {{ margin: 0 0 5px 0; color: #334155; font-size: 8.6pt; page-break-after: avoid; }}
  .exec-list {{ margin: 6px 0 0 0; padding-left: 16px; }}
  .exec-list li {{ margin-bottom: 6px; text-align: justify; }}
  .page-break {{ page-break-before: always; break-before: page; }}
  .badge {{ display: inline-block; font-size: 7.2pt; font-weight: 700; padding: 1px 5px; border-radius: 3px; vertical-align: middle; margin-right: 3px; white-space: nowrap; }}
  .b-fact {{ background: #E6F4EA; color: #1E6B3A; border: 1px solid #B7DFC5; }}
  .b-infer {{ background: #FEF7E0; color: #8A5300; border: 1px solid #F5D88A; }}
  .b-verify {{ background: #FCE8E6; color: #9B2C2C; border: 1px solid #F3B7B1; }}
  a.src-ref {{ color: #1E3A5F; font-weight: 600; font-size: 8pt; text-decoration: none; white-space: nowrap; }}
  table.data-table {{ width: 100%; border-collapse: collapse; margin: 3px 0 8px 0; font-size: 8.2pt; }}
  table.data-table thead {{ display: table-header-group; }}
  table.data-table tr {{ break-inside: avoid; }}
  table.data-table th {{ background: #1E3A5F; color: #FFFFFF; font-weight: 600; text-align: left; padding: 4px 6px; border: 1px solid #1E3A5F; font-size: 7.8pt; }}
  table.data-table td {{ padding: 4px 6px; border: 1px solid #CBD5E1; vertical-align: top; }}
  table.data-table tbody tr:nth-child(even) {{ background: #F8FAFC; }}
  .nowrap {{ white-space: nowrap; }}
  .col-date {{ font-weight: 600; color: #1E3A5F; }}
  .mech-card {{ border: 1px solid #CBD5E1; border-left: 3.5px solid #1E3A5F; border-radius: 3px; padding: 7px 10px; margin-bottom: 8px; break-inside: avoid; }}
  .mech-head {{ font-weight: 700; font-size: 9.4pt; color: #1E3A5F; margin-bottom: 5px; display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }}
  .mech-num {{ background: #1E3A5F; color: #FFFFFF; padding: 1px 6px; border-radius: 2px; font-size: 8pt; }}
  dl.mech-dl {{ margin: 0; display: grid; grid-template-columns: 115px 1fr; gap: 4px 10px; font-size: 8.4pt; }}
  dl.mech-dl dt {{ font-weight: 600; color: #475569; }}
  dl.mech-dl dd {{ margin: 0; }}
  .profile-box {{ background: #F8FAFC; border: 1px solid #CBD5E1; border-radius: 3px; padding: 7px 10px; margin-bottom: 7px; font-size: 8.6pt; }}
  .two-col-table {{ width: 100%; border-collapse: collapse; margin: 6px 0 8px 0; font-size: 8.3pt; }}
  .two-col-table th {{ width: 50%; padding: 5px 8px; text-align: left; border: 1px solid #CBD5E1; }}
  .two-col-table th.ok-h {{ background: #E6F4EA; color: #1E6B3A; }}
  .two-col-table th.no-h {{ background: #FCE8E6; color: #9B2C2C; }}
  .two-col-table td {{ vertical-align: top; padding: 6px 8px; border: 1px solid #CBD5E1; }}
  .two-col-table ul {{ margin: 0; padding-left: 15px; }}
  .two-col-table li {{ margin-bottom: 5px; }}
  .note-box {{ border: 1px solid #E2E8F0; border-left: 3px solid #9B2C2C; background: #FFFDFB; padding: 6px 9px; margin-top: 6px; font-size: 8.4pt; }}
  .assess-lbl {{ font-weight: 700; color: #1E3A5F; margin-top: 3px; font-size: 8.2pt; }}
  .url-cell {{ word-break: break-all; font-size: 7.4pt; }}
  .url-cell a {{ color: #1E3A5F; text-decoration: none; }}
  @media print {{ .toolbar {{ display: none; }} body {{ background: #FFFFFF; padding: 0; }} .doc-wrap {{ box-shadow: none; padding: 0; max-width: none; }} }}
</style>
</head>
<body>
<div class="doc-wrap">
  <div class="toolbar"><button class="btn" onclick="window.print()">In / Lưu PDF A4 (Ctrl+P)</button></div>
  <div class="cover-banner">
    <div class="doc-label">{DOCUMENT_LABEL}</div>
    <h1 class="case-title">HỒ SƠ CHUYÊN ÁN: {case_subject}</h1>
    <table class="meta-grid">
      <tr><td class="k">Mã hồ sơ</td><td>{file_no}</td><td class="k">Ngày lập</td><td>{now_vn.strftime("%d/%m/%Y %H:%M UTC+7")}</td></tr>
      <tr><td class="k">Phạm vi dữ liệu</td><td>Chỉ nguồn công khai (Public OSINT){" · Đã che PII" if redact else ""}</td><td class="k">Số nguồn dẫn</td><td>{len(registry)} nguồn · {esc(brief.get("_ai_engine", "Dupin"))}</td></tr>
      <tr><td class="k">Độ tin cậy</td><td colspan="3">{esc(brief.get("confidence_rating", "Cao — xác thực đa nguồn"))}</td></tr>
    </table>
  </div>
  <div class="legend-bar">
    <strong>Quy ước nhãn:</strong>
    <span>{_badge_html("SỰ THẬT")} Có nguồn trực tiếp</span>
    <span>{_badge_html("SUY LUẬN")} Rút ra từ dữ kiện, có nêu căn cứ số liệu/văn bản</span>
    <span>{_badge_html("CẦN XÁC MINH")} Chưa đủ căn cứ kết luận</span>
  </div>
  <h2 class="sec-head" style="margin-top:8px;">1. Kết luận nhanh</h2>
  <ul class="exec-list">{summary_li}</ul>
  {p_html}
  {t_html}
  {m_html}
  {f_html}
  {tp_html}
  {a_html}
  {r_html}
  <h2 class="sec-head">9. Phụ lục nguồn dẫn chứng ({len(registry)} nguồn)</h2>
  <table class="data-table">
    <thead><tr><th style="width:9%">Mã</th><th style="width:36%">Tiêu đề tóm lược</th><th style="width:17%">Cơ quan / Báo</th><th style="width:38%">URL</th></tr></thead>
    <tbody>{src_trs or "<tr><td colspan='4'>Chưa có URL nguồn công khai.</td></tr>"}</tbody>
  </table>
</div>
</body>
</html>"""


def render_case_dossier_docx(
    snapshot: GraphSnapshot,
    dossier_items: list[dict[str, Any]],
    brief: dict[str, Any],
    registry: list[dict[str, str]],
    url_to_code: dict[str, str],
    redact: bool = False,
) -> bytes:
    """Build a valid Word (.docx) Case-File following the Chuyên án 0 → 9 structure (pure Python stdlib OpenXML)."""
    clean = redact_pii if redact else (lambda x: str(x or ""))
    tz_vn = timezone(timedelta(hours=7))
    now_vn = datetime.now(tz_vn)
    file_no = f"DPN-{now_vn.strftime('%Y%m%d')}-{snapshot.workspace.id[:8].upper()}"
    case_subject = clean(brief.get("case_subject") or snapshot.workspace.name)

    def _p(text: str, bold: bool = False, size_half_pt: int = 20, color: str = "1A202C", shading: str = "") -> str:
        shd = f'<w:shd w:val="clear" w:color="auto" w:fill="{shading}"/>' if shading else ""
        b_tag = "<w:b/>" if bold else ""
        return (
            f"<w:p><w:pPr>{shd}<w:spacing w:after='100'/></w:pPr>"
            f"<w:r><w:rPr>{b_tag}<w:color w:val='{color}'/><w:sz w:val='{size_half_pt}'/></w:rPr>"
            f"<w:t xml:space='preserve'>{xml_escape(text)}</w:t></w:r></w:p>"
        )

    def _refs_str(refs: list[str]) -> str:
        return " ".join(f"[{str(c).strip().upper().strip('[]')}]" for c in (refs or []) if str(c).strip())

    parts: list[str] = [
        _p(DOCUMENT_LABEL.upper(), bold=True, size_half_pt=18, color="9B2C2C"),
        _p(f"HỒ SƠ CHUYÊN ÁN: {case_subject}", bold=True, size_half_pt=30, color="1E3A5F"),
        _p(
            f"Mã hồ sơ: {file_no} | Ngày lập: {now_vn.strftime('%d/%m/%Y %H:%M UTC+7')} | "
            f"Số nguồn: {len(registry)} | Độ tin cậy: {clean(brief.get('confidence_rating', 'Cao'))}",
            size_half_pt=18,
            color="475569",
            shading="F1F5F9",
        ),
        _p("1. KẾT LUẬN NHANH", bold=True, size_half_pt=24, color="1E3A5F"),
    ]
    for q in (brief.get("quick_summary") or [])[:7]:
        if isinstance(q, dict):
            parts.append(
                _p(
                    f"• [{_normalize_label(q.get('label'))}] {clean(q.get('text', ''))} {_refs_str(q.get('source_refs') or [])}".strip(),
                    size_half_pt=20,
                )
            )

    personnel = brief.get("personnel_map") or []
    if personnel:
        parts.append(_p("2. BẢN ĐỒ NHÂN VẬT VÀ TỔ CHỨC LIÊN QUAN", bold=True, size_half_pt=24, color="1E3A5F"))
        for r in personnel:
            if isinstance(r, dict):
                parts.append(
                    _p(
                        f"• [{clean(r.get('group', ''))}] {clean(r.get('name', ''))} ({clean(r.get('role', ''))} · {clean(r.get('period', ''))}): "
                        f"{clean(r.get('key_action', ''))} | Pháp lý: {clean(r.get('legal_status', ''))} {_refs_str(r.get('source_refs') or [])}".strip(),
                        size_half_pt=19,
                    )
                )

    phases = brief.get("timeline_phases") or []
    if phases:
        parts.append(_p("3. DÒNG THỜI GIAN DIỄN BIẾN THEO GIAI ĐOẠN", bold=True, size_half_pt=24, color="1E3A5F"))
        for ph in phases:
            if not isinstance(ph, dict):
                continue
            parts.append(_p(clean(ph.get("phase_title", "")), bold=True, size_half_pt=21, color="1E3A5F", shading="F8FAFC"))
            if ph.get("summary"):
                parts.append(_p(clean(ph["summary"]), size_half_pt=19, color="475569"))
            for ev in ph.get("events") or []:
                if isinstance(ev, dict):
                    parts.append(
                        _p(
                            f"  - [{clean(ev.get('date', ''))}] {clean(ev.get('event', ''))} "
                            f"({clean(ev.get('actors', ''))}) {_refs_str(ev.get('source_refs') or [])}".strip(),
                            size_half_pt=19,
                        )
                    )

    mechanisms = brief.get("mechanisms") or []
    if mechanisms:
        parts.append(_p("4. CÁC CƠ CHẾ VÀ VẤN ĐỀ TRỌNG YẾU", bold=True, size_half_pt=24, color="1E3A5F"))
        for idx, m in enumerate(mechanisms[:6], 1):
            if not isinstance(m, dict):
                continue
            parts.append(
                _p(
                    f"{clean(m.get('code') or f'4.{idx}')}. {clean(m.get('title', ''))} [{_normalize_label(m.get('label'))}]",
                    bold=True,
                    size_half_pt=21,
                    color="1E3A5F",
                    shading="F1F5F9",
                )
            )
            parts.append(_p(f"  Mô tả: {clean(m.get('description', ''))}", size_half_pt=19))
            parts.append(_p(f"  Cách vận hành: {clean(m.get('operation', ''))}", size_half_pt=19))
            parts.append(_p(f"  Số liệu: {clean(m.get('metrics', ''))}", bold=True, size_half_pt=19))
            parts.append(_p(f"  Nhân vật liên quan: {clean(m.get('actors', ''))} | Nguồn: {_refs_str(m.get('source_refs') or [])}", size_half_pt=18, color="475569"))

    metrics = brief.get("reconciliation_metrics") or []
    if metrics:
        parts.append(_p("5. BẢNG SỐ LIỆU VÀ DỮ KIỆN ĐỐI CHIẾU THEO MỐC", bold=True, size_half_pt=24, color="1E3A5F"))
        for mt in metrics:
            if isinstance(mt, dict):
                parts.append(
                    _p(
                        f"• {clean(mt.get('metric', ''))} ({clean(mt.get('period', ''))}): {clean(mt.get('value', ''))} "
                        f"[{clean(mt.get('scope', ''))}] {_refs_str(mt.get('source_refs') or [])}".strip(),
                        size_half_pt=19,
                    )
                )

    tp = brief.get("target_profile") or {}
    if isinstance(tp, dict) and tp.get("has_target"):
        parts.append(_p(f"6. HỒ SƠ ĐỐI TƯỢNG TRỌNG TÂM: {clean(tp.get('name') or case_subject)}", bold=True, size_half_pt=24, color="1E3A5F"))
        if tp.get("short_bio"):
            parts.append(_p(f"Lý lịch ngắn: {clean(tp['short_bio'])}", size_half_pt=19))
        if tp.get("career_milestones"):
            parts.append(_p(f"Chức vụ theo mốc: {clean(tp['career_milestones'])}", size_half_pt=19))
        parts.append(_p("Đã có nguồn xác nhận:", bold=True, size_half_pt=20, color="1E6B3A"))
        for cf in tp.get("confirmed_facts") or []:
            if isinstance(cf, dict):
                parts.append(_p(f"  • [SỰ THẬT] {clean(cf.get('text', ''))} {_refs_str(cf.get('source_refs') or [])}".strip(), size_half_pt=19))
        parts.append(_p("Chưa có bằng chứng / Không kết luận:", bold=True, size_half_pt=20, color="9B2C2C"))
        for u in tp.get("unproven_items") or []:
            parts.append(_p(f"  • [CẦN XÁC MINH] {clean(u)}", size_half_pt=19))
        if tp.get("disambiguation_note"):
            parts.append(_p(f"Loại trừ trùng tên: {clean(tp['disambiguation_note'])}", size_half_pt=19))
        for ul in tp.get("unverified_leads") or []:
            if isinstance(ul, dict):
                parts.append(_p(f"[CẦN XÁC MINH] Liên hệ chưa xác minh: {clean(ul.get('text', ''))} {_refs_str(ul.get('source_refs') or [])}".strip(), size_half_pt=19, color="9B2C2C"))

    assess = brief.get("assessment") or {}
    if isinstance(assess, dict) and any(assess.values()):
        parts.append(_p("7. ĐÁNH GIÁ TỔNG HỢP (3 CẤP ĐỘ CHỨNG CỨ)", bold=True, size_half_pt=24, color="1E3A5F"))
        parts.append(_p(f"[SỰ THẬT] Sự thật đã xác lập: {clean(assess.get('established_facts', ''))}", size_half_pt=19))
        parts.append(_p(f"[SUY LUẬN] Suy luận có căn cứ: {clean(assess.get('grounded_inferences', ''))}", size_half_pt=19))
        parts.append(_p(f"[CẦN XÁC MINH] Khoảng trống cần xác minh: {clean(assess.get('verification_gaps', ''))}", size_half_pt=19))

    reviews = brief.get("review_points") or []
    if reviews:
        parts.append(_p("8. ĐIỂM CẦN RÀ SOÁT", bold=True, size_half_pt=24, color="1E3A5F"))
        for rv in reviews:
            if isinstance(rv, dict):
                parts.append(_p(f"• {clean(rv.get('item', ''))}: {clean(rv.get('detail', ''))}", size_half_pt=19))

    parts.append(_p(f"9. PHỤ LỤC NGUỒN DẪN CHỨNG ({len(registry)} NGUỒN)", bold=True, size_half_pt=24, color="1E3A5F"))
    for r in registry:
        parts.append(_p(f"[{r['code']}] ({r.get('org', '')}) {r['title']} — {r['url']}", size_half_pt=17, color="1E3A5F"))

    document_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{''.join(parts)}<w:sectPr/></w:body></w:document>"
    )
    content_types_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        "</Types>"
    )
    rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="word/document.xml"/>'
        "</Relationships>"
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types_xml)
        zf.writestr("_rels/.rels", rels_xml)
        zf.writestr("word/document.xml", document_xml.encode("utf-8"))
    return buf.getvalue()
