"""Shared enums (safety- and study-relevant values referenced by tests)."""

from __future__ import annotations

from enum import StrEnum


class DocumentVersionStatus(StrEnum):
    ACTIVE = "active"
    SUPERSEDED = "superseded"
    WITHDRAWN = "withdrawn"


class DataClass(StrEnum):
    """Only operator-attested de-identified data is admitted (PRD-001)."""

    DEIDENTIFIED = "deidentified"


class DatasetRole(StrEnum):
    """Which study a patient belongs to; never both (PRD-002)."""

    RANKING = "ranking"  # reviewer study
    ABLATION = "ablation"  # evaluation study


class TriageStratum(StrEnum):
    """Source `triage_category` values. `NONE` marks a negative case (PRD-003)."""

    CRITICAL = "Critical"
    SUBSTANTIAL = "Substantial"
    MODERATE = "Moderate"
    LOW = "Low"
    MINIMAL = "Minimal"
    NONE = "None"
