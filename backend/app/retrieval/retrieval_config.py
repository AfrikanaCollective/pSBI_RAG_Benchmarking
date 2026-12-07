"""One retrieval configuration, used identically by both studies (ARCH-007).

The evaluation study sweeps `bm25_weight` (and K) over configurations built
from settings; the reviewer study reads one frozen, operator-attested file,
`SELECTED_RETRIEVAL_CONFIG_PATH` (default `data/selected_retrieval_config.yaml`),
written from the evaluation results (PRD-034, OQ-3). `load_selected_config`
refuses a missing file or an incomplete attestation, so the reviewer study
cannot silently run on defaults.

`selection`:
- `fused` (default): the first `top_k` of the fused ranking, i.e. exactly
  the ranking the evaluation study scores;
- `per_guideline`: up to `per_guideline_cap` chunks per guideline, groups in
  manifest `retrieval_priority` order (`app.retrieval.priority`).

`rerank` (default off) re-scores the first `candidate_k` fused candidates
with the cross-encoder before selection. `min_score` (default none) drops
selected chunks scoring below it (rerank score when reranking, else fused).
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

from app.config import Settings, get_settings
from app.retrieval.fusion import Fusion
from app.retrieval.lexical import LexicalScorer

_PLACEHOLDERS = ("", "TODO", "TODO_CONFIRM", "<set-me>")


class RetrievalConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    bm25_weight: float = Field(ge=0.0, le=1.0)
    fusion: Fusion = "minmax"
    rrf_k: int = 60
    lexical_scorer: LexicalScorer = "okapi"
    top_k: int = Field(gt=0)
    selection: Literal["fused", "per_guideline"] = "fused"
    per_guideline_cap: int = 3
    per_guideline_candidates: int = 24
    max_parts_per_table: int | None = 2
    rerank: bool = False
    candidate_k: int = 40
    min_score: float | None = None

    @classmethod
    def from_settings(
        cls, *, bm25_weight: float, top_k: int | None = None, settings: Settings | None = None
    ) -> RetrievalConfig:
        """Evaluation-study config: one sweep point, the rest from settings."""
        s = settings or get_settings()
        return cls(
            bm25_weight=bm25_weight,
            fusion=s.ablation_fusion,
            rrf_k=s.ablation_rrf_k,
            lexical_scorer=s.ablation_lexical_scorer,
            top_k=top_k or s.top_k,
        )


class SelectedConfig(BaseModel):
    """The reviewer study's frozen config plus who chose it and from what."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    retrieval: RetrievalConfig
    # Query construction chosen in the evaluation study (Phase 4 builders).
    level1: Literal["present_only", "all_assessed"]
    level2: Literal["raw", "enriched"]
    source_run_id: str
    selection_rule: str
    attested_by: str
    attested_on: str


class SelectedConfigError(ValueError):
    pass


def load_selected_config(path: str | Path | None = None) -> SelectedConfig:
    p = Path(path or get_settings().selected_retrieval_config_path)
    if not p.is_file():
        raise SelectedConfigError(
            f"{p} not found: the reviewer study needs the retrieval config chosen from the "
            "evaluation study (PRD-034)"
        )
    cfg = SelectedConfig.model_validate(yaml.safe_load(p.read_text(encoding="utf-8")))
    for name in ("source_run_id", "selection_rule", "attested_by", "attested_on"):
        if str(getattr(cfg, name)).strip() in _PLACEHOLDERS:
            raise SelectedConfigError(f"{p}: {name} is not filled in")
    return cfg
