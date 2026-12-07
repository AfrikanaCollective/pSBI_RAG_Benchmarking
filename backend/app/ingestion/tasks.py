"""Celery ingestion task: parse -> chunk -> hold/exclude -> embed -> persist
(PRD-010..013; ARCH-006).

`document` / `document_version` rows exist before this runs
(`app.ingestion.documents`). The manifest entry for the file supplies
`source_pages` (page remap to the full publication), `text_corrections`,
`boilerplate_patterns`, `flowchart_attestations`, `table_sources`,
`table_max_tokens` and `exclude_sections`. `topic_tags` is passed as a task
argument (HRP#58). Below `INGEST_MIN_PARSE_QUALITY` every chunk is held.

Ported from Hospital_RAG_Platform `app/ingestion/tasks.py`; the
unimplemented record-batch and re-embed stubs were dropped.
"""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import TYPE_CHECKING

from app.config import get_settings
from app.db.models.corpus import Chunk, Document, DocumentVersion
from app.db.session import session_scope
from app.ingestion.chunk_persistence import persist_chunks
from app.ingestion.chunking import chunk_document
from app.ingestion.embed import embed_texts
from app.ingestion.layout.pipeline import parse_with_layout
from app.ingestion.page_provenance import (
    apply_source_pages,
    load_manifest_entry,
    load_source_pages,
)
from app.ingestion.pdf_parse import parse_document
from app.ingestion.review import exclude_sections, hold_low_quality_chunks, load_exclude_sections
from app.retrieval.vectorstore import VectorStore, default_vectorstore
from app.worker import celery_app

if TYPE_CHECKING:
    from sqlalchemy.orm import Session


def _run_process_document(
    session: Session,
    document_version_id: str,
    *,
    topic_tags: list[str] | None = None,
    vectorstore: VectorStore | None = None,
) -> list[Chunk]:
    version = session.get(DocumentVersion, uuid.UUID(document_version_id))
    if version is None:
        raise ValueError(f"document_version {document_version_id!r} not found")
    document = session.get(Document, version.document_id)
    if document is None or not document.source_uri:
        raise ValueError(f"document {version.document_id} has no source_uri to parse")

    settings = get_settings()
    filename = Path(document.source_uri).name
    manifest_entry = load_manifest_entry(settings.sample_guidelines_dir, filename)
    if settings.ingest_parser == "layout":
        parsed = parse_with_layout(document.source_uri, manifest_entry)
    else:
        parsed = parse_document(document.source_uri)
    source_pages = load_source_pages(settings.sample_guidelines_dir, filename)
    if source_pages is not None:
        apply_source_pages(parsed, source_pages)
    version.page_count = parsed.page_count
    version.parse_quality = parsed.parse_quality
    version.parser_version = parsed.parser_version or "pypdf"
    version.parse_report = parsed.parse_report or None

    format_profile = version.format_profile or "narrative"
    chunk_dicts = chunk_document(parsed, format_profile=format_profile)
    hold_low_quality_chunks(chunk_dicts, parsed.parse_quality, settings.ingest_min_parse_quality)
    # Non-recommendation sections never reach retrieval (DEVIATIONS.md #251).
    exclude_sections(chunk_dicts, load_exclude_sections(manifest_entry))

    store = vectorstore or default_vectorstore()
    dense_dim = len(embed_texts(["dimension probe"])[0])
    store.ensure_collection(dense_dim=dense_dim)

    rows = persist_chunks(
        session,
        store,
        document_version_id=version.id,
        document_id=document.id,
        document_title=document.title,
        version_label=version.version_label,
        effective_date=version.effective_date,
        chunk_dicts=chunk_dicts,
        document_topic_tags=topic_tags or [],
    )
    # A new version may have superseded an older one (ARCH §5.1 step 6).
    # Retrieval filters on the Qdrant payload, which supersession never
    # updated before (DEVIATIONS.md #215), so push the status there too.
    superseded_id = getattr(version, "supersedes_id", None)
    if superseded_id is not None:
        store.set_payload_by_version(str(superseded_id), {"status": "superseded"})
    return rows


@celery_app.task(name="ingestion.process_document")
def process_document(document_version_id: str, topic_tags: list[str] | None = None) -> None:
    """parse -> chunk -> embed -> upsert Qdrant -> persist chunk rows (ARCH §5.1)."""
    with session_scope() as session:
        _run_process_document(session, document_version_id, topic_tags=topic_tags)
