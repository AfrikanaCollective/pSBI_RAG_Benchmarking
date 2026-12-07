"""The evaluation-study sweep (ARCH-008; PRD-030..033a).

For every ablation record x area x Level 1 x Level 2, one query text; its
lexical and SapBERT scores are computed once and fused at every
`bm25_weight` (Level 3); metrics are computed at every K from one ranking.
24 configurations x K per query, never recomputed per K.

Ported from Hospital_RAG_Platform `app/eval/unified_ablation/runner.py:sweep_questions`,
rebuilt for this study: queries come from the ablation records themselves
(no stored question pool), gold is the attested area reference set, scoring
is `app.retrieval.hybrid.HybridRetriever` (the same core the reviewer study
uses), and failures are excluded but recorded (PRD-033a).

Rows are compact (DEVIATIONS.md #51): the top `max(K)` chunks are stored as
indices into the run's corpus order (`configuration.json["corpus"]`), the
metrics as lists aligned with `k_values`, and the query text only as its
sha256 (it carries record facts).
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from typing import Any, Literal

from app.eval.ablation.areas import QueryArea
from app.eval.ablation.metrics import first_relevant_rank, ranking_metrics
from app.eval.ablation.queries import LEVEL1, LEVEL2, QueryText, build_query_texts
from app.eval.ablation.records import EvalRecord
from app.records.concepts import ConceptVocabulary
from app.retrieval.hybrid import HybridRetriever
from app.retrieval.retrieval_config import RetrievalConfig


@dataclass(frozen=True)
class SweepSettings:
    k_values: tuple[int, ...]
    bm25_weights: tuple[float, ...]
    fusion: Literal["minmax", "rrf"]
    rrf_k: int
    lexical_scorer: Literal["okapi", "tfidf"]
    repeats: int
    enrichment_scope: Literal["area", "record"]

    def config(self, weight: float) -> RetrievalConfig:
        return RetrievalConfig(
            bm25_weight=weight,
            fusion=self.fusion,
            rrf_k=self.rrf_k,
            lexical_scorer=self.lexical_scorer,
            top_k=max(self.k_values),
        )


def _base(rec: EvalRecord, area: str, level1: str, level2: str, weight: float) -> dict[str, Any]:
    return {
        "query_id": f"{rec.patient_id}:{area}",
        "patient_id": str(rec.patient_id),
        "area": area,
        "is_negative": rec.is_negative,
        "level1": level1,
        "level2": level2,
        "bm25_weight": weight,
    }


def _excluded(rec: EvalRecord, area: str, s: SweepSettings, reason: str) -> Iterator[dict]:
    for level1 in LEVEL1:
        for level2 in LEVEL2:
            for w in s.bm25_weights:
                yield {
                    **_base(rec, area, level1, level2, w),
                    "excluded": True,
                    "exclusion_reason": reason,
                }


def sweep_record(
    rec: EvalRecord,
    areas: Iterable[QueryArea],
    *,
    retriever: HybridRetriever,
    gold: dict[str, frozenset[str]],
    vocabulary: ConceptVocabulary,
    settings: SweepSettings,
) -> list[dict]:
    """Every row for one record (all areas x arms x weights). `gold` is each
    area's set of passage text hashes: metrics count distinct passages, so
    two chunks with identical text count once (DEVIATIONS.md #59)."""
    rows: list[dict] = []
    index = {cid: i for i, cid in enumerate(retriever.corpus.chunk_ids)}
    hashes = retriever.corpus.text_hashes
    kmax = max(settings.k_values)
    for area in areas:
        if rec.record is None:
            rows.extend(_excluded(rec, area.name, settings, rec.error or "record unreadable"))
            continue
        try:
            texts: list[QueryText] = build_query_texts(
                rec.record,
                area,
                vocabulary,
                repeats=settings.repeats,
                enrichment_scope=settings.enrichment_scope,
            )
        except Exception as exc:  # excluded and counted, never patched up
            rows.extend(
                _excluded(rec, area.name, settings, f"query construction: {type(exc).__name__}")
            )
            continue
        vectors = retriever.encode_queries([q.text for q in texts])
        g = gold[area.name]
        for q, vec in zip(texts, vectors, strict=True):
            bm25, sapbert = retriever.channel_scores(
                q.text,
                lexical_scorer=settings.lexical_scorer,
                emphasis=q.emphasis,
                emphasis_weight=float(settings.repeats),
                dense_vector=vec,
            )
            meta = {
                "enrichment_fired": bool(q.enrichment_terms),
                "query_sha256": hashlib.sha256(q.text.encode("utf-8")).hexdigest(),
            }
            for w in settings.bm25_weights:
                row = {**_base(rec, area.name, q.level1, q.level2, w), **meta}
                ranking = [s.chunk_id for s in retriever.rank(bm25, sapbert, settings.config(w))]
                passages = [hashes[c] for c in ranking]
                if not ranking:
                    rows.append({**row, "excluded": True, "exclusion_reason": "empty ranking"})
                    continue
                rows.append(
                    {
                        **row,
                        "excluded": False,
                        "exclusion_reason": None,
                        "n_ranked": len(ranking),
                        "top": [index[c] for c in ranking[:kmax]],
                        "first_relevant_rank": first_relevant_rank(passages, g),
                        **ranking_metrics(passages, g, settings.k_values),
                    }
                )
    return rows


def backfill_metrics(
    rows: Iterable[dict], *, config: dict, k_values: tuple[int, ...]
) -> Iterator[dict]:
    """Add `capped_recall` / `ndcg` to rows of a run made before they existed
    (DEVIATIONS.md #63), recomputed from each row's stored top-max(K) chunk
    indices, the run's corpus order and gold passages in `configuration.json`.
    Exact: both metrics depend only on the top max(K) and the gold size."""
    hashes = [c["text_sha256"] for c in config["corpus"]]
    gold = {a: frozenset(g) for a, g in config["gold_passages"].items()}
    for r in rows:
        if not r["excluded"] and ("capped_recall" not in r or "ndcg" not in r):
            m = ranking_metrics([hashes[i] for i in r["top"]], gold[r["area"]], k_values)
            yield {**r, "capped_recall": m["capped_recall"], "ndcg": m["ndcg"]}
        else:
            yield r
