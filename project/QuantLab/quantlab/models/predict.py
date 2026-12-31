"""Prediction helpers for the QuantLab model layer.

The public model-layer entry point is :func:`quantlab.models.train.run_model_cv`.
This module holds the small, reusable inference pieces:

* :func:`monthly_rank_ic` -- the validation objective used for hyperparameter
  selection (per-month Spearman Rank IC with the project's minimum-sample rule);
* :func:`predict_scores` -- finite score predictions from a fitted estimator;
* :func:`select_top_k` -- deterministic score-descending / symbol-ascending
  selection per model and signal date, useful when wiring predictions into
  targets (the portfolio layer owns weights and trading).

A *valid* month has at least ``MIN_IC_PAIRS`` (5) paired observations and a
non-constant score cross-section and return cross-section, mirroring the
monthly Rank IC rule in taskbook section 5.  Months that cannot be evaluated
are omitted rather than treated as zero; if no month is valid the candidate
is not estimable and test data is never substituted for validation.
"""

from __future__ import annotations

from typing import Any, Sequence

import numpy as np
import pandas as pd

from ..errors import InputError

#: Model identifiers emitted in ``predictions.model_id`` and ``model_trials``.
MODEL_IDS: tuple[str, ...] = ("ridge", "lightgbm")

#: Canonical prediction table schema, ordered by primary key.
PREDICTION_COLUMNS: list[str] = [
    "model_id",
    "signal_date",
    "symbol",
    "score",
    "training_cutoff",
]

#: Minimum paired observations for a month's Spearman Rank IC to be valid.
MIN_IC_PAIRS: int = 5


def empty_predictions(tz: str = "Asia/Shanghai") -> pd.DataFrame:
    """Return a schema-correct empty predictions table."""

    return pd.DataFrame(
        {
            "model_id": pd.Series([], dtype="object"),
            "signal_date": pd.Series([], dtype="datetime64[ns]"),
            "symbol": pd.Series([], dtype="object"),
            "score": pd.Series([], dtype="float64"),
            "training_cutoff": pd.Series(
                pd.array([], dtype=pd.DatetimeTZDtype(unit="ns", tz=tz))
            ),
        }
    )


def monthly_rank_ic(
    frame: pd.DataFrame,
    *,
    date_col: str = "signal_date",
    score_col: str = "score",
    return_col: str = "forward_return",
    min_pairs: int = MIN_IC_PAIRS,
) -> pd.DataFrame:
    """Compute Spearman Rank IC for each *valid* signal month.

    Parameters
    ----------
    frame:
        Rows with a signal date, a prediction score and a realised
        ``forward_return``.  Rows with non-finite score/return are ignored.
    date_col, score_col, return_col:
        Column names (defaults match the model-layer working frames).
    min_pairs:
        Minimum number of paired observations for a month to be valid.

    Returns
    -------
    pandas.DataFrame
        Columns ``month`` (``YYYY-MM``), ``n_pairs`` and ``rank_ic``, sorted by
        month and containing only valid months.  A month is valid when it has
        at least ``min_pairs`` pairs and both cross-sections have more than one
        distinct value.  Ties are averaged when ranking (Spearman convention).
    """

    if isinstance(min_pairs, bool) or not isinstance(min_pairs, (int, np.integer)) or int(min_pairs) < 2:
        raise InputError(f"min_pairs must be an integer >= 2, got {min_pairs!r}")
    required = [date_col, score_col, return_col]
    missing = [c for c in required if c not in frame.columns]
    if missing:
        raise InputError(f"monthly_rank_ic frame missing columns: {missing}")

    dates = pd.to_datetime(frame[date_col], errors="coerce")
    scores = pd.to_numeric(frame[score_col], errors="coerce").to_numpy(dtype=float)
    returns = pd.to_numeric(frame[return_col], errors="coerce").to_numpy(dtype=float)
    keep = np.isfinite(scores) & np.isfinite(returns) & dates.notna().to_numpy()

    empty = pd.DataFrame({"month": pd.Series([], dtype="object"), "n_pairs": pd.Series([], dtype="int64"), "rank_ic": pd.Series([], dtype="float64")})
    if not keep.any():
        return empty

    work = pd.DataFrame(
        {
            "month": dates.loc[keep].dt.strftime("%Y-%m").to_numpy(),
            "score": scores[keep],
            "ret": returns[keep],
        }
    )

    rows: list[dict[str, Any]] = []
    for month in sorted(work["month"].unique()):
        group = work.loc[work["month"] == month]
        n = int(len(group))
        if n < int(min_pairs):
            continue
        s = group["score"].to_numpy(dtype=float)
        r = group["ret"].to_numpy(dtype=float)
        if np.unique(s).size < 2 or np.unique(r).size < 2:
            continue
        # Pearson correlation of average ranks == Spearman Rank IC.
        sranks = pd.Series(s).rank(method="average").to_numpy(dtype=float)
        rranks = pd.Series(r).rank(method="average").to_numpy(dtype=float)
        sc = sranks - sranks.mean()
        rc = rranks - rranks.mean()
        denom = float(np.sqrt((sc @ sc) * (rc @ rc)))
        if not np.isfinite(denom) or denom <= 0.0:
            continue
        ic = float((sc @ rc) / denom)
        ic = float(min(1.0, max(-1.0, ic)))
        rows.append({"month": str(month), "n_pairs": n, "rank_ic": ic})

    if not rows:
        return empty
    out = pd.DataFrame(rows, columns=["month", "n_pairs", "rank_ic"])
    out["month"] = out["month"].astype(str)
    out["n_pairs"] = out["n_pairs"].astype("int64")
    out["rank_ic"] = out["rank_ic"].astype("float64")
    return out.reset_index(drop=True)


