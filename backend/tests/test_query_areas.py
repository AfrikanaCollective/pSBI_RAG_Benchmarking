"""Four-area query construction (ARCH-008; PRD-030): the attestation-gated
`data/query_areas.yaml` loader and the per-area query builder. Ported from
Hospital_RAG_Platform `tests/test_four_area_questions.py` (loader, builder
and area-vocabulary tests; question-generation tests dropped). Fixture
records use made-up values; the real attested file is loaded read-only."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from app.eval.ablation.areas import (
    AREA_ORDER,
    QueryAreasNotAttested,
    area_vocabulary,
    build_area_question,
    build_area_question_only,
    load_query_areas,
    reviewer_question_text,
)

REAL_AREAS = Path(__file__).resolve().parents[2] / "data" / "query_areas.yaml"

RECORD = {
    "sex": "female",
    "encounter": {
        "day_of_life": 12,
        "gestational_age_weeks": 36.0,
        "birth_weight_g": 2350.0,
        "care_setting": "Newborn Unit",
        "presenting_complaint": "made-up complaint",
    },
    "vitals": [{"heart_rate_bpm": 150.0, "weight_g": 2845.0}],
    "examination_findings": [
        {"name": "made_up_sign", "present": True},
        {"name": "other_made_up_sign", "present": False},
    ],
    "maternal_risk_factors": [{"name": "made_up_risk", "present": True}],
    "medications": [{"name": "SHOULD_NEVER_APPEAR"}],
}


def _areas_dict() -> dict:
    return yaml.safe_load(REAL_AREAS.read_text(encoding="utf-8"))


def _write(tmp_path: Path, data: dict) -> Path:
    p = tmp_path / "areas.yaml"
    p.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    return p


# ── loader ──


def test_the_attested_file_loads() -> None:
    qa = load_query_areas(REAL_AREAS)
    assert [a.name for a in qa.areas] == list(AREA_ORDER)
    assert qa.authored_by and qa.authored_role and len(qa.sha256) == 64
    caps = {a.name: a.per_guideline_cap for a in qa.areas}
    assert caps["antibiotic_course"] >= caps["assessment"]


@pytest.mark.parametrize(
    "mutate",
    [
        lambda d: d.update(authored_by="TODO_CONFIRM"),
        lambda d: d.pop("authored_role"),
        lambda d: d["areas"]["assessment"].update(attested=""),
        lambda d: d["areas"].pop("investigations"),
        lambda d: d["areas"]["assessment"].update(record_facts=["made_up_fact"]),
        lambda d: d["areas"]["assessment"].update(per_guideline_cap=0),
        lambda d: d["areas"]["antibiotic_course"].pop("age_bands"),
        lambda d: d["areas"]["antibiotic_course"]["weight"].update(renderings=[]),
        lambda d: d["areas"]["antibiotic_course"]["weight"].update(
            renderings=[{"round_to": -1, "decimals": 2}]
        ),
    ],
)
def test_loader_fails_closed(tmp_path: Path, mutate) -> None:  # noqa: ANN001
    data = _areas_dict()
    mutate(data)
    with pytest.raises(QueryAreasNotAttested):
        load_query_areas(_write(tmp_path, data))


# ── question builder ──


def test_each_query_carries_its_opening_and_never_medications() -> None:
    for area in load_query_areas(REAL_AREAS).areas:
        text = build_area_question(RECORD, area)
        assert text.splitlines()[0] == build_area_question_only(area)
        assert area.opening in text
        assert "SHOULD_NEVER_APPEAR" not in text  # medications never


def test_question_repeats_writes_the_opening_n_times() -> None:
    area = load_query_areas(REAL_AREAS).areas[0]
    text = build_area_question(RECORD, area, question_repeats=3)
    assert text.count(build_area_question_only(area)) == 3


def test_only_the_listed_record_facts_appear(tmp_path: Path) -> None:
    data = _areas_dict()
    data["areas"]["assessment"]["record_facts"] = ["age_days", "presenting_complaint"]
    area = load_query_areas(_write(tmp_path, data)).areas[0]
    text = build_area_question(RECORD, area)
    assert "is 12 days old" in text and "presenting with made-up complaint" in text
    assert "36.0 weeks" not in text and "Vitals" not in text and "made up sign" not in text


def test_assessed_absent_findings_follow_include_absent() -> None:
    area = next(a for a in load_query_areas(REAL_AREAS).areas if a.name == "assessment")
    full = build_area_question(RECORD, area)
    present_only = build_area_question(RECORD, area, include_absent=False)
    assert "did NOT have other made up sign" in full
    assert "other made up sign" not in present_only
    assert "had made up sign" in present_only


def test_antibiotic_course_has_age_band_and_weight_renderings() -> None:
    area = next(a for a in load_query_areas(REAL_AREAS).areas if a.name == "antibiotic_course")
    text = build_area_question(RECORD, area)
    band = next(b.text for b in area.age_bands if b.from_day <= 12 <= b.to_day)
    assert f"is aged 12 days ({band})" in text
    # current weight preferred (2845 g), birth weight noted
    assert "Weight (kg): 2.845, 2.75, 3.0, 3.00" in text  # as provided, 0.25, whole, ...
    assert "(current weight; birth weight 2.35 kg)" in text


def test_reviewer_text_drops_the_retrieval_expansions() -> None:
    """DEVIATIONS.md #291: reviewers see the recorded age and weight only."""
    area = next(a for a in load_query_areas(REAL_AREAS).areas if a.name == "antibiotic_course")
    full = build_area_question(RECORD, area)
    shown = reviewer_question_text(full)
    assert "is aged 12 days, " in shown
    assert "Weight (kg): 2.845 (current weight; birth weight 2.35 kg)" in shown
    assert all(b.text not in shown for b in area.age_bands)
    assert shown.splitlines()[0] == full.splitlines()[0]  # opening unchanged
    birth_only = reviewer_question_text(build_area_question({**RECORD, "vitals": []}, area))
    assert "Weight (kg): 2.35 (birth weight)" in birth_only


