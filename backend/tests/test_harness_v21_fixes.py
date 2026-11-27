"""Regression tests for Model Harness v2.1 fixes discovered during live MCP dogfooding."""

from __future__ import annotations

from app.connectors.web_search import (
    _is_malformed_result,
    _sanitize_query_for_serper_free,
    infer_serper_location,
    unwrap_search_url,
)
from app.pipeline.layer2_gatekeeper import _evaluate_relevance_detailed


def test_serper_free_sanitization_collapses_or_chains_instead_of_implicit_and() -> None:
    q = '"Giang Trí Hải" PTIT OR D25 OR N25DCCN OR github'
    sanitized = _sanitize_query_for_serper_free(q)
    assert sanitized == '"Giang Trí Hải" PTIT'

    q_paren = '("Đàm Thanh Hòa" OR "Dam Thanh Hoa") (PTIT OR N25DCCN201)'
    sanitized_p = _sanitize_query_for_serper_free(q_paren)
    assert '"Đàm Thanh Hòa"' in sanitized_p
    assert "PTIT" in sanitized_p
    assert "N25DCCN201" not in sanitized_p
    assert "Dam Thanh Hoa" not in sanitized_p


def test_unwrap_google_goto_and_reject_unwrapped_redirect() -> None:
    raw = "https://www.google.com/goto?url=https%3A%2F%2Fexample.edu.vn%2Froster.pdf"
    assert unwrap_search_url(raw) == "https://example.edu.vn/roster.pdf"

    raw_q = "https://www.google.com/url?q=https%3A%2F%2Fgithub.com%2FQuafdaPoet&sa=U"
    assert unwrap_search_url(raw_q) == "https://github.com/QuafdaPoet"

    assert _is_malformed_result({"url": "https://www.google.com/goto?foo=bar", "title": "Redirect"}) is True
    assert _is_malformed_result({"url": "https://example.edu.vn/roster.pdf", "title": "Roster"}) is False


def test_infer_serper_location_does_not_misclassify_dam_thanh_hoa_as_thanh_hoa_province() -> None:
    assert infer_serper_location('"Dam Thanh Hoa" 2007') == "Vietnam"
    assert infer_serper_location('"Đàm Thanh Hòa" PTITHCM') == "Ho Chi Minh City, Vietnam"
    assert infer_serper_location('"Nguyễn Văn A" Thanh Hóa') == "Thanh Hoa, Vietnam"


def test_gatekeeper_truncated_pdf_dob_column_recognized() -> None:
    parsed = {
        "target_name": "Đàm Thanh Hòa",
        "birth_date": "28/04/2007",
        "birth_year": 2007,
        "organizations": ["TH Kỳ Đồng"],
        "locations": [],
        "keywords": [],
        "aliases": [],
        "negative_keywords": [],
    }
    snippet = "2121 7902579980 Đàm Thanh Hòa Nam 28/04/200Kinh 5/8 TH Kỳ Đồng"
    decision = _evaluate_relevance_detailed(snippet, "https://pdfcoffee.com/quan3.html", parsed)
    assert decision.accepted is True
    assert "28/04/2007" in decision.matched_clues
    assert decision.score >= 7


def test_gatekeeper_diacritic_toponym_veto_thanh_hoa_vs_thanh_hoa() -> None:
    parsed = {
        "target_name": "Đàm Thanh Hòa",
        "birth_year": 2007,
        "organizations": ["TH Kỳ Đồng"],
        "locations": [],
        "keywords": [],
        "aliases": [],
        "negative_keywords": [],
    }
    snippet = "Danh sách dự án xây dựng tại Đầm Thanh Hóa, tỉnh Thanh Hóa năm 2025"
    decision = _evaluate_relevance_detailed(snippet, "https://example.vn/thanh-hoa", parsed)
    assert decision.accepted is False
    assert decision.reject_reason == "diacritic_toponym_veto"


