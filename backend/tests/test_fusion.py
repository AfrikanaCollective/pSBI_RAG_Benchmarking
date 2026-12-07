"""BM25 / SapBERT fusion (ARCH-007; PRD-030; DEVIATIONS.md #46)."""

from __future__ import annotations

import pytest

from app.retrieval.fusion import fuse, min_max_normalize

BM25 = {"a": 10.0, "b": 5.0, "c": 1.0}
DENSE = {"a": 0.1, "b": 0.9, "c": 0.5, "d": 0.95}


def _ids(r: list[tuple[str, float]]) -> list[str]:
    return [c for c, _ in r]


def test_min_max_normalize() -> None:
    assert min_max_normalize({}) == {}
    assert min_max_normalize({"x": 2.0, "y": 2.0}) == {"x": 1.0, "y": 1.0}
    assert min_max_normalize({"x": 1.0, "y": 3.0}) == {"x": 0.0, "y": 1.0}


def test_weight_one_removes_the_dense_channel() -> None:
    r = fuse(BM25, DENSE, bm25_weight=1.0)
    assert _ids(r) == ["a", "b", "c"]  # 'd' (dense only) is not ranked at all


def test_weight_zero_removes_the_lexical_channel() -> None:
    assert _ids(fuse(BM25, DENSE, bm25_weight=0.0)) == ["d", "b", "c", "a"]


def test_interior_weight_ranks_the_union_and_scores_the_weighted_sum() -> None:
    r = dict(fuse(BM25, DENSE, bm25_weight=0.4))
    assert set(r) == {"a", "b", "c", "d"}
    b, d = min_max_normalize(BM25), min_max_normalize(DENSE)
    assert r["b"] == pytest.approx(0.4 * b["b"] + 0.6 * d["b"])
    assert r["d"] == pytest.approx(0.6 * d["d"])  # missing lexical score counts 0


@pytest.mark.parametrize("w", [0.0, 1.0])
def test_rrf_endpoints_rank_like_minmax(w: float) -> None:
    assert _ids(fuse(BM25, DENSE, bm25_weight=w, fusion="rrf")) == _ids(
        fuse(BM25, DENSE, bm25_weight=w)
    )


def test_ties_break_by_the_tiebreak_key_then_chunk_id() -> None:
    tied = {"x": 1.0, "y": 1.0, "z": 1.0}
    assert _ids(fuse(tied, {}, bm25_weight=1.0)) == ["x", "y", "z"]
    key = {"x": "3", "y": "1", "z": "2"}.__getitem__
    assert _ids(fuse(tied, {}, bm25_weight=1.0, tiebreak=key)) == ["y", "z", "x"]


def test_invalid_weight_and_fusion_are_rejected() -> None:
    with pytest.raises(ValueError):
        fuse(BM25, DENSE, bm25_weight=1.2)
    with pytest.raises(ValueError):
        fuse(BM25, DENSE, bm25_weight=0.5, fusion="nope")  # type: ignore[arg-type]
