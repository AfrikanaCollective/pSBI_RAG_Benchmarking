"""Health / readiness."""

from __future__ import annotations

from fastapi import APIRouter
from sqlalchemy import text

from app.config import get_settings, is_placeholder

router = APIRouter(tags=["health"])


@router.get("/healthz")
async def healthz() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/readyz")
def readyz() -> dict[str, object]:
    """Database reachability plus model-config flags (no secrets, no PHI)."""
    from app.db.session import get_engine  # noqa: PLC0415 - avoid engine at import

    s = get_settings()
    try:
        with get_engine().connect() as conn:
            conn.execute(text("SELECT 1"))
        db = "ok"
    except Exception:  # noqa: BLE001 - readiness reports, never raises
        db = "unavailable"
    return {
        "status": "ok" if db == "ok" else "degraded",
        "database": db,
        "model_id_placeholder": is_placeholder(s.model_id),
        "model_id_verified": s.model_id_verified,
        "embedding_backend": s.embedding_backend,
    }