def test_mcp_two_way_ui_sync_chat_and_dossier(tmp_path) -> None:
    import asyncio
    import json
    from app.core.graph_store import GraphStore
    from app.core.schemas import WorkspaceCreate
    from app.mcp_server import handle_mcp_request

    store = GraphStore(tmp_path / "mcp_sync.db")
    ws = store.create_workspace(WorkspaceCreate(name="MCP Sync Test"))

    # 1. Sync user prompt + full assistant report with sources
    resp_chat = asyncio.run(
        handle_mcp_request(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {
                    "name": "dupin_sync_chat_turn",
                    "arguments": {
                        "workspace_id": ws.id,
                        "user_prompt": "Điều tra ông A qua MCP",
                        "assistant_report": "Báo cáo đầy đủ về ông A",
                        "sources": [{"title": "Nguồn 1", "url": "https://example.vn/a", "snippet": "Trích dẫn"}],
                    },
                },
            },
            store,
        )
    )
    chat_out = json.loads(resp_chat["result"]["content"][0]["text"])
    assert chat_out["ok"] is True
    assert chat_out["user_message_id"]
    assert chat_out["assistant_message_id"]

    msgs = store.list_chat_messages(ws.id)
    assert len(msgs) == 2
    assert msgs[0]["role"] == "user" and msgs[0]["content"] == "Điều tra ông A qua MCP"
    assert msgs[1]["role"] == "assistant" and msgs[1]["content"] == "Báo cáo đầy đủ về ông A"

    # 2. Save primary + related-person dossier items via MCP
    resp_dos = asyncio.run(
        handle_mcp_request(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "dupin_save_dossier",
                    "arguments": {
                        "workspace_id": ws.id,
                        "items": [
                            {"field_key": "Họ và tên", "field_value": "Nguyễn Văn A", "source_url": "https://example.vn/a"},
                            {
                                "field_key": "Chức vụ",
                                "field_value": "Giám đốc",
                                "subject_name": "Trần Văn B",
                                "subject_relation": "Đối tác",
                            },
                        ],
                    },
                },
            },
            store,
        )
    )
    dos_out = json.loads(resp_dos["result"]["content"][0]["text"])
    assert dos_out["ok"] is True
    assert dos_out["saved_count"] == 2
    dossier = store.list_dossier_items(ws.id)
    assert len(dossier) == 2
    assert any(d["subject_name"] == "Trần Văn B" for d in dossier)


