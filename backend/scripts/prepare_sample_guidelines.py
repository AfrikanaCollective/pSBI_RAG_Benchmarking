"""Validate the operator-supplied guideline corpus (PRD-010; ARCH-006).

Scans `SAMPLE_GUIDELINES_DIR` (default `data/excerpt_guidelines/`) for
guideline PDFs, checks each has a complete `manifest.json` entry and prints a
summary. It warns and never invents metadata. `--strict` exits non-zero on
any incomplete entry. `data/guideline_sources/` is never scanned.

Ported from Hospital_RAG_Platform `scripts/prepare_sample_guidelines.py`
without the synthetic-fixture fallback (PRD-NG-005).

    python -m scripts.prepare_sample_guidelines [--dir DIR] [--strict]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from pypdf import PdfReader

REQUIRED_MANIFEST_FIELDS = ("title", "publisher", "version_label", "effective_date", "licence")
PLACEHOLDER_TOKENS = ("TODO_CONFIRM", "TODO", "<set-me>", "")
_NAME_COLUMN_WIDTH = 62


def _is_guideline_file(p: Path) -> bool:
    return p.suffix.lower() == ".pdf"


def _page_count(pdf: Path) -> int | str:
    try:
        return len(PdfReader(str(pdf)).pages)
    except Exception:  # a corrupt/unreadable PDF degrades to "?", never crashes the tool
        return "?"


def _load_manifest(dir_: Path) -> dict:
    mf = dir_ / "manifest.json"
    if mf.exists():
        return json.loads(mf.read_text(encoding="utf-8")).get("files", {})
    return {}


def _entry_incomplete(entry: dict | None) -> list[str]:
    if not entry:
        return list(REQUIRED_MANIFEST_FIELDS)
    missing = []
    for f in REQUIRED_MANIFEST_FIELDS:
        v = str(entry.get(f, "")).strip()
        if v in PLACEHOLDER_TOKENS or v.startswith("TODO_CONFIRM"):
            missing.append(f)
    return missing


def use_real_corpus(dir_: Path, strict: bool) -> int:
    docs = sorted(p for p in dir_.iterdir() if _is_guideline_file(p))
    manifest = _load_manifest(dir_)
    print(f"[prepare-guidelines] {len(docs)} guideline document(s) in {dir_}")
    if not (dir_ / "manifest.json").exists():
        print(
            f"[prepare-guidelines] NOTE: no manifest.json — copy "
            f"{dir_ / 'manifest.example.json'} to manifest.json and fill it (ARCH-038)."
        )
    any_incomplete = False
    name_w = _NAME_COLUMN_WIDTH
    print(f"\n  {'file':<{name_w}} {'pages':>6}  {'profile':<20} {'metadata'}")
    print(f"  {'-' * name_w} {'-' * 6}  {'-' * 20} {'-' * 8}")
    for p in docs:
        entry = manifest.get(p.name)
        missing = _entry_incomplete(entry)
        pages = _page_count(p) if p.suffix.lower() == ".pdf" else "-"
        profile = (entry or {}).get("format_profile", "(detect)")
        status = "OK" if not missing else f"MISSING: {', '.join(missing)}"
        if missing:
            any_incomplete = True
        name = p.name if len(p.name) <= name_w else p.name[: name_w - 3] + "..."
        print(f"  {name:<{name_w}} {str(pages):>6}  {profile:<20} {status}")

    if any_incomplete:
        print(
            "\n[prepare-guidelines] WARNING: one or more documents have incomplete "
            "manifest metadata. Fill the fields above in manifest.json — this "
            "script will not invent them (ARCH-038)."
        )
        return 1 if strict else 0
    print("\n[prepare-guidelines] all documents have complete metadata.")
    return 0


def main(argv: list[str] | None = None) -> int:
    from app.config import get_settings  # noqa: PLC0415

    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--dir", type=Path, default=Path(get_settings().sample_guidelines_dir))
    p.add_argument("--strict", action="store_true", help="exit 1 on incomplete metadata")
    args = p.parse_args(argv)
    if not args.dir.is_dir():
        print(f"[prepare-guidelines] not a directory: {args.dir}", file=sys.stderr)
        return 2
    return use_real_corpus(args.dir, args.strict)


if __name__ == "__main__":
    sys.exit(main())
