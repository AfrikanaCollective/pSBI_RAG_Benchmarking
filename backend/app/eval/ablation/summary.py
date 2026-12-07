"""Statistical summary of an evaluation-study run (ARCH-008; PRD-032/033/033a).

Ported from Hospital_RAG_Platform `app/eval/unified_ablation/summary.py`
(pooling convention, Level 1/2/3 comparisons, weight x K grid, post-hoc best
weight), on the compact rows of `app.eval.ablation.runner`. Not ported: the
popularity baseline (every query in an area shares one gold set, so a
gold-frequency ranker would know the answer) and the added-arm comparisons
(the area-question arm and the TF x IDF-vs-Okapi comparison are not part of
this study). New: strata (overall, per area, negatives, positives) and
exclusion counts.

**Pooling** (predecessor convention): a comparison names the condition(s)
it varies; every other free dimension is averaged within a query first, so
each query (record x area) contributes one score per side. K is fixed per
comparison. Contrasts are paired over the queries scorable on both sides;
`n` says how many.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from typing import Literal

import numpy as np

from app.eval.ablation.bootstrap import (
    DEFAULT_BOOTSTRAP_SEED,
    bootstrap_ci,
    paired_bootstrap_test,
)
from app.eval.ablation.queries import LEVEL1, LEVEL2

Metric = Literal["recall", "mrr", "hit", "capped_recall", "ndcg"]
METRICS: tuple[Metric, ...] = ("recall", "mrr", "hit", "capped_recall", "ndcg")
# Normalised for gold-set size; reported beside Recall@K, which stays the
# primary metric (DEVIATIONS.md #63).
NORMALISED: tuple[Metric, ...] = ("capped_recall", "ndcg")
# Metrics with contrasts and CIs in every stratum.
CONTRASTED: tuple[Metric, ...] = ("recall", "mrr", *NORMALISED)


@dataclass
class Rows:
    """Columnar view of a run's rows."""

    qid: np.ndarray  # int codes
    area: np.ndarray  # str
    negative: np.ndarray  # bool
    level1: np.ndarray
    level2: np.ndarray
    weight: np.ndarray  # float
    excluded: np.ndarray  # bool
    reason: list[str | None]
    metrics: dict[str, np.ndarray]  # metric -> (n_rows, n_k), NaN where excluded
    k_values: tuple[int, ...]
    n_queries: int

    @classmethod
    def from_rows(cls, rows: Iterable[dict], k_values: tuple[int, ...]) -> Rows:
        codes: dict[str, int] = {}
        cols: dict[str, list] = {
            c: [] for c in ("qid", "area", "neg", "l1", "l2", "w", "ex", "reason")
        }
        mets: dict[str, list] = {m: [] for m in METRICS}
        nan = [float("nan")] * len(k_values)
        for r in rows:
            cols["qid"].append(codes.setdefault(r["query_id"], len(codes)))
            cols["area"].append(r["area"])
            cols["neg"].append(bool(r["is_negative"]))
            cols["l1"].append(r["level1"])
            cols["l2"].append(r["level2"])
            cols["w"].append(float(r["bm25_weight"]))
            cols["ex"].append(bool(r["excluded"]))
            cols["reason"].append(r.get("exclusion_reason"))
            for m in METRICS:
                mets[m].append(nan if r["excluded"] else r[m])
        return cls(
            qid=np.asarray(cols["qid"], dtype=np.int64),
            area=np.asarray(cols["area"]),
            negative=np.asarray(cols["neg"], dtype=bool),
            level1=np.asarray(cols["l1"]),
            level2=np.asarray(cols["l2"]),
            weight=np.asarray(cols["w"], dtype=np.float64),
            excluded=np.asarray(cols["ex"], dtype=bool),
            reason=cols["reason"],
            metrics={
                m: np.asarray(v, dtype=np.float64).reshape(-1, len(k_values))
                for m, v in mets.items()
            },
            k_values=k_values,
            n_queries=len(codes),
        )

    def subset(self, mask: np.ndarray) -> Rows:
        return Rows(
            qid=self.qid[mask],
            area=self.area[mask],
            negative=self.negative[mask],
            level1=self.level1[mask],
            level2=self.level2[mask],
            weight=self.weight[mask],
            excluded=self.excluded[mask],
            reason=[r for r, m in zip(self.reason, mask, strict=True) if m],
            metrics={k: v[mask] for k, v in self.metrics.items()},
            k_values=self.k_values,
            n_queries=self.n_queries,
        )

    def scores(
        self,
        *,
        k: int,
        metric: Metric = "recall",
        level1: str | None = None,
        level2: str | None = None,
        weight: float | None = None,
    ) -> dict[int, float]:
        """One score per query: the mean over the matching scorable rows."""
        mask = ~self.excluded
        if level1 is not None:
            mask &= self.level1 == level1
        if level2 is not None:
            mask &= self.level2 == level2
        if weight is not None:
            mask &= np.isclose(self.weight, weight)
        col = self.metrics[metric][mask, self.k_values.index(k)]
        q = self.qid[mask]
        if not len(q):
            return {}
        sums = np.bincount(q, weights=col, minlength=self.n_queries)
        counts = np.bincount(q, minlength=self.n_queries)
        present = np.nonzero(counts)[0]
        return dict(zip(present.tolist(), (sums[present] / counts[present]).tolist(), strict=True))


