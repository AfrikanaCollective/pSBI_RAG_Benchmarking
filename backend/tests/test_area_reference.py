"""Attested per-area gold sets (ARCH-008; PRD-032). Ported from
Hospital_RAG_Platform `tests/test_area_reference.py` (loader and resolver)."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from app.eval.ablation.areas import AREA_ORDER
from app.eval.ablation.reference import (
    AreaReferenceNotAttested,
    AreaReferenceUnresolved,
    chunk_text_sha256,
    load_area_reference_sets,
    resolve_reference_sets,
)

H = {area: chunk_text_sha256(f"passage for {area}") for area in AREA_ORDER}


def _write(tmp_path: Path, **overrides) -> Path:
    body = {
        "attested_by": "Timothy Tuti",
        "attested_role": "Primary Investigator",
        "attested_date": "2026-10-21",
        "areas": {
            area: {
                "passages": [
                    {"include": True, "text_sha256": H[area]},
                    {"include": False, "text_sha256": chunk_text_sha256("noise")},
                ]
            }
            for area in AREA_ORDER
        },
    }
    body.update(overrides)
    path = tmp_path / "area_reference_sets.yaml"
    path.write_text(yaml.safe_dump(body))
    return path


def test_an_attested_file_loads_only_included_passages(tmp_path: Path) -> None:
    sets = load_area_reference_sets(_write(tmp_path))
    assert sets.passages == {area: frozenset({H[area]}) for area in AREA_ORDER}
    assert len(sets.sha256) == 64


@pytest.mark.parametrize("field", ["attested_by", "attested_role", "attested_date"])
def test_a_placeholder_attestation_fails_closed(tmp_path: Path, field: str) -> None:
    with pytest.raises(AreaReferenceNotAttested):
        load_area_reference_sets(_write(tmp_path, **{field: "TODO_CONFIRM"}))


def test_missing_file_area_or_included_passage_fails_closed(tmp_path: Path) -> None:
    with pytest.raises(AreaReferenceNotAttested):
        load_area_reference_sets(tmp_path / "absent.yaml")
    with pytest.raises(AreaReferenceNotAttested):
        load_area_reference_sets(_write(tmp_path, areas={"assessment": {"passages": []}}))
    areas = {a: {"passages": [{"include": True, "text_sha256": H[a]}]} for a in AREA_ORDER}
    areas["investigations"] = {"passages": [{"include": False, "text_sha256": H["assessment"]}]}
    with pytest.raises(AreaReferenceNotAttested):
        load_area_reference_sets(_write(tmp_path, areas=areas))


def test_include_must_be_an_explicit_boolean(tmp_path: Path) -> None:
    areas = {a: {"passages": [{"include": "yes", "text_sha256": H[a]}]} for a in AREA_ORDER}
    with pytest.raises(AreaReferenceNotAttested):
        load_area_reference_sets(_write(tmp_path, areas=areas))


def test_passages_resolve_by_text_hash_and_fail_when_missing(tmp_path: Path) -> None:
    sets = load_area_reference_sets(_write(tmp_path))
    by_hash = {H[a]: [f"chunk-{a}"] for a in AREA_ORDER}
    assert resolve_reference_sets(sets, by_hash)["assessment"] == frozenset({"chunk-assessment"})
    del by_hash[H["investigations"]]
    with pytest.raises(AreaReferenceUnresolved):
        resolve_reference_sets(sets, by_hash)


def _row(area: str, retrieved: list[str], k: int = 2, level3: str = "bm25_sapbert") -> dict:
    return {
        "level1_condition": "present_only",
        "level2_condition": "raw",
        "level3_condition": level3,
        "bm25_weight": 1.0,
        "k": k,
        "question_area": area,
        "retrieved_ids": retrieved,
        "recall_at_k": 0.0,
        "reciprocal_rank_at_k": 0.0,
        "hit_at_k": 0.0,
    }
