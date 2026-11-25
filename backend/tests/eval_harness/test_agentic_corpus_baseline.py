"""Tier 2 Evaluation Harness Tests — Synthetic Noisy Corpus (CI) + Local Private Baseline."""

from __future__ import annotations

from pathlib import Path

from tests.eval_harness.noisy_corpus import (
    build_private_train_noisy_corpus,
    build_synthetic_noisy_corpus,
    evaluate_strategy_on_corpus,
)


def test_tier2_synthetic_noisy_corpus_v2_baseline() -> None:
    """Verify v2 query strategy + L2 Gatekeeper achieves high Precision & Recall on synthetic noisy FTS5 corpus."""
    corpus, cases = build_synthetic_noisy_corpus()
    report = evaluate_strategy_on_corpus(corpus, cases, k=8)

    assert report["corpus_decoys"] >= 40
    assert report["mean_precision_at_k"] >= 0.90, f"Low P@K: {report}"
    assert report["mean_recall_at_k"] >= 0.90, f"Low R@K: {report}"
    assert report["mrr"] >= 0.90
    assert report["negative_fp_rate"] == 0.0, f"False positive on negative case: {report}"


def test_tier2_private_train_json_baseline_if_present() -> None:
    """When private `backend/data/train.json` exists locally, verify the noisy-corpus harness runs cleanly."""
    train_path = Path(__file__).resolve().parents[2] / "data" / "train.json"
    if not train_path.exists():
        return
    corpus, cases = build_private_train_noisy_corpus(train_path)
    report = evaluate_strategy_on_corpus(corpus, cases, k=8)
    assert report["positive_cases"] >= 10
    assert report["mean_precision_at_k"] > 0.0
    assert report["mean_recall_at_k"] > 0.0
