"""Retrieval metrics (ARCH-008; PRD-032). Ported from Hospital_RAG_Platform
`app/eval/metrics.py` (retrieval part only).

Recall@K = |top-K ∩ gold| / |gold| (primary). MRR@K = 1 / rank of the first
gold chunk within the top K, else 0. Hit@K = any gold chunk in the top K.

Secondary, normalised for gold-set size (DEVIATIONS.md #63): a perfect
ranking scores 1.0 at every K, however large the gold set.

- Capped Recall@K = |top-K ∩ gold| / min(K, |gold|) (BEIR's R_cap@K).
- nDCG@K, binary relevance: DCG = sum over ranks i <= K of rel_i / log2(i + 1),
  divided by the ideal DCG (min(K, |gold|) relevant items at ranks 1..).
  A gold item counts at its first rank only, so a duplicate passage is not
  rewarded twice (as Recall@K counts distinct passages).
"""

from __future__ import annotations

import math
from collections.abc import Sequence


def recall_at_k(ranking: Sequence[str], gold: frozenset[str] | set[str], k: int) -> float:
    if not gold:
        return 0.0
    return len(set(ranking[:k]) & gold) / len(gold)


def reciprocal_rank_at_k(ranking: Sequence[str], gold: frozenset[str] | set[str], k: int) -> float:
    for i, cid in enumerate(ranking[:k], start=1):
        if cid in gold:
            return 1.0 / i
    return 0.0


def hit_at_k(ranking: Sequence[str], gold: frozenset[str] | set[str], k: int) -> float:
    return 1.0 if any(c in gold for c in ranking[:k]) else 0.0


def first_relevant_rank(ranking: Sequence[str], gold: frozenset[str] | set[str]) -> int | None:
    """1-based rank of the first gold chunk in the full ranking."""
    for i, cid in enumerate(ranking, start=1):
        if cid in gold:
            return i
    return None


def capped_recall_at_k(ranking: Sequence[str], gold: frozenset[str] | set[str], k: int) -> float:
    if not gold or k < 1:
        return 0.0
    return len(set(ranking[:k]) & gold) / min(k, len(gold))


def ndcg_at_k(ranking: Sequence[str], gold: frozenset[str] | set[str], k: int) -> float:
    if not gold or k < 1:
        return 0.0
    seen: set[str] = set()
    dcg = 0.0
    for i, item in enumerate(ranking[:k], start=1):
        if item in gold and item not in seen:
            seen.add(item)
            dcg += 1.0 / math.log2(i + 1)
    ideal = sum(1.0 / math.log2(i + 1) for i in range(1, min(k, len(gold)) + 1))
    return dcg / ideal


def ranking_metrics(
    ranking: Sequence[str], gold: frozenset[str] | set[str], k_values: Sequence[int]
) -> dict[str, list[float]]:
    """Every per-K metric of one ranking, as lists aligned with `k_values`.
    Needs the ranking to at least max(k_values) deep (or the whole corpus)."""
    return {
        "recall": [recall_at_k(ranking, gold, k) for k in k_values],
        "mrr": [reciprocal_rank_at_k(ranking, gold, k) for k in k_values],
        "hit": [hit_at_k(ranking, gold, k) for k in k_values],
        "capped_recall": [capped_recall_at_k(ranking, gold, k) for k in k_values],
        "ndcg": [ndcg_at_k(ranking, gold, k) for k in k_values],
    }
