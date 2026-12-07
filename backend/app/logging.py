"""Structured logging with PHI redaction (PRD-061, ARCH-015).

Application logs must not contain PHI. Values under known-sensitive keys are
replaced before rendering. Audit records go through `app.audit.log`, never
through this logger.

Ported from Hospital_RAG_Platform `app/logging.py`.
"""

from __future__ import annotations

import logging
from collections.abc import MutableMapping
from typing import Any

import structlog

_SENSITIVE_KEYS = frozenset(
    {
        "payload",
        "record",
        "records",
        "mrn",
        "patient_record",
        "answer_text",
        "query_text",
        "content",
        "prompt",
        "completion",
        "field_values",
        "reason",
        "triage_category",
        "triage_stratum",
    }
)


def redact(
    _logger: Any, _method: str, event_dict: MutableMapping[str, Any]
) -> MutableMapping[str, Any]:
    for key in list(event_dict):
        if key.lower() in _SENSITIVE_KEYS:
            event_dict[key] = "<redacted:phi>"
    return event_dict


def configure_logging(level: str = "INFO") -> None:
    lvl = getattr(logging, level.upper(), logging.INFO)
    logging.basicConfig(level=lvl, format="%(message)s")
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            redact,
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(lvl),
    )


def get_logger(name: str | None = None) -> Any:
    return structlog.get_logger(name)
