"""Ingest CLI refusals (PRD-001, PRD-002)."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from app.ingestion.records import REQUIRED_ATTESTATION_FIELDS
from scripts.ingest_deidentified_records import main, parse_front_matter
from tests.conftest import REAL_DATASET_DIR

FIX = Path(__file__).parent / "fixtures"
REFUSED = 2


def _dataset_dir(
    tmp_path: Path, *, licence: str = "CC BY", names: str = "ranking_dataset.csv"
) -> Path:
    d = tmp_path / "ds"
    d.mkdir()
    shutil.copy(FIX / "tiny.csv", d / "ranking_dataset.csv")
    shutil.copy(FIX / "tiny_mapping.yaml", d / "field_mapping.yaml")
    fm = "\n".join(
        f"{f}: {licence if f == 'licence' else 'x'}" for f in REQUIRED_ATTESTATION_FIELDS
    )
    (d / "DATASET.md").write_text(f"---\n{fm}\n---\n# Files\n{names}\n")
    return d


def _args(
    d: Path, *extra: str, file: str = "ranking_dataset.csv", role: str = "ranking"
) -> list[str]:
    return ["--dataset-dir", str(d), "--file", file, "--role", role, *extra]


def test_refuses_without_attest_flag(tmp_path: Path) -> None:
    assert main(_args(_dataset_dir(tmp_path), "--dry-run")) == REFUSED


def test_refuses_incomplete_attestation(tmp_path: Path) -> None:
    d = _dataset_dir(tmp_path, licence="TODO_CONFIRM")
    assert main(_args(d, "--attest-deidentified", "--dry-run")) == REFUSED


def test_refuses_file_not_named_in_dataset_md(tmp_path: Path) -> None:
    d = _dataset_dir(tmp_path, names="some_other_file.csv")
    assert main(_args(d, "--attest-deidentified", "--dry-run")) == REFUSED


def test_refuses_file_role_swap(tmp_path: Path) -> None:
    d = _dataset_dir(tmp_path)
    assert main(_args(d, "--attest-deidentified", "--dry-run", role="ablation")) == REFUSED


def test_refuses_overlapping_keys_with_other_role_file(tmp_path: Path) -> None:
    """GATING (PRD-002)."""
    d = _dataset_dir(tmp_path)
    shutil.copy(d / "ranking_dataset.csv", d / "ablation_rag_dataset.csv")
    assert main(_args(d, "--attest-deidentified", "--dry-run")) == REFUSED


def test_dry_run_succeeds_on_valid_input(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    d = _dataset_dir(tmp_path)
    assert main(_args(d, "--attest-deidentified", "--dry-run")) == 0
    out = capsys.readouterr().out
    assert "3 patients" in out and "dry run" in out


def test_shipped_dataset_md_attests_both_files() -> None:
    md = REAL_DATASET_DIR / "DATASET.md"
    fm = parse_front_matter(md)
    assert all(
        f in fm and fm[f] and not fm[f].upper().startswith("TODO")
        for f in REQUIRED_ATTESTATION_FIELDS
    )
    body = md.read_text()
    assert "ranking_dataset.csv" in body and "ablation_rag_dataset.csv" in body
