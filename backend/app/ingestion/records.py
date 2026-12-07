"""Patient-record ingestion with attestation, role isolation and audit
(PRD-001..005; ARCH-005).

- **Attestation guard:** only `deidentified-anonymised` batches with a
  complete `DATASET.md` attestation are admitted (PRD-001). Anything else is
  refused.
- **Role isolation:** every patient is bound to one `dataset_role`
  (`ranking` | `ablation`). A source key already stored under the other role
  aborts the whole batch (PRD-002). `patient.mrn_hash` is also unique in the
  database, so the rule holds even if this check were bypassed.
- **Idempotent:** a patient whose latest snapshot has the same payload hash
  is left unchanged; a changed payload appends a new snapshot.
- **Encryption:** MRN and payload are AES-GCM encrypted; `field_index` holds
  names and null-ness only.
- **Study labels** (`triage_stratum`, `is_negative`) are stored as columns
  outside the payload (PRD-005).
- **Audit:** one `ingestion` event per batch with counts only.

The DB reads are isolated in `_load_patients` / `_latest_payload_hashes` so
the logic is testable with a fake session.

Ported from Hospital_RAG_Platform `app/ingestion/records.py`; synthetic data,
wide-upload parsing and the real-data heuristic were dropped (PRD-NG-005).
"""

from __future__ import annotations

import uuid
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import func, select

from app.audit.log import write_event
from app.crypto.provider import CryptoProvider, get_crypto
from app.db.models.records import Patient
from app.db.models.records import PatientRecord as PatientRecordRow
from app.schemas.enums import DataClass, DatasetRole
from app.schemas.record import DEIDENTIFIED_PROVENANCE, MappedRecord, PatientRecord

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

REQUIRED_ATTESTATION_FIELDS = (
    "source",
    "collection_period",
    "site",
    "deidentification_method",
    "deidentification_standard",
    "consent_basis",
    "licence",
    "attested_by",
    "attested_date",
)

# Identity/meta fields carry no presence information.
_FIELD_INDEX_EXCLUDED = frozenset({"schema_version", "dataset_provenance", "record_id", "mrn"})

# Repeating groups whose concept lives in a name value, not a key: the name
# becomes part of the index key (`examination_findings.0.apnoea`), and only
# the null-ness of the value is indexed.
_NAME_VALUE_LIST_FIELDS: dict[str, tuple[str, str]] = {
    "examination_findings": ("name", "present"),
    "maternal_risk_factors": ("name", "present"),
    "interventions": ("name", "active"),
    "medications": ("name", "active"),
    "labs": ("analyte", "value"),
}


class MissingAttestationError(RuntimeError):
    """De-identified batch without a complete DATASET.md attestation."""


class NotDeidentifiedError(RuntimeError):
    """Batch not declared as attested de-identified data: refused (PRD-001)."""


class DatasetIsolationError(RuntimeError):
    """A patient key would belong to both studies (PRD-002)."""


@dataclass(frozen=True)
class DatasetAttestation:
    """Operator attestation from DATASET.md front matter."""

    values: dict[str, str]

    def missing_fields(self) -> list[str]:
        out = []
        for f in REQUIRED_ATTESTATION_FIELDS:
            v = str(self.values.get(f, "")).strip()
            if not v or v.upper().startswith("TODO"):
                out.append(f)
        return out

    def is_complete(self) -> bool:
        return not self.missing_fields()


def guard_provenance(
    declared_provenance: str | None, attestation: DatasetAttestation | None
) -> DataClass:
    if declared_provenance != DEIDENTIFIED_PROVENANCE:
        raise NotDeidentifiedError(
            f"provenance {declared_provenance!r} is not {DEIDENTIFIED_PROVENANCE!r}; only "
            "operator-attested de-identified data is admitted (PRD-001)"
        )
    if attestation is None or not attestation.is_complete():
        missing = attestation.missing_fields() if attestation else list(REQUIRED_ATTESTATION_FIELDS)
        raise MissingAttestationError(f"DATASET.md attestation incomplete; missing: {missing}")
    return DataClass.DEIDENTIFIED


def _flatten_presence(value: Any, prefix: str, out: dict[str, bool]) -> None:
    if isinstance(value, dict):
        for k, v in value.items():
            _flatten_presence(v, f"{prefix}.{k}" if prefix else k, out)
    elif isinstance(value, list):
        out[prefix] = len(value) > 0
        name_value = _NAME_VALUE_LIST_FIELDS.get(prefix)
        for idx, item in enumerate(value):
            if not isinstance(item, dict):
                continue
            if name_value is not None:
                name_key, value_key = name_value
                name = item.get(name_key)
                if name:
                    out[f"{prefix}.{idx}.{name}"] = item.get(value_key) is not None
            else:
                _flatten_presence(item, f"{prefix}.{idx}", out)
    else:
        out[prefix] = value is not None


def compute_field_index(record: PatientRecord) -> dict[str, bool]:
    """Field names + null-ness only, never a value."""
    out: dict[str, bool] = {}
    for k, v in record.model_dump(mode="json").items():
        if k not in _FIELD_INDEX_EXCLUDED:
            _flatten_presence(v, k, out)
    return out


