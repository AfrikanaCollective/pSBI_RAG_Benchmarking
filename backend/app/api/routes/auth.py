"""Sign-in routes (ARCH-010).

POST /auth/admin/login   `.env` admin -> session token (rate-limited, audited)
GET  /auth/me            the caller's id and roles

Reviewer sign-in, consent and registration are added in Phase 6. Rate
limiting and audit logic from Hospital_RAG_Platform `app/api/routes/auth.py`.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.deps import Principal, current_principal, get_db
from app.audit.log import write_event
from app.auth.admin import AdminSignInError, check_admin_credentials
from app.auth.rate_limit import SignInLimiter, account_key, get_signin_limiter
from app.auth.tokens import mint_token

router = APIRouter(prefix="/auth", tags=["auth"])


class AdminLoginRequest(BaseModel):
    username: str
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    roles: list[str]


class MeResponse(BaseModel):
    user_id: str
    roles: list[str]


def _client_ip(request: Request) -> str | None:
    # nginx sets X-Real-IP; fall back to the socket peer.
    return request.headers.get("x-real-ip") or (request.client.host if request.client else None)


def _audit_login(session: Session, outcome: str, actor_id: object = None) -> None:
    write_event(
        session,
        action="login",
        actor_id=actor_id,  # type: ignore[arg-type]
        actor_role="admin",
        outcome=outcome,
        detail={"provider": "admin"},
    )


@router.post("/admin/login", response_model=TokenResponse)
def admin_login(
    body: AdminLoginRequest,
    request: Request,
    session: Session = Depends(get_db),
    limiter: SignInLimiter = Depends(get_signin_limiter),
) -> TokenResponse:
    # One counter whatever username is typed, so guessing names doesn't reset it.
    account = account_key("admin", "admin")
    ip = _client_ip(request)
    wait = limiter.retry_after(account, ip)
    if wait is not None:
        _audit_login(session, "rate_limited")
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "too many failed sign-in attempts; try again later",
            headers={"Retry-After": str(wait)},
        )
    try:
        user_id = check_admin_credentials(body.username, body.password)
    except AdminSignInError as exc:
        if exc.status == status.HTTP_401_UNAUTHORIZED:
            limiter.failed(account, ip)
            _audit_login(session, "denied")
            session.commit()  # keep the denial in the audit log despite the error
        raise HTTPException(exc.status, exc.message) from exc
    limiter.succeeded(account)
    _audit_login(session, "issued", user_id)
    roles = frozenset({"admin"})
    return TokenResponse(
        access_token=mint_token(user_id=str(user_id), roles=roles), roles=sorted(roles)
    )


@router.get("/me", response_model=MeResponse)
def me(principal: Principal = Depends(current_principal)) -> MeResponse:
    return MeResponse(user_id=principal.user_id, roles=sorted(principal.roles))
