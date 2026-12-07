"""Retrieval metrics (ARCH-008; PRD-032; DEVIATIONS.md #63): Recall@K,
capped Recall@K and nDCG@K on hand-worked rankings."""

from __future__ import annotations

import math

import pytest

from app.eval.ablation.metrics import (
    capped_recall_at_k,
    ndcg_at_k,
    ranking_metrics,
    recall_at_k,
)

GOLD = frozenset({"a", "b", "c", "d", "e"})  # five gold passages


def test_capped_recall_reaches_one_when_k_is_below_the_gold_size() -> None:
    ranking = ["a", "b", "x", "y"]
    assert recall_at_k(ranking, GOLD, 2) == pytest.approx(2 / 5)  # ceiling 2/5
    assert capped_recall_at_k(ranking, GOLD, 2) == 1.0
    assert capped_recall_at_k(ranking, GOLD, 4) == pytest.approx(2 / 4)
    # K above the gold size: capped recall equals plain recall
    assert capped_recall_at_k(ranking, GOLD, 10) == recall_at_k(ranking, GOLD, 10)


def test_ndcg_is_one_for_a_perfect_ranking_at_every_k() -> None:
    perfect = ["a", "b", "c", "d", "e", "x"]
    assert all(ndcg_at_k(perfect, GOLD, k) == pytest.approx(1.0) for k in (1, 3, 5, 6))


def test_ndcg_rewards_early_hits_and_counts_a_duplicate_once() -> None:
    # gold at ranks 2 and 3, K=3: DCG = 1/log2(3) + 1/log2(4); ideal = 3 hits
    dcg = 1 / math.log2(3) + 1 / math.log2(4)
    ideal = 1 + 1 / math.log2(3) + 1 / math.log2(4)
    assert ndcg_at_k(["x", "a", "b"], GOLD, 3) == pytest.approx(dcg / ideal)
    assert ndcg_at_k(["a", "x", "y"], GOLD, 3) > ndcg_at_k(["x", "y", "a"], GOLD, 3)
    assert ndcg_at_k(["a", "a"], GOLD, 2) == pytest.approx(1 / (1 + 1 / math.log2(3)))


def test_empty_gold_scores_zero_and_ranking_metrics_aligns_with_k() -> None:
    assert ndcg_at_k(["a"], frozenset(), 1) == 0.0
    assert capped_recall_at_k(["a"], frozenset(), 1) == 0.0
    m = ranking_metrics(["a", "x"], GOLD, (1, 2))
    assert set(m) == {"recall", "mrr", "hit", "capped_recall", "ndcg"}
    assert all(len(v) == 2 for v in m.values())
