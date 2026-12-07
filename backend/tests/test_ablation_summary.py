"""Statistical summary (ARCH-008; PRD-032/033/033a): pooling, paired
contrasts, exclusions, strata, post-hoc best weight."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.eval.ablation.results import SUMMARY, write_json
from app.eval.ablation.summary import Rows, summarize

K = (2, 4)
W = (0.0, 0.5, 1.0)


def _row(  # noqa: PLR0913, PLR0917
    q: int, area: str, neg: bool, l1: str, l2: str, w: float, recall: float, *, excluded=False
):  # noqa: ANN001, ANN202
    base = {
        "query_id": f"q{q}",
        "patient_id": f"p{q}",
        "area": area,
        "is_negative": neg,
        "level1": l1,
        "level2": l2,
        "bm25_weight": w,
        "excluded": excluded,
    }
    if excluded:
        return {**base, "exclusion_reason": "empty ranking"}
    return {
        **base,
        "exclusion_reason": None,
        "recall": [recall, recall],
        "mrr": [recall, recall],
        "hit": [float(recall > 0)] * 2,
        "capped_recall": [min(1.0, 2 * recall)] * 2,
        "ndcg": [recall, recall],
    }


def _rows(exclude: bool = False) -> list[dict]:
    """all_assessed beats present_only by 0.2; enriched beats raw by 0.1;
    recall rises with the BM25 weight."""
    out = []
    for q in range(8):
        area = "assessment" if q < 4 else "investigations"
        for l1, b1 in (("present_only", 0.0), ("all_assessed", 0.2)):
            for l2, b2 in (("raw", 0.0), ("enriched", 0.1)):
                for w in W:
                    ex = exclude and q == 0 and l1 == "present_only" and w == 1.0
                    out.append(
                        _row(q, area, q % 2 == 0, l1, l2, w, 0.3 + b1 + b2 + 0.2 * w, excluded=ex)
                    )
    return out


def test_contrasts_recover_the_built_in_differences() -> None:
    s = summarize(Rows.from_rows(_rows(), K), headline_k=2, weights=W)
    o = s["strata"]["overall"]["recall"]
    assert o["level1"]["delta"]["mean_delta"] == pytest.approx(-0.2)
    assert o["level2"]["all_assessed"]["delta"]["mean_delta"] == pytest.approx(0.1)
    assert o["level3_endpoints"]["present_only/raw"]["mean_delta"] == pytest.approx(0.2)
    assert o["level1"]["delta"]["n"] == 8
    assert (
        s["best_weight_vs_bm25"]["selected_weight"] == 1.0 and s["best_weight_vs_bm25"]["post_hoc"]
    )
    assert len(s["configurations_by_k"]) == 2 * 2 * 3 * 2


def test_strata_cover_areas_and_negatives() -> None:
    s = summarize(Rows.from_rows(_rows(), K), headline_k=2, weights=W)
    assert set(s["strata"]) == {
        "overall",
        "area:assessment",
        "area:investigations",
        "negatives",
        "positives",
    }
    assert s["strata"]["negatives"]["n_queries"] == 4


def test_exclusions_are_counted_and_dropped_from_pairing_only_where_unscorable() -> None:
    s = summarize(Rows.from_rows(_rows(exclude=True), K), headline_k=2, weights=W)
    ex = s["exclusions"]
    assert ex["rows_excluded"] == 2  # q0, present_only, w=1.0, raw + enriched
    assert ex["by_area"] == {"assessment": 2} and ex["by_stratum"]["negative"] == 2
    assert ex["by_reason"] == {"empty ranking": 2}
    end = s["strata"]["overall"]["recall"]["level3_endpoints"]["present_only/raw"]
    assert end["n"] == 7 and end["dropped"] == 1
    # pooled Level 1 still has q0 on both sides (other weights are scorable)
    assert s["strata"]["overall"]["recall"]["level1"]["delta"]["n"] == 8


def test_normalised_metrics_get_contrasts_and_stay_secondary() -> None:
    """DEVIATIONS.md #63: Recall@K stays primary; capped recall and nDCG are
    contrasted in every stratum and tabulated per configuration."""
    s = summarize(Rows.from_rows(_rows(), K), headline_k=2, weights=W)
    assert s["primary_metric"] == "recall"
    assert s["normalised_metrics"] == ["capped_recall", "ndcg"]
    for m in ("capped_recall", "ndcg"):
        assert "level1" in s["strata"]["area:assessment"][m]
        assert all(m in c for c in s["configurations_by_k"])
        assert m in s["weight_by_k"] and m in s["level3_curves"]


def test_headline_k_must_be_in_the_grid() -> None:
    with pytest.raises(ValueError):
        summarize(Rows.from_rows(_rows(), K), headline_k=12, weights=W)


def test_figures_render_from_the_summary(tmp_path: Path) -> None:
    pytest.importorskip("matplotlib")
    from scripts.plot_ablation import render_all  # noqa: PLC0415

    s = summarize(Rows.from_rows(_rows(), K), headline_k=2, weights=W, mrr_k_values=K)
    s["figure_k_values"] = list(K)
    write_json(tmp_path / SUMMARY, s)
    paths = render_all(tmp_path)
    assert len(paths) == 5 and all(p.stat().st_size > 1000 for p in paths)
    assert [p.name for p in paths] == [
        "recall_at_k_vs_bm25_weight_by_k.png",
        "recall_at_k_by_bm25_weight.png",
        "mrr_at_k_vs_bm25_weight_by_arm.png",
        "capped_recall_at_k_by_bm25_weight.png",
        "ndcg_at_k_by_bm25_weight.png",
    ]
    json.loads((tmp_path / SUMMARY).read_text())


def _ranked_rows() -> list[dict]:
    """q0 finds its first gold passage at rank 1, q1 at rank 3 (so MRR@2 = 0,
    MRR@4 = 1/3), in every configuration."""
    out = []
    for q, rr in ((0, (1.0, 1.0)), (1, (0.0, 1 / 3))):
        for l1 in ("present_only", "all_assessed"):
            for l2 in ("raw", "enriched"):
                for w in W:
                    row = _row(q, "assessment", False, l1, l2, w, 0.5)
                    row["mrr"] = list(rr)
                    row["hit"] = [float(rr[0] > 0), 1.0]
                    out.append(row)
    return out


def test_mrr_k_selection_compares_each_k_with_the_largest() -> None:
    s = summarize(Rows.from_rows(_ranked_rows(), K), headline_k=2, weights=W, mrr_k_values=K)
    sel = s["mrr_k_selection"]
    assert sel["k_max"] == 4
    at2, at4 = sel["pooled"]
    assert at2["mean"] == pytest.approx(0.5) and at4["mean"] == pytest.approx((1 + 1 / 3) / 2)
    assert at2["delta_vs_kmax"]["mean_delta"] == pytest.approx(-1 / 6)
    assert at2["queries_lost"] == pytest.approx(0.5) and at4["queries_lost"] == 0.0
    assert len(sel["per_configuration"]) == 2 * 2 * 3 * 2
    with pytest.raises(ValueError, match="MRR K"):
        summarize(Rows.from_rows(_ranked_rows(), K), headline_k=2, weights=W, mrr_k_values=(3,))