@dataclass(frozen=True)
class ArmScore:
    label: str
    n: int
    mean: float
    ci_low: float | None
    ci_high: float | None


@dataclass(frozen=True)
class Delta:
    label_a: str
    label_b: str
    n: int
    dropped: int  # queries scorable on only one side
    mean_delta: float
    ci_low: float
    ci_high: float
    p_value: float


def _arm(label: str, s: dict[int, float], rng: np.random.Generator | None) -> ArmScore:
    v = list(s.values())
    lo, hi = bootstrap_ci(v, rng=rng) if rng is not None else (None, None)
    return ArmScore(label, len(v), float(np.mean(v)) if v else float("nan"), lo, hi)


def _delta(
    la: str, lb: str, a: dict[int, float], b: dict[int, float], rng: np.random.Generator
) -> Delta:
    shared = sorted(set(a) & set(b))
    xa, xb = [a[q] for q in shared], [b[q] for q in shared]
    lo, hi, p = paired_bootstrap_test(xa, xb, rng=rng)
    mean = float(np.mean(xa) - np.mean(xb)) if shared else float("nan")
    return Delta(la, lb, len(shared), len(set(a) ^ set(b)), mean, lo, hi, p)


def contrasts(rows: Rows, *, k: int, metric: Metric, weights: tuple[float, ...], seed: int) -> dict:
    """Level 1, Level 2 (within each Level 1) and Level 3 endpoints (within
    each Level 1 x Level 2), plus every configuration's mean."""
    rng = np.random.default_rng(seed)
    l1 = {c: rows.scores(k=k, metric=metric, level1=c) for c in LEVEL1}
    out: dict = {
        "level1": {
            "arms": {c: asdict(_arm(c, s, rng)) for c, s in l1.items()},
            "delta": asdict(
                _delta("present_only", "all_assessed", l1["present_only"], l1["all_assessed"], rng)
            ),
        },
        "level2": {},
        "level3_endpoints": {},
        "configurations": [],
    }
    for c1 in LEVEL1:
        raw = rows.scores(k=k, metric=metric, level1=c1, level2="raw")
        enr = rows.scores(k=k, metric=metric, level1=c1, level2="enriched")
        out["level2"][c1] = {
            "arms": {
                "raw": asdict(_arm(f"{c1}/raw", raw, rng)),
                "enriched": asdict(_arm(f"{c1}/enriched", enr, rng)),
            },
            "delta": asdict(_delta(f"{c1}/enriched", f"{c1}/raw", enr, raw, rng)),
        }
        for c2 in LEVEL2:
            bm25 = rows.scores(k=k, metric=metric, level1=c1, level2=c2, weight=1.0)
            sap = rows.scores(k=k, metric=metric, level1=c1, level2=c2, weight=0.0)
            out["level3_endpoints"][f"{c1}/{c2}"] = asdict(
                _delta(f"{c1}/{c2}/w=1.0", f"{c1}/{c2}/w=0.0", bm25, sap, rng)
            )
            for w in weights:
                s = rows.scores(k=k, metric=metric, level1=c1, level2=c2, weight=w)
                out["configurations"].append(
                    {
                        "level1": c1,
                        "level2": c2,
                        "bm25_weight": w,
                        **asdict(_arm(f"{c1}/{c2}/w={w}", s, None)),
                    }
                )
    return out


