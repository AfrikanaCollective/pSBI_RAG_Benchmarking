"""Canonical patient-record schema (PRD-004; ARCH-005).

A flat, source-agnostic clinical snapshot, not an EHR. Every source maps onto
it through its own `field_mapping.yaml`; no source-specific field lands here.
Every field is PHI by default.

- Temporal entities (`Medication`, `Intervention`) carry `started_at` /
  `stopped_at`; point-in-time entities (`Vitals`, `LabResult`,
  `ExamFinding`) carry one `*_at`.
- Repeated data is `list[TypedSubModel]`, never a free-form dict.
- Assessed-positive / assessed-negative / not-assessed: a list item with
  `present` (or `active`) True / False, or no item at all.

Version history (ported from Hospital_RAG_Platform, versions 1.0-1.4 there):
  1.4.0  predecessor's final version (maternal_risk_factors[]).
  1.5.0  `Encounter.triage_category` removed. Triage is a study label stored
         outside the payload (`patient_record.triage_stratum`), so no agent
         or prompt can ever read it (PRD-005, DEVIATIONS.md #29). Synthetic
         provenance removed (PRD-NG-005).
"""

from __future__ import annotations

from datetime import date, datetime

from pydantic import BaseModel, Field

SCHEMA_VERSION = "1.5.0"
DEIDENTIFIED_PROVENANCE = "deidentified-anonymised"


class Vitals(BaseModel):
    recorded_at: datetime | None = None
    heart_rate_bpm: float | None = None
    resp_rate_bpm: float | None = None
    systolic_bp_mmhg: float | None = None
    diastolic_bp_mmhg: float | None = None
    mean_bp_mmhg: float | None = None
    temperature_c: float | None = None
    spo2_percent: float | None = None
    weight_g: float | None = None
    capillary_refill_seconds: float | None = None


class LabResult(BaseModel):
    analyte: str
    value: float | None = None
    unit: str | None = None
    collected_at: datetime | None = None
    reference_low: float | None = None
    reference_high: float | None = None


class Medication(BaseModel):
    name: str
    dose: str | None = None
    route: str | None = None
    frequency: str | None = None
    started_at: datetime | None = None
    stopped_at: datetime | None = None
    active: bool = True


class ExamFinding(BaseModel):
    """A sign, structured so present/absent is preserved."""

    name: str
    present: bool
    recorded_at: datetime | None = None


class Intervention(BaseModel):
    """Supportive/therapeutic intervention (CPAP, oxygen, fluids, feeds, KMC...)."""

    name: str
    active: bool = True
    started_at: datetime | None = None
    stopped_at: datetime | None = None


class Encounter(BaseModel):
    admitted_at: datetime | None = None
    ward: str | None = None
    care_setting: str | None = None
    presenting_complaint: str | None = None
    gestational_age_weeks: float | None = None
    birth_weight_g: float | None = None
    day_of_life: int | None = None


class PatientRecord(BaseModel):
    """One structured record snapshot. All fields PHI by default."""

    schema_version: str = SCHEMA_VERSION
    dataset_provenance: str | None = None

    record_id: str
    mrn: str
    given_name: str | None = None
    family_name: str | None = None
    date_of_birth: date | None = None
    sex: str | None = None

    encounter: Encounter = Field(default_factory=Encounter)
    problems: list[str] = Field(default_factory=list)
    allergies: list[str] = Field(default_factory=list)
    medications: list[Medication] = Field(default_factory=list)
    examination_findings: list[ExamFinding] = Field(default_factory=list)
    interventions: list[Intervention] = Field(default_factory=list)
    vitals: list[Vitals] = Field(default_factory=list)
    labs: list[LabResult] = Field(default_factory=list)
    # maternal-history signs (maternal infection, PROM): same shape as
    # ExamFinding but kept apart from the newborn's own findings
    maternal_risk_factors: list[ExamFinding] = Field(default_factory=list)

    clinical_notes: str | None = None
    consent_flags: dict[str, bool] = Field(default_factory=dict)


class StudyLabels(BaseModel):
    """Per-record study labels kept OUTSIDE the payload (PRD-003, PRD-005).

    Never passed to retrieval, an agent, a prompt or a reviewer.
    """

    triage_stratum: str | None = None
    is_negative: bool = False


class MappedRecord(BaseModel):
    """One source patient after mapping: the payload plus its study labels."""

    source_key: str
    record: PatientRecord
    labels: StudyLabels
