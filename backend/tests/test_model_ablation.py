"""Retained model ablation (PRD-035): RRF combine, per-arm rankings,
exclusions and summary. Fake encoders, in-memory corpus."""

from __future__ import annotations

from app.eval.model_ablation import ARMS, Channels, rrf_combine, score_record, summarize
from app.retrieval.lexical import LexicalIndex
from tests.ablation_fixtures import KeywordEncoder, areas, eval_record, retriever, vocabulary


def test_rrf_combine_rewards_agreement_and_breaks_ties_by_id() -> None:
    assert rrf_combine([["a", "b", "c"], ["a", "c", "b"]], rrf_k=60)[0] == "a"
    assert rrf_combine([["x", "y"], ["y", "x"]], rrf_k=60) == ["x", "y"]


def _channels() -> tuple[Channels, dict]:
    r, gold = retriever()
    enc = KeywordEncoder()
    m = Channels.matrix(enc.encode(r.corpus.texts))
    ch = Channels(
        corpus=r.corpus,
        lexical=LexicalIndex(r.corpus.term_counts),
        sapbert=(enc.encode, m),
        medcpt=(enc.encode, m),
        bge=(enc.encode, m),
        rrf_k=60,
    )
    return ch, gold


def test_every_arm_ranks_the_whole_corpus_and_rows_cover_stages_and_arms() -> None:
    ch, gold = _channels()
    ranks = ch.rank_batch(["blood culture antibiotic"], "blood culture", 1.0)[0]
    assert set(ranks) == set(ARMS)
    assert all(sorted(v) == sorted(ch.corpus.chunk_ids) for v in ranks.values())
    rows = score_record(
        eval_record(),
        areas(),
        channels=ch,
        gold=gold,
        vocabulary=vocabulary(),
        k_values=(2, 4),
        headline_k=2,
        repeats=1,
    )
    assert len(rows) == 4 * 2 * len(ARMS)
    s = summarize(rows, k_values=(2, 4), headline_k=2)
    assert len(s["strata"]["overall"]) == 2 * len(ARMS) and s["excluded_queries"] == 0


def test_unreadable_record_is_excluded_and_counted() -> None:
    ch, gold = _channels()
    rows = score_record(
        eval_record(readable=False),
        areas(),
        channels=ch,
        gold=gold,
        vocabulary=vocabulary(),
        k_values=(2,),
        headline_k=2,
        repeats=1,
    )
    assert len(rows) == 4 and all(r["excluded"] for r in rows)
    assert summarize(rows, k_values=(2,), headline_k=2)["excluded_queries"] == 4