def level3_curves(
    rows: Rows, *, k: int, metric: Metric, weights: tuple[float, ...], seed: int
) -> list[dict]:
    rng = np.random.default_rng(seed)
    return [
        {
            "level1": c1,
            "level2": c2,
            "points": [
                {
                    "bm25_weight": w,
                    **asdict(
                        _arm(
                            f"{c1}/{c2}/w={w}",
                            rows.scores(k=k, metric=metric, level1=c1, level2=c2, weight=w),
                            rng,
                        )
                    ),
                }
                for w in weights
            ],
        }
        for c1 in LEVEL1
        for c2 in LEVEL2
    ]


def weight_by_k(rows: Rows, *, metric: Metric, weights: tuple[float, ...], seed: int) -> list[dict]:
    """Every (bm25_weight, K), pooled over Level 1 x Level 2, with CIs."""
    rng = np.random.default_rng(seed)
    return [
        {
            "bm25_weight": w,
            "k": k,
            **asdict(_arm(f"w={w}/k={k}", rows.scores(k=k, metric=metric, weight=w), rng)),
        }
        for w in weights
        for k in rows.k_values
    ]


def best_weight_vs_bm25(
    rows: Rows, *, k: int, metric: Metric, weights: tuple[float, ...], seed: int
) -> dict:
    """POST HOC: the weight with the highest empirical mean (chosen after
    seeing the data) vs bm25_weight = 1.0. Winner's curse: the CI and p-value
    understate the uncertainty of "the best of these weights beats BM25"."""
    rng = np.random.default_rng(seed)
    per = {w: rows.scores(k=k, metric=metric, weight=w) for w in weights}
    best = max(weights, key=lambda w: np.mean(list(per[w].values())) if per[w] else -np.inf)
    bm25 = per.get(1.0) or rows.scores(k=k, metric=metric, weight=1.0)
    return {
        "post_hoc": True,
        "selected_weight": best,
        "delta": asdict(_delta(f"best(w={best})", "w=1.0", per[best], bm25, rng)),
    }


def configurations_by_k(rows: Rows, *, weights: tuple[float, ...]) -> list[dict]:
    """Mean of every metric for all 24 configurations at every K (no CIs):
    the table the reviewer-study configuration is chosen from (OQ-3)."""
    out = []
    for c1 in LEVEL1:
        for c2 in LEVEL2:
            for w in weights:
                for k in rows.k_values:
                    entry: dict = {"level1": c1, "level2": c2, "bm25_weight": w, "k": k}
                    for m in METRICS:
                        s = rows.scores(k=k, metric=m, level1=c1, level2=c2, weight=w)
                        entry[m] = float(np.mean(list(s.values()))) if s else None
                        entry["n"] = len(s)
                    out.append(entry)
    return out


def mrr_k_selection(
    rows: Rows, *, k_values: tuple[int, ...], weights: tuple[float, ...], seed: int
) -> dict:
    """Which is the lowest adequate K for MRR@K (DEVIATIONS.md #60)?

    MRR@K can only rise with K (a first gold passage at rank r counts only
    once K >= r), so each K is compared, paired over queries, with the
    largest K asked for: `delta` = MRR@K - MRR@K_max (<= 0) with a 95% CI,
    and `queries_lost` = the share of queries whose first gold passage lies
    beyond K but within K_max. Pooled over all 24 configurations (each query
    one score), and per configuration (means only)."""
    rng = np.random.default_rng(seed)
    kmax = max(k_values)
    top = rows.scores(k=kmax, metric="mrr")
    pooled = []
    for k in k_values:
        s = rows.scores(k=k, metric="mrr")
        hit_k, hit_max = rows.scores(k=k, metric="hit"), rows.scores(k=kmax, metric="hit")
        lost = [hit_max[q] - hit_k[q] for q in hit_max if q in hit_k]
        pooled.append(
            {
                "k": k,
                **asdict(_arm(f"mrr@{k}", s, rng)),
                "delta_vs_kmax": asdict(_delta(f"mrr@{k}", f"mrr@{kmax}", s, top, rng)),
                "queries_lost": float(np.mean(lost)) if lost else 0.0,
            }
        )
    per_config = []
    for c1 in LEVEL1:
        for c2 in LEVEL2:
            for w in weights:
                ref = rows.scores(k=kmax, metric="mrr", level1=c1, level2=c2, weight=w)
                ref_mean = float(np.mean(list(ref.values()))) if ref else float("nan")
                for k in k_values:
                    s = rows.scores(k=k, metric="mrr", level1=c1, level2=c2, weight=w)
                    mean = float(np.mean(list(s.values()))) if s else float("nan")
                    per_config.append(
                        {
                            "level1": c1,
                            "level2": c2,
                            "bm25_weight": w,
                            "k": k,
                            "mrr": mean,
                            "delta_vs_kmax": mean - ref_mean,
                        }
                    )
    return {
        "k_values": list(k_values),
        "k_max": kmax,
        "pooled": pooled,
        "per_configuration": per_config,
    }


