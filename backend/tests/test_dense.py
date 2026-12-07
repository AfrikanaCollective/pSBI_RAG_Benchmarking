"""Dense channel (ARCH-007): cosine scores and the SapBERT encoder switch."""

from __future__ import annotations

import numpy as np
import pytest

from app.config import get_settings
from app.retrieval.dense import Encoder, cosine_scores, get_sapbert_encoder, l2_normalize_rows


def test_cosine_scores_rank_by_similarity_and_cover_every_chunk() -> None:
    m = l2_normalize_rows(np.array([[1.0, 0.0], [0.0, 1.0], [1.0, 1.0]]))
    s = cosine_scores([1.0, 0.1], m, ["a", "b", "c"])
    assert set(s) == {"a", "b", "c"} and s["a"] > s["c"] > s["b"]


def test_zero_query_vector_does_not_crash() -> None:
    m = l2_normalize_rows(np.array([[1.0, 0.0]]))
    assert cosine_scores([0.0, 0.0], m, ["a"]) == {"a": 0.0}


def test_stub_encoder_is_deterministic_and_unit_norm() -> None:
    e = Encoder("x", backend="stub")
    a, b = e.encode(["same text", "same text"])
    assert a == b and np.linalg.norm(a) == pytest.approx(1.0)


def test_local_backend_needs_a_model_id(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SAPBERT_BACKEND", "local")
    monkeypatch.setenv("SAPBERT_MODEL_ID", "<set-me>")
    get_settings.cache_clear()
    try:
        with pytest.raises(RuntimeError, match="SAPBERT_MODEL_ID"):
            get_sapbert_encoder()
    finally:
        get_settings.cache_clear()
