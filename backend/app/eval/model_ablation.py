"""Retained model ablation: which dense encoder, fused with BM25, finds the
gold passages (ARCH-008 "retained studies"; PRD-035).

Ported from Hospital_RAG_Platform `app/eval/model_ablation/ablation.py`,
re-based on this study's queries and gold (DEVIATIONS.md #53): the
predecessor ranked its stored calibration questions against cited-chunk
gold; here every ablation record x area query (Level 1 `all_assessed`) is
ranked against the attested area reference sets.

Arms, each a full-corpus ranking combined with reciprocal-rank fusion
(Cormack et al. 2009, `rrf_k`), as the predecessor did:

- `sapbert_bm25`, `medcpt_bm25`, `sapbert_medcpt_bm25` (unchanged);
- `bge_bm25`: the production BGE vectors already in Qdrant with the query
  embedded by `EMBEDDING_*`; replaces the predecessor's `rrf_production`
  reference (Qdrant server-side RRF over BGE + TF x IDF), which this
  project's retrieval no longer uses.

BM25 is Okapi over the retrievable corpus (`app.retrieval.lexical`); chunks
it does not match follow in text-hash order. Each arm is run on the raw
query (`single_stage`) and on the vocabulary-enriched one (`multi_stage`,
the predecessor's panel B). Metrics: Recall@K over the K grid, MRR@headline-K
with a bootstrap CI, overall and per area.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass

import numpy as np

from app.eval.ablation.areas import QueryArea
from app.eval.ablation.bootstrap import DEFAULT_BOOTSTRAP_SEED, bootstrap_ci
from app.eval.ablation.metrics import recall_at_k, reciprocal_rank_at_k
from app.eval.ablation.queries import build_query_texts
from app.eval.ablation.records import EvalRecord
from app.records.concepts import ConceptVocabulary
from app.retrieval.corpus import Corpus
from app.retrieval.dense import l2_normalize_rows
from app.retrieval.lexical import LexicalIndex, lexical_query_vector

ARMS = ("sapbert_bm25", "medcpt_bm25", "sapbert_medcpt_bm25", "bge_bm25")
STAGES = ("single_stage", "multi_stage")

EncodeFn = Callable[[list[str]], list[list[float]]]


def rrf_combine(rankings: list[list[str]], *, rrf_k: int) -> list[str]:
    """score(d) = sum_r 1 / (rrf_k + rank_r(d)), 1-based rank; ties by id.
    Ported unchanged (the predecessor's `rank + 1` with a 0-based rank)."""
    scores: dict[str, float] = {}
    for ranking in rankings:
        for rank, cid in enumerate(ranking, start=1):
            scores[cid] = scores.get(cid, 0.0) + 1.0 / (rrf_k + rank)
    return sorted(scores, key=lambda c: (-scores[c], c))


@dataclass
class Channels:
    """Per-run corpus matrices and the query-side encoders."""

    corpus: Corpus
    lexical: LexicalIndex
    sapbert: tuple[EncodeFn, np.ndarray]
    medcpt: tuple[EncodeFn, np.ndarray]
    bge: tuple[EncodeFn, np.ndarray]
    rrf_k: int

    @staticmethod
    def matrix(vectors: list[list[float]]) -> np.ndarray:
        return l2_normalize_rows(np.asarray(vectors, dtype=np.float64))

    def _cosine_rank(self, qvec: list[float], m: np.ndarray) -> list[str]:
        q = np.asarray(qvec, dtype=np.float64)
        if (n := np.linalg.norm(q)) > 0:
            q = q / n
        order = np.argsort(-(m @ q), kind="stable")  # corpus is text-hash ordered
        return [self.corpus.chunk_ids[i] for i in order]

    def _bm25_rank(self, text: str, emphasis: str, weight: float) -> list[str]:
        s = self.lexical.scores(
            text, query_vector=lexical_query_vector(text, emphasis=emphasis, weight=weight)
        )
        ranked = sorted(s, key=lambda c: (-s[c], self.corpus.text_hashes[c]))
        seen = set(ranked)
        return ranked + [c for c in self.corpus.chunk_ids if c not in seen]

    def rank_batch(
        self, texts: list[str], emphasis: str, weight: float
    ) -> list[dict[str, list[str]]]:
        sap = self.sapbert[0](texts)
        med = self.medcpt[0](texts)
        bge = self.bge[0](texts)
        out = []
        for i, t in enumerate(texts):
            b = self._bm25_rank(t, emphasis, weight)
            rs = self._cosine_rank(sap[i], self.sapbert[1])
            rm = self._cosine_rank(med[i], self.medcpt[1])
            rb = self._cosine_rank(bge[i], self.bge[1])
            out.append(
                {
                    "sapbert_bm25": rrf_combine([rs, b], rrf_k=self.rrf_k),
                    "medcpt_bm25": rrf_combine([rm, b], rrf_k=self.rrf_k),
                    "sapbert_medcpt_bm25": rrf_combine([rs, rm, b], rrf_k=self.rrf_k),
                    "bge_bm25": rrf_combine([rb, b], rrf_k=self.rrf_k),
                }
            )
        return out


def score_record(
    rec: EvalRecord,
    areas: Iterable[QueryArea],
    *,
    channels: Channels,
    gold: dict[str, frozenset[str]],
    vocabulary: ConceptVocabulary,
    k_values: tuple[int, ...],
    headline_k: int,
    repeats: int,
) -> list[dict]:
    """One row per area x stage x arm: Recall@K list and MRR@headline-K.
    An unreadable record or a failed query is excluded and counted."""
    rows: list[dict] = []
    for area in areas:
        base = {
            "query_id": f"{rec.patient_id}:{area.name}",
            "area": area.name,
            "is_negative": rec.is_negative,
        }
        if rec.record is None:
            rows.append({**base, "excluded": True, "exclusion_reason": rec.error})
            continue
        try:
            texts = {
                q.level2: q
                for q in build_query_texts(rec.record, area, vocabulary, repeats=repeats)
                if q.level1 == "all_assessed"
            }
        except Exception as exc:  # excluded and counted
            rows.append(
                {
                    **base,
                    "excluded": True,
                    "exclusion_reason": f"query construction: {type(exc).__name__}",
                }
            )
            continue
        raw, enr = texts["raw"], texts["enriched"]
        ranks = channels.rank_batch([raw.text, enr.text], raw.emphasis, float(repeats))
        g = gold[area.name]  # passage text hashes (DEVIATIONS.md #59)
        h = channels.corpus.text_hashes
        ranks = [{arm: [h[c] for c in r] for arm, r in d.items()} for d in ranks]
        for stage, r, fired in (
            ("single_stage", ranks[0], False),
            ("multi_stage", ranks[1], bool(enr.enrichment_terms)),
        ):
            for arm in ARMS:
                rows.append(
                    {
                        **base,
                        "excluded": False,
                        "stage": stage,
                        "arm": arm,
                        "enrichment_fired": fired,
                        "recall": [recall_at_k(r[arm], g, k) for k in k_values],
                        "mrr": reciprocal_rank_at_k(r[arm], g, headline_k),
                    }
                )
    return rows


def summarize(
    rows: list[dict],
    *,
    k_values: tuple[int, ...],
    headline_k: int,
    seed: int = DEFAULT_BOOTSTRAP_SEED,
) -> dict:
    rng = np.random.default_rng(seed)
    ok = [r for r in rows if not r["excluded"]]
    out: dict = {
        "headline_k": headline_k,
        "k_values": list(k_values),
        "n_queries": len({r["query_id"] for r in rows}),
        "excluded_queries": len({r["query_id"] for r in rows if r["excluded"]}),
        "exclusion_reasons": sorted({str(r["exclusion_reason"]) for r in rows if r["excluded"]}),
        "enrichment_fired_rate": float(
            np.mean([r["enrichment_fired"] for r in ok if r["stage"] == "multi_stage"])
        )
        if ok
        else 0.0,
        "strata": {},
    }
    for stratum in ["overall", *sorted({r["area"] for r in ok})]:
        sel = ok if stratum == "overall" else [r for r in ok if r["area"] == stratum]
        block = []
        for stage in STAGES:
            for arm in ARMS:
                cell = [r for r in sel if r["stage"] == stage and r["arm"] == arm]
                if not cell:
                    continue
                mrr = [r["mrr"] for r in cell]
                lo, hi = bootstrap_ci(mrr, rng=rng)
                rec = np.asarray([r["recall"] for r in cell])
                block.append(
                    {
                        "stage": stage,
                        "arm": arm,
                        "n": len(cell),
                        "recall_at_k": dict(
                            zip(map(str, k_values), rec.mean(axis=0).tolist(), strict=True)
                        ),
                        "mrr": float(np.mean(mrr)),
                        "mrr_ci_low": lo,
                        "mrr_ci_high": hi,
                    }
                )
        out["strata"][stratum] = block
    return out
