"""In-memory Qdrant corpus helpers for retrieval tests (no network).
Fixture text is deliberately non-clinical or generic."""

from __future__ import annotations

from app.retrieval.sparse import doc_sparse_vector
from app.retrieval.vectorstore import QdrantVectorStore

DIM = 4


def make_store(name: str = "retrieval_test") -> QdrantVectorStore:
    s = QdrantVectorStore(url=":memory:", api_key="", collection=name)
    s.ensure_collection(dense_dim=DIM)
    return s


def seed(store: QdrantVectorStore, point_id: int, *, chunk_id: str, text: str, **payload) -> None:
    """One chunk; the BGE vector is unused by the BM25 + SapBERT core."""
    store.upsert_chunks(
        [
            {
                "id": point_id,
                "dense": [1.0, 0.0, 0.0, 0.0],
                "sparse": doc_sparse_vector(text),
                "payload": {
                    "chunk_id": chunk_id,
                    "text": text,
                    "section_path": None,
                    "section_number": None,
                    "page_start": 1,
                    "page_end": 1,
                    "char_start": 0,
                    "char_end": len(text),
                    "document_id": "doc-1",
                    "document_title": "Guide 1",
                    "document_version_id": "v1",
                    "version_label": "1",
                    "effective_date": None,
                    "status": "active",
                    "review_status": None,
                    "chunk_type": "prose",
                    **payload,
                },
            }
        ]
    )


def counts(text: str) -> dict[int, float]:
    v = doc_sparse_vector(text)
    return dict(zip(v["indices"], v["values"], strict=True))
