"""Cross-encoder reranking (ARCH-007).

Ported from Hospital_RAG_Platform `app/retrieval/rerank.py`. Optional: used
only when the retrieval config sets `rerank: true`. `RERANKER_BACKEND` =
local | stub; model id from config. `local` loads
`sentence_transformers.CrossEncoder` once behind an `lru_cache`; the loader
is injectable (`_LOCAL_MODEL_LOADER`) for offline tests.
"""

from __future__ import annotations

from collections.abc import Iterable
from functools import lru_cache
from typing import Protocol

from app.config import get_settings
from app.llm.stub import stub_rerank
from app.llm.usage import timed_local


class _ScoresPairs(Protocol):
    def predict(self, pairs: list[tuple[str, str]], *, batch_size: int) -> Iterable[float]: ...


def _resolve_device(configured: str) -> str:
    if configured != "auto":
        return configured
    try:
        import torch  # noqa: PLC0415 - lazy: torch is a multi-GB optional extra

        return "cuda" if torch.cuda.is_available() else "cpu"
    except ImportError:  # pragma: no cover - torch not installed (stub-only env)
        return "cpu"


def _load_local_model(model_id: str, *, device: str, max_length: int) -> _ScoresPairs:
    # noqa justification: sentence-transformers/torch are a multi-GB optional
    # extra (local-models); importing lazily keeps RERANKER_BACKEND=stub
    # environments from needing them at all.
    from sentence_transformers import CrossEncoder  # noqa: PLC0415

    return CrossEncoder(model_id, max_length=max_length, device=device)


# Indirection point for tests: replace with a fake scorer to avoid a real
# network download / model load.
_LOCAL_MODEL_LOADER = _load_local_model


@lru_cache
def _get_local_model(model_id: str, device: str, max_length: int) -> _ScoresPairs:
    return _LOCAL_MODEL_LOADER(model_id, device=device, max_length=max_length)


def rerank(query: str, passages: list[str]) -> list[float]:
    settings = get_settings()
    backend = settings.reranker_backend
    if backend == "stub":
        return stub_rerank(query, passages)
    if backend == "local":
        if not passages:
            return []
        device = _resolve_device(settings.reranker_device)
        model = _get_local_model(settings.reranker_model_id, device, settings.reranker_max_length)
        pairs = [(query, p) for p in passages]
        with timed_local("rerank", items=len(pairs)):
            scores = model.predict(pairs, batch_size=settings.reranker_batch_size)
        return [float(s) for s in scores]
    raise ValueError(f"unknown RERANKER_BACKEND {backend!r}")
