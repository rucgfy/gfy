"""Category-equal-weight B score (four factor categories, 25% each).

This module implements the ``B_cat`` diagnostic requested for the Phase-2
robustness work.  The original ``B_equal_score`` (``B_full``) gives every one
of the eight factors an equal 1/8 weight.  ``B_cat`` instead gives each of
four economic categories a 25% weight:

* momentum  = mean(MOM20, MOM60, MOM120) direction-adjusted percentiles
* reversal  = REV5 direction-adjusted percentile
* volatility = mean(VOL20, VOL60) direction-adjusted percentiles
* turnover  = mean(TURN20, TURN60) direction-adjusted percentiles
* score     = 0.25 * momentum + 0.25 * reversal + 0.25 * volatility + 0.25 * turnover

Everything else mirrors :func:`quantlab.research.factors.score_cross_section`:
the input rows are the already-eligible cross-section (same universe, same
status/ST/missing-factor filters), percentiles use ``rank(method="average",
pct=True)`` after multiplying by the configured sign, the final score is
rounded to 12 decimals so mathematically equal rank sums tie exactly, and
top-k selection breaks ties by ``symbol`` ascending with equal weights
``1 / top_k``.  A month with fewer than ``min_names`` eligible names produces
no targets (``insufficient_universe``), exactly like the original B.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np
import pandas as pd

from quantlab.errors import DataValidationError, InputError
from quantlab.models import select_top_k

#: Fixed four-category definition for B_cat.  The union of these tuples is the
#: canonical eight-factor set (MOM20/60/120, REV5, VOL20/60, TURN20/60).
CATEGORY_FACTORS: dict[str, tuple[str, ...]] = {
    "momentum": ("MOM20", "MOM60", "MOM120"),
    "reversal": ("REV5",),
    "volatility": ("VOL20", "VOL60"),
    "turnover": ("TURN20", "TURN60"),
}

#: Canonical factor order implied by :data:`CATEGORY_FACTORS`.
CATEGORY_EQUAL_FACTORS: tuple[str, ...] = tuple(
    factor for members in CATEGORY_FACTORS.values() for factor in members
)

DEFAULT_MODEL_ID = "B_cat"
TARGET_COLUMNS: tuple[str, ...] = (
    "signal_date",
    "symbol",
    "rank",
    "score",
    "target_weight",
    "model_id",
)


def _as_positive_int(value: Any, *, name: str) -> int:
    if isinstance(value, bool):
        raise InputError(f"config {name!r} must be a positive integer, got {value!r}")
    try:
        number = int(value)
    except (TypeError, ValueError) as exc:
        raise InputError(f"config {name!r} must be a positive integer, got {value!r}") from exc
    if number != value or number <= 0:
        raise InputError(f"config {name!r} must be a positive integer, got {value!r}")
    return number


def _normalise_category_factors(
    category_factors: Mapping[str, Sequence[str]] | None,
) -> dict[str, tuple[str, ...]]:
    """Validate and normalise the category -> factor-member mapping."""

    raw: Any = CATEGORY_FACTORS if category_factors is None else category_factors
    if not isinstance(raw, Mapping) or not raw:
        raise InputError("category_factors must be a non-empty mapping of category -> factors")
    out: dict[str, tuple[str, ...]] = {}
    seen: set[str] = set()
    for category, members in raw.items():
        name = str(category).strip()
        if not name:
            raise InputError("category name must not be empty")
        if name in out:
            raise InputError(f"duplicate category name: {name!r}")
        if isinstance(members, (str, bytes)):
            members = (str(members),)
        try:
            member_list = tuple(str(m).strip() for m in members)
        except TypeError as exc:
            raise InputError(f"category {name!r} members must be a sequence of factor names") from exc
        if not member_list or any(not m for m in member_list):
            raise InputError(f"category {name!r} must contain at least one non-empty factor name")
        if len(set(member_list)) != len(member_list):
            raise InputError(f"category {name!r} contains duplicate factors: {list(member_list)}")
        overlap = seen.intersection(member_list)
        if overlap:
            raise InputError(
                f"factor(s) assigned to more than one category: {sorted(overlap)}"
            )
        out[name] = member_list
        seen.update(member_list)
    return out


def _resolve_factors_and_signs(
    config: Mapping[str, Any] | None,
    factors: Sequence[str] | None,
    signs: Sequence[int] | Mapping[str, int] | None,
) -> tuple[list[str], dict[str, int]]:
    if config is not None:
        if factors is None:
            factors = config.get("factors")
        if signs is None:
            signs = config.get("signs")
    if factors is None:
        raise InputError("factors are required (pass config or factors=...)")
    if isinstance(factors, (str, bytes)):
        factors = [str(factors)]
    try:
        factor_names = [str(f).strip() for f in factors]
    except TypeError as exc:
        raise InputError("factors must be a sequence of factor names") from exc
    if not factor_names or any(not f for f in factor_names):
        raise InputError("factors must be a non-empty sequence of non-empty factor names")
    if len(set(factor_names)) != len(factor_names):
        raise InputError(f"factors contains duplicate names: {factor_names}")

    if signs is None:
        raise InputError("signs are required (pass config or signs=...)")
    if isinstance(signs, Mapping):
        missing = [f for f in factor_names if f not in signs]
        if missing:
            raise InputError(f"signs mapping misses factors: {missing}")
        raw_signs = [signs[f] for f in factor_names]
    else:
        raw_signs = list(signs)
    if len(raw_signs) != len(factor_names):
        raise InputError(
            f"signs length {len(raw_signs)} does not match factors length {len(factor_names)}"
        )
    sign_map: dict[str, int] = {}
    for factor, value in zip(factor_names, raw_signs):
        if isinstance(value, bool):
            raise InputError(f"sign for {factor!r} must be +1 or -1, got {value!r}")
        try:
            sign = int(value)
        except (TypeError, ValueError) as exc:
            raise InputError(f"sign for {factor!r} must be +1 or -1, got {value!r}") from exc
        if sign not in (-1, 1) or float(value) != float(sign):
            raise InputError(f"sign for {factor!r} must be +1 or -1, got {value!r}")
        sign_map[factor] = sign
    return factor_names, sign_map


def _check_category_coverage(
    factor_names: Sequence[str], categories: Mapping[str, Sequence[str]]
) -> None:
    configured = set(factor_names)
    categorised = {factor for members in categories.values() for factor in members}
    outside = sorted(categorised - configured)
    if outside:
        raise InputError(
            f"category factors are not present in config.factors: {outside}; "
            "B_cat is only defined on the complete category mapping"
        )
    uncategorised = sorted(configured - categorised)
    if uncategorised:
        raise InputError(
            f"config factors are not assigned to any category: {uncategorised}; "
            "B_cat requires all configured factors to belong to exactly one category"
        )
    if len(configured) != len(CATEGORY_EQUAL_FACTORS):
        raise InputError(
            f"B_cat requires the canonical {len(CATEGORY_EQUAL_FACTORS)} factors, got {len(configured)}"
        )


def compute_category_equal_scores(
    scores: pd.DataFrame,
    config: Mapping[str, Any] | None = None,
    *,
    factors: Sequence[str] | None = None,
    signs: Sequence[int] | Mapping[str, int] | None = None,
    category_factors: Mapping[str, Sequence[str]] | None = None,
) -> pd.DataFrame:
    """Compute direction-adjusted B_cat scores for one or more signal dates.

    Parameters
    ----------
    scores:
        Eligible cross-section(s) produced by ``score_cross_section`` (or an
        equivalent frame) with ``signal_date``, ``symbol`` and the raw factor
        columns named by ``config.factors``.  Rows are expected to be the
        already-filtered eligible set; missing/non-finite factor values raise
        ``DataValidationError`` instead of being silently dropped.
    config:
        Configuration with ``factors`` and ``signs`` (canonical order must
        cover all eight factors; category mapping defaults to
        :data:`CATEGORY_FACTORS`).
    factors, signs, category_factors:
        Optional explicit overrides (mainly for tests/audits).

    Returns
    -------
    DataFrame with ``signal_date, symbol, <raw factors>, <factor>_pct,
    <category>_score, score, score_rank``.  The final ``score`` is the equal
    25% mean of the four category scores, rounded to 12 decimals; rows are
    ordered by signal date then score descending / symbol ascending, with a
    unique 1-based ``score_rank`` per signal date.
    """

    categories = _normalise_category_factors(category_factors)
    factor_names, sign_map = _resolve_factors_and_signs(config, factors, signs)
    _check_category_coverage(factor_names, categories)

    if not isinstance(scores, pd.DataFrame):
        raise InputError(f"scores must be a pandas DataFrame, got {type(scores).__name__}")
    required = ["signal_date", "symbol", *factor_names]
    missing = [c for c in required if c not in scores.columns]
    if missing:
        raise InputError(f"scores missing required columns for B_cat: {missing}")

    df = scores.loc[:, required].copy()
    df["signal_date"] = pd.to_datetime(df["signal_date"], errors="coerce")
    if bool(df["signal_date"].isna().any()):
        raise DataValidationError("scores.signal_date contains missing/invalid dates")
    df["symbol"] = df["symbol"].astype(str).str.strip()
    if bool((df["symbol"] == "").any()):
        raise DataValidationError("scores.symbol contains empty values")
    duplicate = df.duplicated(subset=["signal_date", "symbol"], keep=False)
    if bool(duplicate.any()):
        examples = (
            df.loc[duplicate, ["signal_date", "symbol"]]
            .drop_duplicates()
            .head(5)
            .astype(str)
            .to_dict("records")
        )
        raise DataValidationError(f"scores have duplicate (signal_date, symbol) rows: {examples}")
    for factor in factor_names:
        values = pd.to_numeric(df[factor], errors="coerce").astype("float64")
        if not np.isfinite(values.to_numpy()).all():
            raise DataValidationError(
                f"scores.{factor} contains missing/non-finite values; B_cat expects the complete eligible cross-section"
            )
        df[factor] = values

    pct_cols = [f"{factor}_pct" for factor in factor_names]
    category_cols = [f"{category}_score" for category in categories]
    if df.empty:
        empty = pd.DataFrame(
            {
                "signal_date": pd.Series([], dtype="datetime64[ns]"),
                "symbol": pd.Series([], dtype=object),
                **{f: pd.Series([], dtype="float64") for f in factor_names},
                **{f"{f}_pct": pd.Series([], dtype="float64") for f in factor_names},
                **{c: pd.Series([], dtype="float64") for c in category_cols},
                "score": pd.Series([], dtype="float64"),
                "score_rank": pd.Series([], dtype="int64"),
            }
        )
        return empty

    parts: list[pd.DataFrame] = []
    for _, group in df.groupby("signal_date", sort=True):
        g = group.copy()
        for factor in factor_names:
            adjusted = g[factor].to_numpy(dtype="float64") * float(sign_map[factor])
            percentile = pd.Series(adjusted, index=g.index).rank(
                method="average", pct=True, ascending=True
            )
            g[f"{factor}_pct"] = percentile.to_numpy(dtype="float64")
        for category, members in categories.items():
            g[f"{category}_score"] = (
                g[[f"{member}_pct" for member in members]]
                .mean(axis=1)
                .to_numpy(dtype="float64")
            )
        # Four categories, equal 25% each.  Use the mean of the category
        # columns so the weights stay 1/len(categories) for any mapping.
        weights = np.full(len(categories), 1.0 / float(len(categories)), dtype="float64")
        g["score"] = np.asarray(
            g[category_cols].to_numpy(dtype="float64") @ weights, dtype="float64"
        ).round(12)
        parts.append(g)

    out = pd.concat(parts, ignore_index=True)
    out = out.sort_values(
        ["signal_date", "score", "symbol"],
        ascending=[True, False, True],
        kind="mergesort",
    ).reset_index(drop=True)
    out["score_rank"] = (
        out.groupby("signal_date", sort=False).cumcount().add(1).astype("int64")
    )
    columns = [
        "signal_date",
        "symbol",
        *factor_names,
        *pct_cols,
        *category_cols,
        "score",
        "score_rank",
    ]
    return out.loc[:, columns].reset_index(drop=True)


def select_category_equal_top_k(
    category_scores: pd.DataFrame,
    config: Mapping[str, Any] | None = None,
    *,
    top_k: int | None = None,
    min_names: int | None = None,
    model_id: str | None = None,
) -> pd.DataFrame:
    """Select equal-weight top-k targets from B_cat scores.

    The guard matches the original B: a signal date with fewer than
    ``min_names`` scored names produces no rows.  Selection is score
    descending then ``symbol`` ascending (via the canonical
    :func:`quantlab.models.select_top_k`), with weight ``1 / top_k``.
    """

    if config is not None:
        if top_k is None:
            top_k = config.get("top_k")
        if min_names is None:
            min_names = config.get("min_names")
        if model_id is None:
            model_id = config.get("category_model_id", DEFAULT_MODEL_ID)
    if top_k is None:
        raise InputError("top_k is required (pass config or top_k=...)")
    if min_names is None:
        raise InputError("min_names is required (pass config or min_names=...)")
    top_k_i = _as_positive_int(top_k, name="top_k")
    min_names_i = _as_positive_int(min_names, name="min_names")
    if top_k_i > min_names_i:
        raise InputError(f"top_k ({top_k_i}) cannot exceed min_names ({min_names_i})")
    model_id_s = DEFAULT_MODEL_ID if model_id is None or str(model_id).strip() == "" else str(model_id)

    if not isinstance(category_scores, pd.DataFrame):
        raise InputError("category_scores must be a pandas DataFrame")
    required = ["signal_date", "symbol", "score"]
    missing = [c for c in required if c not in category_scores.columns]
    if missing:
        raise InputError(f"category_scores missing required columns: {missing}")

    empty = pd.DataFrame(
        {
            "signal_date": pd.Series([], dtype="datetime64[ns]"),
            "symbol": pd.Series([], dtype=object),
            "rank": pd.Series([], dtype="int64"),
            "score": pd.Series([], dtype="float64"),
            "target_weight": pd.Series([], dtype="float64"),
            "model_id": pd.Series([], dtype=object),
        }
    )
    if category_scores.empty:
        return empty

    df = category_scores.loc[:, required].copy()
    df["signal_date"] = pd.to_datetime(df["signal_date"], errors="coerce")
    if bool(df["signal_date"].isna().any()):
        raise DataValidationError("category_scores.signal_date contains missing/invalid dates")
    df["symbol"] = df["symbol"].astype(str)
    df["score"] = pd.to_numeric(df["score"], errors="coerce").astype("float64")
    if not np.isfinite(df["score"].to_numpy()).all():
        raise DataValidationError("category_scores.score contains missing/non-finite values")
    duplicate = df.duplicated(subset=["signal_date", "symbol"], keep=False)
    if bool(duplicate.any()):
        raise DataValidationError("category_scores has duplicate (signal_date, symbol) rows")

    counts = df.groupby("signal_date", sort=True).size()
    valid_dates = counts[counts >= min_names_i].index
    if len(valid_dates) == 0:
        return empty
    df = df.loc[df["signal_date"].isin(valid_dates)].copy()
    df["model_id"] = model_id_s
    selected = select_top_k(df, top_k_i)
    selected["target_weight"] = np.full(len(selected), 1.0 / float(top_k_i), dtype="float64")
    selected["rank"] = selected["rank"].astype("int64")
    out = selected.loc[:, list(TARGET_COLUMNS)].copy()
    return out.sort_values(["signal_date", "rank"], kind="mergesort").reset_index(drop=True)


def category_equal_targets(
    scores: pd.DataFrame,
    config: Mapping[str, Any] | None = None,
    *,
    factors: Sequence[str] | None = None,
    signs: Sequence[int] | Mapping[str, int] | None = None,
    category_factors: Mapping[str, Sequence[str]] | None = None,
    top_k: int | None = None,
    min_names: int | None = None,
    model_id: str | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Convenience wrapper returning ``(category_scores, top_k_targets)``."""

    cat_scores = compute_category_equal_scores(
        scores,
        config,
        factors=factors,
        signs=signs,
        category_factors=category_factors,
    )
    targets = select_category_equal_top_k(
        cat_scores,
        config,
        top_k=top_k,
        min_names=min_names,
        model_id=model_id,
    )
    return cat_scores, targets


__all__ = [
    "CATEGORY_EQUAL_FACTORS",
    "CATEGORY_FACTORS",
    "DEFAULT_MODEL_ID",
    "TARGET_COLUMNS",
    "category_equal_targets",
    "compute_category_equal_scores",
    "select_category_equal_top_k",
]
