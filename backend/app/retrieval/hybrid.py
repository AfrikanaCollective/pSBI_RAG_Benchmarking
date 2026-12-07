"""Hybrid retrieval: BM25 + SapBERT over the retrievable corpus (ARCH-007;
PRD-030..034).

One retrieval core for both studies, so the configuration the evaluation
study selects is exactly what the reviewer study runs (DEVIATIONS.md #48):

1. score the query on both channels over every retrievable chunk
   (`app.retrieval.lexical`, `app.retrieval.dense`);
2. fuse (`app.retrieval.fusion`; `bm25_weight` 1.0 / 0.0 remove a channel);
3. optionally rerank the first `candidate_k` with the cross-encoder;
4. select (`fused`: first `top_k`; `per_guideline`: capped per guideline,
   manifest priority order), optional `min_score` floor;
5. confidence verdict and conflict flags;
6. return items + a snapshot; one `retrieval` audit event when a session
   is given.

Ported from Hospital_RAG_Platform `app/retrieval/hybrid.py`
(`select_per_guideline`, `_rerank_passage`, `_to_retrieval_item`, snapshot,
audit) with the scoring of `app/eval/unified_ablation/runner.py`. Not ported:
the BGE dense + Qdrant server-side RRF search and the abbreviation expansion
(query construction is the evaluation study's Level 1 / Level 2,
`app/eval/ablation`, Phase 4).

The query text never reaches the audit log, only its hash.
"""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING

import numpy as np

from app.audit.log import write_event
from app.config import get_settings
from app.retrieval.confidence import assess
from app.retrieval.conflict import detect_conflicts
from app.retrieval.corpus import Corpus, load_corpus
from app.retrieval.dense import Encoder, cosine_scores, get_sapbert_encoder, l2_normalize_rows
from app.retrieval.fusion import fuse
from app.retrieval.lexical import LexicalIndex, lexical_query_vector
from app.retrieval.priority import load_priorities
from app.retrieval.rerank import rerank
from app.retrieval.retrieval_config import RetrievalConfig
from app.retrieval.types import RetrievalItem

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from app.retrieval.vectorstore import QdrantVectorStore


@dataclass(frozen=True)
class Scored:
    """One chunk's scores for one query (raw channel scores; `None` = the
    channel did not match it)."""

    chunk_id: str
    fused: float
    bm25: float | None
    sapbert: float | None
    rerank: float | None = None

    @property
    def selection_score(self) -> float:
        return self.rerank if self.rerank is not None else self.fused


def _rerank_passage(payload: dict) -> str:
    """Heading path then text: the same leading text the sparse index
    embeds, so a heading-dependent chunk (a flowchart) says what it is about
    (predecessor HRP#250)."""
    path = payload.get("section_path")
    return f"{path}\n\n{payload['text']}" if path else payload["text"]


def _to_item(payload: dict, score: float) -> RetrievalItem:
    return RetrievalItem(
        chunk_id=payload["chunk_id"],
        score=score,
        section_path=payload.get("section_path"),
        section_number=payload.get("section_number"),
        page_start=payload["page_start"],
        page_end=payload["page_end"],
        char_start=payload["char_start"],
        char_end=payload["char_end"],
        document_id=payload["document_id"],
        document_title=payload["document_title"],
        document_version_id=payload["document_version_id"],
        version_label=payload["version_label"],
        effective_date=payload.get("effective_date"),
        version_status=payload.get("status", "active"),
        chunk_type=payload.get("chunk_type", "prose"),
        text=payload["text"],
        heading=payload.get("heading"),
        # top-level review_status is the source of truth (predecessor HRP#267)
        meta={**(payload.get("meta") or {}), "review_status": payload.get("review_status")},
    )


