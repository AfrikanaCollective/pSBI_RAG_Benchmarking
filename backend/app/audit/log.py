"""Audit writer (ARCH-015; PRD-060).

- One `audit.audit_event` per record access, retrieval, generation, rating,
  registration decision, chunk confirmation, ingestion, config change and
  sign-in.
- INSERT only: the app role has no UPDATE/DELETE on `audit`, and a trigger
  rejects both for every role (initial migration).
- `prev_hash` / `row_hash` chain for tamper evidence. A transaction-scoped
  advisory lock serialises read-last-hash + insert so concurrent writers
  cannot fork the chain (HRP#95).
- Free text is stored encrypted; plaintext hashes allow correlation.

`_fetch_last_row_hash` / `_fetch_all_events` are the only DB touch points,
so the hashing logic is testable with a fake session.

Ported from Hospital_RAG_Platform `app/audit/log.py`; the
`conversation_id`/`query_*`/`grounding_summary` columns are kept generic
(`subject_id`, `text_enc`, `text_hash`, `detail`) because there is no live
query path in this study.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import select, text

from app.db.models.audit import AuditEvent

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

GENESIS_HASH = "0" * 64

# Every column except id and the chain columns themselves.
HASHED_FIELDS = (
    "ts",
    "actor_id",
    "actor_role",
    "purpose",
    "action",
    "subject_type",
    "subject_id",
    "patient_id",
    "text_enc",
    "text_hash",
    "model_id",
    "outcome",
    "detail",
)

# Fixed key for the audit-chain advisory lock. Never change it.
CHAIN_LOCK_KEY = 0x4155_4449_544C_4F47  # "AUDITLOG"

_MAX_QUERY_LIMIT = 200


def canonical_row(fields: dict[str, Any]) -> str:
    def _default(v: Any) -> str:
        if isinstance(v, bytes):
            return v.hex()
        if isinstance(v, datetime) and v.tzinfo is not None:
            # Same instant hashes the same whatever the session time zone.
            return v.astimezone(UTC).isoformat()
        return str(v)

    return json.dumps(fields, sort_keys=True, separators=(",", ":"), default=_default)


def row_hash(fields: dict[str, Any], prev_hash: str) -> str:
    return hashlib.sha256((prev_hash + canonical_row(fields)).encode("utf-8")).hexdigest()


def _row_fields(event: AuditEvent) -> dict[str, Any]:
    return {f: getattr(event, f) for f in HASHED_FIELDS}


def _fetch_last_row_hash(session: Session) -> str | None:
    session.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": CHAIN_LOCK_KEY})
    return session.execute(
        select(AuditEvent.row_hash).order_by(AuditEvent.id.desc()).limit(1)
    ).scalar_one_or_none()


def _fetch_all_events(session: Session) -> list[AuditEvent]:
    return list(session.execute(select(AuditEvent).order_by(AuditEvent.id.asc())).scalars().all())


def write_event(
    session: Session,
    *,
    action: str,
    actor_id: uuid.UUID | None = None,
    actor_role: str | None = None,
    purpose: str | None = None,
    subject_type: str | None = None,
    subject_id: str | None = None,
    patient_id: uuid.UUID | None = None,
    text_enc: bytes | None = None,
    text_hash: str | None = None,
    model_id: str | None = None,
    outcome: str | None = None,
    detail: dict[str, Any] | None = None,
) -> AuditEvent:
    """Append one audit row chained to the previous one. Never use this to
    correct a past row; write a new corrective event instead."""
    prev_hash = _fetch_last_row_hash(session) or GENESIS_HASH
    event = AuditEvent(
        ts=datetime.now(UTC),  # microsecond precision, as Postgres stores it
        actor_id=actor_id,
        actor_role=actor_role,
        purpose=purpose,
        action=action,
        subject_type=subject_type,
        subject_id=subject_id,
        patient_id=patient_id,
        text_enc=text_enc,
        text_hash=text_hash,
        model_id=model_id,
        outcome=outcome,
        detail=detail,
        prev_hash=prev_hash,
        row_hash=GENESIS_HASH,
    )
    event.row_hash = row_hash(_row_fields(event), prev_hash)
    session.add(event)
    session.flush()
    return event


def query_events(
    session: Session,
    *,
    action: str | None = None,
    patient_id: uuid.UUID | None = None,
    actor_id: uuid.UUID | None = None,
    limit: int = 50,
) -> list[AuditEvent]:
    """Most recent first; `limit` capped at 200."""
    stmt = select(AuditEvent).order_by(AuditEvent.id.desc()).limit(min(limit, _MAX_QUERY_LIMIT))
    if action is not None:
        stmt = stmt.where(AuditEvent.action == action)
    if patient_id is not None:
        stmt = stmt.where(AuditEvent.patient_id == patient_id)
    if actor_id is not None:
        stmt = stmt.where(AuditEvent.actor_id == actor_id)
    return list(session.execute(stmt).scalars().all())


def verify_chain(session: Session) -> list[int]:
    """Ids of rows where the chain is broken (empty list = intact)."""
    broken: list[int] = []
    prev = GENESIS_HASH
    for row in _fetch_all_events(session):
        if row.prev_hash != prev or row.row_hash != row_hash(_row_fields(row), prev):
            broken.append(row.id)
        prev = row.row_hash
    return broken
