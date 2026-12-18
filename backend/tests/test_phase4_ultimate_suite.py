"""Phase 4 Ultimate Agentic Intelligence end-to-end tests:
1. PubMed HTTP 203 -> NCBI E-utilities official fallback in EvidenceVault
2. DocumentCache Hybrid RAG search (FTS5 + accent-normalized Vietnamese OCR)
3. Global Master Graph + Weighted Shortest Path Finder (single & cross-workspace) + MCP
4. Entity Merge / Deduplication (GraphStore.merge_nodes + REST + MCP)
5. Structured VN Enterprise / Procurement & Academic Coauthor Plugins (14 total plugins)
6. Competing Hypotheses Matrix (ACH) CRUD + REST + MCP + Local RAG MCP
"""

from __future__ import annotations

import json
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
import httpx

import app.main as main_mod
from app.connectors.vn_structured_intel import fetch_academic_coauthor_network
from app.core.document_cache import DocumentCache
from app.core.evidence_vault import EvidenceVault
from app.core.graph_analytics import find_shortest_paths_between_entities
from app.core.graph_store import GraphStore
from app.core.schemas import EdgeCreate, FeatureClaim, NodeCreate, WorkspaceCreate
from app.mcp_server import handle_mcp_request
from app.plugins.registry import PluginRegistry


@pytest.mark.asyncio
async def test_pubmed_203_ncbi_eutilities_fallback(tmp_path: Path) -> None:
    db_file = tmp_path / "pubmed_vault.db"
    store = GraphStore(db_file)
    ws = store.create_workspace(WorkspaceCreate(name="PubMed Evidence Case"))
    vault = EvidenceVault(db_file)

    async def _handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "pubmed.ncbi.nlm.nih.gov/36501435" in url:
            return httpx.Response(203, text="<html><body>Checking browser...</body></html>")
        if "esummary.fcgi" in url:
            return httpx.Response(
                200,
                json={
                    "result": {
                        "36501435": {
                            "title": "Liquid chromatography method for simultaneous determination.",
                            "fulljournalname": "Journal of Pharmaceutical Analysis",
                            "pubdate": "2022 Dec",
                            "authors": [{"name": "Tran VH"}, {"name": "Thai KM"}],
                        }
                    }
                },
            )
        if "efetch.fcgi" in url:
            return httpx.Response(
                200,
                text=(
                    "<PubmedArticleSet><PubmedArticle><MedlineCitation>"
                    "<Article><Abstract><AbstractText>Liquid chromatography validation for Salazosulfapyridine.</AbstractText></Abstract></Article>"
                    "</MedlineCitation></PubmedArticle></PubmedArticleSet>"
                ),
            )
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(_handler)) as client:
        res = await vault.archive_url(
            ws.id,
            "https://pubmed.ncbi.nlm.nih.gov/36501435/",
            client=client,
        )

    assert res["ok"] is True
    assert res["source"] == "ncbi_eutilities_official"
    snap = res["snapshot"]
    assert len(snap["content_sha256"]) == 64
    client_ev = TestClient(main_mod.app)
    orig_store = main_mod.store
    main_mod.store = store
    try:
        r_file = client_ev.get(snap["view_url"])
        assert r_file.status_code == 200
        assert "Tran VH" in r_file.text
        assert "Salazosulfapyridine" in r_file.text
        assert "36501435" in r_file.text
    finally:
        main_mod.store = orig_store


