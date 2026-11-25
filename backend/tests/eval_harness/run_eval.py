"""Unified CLI Runner for Dupin v3 Dual-Layer Evaluation Harness (Tier 1 + Tier 2)."""

from __future__ import annotations

import json
from pathlib import Path

from tests.eval_harness.noisy_corpus import (
    build_private_train_noisy_corpus,
    build_synthetic_noisy_corpus,
    evaluate_strategy_on_corpus,
)
from tests.eval_harness.test_component_replay import evaluate_tier1_components


def main() -> None:
    t1 = evaluate_tier1_components()
    syn_corpus, syn_cases = build_synthetic_noisy_corpus()
    t2_syn = evaluate_strategy_on_corpus(syn_corpus, syn_cases, k=8)

    summary = {
        "tier1_component_replay": t1,
        "tier2_synthetic_noisy_corpus": {k: v for k, v in t2_syn.items() if k != "per_case"},
    }

    train_path = Path(__file__).resolve().parents[2] / "data" / "train.json"
    if train_path.exists():
        priv_corpus, priv_cases = build_private_train_noisy_corpus(train_path)
        t2_priv = evaluate_strategy_on_corpus(priv_corpus, priv_cases, k=8)
        summary["tier2_private_train_json_baseline"] = {k: v for k, v in t2_priv.items() if k != "per_case"}

    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
