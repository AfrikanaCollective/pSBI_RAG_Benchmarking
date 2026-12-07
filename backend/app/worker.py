"""Celery application (ARCH-002).

Task modules are registered as their phases land (guideline ingestion in
Phase 2, ablation in Phase 4, generation in Phase 5, IRR in Phase 6).
"""

from __future__ import annotations

from celery import Celery

from app.config import get_settings

_settings = get_settings()

celery_app = Celery(
    "psbi_rag",
    broker=_settings.celery_broker_url,
    backend=_settings.celery_result_backend,
    include=["app.ingestion.tasks"],
)

celery_app.conf.update(
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    task_track_started=True,
    worker_prefetch_multiplier=1,
)
