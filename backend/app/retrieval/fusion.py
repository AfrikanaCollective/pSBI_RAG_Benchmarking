"""BM25 / SapBERT fusion (ARCH-007; PRD-030).

Ported from Hospital_RAG_Platform `app/eval/retrieval_tuning/offline_fusion.py`
(`min_max_normalize`, `weighted_rank`) and
`app/eval/unified_ablation/blend.py` (`blend_bm25_dense`,
`blend_bm25_dense_rrf`), returning scores as well as the order.

- `minmax`: each channel min-max normalised within the query, then
  `w * bm25 + (1 - w) * sapbert`, `w = bm25_weight`.
- `rrf`: `w / (rrf_k + rank_bm25) + (1 - w) / (rrf_k + rank_sapbert)`.

**Endpoints remove a channel** (DEVIATIONS.md #46): at `w = 1.0` only chunks
the lexical channel matched are ranked; at `w = 0.0` only the dense channel
counts. The predecessor ranked every chunk at every weight, so at `w = 1.0`
chunks with no shared term filled the tail of the top-K in tie-break order.
Interior weights rank the union, a chunk missing from one channel getting 0
for it.

Ties are broken by `tiebreak(chunk_id)` (the caller passes the chunk's text
hash, so order is stable across re-ingests), then chunk id.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Literal

Fusion = Literal["minmax", "rrf"]


def min_max_normalize(scores: dict[str, float]) -> dict[str, float]:
    if not scores:
        return {}
    lo, hi = min(scores.values()), max(scores.values())
    if hi == lo:
        return dict.fromkeys(scores, 1.0)
    return {k: (v - lo) / (hi - lo) for k, v in scores.items()}


def _ranks(scores: dict[str, float], key: Callable[[str], tuple]) -> dict[str, int]:
    ordered = sorted(scores, key=lambda cid: (-scores[cid], *key(cid)))
    return {cid: i for i, cid in enumerate(ordered, start=1)}


def _members(bm25: dict[str, float], dense: dict[str, float], w: float) -> set[str]:
    if w >= 1.0:
        return set(bm25)
    if w <= 0.0:
        return set(dense)
    return set(bm25) | set(dense)


def fuse(
    bm25: dict[str, float],
    dense: dict[str, float],
    *,
    bm25_weight: float,
    fusion: Fusion = "minmax",
    rrf_k: int = 60,
    tiebreak: Callable[[str], str] | None = None,
) -> list[tuple[str, float]]:
    """`(chunk_id, fused score)`, best first."""
    if not 0.0 <= bm25_weight <= 1.0:
        raise ValueError(f"bm25_weight must be in [0, 1], got {bm25_weight}")

    def key(cid: str) -> tuple:
        return ((tiebreak(cid) if tiebreak else ""), cid)

    w = bm25_weight
    members = _members(bm25, dense, w)
    if fusion == "minmax":
        b, d = min_max_normalize(bm25), min_max_normalize(dense)
        scored = {cid: w * b.get(cid, 0.0) + (1 - w) * d.get(cid, 0.0) for cid in members}
    elif fusion == "rrf":
        br, dr = _ranks(bm25, key), _ranks(dense, key)
        scored = {}
        for cid in members:
            s = 0.0
            if cid in br:
                s += w / (rrf_k + br[cid])
            if cid in dr:
                s += (1 - w) / (rrf_k + dr[cid])
            scored[cid] = s
    else:
        raise ValueError(f"unknown fusion {fusion!r}")
    return sorted(scored.items(), key=lambda cs: (-cs[1], *key(cs[0])))
