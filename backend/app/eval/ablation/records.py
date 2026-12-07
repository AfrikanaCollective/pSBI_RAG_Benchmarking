"""Evaluation-study record source (ARCH-008; PRD-002, PRD-033).

Reads only patients with `dataset_role = 'ablation'` (the reviewer study's
`ranking` records can never enter the evaluation study, CLAUDE.md §3 rule
2), the latest payload of each, decrypted in memory. Records are yielded in
patient-id order so a run is deterministic and resumable. The study label
`is_negative` comes from its own column, never the payload;
`triage_stratum` is not read at all.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.crypto.provider import CryptoProvider
from app.db.models.records import Patient
from app.db.models.records import PatientRecord as PatientRecordRow
from app.schemas.record import PatientRecord

ROLE = "ablation"


@dataclass(frozen=True)
class EvalRecord:
    patient_id: uuid.UUID
    is_negative: bool
    record: PatientRecord | None  # None when the payload could not be read
    error: str | None = None


def count_records(session: Session) -> int:
    return session.execute(
        select(func.count()).select_from(Patient).where(Patient.dataset_role == ROLE)
    ).scalar_one()


def iter_records(session: Session, crypto: CryptoProvider) -> Iterator[EvalRecord]:
    latest = (
        select(PatientRecordRow.patient_id, func.max(PatientRecordRow.ingested_at).label("ts"))
        .group_by(PatientRecordRow.patient_id)
        .subquery()
    )
    stmt = (
        select(PatientRecordRow)
        .join(Patient, Patient.id == PatientRecordRow.patient_id)
        .join(
            latest,
            (latest.c.patient_id == PatientRecordRow.patient_id)
            & (latest.c.ts == PatientRecordRow.ingested_at),
        )
        .where(Patient.dataset_role == ROLE)
        .order_by(PatientRecordRow.patient_id)
        .execution_options(yield_per=500)
    )
    for row in session.execute(stmt).scalars():
        try:
            plaintext = crypto.decrypt(row.payload_enc, aad=str(row.patient_id).encode("utf-8"))
            record = PatientRecord.model_validate_json(plaintext)
        except Exception as exc:  # a broken payload is excluded and counted, never guessed
            yield EvalRecord(
                row.patient_id, row.is_negative, None, f"record unreadable: {type(exc).__name__}"
            )
            continue
        yield EvalRecord(row.patient_id, row.is_negative, record)
