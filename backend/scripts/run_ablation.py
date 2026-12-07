"""Run the evaluation study: four-level ablation over every ablation record
(ARCH-008; PRD-030..034; `make ablation`).

    python -m scripts.run_ablation [--run-id ID | --resume ID] [--limit N]
        [--no-figures] [--results-root DIR] [--git-commit SHA] [--allow-stub]

Fails closed before any work if: `query_areas.yaml`, `area_reference_sets.yaml`
or `clinical_concepts.yaml` is not attested; any gold passage is not
retrievable; there are no ablation records; or SapBERT is the stub backend
(unless `--allow-stub`, for wiring checks only). `--resume` refuses when the
corpus, the attested files or the sweep settings differ from the run's
`configuration.json`. `--limit` is for smoke runs; the summary says so.

Rows hold no query text and no record facts, only hashes and chunk indices
(DEVIATIONS.md #51). One audit event at start (record access, count) and
one at completion.

Ported in spirit from Hospital_RAG_Platform `scripts/run_unified_ablation.py`.
"""

from __future__ import annotations

import argparse
import sys
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

from app.audit.log import write_event
from app.config import get_settings
from app.crypto.provider import get_crypto
from app.db.session import session_scope
from app.eval.ablation.areas import load_query_areas
from app.eval.ablation.queries import LEVEL1, LEVEL2
from app.eval.ablation.records import count_records, iter_records
from app.eval.ablation.reference import load_area_reference_sets, resolve_reference_sets
from app.eval.ablation.results import (
    CONFIG,
    SUMMARY,
    append_rows,
    file_sha256,
    iter_rows,
    prepare_resume,
    read_json,
    write_json,
)
from app.eval.ablation.runner import SweepSettings, backfill_metrics, sweep_record
from app.eval.ablation.summary import Rows, summarize
from app.records.concepts import load_vocabulary
from app.retrieval.hybrid import HybridRetriever
from app.retrieval.lexical import OKAPI_B, OKAPI_K1
from app.retrieval.vectorstore import default_vectorstore

# Settings that must match for a resumed run.
_FROZEN = (
    "k_values",
    "bm25_weight_values",
    "fusion",
    "rrf_k",
    "lexical_scorer",
    "area_question_repeats",
    "enrichment_scope",
    "corpus_fingerprint",
    "sapbert_model_id",
    "files",
)


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    g = p.add_mutually_exclusive_group()
    g.add_argument("--run-id")
    g.add_argument("--resume", metavar="RUN_ID")
    g.add_argument(
        "--summarize-only",
        metavar="RUN_ID",
        help="recompute statistical_summary.json and figures from a run's rows (no DB)",
    )
    p.add_argument("--limit", type=int, default=None, help="first N records only (smoke runs)")
    p.add_argument("--no-figures", action="store_true")
    p.add_argument("--results-root", type=Path, default=None)
    p.add_argument("--git-commit", default="unknown")
    p.add_argument("--allow-stub", action="store_true", help="permit SAPBERT_BACKEND=stub")
    return p


def _log(msg: str) -> None:
    print(f"[ablation] {msg}", flush=True)


def summarize_run(run_dir: Path, *, limited: bool, figures: bool) -> dict:
    """Summary + figures from a run's rows, using the K grid and weights the
    run was made with and the current headline / MRR K settings."""
    s = get_settings()
    config = read_json(run_dir / CONFIG)
    k_values = tuple(config["k_values"])
    # runs made before capped recall / nDCG existed get them from `top`
    rows = Rows.from_rows(
        backfill_metrics(iter_rows(run_dir), config=config, k_values=k_values), k_values
    )
    summary = summarize(
        rows,
        headline_k=s.ablation_mrr_k,
        weights=tuple(config["bm25_weight_values"]),
        mrr_k_values=s.ablation_mrr_k_values_tuple,
    )
    summary["limited_run"] = limited
    summary["figure_k_values"] = [k for k in s.ablation_figure_k_values_tuple if k in k_values]
    write_json(run_dir / SUMMARY, summary)
    if figures:
        from scripts.plot_ablation import render_all  # noqa: PLC0415 - plotting libs optional

        for path in render_all(run_dir):
            _log(f"wrote {path}")
    return summary