def predict_scores(
    model: Any,
    features: pd.DataFrame,
    feature_cols: Sequence[str],
) -> np.ndarray:
    """Return finite predictions for ``features[feature_cols]``.

    Raises ``InputError`` when the configured feature matrix is incomplete or
    non-finite, or when the estimator returns a non-finite/wrong-length
    prediction vector.  A model is never allowed to silently return ``NaN``
    scores that would later be sorted as if they were valid predictions.
    """

    cols = list(feature_cols)
    missing = [c for c in cols if c not in features.columns]
    if missing:
        raise InputError(f"feature frame missing configured pct columns: {missing}")
    matrix = features.loc[:, cols].to_numpy(dtype=float)
    if not np.isfinite(matrix).all():
        raise InputError("feature matrix contains non-finite values; cannot score")
    if matrix.shape[0] == 0:
        return np.empty(0, dtype=float)

    out = np.asarray(model.predict(matrix), dtype=float).reshape(-1)
    if out.shape[0] != matrix.shape[0]:
        raise InputError(
            f"estimator returned {out.shape[0]} scores for {matrix.shape[0]} rows"
        )
    if not np.isfinite(out).all():
        raise InputError("estimator returned non-finite scores")
    return out


def select_top_k(
    predictions: pd.DataFrame,
    k: int,
    *,
    score_col: str = "score",
) -> pd.DataFrame:
    """Select the top ``k`` predictions per ``(model_id, signal_date)``.

    Ordering is deterministic: score descending, then ``symbol`` ascending for
    exact score ties (no randomness, no dependence on input row order).  A
    1-based ``rank`` column is added; rows are returned sorted by
    ``model_id, signal_date, rank``.  When fewer than ``k`` rows exist for a
    date all of them are returned (the caller decides whether the universe is
    large enough to trade).
    """

    if isinstance(k, bool) or not isinstance(k, (int, np.integer)) or int(k) <= 0:
        raise InputError(f"k must be a positive integer, got {k!r}")
    k = int(k)
    if not isinstance(predictions, pd.DataFrame):
        raise InputError("predictions must be a pandas DataFrame")
    required = ["model_id", "signal_date", "symbol", score_col]
    missing = [c for c in required if c not in predictions.columns]
    if missing:
        raise InputError(f"predictions missing required columns for top-k: {missing}")

    df = predictions.copy()
    if len(df) == 0:
        df["rank"] = pd.Series([], dtype="int64")
        return df.reset_index(drop=True)

    df[score_col] = pd.to_numeric(df[score_col], errors="coerce")
    if df[score_col].isna().any():
        raise InputError("predictions contain missing/invalid score values")
    if not np.isfinite(df[score_col].to_numpy(dtype=float)).all():
        raise InputError("predictions contain non-finite score values")
    df["symbol"] = df["symbol"].astype(str)
    df["model_id"] = df["model_id"].astype(str)
    df["signal_date"] = pd.to_datetime(df["signal_date"])

    df = df.sort_values(
        ["model_id", "signal_date", score_col, "symbol"],
        ascending=[True, True, False, True],
        kind="mergesort",
    )
    df["rank"] = df.groupby(["model_id", "signal_date"], sort=False).cumcount() + 1
    out = df.loc[df["rank"] <= k].copy()
    out["rank"] = out["rank"].astype("int64")
    out = out.sort_values(["model_id", "signal_date", "rank"], kind="mergesort")
    return out.reset_index(drop=True)


__all__ = [
    "MIN_IC_PAIRS",
    "MODEL_IDS",
    "PREDICTION_COLUMNS",
    "empty_predictions",
    "monthly_rank_ic",
    "predict_scores",
    "select_top_k",
]
