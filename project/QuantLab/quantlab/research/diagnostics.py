"""Monthly information-coefficient and quintile diagnostics.

``evaluate_signals(scores, labels)`` joins scores to realised forward labels on
``signal_date, symbol`` (one-to-one), then per signal date (and per
``model_id`` when scores carry a model column) reports:

* Pearson IC and Spearman Rank IC over all evaluable stocks (at least five
  valid pairs and both columns non-constant; otherwise NA with a reason),
* the number of valid pairs ``n``,
* equal-count quintile mean returns from the ex-ante ``score`` (Q1 lowest,
  Q5 highest; ties broken by symbol ascending), their group counts, and
  ``q5_minus_q1``.

A raw Spearman helper is public as :func:`spearman_rank_ic` so the three-stock
worked example (0.9/0.7/0.2 versus 10%/-5%/2% -> 0.5) can be verified without
the monthly-report minimum-sample gate.  ``summarize_ic`` implements the
non-annualised ICIR (mean monthly Rank IC / sample standard deviation).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import numpy as np
import pandas as pd

from quantlab.errors import DataValidationError, InputError

from ._common import (
    coerce_numeric,
    ensure_columns,
    ensure_dataframe,
    ensure_unique,
    normalize_symbols,
    to_naive_dates,
)
from .labels import EVALUABLE_LABEL_STATUSES

MIN_PAIRS = 5
_QUINTILES = 5


# ---------------------------------------------------------------------------
# Raw correlation helpers
# ---------------------------------------------------------------------------
def _clean_pair(score: Any, forward_return: Any) -> tuple[np.ndarray, np.ndarray]:
    s = score if isinstance(score, pd.Series) else pd.Series(score)
    r = forward_return if isinstance(forward_return, pd.Series) else pd.Series(forward_return)
    if len(s) != len(r):
        raise InputError(
            f"score and forward_return must have the same length, got {len(s)} and {len(r)}"
        )
    x = coerce_numeric(s.reset_index(drop=True), name="score").to_numpy(dtype="float64")
    y = coerce_numeric(r.reset_index(drop=True), name="forward_return").to_numpy(dtype="float64")
    mask = np.isfinite(x) & np.isfinite(y)
    return x[mask], y[mask]


def _pearson_arrays(x: np.ndarray, y: np.ndarray) -> float:
    x = np.asarray(x, dtype="float64")
    y = np.asarray(y, dtype="float64")
    if x.size < 2 or y.size < 2:
        return float("nan")
    xc = x - x.mean()
    yc = y - y.mean()
    denom = float(np.sqrt(np.dot(xc, xc) * np.dot(yc, yc)))
    if not np.isfinite(denom) or denom == 0.0:
        return float("nan")
    value = float(np.dot(xc, yc) / denom)
    if not np.isfinite(value):
        return float("nan")
    return float(np.clip(value, -1.0, 1.0))


def _rank_average(x: np.ndarray) -> np.ndarray:
    return pd.Series(x, dtype="float64").rank(method="average").to_numpy(dtype="float64")


def pearson_ic(score: Any, forward_return: Any) -> float:
    """Pearson correlation over finite (score, return) pairs; NA if <2 or constant."""

    x, y = _clean_pair(score, forward_return)
    return _pearson_arrays(x, y)


def spearman_rank_ic(score: Any, forward_return: Any) -> float:
    """Spearman Rank IC (Pearson of average ranks); NA if <2 pairs or constant.

    No monthly-report minimum-sample gate is applied here: the three-stock
    worked example yields exactly 0.5.  :func:`evaluate_signals` applies its
    own ``MIN_PAIRS = 5`` threshold.
    """

    x, y = _clean_pair(score, forward_return)
    if x.size < 2:
        return float("nan")
    return _pearson_arrays(_rank_average(x), _rank_average(y))


# Convenience alias used in prose/tests.
rank_ic = spearman_rank_ic


# ---------------------------------------------------------------------------
# Helpers for quintile assignment
# ---------------------------------------------------------------------------
def _quintile_assignment(score: np.ndarray, symbols: np.ndarray) -> np.ndarray:
    """Return 1..5 group labels from ex-ante score; ties broken by symbol asc.

    Rows are ordered by (score ascending, symbol ascending), given ranks
    1..n, and split with ``pd.qcut(ranks, 5)`` so group sizes differ by at
    most one.  The returned array is aligned to the input order.
    """

    order = pd.DataFrame(
        {
            "score": np.asarray(score, dtype="float64"),
            "symbol": np.asarray(symbols, dtype=object),
        }
    ).sort_values(["score", "symbol"], ascending=[True, True], kind="mergesort")
    ranks = np.arange(1, len(order) + 1, dtype="float64")
    bins = pd.qcut(pd.Series(ranks), _QUINTILES, labels=False, duplicates="drop")
    groups = pd.Series(bins.to_numpy() + 1, index=order.index)
    return groups.reindex(pd.RangeIndex(len(score))).to_numpy(dtype="int64")


# ---------------------------------------------------------------------------
# Empty frames
# ---------------------------------------------------------------------------
def _ic_columns(has_model: bool) -> list[str]:
    return [
        *(["signal_date"] + (["model_id"] if has_model else [])),
        "n",
        "pearson_ic",
        "rank_ic",
        "q5_minus_q1",
        "ic_status",
    ]


def _quintile_columns(has_model: bool) -> list[str]:
    return [
        *(["signal_date"] + (["model_id"] if has_model else [])),
        "n",
        "q1",
        "q2",
        "q3",
        "q4",
        "q5",
        "n_q1",
        "n_q2",
        "n_q3",
        "n_q4",
        "n_q5",
        "q5_minus_q1",
        "quintile_status",
    ]


def _empty_diagnostics(has_model: bool) -> tuple[pd.DataFrame, pd.DataFrame]:
    ic_data: dict[str, Any] = {
        "signal_date": pd.Series([], dtype="datetime64[ns]"),
    }
    if has_model:
        ic_data["model_id"] = pd.Series([], dtype=object)
    ic_data.update(
        {
            "n": pd.Series([], dtype="int64"),
            "pearson_ic": pd.Series([], dtype="float64"),
            "rank_ic": pd.Series([], dtype="float64"),
            "q5_minus_q1": pd.Series([], dtype="float64"),
            "ic_status": pd.Series([], dtype=object),
        }
    )

    q_data: dict[str, Any] = {
        "signal_date": pd.Series([], dtype="datetime64[ns]"),
    }
    if has_model:
        q_data["model_id"] = pd.Series([], dtype=object)
    q_data["n"] = pd.Series([], dtype="int64")
    for g in range(1, _QUINTILES + 1):
        q_data[f"q{g}"] = pd.Series([], dtype="float64")
    for g in range(1, _QUINTILES + 1):
        q_data[f"n_q{g}"] = pd.Series([], dtype="int64")
    q_data["q5_minus_q1"] = pd.Series([], dtype="float64")
    q_data["quintile_status"] = pd.Series([], dtype=object)

    return pd.DataFrame(ic_data), pd.DataFrame(q_data)


# ---------------------------------------------------------------------------
# Main evaluation
# ---------------------------------------------------------------------------
def evaluate_signals(
    scores: pd.DataFrame,
    labels: pd.DataFrame,
    *,
    min_pairs: int = MIN_PAIRS,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Compute monthly IC and quintile return diagnostics.

    Parameters
    ----------
    scores:
        Must contain ``signal_date, symbol, score``.  If a ``model_id`` column
        is present the evaluation is grouped by model and every output row
        carries ``model_id``; otherwise it is grouped by signal date only.
    labels:
        Must contain ``signal_date, symbol, forward_return`` and (normally)
        ``label_status``.  Only evaluable statuses (``ok`` and
        ``delisted_settlement``) with finite returns enter the evaluation.
        Scores are left-joined to labels so months with no realisable labels
        still appear with ``n = 0`` and an insufficient-sample status.
    min_pairs:
        Minimum valid pairs for the IC coefficients (default 5).  The raw
        :func:`spearman_rank_ic` helper is not affected by this threshold.

    Returns
    -------
    monthly_ic:
        ``signal_date, [model_id], n, pearson_ic, rank_ic, q5_minus_q1,
        ic_status``.  Status is one of ``ok``, ``insufficient_sample``,
        ``constant_score``, ``constant_return``, ``constant_both`` or
        ``not_computable``.
    quintile_returns:
        ``signal_date, [model_id], n, q1..q5, n_q1..n_q5, q5_minus_q1,
        quintile_status``.  Q1 is the lowest-score group and Q5 the highest.
        ``quintile_status`` is ``ok`` or ``insufficient_sample`` (quintiles
        need at least five valid pairs).
    """

    if not isinstance(min_pairs, (int, np.integer)) or int(min_pairs) < 2:
        raise InputError(f"min_pairs must be an integer >= 2, got {min_pairs!r}")
    min_pairs = int(min_pairs)

    ensure_dataframe(scores, table="scores")
    ensure_dataframe(labels, table="labels")
    ensure_columns(scores, ["signal_date", "symbol", "score"], table="scores")
    ensure_columns(labels, ["signal_date", "symbol", "forward_return"], table="labels")

    s = scores.copy()
    l = labels.copy()
    s["signal_date"] = to_naive_dates(s["signal_date"], name="scores.signal_date")
    l["signal_date"] = to_naive_dates(l["signal_date"], name="labels.signal_date")
    if bool(s["signal_date"].isna().any()):
        raise DataValidationError("scores.signal_date contains missing dates")
    if bool(l["signal_date"].isna().any()):
        raise DataValidationError("labels.signal_date contains missing dates")
    s["symbol"] = normalize_symbols(s["symbol"], name="scores.symbol")
    l["symbol"] = normalize_symbols(l["symbol"], name="labels.symbol")
    s["score"] = coerce_numeric(s["score"], name="scores.score")
    l["forward_return"] = coerce_numeric(l["forward_return"], name="labels.forward_return")

    has_model = "model_id" in s.columns
    if has_model:
        if bool(s["model_id"].isna().any()):
            raise DataValidationError("scores.model_id contains missing values")
        s["model_id"] = s["model_id"].astype(str)

    # One-to-one key checks before any filtering: duplicate labels would make
    # the join ambiguous, duplicate scores would double count a security.
    ensure_unique(l, ["signal_date", "symbol"], table="labels")
    score_key = ["model_id", "signal_date", "symbol"] if has_model else ["signal_date", "symbol"]
    ensure_unique(s, score_key, table="scores")

    # Only evaluable labels with finite forward returns may enter the diagnostic.
    if "label_status" in l.columns:
        status = l["label_status"].astype(object)
        evaluable = status.isin(EVALUABLE_LABEL_STATUSES).fillna(False)
        l = l.loc[evaluable, ["signal_date", "symbol", "forward_return"]]
    else:
        l = l[["signal_date", "symbol", "forward_return"]]

    if s.empty:
        return _empty_diagnostics(has_model)

    # Only the ex-ante score columns participate; any stray label column on
    # the scores frame (e.g. forward_return) must not leak into diagnostics.
    score_cols = ["signal_date", "symbol", "score"] + (["model_id"] if has_model else [])
    merged = s[score_cols].merge(
        l, on=["signal_date", "symbol"], how="left", validate="many_to_one"
    )

    ic_rows: list[dict[str, Any]] = []
    q_rows: list[dict[str, Any]] = []

    if has_model:
        grouped = merged.groupby(["signal_date", "model_id"], sort=True, dropna=False)
    else:
        grouped = merged.groupby(["signal_date"], sort=True, dropna=False)

    for key, group in grouped:
        if isinstance(key, tuple):
            sig_value = key[0]
            model_value = key[1] if len(key) > 1 else None
        else:
            sig_value = key
            model_value = None

        score_v = group["score"].to_numpy(dtype="float64")
        ret_v = group["forward_return"].to_numpy(dtype="float64")
        sym_v = group["symbol"].to_numpy(dtype=object)
        valid = np.isfinite(score_v) & np.isfinite(ret_v)
        n = int(valid.sum())

        pearson = float("nan")
        rank = float("nan")
        if n < min_pairs:
            ic_status = "insufficient_sample"
        else:
            xs = score_v[valid]
            ys = ret_v[valid]
            constant_score = int(pd.Series(xs).nunique()) <= 1
            constant_return = int(pd.Series(ys).nunique()) <= 1
            if constant_score and constant_return:
                ic_status = "constant_both"
            elif constant_score:
                ic_status = "constant_score"
            elif constant_return:
                ic_status = "constant_return"
            else:
                pearson = _pearson_arrays(xs, ys)
                rank = _pearson_arrays(_rank_average(xs), _rank_average(ys))
                ic_status = (
                    "ok"
                    if (np.isfinite(pearson) and np.isfinite(rank))
                    else "not_computable"
                )

        q_means = np.full(_QUINTILES, np.nan, dtype="float64")
        q_counts = np.zeros(_QUINTILES, dtype="int64")
        q_diff = float("nan")
        if n >= _QUINTILES:
            xs = score_v[valid]
            ys = ret_v[valid]
            sy = sym_v[valid]
            group_id = _quintile_assignment(xs, sy)
            for g in range(1, _QUINTILES + 1):
                mask = group_id == g
                q_counts[g - 1] = int(mask.sum())
                if mask.any():
                    q_means[g - 1] = float(ys[mask].mean())
            q_diff = float(q_means[_QUINTILES - 1] - q_means[0])
            quintile_status = "ok"
        else:
            quintile_status = "insufficient_sample"

        ic_row: dict[str, Any] = {"signal_date": sig_value}
        q_row: dict[str, Any] = {"signal_date": sig_value}
        if has_model:
            ic_row["model_id"] = model_value
            q_row["model_id"] = model_value
        ic_row.update(
            {
                "n": n,
                "pearson_ic": pearson,
                "rank_ic": rank,
                "q5_minus_q1": q_diff,
                "ic_status": ic_status,
            }
        )
        q_row.update({"n": n})
        for g in range(1, _QUINTILES + 1):
            q_row[f"q{g}"] = q_means[g - 1]
        for g in range(1, _QUINTILES + 1):
            q_row[f"n_q{g}"] = int(q_counts[g - 1])
        q_row.update({"q5_minus_q1": q_diff, "quintile_status": quintile_status})
        ic_rows.append(ic_row)
        q_rows.append(q_row)

    monthly_ic = pd.DataFrame(ic_rows, columns=_ic_columns(has_model))
    quintile_returns = pd.DataFrame(q_rows, columns=_quintile_columns(has_model))

    if monthly_ic.empty:
        return _empty_diagnostics(has_model)

    sort_cols = ["signal_date"] + (["model_id"] if has_model else [])
    monthly_ic = monthly_ic.sort_values(sort_cols, kind="mergesort").reset_index(drop=True)
    quintile_returns = quintile_returns.sort_values(sort_cols, kind="mergesort").reset_index(
        drop=True
    )

    # Enforce stable dtypes even when a column happens to be all-NA.
    monthly_ic["n"] = monthly_ic["n"].astype("int64")
    monthly_ic["pearson_ic"] = monthly_ic["pearson_ic"].astype("float64")
    monthly_ic["rank_ic"] = monthly_ic["rank_ic"].astype("float64")
    monthly_ic["q5_minus_q1"] = monthly_ic["q5_minus_q1"].astype("float64")
    monthly_ic["ic_status"] = monthly_ic["ic_status"].astype(object)
    quintile_returns["n"] = quintile_returns["n"].astype("int64")
    for g in range(1, _QUINTILES + 1):
        quintile_returns[f"q{g}"] = quintile_returns[f"q{g}"].astype("float64")
        quintile_returns[f"n_q{g}"] = quintile_returns[f"n_q{g}"].astype("int64")
    quintile_returns["q5_minus_q1"] = quintile_returns["q5_minus_q1"].astype("float64")
    quintile_returns["quintile_status"] = quintile_returns["quintile_status"].astype(object)

    return monthly_ic, quintile_returns


