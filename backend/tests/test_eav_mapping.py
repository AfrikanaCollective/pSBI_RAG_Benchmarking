"""EAV pivot, mapping and study labels (PRD-003, PRD-004, PRD-005; ARCH-005)."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.ingestion.eav import (
    EavFormatError,
    MappingSpec,
    apply_mapping,
    build_records,
    extract_labels,
    load_wide,
)
from app.schemas.record import DEIDENTIFIED_PROVENANCE
from tests.conftest import REAL_DATASET_DIR

FIX = Path(__file__).parent / "fixtures"
HEADER = '"key","field_name","field_value","context"\n'


@pytest.fixture
def spec() -> MappingSpec:
    return MappingSpec.from_yaml(FIX / "tiny_mapping.yaml")


@pytest.fixture
def wide() -> dict[str, dict[str, str]]:
    return dict(load_wide(FIX / "tiny.csv"))


def test_pivot_is_one_wide_row_per_key(wide: dict[str, dict[str, str]]) -> None:
    assert set(wide) == {"7", "8", "9"}
    assert wide["7"]["birth_weight"] == "1.2"


def test_transforms_and_derived(spec: MappingSpec, wide: dict[str, dict[str, str]]) -> None:
    d = apply_mapping("7", wide["7"], spec)
    assert d["record_id"] == "7" and d["mrn"] == "DEID-7"
    assert d["sex"] == "male"
    assert d["encounter"]["birth_weight_g"] == 1200.0
    assert d["encounter"]["day_of_life"] == 2
    assert d["vitals"][0]["weight_g"] == 1300.0
    assert d["date_of_birth"] == "2021-02-27"
    assert d["consent_flags"] == {"deidentified": True}


def test_tri_state_preserved(spec: MappingSpec, wide: dict[str, dict[str, str]]) -> None:
    """TRUE -> present, FALSE -> assessed absent (item), NA -> no item."""
    d = apply_mapping("7", wide["7"], spec)
    assert {f["name"]: f["present"] for f in d["examination_findings"]} == {
        "apnoea": True,
        "grunting": False,
    }
    assert {f["name"] for f in d["maternal_risk_factors"]} == {"maternal_infection"}
    assert {m["name"]: m["active"] for m in d["medications"]} == {
        "gentamicin": True,
        "penicillin": False,
    }


def test_triage_never_enters_the_payload(spec: MappingSpec) -> None:
    """GATING (PRD-005): triage is a study label outside the record."""
    for mapped in build_records(FIX / "tiny.csv", spec):
        assert "triage" not in mapped.record.model_dump_json().lower()


def test_none_literal_is_a_negative_label_not_null(
    spec: MappingSpec, wide: dict[str, dict[str, str]]
) -> None:
    """PRD-003 / DEVIATIONS #6: "None" marks a negative case."""
    neg = extract_labels("8", wide["8"], spec)
    assert neg.triage_stratum == "None" and neg.is_negative is True
    pos = extract_labels("7", wide["7"], spec)
    assert pos.triage_stratum == "Critical" and pos.is_negative is False
    unrecorded = extract_labels("9", wide["9"], spec)
    assert unrecorded.triage_stratum is None and unrecorded.is_negative is False


def test_unexpected_triage_value_is_an_error(spec: MappingSpec) -> None:
    with pytest.raises(EavFormatError, match="unexpected triage_category"):
        extract_labels("1", {"triage_category": "Severe"}, spec)


def test_mapping_refuses_triage_in_payload_fields(tmp_path: Path) -> None:
    text = (
        (FIX / "tiny_mapping.yaml")
        .read_text()
        .replace(
            "fields:\n",
            "fields:\n  triage_category: { target: sex, transform: identity }\n",
        )
    )
    p = tmp_path / "bad.yaml"
    p.write_text(text)
    with pytest.raises(ValueError, match="study label"):
        MappingSpec.from_yaml(p)


def test_non_contiguous_keys_are_refused(tmp_path: Path) -> None:
    p = tmp_path / "x.csv"
    p.write_text(HEADER + '1,"a","1","c"\n2,"a","1","c"\n1,"b","1","c"\n')
    with pytest.raises(EavFormatError, match="not contiguous"):
        list(load_wide(p))


def test_duplicate_field_for_a_key_is_refused(tmp_path: Path) -> None:
    p = tmp_path / "x.csv"
    p.write_text(HEADER + '1,"a","1","c"\n1,"a","2","c"\n')
    with pytest.raises(EavFormatError, match="duplicate field"):
        list(load_wide(p))


def test_build_records_validates(spec: MappingSpec) -> None:
    recs = list(build_records(FIX / "tiny.csv", spec))
    assert [r.source_key for r in recs] == ["7", "8", "9"]
    assert all(r.record.dataset_provenance == DEIDENTIFIED_PROVENANCE for r in recs)
    rec = recs[0].record
    assert rec.encounter.admitted_at is not None
    for item in [*rec.medications, *rec.interventions]:
        assert item.started_at == rec.encounter.admitted_at and item.stopped_at is None


@pytest.mark.skipif(
    not (REAL_DATASET_DIR / "ranking_dataset.csv").exists(), reason="real dataset not present"
)
def test_real_ranking_dataset_maps_with_expected_strata() -> None:
    spec = MappingSpec.from_yaml(REAL_DATASET_DIR / "field_mapping.yaml")
    recs = list(build_records(REAL_DATASET_DIR / "ranking_dataset.csv", spec))
    assert len(recs) == 600
    strata: dict[str | None, int] = {}
    for r in recs:
        strata[r.labels.triage_stratum] = strata.get(r.labels.triage_stratum, 0) + 1
    assert strata == {
        s: 100 for s in ("Critical", "Substantial", "Moderate", "Low", "Minimal", "None")
    }
    assert sum(r.labels.is_negative for r in recs) == 100
    assert all(r.record.examination_findings for r in recs)
    # 2026-11-25 export: exactly one ranking record has every vital "NA".
    assert sum(1 for r in recs if not r.record.vitals) <= 1
