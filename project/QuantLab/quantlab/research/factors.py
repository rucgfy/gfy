"""Cross-sectional factor scoring, target construction and coverage audit.

The scoring rules are fixed by the taskbook (section 4.2):

1. Take the active universe at ``signal_date`` and left-join that day's factor
   values.  Exclude securities that are ST, not ``normal``, or missing any
   configured factor.  The same eligible set is used for every factor.
2. Multiply each factor by its configured direction, convert to an in-section
   percentile with ``rank(method="average", pct=True)`` and average the
   direction-adjusted percentiles with equal weights.  Ties on the total score
   are broken by ``symbol`` ascending.
3. Take the top ``top_k`` names with equal weight ``1 / top_k``.  If fewer than
   ``min_names`` securities are eligible the target list is empty and the
   coverage record carries ``status="insufficient_universe"``; no trading
   should occur in that month.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

import numpy as np
import pandas as pd

from quantlab.errors import DataValidationError, InputError

from ._common import (
    coerce_numeric,
    ensure_columns,
    ensure_dataframe,
    normalize_symbols,
    to_naive_dates,
    to_nullable_bool,
    to_single_date,
)

DEFAULT_MODEL_ID = "equal_score"
TARGET_COLUMNS: tuple[str, ...] = (
    "signal_date",
    "symbol",
    "rank",
    "score",
    "target_weight",
    "model_id",
)


# ---------------------------------------------------------------------------
# Config parsing
# ---------------------------------------------------------------------------
def _as_int(value: Any, *, name: str, minimum: int = 1) -> int:
    try:
        if isinstance(value, bool):
            raise ValueError("bool is not an integer count")
        number = int(value)
        if float(value) != float(number):
            raise ValueError("not an integer")
    except Exception as exc:
        raise InputError(f"config {name!r} must be an integer, got {value!r}") from exc
    if number < minimum:
        raise InputError(f"config {name!r} must be >= {minimum}, got {number}")
    return number


def _parse_scoring_config(config: Mapping[str, Any]) -> tuple[list[str], list[int], int, int, str]:
    if not isinstance(config, Mapping):
        raise InputError(f"config must be a mapping, got {type(config).__name__}")
    missing = [k for k in ("factors", "signs", "top_k", "min_names") if k not in config]
    if missing:
        raise InputError(f"config missing required key(s) for scoring: {missing}")

    raw_factors = config["factors"]
    if isinstance(raw_factors, str):
        raw_factors = [raw_factors]
    factors = [str(f) for f in raw_factors]
    if not factors:
        raise InputError("config 'factors' must not be empty")
    if len(set(factors)) != len(factors):
        raise InputError(f"config 'factors' contains duplicates: {factors}")

    raw_signs = config["signs"]
    if isinstance(raw_signs, Mapping):
        missing_signs = [f for f in factors if f not in raw_signs]
        if missing_signs:
            raise InputError(f"config 'signs' mapping misses factors: {missing_signs}")
        signs = [int(raw_signs[f]) for f in factors]
    else:
        signs = [int(s) for s in raw_signs]
    if len(signs) != len(factors):
        raise InputError(
            f"config 'signs' length {len(signs)} does not match 'factors' length {len(factors)}"
        )
    if any(s not in (-1, 1) for s in signs):
        raise InputError(f"config 'signs' must contain only +1/-1, got {signs}")

    top_k = _as_int(config["top_k"], name="top_k")
    min_names = _as_int(config["min_names"], name="min_names")
    if top_k > min_names:
        raise InputError(f"config top_k ({top_k}) cannot exceed min_names ({min_names})")

    model_id = config.get("model_id", DEFAULT_MODEL_ID)
    if model_id is None or str(model_id).strip() == "":
        model_id = DEFAULT_MODEL_ID
    model_id = str(model_id)

    return factors, signs, top_k, min_names, model_id


# ---------------------------------------------------------------------------
# Members
# ---------------------------------------------------------------------------
def _active_symbols(members: Any, signal_date: pd.Timestamp) -> list[str]:
    """Return the sorted active symbol list at ``signal_date`` (left-closed)."""

    if members is None:
        raise InputError("members is required (symbol list/Series or a members DataFrame)")
    if isinstance(members, pd.DataFrame):
        m = members.copy()
        ensure_columns(m, ["symbol"], table="members")
        m["symbol"] = normalize_symbols(m["symbol"], name="members.symbol")

        active = pd.Series(True, index=m.index)
        if "in_date" in m.columns:
            in_dates = to_naive_dates(m["in_date"], name="members.in_date")
            if bool(in_dates.isna().any()):
                raise DataValidationError("members.in_date contains missing dates")
            active &= in_dates <= signal_date
        if "out_date" in m.columns:
            out_dates = to_naive_dates(m["out_date"], name="members.out_date")
            # out_date is the first day the security is no longer a member.
            active &= out_dates.isna() | (out_dates > signal_date)

        selected = m.loc[active, "symbol"]
        duplicates = selected[selected.duplicated(keep=False)]
        if not duplicates.empty:
            examples = sorted(duplicates.unique().tolist())[:5]
            raise DataValidationError(
                "members has overlapping/duplicate active intervals at "
                f"{signal_date.date()}: {examples}"
            )
        symbols = selected.tolist()
    elif isinstance(members, pd.Series):
        symbols = normalize_symbols(members, name="members").tolist()
    elif isinstance(members, str):
        symbols = [members]
    elif isinstance(members, Iterable):
        symbols = normalize_symbols(pd.Series(list(members)), name="members").tolist()
    else:
        raise InputError(f"unsupported members type: {type(members).__name__}")

    counts: dict[str, int] = {}
    for symbol in symbols:
        counts[symbol] = counts.get(symbol, 0) + 1
    duplicates = sorted(s for s, count in counts.items() if count > 1)
    if duplicates:
        raise DataValidationError(f"members contains duplicate symbols: {duplicates[:5]}")
    return sorted(symbols)


# ---------------------------------------------------------------------------
# Empty frame builders
# ---------------------------------------------------------------------------
def _empty_scores(factor_names: list[str]) -> pd.DataFrame:
    data: dict[str, Any] = {
        "signal_date": pd.Series([], dtype="datetime64[ns]"),
        "symbol": pd.Series([], dtype=object),
    }
    for name in factor_names:
        data[name] = pd.Series([], dtype="float64")
    for name in factor_names:
        data[f"{name}_pct"] = pd.Series([], dtype="float64")
    data["score"] = pd.Series([], dtype="float64")
    data["score_rank"] = pd.Series([], dtype="int64")
    return pd.DataFrame(data)


def _empty_targets() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "signal_date": pd.Series([], dtype="datetime64[ns]"),
            "symbol": pd.Series([], dtype=object),
            "rank": pd.Series([], dtype="int64"),
            "score": pd.Series([], dtype="float64"),
            "target_weight": pd.Series([], dtype="float64"),
            "model_id": pd.Series([], dtype=object),
        }
    )


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------
def score_cross_section(
    features: pd.DataFrame,
    members: Any,
    signal_date: Any,
    config: Mapping[str, Any],
) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, Any]]:
    """Score the active universe at ``signal_date`` and build equal-weight targets.

    Parameters
    ----------
    features:
        Daily feature panel (output of ``make_daily_features``); rows for other
        dates are ignored.  ``status`` and ``is_st`` are used when present.  If
        an already date-sliced frame is supplied without ``date`` it is used
        as-is; missing ``status``/``is_st`` default to ``normal`` / ``False``
        so a hand-built factor-only fixture also works.
    members:
        List/Series of symbols, or a DataFrame with ``symbol, in_date,
        out_date`` (left-closed, right-open; ``out_date`` may be NaT).
    signal_date:
        Naive date or date-like scalar.
    config:
        Parsed config mapping.  Direction, top_k, min_names and model_id are
        read from it; nothing is hard-coded twice.  ``model_id`` defaults to
        ``"equal_score"``.

    Returns
    -------
    scores:
        ``signal_date, symbol, <raw factors>, <factor>_pct..., score,
        score_rank`` for every eligible security, sorted by score descending
        then symbol ascending.  ``score`` is the equal-weight mean of the
        direction-adjusted percentiles, rounded to 12 decimals so equal rank
        sums compare exactly equal for the symbol tie-break (and for
        downstream sorters).  ``score_rank`` is 1-based and unique after that
        tie-break.
    targets:
        ``signal_date, symbol, rank, score, target_weight, model_id`` for the
        top ``top_k`` names (empty, with the same columns, when
        ``n_eligible < min_names``).
    coverage:
        Flat audit dict.  Exclusion counts form a waterfall over the active
        universe: ``n_missing_bar`` (no feature row, or a full-panel row whose
        ``status`` is missing because the security had no bar that day) ->
        ``n_not_normal`` (status known and not ``normal``) -> ``n_st`` (known
        ST while normal) -> ``n_missing_factor`` (any configured factor
        missing) -> ``n_eligible``.  ``status`` is ``"ok"`` or
        ``"insufficient_universe"``.  Per-factor coverage is over the whole
        active universe; ``n_non_member`` counts signal-day feature rows that
        are not active members and are ignored.
    """

    factor_names, signs, top_k, min_names, model_id = _parse_scoring_config(config)
    sig_date = to_single_date(signal_date, name="signal_date")
    ensure_dataframe(features, table="features")
    ensure_columns(features, ["symbol", *factor_names], table="features")

    f = features.copy()
    f["symbol"] = normalize_symbols(f["symbol"], name="features.symbol")
    if "date" in f.columns:
        f["date"] = to_naive_dates(f["date"], name="features.date")
        f = f.loc[f["date"] == sig_date].copy()

    duplicate = f["symbol"].duplicated(keep=False)
    if bool(duplicate.any()):
        examples = sorted(f.loc[duplicate, "symbol"].unique().tolist())[:5]
        raise DataValidationError(
            f"features has duplicate symbol rows on {sig_date.date()}: {examples}"
        )
    if "status" not in f.columns:
        f["status"] = "normal"
    if "is_st" not in f.columns:
        f["is_st"] = False

    symbols = _active_symbols(members, sig_date)
    universe = pd.Index(symbols, name="symbol", dtype=object)
    n_universe = len(universe)

    f = f.set_index("symbol", drop=False)
    f["_present"] = True
    feature_symbols = set(f.index.tolist())
    universe_set = set(symbols)
    n_feature_rows = int(len(f))
    n_non_member = int(sum(1 for s in feature_symbols if s not in universe_set))

    joined = f.reindex(universe)
    present = joined["_present"].notna().to_numpy(dtype=bool)

    status_text = joined["status"].astype(object)
    status_known = status_text.notna().to_numpy(dtype=bool)
    is_normal = status_text.eq("normal").fillna(False).to_numpy(dtype=bool)
    is_suspended = status_text.eq("suspended").fillna(False).to_numpy(dtype=bool)
    st_bool = (
        to_nullable_bool(joined["is_st"]).fillna(False).to_numpy(dtype=bool)
        if "is_st" in joined.columns
        else np.zeros(n_universe, dtype=bool)
    )

    raw = pd.DataFrame(index=universe)
    for name in factor_names:
        raw[name] = coerce_numeric(joined[name], name=f"features.{name}").to_numpy(dtype="float64")
    all_valid = raw.notna().all(axis=1).to_numpy(dtype=bool)

    # A full-panel features table keeps a row for every calendar day, so a
    # missing bar shows up as a present row with a missing status.  Count that
    # as a missing bar rather than as an unknown trading status.
    missing_bar = ~present | (present & ~status_known)
    not_normal = present & status_known & ~is_normal
    st_mask = present & is_normal & st_bool
    missing_factor = present & is_normal & ~st_bool & ~all_valid
    eligible = present & is_normal & ~st_bool & all_valid

    n_missing_bar = int(missing_bar.sum())
    n_not_normal = int(not_normal.sum())
    n_suspended = int((present & is_suspended).sum())
    n_st = int(st_mask.sum())
    n_missing_factor = int(missing_factor.sum())
    n_eligible = int(eligible.sum())

    if n_universe:
        coverage_by_factor = {
            name: float(raw[name].notna().sum()) / float(n_universe) for name in factor_names
        }
        all_factor_coverage = float(all_valid.sum()) / float(n_universe)
        min_factor_coverage = min(coverage_by_factor.values())
    else:
        coverage_by_factor = {name: float("nan") for name in factor_names}
        all_factor_coverage = float("nan")
        min_factor_coverage = float("nan")

    # ---- scores -----------------------------------------------------------
    pct_names = [f"{name}_pct" for name in factor_names]
    if n_eligible == 0:
        scores = _empty_scores(factor_names)
    else:
        sub = raw.loc[eligible].copy()
        for name, sign in zip(factor_names, signs):
            adjusted = sub[name] * float(sign)
            sub[f"{name}_pct"] = adjusted.rank(method="average", pct=True, ascending=True)
        sub["score"] = sub[pct_names].mean(axis=1)
        # Mathematically equal rank sums can differ by ~1e-16 after the
        # floating-point mean.  Round the reported score at 1e-12 so that
        # "same total score" is an exact tie for this module *and* for any
        # downstream sorter (e.g. top-30 diagnostics), then break ties by
        # symbol ascending.  Distinct rank sums differ by >= 1/(8*n), so this
        # never merges genuinely different scores in practice.
        sub["score"] = sub["score"].round(12)
        sub = sub.reset_index()
        sub = sub.sort_values(
            ["score", "symbol"], ascending=[False, True], kind="mergesort"
        ).reset_index(drop=True)
        sub["score_rank"] = np.arange(1, len(sub) + 1, dtype="int64")

        scores = pd.DataFrame(
            {
                "signal_date": pd.Series([sig_date] * len(sub), dtype="datetime64[ns]"),
                "symbol": sub["symbol"].to_numpy(dtype=object),
            }
        )
        for name in factor_names:
            scores[name] = sub[name].to_numpy(dtype="float64")
        for name in pct_names:
            scores[name] = sub[name].to_numpy(dtype="float64")
        scores["score"] = sub["score"].to_numpy(dtype="float64")
        scores["score_rank"] = sub["score_rank"].to_numpy(dtype="int64")

    # ---- targets ----------------------------------------------------------
    if n_eligible < min_names:
        targets = _empty_targets()
        target_status = "insufficient_universe"
        n_targets = 0
    else:
        head = scores.head(top_k)
        if len(head) < top_k:  # defensive: config validation makes this unreachable
            targets = _empty_targets()
            target_status = "insufficient_universe"
            n_targets = 0
        else:
            targets = pd.DataFrame(
                {
                    "signal_date": head["signal_date"].to_numpy(),
                    "symbol": head["symbol"].to_numpy(dtype=object),
                    "rank": np.arange(1, top_k + 1, dtype="int64"),
                    "score": head["score"].to_numpy(dtype="float64"),
                    "target_weight": np.full(top_k, 1.0 / float(top_k), dtype="float64"),
                    "model_id": model_id,
                }
            )
            target_status = "ok"
            n_targets = int(len(targets))

    coverage: dict[str, Any] = {
        "signal_date": sig_date,
        "n_universe": int(n_universe),
        "n_feature_rows": n_feature_rows,
        "n_non_member": n_non_member,
        "n_missing_bar": n_missing_bar,
        "n_not_normal": n_not_normal,
        "n_suspended": n_suspended,
        "n_st": n_st,
        "n_missing_factor": n_missing_factor,
        "n_eligible": n_eligible,
        "n_excluded": int(n_universe - n_eligible),
        "n_targets": n_targets,
        "status": target_status,
        "top_k": int(top_k),
        "min_names": int(min_names),
        "all_factor_coverage": all_factor_coverage,
        "min_factor_coverage": min_factor_coverage,
    }
    for name in factor_names:
        coverage[f"coverage_{name}"] = coverage_by_factor[name]

    return scores, targets, coverage
