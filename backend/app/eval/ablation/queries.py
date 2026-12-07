"""Level 1 x Level 2 query texts for one record x area (ARCH-008; PRD-030/031).

- Level 1: `present_only` drops assessed-negative findings; `all_assessed`
  states them ("did NOT have ..."). Not-assessed findings never appear.
  Areas without findings (antibiotic course) give identical text for both.
- Level 2: `enriched` appends operator-curated concept labels and synonyms
  for the concepts the record matches (`data/clinical_concepts.yaml`);
  `raw` switches enrichment off. With scope `area` only concepts on a field
  the area's query states are used (predecessor HRP#313).

Ported from Hospital_RAG_Platform `app/eval/unified_ablation/runner.py:_query_texts`
and `app/eval/orchestration_ablation/augment.py:build_arm_c_query`.

Each area query carries its opening `ABLATION_AREA_QUESTION_REPEATS` times
(predecessor HRP#312); `emphasis` is the opening, which the lexical channel
weights by the same factor.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from app.eval.ablation.areas import (
    QueryArea,
    area_vocabulary,
    build_area_question,
    build_area_question_only,
)
from app.records.concepts import ConceptVocabulary, build_expansion_term, evaluate_concepts
from app.records.features import extract_features
from app.schemas.record import PatientRecord

Level1 = Literal["present_only", "all_assessed"]
Level2 = Literal["raw", "enriched"]
LEVEL1: tuple[Level1, ...] = ("present_only", "all_assessed")
LEVEL2: tuple[Level2, ...] = ("raw", "enriched")


@dataclass(frozen=True)
class QueryText:
    level1: Level1
    level2: Level2
    text: str
    emphasis: str
    enrichment_terms: tuple[str, ...]  # empty for `raw`, or when nothing matched


def enrich(
    text: str, vocabulary: ConceptVocabulary, record: PatientRecord
) -> tuple[str, tuple[str, ...]]:
    """`text; term (synonyms); ...` for every matching concept, else `text`."""
    terms = tuple(
        build_expansion_term(c) for c in evaluate_concepts(vocabulary, extract_features(record))
    )
    return (f"{text}; {'; '.join(terms)}", terms) if terms else (text, ())


def build_query_texts(
    record: PatientRecord,
    area: QueryArea,
    vocabulary: ConceptVocabulary,
    *,
    repeats: int,
    enrichment_scope: Literal["area", "record"] = "area",
) -> list[QueryText]:
    if repeats < 1:
        raise ValueError("ABLATION_AREA_QUESTION_REPEATS must be >= 1")
    record_dict = record.model_dump(mode="json")
    vocab = area_vocabulary(vocabulary, area) if enrichment_scope == "area" else vocabulary
    emphasis = build_area_question_only(area)
    out: list[QueryText] = []
    for level1 in LEVEL1:
        base = build_area_question(
            record_dict, area, include_absent=level1 == "all_assessed", question_repeats=repeats
        )
        enriched, terms = enrich(base, vocab, record)
        out.append(QueryText(level1, "raw", base, emphasis, ()))
        out.append(QueryText(level1, "enriched", enriched, emphasis, terms))
    return out
