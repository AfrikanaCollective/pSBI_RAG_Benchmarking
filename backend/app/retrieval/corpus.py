"""The retrievable guideline corpus, held in memory (ARCH-007).

Both studies rank the whole retrievable corpus brute force, the way the
predecessor's evaluation did (Hospital_RAG_Platform
`app/eval/model_ablation/ablation.py:fetch_corpus`, `CORPUS_FILTER`): the
corpus is small (297 chunks), SapBERT vectors are not stored in Qdrant, and
Okapi BM25 needs corpus statistics over exactly the retrievable chunks.

Retrievable = active document version and not held / excluded by review
(PRD-012). Every lexical and dense score is computed over this set only.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

from app.ingestion.review import NOT_RETRIEVABLE
from app.retrieval.vectorstore import QdrantVectorStore

CORPUS_FILTER: dict = {"status": "active", "exclude_review_status": list(NOT_RETRIEVABLE)}


def text_sha256(text: str) -> str:
    """The chunk identity the gold set uses (DEVIATIONS.md #37)."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Corpus:
    """Retrievable chunks in a fixed order. `payloads[i]` is the Qdrant
    payload of `chunk_ids[i]`; `term_counts` are the indexed sparse term
    counts (the same tokens BM25 scores)."""

    chunk_ids: list[str]
    payloads: list[dict]
    term_counts: dict[str, dict[int, float]]
    text_hashes: dict[str, str] = field(init=False)
    by_id: dict[str, dict] = field(init=False)
    fingerprint: str = field(init=False)

    def __post_init__(self) -> None:
        hashes = {
            cid: text_sha256(p.get("text", ""))
            for cid, p in zip(self.chunk_ids, self.payloads, strict=True)
        }
        object.__setattr__(self, "text_hashes", hashes)
        object.__setattr__(self, "by_id", dict(zip(self.chunk_ids, self.payloads, strict=True)))
        digest = hashlib.sha256("\n".join(sorted(hashes.values())).encode("ascii")).hexdigest()
        object.__setattr__(self, "fingerprint", digest)

    @property
    def texts(self) -> list[str]:
        return [p.get("text", "") for p in self.payloads]

    def payload(self, chunk_id: str) -> dict:
        return self.by_id[chunk_id]


def load_corpus(store: QdrantVectorStore) -> Corpus:
    """Every retrievable chunk with its payload and indexed term counts,
    sorted by text hash so the order never depends on chunk UUIDs."""
    points = store.scroll_all(flt=CORPUS_FILTER)
    counts = store.sparse_vectors(flt=CORPUS_FILTER)
    points.sort(key=lambda p: (text_sha256(p.get("text", "")), p["chunk_id"]))
    return Corpus(
        chunk_ids=[p["chunk_id"] for p in points],
        payloads=points,
        term_counts={p["chunk_id"]: counts.get(p["chunk_id"], {}) for p in points},
    )
