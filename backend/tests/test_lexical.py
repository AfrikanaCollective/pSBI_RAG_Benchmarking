"""Lexical channel: Okapi BM25 / TF x IDF in memory (ARCH-007). Ported from
Hospital_RAG_Platform `tests/test_unified_ablation_blend.py`."""

from __future__ import annotations

import pytest

from app.retrieval.lexical import LexicalIndex, lexical_query_vector
from app.retrieval.sparse import query_sparse_vector
from tests.retrieval_helpers import counts

_SHORT = "Sepsis antibiotics duration."
_LONG = "sepsis " * 20 + " ".join(f"filler{i}" for i in range(200))
_CORPUS = {"short": counts(_SHORT), "long": counts(_LONG), "none": counts("unrelated text")}


def test_okapi_ranks_a_short_specific_chunk_above_a_long_repetitive_one() -> None:
    scores = LexicalIndex(_CORPUS).scores("sepsis antibiotics")
    assert scores["short"] > scores["long"] > 0
    assert "none" not in scores  # no shared term: not matched


def test_tfidf_is_what_okapi_corrects() -> None:
    scores = LexicalIndex(_CORPUS, scorer="tfidf").scores("sepsis antibiotics")
    assert scores["long"] > scores["short"]


def test_unknown_scorer_is_rejected() -> None:
    with pytest.raises(ValueError):
        LexicalIndex(_CORPUS, scorer="bm42")  # type: ignore[arg-type]


def test_lexical_query_vector_weights_only_the_area_question_terms() -> None:
    text = "What about sepsis antibiotics?\n\nThe patient had grunting."
    q = lexical_query_vector(text, emphasis="What about sepsis antibiotics?", weight=3.0)
    weights = dict(zip(q["indices"], q["values"], strict=True))
    by_term = {t: weights[query_sparse_vector(t)["indices"][0]] for t in ("sepsis", "grunting")}
    assert by_term == {"sepsis": 3.0, "grunting": 1.0}
    assert lexical_query_vector(text, emphasis="sepsis", weight=1.0) == query_sparse_vector(text)


def test_weighting_the_area_question_scales_its_contribution() -> None:
    idx = LexicalIndex(
        {"area": counts("sepsis antibiotics duration"), "patient": counts("grunting cyanosis")}
    )
    text = "sepsis antibiotics grunting cyanosis"
    flat = idx.scores(text)
    weighted = idx.scores(
        text, query_vector=lexical_query_vector(text, emphasis="sepsis antibiotics", weight=3.0)
    )
    assert weighted["area"] == pytest.approx(3 * flat["area"])
    assert weighted["patient"] == pytest.approx(flat["patient"])
