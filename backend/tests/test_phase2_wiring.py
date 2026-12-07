"""Phase 2 wiring: vision flags, worker tasks, manifest-only ingestion,
admin-only corpus changes (PRD-010..013; ARCH-006, ARCH-010)."""

from __future__ import annotations

from pathlib import Path

from app.config import Settings
from app.main import create_app

REPO = Path(__file__).resolve().parents[2]


def test_vision_transcription_needs_a_configured_model() -> None:
    s = Settings(_env_file=None, ingest_vlm_tables="on")  # type: ignore[call-arg]
    assert s.vision_enabled is False  # placeholder model id
    s = Settings(_env_file=None, ingest_vlm_tables="on", vision_model_id="m")  # type: ignore[call-arg]
    assert s.vision_enabled is True and s.vision_prose_enabled is True
    s = Settings(_env_file=None, ingest_vlm_tables="off", vision_model_id="m")  # type: ignore[call-arg]
    assert s.vision_enabled is False and s.vision_prose_enabled is True


def test_vlm_tables_accepts_only_off_or_on() -> None:
    import pytest
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        Settings(_env_file=None, ingest_vlm_tables="ocr_only")  # type: ignore[call-arg]


def test_worker_registers_the_ingestion_task() -> None:
    from app.worker import celery_app

    celery_app.loader.import_default_modules()
    assert "ingestion.process_document" in celery_app.tasks


def _paths() -> dict[str, set[str]]:
    # FastAPI mounts included routers lazily; the OpenAPI schema lists them all.
    return {p: set(v) for p, v in create_app().openapi()["paths"].items()}


def test_there_is_no_upload_or_query_endpoint() -> None:
    paths = _paths()
    assert "/api/corpus/review-queue" in paths  # the enumeration really sees routes
    assert not any(p.startswith("/api/ingest") or "query" in p for p in paths)


def test_every_corpus_write_route_refuses_a_reviewer() -> None:
    import uuid

    from fastapi.testclient import TestClient

    from app.auth.tokens import mint_token

    client = TestClient(create_app())
    token = mint_token(user_id=str(uuid.uuid4()), roles=frozenset({"reviewer"}))
    some_id = str(uuid.uuid4())
    posts = [p for p, methods in _paths().items() if "post" in methods and "/corpus/" in p]
    assert posts
    for path in posts:
        url = path.replace("{version_id}", some_id).replace("{chunk_id}", some_id)
        r = client.post(
            url, json={"decision": "confirmed"}, headers={"Authorization": f"Bearer {token}"}
        )
        assert r.status_code == 403, path


def test_real_manifest_is_complete() -> None:
    from scripts.prepare_sample_guidelines import main

    d = REPO / "data/excerpt_guidelines"
    if (d / "manifest.json").exists():
        assert main(["--dir", str(d), "--strict"]) == 0
