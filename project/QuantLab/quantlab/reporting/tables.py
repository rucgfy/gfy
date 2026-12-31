"""Pure table helpers for evaluation, top-30 diagnostics and inference.

These helpers never read files; the pipeline calls them on computed frames and
then writes the results under runs/{run_id}/metrics.
"""

from __future__ import annotations

from typing import Iterable, Mapping, Optional, Sequence

import numpy as np
import pandas as pd

EVALUABLE_LABEL_STATUSES = {"ok", "delisted_settlement"}

STRATEGY_LABELS = {
    "A_equal_weight": "A_equal_weight",
    "B_equal_score": "B_equal_score",
    "C_ridge": "C_ridge",
    "D_lightgbm": "D_lightgbm",
    "E1_inverse_vol": "E1_inverse_vol",
    "E2_min_variance": "E2_min_variance",
}

MODEL_STRATEGY = {
    "equal_score": "B_equal_score",
    "ridge": "C_ridge",
    "lightgbm": "D_lightgbm",
}


def block_bootstrap_ci(
    values: Sequence[float] | pd.Series,
    *,
    block_len: int = 6,
    n_boot: int = 10000,
    seed: int = 42,
    alpha: float = 0.05,
) -> dict[str, float]:
    """Circular block bootstrap confidence interval for a mean.

    The unit is the month, matching the dependent observations.  Blocks are
    drawn circularly so the edge months keep nontrivial inclusion
    probabilities.  Returns NaN fields for an empty sample.
    """

    x = np.asarray(pd.Series(values, dtype="float64").dropna(), dtype=float)
    n = int(x.size)
    if n == 0:
        return {"mean": np.nan, "ci_low": np.nan, "ci_high": np.nan, "n": 0, "block_len": 0}
    b = max(1, min(int(block_len), n))
    rng = np.random.default_rng(seed)
    n_blocks = int(np.ceil(n / b))
    means = np.empty(n_boot, dtype=float)
    for i in range(n_boot):
        starts = rng.integers(0, n, size=n_blocks)
        idx = (starts[:, None] + np.arange(b)[None, :]) % n
        means[i] = float(x[idx.ravel()[:n]].mean())
    lo, hi = np.quantile(means, [alpha / 2.0, 1.0 - alpha / 2.0])
    return {
        "mean": float(x.mean()),
        "ci_low": float(lo),
        "ci_high": float(hi),
        "n": n,
        "block_len": b,
    }


def _tie_sort(frame: pd.DataFrame, value_col: str, *, ascending: bool) -> pd.DataFrame:
    return frame.sort_values(
        [value_col, "symbol"], ascending=[ascending, True], kind="mergesort"
    ).reset_index(drop=True)


def compute_top30_metrics(
    predictions: pd.DataFrame,
    labels: pd.DataFrame,
    *,
    top_k: int = 30,
    model_ids: Optional[Iterable[str]] = None,
) -> pd.DataFrame:
    """Signal-level top-K diagnostics, strictly using scores known ex ante.

    ``predictions`` must contain signal_date, symbol, model_id, score (or a
    single-model frame without model_id).  ``labels`` contains
    signal_date, symbol, forward_return, label_status.  The realized top-K is
    defined only for a month with at least K evaluable labels, ranked by
    forward_return descending then symbol ascending.  ``precision_at_30`` is
    the overlap with the predicted top-K divided by K; random baseline is
    approximately K / N.
    """

    if "model_id" not in predictions.columns:
        predictions = predictions.assign(model_id="equal_score")
    if model_ids is None:
        model_ids = sorted(predictions["model_id"].dropna().unique().tolist())
    model_ids = list(model_ids)
    labels_ok = labels.loc[
        labels["label_status"].isin(EVALUABLE_LABEL_STATUSES)
        & np.isfinite(pd.to_numeric(labels["forward_return"], errors="coerce"))
    ].copy()
    labels_ok["forward_return"] = pd.to_numeric(labels_ok["forward_return"], errors="coerce")

    rows: list[dict] = []
    for model_id in model_ids:
        ms = predictions.loc[predictions["model_id"] == model_id].copy()
        if ms.empty:
            continue
        prior: set[str] | None = None
        for signal_date, grp in ms.groupby("signal_date", sort=True):
            grp = grp.drop_duplicates(["signal_date", "symbol"]).copy()
            grp["score"] = pd.to_numeric(grp["score"], errors="coerce")
            grp = grp.loc[grp["score"].notna()]
            ranked = _tie_sort(grp, "score", ascending=False)
            pred_top = ranked.head(top_k)
            n_universe = int(len(ranked))
            row: dict = {
                "signal_date": pd.Timestamp(signal_date),
                "model_id": model_id,
                "n_universe": n_universe,
                "n_pred": int(len(pred_top)),
                "precision_at_30": np.nan,
                "top30_gross_return": np.nan,
                "universe_mean_return": np.nan,
                "top30_excess_vs_A": np.nan,
                "score_gap_30_31": np.nan,
                "top30_turnover": np.nan,
                "n_labels": 0,
                "n_actual_top": 0,
            }
            if n_universe >= top_k + 1:
                row["score_gap_30_31"] = float(ranked["score"].iloc[top_k - 1] - ranked["score"].iloc[top_k])

            month_labels = labels_ok.loc[labels_ok["signal_date"] == signal_date].copy()
            avail = month_labels[month_labels["symbol"].isin(ranked["symbol"])]
            row["n_labels"] = int(len(avail))
            if len(avail) >= 1:
                row["universe_mean_return"] = float(avail["forward_return"].mean())
            if len(pred_top) == top_k:
                pred_ret = pred_top[["symbol", "score"]].merge(
                    month_labels[["symbol", "forward_return"]], on="symbol", how="inner"
                )
                if len(pred_ret) == top_k:
                    row["top30_gross_return"] = float(pred_ret["forward_return"].mean())
                    if np.isfinite(row["universe_mean_return"]):
                        row["top30_excess_vs_A"] = row["top30_gross_return"] - row["universe_mean_return"]
                if len(avail) >= top_k:
                    actual_top = _tie_sort(avail, "forward_return", ascending=False).head(top_k)
                    row["n_actual_top"] = int(len(actual_top))
                    overlap = len(set(pred_top["symbol"]) & set(actual_top["symbol"]))
                    row["precision_at_30"] = float(overlap / top_k)

            if prior is not None and len(pred_top) == top_k:
                row["top30_turnover"] = float(1.0 - len(prior & set(pred_top["symbol"])) / top_k)
            if len(pred_top) == top_k:
                prior = set(pred_top["symbol"])
            rows.append(row)

    out = pd.DataFrame(rows)
    if out.empty:
        return pd.DataFrame(
            columns=[
                "signal_date",
                "model_id",
                "n_universe",
                "n_pred",
                "precision_at_30",
                "top30_gross_return",
                "universe_mean_return",
                "top30_excess_vs_A",
                "score_gap_30_31",
                "top30_turnover",
                "n_labels",
                "n_actual_top",
            ]
        )
    return out