def payload_fingerprint(mapped: MappedRecord, crypto: CryptoProvider) -> str:
    """Keyed hash of payload + labels, for change detection only."""
    material = mapped.record.model_dump_json() + "|" + mapped.labels.model_dump_json()
    return crypto.deterministic_hash(material.encode("utf-8"))


@dataclass
class IngestSummary:
    batch_id: uuid.UUID
    dataset_id: str
    role: DatasetRole
    seen: int = 0
    patients_created: int = 0
    snapshots_inserted: int = 0
    unchanged: int = 0
    by_stratum: Counter[str] = field(default_factory=Counter)

    @property
    def negatives(self) -> int:
        return self.by_stratum.get("None", 0)

    def as_detail(self) -> dict[str, Any]:
        return {
            "batch_id": str(self.batch_id),
            "dataset_id": self.dataset_id,
            "role": self.role.value,
            "seen": self.seen,
            "patients_created": self.patients_created,
            "snapshots_inserted": self.snapshots_inserted,
            "unchanged": self.unchanged,
            "by_stratum": dict(sorted(self.by_stratum.items())),
        }


def _load_patients(session: Session, mrn_hashes: list[str]) -> dict[str, Patient]:
    rows = session.execute(select(Patient).where(Patient.mrn_hash.in_(mrn_hashes))).scalars()
    return {p.mrn_hash: p for p in rows}


def _latest_payload_hashes(session: Session, patient_ids: list[uuid.UUID]) -> dict[uuid.UUID, str]:
    if not patient_ids:
        return {}
    latest = (
        select(
            PatientRecordRow.patient_id,
            func.max(PatientRecordRow.ingested_at).label("ts"),
        )
        .where(PatientRecordRow.patient_id.in_(patient_ids))
        .group_by(PatientRecordRow.patient_id)
        .subquery()
    )
    stmt = select(PatientRecordRow.patient_id, PatientRecordRow.payload_hash).join(
        latest,
        (PatientRecordRow.patient_id == latest.c.patient_id)
        & (PatientRecordRow.ingested_at == latest.c.ts),
    )
    return {pid: h for pid, h in session.execute(stmt).all()}


def ingest_records(
    session: Session,
    records: Iterable[MappedRecord],
    *,
    declared_provenance: str | None,
    dataset_id: str,
    role: DatasetRole,
    attestation: DatasetAttestation | None,
    source: str = "eav_file",
    crypto: CryptoProvider | None = None,
) -> IngestSummary:
    """Persist a mapped batch for one study role. All or nothing: any
    isolation violation raises before anything is flushed."""
    data_class = guard_provenance(declared_provenance, attestation)
    crypto = crypto or get_crypto()
    batch = list(records)
    summary = IngestSummary(batch_id=uuid.uuid4(), dataset_id=dataset_id, role=role)

    hashes = [crypto.deterministic_hash(m.record.mrn.encode("utf-8")) for m in batch]
    if len(set(hashes)) != len(hashes):
        raise DatasetIsolationError("the batch contains the same patient key more than once")
    existing = _load_patients(session, hashes)
    clash = sum(1 for p in existing.values() if p.dataset_role != role.value)
    if clash:
        raise DatasetIsolationError(
            f"{clash} patient key(s) in this batch are already stored under another study "
            f"role; refusing to ingest them as {role.value!r} (PRD-002)"
        )
    latest = _latest_payload_hashes(session, [p.id for p in existing.values()])

    now = datetime.now(UTC)
    for mapped, mrn_hash in zip(batch, hashes, strict=True):
        summary.seen += 1
        summary.by_stratum[mapped.labels.triage_stratum or "<unrecorded>"] += 1
        fingerprint = payload_fingerprint(mapped, crypto)
        patient = existing.get(mrn_hash)
        if patient is None:
            patient = Patient(
                id=uuid.uuid4(),
                mrn_enc=crypto.encrypt(mapped.record.mrn.encode("utf-8"), aad=mrn_hash.encode()),
                mrn_hash=mrn_hash,
                source=source,
                data_class=data_class.value,
                dataset_id=dataset_id,
                dataset_role=role.value,
            )
            session.add(patient)
            summary.patients_created += 1
        elif latest.get(patient.id) == fingerprint:
            summary.unchanged += 1
            continue
        session.add(
            PatientRecordRow(
                id=uuid.uuid4(),
                patient_id=patient.id,
                schema_version=mapped.record.schema_version,
                ingested_at=now,
                payload_enc=crypto.encrypt(
                    mapped.record.model_dump_json().encode("utf-8"), aad=str(patient.id).encode()
                ),
                payload_hash=fingerprint,
                field_index=compute_field_index(mapped.record),
                dataset_id=dataset_id,
                source_batch_id=summary.batch_id,
                triage_stratum=mapped.labels.triage_stratum,
                is_negative=mapped.labels.is_negative,
            )
        )
        summary.snapshots_inserted += 1
    session.flush()
    write_event(
        session,
        action="ingestion",
        actor_role="service",
        purpose="study_data_ingestion",
        subject_type="dataset",
        subject_id=f"{dataset_id}:{role.value}",
        outcome="ok",
        detail=summary.as_detail(),
    )
    return summary
