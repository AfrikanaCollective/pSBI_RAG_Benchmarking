"""Health endpoints, and no live query route (PRD-NG-001)."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import create_app


def test_healthz() -> None:
    with TestClient(create_app()) as client:
        assert client.get("/healthz").json() == {"status": "ok"}
        assert client.get("/api/healthz").json() == {"status": "ok"}


def test_no_query_endpoint_exists() -> None:
    # FastAPI mounts included routers lazily; the OpenAPI schema lists them all.
    paths = set(create_app().openapi()["paths"])
    assert "/api/readyz" in paths
    assert not any("query" in p for p in paths)
