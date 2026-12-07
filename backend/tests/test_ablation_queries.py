"""Level 1 x Level 2 query texts (ARCH-008; PRD-031)."""

from __future__ import annotations

import pytest

from app.eval.ablation.queries import build_query_texts
from tests.ablation_fixtures import areas, record, vocabulary


def _by(texts):  # noqa: ANN001, ANN202
    return {(q.level1, q.level2): q for q in texts}


def test_four_texts_per_area_and_level1_drops_only_assessed_negatives() -> None:
    area = next(a for a in areas() if a.name == "assessment")
    q = _by(build_query_texts(record(), area, vocabulary(), repeats=1))
    assert len(q) == 4
    assert "did NOT have made up sign" in q[("all_assessed", "raw")].text
    assert "made up sign" not in q[("present_only", "raw")].text
    assert "had grunting" in q[("present_only", "raw")].text


def test_level2_appends_only_matching_concepts_and_raw_is_untouched() -> None:
    area = next(a for a in areas() if a.name == "assessment")
    q = _by(build_query_texts(record(), area, vocabulary(), repeats=1))
    raw, enr = q[("all_assessed", "raw")], q[("all_assessed", "enriched")]
    assert enr.text.startswith(raw.text + "; ")
    assert "fever (pyrexia)" in enr.text and "neonate" in enr.text
    assert raw.enrichment_terms == ()
    no_fever = _by(build_query_texts(record(fever=False), area, vocabulary(), repeats=1))
    assert "fever" not in no_fever[("all_assessed", "enriched")].text


def test_area_scope_keeps_out_concepts_on_fields_the_area_does_not_state() -> None:
    area = next(a for a in areas() if a.name == "antibiotic_course")  # no vitals in the query
    q = _by(build_query_texts(record(), area, vocabulary(), repeats=1))
    assert "fever" not in q[("all_assessed", "enriched")].text
    assert "neonate" in q[("all_assessed", "enriched")].text
    rec = _by(build_query_texts(record(), area, vocabulary(), repeats=1, enrichment_scope="record"))
    assert "fever" in rec[("all_assessed", "enriched")].text


def test_antibiotic_course_level1_texts_are_identical() -> None:
    area = next(a for a in areas() if a.name == "antibiotic_course")
    q = _by(build_query_texts(record(), area, vocabulary(), repeats=3))
    assert q[("present_only", "raw")].text == q[("all_assessed", "raw")].text


def test_repeats_and_emphasis() -> None:
    area = areas()[0]
    (first, *_) = build_query_texts(record(), area, vocabulary(), repeats=3)
    assert first.text.count(first.emphasis) == 3
    with pytest.raises(ValueError):
        build_query_texts(record(), area, vocabulary(), repeats=0)


def test_no_triage_label_can_reach_a_query() -> None:
    """The payload has no triage field (schema 1.5.0); the query is built
    from the payload only (CLAUDE.md §3 rule 7)."""
    for area in areas():
        for q in build_query_texts(record(), area, vocabulary(), repeats=1):
            assert "triage" not in q.text.lower()
