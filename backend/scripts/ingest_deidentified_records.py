"""Ingest one attested de-identified dataset file for one study role
(PRD-001..005; ARCH-005).

Refuses unless ALL of these hold:
- `--attest-deidentified` is passed;
- `DATASET.md` front matter is a complete attestation and its body names the
  file being ingested (the attestation must cover it);
- `--file` is the file configured for `--role`
  (`RANKING_DATASET_FILE` / `ABLATION_DATASET_FILE`), so the two datasets
  cannot be swapped;
- the file shares no patient key with the other role's file, if that file is
  present (the database check in `ingest_records` covers the rest).

`--dry-run` maps and validates every record and prints counts without
touching the database. No plaintext copy of the data is ever written
(DEVIATIONS.md #30).

Usage (inside the api container):
    python -m scripts.ingest_deidentified_records \\
      --dataset-dir /app/data/patient_records/deidentified/cin_newborn_records \\
      --file ranking_dataset.csv --role ranking --attest-deidentified [--dry-run]

Ported from Hospital_RAG_Platform `scripts/ingest_deidentified_records.py`.
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from collections.abc import Iterator
from pathlib import Path

import yaml

from app.config import get_settings
from app.ingestion.eav import EavFormatError, read_keys
from app.ingestion.records import DatasetAttestation, guard_provenance
from app.ingestion.sources import FileEavSource
from app.schemas.enums import DatasetRole

EXIT_REFUSED = 2


def parse_front_matter(md_path: Path) -> dict[str, str]:
    """YAML front matter of a `--- ... ---` fenced block."""
    text = md_path.read_text(encoding="utf-8")
    if not text.startswith("---"):
        return {}
    _, _, rest = text.partition("---")
    fm, _, _ = rest.partition("\n---")
    data = yaml.safe_load(fm) or {}
    return {k: ("" if v is None else str(v)) for k, v in data.items()}


def _refuse(msg: str) -> int:
    print(f"[ingest-deid] refused: {msg}", file=sys.stderr)
    return EXIT_REFUSED


def _problems(
    args: argparse.Namespace, role: DatasetRole, csv_path: Path, mapping_path: Path, md: Path
) -> Iterator[str]:
    """Yield refusal reasons in order; the caller stops at the first."""
    settings = get_settings()
    if not args.attest_deidentified:
        yield "pass --attest-deidentified to confirm the DATASET.md attestation"
    missing_files = [str(p) for p in (csv_path, mapping_path, md) if not p.exists()]
    if missing_files:
        yield f"missing required file(s): {missing_files}"
        return
    expected = settings.dataset_file_for_role(role)
    if args.file != expected:
        yield f"role {role.value!r} may only ingest {expected!r}, not {args.file!r}"
    if missing := DatasetAttestation(values=parse_front_matter(md)).missing_fields():
        yield f"DATASET.md attestation incomplete; fill: {missing}"
    if args.file not in md.read_text(encoding="utf-8"):
        yield f"DATASET.md does not name {args.file!r}; the attestation must cover it"
    other = DatasetRole.ABLATION if role is DatasetRole.RANKING else DatasetRole.RANKING
    other_path = csv_path.parent / settings.dataset_file_for_role(other)
    if not other_path.exists():
        print(f"[ingest-deid] note: {other_path.name} not present; cross-file check skipped")
    elif overlap := read_keys(csv_path) & read_keys(other_path):
        yield f"{len(overlap)} patient key(s) appear in both {args.file} and {other_path.name}"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("--dataset-dir", type=Path, required=True)
    p.add_argument("--file", required=True, help="CSV file name inside --dataset-dir")
    p.add_argument("--role", required=True, choices=[r.value for r in DatasetRole])
    p.add_argument("--mapping", type=Path, default=None)
    p.add_argument("--dataset-md", type=Path, default=None)
    p.add_argument("--attest-deidentified", action="store_true")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--limit", type=int, default=None)
    args = p.parse_args(argv)

    role = DatasetRole(args.role)
    d: Path = args.dataset_dir
    csv_path = d / args.file
    mapping_path = args.mapping or d / "field_mapping.yaml"
    dataset_md = args.dataset_md or d / "DATASET.md"

    if (
        problem := next(_problems(args, role, csv_path, mapping_path, dataset_md), None)
    ) is not None:
        return _refuse(problem)
    attestation = DatasetAttestation(values=parse_front_matter(dataset_md))

    src = FileEavSource(csv_path, mapping_path)
    desc = src.describe()
    guard_provenance(desc.provenance, attestation)
    try:
        records = list(src.iter_records(limit=args.limit))
    except EavFormatError as exc:
        return _refuse(str(exc))

    strata = Counter(m.labels.triage_stratum or "<unrecorded>" for m in records)
    print(
        f"[ingest-deid] {desc.dataset_id} / {args.file} -> role {role.value}: "
        f"{len(records)} patients; by triage_stratum: {dict(sorted(strata.items()))}"
    )
    if args.dry_run:
        print("[ingest-deid] dry run: nothing written.")
        return 0

    from app.db.session import session_scope  # noqa: PLC0415 - DB only when persisting
    from app.ingestion.records import ingest_records  # noqa: PLC0415

    with session_scope() as session:
        summary = ingest_records(
            session,
            records,
            declared_provenance=desc.provenance,
            dataset_id=desc.dataset_id,
            role=role,
            attestation=attestation,
        )
    print(
        f"[ingest-deid] persisted: {summary.patients_created} new patients, "
        f"{summary.snapshots_inserted} snapshots, {summary.unchanged} unchanged "
        f"(batch {summary.batch_id})."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
