"""Real-Postgres checks for ingestion, isolation, audit and triggers
(PRD-002, PRD-060; ARCH-004, ARCH-015). See README.md in this folder."""

from __future__ import annotations

import os
import random
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from app.audit.log import verify_chain
from app.crypto.provider import FileKEKProvider
from app.db.models.records import Patient
from app.db.models.records import PatientRecord as PatientRecordRow
from app.ingestion.eav import MappingSpec, build_records
from app.ingestion.records import (
    REQUIRED_ATTESTATION_FIELDS,
    DatasetAttestation,
    DatasetIsolationError,
    ingest_records,
)
from app.schemas.enums import DatasetRole
from app.schemas.record import DEIDENTIFIED_PROVENANCE, MappedRecord

URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL not set")

FIX = Path(__file__).resolve().parents[1] / "fixtures"
ATTEST = DatasetAttestation({f: "x" for f in REQUIRED_ATTESTATION_FIELDS})


@pytest.fixture
def session() -> Session:
    engine = create_engine(URL)  # type: ignore[arg-type]
    with Session(engine) as s:
        yield s
        s.rollback()


@pytest.fixture
def batch() -> list[MappedRecord]:
    """The tiny fixture with fresh random keys, so runs never collide."""
    spec = MappingSpec.from_yaml(FIX / "tiny_mapping.yaml")
    recs = list(build_records(FIX / "tiny.csv", spec))
    base = random.randint(10**9, 10**10)
    for i, m in enumerate(recs):
        m.record.mrn = f"DEID-TEST-{base + i}"
    return recs


def _ingest(s: Session, batch: list[MappedRecord], crypto: FileKEKProvider, role: DatasetRole):  # noqa: ANN202
    return ingest_records(
        s,
        batch,
        declared_provenance=DEIDENTIFIED_PROVENANCE,
        dataset_id="tiny",
        role=role,
        attestation=ATTEST,
        crypto=crypto,
    )


def test_ingest_is_idempotent_and_chains_audit(
    session: Session, batch: list[MappedRecord], crypto: FileKEKProvider
) -> None:
    first = _ingest(session, batch, crypto, DatasetRole.RANKING)
    assert first.snapshots_inserted == 3
    again = _ingest(session, batch, crypto, DatasetRole.RANKING)
    assert again.unchanged == 3 and again.snapshots_inserted == 0
    rows = (
        session.execute(
            select(PatientRecordRow).where(PatientRecordRow.source_batch_id == first.batch_id)
        )
        .scalars()
        .all()
    )
    assert sorted((r.triage_stratum or "") for r in rows) == ["", "Critical", "None"]
    assert verify_chain(session) == []


def test_other_role_is_refused(
    session: Session, batch: list[MappedRecord], crypto: FileKEKProvider
) -> None:
    _ingest(session, batch, crypto, DatasetRole.RANKING)
    with pytest.raises(DatasetIsolationError):
        _ingest(session, batch, crypto, DatasetRole.ABLATION)


def test_database_rejects_duplicate_mrn_hash(
    session: Session, batch: list[MappedRecord], crypto: FileKEKProvider
) -> None:
    _ingest(session, batch, crypto, DatasetRole.RANKING)
    existing = session.execute(select(Patient).limit(1)).scalar_one()
    session.add(
        Patient(
            mrn_enc=b"x",
            mrn_hash=existing.mrn_hash,
            source="eav_file",
            data_class="deidentified",
            dataset_id="tiny",
            dataset_role="ablation",
        )
    )
    with pytest.raises(IntegrityError):
        session.flush()


def test_app_role_cannot_update_audit_or_move_a_patient(
    session: Session, batch: list[MappedRecord], crypto: FileKEKProvider
) -> None:
    _ingest(session, batch, crypto, DatasetRole.RANKING)
    with pytest.raises(DBAPIError), session.begin_nested():
        session.execute(text("UPDATE audit.audit_event SET outcome = 'x'"))
    with pytest.raises(DBAPIError), session.begin_nested():
        session.execute(text("UPDATE records.patient SET dataset_role = 'ablation'"))


def test_evaluation_study_reads_only_ablation_records(
    session: Session, batch: list[MappedRecord], crypto: FileKEKProvider
) -> None:
    """ARCH-008 / PRD-002: the ablation record source never yields a
    ranking-role patient, and decrypts the payload it does yield."""
    from app.eval.ablation.records import iter_records  # noqa: PLC0415

    ranking, ablation = batch[:1], batch[1:]
    _ingest(session, ranking, crypto, DatasetRole.RANKING)
    _ingest(session, ablation, crypto, DatasetRole.ABLATION)
    ids = {p.id: p.dataset_role for p in session.execute(select(Patient)).scalars()}
    seen = list(iter_records(session, crypto))
    assert seen and all(ids[r.patient_id] == "ablation" for r in seen)
    mrns = {r.record.mrn for r in seen if r.record is not None}
    assert {m.record.mrn for m in ablation} <= mrns
    assert ranking[0].record.mrn not in mrns
