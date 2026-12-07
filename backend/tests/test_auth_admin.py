"""Admin sign-in, tokens and role guards (ARCH-010, ARCH-015)."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

import app.api.routes.auth as auth_routes
from app.api.deps import get_db
from app.auth.rate_limit import MemoryCounter, SignInLimiter, SignInLimits, get_signin_limiter
from app.auth.tokens import TokenError, mint_token, verify_token
from app.config import get_settings
from app.main import create_app


class FakeSession:
    def commit(self) -> None:
        pass


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[TestClient, list[dict[str, Any]]]]:
    monkeypatch.setenv("ADMIN_USERNAME", "admin@example.org")
    monkeypatch.setenv("ADMIN_PASSWORD", "correct horse")
    get_settings.cache_clear()
    events: list[dict[str, Any]] = []
    monkeypatch.setattr(auth_routes, "write_event", lambda s, **kw: events.append(kw))
    app = create_app()
    app.dependency_overrides[get_db] = FakeSession
    limiter = SignInLimiter(
        MemoryCounter(), SignInLimits(max_per_account=2, max_per_ip=10, window_seconds=60)
    )
    app.dependency_overrides[get_signin_limiter] = lambda: limiter
    yield TestClient(app), events
    get_settings.cache_clear()


def _login(c: TestClient, password: str) -> Any:
    return c.post(
        "/api/auth/admin/login", json={"username": "admin@example.org", "password": password}
    )


def test_correct_credentials_issue_an_admin_token(client: tuple[TestClient, list]) -> None:
    c, events = client
    r = _login(c, "correct horse")
    assert r.status_code == 200 and r.json()["roles"] == ["admin"]
    me = c.get("/api/auth/me", headers={"Authorization": f"Bearer {r.json()['access_token']}"})
    assert me.json()["roles"] == ["admin"]
    assert events[-1]["outcome"] == "issued"


def test_wrong_password_is_401_audited_and_rate_limited(client: tuple[TestClient, list]) -> None:
    c, events = client
    assert _login(c, "nope").status_code == 401
    assert _login(c, "nope").status_code == 401
    assert _login(c, "correct horse").status_code == 429  # locked, password not checked
    assert [e["outcome"] for e in events] == ["denied", "denied", "rate_limited"]


def test_unconfigured_admin_is_503(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.auth.admin import AdminSignInError, check_admin_credentials

    monkeypatch.setenv("ADMIN_USERNAME", "")
    get_settings.cache_clear()
    with pytest.raises(AdminSignInError) as exc:
        check_admin_credentials("a", "b")
    assert exc.value.status == 503
    get_settings.cache_clear()


def test_token_round_trip_and_tampering() -> None:
    token = mint_token(user_id="u1", roles=frozenset({"admin"}))
    assert verify_token(token).roles == frozenset({"admin"})
    with pytest.raises(TokenError):
        verify_token(token[:-2] + "xx")


def test_corpus_routes_need_a_token_and_the_right_role() -> None:
    c = TestClient(create_app())
    assert c.get("/api/corpus/review-queue").status_code == 401
    reviewer = mint_token(user_id="u2", roles=frozenset({"reviewer"}))
    r = c.get("/api/corpus/review-queue", headers={"Authorization": f"Bearer {reviewer}"})
    assert r.status_code == 403
