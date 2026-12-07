"""`records` schema: de-identified patient records, handled as PHI (ARCH-005).

- `patient.mrn_enc` is encrypted; `patient.mrn_hash` (HMAC) is the dedupe
  lookup and is unique across the whole table, so one source key can never
  exist under both dataset roles (PRD-002).
- `patient.dataset_role` binds each patient to one study: `ranking`
  (reviewer study) or `ablation` (evaluation study).
- `patient_record.payload_enc` is the encrypted `PatientRecord` JSON.
  `payload_hash` (HMAC of the plaintext) makes re-ingestion idempotent.
- `field_index` holds field names and null-ness only, never values.
- `triage_stratum` / `is_negative` are study labels kept outside the
  payload so no agent or prompt can read them (PRD-005). `triage_stratum` is
  the source value (Critical/Substantial/Moderate/Low/Minimal/None); `None`
  means a negative case (PRD-003, DEVIATIONS.md #6).
- Row-level security on both tables (initial migration).

Ported from Hospital_RAG_Platform `app/db/models/records.py`; `data_class`
synthetic option, `consent_flags` column and `record_field_policy` (Phase 5)
dropped for now.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, LargeBinary, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDPk

SCHEMA = "records"


class Patient(UUIDPk, TimestampMixin, Base):
    __tablename__ = "patient"
    __table_args__ = (
        CheckConstraint("dataset_role IN ('ranking', 'ablation')", name="dataset_role"),
        CheckConstraint("data_class = 'deidentified'", name="data_class"),
        {"schema": SCHEMA},
    )

    mrn_enc: Mapped[bytes] = mapped_column(LargeBinary)
    mrn_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    source: Mapped[str] = mapped_column(String(16))  # eav_file
    data_class: Mapped[str] = mapped_column(String(16), default="deidentified")
    dataset_id: Mapped[str] = mapped_column(String(64))
    dataset_role: Mapped[str] = mapped_column(String(16), index=True)


class PatientRecord(UUIDPk, Base):
    """Append-only snapshot; one row per distinct ingested payload."""

    __tablename__ = "patient_record"
    __table_args__ = {"schema": SCHEMA}

    patient_id: Mapped[uuid.UUID] = mapped_column(ForeignKey(f"{SCHEMA}.patient.id"), index=True)
    schema_version: Mapped[str] = mapped_column(String(16))
    ingested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    payload_enc: Mapped[bytes] = mapped_column(LargeBinary)
    payload_hash: Mapped[str] = mapped_column(String(64))
    field_index: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    dataset_id: Mapped[str] = mapped_column(String(64))
    source_batch_id: Mapped[uuid.UUID] = mapped_column()
    triage_stratum: Mapped[str | None] = mapped_column(String(16), index=True)
    is_negative: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
