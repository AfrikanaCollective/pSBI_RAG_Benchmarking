"""Signed session tokens (HS256) carrying the user id and roles (ARCH-010).

Minted by this backend after a successful sign-in; verified on every request.
Ported from Hospital_RAG_Platform `app/auth/devjwt.py` (minting kept, the
password-less dev login dropped).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import jwt

from app.config import get_settings
from app.logging import get_logger

logger = get_logger(__name__)

ALGORITHM = "HS256"
DEFAULT_TTL = timedelta(hours=8)
PLACEHOLDER_SIGNING_KEY = "dev-only-change-me-32-bytes-minimum!!"


class TokenError(ValueError):
    """Missing, invalid or expired token."""


@dataclass(frozen=True)
class AuthContext:
    user_id: str
    roles: frozenset[str]


def mint_token(*, user_id: str, roles: frozenset[str], ttl: timedelta = DEFAULT_TTL) -> str:
    s = get_settings()
    if s.devjwt_signing_key == PLACEHOLDER_SIGNING_KEY:
        logger.warning("signing_key_is_placeholder", note="set DEVJWT_SIGNING_KEY")
    now = datetime.now(UTC)
    payload = {
        "sub": user_id,
        "iss": s.devjwt_issuer,
        "roles": sorted(roles),
        "iat": now,
        "exp": now + ttl,
    }
    return jwt.encode(payload, s.devjwt_signing_key, algorithm=ALGORITHM)


def verify_token(token: str) -> AuthContext:
    s = get_settings()
    try:
        payload = jwt.decode(
            token,
            s.devjwt_signing_key,
            algorithms=[ALGORITHM],
            issuer=s.devjwt_issuer,
            options={"require": ["sub", "roles", "exp", "iat"]},
        )
    except jwt.InvalidTokenError as exc:
        raise TokenError(f"invalid token: {exc}") from exc
    return AuthContext(user_id=payload["sub"], roles=frozenset(payload.get("roles") or []))