def exclusions(rows: Rows) -> dict:
    ex = rows.excluded
    by_arm = Counter(
        f"{a}/{b}/w={w}"
        for a, b, w, e in zip(rows.level1, rows.level2, rows.weight, ex, strict=True)
        if e
    )
    queries = set(rows.qid[ex].tolist())
    return {
        "rows_excluded": int(ex.sum()),
        "rows_total": len(ex),
        "queries_with_any_exclusion": len(queries),
        "note": "a row is excluded at every K alike (exclusion does not depend on K)",
        "by_arm": dict(sorted(by_arm.items())),
        "by_area": dict(Counter(rows.area[ex].tolist())),
        "by_stratum": {
            "negative": int((ex & rows.negative).sum()),
            "positive": int((ex & ~rows.negative).sum()),
        },
        "by_reason": dict(Counter(r for r, e in zip(rows.reason, ex, strict=True) if e)),
    }


def strata(rows: Rows) -> dict[str, np.ndarray]:
    out = {"overall": np.ones(len(rows.qid), dtype=bool)}
    for a in sorted(set(rows.area.tolist())):
        out[f"area:{a}"] = rows.area == a
    out["negatives"] = rows.negative
    out["positives"] = ~rows.negative
    return out


def summarize(
    rows: Rows,
    *,
    headline_k: int,
    weights: tuple[float, ...],
    mrr_k_values: tuple[int, ...] = (),
    seed: int = DEFAULT_BOOTSTRAP_SEED,
) -> dict:
    """The whole `statistical_summary.json`."""
    if headline_k not in rows.k_values:
        raise ValueError(f"headline K {headline_k} is not in the K grid {rows.k_values}")
    if missing := sorted(set(mrr_k_values) - set(rows.k_values)):
        raise ValueError(f"MRR K value(s) {missing} are not in the K grid {rows.k_values}")
    overall = rows
    out: dict = {
        "headline_k": headline_k,
        "primary_metric": "recall",
        "secondary_metric": "mrr",
        "normalised_metrics": list(NORMALISED),
        "bootstrap": {"resamples": 10_000, "ci": 0.95, "seed": seed, "paired": True},
        "n_queries": rows.n_queries,
        "exclusions": exclusions(rows),
        "strata": {},
        "level3_curves": {
            m: level3_curves(overall, k=headline_k, metric=m, weights=weights, seed=seed)
            for m in CONTRASTED
        },
        "weight_by_k": {
            m: weight_by_k(overall, metric=m, weights=weights, seed=seed)
            for m in ("recall", "hit", *NORMALISED)
        },
        "configurations_by_k": configurations_by_k(overall, weights=weights),
        "mrr_k_selection": mrr_k_selection(
            overall, k_values=mrr_k_values, weights=weights, seed=seed
        )
        if mrr_k_values
        else None,
        "best_weight_vs_bm25": best_weight_vs_bm25(
            overall, k=headline_k, metric="recall", weights=weights, seed=seed
        ),
    }
    for name, mask in strata(rows).items():
        sub = rows.subset(mask)
        out["strata"][name] = {
            "n_queries": len(set(sub.qid.tolist())),
            **{
                str(m): contrasts(sub, k=headline_k, metric=m, weights=weights, seed=seed)
                for m in CONTRASTED
            },
        }
    return out