# ---------------------------------------------------------------------------
# IC summary (non-annualised ICIR)
# ---------------------------------------------------------------------------
def summarize_ic(monthly_ic: pd.DataFrame) -> pd.DataFrame:
    """Summarise monthly IC: mean Rank IC, sample std, ICIR and positive rate.

    ICIR = mean monthly Rank IC / sample standard deviation (``ddof=1``) of
    monthly Rank IC, not annualised.  Zero standard deviation or fewer than two
    valid months yields NA.  If ``model_id`` is present the summary is grouped
    by model.
    """

    ensure_dataframe(monthly_ic, table="monthly_ic")
    ensure_columns(monthly_ic, ["rank_ic"], table="monthly_ic")
    has_model = "model_id" in monthly_ic.columns

    if monthly_ic.empty:
        data: dict[str, Any] = {}
        if has_model:
            data["model_id"] = pd.Series([], dtype=object)
        data.update(
            {
                "n_months": pd.Series([], dtype="int64"),
                "mean_pearson_ic": pd.Series([], dtype="float64"),
                "mean_rank_ic": pd.Series([], dtype="float64"),
                "std_rank_ic": pd.Series([], dtype="float64"),
                "icir": pd.Series([], dtype="float64"),
                "positive_rate": pd.Series([], dtype="float64"),
            }
        )
        return pd.DataFrame(data)

    rows: list[dict[str, Any]] = []
    groups = (
        list(monthly_ic.groupby("model_id", sort=True))
        if has_model
        else [("__all__", monthly_ic)]
    )
    for model_value, group in groups:
        rank = pd.to_numeric(group["rank_ic"], errors="coerce").dropna()
        n_months = int(len(rank))
        mean_rank = float(rank.mean()) if n_months else float("nan")
        std_rank = float(rank.std(ddof=1)) if n_months >= 2 else float("nan")
        icir = (
            float(mean_rank / std_rank)
            if np.isfinite(std_rank) and std_rank != 0.0 and np.isfinite(mean_rank)
            else float("nan")
        )
        positive_rate = float((rank > 0).mean()) if n_months else float("nan")
        if "pearson_ic" in group.columns:
            pearson = pd.to_numeric(group["pearson_ic"], errors="coerce").dropna()
            mean_pearson = float(pearson.mean()) if len(pearson) else float("nan")
        else:
            mean_pearson = float("nan")
        row: dict[str, Any] = {}
        if has_model:
            row["model_id"] = model_value
        row.update(
            {
                "n_months": n_months,
                "mean_pearson_ic": mean_pearson,
                "mean_rank_ic": mean_rank,
                "std_rank_ic": std_rank,
                "icir": icir,
                "positive_rate": positive_rate,
            }
        )
        rows.append(row)

    out = pd.DataFrame(rows)
    if has_model:
        out = out.sort_values("model_id", kind="mergesort").reset_index(drop=True)
    return out
