"""Config defaults that the study depends on (PRD-031, PRD-062; ARCH-016)."""

from __future__ import annotations

import pytest

from app.config import PLACEHOLDER_MODEL_ID, Settings, is_placeholder


def test_no_model_id_is_hardcoded(settings: Settings) -> None:
    for mid in (
        settings.model_id,
        settings.embedding_model_id,
        settings.sapbert_model_id,
        settings.reranker_model_id,
        settings.vision_model_id,
    ):
        assert mid == PLACEHOLDER_MODEL_ID


def test_placeholder_model_blocks_generation(settings: Settings) -> None:
    with pytest.raises(RuntimeError, match="placeholder"):
        settings.validate_model_config(require_generation=True)
    settings.validate_model_config(require_generation=False)  # warns only


def test_ablation_grid_defaults(settings: Settings) -> None:
    assert settings.ablation_k_values_tuple == (2, 4, 6, 8, 10, 12, 14, 16, 18, 20)
    assert settings.ablation_bm25_weight_values_tuple == (0.0, 0.2, 0.4, 0.6, 0.8, 1.0)
    assert settings.ablation_mrr_k == 12


def test_reviewer_study_defaults(settings: Settings) -> None:
    assert settings.irr_min_raters == 3
    assert (settings.forced_reason_block_size, settings.forced_reason_per_block) == (20, 10)
    assert settings.generation_max_attempts == 5


def test_each_role_has_exactly_one_dataset_file(settings: Settings) -> None:
    assert settings.dataset_file_for_role("ranking") == "ranking_dataset.csv"
    assert settings.dataset_file_for_role("ablation") == "ablation_rag_dataset.csv"


def test_cds_extension_is_off(settings: Settings) -> None:
    assert settings.local_adaptation_enabled is False


def test_is_placeholder() -> None:
    assert is_placeholder("") and is_placeholder(" <set-me> ") and not is_placeholder("m")
