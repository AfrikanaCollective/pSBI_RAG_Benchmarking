"""Shared FastAPI dependencies (ARCH-010, ARCH-015).

- `get_db`: one session per request; commits on success, rolls back on error.
- `current_principal`: caller from `Authorization: Bearer <token>`; 401 if
  missing or invalid. There is no unauthenticated fallback.
- `require_role(...)`: 403 unless the caller holds one of the roles.

Ported from Hospital_RAG_Platform `app/api/deps.py` (patient-scoped session
and purpose-of-use arrive with the phases that read patient records).
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field

from fastapi import Depends, Header, HTTPException, status
from sqlalchemy.orm import Session

from app.auth.tokens import TokenError, verify_token
from app.db.session import session_scope

_WWW_AUTHENTICATE = {"WWW-Authenticate": "Bearer"}


@dataclass(frozen=True)
class Principal:
    user_id: str
    roles: frozenset[str] = field(default_factory=frozenset)

    @property
    def uuid(self) -> uuid.UUID:
        return uuid.UUID(self.user_id)


def get_db() -> Iterator[Session]:
    with session_scope() as session:
        yield session


def current_principal(authorization: str | None = Header(default=None)) -> Principal:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED, "missing bearer token", headers=_WWW_AUTHENTICATE
        )
    try:
        ctx = verify_token(authorization.split(" ", 1)[1].strip())
    except TokenError as exc:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED, "invalid or expired token", headers=_WWW_AUTHENTICATE
        ) from exc
    return Principal(user_id=ctx.user_id, roles=ctx.roles)


def require_role(*allowed: str) -> Callable[..., Principal]:
    def _guard(principal: Principal = Depends(current_principal)) -> Principal:
        if not principal.roles.intersection(allowed):
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"requires one of: {allowed}")
        return principal

    return _guard