def test_document_cache_hybrid_rag_search(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db_file = tmp_path / "rag_cache.db"
    store = GraphStore(db_file)
    cache = DocumentCache(db_file)
    cache.put(
        url="https://khoaduoc.pnt.edu.vn/quyet-dinh-2025.pdf",
        content_sha256="abc123def456",
        doc_type="pdf",
        extracted_text=(
            "QUYẾT ĐỊNH BỔ NHIỆM\n"
            "Ông Trần Việt Hùng giữ chức vụ Viện trưởng Viện Kiểm nghiệm thuốc TP.HCM từ năm 2017.\n"
            "Năm 2025 được công nhận đạt tiêu chuẩn chức danh Giáo sư ngành Dược học."
        ),
        metadata={"title": "Quyết định nhân sự Khoa Dược PNTU"},
        ttl_seconds=3600,
    )

    # Search with unaccented Vietnamese query -> accent-folded / FTS5 match must succeed
    hits = cache.search_hybrid("tran viet hung", limit=5)
    assert len(hits) == 1
    assert hits[0]["source_url"] == "https://khoaduoc.pnt.edu.vn/quyet-dinh-2025.pdf"
    assert "Trần Việt Hùng" in hits[0]["excerpt"] or "vien truong" in hits[0]["excerpt"].lower()

    # Exact REST endpoint test
    monkeypatch.setattr(main_mod, "store", store)
    client = TestClient(main_mod.app)
    r = client.get("/api/evidence/search", params={"q": "Trần Việt Hùng"})
    assert r.status_code == 200
    assert r.json()["count"] == 1


@pytest.mark.asyncio
async def test_global_graph_shortest_path_and_entity_merge(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db_file = tmp_path / "global_paths.db"
    store = GraphStore(db_file)
    ws1 = store.create_workspace(WorkspaceCreate(name="Chuyên án Trần Việt Hùng"))
    ws2 = store.create_workspace(WorkspaceCreate(name="Chuyên án Tô Mạnh Hùng"))

    p1 = store.upsert_node(ws1.id, NodeCreate(type="Person", label="GS.TS.DS Trần Việt Hùng"))
    # Duplicate node spelling inside ws1 to test Entity Merge
    p1_dup = store.upsert_node(
        ws1.id,
        NodeCreate(
            type="Person",
            label="Trần Việt Hùng (Viện trưởng)",
            claims=[FeatureClaim(key="birth_year", value="1974", confidence=0.95)],
        ),
    )
    sala_ws1 = store.upsert_node(ws1.id, NodeCreate(type="Org", label="Công ty TNHH Dược phẩm SALA"))
    store.add_edge(ws1.id, EdgeCreate(source_id=p1.id, target_id=sala_ws1.id, relation="CROSS_CHECK_TARGET", status="HYPOTHESIS"))
    store.add_edge(ws1.id, EdgeCreate(source_id=p1_dup.id, target_id=sala_ws1.id, relation="LEADS", status="VERIFIED"))

    # Merge p1_dup into p1 -> claims + edges preserved, no duplicate self-loop
    merged = store.merge_nodes(ws1.id, p1.id, [p1_dup.id])
    assert merged is not None
    assert merged["merged_count"] == 1
    snap1 = store.get_graph(ws1.id)
    assert snap1 is not None
    assert len(snap1.nodes) == 2
    p1_refreshed = next(n for n in snap1.nodes if n.id == p1.id)
    claim_vals = {c.value for c in p1_refreshed.claims}
    assert "1974" in claim_vals
    aliases = p1_refreshed.dynamic_traits.get("aliases") or []
    assert any("Viện trưởng" in str(a) for a in aliases)

    # Workspace 2 bridges via shared SALA entity name
    p2 = store.upsert_node(ws2.id, NodeCreate(type="Person", label="Tô Mạnh Hùng"))
    sala_ws2 = store.upsert_node(ws2.id, NodeCreate(type="Org", label="Công ty TNHH Dược phẩm SALA"))
    store.add_edge(ws2.id, EdgeCreate(source_id=p2.id, target_id=sala_ws2.id, relation="LEGAL_REPRESENTATIVE", status="VERIFIED"))

    global_g = store.build_global_master_graph(limit_nodes=100)
    assert global_g["total_workspaces"] == 2
    assert global_g["total_nodes"] == 3  # p1, SALA (unified!), p2

    paths_res = find_shortest_paths_between_entities(global_g, "Trần Việt Hùng", "Tô Mạnh Hùng", max_hops=4)
    assert paths_res["ok"] is True
    assert paths_res["path_count"] >= 1
    assert paths_res["paths"][0]["hops"] == 2
    chain_labels = [nd["label"] for nd in paths_res["paths"][0]["nodes"]]
    assert "Công ty TNHH Dược phẩm SALA" in chain_labels

    # Verify REST + MCP endpoints
    monkeypatch.setattr(main_mod, "store", store)
    client = TestClient(main_mod.app)
    r_glob = client.get("/api/graph/global")
    assert r_glob.status_code == 200
    assert r_glob.json()["total_nodes"] == 3

    r_sp = client.get("/api/graph/shortest-path", params={"source": "Trần Việt Hùng", "target": "Tô Mạnh Hùng"})
    assert r_sp.status_code == 200
    assert r_sp.json()["path_count"] >= 1

    mcp_sp = await handle_mcp_request(
        {
            "jsonrpc": "2.0",
            "id": 401,
            "method": "tools/call",
            "params": {"name": "dupin_find_hidden_paths", "arguments": {"source": "Trần Việt Hùng", "target": "Tô Mạnh Hùng"}},
        },
        store,
    )
    sp_data = json.loads(mcp_sp["result"]["content"][0]["text"])
    assert sp_data["ok"] is True
    assert sp_data["path_count"] >= 1


@pytest.mark.asyncio
async def test_phase4_plugins_and_ach_hypotheses(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db_file = tmp_path / "phase4_plugins_ach.db"
    store = GraphStore(db_file)
    ws = store.create_workspace(WorkspaceCreate(name="ACH Hypothesis Case"))

    # 1. Verify all 14 plugins are registered including the 3 Phase 4 connectors
    reg = PluginRegistry()
    manifests = reg.list_manifests()
    ids = {m["id"] for m in manifests}
    assert len(manifests) >= 14
    assert {"vn_enterprise_registry", "vn_procurement_intel", "academic_coauthor_graph"}.issubset(ids)

    # 2. Test academic_coauthor_graph connector with mocked OpenAlex JSON
    async def _openalex_handler(request: httpx.Request) -> httpx.Response:
        u = str(request.url)
        if "/authors" in u:
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "id": "https://openalex.org/A5001",
                            "display_name": "Tran Viet Hung",
                            "orcid": "https://orcid.org/0000-0001-2345-6789",
                            "works_count": 24,
                            "cited_by_count": 190,
                            "last_known_institutions": [{"display_name": "Pham Ngoc Thach University of Medicine"}],
                        }
                    ]
                },
            )
        if "/works" in u:
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "id": "https://openalex.org/W9001",
                            "title": "HPLC quantification study",
                            "publication_year": 2023,
                            "authorships": [
                                {"author": {"id": "https://openalex.org/A5001", "display_name": "Tran Viet Hung"}},
                                {"author": {"id": "https://openalex.org/A5002", "display_name": "Thai Khac Minh"}},
                            ],
                        }
                    ]
                },
            )
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(_openalex_handler)) as client:
        coauth = await fetch_academic_coauthor_network("Tran Viet Hung", client=client)
    assert coauth["ok"] is True
    assert coauth["author_profile"]["display_name"] == "Tran Viet Hung"
    assert any(c["name"] == "Thai Khac Minh" for c in coauth["coauthors"])

    # 3. Verify ACH Hypotheses CRUD via REST and MCP dupin_manage_hypotheses
    monkeypatch.setattr(main_mod, "store", store)
    client = TestClient(main_mod.app)
    r_up = client.post(
        f"/api/workspaces/{ws.id}/hypotheses",
        json={
            "statement": "Công ty SALA và mục tiêu có mối liên hệ nhân sự gián tiếp",
            "status": "OPEN",
            "supporting": ["Cùng xuất hiện trên văn bản 2024"],
            "contradicting": ["Chưa thấy góp vốn chung"],
            "gaps": ["Cần tra sổ đăng ký cổ đông"],
            "confidence": 0.55,
        },
    )
    assert r_up.status_code == 200
    hid = r_up.json()["hypothesis"]["id"]

    r_list = client.get(f"/api/workspaces/{ws.id}/hypotheses")
    assert r_list.status_code == 200
    assert r_list.json()["count"] == 1

    mcp_h = await handle_mcp_request(
        {
            "jsonrpc": "2.0",
            "id": 502,
            "method": "tools/call",
            "params": {
                "name": "dupin_manage_hypotheses",
                "arguments": {
                    "action": "upsert",
                    "workspace_id": ws.id,
                    "hypothesis_id": hid,
                    "statement": "Công ty SALA và mục tiêu có mối liên hệ nhân sự gián tiếp",
                    "status": "INCONCLUSIVE",
                    "supporting": ["Cùng xuất hiện trên văn bản 2024"],
                    "contradicting": ["Chưa thấy góp vốn chung", "Đại diện pháp luật là cá nhân khác"],
                    "confidence": 0.35,
                },
            },
        },
        store,
    )
    mh = json.loads(mcp_h["result"]["content"][0]["text"])
    assert mh["ok"] is True
    assert mh["hypothesis"]["status"] == "INCONCLUSIVE"


