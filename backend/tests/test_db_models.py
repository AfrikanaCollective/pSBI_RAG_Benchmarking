"""Schema invariants checked offline (ARCH-004)."""

from __future__ import annotations

from sqlalchemy import DateTime

import app.db.models  # noqa: F401
from app.db.base import Base
from app.db.models.records import Patient


def test_every_datetime_column_is_timezone_aware() -> None:
    naive = [
        f"{t.name}.{c.name}"
        for t in Base.metadata.tables.values()
        for c in t.columns
        if isinstance(c.type, DateTime) and not c.type.timezone
    ]
    assert naive == []


def test_mrn_hash_is_globally_unique() -> None:
    """A source key can exist under only one dataset role (PRD-002)."""
    assert Patient.__table__.c.mrn_hash.unique


def test_study_labels_are_columns_not_payload() -> None:
    cols = Base.metadata.tables["records.patient_record"].c
    assert "triage_stratum" in cols and "is_negative" in cols
