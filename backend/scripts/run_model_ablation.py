"""Run the retained model ablation (PRD-035; `make model-ablation`).

    python -m scripts.run_model_ablation [--limit N] [--run-id ID] [--no-figures]
        [--allow-stub]

Needs the corpus in Qdrant, ablation records in Postgres, and real encoders:
`SAPBERT_BACKEND=local`, `MODEL_ABLATION_BACKEND=local` with
`MEDCPT_QUERY_MODEL_ID` / `MEDCPT_ARTICLE_MODEL_ID`, `EMBEDDING_BACKEND=local`
(the BGE model the corpus was indexed with). Writes
`results/model_ablation/<run_id>/{configuration,summary}.json` and
`model_ablation.png`. Stub backends are refused unless `--allow-stub`.
"""

from __future__ import annotations

import argparse
import sys
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

from app.audit.log import write_event
from app.config import get_settings, is_placeholder
from app.crypto.provider import get_crypto
from app.db.session import session_scope
from app.eval.ablation.areas import load_query_areas
from app.eval.ablation.records import iter_records
from app.eval.ablation.reference import load_area_reference_sets, resolve_reference_sets
from app.eval.ablation.results import file_sha256, write_json
from app.eval.model_ablation import ARMS, Channels, score_record, summarize
from app.ingestion.embed import embed_texts
from app.records.concepts import load_vocabulary
from app.retrieval.corpus import CORPUS_FILTER, load_corpus
from app.retrieval.dense import Encoder, get_sapbert_encoder
from app.retrieval.lexical import LexicalIndex
from app.retrieval.vectorstore import default_vectorstore


def _log(msg: str) -> None:
    print(f"[model-ablation] {msg}", flush=True)


