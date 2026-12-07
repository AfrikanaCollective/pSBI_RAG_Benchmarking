"""GATING: audit is append-only and tamper-evident (PRD-060; ARCH-015)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

import app.audit.log as audit_log
from app.audit.log import GENESIS_HASH, canonical_row, row_hash, verify_chain, write_event
from app.db.models.audit import AuditEvent

BACKEND = Path(__file__).resolve().parents[1]
REPO = BACKEND.parent


class FakeSession:
    def __init__(self) -> None:
        self.added: list[AuditEvent] = []

    def add(self, obj: AuditEvent) -> None:
        self.added.append(obj)

    def flush(self) -> None:
        pass


def _event(i: int, prev: str) -> AuditEvent:
    e = AuditEvent(id=i, ts=datetime(2026, 1, 1, tzinfo=UTC), action="ingestion", prev_hash=prev)
    e.row_hash = row_hash({f: getattr(e, f, None) for f in audit_log.HASHED_FIELDS}, prev)
    return e


def test_row_hash_chains() -> None:
    h1 = row_hash({"action": "a"}, GENESIS_HASH)
    assert h1 == row_hash({"action": "a"}, GENESIS_HASH)
    assert row_hash({"action": "b"}, h1) != row_hash({"action": "b"}, GENESIS_HASH)


def test_canonical_row_ignores_key_order_and_session_time_zone() -> None:
    assert canonical_row({"a": 1, "b": 2}) == canonical_row({"b": 2, "a": 1})
    utc = datetime(2026, 1, 1, 12, tzinfo=UTC)
    eat = utc.astimezone(timezone(timedelta(hours=3)))
    assert canonical_row({"ts": utc}) == canonical_row({"ts": eat})


def test_write_event_chains_from_previous(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(audit_log, "_fetch_last_row_hash", lambda s: None)
    first = write_event(FakeSession(), action="ingestion")  # type: ignore[arg-type]
    assert first.prev_hash == GENESIS_HASH and first.row_hash != GENESIS_HASH
    monkeypatch.setattr(audit_log, "_fetch_last_row_hash", lambda s: "a" * 64)
    assert write_event(FakeSession(), action="ingestion").prev_hash == "a" * 64  # type: ignore[arg-type]


def test_verify_chain_detects_tampering(monkeypatch: pytest.MonkeyPatch) -> None:
    e1 = _event(1, GENESIS_HASH)
    e2 = _event(2, e1.row_hash)
    monkeypatch.setattr(audit_log, "_fetch_all_events", lambda s: [e1, e2])
    assert verify_chain(FakeSession()) == []  # type: ignore[arg-type]
    e1.outcome = "tampered"
    assert verify_chain(FakeSession()) == [1]  # type: ignore[arg-type]


def test_last_hash_read_takes_the_advisory_lock_first() -> None:
    executed: list[str] = []

    class Session:
        def execute(self, stmt: Any, params: Any = None) -> Any:
            executed.append(str(stmt))

            class R:
                def scalar_one_or_none(self) -> None:
                    return None

            return R()

    audit_log._fetch_last_row_hash(Session())  # type: ignore[arg-type]  # noqa: SLF001
    assert "pg_advisory_xact_lock" in executed[0]


def test_postgres_init_revokes_update_delete_on_audit() -> None:
    sql = (REPO / "deploy/postgres/init/01_schemas_roles.sh").read_text()
    assert "REVOKE UPDATE, DELETE, TRUNCATE ON ALL TABLES IN SCHEMA audit FROM psbi_app" in sql
    assert "GRANT SELECT, INSERT ON ALL TABLES IN SCHEMA audit TO psbi_app" in sql


def test_migration_installs_audit_and_role_triggers() -> None:
    mig = (BACKEND / "alembic/versions/0001_initial_schema.py").read_text()
    assert "BEFORE UPDATE OR DELETE ON audit.audit_event" in mig
    assert "BEFORE UPDATE ON records.patient" in mig
    assert "ENABLE ROW LEVEL SECURITY" in mig
