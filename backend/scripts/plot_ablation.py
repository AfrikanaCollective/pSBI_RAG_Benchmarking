"""Figures for one evaluation-study run (ARCH-008; PRD-034; `make ablation-plots`).

Drawn from `statistical_summary.json`, so every figure shows exactly the
numbers in the summary:

- `recall_at_k_vs_bm25_weight_by_k.png`: Recall@K vs `bm25_weight`, one
  line per K in `ABLATION_FIGURE_K_VALUES` (default 4, 6, 8, 10), one panel
  per Level 1 x Level 2 arm, as the predecessor drew it;
- `recall_at_k_by_bm25_weight.png`: Recall@K vs K (full grid), one line per
  `bm25_weight`, one panel per Level 1 x Level 2 arm, as the predecessor drew it;
- `mrr_at_k_vs_bm25_weight_by_arm.png`: MRR@K vs `bm25_weight`, one line per
  Level 1 x Level 2 arm, one panel per K in `ABLATION_MRR_K_VALUES`
  (default 4, 6, 8, 10), as the predecessor drew it;
- `capped_recall_at_k_by_bm25_weight.png` and `ndcg_at_k_by_bm25_weight.png`:
  the two gold-size-normalised metrics (DEVIATIONS.md #63) in the layout of
  `recall_at_k_by_bm25_weight.png`. New here; drawn only when the summary
  has them.

The predecessor's three figure scripts (Hospital_RAG_Platform
`scripts/plot_*.py`) re-read the per-query rows; these read the summary.

    python -m scripts.plot_ablation [--run-id ID]   (default: latest run)
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

from app.config import get_settings
from app.eval.ablation.results import SUMMARY, read_json

_ARMS = [(a, b) for a in ("present_only", "all_assessed") for b in ("raw", "enriched")]


def _plt() -> Any:  # matplotlib is an optional extra
    import matplotlib  # noqa: PLC0415

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt  # noqa: PLC0415

    return plt


def render_all(run_dir: Path) -> list[Path]:
    _plt()  # select the Agg backend before seaborn draws
    summary = read_json(run_dir / SUMMARY)
    out: list[Path] = []

    out.append(plot_recall_by_k(summary, run_dir / "recall_at_k_vs_bm25_weight_by_k.png"))

    out.append(plot_recall_by_weight(summary, run_dir / "recall_at_k_by_bm25_weight.png"))
    out.append(plot_mrr_by_k(summary, run_dir / "mrr_at_k_vs_bm25_weight_by_arm.png"))
    have = set(summary["configurations_by_k"][0]) if summary["configurations_by_k"] else set()
    for metric, name in _NORMALISED_FIGURES:
        if metric in have:
            out.append(
                plot_metric_by_weight(
                    summary, run_dir / name, metric=metric, ylabel=_YLABELS[metric]
                )
            )
    return out


_NORMALISED_FIGURES = (
    ("capped_recall", "capped_recall_at_k_by_bm25_weight.png"),
    ("ndcg", "ndcg_at_k_by_bm25_weight.png"),
)
_YLABELS = {
    "recall": "Recall at K",
    "capped_recall": "Capped recall at K",
    "ndcg": "nDCG at K",
}


# The predecessor's MRR-by-arm figure (Hospital_RAG_Platform
# `scripts/plot_mrr_vs_bm25_weight_by_arm.py`), reproduced: 18 x 18 cm, 300 dpi,
# one panel per K lettered A-D, four categorical hues with a distinct marker
# per arm so identity never rests on colour alone.
_CM = 1 / 2.54
_FIGSIZE_CM = 18.0
_DPI = 300
_PANEL_LETTERS = "ABCD"
_ARM_PALETTE = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100"]
_ARM_MARKERS = ["o", "s", "^", "D"]
_L1 = {"present_only": "Present-only", "all_assessed": "All-assessed"}
_L2 = {"raw": "Raw", "enriched": "Enriched"}
_FACETS = [f"{_L1[a]} / {_L2[b]}" for a, b in _ARMS]


def _configs_frame(summary: dict, k_values: tuple[int, ...], metric: str) -> Any:
    import pandas as pd  # noqa: PLC0415 - optional extra

    df = pd.DataFrame(
        [c for c in summary["configurations_by_k"] if c["k"] in k_values and c[metric] is not None]
    )
    missing = sorted(set(k_values) - set(df.k))
    if missing:
        raise ValueError(f"no results for K = {missing}")
    df["facet"] = df.level1.map(_L1) + " / " + df.level2.map(_L2)
    return df


def plot_recall_by_k(summary: dict, out_path: Path) -> Path:
    """Recall@K vs BM25 weight, one line per K in `figure_k_values` (default
    4, 6, 8, 10), one panel per Level 1 x Level 2 arm: the predecessor's
    `recall_at_k_vs_bm25_weight_by_k.png` (Hospital_RAG_Platform
    `scripts/plot_recall_vs_bm25_weight_by_k.py`), reproduced."""
    import seaborn as sns  # noqa: PLC0415 - optional extra

    k_values = tuple(summary.get("figure_k_values") or (4, 6, 8, 10))
    df = _configs_frame(summary, k_values, "recall")
    df["k_label"] = df.k.astype(str)
    hue_order = [str(k) for k in k_values]
    weights = sorted(df.bm25_weight.unique())
    sns.set_theme(style="whitegrid", context="paper")
    g = sns.relplot(
        data=df,
        x="bm25_weight",
        y="recall",
        hue="k_label",
        hue_order=hue_order,
        palette=sns.color_palette("flare", len(hue_order)),
        col="facet",
        col_order=_FACETS,
        col_wrap=2,
        kind="line",
        marker="o",
        markersize=5,
        linewidth=1.5,
        facet_kws={"sharex": True, "sharey": True},
    )
    g.figure.set_size_inches(_FIGSIZE_CM * _CM, _FIGSIZE_CM * _CM)
    g.set(xlim=(-0.05, 1.05), ylim=(0, 1), xticks=weights)
    for ax in g.axes.flat:
        ax.set_xticklabels([f"{w:.1f}" for w in weights])
    g.set_titles("{col_name}")
    g.set_axis_labels("BM25 score weight", "Recall at K")
    sns.move_legend(
        g,
        "lower center",
        ncol=len(hue_order),
        title="Number of context hits, K",
        bbox_to_anchor=(0.5, 0.0),
        frameon=False,
    )
    g.figure.tight_layout(rect=(0, 0.07, 1, 1))
    g.figure.savefig(out_path, dpi=_DPI)
    import matplotlib.pyplot as plt  # noqa: PLC0415

    plt.close(g.figure)
    sns.reset_defaults()
    return out_path


def plot_recall_by_weight(summary: dict, out_path: Path) -> Path:
    """Recall@K vs K (the run's full K grid), one line per BM25 weight, one
    panel per Level 1 x Level 2 arm: the predecessor's
    `recall_at_k_by_bm25_weight.png` (Hospital_RAG_Platform
    `scripts/plot_recall_by_bm25_weight.py`), reproduced."""
    return plot_metric_by_weight(summary, out_path, metric="recall", ylabel=_YLABELS["recall"])


def plot_metric_by_weight(summary: dict, out_path: Path, *, metric: str, ylabel: str) -> Path:
    """`metric`@K vs K, one line per BM25 weight, one panel per Level 1 x
    Level 2 arm (the layout of `recall_at_k_by_bm25_weight.png`)."""
    import seaborn as sns  # noqa: PLC0415 - optional extra

    k_values = tuple(sorted({c["k"] for c in summary["configurations_by_k"]}))
    df = _configs_frame(summary, k_values, metric)
    df["w_label"] = df.bm25_weight.map(lambda w: f"{w:.1f}")
    hue_order = [f"{w:.1f}" for w in sorted(df.bm25_weight.unique())]
    sns.set_theme(style="whitegrid", context="paper")
    g = sns.relplot(
        data=df,
        x="k",
        y=metric,
        hue="w_label",
        hue_order=hue_order,
        palette=sns.color_palette("crest", len(hue_order)),
        col="facet",
        col_order=_FACETS,
        col_wrap=2,
        kind="line",
        marker="o",
        markersize=4,
        linewidth=1.5,
        facet_kws={"sharex": True, "sharey": True},
    )
    g.figure.set_size_inches(_FIGSIZE_CM * _CM, _FIGSIZE_CM * _CM)
    g.set(xlim=(min(k_values) - 1, max(k_values) + 1), ylim=(0, 1), xticks=list(k_values))
    g.set_titles("{col_name}")
    g.set_axis_labels("Number of context hits, K", ylabel)
    sns.move_legend(
        g,
        "lower center",
        ncol=len(hue_order),
        title="BM25 score weight",
        bbox_to_anchor=(0.5, 0.0),
        frameon=False,
        columnspacing=0.8,
        handlelength=1.2,
    )
    g.figure.tight_layout(rect=(0, 0.07, 1, 1))
    g.figure.savefig(out_path, dpi=_DPI)
    import matplotlib.pyplot as plt  # noqa: PLC0415

    plt.close(g.figure)
    sns.reset_defaults()
    return out_path


def plot_mrr_by_k(summary: dict, out_path: Path) -> Path:
    """MRR@K vs BM25 weight, one line per Level 1 x Level 2 arm, one panel per
    K in `ABLATION_MRR_K_VALUES` (at most four)."""
    import seaborn as sns  # noqa: PLC0415 - optional extra

    sel = summary.get("mrr_k_selection") or {}
    k_values = tuple(sel.get("k_values") or ())
    if not 1 <= len(k_values) <= len(_PANEL_LETTERS):
        raise ValueError(f"need 1-{len(_PANEL_LETTERS)} MRR K values, got {k_values}")
    df = _configs_frame(summary, k_values, "mrr")
    df["panel"] = df.k.map(lambda k: f"K={k}")
    weights = sorted(df.bm25_weight.unique())
    sns.set_theme(style="whitegrid", context="paper")
    g = sns.relplot(
        data=df,
        x="bm25_weight",
        y="mrr",
        hue="facet",
        hue_order=_FACETS,
        palette=_ARM_PALETTE,
        style="facet",
        style_order=_FACETS,
        markers=_ARM_MARKERS,
        dashes=[(1, 0)] * 4,
        col="panel",
        col_order=[f"K={k}" for k in k_values],
        col_wrap=min(2, len(k_values)),
        kind="line",
        markersize=5,
        linewidth=1.5,
        facet_kws={"sharex": True, "sharey": True},
    )
    g.figure.set_size_inches(_FIGSIZE_CM * _CM, _FIGSIZE_CM * _CM)
    g.set(xlim=(-0.05, 1.05), ylim=(0, 1), xticks=weights)
    g.set_titles("{col_name}")
    for letter, ax in zip(_PANEL_LETTERS, g.axes.flat, strict=False):
        ax.set_xticklabels([f"{w:.1f}" for w in weights])
        ax.text(-0.12, 1.06, letter, transform=ax.transAxes, fontsize=12, fontweight="bold")
    g.set_axis_labels("BM25 score weight", "Mean Reciprocal Rank (MRR)")
    sns.move_legend(
        g,
        "lower center",
        ncol=2,
        title="Level 1 / Level 2 arm",
        bbox_to_anchor=(0.5, 0.0),
        frameon=False,
    )
    g.figure.tight_layout(rect=(0, 0.1, 1, 1))
    g.figure.savefig(out_path, dpi=_DPI)
    import matplotlib.pyplot as plt  # noqa: PLC0415

    plt.close(g.figure)
    sns.reset_defaults()
    return out_path


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--run-id")
    p.add_argument("--results-root", type=Path, default=None)
    args = p.parse_args(argv)
    root = args.results_root or Path(get_settings().ablation_results_dir)
    if args.run_id:
        run_dir = root / args.run_id
    else:
        runs = sorted(d for d in root.iterdir() if (d / SUMMARY).exists()) if root.exists() else []
        if not runs:
            print(f"[plots] no completed run under {root}")
            return 1
        run_dir = runs[-1]
    for path in render_all(run_dir):
        print(f"[plots] wrote {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
