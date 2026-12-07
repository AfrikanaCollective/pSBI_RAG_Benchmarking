"""Hybrid retrieval core (ARCH-007; PRD-030..034): retrievable corpus,
fusion endpoints, selection, rerank, confidence, conflicts, snapshot, audit.
In-memory Qdrant, fake/stub encoders, no network."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import app.audit.log as audit_log
from app.config import get_settings
from app.retrieval.corpus import load_corpus, text_sha256
from app.retrieval.dense import Encoder
from app.retrieval.hybrid import HybridRetriever, select_per_guideline
from app.retrieval.priority import PriorityError, load_priorities
from app.retrieval.retrieval_config import RetrievalConfig
from tests.retrieval_helpers import make_store, seed

_VOCAB = ("widget", "gadget", "sprocket", "lever")


class KeywordEncoder(Encoder):
    """Dense stand-in: one dimension per vocabulary word."""

    def __init__(self) -> None:
        super().__init__("fake-sapbert", backend="fake")

    def encode(self, texts: list[str], *, batch_size: int = 16) -> list[list[float]]:
        return [[float(w in t.lower()) for w in _VOCAB] + [0.01] for t in texts]


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.setenv("RERANKER_BACKEND", "stub")
    monkeypatch.setenv("SAMPLE_GUIDELINES_DIR", str(tmp_path))  # no manifest
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def _cfg(**kw) -> RetrievalConfig:
    return RetrievalConfig(**{"bm25_weight": 0.5, "top_k": 3, **kw})


def _retriever(store) -> HybridRetriever:
    return HybridRetriever(load_corpus(store), KeywordEncoder())


@pytest.fixture
def store():
    s = make_store()
    seed(s, 1, chunk_id="w", text="widget calibration rule for the widget")
    seed(s, 2, chunk_id="g", text="gadget calibration rule")
    seed(s, 3, chunk_id="s", text="sprocket maintenance")
    seed(s, 4, chunk_id="l", text="lever handbook")
    return s


# ── corpus ──
def test_corpus_holds_only_retrievable_chunks(store) -> None:
    seed(store, 5, chunk_id="old", text="widget old version", status="superseded")
    seed(store, 6, chunk_id="held", text="widget held", review_status="pending")
    seed(store, 7, chunk_id="out", text="widget excluded", review_status="excluded")
    corpus = load_corpus(store)
    assert set(corpus.chunk_ids) == {"w", "g", "s", "l"}
    assert corpus.chunk_ids == sorted(corpus.chunk_ids, key=lambda c: corpus.text_hashes[c])
    assert corpus.text_hashes["g"] == text_sha256("gadget calibration rule")


def test_corpus_fingerprint_depends_on_text_not_chunk_ids(store) -> None:
    other = make_store("other")
    for pid, (cid, text) in enumerate(
        [
            ("x1", "widget calibration rule for the widget"),
            ("x2", "gadget calibration rule"),
            ("x3", "sprocket maintenance"),
            ("x4", "lever handbook"),
        ],
        start=1,
    ):
        seed(other, pid, chunk_id=cid, text=text)
    assert load_corpus(store).fingerprint == load_corpus(other).fingerprint


# ── ranking ──
def test_weight_one_is_lexical_only(store) -> None:
    r = _retriever(store)
    bm25, sap = r.channel_scores("widget calibration")
    ranking = r.rank(bm25, sap, _cfg(bm25_weight=1.0))
    assert [s.chunk_id for s in ranking] == ["w", "g"]  # no shared term -> not ranked


def test_weight_zero_is_dense_only(store) -> None:
    r = _retriever(store)
    bm25, sap = r.channel_scores("lever")
    ranking = r.rank(bm25, sap, _cfg(bm25_weight=0.0))
    assert ranking[0].chunk_id == "l" and len(ranking) == 4
    assert ranking[0].bm25 is not None and ranking[1].bm25 is None


def test_fused_selection_is_the_prefix_of_the_ranking(store) -> None:
    r = _retriever(store)
    cfg = _cfg(bm25_weight=0.6, top_k=2)
    items, snap = r.retrieve("widget calibration rule", cfg)
    bm25, sap = r.channel_scores("widget calibration rule")
    assert [i["chunk_id"] for i in items] == [s.chunk_id for s in r.rank(bm25, sap, cfg)][:2]
    assert items[0]["chunk_id"] == "w"
    assert snap["config"]["bm25_weight"] == 0.6
    assert snap["corpus_fingerprint"] == r.corpus.fingerprint
    assert snap["scores"][0]["text_sha256"] == r.corpus.text_hashes["w"]
    assert snap["models"]["sapbert"] == "fake-sapbert" and snap["models"]["reranker"] is None


def test_min_score_floor_drops_weak_chunks(store) -> None:
    items, _ = _retriever(store).retrieve("widget", _cfg(bm25_weight=0.5, top_k=4, min_score=0.5))
    assert [i["chunk_id"] for i in items] == ["w"]


def test_rerank_reorders_the_candidates_and_records_its_scores(store) -> None:
    items, snap = _retriever(store).retrieve(
        "gadget calibration rule", _cfg(bm25_weight=1.0, top_k=1, rerank=True, candidate_k=4)
    )
    assert items[0]["chunk_id"] == "g"
    assert snap["scores"][0]["rerank"] is not None
    assert snap["models"]["reranker_backend"] == "stub"


def test_empty_corpus_is_low_confidence() -> None:
    items, snap = HybridRetriever(load_corpus(make_store("empty")), KeywordEncoder()).retrieve(
        "widget", _cfg()
    )
    assert items == [] and snap["confidence"]["essentially_empty"] is True


def test_conflicting_recommendations_are_flagged(store) -> None:
    seed(
        store,
        8,
        chunk_id="r1",
        text="widget lubrication is recommended weekly for widgets",
        chunk_type="recommendation",
    )
    seed(
        store,
        9,
        chunk_id="r2",
        text="widget lubrication is not recommended weekly for widgets",
        chunk_type="recommendation",
    )
    _, snap = _retriever(store).retrieve(
        "widget lubrication weekly", _cfg(bm25_weight=1.0, top_k=4)
    )
    assert any(f["reason"] == "lexical_contradiction" for f in snap["conflicts"])


# ── per-guideline ──
def _manifest(d: Path, files: dict) -> Path:
    (d / "manifest.json").write_text(json.dumps({"files": files}), encoding="utf-8")
    return d


def test_per_guideline_groups_follow_priority_and_cap(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _manifest(
        tmp_path,
        {
            "a.pdf": {"title": "Guide A", "retrieval_priority": 2},
            "b.pdf": {"title": "Guide B", "retrieval_priority": 1},
        },
    )
    get_settings.cache_clear()
    s = make_store("pg")
    pid = 1
    for title in ("Guide A", "Guide B", "Guide C"):
        for text in ("widget rule", "widget rule extra", "widget rule more words", "unrelated"):
            seed(
                s,
                pid,
                chunk_id=f"{title[-1]}{pid}",
                text=text,
                document_title=title,
                document_id=f"doc-{title[-1]}",
            )
            pid += 1
    cfg = _cfg(bm25_weight=1.0, selection="per_guideline", per_guideline_cap=2)
    items, _ = _retriever(s).retrieve("widget rule", cfg)
    assert [i["document_title"] for i in items] == ["Guide B"] * 2 + ["Guide A"] * 2 + [
        "Guide C"
    ] * 2


def test_select_per_guideline_caps_per_document_and_keeps_group_order() -> None:
    def c(doc: str) -> dict:
        return {"document_id": doc}

    groups = [
        [(c("x"), 0.4), (c("x"), 0.9), (c("x"), 0.8)],
        [(c("y"), 0.2)],
        [(c("u"), 0.7), (c("v"), 0.95), (c("u"), 0.6), (c("u"), 0.5)],
    ]
    picked = select_per_guideline(groups, cap=2, min_score=0.3)
    assert [(d["document_id"], s) for d, s in picked] == [
        ("x", 0.9),
        ("x", 0.8),
        ("v", 0.95),
        ("u", 0.7),
        ("u", 0.6),
    ]


def test_a_split_table_contributes_at_most_max_parts() -> None:
    def part(split: str | None) -> dict:
        return {"document_id": "k", "meta": {"split_group_id": split} if split else {}}

    rows = [(part("tbl-a"), 0.65 - i / 100) for i in range(5)]
    other = [(part("tbl-b"), 0.60), (part("tbl-b"), 0.59)]
    picked = select_per_guideline([rows + other], cap=5, min_score=None, max_parts_per_table=2)
    assert [(d["meta"] or {}).get("split_group_id") for d, _ in picked] == [
        "tbl-a",
        "tbl-a",
        "tbl-b",
        "tbl-b",
    ]


def test_load_priorities_orders_and_validates(tmp_path: Path) -> None:
    assert load_priorities(tmp_path / "missing") == []
    ok = _manifest(
        tmp_path,
        {
            "n.pdf": {"title": "N", "retrieval_priority": 4},
            "k.pdf": {"title": "K", "retrieval_priority": 1},
            "x.pdf": {"title": "X"},
        },
    )
    assert load_priorities(ok) == [(1, "K"), (4, "N")]
    bad = tmp_path / "bad"
    bad.mkdir()
    _manifest(bad, {"n.pdf": {"title": "N", "retrieval_priority": 0}})
    with pytest.raises(PriorityError, match="positive integer"):
        load_priorities(bad)


# ── audit ──
class _FakeSession:
    def __init__(self) -> None:
        self.added: list = []

    def add(self, obj) -> None:
        self.added.append(obj)

    def flush(self) -> None:
        pass


def test_retrieval_audit_event_carries_the_query_hash_never_the_text(
    store, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(audit_log, "_fetch_last_row_hash", lambda session: None)
    session = _FakeSession()
    query = "widget calibration rule"
    items, snap = _retriever(store).retrieve(query, _cfg(), session=session, purpose="test")
    (event,) = [e for e in session.added if getattr(e, "action", None) == "retrieval"]
    assert event.text_hash == text_sha256(query) == snap["query_sha256"]
    assert query not in json.dumps(event.detail)
    assert event.detail["chunk_ids"] == [i["chunk_id"] for i in items]


def test_no_session_no_audit_write(store) -> None:
    items, _ = _retriever(store).retrieve("widget", _cfg())
    assert items
