"""Tier 1 Evaluation Harness — Offline Component Replay Suite (CI-ready, 100% synthetic).

Evaluates fixed-input deterministic & verification components:
- L2 Gatekeeper (Precision, Recall, Gatekeeper False-Rejection Rate)
- High-Entropy Anchor Decoder (Student ID vs. MOET 7-digit major code / phone)
- Critic Verbatim Quote Grounding (Ungrounded Claim Rate)
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app.agents.critic import verify_quote_grounding
from app.agents.resolver import EntityResolutionAgent
from app.connectors.document_reader import extract_roster_candidates_from_excerpts
from app.core.anchor_decoder import decode_high_entropy_anchors
from app.core.schemas import FeatureCategory, FeatureClaim, Node
from app.pipeline.layer1_intake import parse_user_prompt
from app.pipeline.layer2_gatekeeper import OuterGatekeeper
from app.pipeline.models import InvestigationContext

GOLDEN_PATH = Path(__file__).resolve().parent / "golden_components.json"


def evaluate_tier1_components() -> dict[str, Any]:
    """Run all Tier 1 Component Replay checks and return calibrated metrics."""
    data = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))

    tp = fp = tn = fn = 0
    gk_failures: list[str] = []
    for case in data["gatekeeper_cases"]:
        parsed = parse_user_prompt(case["prompt"])
        anchors = decode_high_entropy_anchors(case["prompt"])
        ctx = InvestigationContext(
            workspace_id=f"eval-{case['id']}",
            raw_prompt=case["prompt"],
            parsed=parsed,
            anchors=anchors,
            region="vn",
            target_name=parsed.get("target_name", ""),
        )
        gk = OuterGatekeeper(ctx)
        accepted = gk.evaluate_candidate(case["title"], case["url"], case["snippet"])
        expected = bool(case["expected_accepted"])

        if expected and accepted:
            tp += 1
        elif not expected and not accepted:
            tn += 1
        elif not expected and accepted:
            fp += 1
            gk_failures.append(f"{case['id']}: FP (accepted unexpectedly)")
        else:
            fn += 1
            gk_failures.append(f"{case['id']}: FN (rejected={gk.telemetry.rejected_by_reason})")

        exp_reason = case.get("expected_reason")
        if not expected and not accepted and exp_reason:
            if exp_reason not in gk.telemetry.rejected_by_reason:
                gk_failures.append(
                    f"{case['id']}: expected reason '{exp_reason}', got {gk.telemetry.rejected_by_reason}"
                )

    precision = tp / (tp + fp) if (tp + fp) else 1.0
    recall = tp / (tp + fn) if (tp + fn) else 1.0
    false_rejection_rate = fn / (tp + fn) if (tp + fn) else 0.0

    # Anchor decoder accuracy
    anchor_failures: list[str] = []
    for ac in data["anchor_decoder_cases"]:
        dec = decode_high_entropy_anchors(ac["text"])
        sids = {s["student_id"] for s in dec.get("student_ids", [])}
        for must_in in ac["must_include_sids"]:
            if must_in not in sids:
                anchor_failures.append(f"{ac['id']}: missing SID {must_in}")
        for must_out in ac["must_exclude_sids"]:
            if must_out in sids:
                anchor_failures.append(f"{ac['id']}: leaked excluded ID {must_out}")

    # Critic Verbatim Quote Grounding
    ungrounded_leaks = 0
    critic_failures: list[str] = []
    for cc in data["critic_grounding_cases"]:
        score = verify_quote_grounding(cc["claim_quote"], cc["source_text"])
        is_verified = score >= 0.70
        if is_verified != bool(cc["expected_verified"]):
            critic_failures.append(f"{cc['id']}: expected verified={cc['expected_verified']}, got {is_verified} (score={score:.2f})")
        if not cc["expected_verified"] and is_verified:
            ungrounded_leaks += 1

    neg_critic_total = sum(1 for c in data["critic_grounding_cases"] if not c["expected_verified"])
    ungrounded_claim_rate = ungrounded_leaks / neg_critic_total if neg_critic_total else 0.0

    # Roster partial-name expansion (including 5-word names)
    roster_failures: list[str] = []
    for rc in data.get("roster_expansion_cases", []):
        cands = extract_roster_candidates_from_excerpts([{"page": 1, "line": rc["line"]}], rc["partial_name"])
        if not cands or cands[0]["full_name"] != rc["expected_full_name"] or cands[0]["birth_date"] != rc["expected_dob"]:
            roster_failures.append(f"{rc['id']}: got {cands}")

    # 8D Entity Resolution (same entity + negative veto)
    resolver = EntityResolutionAgent()
    er_failures: list[str] = []
    for ec in data.get("entity_resolution_cases", []):
        node_a = Node(
            id=f"{ec['id']}-a",
            workspace_id="eval",
            type="Person",
            label=ec["label_a"],
            normalized_label=ec["label_a"].lower(),
            claims=[
                FeatureClaim(
                    category=FeatureCategory(c["category"]),
                    key=c["key"],
                    value=c["value"],
                    polarity=c["polarity"],
                    source_url="https://eval.example.edu.vn/a",
                )
                for c in ec["claims_a"]
            ],
        )
        node_b = Node(
            id=f"{ec['id']}-b",
            workspace_id="eval",
            type="Person",
            label=ec["label_b"],
            normalized_label=ec["label_b"].lower(),
            claims=[
                FeatureClaim(
                    category=FeatureCategory(c["category"]),
                    key=c["key"],
                    value=c["value"],
                    polarity=c["polarity"],
                    source_url="https://eval.example.edu.vn/b",
                )
                for c in ec["claims_b"]
            ],
        )
        rep = resolver.compare_nodes(node_a, node_b)
        if rep.decision != ec["expected_decision"]:
            er_failures.append(f"{ec['id']}: expected {ec['expected_decision']}, got {rep.decision} ({rep.overall_probability})")

    return {
        "tier": "tier1_component_replay",
        "gatekeeper": {
            "total": len(data["gatekeeper_cases"]),
            "tp": tp,
            "tn": tn,
            "fp": fp,
            "fn": fn,
            "precision": round(precision, 4),
            "recall": round(recall, 4),
            "false_rejection_rate": round(false_rejection_rate, 4),
            "failures": gk_failures,
        },
        "anchor_decoder": {
            "total": len(data["anchor_decoder_cases"]),
            "failures": anchor_failures,
        },
        "critic_grounding": {
            "total": len(data["critic_grounding_cases"]),
            "ungrounded_claim_rate": round(ungrounded_claim_rate, 4),
            "failures": critic_failures,
        },
        "roster_expansion": {
            "total": len(data.get("roster_expansion_cases", [])),
            "failures": roster_failures,
        },
        "entity_resolution_8d": {
            "total": len(data.get("entity_resolution_cases", [])),
            "failures": er_failures,
        },
    }


def test_tier1_component_replay_baseline() -> None:
    report = evaluate_tier1_components()
    gk = report["gatekeeper"]
    assert gk["failures"] == [], f"Gatekeeper regressions: {gk['failures']}"
    assert gk["precision"] >= 0.95
    assert gk["recall"] >= 0.95
    assert gk["false_rejection_rate"] <= 0.05
    assert report["anchor_decoder"]["failures"] == []
    assert report["critic_grounding"]["failures"] == []
    assert report["critic_grounding"]["ungrounded_claim_rate"] == 0.0
    assert report["roster_expansion"]["failures"] == []
    assert report["entity_resolution_8d"]["failures"] == []
