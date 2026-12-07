"""Shared retrieval types (ARCH-007).

`RetrievalItem` moved here from the predecessor's `app/agents/state.py` so
retrieval does not depend on the agent layer (Phase 5 imports it from here).
"""

from __future__ import annotations

from typing import Any, TypedDict


class RetrievalItem(TypedDict):
    chunk_id: str
    score: float
    section_path: str | None
    section_number: str | None
    page_start: int
    page_end: int
    char_start: int
    char_end: int
    document_id: str
    document_title: str
    document_version_id: str
    version_label: str
    effective_date: str | None
    version_status: str
    chunk_type: str
    text: str
    heading: str | None
    meta: dict[str, Any]
