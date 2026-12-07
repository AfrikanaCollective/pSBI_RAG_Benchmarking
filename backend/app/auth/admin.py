"""`.env` admin sign-in (ARCH-010).

One administrator, configured by `ADMIN_USERNAME` / `ADMIN_PASSWORD`; empty
values disable it. Both fields are compared in constant time. The admin's
user id is a stable UUID derived from the username, so audit rows stay
attributable without an `iam.user` table (added in Phase 6).

Logic from Hospital_RAG_Platform `app/auth/accounts.py:sign_in_admin`.
"""

from __future__ import annotations

import hmac
import uuid

from app.config import get_settings

_ADMIN_NAMESPACE = uuid.UUID("2f0a6c55-6f3e-4c1b-9d55-2a0f4f8c7b10")


class AdminSignInError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


def admin_user_id(username: str) -> uuid.UUID:
    return uuid.uuid5(_ADMIN_NAMESPACE, username.strip().lower())


def check_admin_credentials(username: str, password: str) -> uuid.UUID:
    s = get_settings()
    if not s.admin_username or not s.admin_password:
        raise AdminSignInError(503, "admin sign-in is not configured (ADMIN_USERNAME / PASSWORD)")
    user_ok = hmac.compare_digest(username.encode(), s.admin_username.encode())
    pass_ok = hmac.compare_digest(password.encode(), s.admin_password.encode())
    if not (user_ok and pass_ok):
        raise AdminSignInError(401, "username or password is incorrect")
    return admin_user_id(s.admin_username)
