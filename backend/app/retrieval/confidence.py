"""Retrieval confidence verdict (ARCH-007; PRD-031).

Ported from Hospital_RAG_Platform `app/retrieval/confidence.py`. The verdict
is recorded with every retrieval; it does not block a response (every
reviewer-study patient is included, PRD-041a). `min_score` is the
configuration's floor (`RetrievalConfig.min_score`); without one only
`SUPPORT_SCORE_FLOOR` / `MIN_SUPPORTING_CHUNKS` apply. What the scores mean
depends on the config (rerank score, else fused score): see OQ-8.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

from app.config import get_settings


@dataclass(frozen=True)
class ConfidenceVerdict:
    top_score: float
    supporting_count: int
    low_confidence: bool
    essentially_empty: bool

    def as_dict(self) -> dict:
        return asdict(self)


def assess(scores: list[float], *, min_score: float | None = None) -> ConfidenceVerdict:
    s = get_settings()
    top = max(scores) if scores else 0.0
    supporting = sum(1 for x in scores if x >= s.support_score_floor)
    essentially_empty = not scores or top < s.support_score_floor
    low = (
        essentially_empty
        or (min_score is not None and top < min_score)
        or supporting < s.min_supporting_chunks
    )
    return ConfidenceVerdict(top, supporting, low, essentially_empty)