def paired_difference_stats(
    frame: pd.DataFrame,
    *,
    value_col: str,
    group_col: str,
    left: str,
    right: str,
    date_col: str = "signal_date",
    seed: int = 42,
    block_len: int = 6,
    n_boot: int = 10000,
) -> dict:
    """Paired (left minus right) monthly mean with block-bootstrap CI."""

    tmp = frame.loc[frame[group_col].isin([left, right]), [date_col, group_col, value_col]].copy()
    tmp[value_col] = pd.to_numeric(tmp[value_col], errors="coerce")
    tmp = tmp.dropna(subset=[value_col])
    wide = tmp.pivot_table(index=date_col, columns=group_col, values=value_col, aggfunc="mean")
    if left not in wide.columns or right not in wide.columns:
        return {"comparison": f"{left}_minus_{right}", "n_months": 0, "mean_diff": np.nan,
                "ci_low": np.nan, "ci_high": np.nan, "win_rate": np.nan, "std_diff": np.nan}
    diff = (wide[left] - wide[right]).dropna().sort_index()
    ci = block_bootstrap_ci(diff, block_len=block_len, n_boot=n_boot, seed=seed)
    return {
        "comparison": f"{left}_minus_{right}",
        "n_months": int(diff.size),
        "mean_diff": ci["mean"],
        "ci_low": ci["ci_low"],
        "ci_high": ci["ci_high"],
        "win_rate": float((diff > 0).mean()) if len(diff) else np.nan,
        "std_diff": float(diff.std(ddof=1)) if len(diff) > 1 else np.nan,
        "t_stat": float(diff.mean() / (diff.std(ddof=1) / np.sqrt(len(diff)))) if len(diff) > 1 and diff.std(ddof=1) > 0 else np.nan,
    }


def annual_table(monthly_returns: pd.DataFrame, *, return_col: str = "return") -> pd.DataFrame:
    """Compound monthly holding-period returns by calendar year of signal."""

    if monthly_returns.empty:
        return pd.DataFrame(columns=["sample", "strategy_id", "year", "n_months", "return"])
    d = monthly_returns.copy()
    d["year"] = pd.to_datetime(d["signal_date"]).dt.year
    rows = []
    for (sample, strategy, year), g in d.groupby(["sample", "strategy_id", "year"], sort=True):
        r = pd.to_numeric(g[return_col], errors="coerce").dropna()
        rows.append({"sample": sample, "strategy_id": strategy, "year": int(year),
                     "n_months": int(len(r)), "return": float(np.prod(1.0 + r) - 1.0)})
    return pd.DataFrame(rows)


def block_bootstrap_series_summary(values: pd.Series, seed: int = 42) -> dict:
    return block_bootstrap_ci(values, seed=seed)


def model_rank_summary(monthly_ic: pd.DataFrame) -> pd.DataFrame:
    """Aggregate monthly Rank IC by sample and model_ID."""

    rows = []
    if monthly_ic is None or monthly_ic.empty:
        return pd.DataFrame(columns=["sample", "model_id", "n_months", "mean_rank_ic", "std_rank_ic",
                                     "icir", "hit_rate", "mean_q5_minus_q1"])
    for (sample, model), g in monthly_ic.groupby(["sample", "model_id"], dropna=False, sort=True):
        r = pd.to_numeric(g["rank_ic"], errors="coerce").dropna()
        mean = float(r.mean()) if len(r) else np.nan
        sd = float(r.std(ddof=1)) if len(r) > 1 else np.nan
        q = pd.to_numeric(g.get("q5_minus_q1", pd.Series(dtype=float)), errors="coerce").dropna()
        rows.append({
            "sample": sample,
            "model_id": model,
            "n_months": int(len(r)),
            "mean_rank_ic": mean,
            "std_rank_ic": sd,
            "icir": mean / sd if (np.isfinite(sd) and sd > 0) else np.nan,
            "hit_rate": float((r > 0).mean()) if len(r) else np.nan,
            "mean_q5_minus_q1": float(q.mean()) if len(q) else np.nan,
        })
    return pd.DataFrame(rows)
