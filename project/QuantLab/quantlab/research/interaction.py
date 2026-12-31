"""Pre-specified momentum x low-volatility interaction feature for the C2 control.

C2 is a *structural-prior* control: the momentum x low-volatility interaction
is fixed in advance by taskbook P1.2, not discovered from the data.  This
module only turns the scorer's already direction-adjusted cross-sectional
percentiles into the single column ``INTERACTION_pct``.  It never refits
percentiles, never inspects returns or labels, never uses membership outside
the rows supplied, and has no access to the data generator's latent drift.

Definition (per ``signal_date`` cross-section of the rows supplied)
-------------------------------------------------------------------
For security ``i`` in a cross-section ``G`` (the eligible-universe rows that
``score_cross_section`` / ``_score_panel`` emit for that signal date):

    M_i = (MOM20_pct_i + MOM60_pct_i + MOM120_pct_i) / 3
    V_i = (VOL20_pct_i + VOL60_pct_i) / 2

The five ``*_pct`` columns are the direction-adjusted average-rank
percentiles already produced by the scorer (``raw * sign`` then
``rank(method="average", pct=True)`` within the eligible universe), so a
higher ``M_i`` means stronger momentum and a higher ``V_i`` means lower
volatility (the demo signs are ``-1`` for VOL20/VOL60).  This module does not
apply signs again.

A cross-sectional z-score on ``G`` uses the sample standard deviation
(``ddof=1``) and is clipped to ``[-clip, +clip]``::

    z(x)_i = clip((x_i - mean(x)) / std(x, ddof=1), -clip, +clip)

If fewer than two finite values exist, or the standard deviation is
non-finite or ``<= 1e-12`` (zero variance), every row in that group gets
z = 0.  Non-finite inputs are excluded from the mean/std and receive z = 0.

The feature is::

    INTERACTION_pct_i = z(z(M)_i * z(V)_i)

with the same ``ddof=1`` / clipping / zero-variance rules at both z-score
stages.  ``clip`` defaults to 3.0, matching taskbook P1.2 and the nonlinear
reference in ``quantlab.experiments.phase2_dgp._signal_score``.

Deliberate properties
---------------------
* Only the rows present for a ``signal_date`` define that cross-section.
  Pass the eligible universe (e.g. ``_score_panel(scores, cfg)`` from the
  scorer), not the full simulated security universe, a raw feature panel
  containing non-members, or rows containing future prices.  The generator
  computes its latent drift over all 64 simulated securities; this feature
  deliberately uses the eligible pool only (see the P1.2 scope diagnostic).
* Ties are already handled by the scorer's average-rank percentiles; this
  function does not rank, shuffle or use randomness.
* Evaluation is deterministic: each cross-section is processed in ascending
  ``symbol`` order, so shuffling the input rows gives identical values for
  the same ``(signal_date, symbol)``.  The returned frame preserves the
  caller's row order and columns; a new frame is returned and the input is
  never mutated.
* An empty input returns an empty frame with the added float column.  A
  single-row cross-section has no finite ``ddof=1`` standard deviation and
  yields zero.  Duplicate ``(signal_date, symbol)`` rows raise
  :class:`DataValidationError`; missing columns or an invalid ``clip`` raise
  :class:`InputError`.

Use :func:`interaction_from_components` for a small hand calculation and
:func:`zscore_cross_section` for one z-score stage.  C2 training is wrapped
by ``quantlab.experiments.c2_ridge.run_c2_predictions``.
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
import pandas as pd

from quantlab.errors import DataValidationError, InputError

from ._common import normalize_symbols, to_naive_dates

INTERACTION_FACTOR: str = "INTERACTION"
"""Factor name added to ``cfg["factors"]``; the model layer looks for its ``_pct`` column."""

INTERACTION_PCT_COLUMN: str = "INTERACTION_pct"
MOMENTUM_PCT_COLUMNS: tuple[str, ...] = ("MOM20_pct", "MOM60_pct", "MOM120_pct")
LOW_VOL_PCT_COLUMNS: tuple[str, ...] = ("VOL20_pct", "VOL60_pct")
REQUIRED_PCT_COLUMNS: tuple[str, ...] = MOMENTUM_PCT_COLUMNS + LOW_VOL_PCT_COLUMNS

DEFAULT_CLIP: float = 3.0
ZERO_VARIANCE_TOL: float = 1e-12
"""Sample standard deviations at or below this are treated as zero variance.

