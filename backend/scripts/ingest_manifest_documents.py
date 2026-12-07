"""Ingest every complete manifest entry in SAMPLE_GUIDELINES_DIR (PRD-010; ARCH-006).

This is the only guideline ingestion path (there is no upload endpoint,
DEVIATIONS.md #38): metadata comes straight from `manifest.json`, so the
corpus is reproducible from the files plus the manifest. Each document is
created/superseded by `create_or_supersede_document_version` (a no-op when
its `content_sha256` is already ingested) and processed synchronously by
`app.ingestion.tasks._run_process_document`, in its own transaction
(Qdrant upserts are not transactional with Postgres). Incomplete entries are
skipped with a warning, never ingested with invented metadata.

Ported from Hospital_RAG_Platform `scripts/ingest_manifest_documents.py`.

    python -m scripts.ingest_manifest_documents [--dir DIR] [--only FILE] [--dry-run]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import date
from pathlib import Path

from app.audit.log import write_event
from app.config import get_settings
from app.db.session import session_scope
from app.ingestion.documents import DocumentMetadata, create_or_supersede_document_version
from app.ingestion.tasks import _run_process_document
from scripts.prepare_sample_guidelines import _entry_incomplete


def _load_manifest(dir_: Path) -> dict:
    mf = dir_ / "manifest.json"
    if not mf.exists():
        return {}
    return json.loads(mf.read_text(encoding="utf-8")).get("files", {})


def _build_metadata(path: Path, entry: dict) -> DocumentMetadata:
    raw_date = entry.get("effective_date")
    effective_date = date.fromisoformat(raw_date) if raw_date else None
    return DocumentMetadata(
        title=entry["title"],
        publisher=entry.get("publisher"),
        external_ref=entry.get("external_ref"),
        source_uri=str(path),
        licence=entry.get("licence"),
        version_label=entry["version_label"],
        effective_date=effective_date,
        topic_tags=entry.get("topic_tags", []),
        format_profile=entry.get("format_profile"),
    )


def ingest_all(dir_: Path, *, dry_run: bool = False, only: str | None = None) -> int:
    manifest = _load_manifest(dir_)
    if not manifest:
        print(f"[ingest] no manifest.json (or no files) in {dir_}", file=sys.stderr)
        return 1

    ingested = 0
    for filename, entry in manifest.items():
        if only is not None and filename != only:
            continue
        path = dir_ / filename
        if not path.exists():
            print(f"[ingest] SKIP {filename!r}: not found on disk", file=sys.stderr)
            continue
        missing = _entry_incomplete(entry)
        if missing:
            print(f"[ingest] SKIP {filename!r}: incomplete manifest ({', '.join(missing)})")
            continue

        content_sha256 = hashlib.sha256(path.read_bytes()).hexdigest()
        meta = _build_metadata(path, entry)

        if dry_run:
            print(f"[ingest] would process {filename!r} (sha256={content_sha256[:12]}...)")
            continue

        with session_scope() as session:
            version, created = create_or_supersede_document_version(
                session, meta, content_sha256=content_sha256
            )
            if not created:
                print(f"[ingest] SKIP {filename!r}: already ingested (content_sha256 matches)")
                continue
            rows = _run_process_document(session, str(version.id), topic_tags=meta.topic_tags)
            write_event(
                session,
                action="ingestion",
                actor_role="service",
                subject_type="document_version",
                subject_id=str(version.id),
                outcome="ok",
                detail={
                    "file": filename,
                    "content_sha256": content_sha256,
                    "chunks": len(rows),
                    "held": sum(
                        1 for r in rows if (r.meta or {}).get("review_status") == "pending"
                    ),
                    "excluded": sum(
                        1 for r in rows if (r.meta or {}).get("review_status") == "excluded"
                    ),
                },
            )
            print(
                f"[ingest] {filename!r}: {len(rows)} chunk(s) persisted "
                f"(document_version={version.id})"
            )
            ingested += 1

    print(f"[ingest] {'would ingest' if dry_run else 'ingested'} {ingested} new document(s)")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dir", type=Path, default=Path(get_settings().sample_guidelines_dir))
    parser.add_argument(
        "--dry-run", action="store_true", help="print what would be ingested, commit nothing"
    )
    parser.add_argument("--only", default=None, help="ingest just this manifest file name")
    args = parser.parse_args(argv)
    return ingest_all(args.dir, dry_run=args.dry_run, only=args.only)


if __name__ == "__main__":
    sys.exit(main())
