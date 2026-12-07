"""Record persistence: attestation, role isolation, idempotency, labels,
encryption, audit (PRD-001..005, PRD-060; ARCH-005)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

import app.ingestion.records as ing
from app.db.models.records import Patient
from app.db.models.records import PatientRecord as PatientRecordRow
from app.ingestion.eav import MappingSpec, build_records
from app.ingestion.records import (
    REQUIRED_ATTESTATION_FIELDS,
    DatasetAttestation,
    DatasetIsolationError,
    MissingAttestationError,
    NotDeidentifiedError,
    compute_field_index,
    guard_provenance,
    ingest_records,
)
from app.schemas.enums import DatasetRole
from app.schemas.record import DEIDENTIFIED_PROVENANCE, MappedRecord

FIX = Path(__file__).parent / "fixtures"
COMPLETE = DatasetAttestation({f: f"filled-{f}" for f in REQUIRED_ATTESTATION_FIELDS})


class FakeSession:
    def __init__(self) -> None:
        self.added: list[Any] = []

    def add(self, obj: Any) -> None:
        self.added.append(obj)

    def flush(self) -> None:
        pass


@pytest.fixture
def mapped() -> list[MappedRecord]:
    return list(build_records(FIX / "tiny.csv", MappingSpec.from_yaml(FIX / "tiny_mapping.yaml")))


@pytest.fixture
def events(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    captured: list[dict[str, Any]] = []
    monkeypatch.setattr(ing, "write_event", lambda session, **kw: captured.append(kw))
    return captured


def _no_db(
    monkeypatch: pytest.MonkeyPatch, patients: dict | None = None, latest: dict | None = None
) -> None:
    monkeypatch.setattr(ing, "_load_patients", lambda s, h: patients or {})
    monkeypatch.setattr(ing, "_latest_payload_hashes", lambda s, ids: latest or {})


def _ingest(
    session: FakeSession,
    mapped: list[MappedRecord],
    crypto: Any,
    role: DatasetRole = DatasetRole.RANKING,
) -> ing.IngestSummary:
    return ingest_records(
        session,  # type: ignore[arg-type]
        mapped,
        declared_provenance=DEIDENTIFIED_PROVENANCE,
        dataset_id="tiny",
        role=role,
        attestation=COMPLETE,
        crypto=crypto,
    )


def test_only_attested_deidentified_data_is_admitted() -> None:
    with pytest.raises(NotDeidentifiedError):
        guard_provenance("synthetic-generator-v1", COMPLETE)
    with pytest.raises(NotDeidentifiedError):
        guard_provenance(None, COMPLETE)
    with pytest.raises(MissingAttestationError):
        guard_provenance(DEIDENTIFIED_PROVENANCE, None)
    incomplete = DatasetAttestation({**COMPLETE.values, "consent_basis": "TODO_CONFIRM"})
    with pytest.raises(MissingAttestationError):
        guard_provenance(DEIDENTIFIED_PROVENANCE, incomplete)


def test_new_batch_creates_encrypted_patients_and_labelled_snapshots(
    monkeypatch: pytest.MonkeyPatch, mapped: list[MappedRecord], crypto: Any, events: list
) -> None:
    _no_db(monkeypatch)
    session = FakeSession()
    summary = _ingest(session, mapped, crypto)

    patients = [o for o in session.added if isinstance(o, Patient)]
    rows = [o for o in session.added if isinstance(o, PatientRecordRow)]
    assert summary.patients_created == len(patients) == 3
    assert summary.snapshots_inserted == len(rows) == 3
    assert {p.dataset_role for p in patients} == {"ranking"}
    assert {r.triage_stratum: r.is_negative for r in rows} == {
        "Critical": False,
        "None": True,
        None: False,
    }
    for p, r in zip(patients, rows, strict=True):
        assert b"DEID-" not in p.mrn_enc and b"DEID-" not in r.payload_enc
        plain = crypto.decrypt(r.payload_enc, aad=str(p.id).encode())
        assert b"DEID-" in plain and b"triage" not in plain.lower()
    assert summary.negatives == 1


def test_one_audit_event_per_batch_with_counts_only(
    monkeypatch: pytest.MonkeyPatch, mapped: list[MappedRecord], crypto: Any, events: list
) -> None:
    _no_db(monkeypatch)
    _ingest(FakeSession(), mapped, crypto)
    assert len(events) == 1
    ev = events[0]
    assert ev["action"] == "ingestion" and ev["subject_id"] == "tiny:ranking"
    assert ev["detail"]["snapshots_inserted"] == 3
    assert "DEID" not in str(ev)


def test_key_stored_under_other_role_aborts_the_batch(
    monkeypatch: pytest.MonkeyPatch, mapped: list[MappedRecord], crypto: Any, events: list
) -> None:
    """GATING (PRD-002)."""
    h = crypto.deterministic_hash(mapped[0].record.mrn.encode())
    other = Patient(mrn_hash=h, dataset_role="ablation")
    _no_db(monkeypatch, patients={h: other})
    session = FakeSession()
    with pytest.raises(DatasetIsolationError):
        _ingest(session, mapped, crypto, role=DatasetRole.RANKING)
    assert session.added == [] and events == []


def test_duplicate_key_in_batch_is_refused(
    monkeypatch: pytest.MonkeyPatch, mapped: list[MappedRecord], crypto: Any, events: list
) -> None:
    _no_db(monkeypatch)
    with pytest.raises(DatasetIsolationError, match="more than once"):
        _ingest(FakeSession(), [mapped[0], mapped[0]], crypto)


def test_reingest_of_unchanged_payload_is_a_no_op(
    monkeypatch: pytest.MonkeyPatch, mapped: list[MappedRecord], crypto: Any, events: list
) -> None:
    import uuid

    patients, latest = {}, {}
    for m in mapped:
        h = crypto.deterministic_hash(m.record.mrn.encode())
        p = Patient(id=uuid.uuid4(), mrn_hash=h, dataset_role="ranking")
        patients[h] = p
        latest[p.id] = ing.payload_fingerprint(m, crypto)
    _no_db(monkeypatch, patients=patients, latest=latest)
    session = FakeSession()
    summary = _ingest(session, mapped, crypto)
    assert summary.unchanged == 3 and summary.snapshots_inserted == 0
    assert session.added == []


def test_field_index_holds_names_and_nullness_only(mapped: list[MappedRecord]) -> None:
    idx = compute_field_index(mapped[0].record)
    assert idx["examination_findings.0.apnoea"] is True
    assert idx["encounter.day_of_life"] is True
    assert all(isinstance(v, bool) for v in idx.values())
    assert "mrn" not in idx and "record_id" not in idx