@pytest.mark.asyncio
async def test_source_hygiene_tier_audit_and_prune(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.core.source_hygiene import audit_workspace_sources, classify_source_url

    assert classify_source_url("https://xaydungchinhsach.chinhphu.vn/a.htm")["tier"] == "official"
    assert classify_source_url("https://masothue.com/0312567933-sala")["tier"] == "aggregator"
    assert classify_source_url("https://pdfcoffee.com/file.html")["tier"] == "aggregator"
    assert classify_source_url("https://www.google.com/goto?url=abc")["tier"] == "junk"

    db_file = tmp_path / "source_hygiene.db"
    store = GraphStore(db_file)
    ws = store.create_workspace(WorkspaceCreate(name="Source Audit Case"))
    store.add_dossier_item(ws.id, "Official", "[SỰ THẬT] A", source_url="https://dav.gov.vn/doc.pdf")
    store.add_dossier_item(ws.id, "Agg", "[SỰ THẬT] B", source_url="https://masothue.com/123")
    store.add_dossier_item(ws.id, "Dead", "[SỰ THẬT] C", source_url="https://example.org/404-missing")
    store.add_dossier_item(ws.id, "Redirect", "[SỰ THẬT] D", source_url="https://www.google.com/goto?url=xyz")

    async def _probe_handler(request: httpx.Request) -> httpx.Response:
        u = str(request.url)
        if "dav.gov.vn" in u:
            return httpx.Response(200, content=b"%PDF-1.4", headers={"content-type": "application/pdf"})
        if "masothue.com" in u:
            return httpx.Response(203, text="<title>Checking your browser...</title>")
        if "404-missing" in u:
            return httpx.Response(404, text="<title>404 Not Found</title>")
        return httpx.Response(200, text="<title>OK</title>")

    async with httpx.AsyncClient(transport=httpx.MockTransport(_probe_handler)) as client:
        res = await audit_workspace_sources(store, ws.id, check_live=True, client=client)

    assert res["total"] == 4
    # Highest tier (official gov.vn) must sort first
    assert res["sources"][0]["tier"] == "official"
    assert res["sources"][0]["live_status"] == "alive"
    status_by_url = {s["url"]: s["live_status"] for s in res["sources"]}
    assert status_by_url["https://masothue.com/123"] == "bot_blocked"
    assert status_by_url["https://example.org/404-missing"] == "dead"
    assert status_by_url["https://www.google.com/goto?url=xyz"] == "dead"

    # Prune dead/junk URLs via REST endpoint while keeping official record intact
    monkeypatch.setattr(main_mod, "store", store)
    client_api = TestClient(main_mod.app)
    r_prune = client_api.post(
        f"/api/workspaces/{ws.id}/sources/prune",
        json={"urls": ["https://example.org/404-missing", "https://www.google.com/goto?url=xyz"]},
    )
    assert r_prune.status_code == 200
    assert r_prune.json()["removed_refs"] == 2
    r_after = client_api.get(f"/api/workspaces/{ws.id}/sources")
    assert r_after.status_code == 200
    assert r_after.json()["total"] == 2
    assert len(store.list_dossier_items(ws.id)) == 4  # Facts preserved, only bad source_url stripped


@pytest.mark.asyncio
async def test_mcp_graph_intelligence_and_edge_verification(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db_file = tmp_path / "graph_intel.db"
    store = GraphStore(db_file)
    ws = store.create_workspace(WorkspaceCreate(name="Graph Intelligence Case"))

    n_a = store.upsert_node(ws.id, NodeCreate(type="Person", label="Nguyễn Văn A", confidence=0.9))
    n_b = store.upsert_node(ws.id, NodeCreate(type="Person", label="Trần Thị B", confidence=0.9))
    n_m1 = store.upsert_node(ws.id, NodeCreate(type="Org", label="Công ty Cầu Nối 1", confidence=0.9))
    n_m2 = store.upsert_node(ws.id, NodeCreate(type="Org", label="Công ty Cầu Nối 2", confidence=0.9))
    n_evt = store.upsert_node(ws.id, NodeCreate(type="Event", label="Hợp đồng Y tế 2024", confidence=0.8))

    store.add_edge(ws.id, EdgeCreate(source_id=n_a.id, target_id=n_m1.id, relation="DIRECTOR", confidence=0.9, status="VERIFIED"))
    store.add_edge(ws.id, EdgeCreate(source_id=n_b.id, target_id=n_m1.id, relation="SHAREHOLDER", confidence=0.9, status="VERIFIED"))
    store.add_edge(ws.id, EdgeCreate(source_id=n_a.id, target_id=n_m2.id, relation="ADVISOR", confidence=0.85, status="VERIFIED"))
    store.add_edge(ws.id, EdgeCreate(source_id=n_b.id, target_id=n_m2.id, relation="PARTNER", confidence=0.85, status="VERIFIED"))
    e_hyp = store.add_edge(
        ws.id,
        EdgeCreate(
            source_id=n_a.id,
            target_id=n_evt.id,
            relation="SIGNED_CONTRACT",
            confidence=0.45,
            status="HYPOTHESIS",
            evidence_quote="Tin đồn sơ bộ",
        ),
    )

    # 1. MCP tool: dupin_graph_intelligence (workspace scope)
    res_intel = await handle_mcp_request(
        {
            "jsonrpc": "2.0",
            "id": 701,
            "method": "tools/call",
            "params": {
                "name": "dupin_graph_intelligence",
                "arguments": {"workspace_id": ws.id, "scope": "workspace", "top_k_links": 5},
            },
        },
        store,
    )
    intel = json.loads(res_intel["result"]["content"][0]["text"])
    assert intel["ok"] is True
    assert intel["scope"] == "workspace"
    assert intel["node_count"] == 5
    assert len(intel["communities"]) >= 1
    assert len(intel["node_community_map"]) == 5

    preds = intel["predicted_hidden_links"]
    assert len(preds) >= 1
    pair_labels = {tuple(sorted((p["source_label"], p["target_label"]))) for p in preds}
    assert ("Nguyễn Văn A", "Trần Thị B") in pair_labels
    ab_pred = next(p for p in preds if {p["source_label"], p["target_label"]} == {"Nguyễn Văn A", "Trần Thị B"})
    assert len(ab_pred["shared_bridges"]) == 2
    assert ab_pred["predicted_probability"] > 0
    assert len(ab_pred["suggested_search_queries"]) >= 1
    assert ab_pred["pair_key"]

    assert len(intel["unverified_edges"]) == 1
    assert intel["unverified_edges"][0]["edge_id"] == e_hyp.id
    assert len(intel["next_mcp_actions"]) >= 1

    # 2. MCP tool: dupin_verify_graph_edge
    res_verify = await handle_mcp_request(
        {
            "jsonrpc": "2.0",
            "id": 702,
            "method": "tools/call",
            "params": {
                "name": "dupin_verify_graph_edge",
                "arguments": {
                    "edge_id": e_hyp.id,
                    "status": "VERIFIED",
                    "confidence": 0.92,
                    "evidence_quote": "Quyết định đấu thầu số 12/QĐ",
                    "source_url": "https://chinhphu.vn/qd-12",
                },
            },
        },
        store,
    )
    verified = json.loads(res_verify["result"]["content"][0]["text"])
    assert verified["ok"] is True
    assert verified["edge"]["status"] == "VERIFIED"
    assert verified["edge"]["confidence"] == 0.92
    assert "12/QĐ" in verified["edge"]["evidence_quote"]

    # 3. MCP tool: dupin_graph_intelligence (global scope)
    res_global = await handle_mcp_request(
        {
            "jsonrpc": "2.0",
            "id": 703,
            "method": "tools/call",
            "params": {
                "name": "dupin_graph_intelligence",
                "arguments": {"workspace_id": ws.id, "scope": "global", "top_k_links": 5},
            },
        },
        store,
    )
    g_intel = json.loads(res_global["result"]["content"][0]["text"])
    assert g_intel["ok"] is True
    assert g_intel["scope"] == "global"

    # 4. REST endpoints: GET graph/intelligence & PATCH /api/edges/{edge_id}
    monkeypatch.setattr(main_mod, "store", store)
    client_api = TestClient(main_mod.app)
    r_get = client_api.get(f"/api/workspaces/{ws.id}/graph/intelligence?scope=workspace&top_k_links=5")
    assert r_get.status_code == 200
    assert r_get.json()["unverified_edges"] == []

    r_patch = client_api.patch(
        f"/api/edges/{e_hyp.id}",
        json={"status": "HYPOTHESIS", "confidence": 0.6},
    )
    assert r_patch.status_code == 200
    assert r_patch.json()["status"] == "HYPOTHESIS"
    assert r_patch.json()["confidence"] == 0.6
