"""Retrieval config and the reviewer study's frozen selected config
(ARCH-007; PRD-034; OQ-3)."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from app.config import Settings
from app.retrieval.retrieval_config import (
    RetrievalConfig,
    SelectedConfigError,
    load_selected_config,
)

_OK = {
    "retrieval": {"bm25_weight": 0.4, "top_k": 6},
    "level1": "all_assessed",
    "level2": "enriched",
    "source_run_id": "run-1",
    "selection_rule": "highest mean recall@6",
    "attested_by": "operator",
    "attested_on": "2026-12-01",
}


def _write(tmp_path: Path, data: dict) -> Path:
    p = tmp_path / "selected.yaml"
    p.write_text(yaml.safe_dump(data), encoding="utf-8")
    return p


def test_from_settings_uses_the_study_settings() -> None:
    s = Settings(_env_file=None, ablation_lexical_scorer="tfidf", top_k=5)  # type: ignore[call-arg]
    cfg = RetrievalConfig.from_settings(bm25_weight=0.2, settings=s)
    assert (cfg.bm25_weight, cfg.lexical_scorer, cfg.top_k, cfg.selection, cfg.rerank) == (
        0.2,
        "tfidf",
        5,
        "fused",
        False,
    )


def test_weight_out_of_range_and_unknown_fields_are_rejected() -> None:
    with pytest.raises(ValidationError):
        RetrievalConfig(bm25_weight=1.5, top_k=4)
    with pytest.raises(ValidationError):
        RetrievalConfig(bm25_weight=0.5, top_k=4, alpha=0.5)  # type: ignore[call-arg]


def test_missing_selected_config_is_refused(tmp_path: Path) -> None:
    with pytest.raises(SelectedConfigError, match="not found"):
        load_selected_config(tmp_path / "nope.yaml")


def test_unattested_selected_config_is_refused(tmp_path: Path) -> None:
    with pytest.raises(SelectedConfigError, match="attested_by"):
        load_selected_config(_write(tmp_path, {**_OK, "attested_by": "TODO"}))


def test_valid_selected_config_loads(tmp_path: Path) -> None:
    cfg = load_selected_config(_write(tmp_path, _OK))
    assert cfg.retrieval.bm25_weight == 0.4 and cfg.level2 == "enriched"