def test_classified_intelligence_pdf_renders_valid_unicode_pdf(tmp_path) -> None:
    import asyncio
    from pypdf import PdfReader
    import io
    from app.core.classified_pdf_exporter import (
        render_classified_dossier_pdf,
        synthesize_ai_intelligence_brief,
    )
    from app.core.graph_store import GraphStore
    from app.core.schemas import EdgeCreate, FeatureCategory, FeatureClaim, NodeCreate, WorkspaceCreate

    store = GraphStore(tmp_path / "classified_pdf.db")
    ws = store.create_workspace(WorkspaceCreate(name="Hồ sơ Kiểm chứng — Nguyễn Huy Cường & SBS"))
    n1 = store.upsert_node(
        ws.id,
        NodeCreate(
            type="Person",
            label="Nguyễn Huy Cường",
            claims=[
                FeatureClaim(
                    category=FeatureCategory.SPATIOTEMPORAL,
                    key="birth_date",
                    value="29/09/1976",
                    confidence=0.95,
                    source_url="https://cafef.vn/du-lieu/ceo/ceo_00769/nguyen-huy-cuong.chn",
                    evidence_quote="Ngày sinh 29/09/1976",
                )
            ],
        ),
    )
    n2 = store.upsert_node(ws.id, NodeCreate(type="Org", label="CTCP Chứng khoán Sacombank-SBS"))
    store.add_edge(
        ws.id,
        EdgeCreate(
            source_id=n1.id,
            target_id=n2.id,
            relation="PHÓ_TGĐ_2009_2011",
            confidence=0.95,
            source_url="https://vietstock.vn/2011/08/sbs-mien-nhiem-chuc-pho-tong-giam-doc-voi-ong-nguyen-huy-cuong-214-198946.htm",
            evidence_quote="Thôi giữ chức Phó TGĐ SBS ngày 22/08/2011",
        ),
    )
    store.add_dossier_item(
        ws.id,
        field_key="Ngày sinh",
        field_value="29/09/1976",
        source_url="https://cafef.vn/du-lieu/ceo/ceo_00769/nguyen-huy-cuong.chn",
    )
    store.add_dossier_item(
        ws.id,
        field_key="Loại trừ trùng tên",
        field_value="Không phải Nguyễn Huy Cường (1983, Pharmedic)",
        source_url="https://cafef.vn/du-lieu/ceo/ceo_65167/nguyen-huy-cuong.chn",
    )
    snapshot = store.get_graph(ws.id)
    assert snapshot is not None
    dossier = store.list_dossier_items(ws.id)

    brief, registry, url_to_code = asyncio.run(
        synthesize_ai_intelligence_brief(snapshot, dossier, [], [], db_path=tmp_path / "classified_pdf.db")
    )
    pdf_bytes = render_classified_dossier_pdf(snapshot, dossier, brief, registry, url_to_code, redact=False)
    assert pdf_bytes.startswith(b"%PDF-")
    assert len(pdf_bytes) > 2000

    reader = PdfReader(io.BytesIO(pdf_bytes))
    assert len(reader.pages) >= 1
    full_text = "\n".join(p.extract_text() or "" for p in reader.pages)
    assert "HỒ SƠ CHUYÊN ÁN" in full_text or "DUPIN" in full_text
    assert "TỐI MẬT" not in full_text
    assert "SRC-01" in full_text


def test_smart_case_filename_and_mcp_compile_case_dossier(tmp_path) -> None:
    import asyncio
    import json
    from app.core.exporters import build_export_filename
    from app.core.graph_store import GraphStore
    from app.core.schemas import WorkspaceCreate
    from app.mcp_server import handle_mcp_request

    fname = build_export_filename("MCP Case — Nguyễn Huy Cường (SBS) & Tô Mạnh Hùng (SALA)", "pdf", prefix="Ho_So_Tin_Mat")
    assert fname.startswith("Ho_So_Tin_Mat_Nguyen_Huy_Cuong_SBS_To_Manh_Hung_SALA_")
    assert fname.endswith(".pdf")

    store = GraphStore(tmp_path / "compile_case.db")
    ws = store.create_workspace(WorkspaceCreate(name="MCP Case — Nguyễn Huy Cường (SBS)"))
    store.add_chat_message(ws.id, "user", "Điều tra Nguyễn Huy Cường tại SBS")
    store.add_chat_message(ws.id, "assistant", "Kết quả xác thực: Phó TGĐ SBS (2009-2011).", payload={"sources": [{"title": "SBS", "url": "https://cafef.vn/sbs"}]})
    store.add_dossier_item(ws.id, "Ngày sinh", "29/09/1976", source_url="https://cafef.vn/sbs")

    resp = asyncio.run(
        handle_mcp_request(
            {
                "jsonrpc": "2.0",
                "id": 9,
                "method": "tools/call",
                "params": {"name": "dupin_compile_case_dossier", "arguments": {"workspace_id": ws.id, "run_ai_summary": False}},
            },
            store,
        )
    )
    bundle = json.loads(resp["result"]["content"][0]["text"])
    assert bundle["stats"]["chat_turns"] == 2
    assert bundle["stats"]["dossier_items"] == 1
    assert bundle["export_files"]["ai_pdf"]["filename"].startswith("Ho_So_Chuyen_An_Nguyen_Huy_Cuong_SBS_")



