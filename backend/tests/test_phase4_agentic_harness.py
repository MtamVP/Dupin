"""Comprehensive tests for Dupin v3 Phase 4: Dynamic Selectivity Planner, Structured Partial-Name Matching,
Model-Agnostic Agentic OSINT Harness, GeminiDecisionArbiter, TrajectoryLogger, and Atomic MCP Tools.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.core.graph_store import GraphStore
from app.core.key_pool import APIKeyCreate, IntegrationStore, LocalHostConfig
from app.mcp_server import handle_mcp_request
from app.pipeline.agentic_harness import (
    AgenticOSINTHarness,
    GeminiDecisionArbiter,
    search_wayback_cdx_prefix,
)
from app.pipeline.layer1_intake import parse_user_prompt
from app.pipeline.layer2_gatekeeper import OuterGatekeeper
from app.pipeline.models import InvestigationContext
from app.pipeline.query_planner import (
    build_selectivity_query_plan,
    classify_org_emission,
    classify_partial_name,
    estimate_name_selectivity,
    match_candidate_name_structured,
)


def test_dynamic_selectivity_and_list_vs_profile_emitting() -> None:
    # List-emitting bounded container (school + cohort) -> Tier 1, high p_emit
    school = classify_org_emission("THPT Ánh Dương", has_time_slice=True)
    assert school["tier"] == 1
    assert school["emission_type"] == "list_emitting"
    assert school["p_emit"] >= 0.8

    # Profile-emitting private company -> Tier 1, low p_emit (do not hunt employee roster PDF!)
    corp = classify_org_emission("Công ty TNHH Công nghệ Alpha", has_time_slice=False)
    assert corp["emission_type"] == "profile_emitting"
    assert corp["p_emit"] <= 0.2

    # Giant umbrella org without time slice -> dynamically downgraded to Tier 2
    giant = classify_org_emission("FPT", has_time_slice=False)
    assert giant["tier"] == 2

    # Rare 4-word name -> dynamically upgraded to Tier 0
    rare = estimate_name_selectivity("Tôn Nữ Quỳnh Giao")
    assert rare["tier"] == 0
    assert rare["est_cardinality"] <= 50


def test_structured_partial_name_ambiguous_surname_middle_and_5_word_names() -> None:
    # 1. Pure Surname + Given (Type A): "Huỳnh" is surname, not in AMBIGUOUS_SURNAME_MIDDLE
    cls_a = classify_partial_name("Huỳnh Thuận")
    assert cls_a.mode == "type_a_surname_given"
    assert match_candidate_name_structured("Huỳnh Gia Thuận", "Huỳnh Thuận")["matched"] is True
    # 5-word name with 3 middle tokens must also match ({0,3} middle bound!)
    assert match_candidate_name_structured("Huỳnh Lê Ngọc Minh Thuận", "Huỳnh Thuận")["matched"] is True
    # Extra suffix token must NOT match
    assert match_candidate_name_structured("Huỳnh Gia Thuận Thiên", "Huỳnh Thuận")["matched"] is False

    # 2. Ambiguous Surname/Middle ("Hoàng Anh"): MUST match BOTH Type A AND Type B!
    cls_amb = classify_partial_name("Hoàng Anh")
    assert cls_amb.mode == "ambiguous_union"
    m_type_a = match_candidate_name_structured("Hoàng Gia Anh", "Hoàng Anh")
    m_type_b = match_candidate_name_structured("Nguyễn Hoàng Anh", "Hoàng Anh")
    m_5word = match_candidate_name_structured("Nguyễn Thị Minh Hoàng Anh", "Hoàng Anh")
    assert m_type_a["matched"] is True and m_type_a["match_type"] == "ambiguous_as_type_a"
    assert m_type_b["matched"] is True and m_type_b["match_type"] == "ambiguous_as_type_b"
    assert m_5word["matched"] is True

    # 3. Single-word name without Tier 0 anchor -> information deficit
    cls_def = classify_partial_name("Thuận", has_tier0_anchor=False)
    assert cls_def.information_deficit is True


def test_disjoint_context_partitioning_never_blindly_ands_stages() -> None:
    parsed = parse_user_prompt("Trần Gia Mẫu, 15/05/2007, THPT Ánh Dương, THCS Bình Minh")
    plan = build_selectivity_query_plan(parsed)
    stages = {g["stage"] for g in plan.context_groups}
    assert "stage_high" in stages and "stage_middle" in stages
    # Ensure NO query blindly forces BOTH THPT and THCS into one exact AND query
    for q in plan.ordered_queries:
        assert not ("THPT Ánh Dương" in q["query"] and "THCS Bình Minh" in q["query"])


@pytest.mark.asyncio
async def test_agentic_harness_bounded_loop_wayback_and_trajectory_logger(tmp_path: Path, monkeypatch) -> None:
    db_path = tmp_path / "agentic_loop.db"
    traj_path = tmp_path / "trajectories.jsonl"
    GraphStore(db_path)

    parsed = parse_user_prompt("Trần Gia Mẫu, 15/05/2007, THPT Ánh Dương")
    ctx = InvestigationContext(
        workspace_id="ws-agentic",
        raw_prompt="Trần Gia Mẫu, 15/05/2007, THPT Ánh Dương",
        parsed=parsed,
        anchors={},
        region="vn",
        target_name="Trần Gia Mẫu",
    )
    gk = OuterGatekeeper(ctx)

    # Mock WebSearchConnector.collect so the test runs 100% offline
    from app.connectors.base import CollectedDocument

    async def fake_collect(self: Any, query: str, **kwargs: Any) -> CollectedDocument:
        return CollectedDocument(
            source_type="web_search",
            title=query,
            url="https://mock.search",
            content="",
            metadata={
                "engines_used": ["searxng"],
                "results": [
                    {
                        "title": "Danh sách lớp 12A1 THPT Ánh Dương",
                        "url": "https://thptanhduong.edu.vn/ds-12a1",
                        "snippet": "14 Trần Gia Mẫu 15/05/2007 12A1 THPT Ánh Dương",
                        "consensus_score": 3,
                    }
                ],
            },
        )

    monkeypatch.setattr("app.connectors.web_search.WebSearchConnector.collect", fake_collect)

    # Mock Wayback CDX HTTP response
    def wayback_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json=[
                ["timestamp", "original", "statuscode", "mimetype"],
                ["20180901000000", "https://thcsbinhminh.edu.vn/ds-2018", "200", "text/html"],
            ],
        )

    # Scripted small-model JSON responses (including markdown fence wrapping to test robustness!)
    step_outputs = [
        '```json\n{"thought": "Search high-selectivity roster first", "missing_clue": "class", "tool": "search_web", "args": {"query": "Trần Gia Mẫu 15/05/2007"}, "stop": false}\n```',
        '{"thought": "Check Wayback for historical stage", "missing_clue": "earlier school", "tool": "search_wayback_cdx", "args": {"url_or_domain": "thcsbinhminh.edu.vn", "from_year": 2016, "to_year": 2020}, "stop": false}',
        '{"thought": "Evidence sufficient", "missing_clue": "", "tool": "none", "args": {}, "stop": true}',
    ]
    call_idx = {"i": 0}

    async def mock_llm(system_prompt: str, user_state: str) -> str:
        out = step_outputs[min(call_idx["i"], len(step_outputs) - 1)]
        call_idx["i"] += 1
        return out

    async with httpx.AsyncClient(transport=httpx.MockTransport(wayback_handler)) as mock_c:
        harness = AgenticOSINTHarness(
            ctx=ctx,
            gatekeeper=gk,
            db_path=db_path,
            max_steps=4,
            llm_fn=mock_llm,
            client=mock_c,
            trajectory_log_path=traj_path,
        )
        rep = await harness.run()

    assert rep.stop_reason == "agent_satisfied"
    assert rep.steps_executed == 3
    assert len(gk.ranked_sources) == 1
    assert traj_path.exists()
    logged = json.loads(traj_path.read_text(encoding="utf-8").splitlines()[0])
    assert logged["admitted_count"] == 1
    # PII must be redacted in trajectory logs!
    assert "15/05/2007" not in logged["prompt_redacted"]


@pytest.mark.asyncio
async def test_gemini_decision_arbiter_verdicts_and_zero_cloud_block(tmp_path: Path) -> None:
    db_path = tmp_path / "decision_test.db"
    int_store = IntegrationStore(db_path)
    int_store.add_key(APIKeyCreate(name="g1", provider="gemini", api_key="fake-gemini-key"))

    def decision_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "results": [
                    {"id": "cand_0", "probability": 0.92},
                    {"id": "cand_1", "probability": 0.55},
                    {"id": "cand_2", "probability": 0.12},
                ]
            },
        )

    arbiter = GeminiDecisionArbiter(db_path)
    assert arbiter.is_available() is True

    async with httpx.AsyncClient(transport=httpx.MockTransport(decision_handler)) as mock_c:
        verdicts = await arbiter.score_gray_zone_candidates(
            target_summary="Trần Gia Mẫu, 2007, THPT Ánh Dương",
            candidates=[
                {"title": "A", "url": "https://a.example", "snippet": "match"},
                {"title": "B", "url": "https://b.example", "snippet": "maybe"},
                {"title": "C", "url": "https://c.example", "snippet": "noise"},
            ],
            client=mock_c,
        )
    assert [v["action"] for v in verdicts] == ["promote", "co_steer", "reject"]

    # Switch to Zero Cloud-AI -> arbiter MUST disable itself 100%!
    int_store.save_local_config(LocalHostConfig(active_mode="local_only"))
    assert arbiter.is_available() is False
    assert await arbiter.score_gray_zone_candidates(target_summary="X", candidates=[{"url": "u"}]) == []


@pytest.mark.asyncio
async def test_atomic_mcp_tools_exposed_and_callable(tmp_path: Path) -> None:
    store = GraphStore(tmp_path / "mcp_v3.db")
    list_res = await handle_mcp_request({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, store)
    names = {t["name"] for t in list_res["result"]["tools"]}
    assert "dupin_plan_selectivity_queries" in names
    assert "dupin_read_doc_cached" in names
    assert "dupin_search_wayback_cdx" in names
    assert "dupin_search_web" in names
    assert "dupin_scan_portal_3format" in names
    assert len(names) >= 16

    plan_res = await handle_mcp_request(
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {
                "name": "dupin_plan_selectivity_queries",
                "arguments": {"prompt": "Hoàng Anh, 2007, THPT Ánh Dương"},
            },
        },
        store,
    )
    payload = json.loads(plan_res["result"]["content"][0]["text"])
    assert payload["recommended_playbook"] == "container_first_roster"
    assert payload["name_classification"]["mode"] == "ambiguous_union"

    # Disjoint-context check: RMIT Vietnam must be classified as Org (stage_uni), not Location ('vietnam')
    plan_rmit = await handle_mcp_request(
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {
                "name": "dupin_plan_selectivity_queries",
                "arguments": {"prompt": "Trần Gia Mẫu, 31/07/2007, THPT Lê Quý Đôn TP.HCM, RMIT Vietnam"},
            },
        },
        store,
    )
    p_rmit = json.loads(plan_rmit["result"]["content"][0]["text"])
    stages = {g["stage"] for g in p_rmit["context_groups"]}
    assert "stage_high" in stages and "stage_university" in stages


@pytest.mark.asyncio
async def test_harness_v2_json_self_repair_and_working_memory_telemetry(tmp_path: Path) -> None:
    """Verify Harness v2 repairs malformed small-model JSON in 1 retry and exposes L2 rejection telemetry."""
    from app.core.anchor_decoder import decode_high_entropy_anchors

    db_path = tmp_path / "harness_v2.db"
    parsed = parse_user_prompt("Trần Gia Mẫu, 31/07/2007, RMIT Vietnam, @giamau_dev")
    ctx = InvestigationContext(
        workspace_id="ws-v2",
        raw_prompt="Trần Gia Mẫu, 31/07/2007, RMIT Vietnam, @giamau_dev",
        parsed=parsed,
        anchors=decode_high_entropy_anchors(""),
        region="vn",
        target_name=parsed["target_name"],
    )
    gk = OuterGatekeeper(ctx)
    gk._record_reject("dob_mismatch_veto")

    seen_prompts: list[str] = []
    call_idx = 0

    async def flaky_small_llm(sys_p: str, user_p: str) -> str:
        nonlocal call_idx
        call_idx += 1
        seen_prompts.append(user_p)
        if call_idx == 1:
            return "Sorry, let me think about searching first..."  # malformed non-JSON
        return json.dumps({"thought": "Verified enough", "missing_clue": "", "tool": "none", "args": {}, "stop": True})

    harness = AgenticOSINTHarness(ctx=ctx, gatekeeper=gk, db_path=db_path, max_steps=2, llm_fn=flaky_small_llm)
    report = await harness.run()
    assert report.stop_reason == "agent_satisfied"
    assert call_idx == 2
    assert "dob_mismatch_veto" in seen_prompts[0]
    assert "giamau_dev" in seen_prompts[0]
