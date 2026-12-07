"""Evaluation-study sweep, results files and resume (ARCH-008; PRD-030..034)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.eval.ablation.results import append_rows, iter_rows, prepare_resume
from app.eval.ablation.runner import SweepSettings, sweep_record
from tests.ablation_fixtures import areas, eval_record, retriever, vocabulary

SETTINGS = SweepSettings(
    k_values=(2, 4),
    bm25_weights=(0.0, 0.5, 1.0),
    fusion="minmax",
    rrf_k=60,
    lexical_scorer="okapi",
    repeats=3,
    enrichment_scope="area",
)
PER_PATIENT = 4 * 2 * 2 * 3  # areas x L1 x L2 x weights


def _sweep(rec):  # noqa: ANN001, ANN202
    r, gold = retriever()
    return sweep_record(
        rec, areas(), retriever=r, gold=gold, vocabulary=vocabulary(), settings=SETTINGS
    ), r


def test_one_row_per_area_arm_and_weight_with_metrics_per_k() -> None:
    rows, r = _sweep(eval_record())
    assert len(rows) == PER_PATIENT
    assert {
        (x["area"], x["level1"], x["level2"], x["bm25_weight"]) for x in rows
    }.__len__() == PER_PATIENT
    ok = [x for x in rows if not x["excluded"]]
    assert ok and all(len(x["recall"]) == 2 and len(x["top"]) <= 4 for x in ok)
    inv = next(x for x in ok if x["area"] == "investigations" and x["bm25_weight"] == 1.0)
    assert r.corpus.chunk_ids[inv["top"][0]] == "i1"
    assert inv["recall"] == [1.0, 1.0] and inv["first_relevant_rank"] == 1
    assert inv["capped_recall"] == [1.0, 1.0] and inv["ndcg"] == [1.0, 1.0]


def test_backfill_recomputes_normalised_metrics_exactly_from_top() -> None:
    """DEVIATIONS.md #63: an older run's rows (no capped_recall / ndcg) get
    the same values a new sweep writes, from `top` and configuration.json."""
    from app.eval.ablation.runner import backfill_metrics  # noqa: PLC0415

    rows, r = _sweep(eval_record())
    _, gold = retriever()
    config = {
        "corpus": [
            {"chunk_id": c, "text_sha256": r.corpus.text_hashes[c]} for c in r.corpus.chunk_ids
        ],
        "gold_passages": {a: sorted(g) for a, g in gold.items()},
    }
    old = [{k: v for k, v in x.items() if k not in ("capped_recall", "ndcg")} for x in rows]
    again = list(backfill_metrics(old, config=config, k_values=SETTINGS.k_values))
    for new, back in zip(rows, again, strict=True):
        if not new["excluded"]:
            assert back["capped_recall"] == new["capped_recall"]
            assert back["ndcg"] == pytest.approx(new["ndcg"])


def test_dense_vectors_are_encoded_in_one_batch_per_area() -> None:
    r, gold = retriever()
    before = r.encoder.calls
    sweep_record(
        eval_record(), areas(), retriever=r, gold=gold, vocabulary=vocabulary(), settings=SETTINGS
    )
    assert r.encoder.calls - before == 4


def test_rows_carry_no_query_text_or_record_facts() -> None:
    rows, _ = _sweep(eval_record())
    blob = json.dumps(rows)
    assert "made-up complaint" not in blob and "grunting" not in blob
    assert all(len(x.get("query_sha256", "")) == 64 for x in rows if not x["excluded"])


def test_unreadable_record_is_excluded_and_counted_in_every_arm() -> None:
    rows, _ = _sweep(eval_record(readable=False))
    assert len(rows) == PER_PATIENT and all(x["excluded"] for x in rows)
    assert {x["exclusion_reason"] for x in rows} == {"record unreadable: InvalidTag"}


def test_empty_lexical_ranking_at_weight_one_is_excluded() -> None:
    r, gold = retriever()
    bm25, sap = r.channel_scores("zzz nothing matches")
    assert r.rank(bm25, sap, SETTINGS.config(1.0)) == []


def test_resume_drops_a_partial_block_and_trailing_line(tmp_path: Path) -> None:
    a, _ = _sweep(eval_record())
    b, _ = _sweep(eval_record())
    append_rows(tmp_path, a)
    append_rows(tmp_path, b[:5])  # interrupted mid-record
    with (tmp_path / "per_query_results.jsonl").open("a") as fh:
        fh.write('{"patient_id": "half')
    done = prepare_resume(tmp_path, PER_PATIENT)
    assert done == {a[0]["patient_id"]}
    assert len(list(iter_rows(tmp_path))) == PER_PATIENT


def test_two_chunks_with_identical_text_count_as_one_gold_passage() -> None:
    from app.retrieval.corpus import load_corpus, text_sha256  # noqa: PLC0415
    from app.retrieval.hybrid import HybridRetriever  # noqa: PLC0415
    from tests.ablation_fixtures import KeywordEncoder  # noqa: PLC0415
    from tests.retrieval_helpers import make_store, seed  # noqa: PLC0415

    s = make_store("dup")
    seed(s, 1, chunk_id="d1", text="blood culture before antibiotic")
    seed(s, 2, chunk_id="d2", text="blood culture before antibiotic", document_title="Guide 2")
    seed(s, 3, chunk_id="o1", text="other filler")
    r = HybridRetriever(load_corpus(s), KeywordEncoder())
    g = frozenset({text_sha256("blood culture before antibiotic")})
    gold = dict.fromkeys(
        ("assessment", "investigations", "severity_classification", "antibiotic_course"), g
    )
    rows = sweep_record(
        eval_record(), areas(), retriever=r, gold=gold, vocabulary=vocabulary(), settings=SETTINGS
    )
    inv = next(x for x in rows if x["area"] == "investigations" and x["bm25_weight"] == 1.0)
    assert inv["recall"] == [1.0, 1.0]  # one passage, found; not 2 of 2 chunks
