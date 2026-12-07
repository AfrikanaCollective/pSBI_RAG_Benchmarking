"""GATING (PRD-002): the ranking and ablation datasets share no patient key."""

from __future__ import annotations

import pytest

from app.ingestion.eav import read_keys
from tests.conftest import REAL_DATASET_DIR

RANKING = REAL_DATASET_DIR / "ranking_dataset.csv"
ABLATION = REAL_DATASET_DIR / "ablation_rag_dataset.csv"


@pytest.mark.skipif(
    not (RANKING.exists() and ABLATION.exists()), reason="real datasets not present"
)
def test_real_datasets_share_no_patient_key() -> None:
    ranking, ablation = read_keys(RANKING), read_keys(ABLATION)
    assert len(ranking) == 600
    assert len(ablation) == 7529
    assert ranking.isdisjoint(ablation)
