"""FastAPI application factory (ARCH-001).

Serves only the reviewer and admin UIs; there is no live question-answering
endpoint (PRD-NG-001).
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.middleware import RequestContextMiddleware
from app.api.router import api_router
from app.config import get_settings
from app.logging import configure_logging, get_logger

logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    configure_logging(settings.log_level)
    settings.validate_model_config(require_generation=False)
    settings.validate_gateway_transport()
    logger.info("startup", app_env=settings.app_env)
    yield
    logger.info("shutdown")


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="pSBI RAG study platform API",
        version="0.1.0",
        description=(
            "Study platform for retrieval-augmented generation over pSBI guidelines. "
            "Not a clinical decision support system; no live question answering."
        ),
        docs_url=f"{settings.api_base_path}/docs",
        openapi_url=f"{settings.api_base_path}/openapi.json",
        lifespan=lifespan,
    )
    app.add_middleware(RequestContextMiddleware)
    app.include_router(api_router, prefix=settings.api_base_path)

    @app.get("/healthz", include_in_schema=False)
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app()
