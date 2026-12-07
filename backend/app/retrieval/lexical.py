"""Lexical channel: Okapi BM25 (default) or TF x IDF, in memory (ARCH-007).

Ported from Hospital_RAG_Platform `app/eval/unified_ablation/blend.py`
(`OkapiBM25`, `lexical_query_vector`). Both scorers read the term counts
indexed in Qdrant (`app.retrieval.sparse.doc_sparse_vector`), so
tokenisation is identical to ingestion. Statistics come from the
retrievable corpus only.

IDF is `ln((N - n + 0.5) / (n + 0.5) + 1)` (the form Qdrant's
`Modifier.IDF` uses). `tfidf` is `sum(w * tf * idf)` with no length
normalisation, the predecessor's Qdrant sparse search computed in code over
the retrievable chunks instead of the whole collection (DEVIATIONS.md #47).
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Literal

from app.retrieval.sparse import query_sparse_vector

LexicalScorer = Literal["okapi", "tfidf"]

# The textbook defaults (Robertson & Zaragoza 2009), not tuned on this corpus.
OKAPI_K1 = 1.2
OKAPI_B = 0.75


def lexical_query_vector(
    question_text: str, *, emphasis: str | None = None, weight: float = 1.0
) -> dict:
    """Each distinct query term once, with every term that also occurs in
    `emphasis` (the area question) weighted `weight`. With `emphasis=None` or
    `weight=1.0` this is exactly `query_sparse_vector`."""
    q = query_sparse_vector(question_text)
    if emphasis is None or weight == 1.0:
        return q
    emphasised = set(query_sparse_vector(emphasis)["indices"])
    return {
        "indices": q["indices"],
        "values": [
            weight if i in emphasised else v for i, v in zip(q["indices"], q["values"], strict=True)
        ],
    }


class LexicalIndex:
    def __init__(
        self,
        term_counts: Mapping[str, Mapping[int, float]],
        *,
        scorer: LexicalScorer = "okapi",
        k1: float = OKAPI_K1,
        b: float = OKAPI_B,
    ) -> None:
        if scorer not in ("okapi", "tfidf"):
            raise ValueError(f"unknown lexical scorer {scorer!r}")
        self.scorer = scorer
        self._tf = {cid: dict(tc) for cid, tc in term_counts.items()}
        self._len = {cid: sum(tc.values()) for cid, tc in self._tf.items()}
        n_docs = len(self._tf)
        self._avg_len = (sum(self._len.values()) / n_docs) if n_docs else 0.0
        df: dict[int, int] = {}
        for tc in self._tf.values():
            for term in tc:
                df[term] = df.get(term, 0) + 1
        self._idf = {t: math.log((n_docs - n + 0.5) / (n + 0.5) + 1) for t, n in df.items()}
        self.k1 = k1
        self.b = b

    def scores(self, question_text: str, *, query_vector: dict | None = None) -> dict[str, float]:
        """Score per chunk sharing at least one query term; chunks with no
        shared term are absent (they are not matched by this channel)."""
        q = query_vector or query_sparse_vector(question_text)
        terms = [(t, w) for t, w in zip(q["indices"], q["values"], strict=True) if t in self._idf]
        out: dict[str, float] = {}
        for cid, tc in self._tf.items():
            score = 0.0
            if self.scorer == "okapi":
                norm = self.k1 * (1 - self.b + self.b * self._len[cid] / self._avg_len)
                for t, w in terms:
                    f = tc.get(t)
                    if f:
                        score += w * self._idf[t] * f * (self.k1 + 1) / (f + norm)
            else:
                for t, w in terms:
                    f = tc.get(t)
                    if f:
                        score += w * f * self._idf[t]
            if score:
                out[cid] = score
        return out