def test_reviewer_text_leaves_other_areas_unchanged() -> None:
    for area in load_query_areas(REAL_AREAS).areas:
        if area.name != "antibiotic_course":
            text = build_area_question(RECORD, area)
            assert reviewer_question_text(text) == text


def test_reviewer_text_on_a_stored_question() -> None:
    stored = (
        "The newborn patient is aged 1 days (Newborns aged 0-6days; aged <7 days; 0-6 days), "
        "born at 39.0 weeks gestation, currently in NBU.\n"
        "Weight (kg): 3.9, 4.00, 4.0, 4.00, 4.00, 4.0 (current weight; birth weight 3.9 kg)"
    )
    assert reviewer_question_text(stored) == (
        "The newborn patient is aged 1 days, born at 39.0 weeks gestation, currently in NBU.\n"
        "Weight (kg): 3.9 (current weight; birth weight 3.9 kg)"
    )


def test_weight_falls_back_to_birth_weight() -> None:
    area = next(a for a in load_query_areas(REAL_AREAS).areas if a.name == "antibiotic_course")
    record = {**RECORD, "vitals": []}
    assert "Weight (kg): 2.35" in build_area_question(record, area)
    assert "(birth weight)" in build_area_question(record, area)


def test_area_vocabulary_keeps_only_concepts_on_the_areas_fields() -> None:
    from app.records.concepts import Concept, ConceptVocabulary  # noqa: PLC0415

    def concept(name: str, field: str) -> Concept:
        return Concept(name=name, field=field, operator="present", source="t")

    vocab = ConceptVocabulary(
        authored_by="t",
        authored_date="2026-10-26",
        concepts=(
            concept("fever", "vitals.temperature_c"),
            concept("apnoea", "examination_findings.apnoea"),
            concept("prom", "maternal_risk_factors.prom"),
            concept("preterm", "encounter.gestational_age_weeks"),
            concept("neonate", "encounter.day_of_life"),
            concept("lbw", "encounter.birth_weight_g"),
        ),
    )
    areas = {a.name: a for a in load_query_areas(REAL_AREAS).areas}

    def names(area: str) -> set[str]:
        return {c.name for c in area_vocabulary(vocab, areas[area]).concepts}

    # antibiotic course: age, gestation, weight (current or birth), care setting
    assert names("antibiotic_course") == {"preterm", "neonate", "lbw"}
    # the other three list vitals, findings and maternal risk factors, not weight
    for area in ("assessment", "investigations", "severity_classification"):
        assert names(area) == {"fever", "apnoea", "prom", "preterm", "neonate"}
    assert area_vocabulary(vocab, areas["assessment"]).authored_by == "t"
