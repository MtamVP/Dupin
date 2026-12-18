"""Tests for Dupin MCP-First v4 Agent Tools:
- exact_word & column_filter anti-noise filtering (prevents 'SALA' matching 'Mesalazin')
- dupin_manage_workspace (create/get/list)
- dupin_upsert_graph_batch (nodes + edges by label, idempotent)
- tools/list schema coverage
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.connectors.document_reader import extract_matching_excerpts_from_text
from app.core.graph_store import GraphStore
from app.mcp_server import handle_mcp_request


def test_exact_word_and_column_filter_prevents_mesalazin_false_positive() -> None:
    sample_xlsx_text = "\n".join(
        [
            "STT: 802 · Tên thuốc: SaVi Mesalazine 500 · Hoạt chất: Mesalazin · Nhà thầu trúng thầu: Công ty TNHH Dược phẩm An",
            "STT: 1436 · Tên thuốc: Vinsalamin 250 · Hoạt chất: Mesalazin · Nhà thầu trúng thầu: Công ty TNHH Dược phẩm TPVN",
            "STT: 767 · Tên thuốc: Duolin Respules · Hoạt chất: Ipratropium · Nhà thầu trúng thầu: Công ty TNHH Dược Phẩm SALA",
            "STT: 321 · Tên thuốc: Atiferole · Hoạt chất: Sắt protein · Nhà thầu trúng thầu: Công ty TNHH Dược phẩm Khang Huy",
        ]
    )

    # Without exact_word, 'sala' would match Mesalazine & Vinsalamin; with exact_word + column_filter, ONLY SALA row matches!
    hits = extract_matching_excerpts_from_text(
        sample_xlsx_text,
        ["SALA"],
        exact_word=True,
        column_filter={"Nhà thầu": "SALA"},
        max_excerpts=10,
    )
    assert len(hits) == 1
    assert "Duolin Respules" in hits[0]["line"]
    assert "Mesalazin" not in hits[0]["line"]


@pytest.mark.asyncio
async def test_mcp_workspace_and_graph_batch_tools(tmp_path: Path) -> None:
    store = GraphStore(tmp_path / "test_mcp_v4.db")

    # 1. tools/list advertises new tools & upgraded schema
    list_resp = await handle_mcp_request({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, store)
    tools_by_name = {t["name"]: t for t in list_resp["result"]["tools"]}
    assert "dupin_manage_workspace" in tools_by_name
    assert "dupin_upsert_graph_batch" in tools_by_name
    assert "dupin_fetch_page_structured" in tools_by_name
    assert "column_filter" in tools_by_name["dupin_read_doc_cached"]["inputSchema"]["properties"]
    assert "exact_word" in tools_by_name["dupin_read_doc_cached"]["inputSchema"]["properties"]

    # 2. dupin_manage_workspace create -> get -> list
    c_resp = await handle_mcp_request(
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": "dupin_manage_workspace", "arguments": {"action": "create", "name": "Test SALA Case"}},
        },
        store,
    )
    c_data = json.loads(c_resp["result"]["content"][0]["text"])
    assert c_data["ok"] is True
    ws_id = c_data["workspace"]["id"]

    # 3. dupin_upsert_graph_batch (nodes + edges by label, plus idempotent second call)
    batch_args = {
        "workspace_id": ws_id,
        "nodes": [
            {"label": "Tô Mạnh Hùng", "type": "Person", "summary": "Giám đốc SALA"},
            {"label": "Công ty TNHH Dược phẩm SALA", "type": "Org", "summary": "MST 0312567933"},
        ],
        "edges": [
            {
                "source_label": "Tô Mạnh Hùng",
                "target_label": "Công ty TNHH Dược phẩm SALA",
                "relation": "LEGAL_REPRESENTATIVE",
                "evidence_quote": "TTK 141/G1/TTK-SYT",
            }
        ],
    }
    b1 = await handle_mcp_request(
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "dupin_upsert_graph_batch", "arguments": batch_args}},
        store,
    )
    b1_data = json.loads(b1["result"]["content"][0]["text"])
    assert b1_data["ok"] is True
    assert b1_data["nodes_upserted"] == 2
    assert b1_data["edges_added"] == 1

    # Second call should skip duplicate edge cleanly
    b2 = await handle_mcp_request(
        {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "dupin_upsert_graph_batch", "arguments": batch_args}},
        store,
    )
    b2_data = json.loads(b2["result"]["content"][0]["text"])
    assert b2_data["edges_added"] == 0

    g_resp = await handle_mcp_request(
        {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "dupin_manage_workspace", "arguments": {"action": "get", "workspace_id": ws_id}}},
        store,
    )
    g_data = json.loads(g_resp["result"]["content"][0]["text"])
    assert g_data["node_count"] == 2
    assert g_data["edge_count"] == 1


@pytest.mark.asyncio
async def test_mcp_batch_pipeline_and_activity_feed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient

    from app.connectors.base import CollectedDocument
    import app.connectors.document_reader as doc_reader_mod
    import app.connectors.web_search as ws_mod
    from app.main import app as fastapi_app

    store = GraphStore(tmp_path / "test_mcp_batch.db")
    ws = store.create_workspace(
        __import__("app.core.schemas", fromlist=["WorkspaceCreate"]).WorkspaceCreate(name="Batch Case")
    )

    class _FakeSearch:
        def __init__(self, _db_path=None):
            pass

        async def collect(self, query: str, max_results: int = 8, region: str = "auto"):
            return CollectedDocument(
                source_type="search",
                url="https://serper.dev",
                metadata={
                    "engines_used": ["serper"],
                    "results": [
                        {"title": f"Result for {query}", "url": "https://example.gov.vn/tender1.pdf", "snippet": "SALA won lot 1"},
                        {"title": "Dup link", "url": "https://example.gov.vn/tender1.pdf#page=2", "snippet": "duplicate fragment"},
                    ],
                },
            )

    async def _fake_inspect(url: str, **kwargs):
        return {
            "ok": True,
            "url": url,
            "doc_type": "pdf",
            "excerpts": [{"page": 1, "matched_terms": kwargs.get("target_terms") or [], "line": "SALA trúng thầu", "context": "..."}],
        }

    async def _fake_page(url: str, **kwargs):
        return {
            "ok": True,
            "url": url,
            "tables": [[{"Nhà thầu": "SALA"}]],
            "download_links": ["https://example.gov.vn/tender1.pdf"],
            "excerpts": [],
        }

    monkeypatch.setattr(ws_mod, "WebSearchConnector", _FakeSearch)
    monkeypatch.setattr(doc_reader_mod, "fetch_and_inspect_document", _fake_inspect)
    monkeypatch.setattr(doc_reader_mod, "fetch_page_structured", _fake_page)

    list_resp = await handle_mcp_request({"jsonrpc": "2.0", "id": 10, "method": "tools/list"}, store)
    assert "dupin_batch_pipeline" in {t["name"] for t in list_resp["result"]["tools"]}

    batch_resp = await handle_mcp_request(
        {
            "jsonrpc": "2.0",
            "id": 11,
            "method": "tools/call",
            "params": {
                "name": "dupin_batch_pipeline",
                "arguments": {
                    "workspace_id": ws.id,
                    "searches": ["SALA trúng thầu"],
                    "documents": [{"url": "https://example.gov.vn/tender1.pdf", "target_terms": ["SALA"], "exact_word": True}],
                    "pages": [{"url": "https://example.gov.vn/info"}],
                    "dedupe_urls": True,
                },
            },
        },
        store,
    )
    batch_data = json.loads(batch_resp["result"]["content"][0]["text"])
    assert batch_data["ok"] is True
    assert batch_data["counts"]["searches"] == 1
    assert batch_data["counts"]["unique_urls"] == 1
    assert batch_data["counts"]["documents"] == 1
    assert batch_data["counts"]["pages"] == 1

    client = TestClient(fastapi_app)
    act_resp = client.get(f"/api/mcp/activity?workspace_id={ws.id}&limit=10")
    assert act_resp.status_code == 200
    events = act_resp.json()["events"]
    assert any(ev["tool"] == "dupin_batch_pipeline" and ev["ok"] is True for ev in events)


def test_pdf_exporter_fixes_tax_id_citations_and_auto_save(tmp_path: Path) -> None:
    import asyncio
    from app.core.classified_pdf_exporter import (
        _build_source_registry,
        _mask_vn_mobile_phones,
        _truncate_word_boundary,
        render_case_dossier_html,
    )
    from app.core.schemas import EdgeCreate, NodeCreate, WorkspaceCreate

    # 1. Must preserve HCMC Tax ID MST 0312567933 and HKD MST 8768418717-001 while masking real VN mobile numbers
    raw_txt = "SALA (MST 0312567933), HKD 8768418717-001, hotline cá nhân 0904110089 và 0912.345.678."
    masked = _mask_vn_mobile_phones(raw_txt)
    assert "0312567933" in masked
    assert "8768418717-001" in masked
    assert "0904110089" not in masked
    assert "0912.345.678" not in masked
    assert "[đã ẩn SĐT]" in masked

    # 2. Word-boundary header truncation never chops mid-word
    assert _truncate_word_boundary("Hồ sơ OSINT: GS.TS.DS Trần Việt Hùng — Hệ sinh thái Kiểm nghiệm & Đào tạo", 50) == "GS.TS.DS Trần Việt Hùng — Hệ sinh thái Kiểm…"

    # 3. _build_source_registry upgrades generic dossier titles & humanizes raw graph relation codes
    store = GraphStore(tmp_path / "pdf_fix.db")
    ws = store.create_workspace(WorkspaceCreate(name="Hồ sơ OSINT: Trần Việt Hùng & Kiểm nghiệm"))
    n1 = store.upsert_node(ws.id, NodeCreate(type="Person", label="Trần Việt Hùng"))
    n2 = store.upsert_node(ws.id, NodeCreate(type="Org", label="Viện Kiểm nghiệm thuốc TP.HCM"))
    store.add_edge(
        ws.id,
        EdgeCreate(
            source_id=n1.id,
            target_id=n2.id,
            relation="GOVERNS",
            source_url="https://vienkiemnghiem.gov.vn/",
        ),
    )
    store.add_dossier_item(
        ws.id,
        field_key="Vai trò & Liên hệ với mục tiêu",
        field_value="[SỰ THẬT] Công bố tại Hội nghị [SRC-01]",
        source_url="https://pubmed.ncbi.nlm.nih.gov/36501435/",
        subject_name="Thái Khắc Minh",
        subject_relation="Đồng tác giả",
    )
    snap = store.get_graph(ws.id)
    assert snap is not None
    dossier = store.list_dossier_items(ws.id)
    reg, u2c = _build_source_registry(snap, dossier, [], [], lambda x: str(x or ""))
    titles = " | ".join(r["title"] for r in reg)
    assert "GOVERNS" not in titles
    assert "Thái Khắc Minh" in titles
    assert any(r["org"] == "PubMed (NIH)" for r in reg)

    # 4. HTML rendering deduplicates [SRC-01], linkifies multi-code [SRC-01, SRC-02], omits forced page-breaks & renders homonyms table
    brief = {
        "case_subject": "GS.TS.DS Trần Việt Hùng",
        "quick_summary": [
            {"label": "SỰ THẬT", "text": "Bổ nhiệm Giáo sư cuối 2025 [SRC-01, SRC-02].", "source_refs": ["SRC-01", "SRC-02"]}
        ],
        "personnel_map": [{"group": "Lãnh đạo", "name": "Trần Việt Hùng", "role": "Viện trưởng", "period": "2017-2026", "key_action": "Quản lý", "legal_status": "Đương nhiệm", "source_refs": ["SRC-02"]}],
        "target_profile": {
            "has_target": True,
            "name": "Trần Việt Hùng",
            "confirmed_facts": [{"text": "Xác nhận [SRC-01]", "source_refs": ["SRC-01"]}],
            "unproven_items": ["Chưa có văn bản hợp đồng"],
            "homonyms": [{"name": "Trần Việt Hùng (SN 1982)", "reason": "TTYT Krông Pắc, Đắk Lắk", "status": "ĐÃ LOẠI TRỪ"}],
        },
    }
    html_out = render_case_dossier_html(snap, dossier, brief, reg, u2c, for_pdf=True)
    assert '<div class="page-break"></div>' not in html_out
    assert html_out.count("[SRC-01]") >= 1
    assert "Bổ nhiệm Giáo sư cuối 2025" in html_out
    # Duplicate [SRC-01] must NOT appear twice inside the same quick_summary <li>
    li_chunk = html_out.split('<ul class="exec-list">', 1)[1].split("</ul>", 1)[0]
    assert li_chunk.count("[SRC-01]") == 1
    assert li_chunk.count("[SRC-02]") == 1
    assert "Tách bạch đối tượng trùng tên" in html_out

    # 5. dupin_compile_case_dossier auto-saves real PDF to exports/
    comp = asyncio.run(
        handle_mcp_request(
            {
                "jsonrpc": "2.0",
                "id": 99,
                "method": "tools/call",
                "params": {"name": "dupin_compile_case_dossier", "arguments": {"workspace_id": ws.id, "run_ai_summary": False, "save_pdf": True}},
            },
            store,
        )
    )
    bundle = json.loads(comp["result"]["content"][0]["text"])
    assert "saved_pdf" in bundle
    saved_path = Path(bundle["saved_pdf"]["path"])
    assert saved_path.exists()
    assert saved_path.read_bytes().startswith(b"%PDF-")


def test_saved_exports_endpoints_and_path_guardrail(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient
    import app.main as main_mod
    from app.core.schemas import WorkspaceCreate

    local_store = GraphStore(tmp_path / "exports_api.db")
    ws = local_store.create_workspace(WorkspaceCreate(name="Chuyên án Trần Việt Hùng"))
    exp_dir = tmp_path / "exports"
    exp_dir.mkdir(parents=True, exist_ok=True)
    pdf_file = exp_dir / "Ho_So_Chuyen_An_Tran_Viet_Hung_20261129.pdf"
    pdf_file.write_bytes(b"%PDF-1.4\n%fake\n")

    monkeypatch.setattr(main_mod, "store", local_store)
    client = TestClient(main_mod.app)

    res = client.get(f"/api/workspaces/{ws.id}/exports")
    assert res.status_code == 200
    exports = res.json()["exports"]
    assert len(exports) == 1
    assert exports[0]["matched"] is True
    assert exports[0]["filename"] == pdf_file.name

    f_res = client.get(exports[0]["view_url"])
    assert f_res.status_code == 200
    assert f_res.content.startswith(b"%PDF-")
    assert "inline" in (f_res.headers.get("content-disposition") or "").lower()

    bad = client.get("/api/exports/file/..%2Fsecret.txt")
    assert bad.status_code in (400, 404)


@pytest.mark.asyncio
async def test_pdf_page_slicing_and_chunked_ocr_cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import io
    import httpx
    from pypdf import PdfWriter
    import app.connectors.document_reader as doc_mod
    from app.core.key_pool import IntegrationStore
    from app.core.llm_provider import GeminiProvider

    # Build a 7-page blank PDF (no text layer -> detected as scanned_pages_detected=True)
    writer = PdfWriter()
    for _ in range(7):
        writer.add_blank_page(width=595, height=842)
    buf = io.BytesIO()
    writer.write(buf)
    pdf_bytes = buf.getvalue()

    # 1. _slice_pdf_pages creates valid clamped slices
    slice_bytes, s, e, tot = doc_mod._slice_pdf_pages(pdf_bytes, 2, 6)
    assert (s, e, tot) == (2, 6, 7)
    assert slice_bytes.startswith(b"%PDF-")

    db_file = tmp_path / "ocr_chunked.db"
    from app.core.key_pool import APIKeyCreate

    istore = IntegrationStore(db_file)
    istore.add_key(APIKeyCreate(name="gem_test", provider="gemini", api_key="fake-gemini-key"))

    ocr_calls: list[str] = []

    async def _fake_ocr(self, prompt: str, b64: str, mime_type: str = "application/pdf", client=None) -> str:
        ocr_calls.append(prompt[:60])
        if "trang 1 đến 5" in prompt:
            return "STT: 1 | Họ và tên: Trần Việt Hùng | Chức vụ: Viện trưởng"
        return "STT: 6 | Công ty TNHH Dược phẩm SALA | MST: 0312567933"

    monkeypatch.setattr(GeminiProvider, "analyze_image_and_text", _fake_ocr)

    def _handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"content-type": "application/pdf"}, content=pdf_bytes)

    transport = httpx.MockTransport(_handler)
    async with httpx.AsyncClient(transport=transport) as mock_client:
        res1 = await doc_mod.fetch_and_inspect_document(
            "https://example.edu.vn/scan_7p.pdf",
            target_terms=["Trần Việt Hùng", "SALA"],
            client=mock_client,
            db_path=db_file,
            start_page=1,
            end_page=6,
            max_ocr_pages=6,
        )
        assert res1["ok"] is True
        assert res1["doc_type"] == "pdf_ocr"
        assert res1["ocr_used"] is True
        assert res1["ocr_chunks"] == 2
        assert res1["ocr_pages_covered"] == [[1, 6]]
        assert len(ocr_calls) == 2
        assert len(res1["excerpts"]) == 2
        pages_hit = sorted(x["page"] for x in res1["excerpts"])
        assert pages_hit == [1, 6]

        # 2. Second call within [1, 6] MUST serve 100% from DocumentCache with 0 new OCR calls
        res2 = await doc_mod.fetch_and_inspect_document(
            "https://example.edu.vn/scan_7p.pdf",
            target_terms=["SALA"],
            client=mock_client,
            db_path=db_file,
            start_page=2,
            end_page=6,
        )
        assert res2["ok"] is True
        assert res2["cache_hit"] is True
        assert len(ocr_calls) == 2
        assert len(res2["excerpts"]) == 1
        assert res2["excerpts"][0]["page"] == 6


@pytest.mark.asyncio
async def test_dupin_gatekeeper_score_decisions_api_and_fallback(tmp_path: Path) -> None:
    import httpx
    from app.core.key_pool import IntegrationStore
    from app.pipeline.decisions_gatekeeper import DECISIONS_API_URL, score_candidates_gatekeeper

    candidates = [
        {
            "id": "hit_official",
            "title": "Hồ sơ GS.TS.DS Trần Việt Hùng - ĐH Y khoa Phạm Ngọc Thạch",
            "url": "https://khoaduoc.pnt.edu.vn/vi/bai-viet-0013/tran-viet-hung",
            "snippet": "PGS.TS.DS Trần Việt Hùng, Viện trưởng Viện Kiểm nghiệm thuốc TP.HCM.",
        },
        {
            "id": "hit_homonym",
            "title": "Bác sĩ Trần Việt Hùng - TTYT Krông Pắc Đắk Lắk",
            "url": "https://soyte.daklak.gov.vn/bac-si-tran-viet-hung",
            "snippet": "Trần Việt Hùng sinh năm 1982 công tác tại Krông Pắc, Đắk Lắk.",
        },
    ]

    # 1. Mocked Google Decisions API (`gemini-decision-1`) path
    from app.core.key_pool import APIKeyCreate

    db_file = tmp_path / "decisions.db"
    IntegrationStore(db_file).add_key(APIKeyCreate(name="gem_dec", provider="gemini", api_key="fake-dec-key"))

    def _dec_handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == DECISIONS_API_URL
        body = json.loads(request.content.decode("utf-8"))
        assert body["model"] == "gemini-decision-1"
        return httpx.Response(
            200,
            json={
                "answers": {
                    "c0_match": {"type": "noul", "noul": 0.96, "confidence": 0.94},
                    "c0_tier": {"type": "choice", "choice": "fact"},
                    "c1_match": {"type": "noul", "noul": 0.07, "confidence": 0.92},
                    "c1_tier": {"type": "choice", "choice": "noise"},
                }
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(_dec_handler)) as mock_c:
        res_api = await score_candidates_gatekeeper(
            "PGS.TS.DS Trần Việt Hùng | Viện Kiểm nghiệm thuốc TP.HCM | ĐH Y khoa Phạm Ngọc Thạch",
            candidates,
            exclude_hints=["Krông Pắc", "Đắk Lắk"],
            db_path=db_file,
            client=mock_c,
        )
    assert res_api["ok"] is True
    assert res_api["engine_used"] == "gemini-decision-1"
    assert res_api["counts"] == {"total": 2, "accepted": 1, "review": 0, "rejected": 1}
    assert res_api["accepted"][0]["id"] == "hit_official"
    assert res_api["accepted"][0]["epistemic_hint"] == "SỰ THẬT"
    assert res_api["rejected"][0]["id"] == "hit_homonym"
    assert res_api["rejected"][0]["epistemic_hint"] == "CẦN XÁC MINH"

    # 2. Offline deterministic Layer 2 Gatekeeper fallback (no db_path / no API key)
    res_local = await score_candidates_gatekeeper(
        "Trần Việt Hùng | Viện Kiểm nghiệm thuốc TP.HCM | Phạm Ngọc Thạch",
        candidates,
        exclude_hints=["Krông Pắc", "Đắk Lắk"],
        db_path=None,
    )
    assert res_local["ok"] is True
    assert res_local["engine_used"] == "local_layer2_gatekeeper"
    assert res_local["counts"]["accepted"] == 1
    assert res_local["counts"]["rejected"] == 1
    assert res_local["accepted"][0]["id"] == "hit_official"
    assert res_local["rejected"][0]["id"] == "hit_homonym"


@pytest.mark.asyncio
async def test_cross_workspace_links_rest_and_mcp(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient
    import app.main as main_mod
    from app.core.schemas import EdgeCreate, NodeCreate, WorkspaceCreate

    store = GraphStore(tmp_path / "cross_links.db")
    ws1 = store.create_workspace(WorkspaceCreate(name="Chuyên án Trần Việt Hùng"))
    ws2 = store.create_workspace(WorkspaceCreate(name="Chuyên án Tô Mạnh Hùng - SALA"))

    n1_p = store.upsert_node(ws1.id, NodeCreate(type="Person", label="GS.TS.DS Trần Việt Hùng"))
    n1_o = store.upsert_node(ws1.id, NodeCreate(type="Org", label="Công ty TNHH Dược phẩm SALA"))
    store.add_edge(
        ws1.id,
        EdgeCreate(
            source_id=n1_p.id,
            target_id=n1_o.id,
            relation="CROSS_CHECK_TARGET",
            evidence_quote="Đối chiếu nhà thầu SALA MST 0312567933",
            source_url="https://masothue.com/0312567933-cong-ty-tnhh-duoc-pham-sala",
            status="HYPOTHESIS",
        ),
    )

    n2_p = store.upsert_node(ws2.id, NodeCreate(type="Person", label="Tô Mạnh Hùng"))
    n2_o = store.upsert_node(ws2.id, NodeCreate(type="Org", label="Dược phẩm SALA"))
    store.add_dossier_item(
        ws2.id,
        field_key="Mã số thuế",
        field_value="[SỰ THẬT] MST 0312567933",
        source_url="https://masothue.com/0312567933-cong-ty-tnhh-duoc-pham-sala",
        subject_name="Công ty TNHH Dược phẩm SALA",
    )
    store.add_edge(
        ws2.id,
        EdgeCreate(
            source_id=n2_p.id,
            target_id=n2_o.id,
            relation="LEGAL_REPRESENTATIVE",
            evidence_quote="Đại diện pháp luật MST 0312567933",
            source_url="https://masothue.com/0312567933-cong-ty-tnhh-duoc-pham-sala",
            status="VERIFIED",
        ),
    )

    links = store.find_cross_workspace_links(ws1.id)
    assert len(links) == 1
    assert links[0]["target_workspace_id"] == ws2.id
    kinds = {a["kind"] for a in links[0]["shared_anchors"]}
    assert {"tax_id", "entity", "source_url"}.issubset(kinds)

    # REST endpoint
    monkeypatch.setattr(main_mod, "store", store)
    client = TestClient(main_mod.app)
    r_rest = client.get(f"/api/workspaces/{ws1.id}/cross-links")
    assert r_rest.status_code == 200
    assert r_rest.json()["count"] == 1
    assert r_rest.json()["links"][0]["target_workspace_id"] == ws2.id

    # MCP tool
    r_mcp = await handle_mcp_request(
        {
            "jsonrpc": "2.0",
            "id": 200,
            "method": "tools/call",
            "params": {"name": "dupin_find_cross_case_links", "arguments": {"workspace_id": ws1.id}},
        },
        store,
    )
    mcp_data = json.loads(r_mcp["result"]["content"][0]["text"])
    assert mcp_data["ok"] is True
    assert mcp_data["count"] == 1
    assert mcp_data["links"][0]["target_workspace_id"] == ws2.id
