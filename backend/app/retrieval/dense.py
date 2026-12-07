"""Dense channel: SapBERT [CLS] embeddings and cosine scores (ARCH-007).

Ported from Hospital_RAG_Platform `app/eval/model_ablation/encoders.py`
(`Encoder`, `get_sapbert_encoder`) and `app/eval/unified_ablation/blend.py`
(`cosine_raw_scores`). [CLS] pooling, L2-normalised, `max_length=512`, as
the predecessor's evaluation did; the pooling was not re-checked against the
model card there either (`SAPBERT_MODEL_VERIFIED`).

`ENCODER_DEVICE` (auto | cpu | cuda) places the model; `auto` uses CUDA when
available. `SAPBERT_BACKEND=stub` gives deterministic fake vectors (offline tests);
`local` loads the checkpoint named by `SAPBERT_MODEL_ID`.
"""

from __future__ import annotations

import hashlib
from typing import Any

import numpy as np

from app.config import get_settings, is_placeholder
from app.logging import get_logger

logger = get_logger(__name__)

_STUB_DIM = 32


def _stub_vector(text: str) -> list[float]:
    seed = int(hashlib.sha256(text.encode("utf-8")).hexdigest()[:8], 16)
    v = np.random.default_rng(seed).normal(size=_STUB_DIM)
    return (v / np.linalg.norm(v)).tolist()


class Encoder:
    """One embedding checkpoint, loaded lazily once."""

    def __init__(self, model_id: str, *, backend: str, device: str = "auto") -> None:
        self.model_id = model_id
        self.backend = backend
        self.device = device
        self._model: Any = None
        self._tokenizer: Any = None

    def _ensure_loaded(self) -> None:
        if self._model is not None:
            return
        import torch  # noqa: PLC0415 - optional extra
        from transformers import AutoModel, AutoTokenizer  # noqa: PLC0415 - optional extra

        if self.device == "auto":
            self.device = "cuda" if torch.cuda.is_available() else "cpu"
        self._tokenizer = AutoTokenizer.from_pretrained(self.model_id)
        self._model = AutoModel.from_pretrained(self.model_id).to(self.device)
        self._model.eval()

    def encode(self, texts: list[str], *, batch_size: int = 16) -> list[list[float]]:
        if self.backend == "stub":
            return [_stub_vector(t) for t in texts]
        if self.backend != "local":
            raise ValueError(f"unknown SAPBERT_BACKEND {self.backend!r}")
        import torch  # noqa: PLC0415 - optional extra

        self._ensure_loaded()
        vectors: list[list[float]] = []
        with torch.no_grad():
            for start in range(0, len(texts), batch_size):
                inputs = self._tokenizer(
                    texts[start : start + batch_size],
                    padding=True,
                    truncation=True,
                    max_length=512,  # BERT position limit; must be explicit
                    return_tensors="pt",
                ).to(self.device)
                cls = self._model(**inputs).last_hidden_state[:, 0, :]
                vectors.extend(torch.nn.functional.normalize(cls, p=2, dim=1).tolist())
        return vectors


def get_sapbert_encoder() -> Encoder:
    s = get_settings()
    if s.sapbert_backend == "local" and is_placeholder(s.sapbert_model_id):
        raise RuntimeError("SAPBERT_BACKEND=local needs SAPBERT_MODEL_ID (PRD-062)")
    if s.sapbert_backend == "local" and not s.sapbert_model_verified:
        logger.warning(
            "SAPBERT_MODEL_ID=%r is set but SAPBERT_MODEL_VERIFIED=false", s.sapbert_model_id
        )
    return Encoder(s.sapbert_model_id, backend=s.sapbert_backend, device=s.encoder_device)


def l2_normalize_rows(matrix: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return matrix / norms


def cosine_scores(
    query_vec: list[float], chunk_matrix: np.ndarray, chunk_ids: list[str]
) -> dict[str, float]:
    """Cosine similarity of the query to every chunk (rows L2-normalised)."""
    q = np.asarray(query_vec, dtype=np.float64)
    q_norm = np.linalg.norm(q)
    if q_norm > 0:
        q = q / q_norm
    return dict(zip(chunk_ids, (chunk_matrix @ q).tolist(), strict=True))