def select_per_guideline(
    groups: list[list[tuple[dict, float]]],
    *,
    cap: int,
    min_score: float | None,
    max_parts_per_table: int | None = None,
) -> list[tuple[dict, float]]:
    """Within each group (already in priority order) the best `cap` chunks
    per document scoring at least `min_score`, best first. A guideline with
    nothing relevant contributes nothing (no backfill). At most
    `max_parts_per_table` parts of one split table (same
    `meta.split_group_id`). Ported unchanged apart from the optional floor."""
    out: list[tuple[dict, float]] = []
    for group in groups:
        taken: dict[str, int] = {}
        parts: dict[str, int] = {}
        for cand, score in sorted(group, key=lambda cs: cs[1], reverse=True):
            doc = str(cand.get("document_id"))
            split = (cand.get("meta") or {}).get("split_group_id")
            if (min_score is not None and score < min_score) or taken.get(doc, 0) >= cap:
                continue
            if split and max_parts_per_table is not None:
                if parts.get(split, 0) >= max_parts_per_table:
                    continue
                parts[split] = parts.get(split, 0) + 1
            taken[doc] = taken.get(doc, 0) + 1
            out.append((cand, score))
    return out


class HybridRetriever:
    """Holds the corpus, its SapBERT matrix and lexical indexes; build once
    per run and reuse for every query."""

    def __init__(self, corpus: Corpus, encoder: Encoder) -> None:
        self.corpus = corpus
        self.encoder = encoder
        rows = encoder.encode(corpus.texts) if corpus.chunk_ids else []
        self._matrix = (
            l2_normalize_rows(np.asarray(rows, dtype=np.float64))
            if rows
            else np.zeros((0, 1), dtype=np.float64)
        )
        self._lexical: dict[str, LexicalIndex] = {}

    @classmethod
    def from_store(
        cls, store: QdrantVectorStore, encoder: Encoder | None = None
    ) -> HybridRetriever:
        return cls(load_corpus(store), encoder or get_sapbert_encoder())

    def lexical(self, scorer: str) -> LexicalIndex:
        if scorer not in self._lexical:
            self._lexical[scorer] = LexicalIndex(self.corpus.term_counts, scorer=scorer)  # type: ignore[arg-type]
        return self._lexical[scorer]

    # ── scoring ──
    def channel_scores(
        self,
        query: str,
        *,
        lexical_scorer: str = "okapi",
        emphasis: str | None = None,
        emphasis_weight: float = 1.0,
        dense_vector: list[float] | None = None,
    ) -> tuple[dict[str, float], dict[str, float]]:
        """Raw `(bm25, sapbert)` scores. Computed once per query text and
        reused across every fusion weight by the evaluation study, which
        passes `dense_vector` from a batched `encode_queries` call."""
        if not self.corpus.chunk_ids:
            return {}, {}
        qvec = lexical_query_vector(query, emphasis=emphasis, weight=emphasis_weight)
        bm25 = self.lexical(lexical_scorer).scores(query, query_vector=qvec)
        vec = dense_vector if dense_vector is not None else self.encoder.encode([query])[0]
        sapbert = cosine_scores(vec, self._matrix, self.corpus.chunk_ids)
        return bm25, sapbert

    def encode_queries(self, texts: list[str]) -> list[list[float]]:
        return self.encoder.encode(texts) if texts else []

    def rank(
        self, bm25: dict[str, float], sapbert: dict[str, float], config: RetrievalConfig
    ) -> list[Scored]:
        """The full fused ranking for one config, best first."""
        fused = fuse(
            bm25,
            sapbert,
            bm25_weight=config.bm25_weight,
            fusion=config.fusion,
            rrf_k=config.rrf_k,
            tiebreak=self.corpus.text_hashes.__getitem__,
        )
        return [Scored(cid, s, bm25.get(cid), sapbert.get(cid)) for cid, s in fused]

    # ── full pipeline ──
    def retrieve(  # noqa: PLR0913
        self,
        query: str,
        config: RetrievalConfig,
        *,
        emphasis: str | None = None,
        emphasis_weight: float = 1.0,
        session: Session | None = None,
        patient_id: uuid.UUID | None = None,
        actor_id: uuid.UUID | None = None,
        actor_role: str | None = None,
        purpose: str | None = None,
    ) -> tuple[list[RetrievalItem], dict]:
        settings = get_settings()
        bm25, sapbert = self.channel_scores(
            query,
            lexical_scorer=config.lexical_scorer,
            emphasis=emphasis,
            emphasis_weight=emphasis_weight,
        )
        ranking = self.rank(bm25, sapbert, config)
        payload = self.corpus.by_id

        if config.selection == "per_guideline":
            groups = self._per_guideline_groups(ranking, payload, config)
        else:
            groups = [
                ranking[: max(config.candidate_k, config.top_k) if config.rerank else config.top_k]
            ]
        if config.rerank:
            groups = self._reranked(query, groups, payload)

        if config.selection == "per_guideline":
            picked = select_per_guideline(
                [[(payload[s.chunk_id], s.selection_score) for s in g] for g in groups],
                cap=config.per_guideline_cap,
                min_score=config.min_score,
                max_parts_per_table=config.max_parts_per_table,
            )
            by_id = {s.chunk_id: s for g in groups for s in g}
            top = [by_id[p["chunk_id"]] for p, _ in picked]
        else:
            ordered = (
                sorted(groups[0], key=lambda s: -s.selection_score) if config.rerank else groups[0]
            )
            top = [
                s
                for s in ordered
                if config.min_score is None or s.selection_score >= config.min_score
            ][: config.top_k]

        items = [_to_item(payload[s.chunk_id], s.selection_score) for s in top]
        query_hash = hashlib.sha256(query.encode("utf-8")).hexdigest()
        conflicts = detect_conflicts(items)
        relevance = sorted((s.selection_score for g in groups for s in g), reverse=True)
        confidence = assess(relevance[: config.top_k], min_score=config.min_score)
        snapshot = {
            "query": query,
            "query_sha256": query_hash,
            "config": config.model_dump(),
            "corpus_fingerprint": self.corpus.fingerprint,
            "corpus_size": len(self.corpus.chunk_ids),
            "models": {
                "sapbert": self.encoder.model_id,
                "sapbert_backend": self.encoder.backend,
                "reranker": settings.reranker_model_id if config.rerank else None,
                "reranker_backend": settings.reranker_backend if config.rerank else None,
            },
            "items": [dict(i) for i in items],
            "scores": [
                {
                    "chunk_id": s.chunk_id,
                    "text_sha256": self.corpus.text_hashes[s.chunk_id],
                    "fused": s.fused,
                    "bm25": s.bm25,
                    "sapbert": s.sapbert,
                    "rerank": s.rerank,
                }
                for s in top
            ],
            "confidence": confidence.as_dict(),
            "conflicts": conflicts,
        }
        if session is not None:
            write_event(
                session,
                action="retrieval",
                actor_id=actor_id,
                actor_role=actor_role,
                purpose=purpose,
                subject_type="query",
                patient_id=patient_id,
                text_hash=query_hash,
                model_id=self.encoder.model_id,
                outcome="low_confidence" if confidence.low_confidence else "ok",
                detail={
                    "config": snapshot["config"],
                    "corpus_fingerprint": self.corpus.fingerprint,
                    "chunk_ids": [i["chunk_id"] for i in items],
                    "conflicts": len(conflicts),
                },
            )
        return items, snapshot

    def _per_guideline_groups(
        self, ranking: list[Scored], payload: dict[str, dict], config: RetrievalConfig
    ) -> list[list[Scored]]:
        """One candidate list per listed guideline in priority order, then one
        for every unlisted guideline; each its best `per_guideline_candidates`
        by fused score. Falls back to one group when no priority is listed."""
        titles = [t for _, t in load_priorities(get_settings().sample_guidelines_dir)]
        n = config.per_guideline_candidates
        if not titles:
            return [ranking[:n]]
        groups = [
            [s for s in ranking if payload[s.chunk_id]["document_title"] == t][:n] for t in titles
        ]
        groups.append(
            [s for s in ranking if payload[s.chunk_id]["document_title"] not in titles][:n]
        )
        return groups

    def _reranked(
        self, query: str, groups: list[list[Scored]], payload: dict[str, dict]
    ) -> list[list[Scored]]:
        """One cross-encoder call over every candidate, split back into groups."""
        flat = [s for g in groups for s in g]
        scores = rerank(query, [_rerank_passage(payload[s.chunk_id]) for s in flat])
        out: list[list[Scored]] = []
        i = 0
        for g in groups:
            out.append(
                [
                    Scored(s.chunk_id, s.fused, s.bm25, s.sapbert, float(r))
                    for s, r in zip(g, scores[i : i + len(g)], strict=True)
                ]
            )
            i += len(g)
        return out