def main(argv: list[str] | None = None) -> int:  # noqa: PLR0915
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--limit", type=int, default=None)
    p.add_argument("--run-id")
    p.add_argument("--no-figures", action="store_true")
    p.add_argument("--allow-stub", action="store_true")
    args = p.parse_args(argv)
    s = get_settings()
    stubs = [
        n
        for n, b in (
            ("SAPBERT_BACKEND", s.sapbert_backend),
            ("MODEL_ABLATION_BACKEND", s.model_ablation_backend),
            ("EMBEDDING_BACKEND", s.embedding_backend),
        )
        if b == "stub"
    ]
    if stubs and not args.allow_stub:
        print(
            f"[model-ablation] stub backends {stubs}; refusing (--allow-stub for wiring checks)",
            file=sys.stderr,
        )
        return 2
    if s.model_ablation_backend == "local" and (
        is_placeholder(s.medcpt_query_model_id) or is_placeholder(s.medcpt_article_model_id)
    ):
        print("[model-ablation] MEDCPT_*_MODEL_ID not set", file=sys.stderr)
        return 2

    areas = load_query_areas(s.query_areas_path)
    reference = load_area_reference_sets(s.area_reference_sets_path)
    vocabulary = load_vocabulary(s.clinical_concepts_path)
    store = default_vectorstore()
    corpus = load_corpus(store)
    by_hash: dict[str, list[str]] = {}
    for cid, h in corpus.text_hashes.items():
        by_hash.setdefault(h, []).append(cid)
    resolve_reference_sets(reference, by_hash)  # fails if a passage is not retrievable
    gold = dict(reference.passages)  # metrics count passages (text hashes), DEVIATIONS.md #59

    sap = get_sapbert_encoder()
    mq = Encoder(s.medcpt_query_model_id, backend=s.model_ablation_backend, device=s.encoder_device)
    ma = Encoder(
        s.medcpt_article_model_id, backend=s.model_ablation_backend, device=s.encoder_device
    )
    bge = store.dense_vectors(flt=CORPUS_FILTER)
    missing = [c for c in corpus.chunk_ids if c not in bge]
    if missing:
        print(f"[model-ablation] {len(missing)} chunks have no BGE vector", file=sys.stderr)
        return 2
    t0 = time.time()
    channels = Channels(
        corpus=corpus,
        lexical=LexicalIndex(corpus.term_counts, scorer="okapi"),
        sapbert=(sap.encode, Channels.matrix(sap.encode(corpus.texts))),
        medcpt=(mq.encode, Channels.matrix(ma.encode(corpus.texts))),
        bge=(
            lambda t: embed_texts(t, is_query=True),
            Channels.matrix([bge[c] for c in corpus.chunk_ids]),
        ),
        rrf_k=s.ablation_rrf_k,
    )
    _log(f"corpus {len(corpus.chunk_ids)} chunks encoded in {time.time() - t0:.0f}s")

    k_values, headline = s.ablation_k_values_tuple, s.ablation_mrr_k
    run_id = (
        args.run_id or datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + f"-{uuid.uuid4().hex[:8]}"
    )
    run_dir = Path(s.model_ablation_results_dir) / run_id
    run_dir.mkdir(parents=True, exist_ok=False)
    write_json(
        run_dir / "configuration.json",
        {
            "run_id": run_id,
            "started_at": datetime.now(UTC).isoformat(),
            "limit": args.limit,
            "arms": list(ARMS),
            "fusion": "rrf",
            "rrf_k": s.ablation_rrf_k,
            "level1": "all_assessed",
            "k_values": list(k_values),
            "headline_k": headline,
            "area_question_repeats": s.ablation_area_question_repeats,
            "models": {
                "sapbert": sap.model_id,
                "medcpt_query": mq.model_id,
                "medcpt_article": ma.model_id,
                "bge": s.embedding_model_id,
            },
            "backends": {
                "sapbert": s.sapbert_backend,
                "medcpt": s.model_ablation_backend,
                "bge": s.embedding_backend,
            },
            "corpus_fingerprint": corpus.fingerprint,
            "files": {
                n: file_sha256(f)
                for n, f in (
                    ("query_areas", s.query_areas_path),
                    ("area_reference_sets", s.area_reference_sets_path),
                    ("clinical_concepts", s.clinical_concepts_path),
                )
            },
        },
    )

    rows: list[dict] = []
    n = 0
    with session_scope() as session:
        write_event(
            session,
            action="record_access",
            actor_role="system:model_ablation",
            purpose="evaluation_study",
            subject_type="model_ablation_run",
            subject_id=run_id,
            outcome="started",
            detail={"dataset_role": "ablation", "limit": args.limit},
        )
        session.commit()
        for rec in iter_records(session, get_crypto()):
            if args.limit is not None and n >= args.limit:
                break
            n += 1
            rows += score_record(
                rec,
                areas.areas,
                channels=channels,
                gold=gold,
                vocabulary=vocabulary,
                k_values=k_values,
                headline_k=headline,
                repeats=s.ablation_area_question_repeats,
            )
            if n % 100 == 0:
                _log(f"{n} records ({n / (time.time() - t0):.1f}/s)")
    summary = summarize(rows, k_values=k_values, headline_k=headline)
    summary["limited_run"] = args.limit is not None
    write_json(run_dir / "summary.json", summary)
    with session_scope() as session:
        write_event(
            session,
            action="model_ablation_run",
            actor_role="system:model_ablation",
            purpose="evaluation_study",
            subject_type="model_ablation_run",
            subject_id=run_id,
            outcome="completed",
            detail={"records": n, "queries": summary["n_queries"]},
        )
    for row in summary["strata"]["overall"]:
        _log(
            f"{row['stage']:12s} {row['arm']:20s} Recall@{headline} "
            f"{row['recall_at_k'][str(headline)]:.3f}  MRR@{headline} {row['mrr']:.3f} "
            f"[{row['mrr_ci_low']:.3f}, {row['mrr_ci_high']:.3f}]"
        )
    if not args.no_figures:
        _log(f"wrote {_figure(run_dir, summary)}")
    return 0


def _figure(run_dir: Path, summary: dict) -> Path:
    import matplotlib  # noqa: PLC0415 - optional extra

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt  # noqa: PLC0415

    fig, axes = plt.subplots(1, 2, figsize=(12, 4.8))
    ks = summary["k_values"]
    for row in summary["strata"]["overall"]:
        style = "-" if row["stage"] == "single_stage" else "--"
        axes[0].plot(
            ks,
            [row["recall_at_k"][str(k)] for k in ks],
            style,
            marker="o",
            ms=3,
            label=f"{row['arm']} ({row['stage']})",
        )
    axes[0].set_xlabel("K")
    axes[0].set_ylabel("Recall@K")
    axes[0].legend(fontsize=7)
    axes[0].grid(alpha=0.3)
    rows = summary["strata"]["overall"]
    xs = range(len(rows))
    axes[1].bar(
        xs,
        [r["mrr"] for r in rows],
        yerr=[
            [r["mrr"] - r["mrr_ci_low"] for r in rows],
            [r["mrr_ci_high"] - r["mrr"] for r in rows],
        ],
    )
    axes[1].set_xticks(
        list(xs), [f"{r['arm']}\n{r['stage']}" for r in rows], rotation=60, fontsize=7
    )
    axes[1].set_ylabel(f"MRR@{summary['headline_k']}")
    fig.suptitle("Model ablation" + (" (limited run)" if summary.get("limited_run") else ""))
    fig.tight_layout()
    path = run_dir / "model_ablation.png"
    fig.savefig(path, dpi=150)
    plt.close(fig)
    return path


if __name__ == "__main__":
    raise SystemExit(main())