It mirrors ``phase2_dgp._zscore`` and avoids dividing by tiny rounding noise
when a cross-section is effectively constant.
"""

__all__ = [
    "DEFAULT_CLIP",
    "INTERACTION_FACTOR",
    "INTERACTION_PCT_COLUMN",
    "LOW_VOL_PCT_COLUMNS",
    "MOMENTUM_PCT_COLUMNS",
    "REQUIRED_PCT_COLUMNS",
    "ZERO_VARIANCE_TOL",
    "attach_interaction_feature",
    "compute_interaction_from_scores",
    "interaction_from_components",
    "zscore_cross_section",
]


def _validate_clip(clip: float) -> float:
    if isinstance(clip, (bool, np.bool_)):
        raise InputError(f"clip must be a finite positive number, got {clip!r}")
    try:
        value = float(clip)
    except (TypeError, ValueError) as exc:
        raise InputError(f"clip must be a finite positive number, got {clip!r}") from exc
    if not np.isfinite(value) or value <= 0.0:
        raise InputError(f"clip must be a finite positive number, got {clip!r}")
    return value


def _as_1d(values: object, *, name: str) -> np.ndarray:
    try:
        arr = np.asarray(values, dtype="float64")
    except (TypeError, ValueError) as exc:
        raise InputError(f"{name} must be a one-dimensional numeric sequence: {exc}") from exc
    if arr.ndim != 1:
        raise InputError(f"{name} must be one-dimensional, got shape {arr.shape}")
    return arr


def zscore_cross_section(values: Sequence[float] | np.ndarray | pd.Series, *, clip: float = DEFAULT_CLIP) -> np.ndarray:
    """Cross-sectional z-score with fixed ``ddof=1``, clipping and zero rules.

    Parameters
    ----------
    values:
        One-dimensional cross-section values, in a deterministic order chosen
        by the caller (``attach_interaction_feature`` sorts by symbol).
    clip:
        Positive clipping bound applied to both tails (default 3.0).

    Returns
    -------
    numpy.ndarray
        ``float64`` vector aligned with ``values``.  Finite values are
        ``clip((x - mean) / std(ddof=1), -clip, +clip)`` where mean and std
        are computed over the finite entries only.  Non-finite entries get 0.
        If fewer than two finite entries exist, or std is non-finite or
        ``<= 1e-12``, the whole vector is 0.  Negative zero is normalised to
        positive zero.
    """
    bound = _validate_clip(clip)
    arr = _as_1d(values, name="values")
    out = np.zeros(arr.shape, dtype="float64")
    finite = np.isfinite(arr)
    if int(finite.sum()) < 2:
        return out
    x = arr[finite]
    mean = float(x.mean())
    std = float(x.std(ddof=1))
    if not np.isfinite(std) or std <= ZERO_VARIANCE_TOL:
        return out
    z = (arr - mean) / std
    z[~finite] = 0.0
    z = np.clip(z, -bound, bound)
    # Canonicalise -0.0 and any overflowed non-finite value to 0.
    z[~np.isfinite(z) | (z == 0.0)] = 0.0
    return z


def interaction_from_components(
    momentum_mean: Sequence[float] | np.ndarray,
    low_vol_mean: Sequence[float] | np.ndarray,
    *,
    clip: float = DEFAULT_CLIP,
) -> np.ndarray:
    """Return ``z(z(M) * z(V))`` from the per-stock row means M and V.

    This is the small hand-calculation helper: build ``M`` and ``V`` from the
    five percentile columns, then pass them here.  ``momentum_mean`` and
    ``low_vol_mean`` must be aligned one-dimensional sequences for a single
    cross-section.
    """
    bound = _validate_clip(clip)
    m = _as_1d(momentum_mean, name="momentum_mean")
    v = _as_1d(low_vol_mean, name="low_vol_mean")
    if m.shape != v.shape:
        raise InputError(
            f"momentum_mean and low_vol_mean must have the same length, got {m.shape} and {v.shape}"
        )
    zm = zscore_cross_section(m, clip=bound)
    zv = zscore_cross_section(v, clip=bound)
    return zscore_cross_section(zm * zv, clip=bound)


def attach_interaction_feature(scores: pd.DataFrame, *, clip: float = DEFAULT_CLIP) -> pd.DataFrame:
    """Attach the pre-specified C2 interaction column to a score panel.

    Parameters
    ----------
    scores:
        Score-panel rows, one per ``(signal_date, symbol)``.  Required columns
        are ``signal_date``, ``symbol`` and the five direction-adjusted
        percentile columns ``MOM20_pct, MOM60_pct, MOM120_pct, VOL20_pct,
        VOL60_pct``.  The rows supplied for each ``signal_date`` *are* the
        cross-section used for M, V and both z-score stages; pass the scorer's
        eligible universe (e.g. ``_score_panel(scores, cfg)``) and do not
        widen it to all simulated securities.  Returns/labels are not inputs.
    clip:
        Positive clipping bound for every z-score stage (default 3.0).

    Returns
    -------
    pandas.DataFrame
        A new frame with the same columns, row order and index as ``scores``
        plus a float64 ``INTERACTION_pct`` column.  An existing
        ``INTERACTION_pct`` column is recomputed in the copy.

    Notes
    -----
    See the module docstring for the exact definition.  Missing columns or an
    invalid ``clip`` raise :class:`InputError`; duplicate
    ``(signal_date, symbol)`` rows, missing symbols or missing dates raise
    :class:`DataValidationError`.  Empty input returns an empty frame with
    the column; a single-row cross-section yields zero.
    """
    if not isinstance(scores, pd.DataFrame):
        raise InputError(f"scores must be a pandas DataFrame, got {type(scores).__name__}")
    bound = _validate_clip(clip)
    required = ["signal_date", "symbol", *REQUIRED_PCT_COLUMNS]
    missing = [col for col in required if col not in scores.columns]
    if missing:
        raise InputError(
            f"scores missing required column(s) for the C2 interaction feature: {missing}; "
            f"expected columns {required}"
        )

    out = scores.copy()
    if len(scores) == 0:
        out[INTERACTION_PCT_COLUMN] = pd.Series(index=out.index, dtype="float64")
        return out

    work = scores.reset_index(drop=True).copy()
    dates = to_naive_dates(work["signal_date"], name="scores.signal_date")
    if bool(dates.isna().any()):
        bad = work.loc[dates.isna(), ["signal_date", "symbol"]].head(3).to_dict("records")
        raise DataValidationError(f"scores.signal_date contains missing/invalid dates, e.g. {bad}")
    symbols = normalize_symbols(work["symbol"], name="scores.symbol")
    if bool((symbols == "").any()):
        raise DataValidationError("scores.symbol contains empty values")
    work["_date"] = dates.to_numpy()
    work["_symbol"] = symbols.to_numpy(dtype=object)

    duplicate = work.duplicated(subset=["_date", "_symbol"], keep=False)
    if bool(duplicate.any()):
        examples = (
            work.loc[duplicate, ["_date", "_symbol"]]
            .drop_duplicates()
            .head(5)
            .assign(_date=lambda f: f["_date"].astype(str))
            .to_dict("records")
        )
        raise DataValidationError(
            f"scores has duplicate (signal_date, symbol) rows ({int(duplicate.sum())} rows), e.g. {examples}"
        )

    for col in REQUIRED_PCT_COLUMNS:
        work[col] = pd.to_numeric(work[col], errors="coerce").to_numpy(
            dtype="float64", na_value=np.nan
        )

    n = int(len(work))
    work["_pos"] = np.arange(n, dtype=np.int64)
    ordered = work.sort_values(["_date", "_symbol"], kind="mergesort").reset_index(drop=True)

    momentum = ordered.loc[:, list(MOMENTUM_PCT_COLUMNS)].to_numpy(dtype="float64")
    low_vol = ordered.loc[:, list(LOW_VOL_PCT_COLUMNS)].to_numpy(dtype="float64")
    # numpy.mean propagates NaN/inf instead of skipping, so a row with any
    # non-finite component has a non-finite M or V and receives z = 0 below.
    m_values = momentum.mean(axis=1)
    v_values = low_vol.mean(axis=1)

    interaction = np.empty(n, dtype="float64")
    for positions in ordered.groupby("_date", sort=True, observed=True).indices.values():
        pos = np.asarray(positions, dtype=np.int64)
        zm = zscore_cross_section(m_values[pos], clip=bound)
        zv = zscore_cross_section(v_values[pos], clip=bound)
        interaction[pos] = zscore_cross_section(zm * zv, clip=bound)

    values = np.empty(n, dtype="float64")
    values[ordered["_pos"].to_numpy(dtype=np.int64)] = interaction
    out[INTERACTION_PCT_COLUMN] = values
    return out


#: Convenience alias: the C2 interaction is computed from the score panel only.
compute_interaction_from_scores = attach_interaction_feature
