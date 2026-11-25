"""Unified CLI Runner for Dupin v3 Dual-Layer Evaluation Harness (Tier 1 + Tier 2)."""

from __future__ import annotations

import json
from pathlib import Path

from app.pipeline.query_planner import build_selectivity_query_plan
from tests.eval_harness.noisy_corpus import (
    build_private_train_noisy_corpus,
    build_synthetic_noisy_corpus,
    evaluate_strategy_on_corpus,
)
from tests.eval_harness.test_component_replay import evaluate_tier1_components


def _v3_selectivity_planner(parsed: dict, anchors: dict) -> list[str]:
    plan = build_selectivity_query_plan(parsed, anchors)
    return [q["query"] for q in plan.ordered_queries[:8]]


def main() -> None:
    t1 = evaluate_tier1_components()
    syn_corpus, syn_cases = build_synthetic_noisy_corpus()
    t2_syn_v2 = evaluate_strategy_on_corpus(syn_corpus, syn_cases, k=8)
    t2_syn_v3 = evaluate_strategy_on_corpus(syn_corpus, syn_cases, query_planner_fn=_v3_selectivity_planner, k=8)

    summary = {
        "tier1_component_replay": t1,
        "tier2_synthetic_v2_baseline": {k: v for k, v in t2_syn_v2.items() if k != "per_case"},
        "tier2_synthetic_v3_selectivity": {k: v for k, v in t2_syn_v3.items() if k != "per_case"},
    }

    train_path = Path(__file__).resolve().parents[2] / "data" / "train.json"
    if train_path.exists():
        priv_corpus, priv_cases = build_private_train_noisy_corpus(train_path)
        t2_priv_v2 = evaluate_strategy_on_corpus(priv_corpus, priv_cases, k=8)
        t2_priv_v3 = evaluate_strategy_on_corpus(
            priv_corpus, priv_cases, query_planner_fn=_v3_selectivity_planner, k=8
        )
        summary["tier2_private_train_v2_baseline"] = {k: v for k, v in t2_priv_v2.items() if k != "per_case"}
        summary["tier2_private_train_v3_selectivity"] = {k: v for k, v in t2_priv_v3.items() if k != "per_case"}

    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
