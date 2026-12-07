"""Shared fixtures for evaluation-study tests: made-up records, a tiny
non-clinical corpus with gold, a keyword encoder (no models, no network)."""

from __future__ import annotations

import uuid
from pathlib import Path

from app.eval.ablation.areas import load_query_areas
from app.eval.ablation.records import EvalRecord
from app.records.concepts import Concept, ConceptVocabulary
from app.retrieval.corpus import load_corpus
from app.retrieval.dense import Encoder
from app.retrieval.hybrid import HybridRetriever
from app.schemas.record import PatientRecord
from tests.retrieval_helpers import make_store, seed

REAL_AREAS = Path(__file__).resolve().parents[2] / "data" / "query_areas.yaml"
_VOCAB = ("sepsis", "antibiotic", "culture", "category", "fever", "grunting")


class KeywordEncoder(Encoder):
    def __init__(self) -> None:
        super().__init__("fake-sapbert", backend="fake")
        self.calls = 0

    def encode(self, texts: list[str], *, batch_size: int = 16) -> list[list[float]]:
        self.calls += 1
        return [[float(w in t.lower()) for w in _VOCAB] + [0.01] for t in texts]


def record(day: int = 10, *, absent: bool = True, fever: bool = True) -> PatientRecord:
    findings = [{"name": "grunting", "present": True}]
    if absent:
        findings.append({"name": "made_up_sign", "present": False})
    return PatientRecord.model_validate(
        {
            "record_id": "r",
            "mrn": "m",
            "encounter": {
                "day_of_life": day,
                "gestational_age_weeks": 38.0,
                "birth_weight_g": 3000.0,
                "care_setting": "Newborn Unit",
                "presenting_complaint": "made-up complaint",
            },
            "vitals": [{"temperature_c": 38.5 if fever else 36.8, "weight_g": 3100.0}],
            "examination_findings": findings,
        }
    )


def eval_record(*, negative: bool = False, readable: bool = True) -> EvalRecord:
    pid = uuid.uuid4()
    if not readable:
        return EvalRecord(pid, negative, None, "record unreadable: InvalidTag")
    return EvalRecord(pid, negative, record())


def vocabulary() -> ConceptVocabulary:
    return ConceptVocabulary(
        authored_by="t",
        authored_date="2026-11-26",
        concepts=(
            Concept(
                name="fever",
                field="vitals.temperature_c",
                operator=">=",
                value=38.0,
                source="unit-test fixture",
                synonyms=("pyrexia",),
            ),
            Concept(
                name="neonate",
                field="encounter.day_of_life",
                operator="between",
                low=0,
                high=28,
                source="unit-test fixture",
            ),
        ),
    )


def areas():
    return load_query_areas(REAL_AREAS).areas


def retriever() -> tuple[HybridRetriever, dict[str, frozenset[str]]]:
    s = make_store("ablation_test")
    texts = {
        "a1": "signs of sepsis grunting fever assessment",
        "a2": "danger signs sepsis",
        "i1": "blood culture before antibiotic",
        "s1": "severity category admit",
        "t1": "antibiotic doses by weight and age",
        "x1": "unrelated filler text",
    }
    for i, (cid, text) in enumerate(texts.items(), start=1):
        seed(s, i, chunk_id=cid, text=text)
    gold = {
        "assessment": frozenset({"a1", "a2"}),
        "investigations": frozenset({"i1"}),
        "severity_classification": frozenset({"s1"}),
        "antibiotic_course": frozenset({"t1"}),
    }
    r = HybridRetriever(load_corpus(s), KeywordEncoder())
    # gold as passage text hashes, as the runner takes it
    return r, {a: frozenset(r.corpus.text_hashes[c] for c in ids) for a, ids in gold.items()}