def main(argv: list[str] | None = None) -> int:  # noqa: PLR0911, PLR0912, PLR0915
    args = _parser().parse_args(argv)
    s = get_settings()
    if args.summarize_only:
        run_dir = (args.results_root or Path(s.ablation_results_dir)) / args.summarize_only
        limited = read_json(run_dir / CONFIG).get("limit") is not None
        summary = summarize_run(run_dir, limited=limited, figures=not args.no_figures)
        _log(f"re-summarised {run_dir}: {summary['n_queries']} queries")
        return 0
    if s.sapbert_backend == "stub" and not args.allow_stub:
        print(
            "[ablation] SAPBERT_BACKEND=stub gives fake vectors; refusing (use --allow-stub "
            "for a wiring check only)",
            file=sys.stderr,
        )
        return 2

    files = {
        "query_areas": s.query_areas_path,
        "area_reference_sets": s.area_reference_sets_path,
        "clinical_concepts": s.clinical_concepts_path,
    }
    areas = load_query_areas(files["query_areas"])
    reference = load_area_reference_sets(files["area_reference_sets"])
    vocabulary = load_vocabulary(files["clinical_concepts"])
    sweep = SweepSettings(
        k_values=s.ablation_k_values_tuple,
        bm25_weights=s.ablation_bm25_weight_values_tuple,
        fusion=s.ablation_fusion,
        rrf_k=s.ablation_rrf_k,
        lexical_scorer=s.ablation_lexical_scorer,
        repeats=s.ablation_area_question_repeats,
        enrichment_scope=s.ablation_enrichment_scope,
    )
    bad_k = sorted({s.ablation_mrr_k, *s.ablation_mrr_k_values_tuple} - set(sweep.k_values))
    if bad_k:
        print(f"[ablation] MRR K value(s) {bad_k} are not in ABLATION_K_VALUES", file=sys.stderr)
        return 2

    retriever = HybridRetriever.from_store(default_vectorstore())
    corpus = retriever.corpus
    by_hash: dict[str, list[str]] = {}
    for cid, h in corpus.text_hashes.items():
        by_hash.setdefault(h, []).append(cid)
    resolved = resolve_reference_sets(reference, by_hash)  # fails if a passage is not retrievable
    gold = dict(reference.passages)  # metrics count passages (text hashes), DEVIATIONS.md #59
    _log(
        f"corpus {len(corpus.chunk_ids)} chunks ({corpus.fingerprint[:12]}); gold passages "
        + ", ".join(f"{a} {len(g)} ({len(resolved[a])} chunks)" for a, g in gold.items())
    )

    root = args.results_root or Path(s.ablation_results_dir)
    run_id = (
        args.resume
        or args.run_id
        or (datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + f"-{uuid.uuid4().hex[:8]}")
    )
    run_dir = root / run_id
    config = {
        "run_id": run_id,
        "study": "evaluation (four-level ablation)",
        "started_at": datetime.now(UTC).isoformat(),
        "git_commit": args.git_commit,
        "limit": args.limit,
        "k_values": list(sweep.k_values),
        "headline_k": s.ablation_mrr_k,
        "bm25_weight_values": list(sweep.bm25_weights),
        "fusion": sweep.fusion,
        "rrf_k": sweep.rrf_k if sweep.fusion == "rrf" else None,
        "lexical_scorer": sweep.lexical_scorer,
        "lexical_detail": f"Okapi BM25 k1={OKAPI_K1} b={OKAPI_B}, retrievable-chunk statistics"
        if sweep.lexical_scorer == "okapi"
        else "TF x IDF over retrievable chunks",
        "area_question_repeats": sweep.repeats,
        "enrichment_scope": sweep.enrichment_scope,
        "level1": list(LEVEL1),
        "level2": list(LEVEL2),
        "sapbert_model_id": s.sapbert_model_id,
        "sapbert_backend": s.sapbert_backend,
        "sapbert_model_verified": s.sapbert_model_verified,
        "study_seed": s.study_seed,
        "files": {name: {"path": p, "sha256": file_sha256(p)} for name, p in files.items()},
        "attestation": {
            "query_areas": f"{areas.authored_by} ({areas.authored_role}), {areas.authored_date}",
            "area_reference_sets": f"{reference.attested_by} ({reference.attested_role}), "
            f"{reference.attested_date}",
            "clinical_concepts": f"{vocabulary.authored_by}, {vocabulary.authored_date}",
        },
        "corpus_fingerprint": corpus.fingerprint,
        "corpus": [{"chunk_id": c, "text_sha256": corpus.text_hashes[c]} for c in corpus.chunk_ids],
        "gold_passages": {a: sorted(g) for a, g in gold.items()},
        "gold_corpus_indices": {
            a: sorted(corpus.chunk_ids.index(c) for c in ids) for a, ids in resolved.items()
        },
    }
    rows_per_patient = len(areas.areas) * len(LEVEL1) * len(LEVEL2) * len(sweep.bm25_weights)
    if args.resume:
        old = read_json(run_dir / CONFIG)
        diff = [k for k in _FROZEN if old.get(k) != config.get(k)]
        if diff:
            print(f"[ablation] cannot resume {run_id}: {diff} differ", file=sys.stderr)
            return 2
        config = {**old, "resumed_at": [*old.get("resumed_at", []), datetime.now(UTC).isoformat()]}
        done = prepare_resume(run_dir, rows_per_patient)
        _log(f"resuming {run_id}: {len(done)} records already complete")
    else:
        run_dir.mkdir(parents=True, exist_ok=False)
        done = set()
    write_json(run_dir / CONFIG, config)

    crypto = get_crypto()
    t0 = time.time()
    n = 0
    with session_scope() as session:
        total = count_records(session)
        if total == 0:
            print("[ablation] no ablation records ingested", file=sys.stderr)
            return 2
        write_event(
            session,
            action="record_access",
            actor_role="system:evaluation_study",
            purpose="evaluation_study",
            subject_type="ablation_run",
            subject_id=run_id,
            outcome="started",
            detail={"dataset_role": "ablation", "records": total, "limit": args.limit},
        )
        session.commit()
        for rec in iter_records(session, crypto):
            if args.limit is not None and n >= args.limit:
                break
            n += 1
            if str(rec.patient_id) in done:
                continue
            append_rows(
                run_dir,
                sweep_record(
                    rec,
                    areas.areas,
                    retriever=retriever,
                    gold=gold,
                    vocabulary=vocabulary,
                    settings=sweep,
                ),
            )
            if n % 100 == 0:
                rate = n / max(time.time() - t0, 1e-9)
                _log(f"{n}/{args.limit or total} records ({rate:.1f}/s)")
    _log(f"swept {n} records in {time.time() - t0:.0f}s; summarising")

    summary = summarize_run(run_dir, limited=args.limit is not None, figures=False)
    ex = summary["exclusions"]
    _log(f"{summary['n_queries']} queries; {ex['rows_excluded']}/{ex['rows_total']} rows excluded")
    with session_scope() as session:
        write_event(
            session,
            action="ablation_run",
            actor_role="system:evaluation_study",
            purpose="evaluation_study",
            subject_type="ablation_run",
            subject_id=run_id,
            outcome="completed",
            detail={
                "records": n,
                "queries": summary["n_queries"],
                "rows_excluded": ex["rows_excluded"],
                "corpus_fingerprint": corpus.fingerprint,
            },
        )
    if not args.no_figures:
        from scripts.plot_ablation import render_all  # noqa: PLC0415 - plotting libs optional

        for path in render_all(run_dir):
            _log(f"wrote {path}")
    _log(f"done: {run_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
