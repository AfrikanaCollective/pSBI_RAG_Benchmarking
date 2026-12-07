"""Test config. Unit tests are offline (no DB / network / models).

Integration tests under tests/integration/ run only when TEST_DATABASE_URL
points at a migrated Postgres (see tests/integration/README.md).
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault("EMBEDDING_BACKEND", "stub")
os.environ.setdefault("RERANKER_BACKEND", "stub")

REPO = Path(__file__).resolve().parents[2]
REAL_DATASET_DIR = REPO / "data/patient_records/deidentified/cin_newborn_records"


@pytest.fixture
def settings():  # noqa: ANN201
    from app.config import Settings

    return Settings(_env_file=None)  # type: ignore[call-arg]


@pytest.fixture
def crypto(tmp_path: Path):  # noqa: ANN201
    from app.crypto.provider import FileKEKProvider

    return FileKEKProvider(str(tmp_path / "kek.bin"))
