"""Target-weight construction for the portfolio layer.

The public entry point is :func:`make_weights`.  It operates on the selected
names for *one* signal date.  Model selection and top-k selection are done by
the caller; this module only turns a fixed list of names and a trailing daily
return panel into target weights.

Design notes
------------
* ``eligible`` (per row) means "present in the selected signal list".
  ``feasible`` means the requested optimisation succeeded without a fallback.
  Fallback weights are still returned, but ``info["feasible"]`` is ``False``
  and ``info["fallback_reason"]`` explains what happened.
* ``equal`` uses full investment with the configured per-name cap.
* ``inverse_vol`` uses the trailing 60 return observations and a capped
  inverse-volatility allocation (iterative cap-and-redistribute).
* ``min_variance`` uses the trailing 120 return observations, Ledoit-Wolf
  shrinkage covariance and SLSQP, starting from equal weights.
* When the requested method cannot run but equal weight is feasible, the
  result is an explicit equal-weight fallback.  When the name list is too
  short for the cap (e.g. 19 names with a 5% cap), the old positions are
  retained and no new names are bought.  An empty list means "do not trade".
* Only data strictly before the signal date is used when the signal date is
  known (``scores["signal_date"]`` or the optional ``as_of`` argument).
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

import numpy as np
import pandas as pd
from scipy import optimize
from sklearn import covariance as sklearn_covariance

from ..errors import InputError

__all__ = ["make_weights"]

_BASE_COLUMNS = [
    "symbol",
    "target_weight",
    "eligible",
    "feasible",
    "fallback_reason",
]
_MODES = {
    "equal": "equal",
    "equal_weight": "equal",
    "equal_weighted": "equal",
    "ew": "equal",
    "inverse_vol": "inverse_vol",
    "inverse_volatility": "inverse_vol",
    "inverse_volatility_weight": "inverse_vol",
    "inverse_vol_weight": "inverse_vol",
    "iv": "inverse_vol",
    "min_variance": "min_variance",
    "min_var": "min_variance",
    "min_variance_weight": "min_variance",
    "minvar": "min_variance",
    "mv": "min_variance",
}
_VOL_WINDOW = 60
_COV_WINDOW = 120


def _normalise_mode(mode: Any) -> str:
    if mode is None:
        return "equal"
    key = str(mode).strip().lower().replace("-", "_").replace(" ", "_")
    key = key.replace("__", "_")
    if key not in _MODES:
        raise InputError(
            f"unknown portfolio mode {mode!r}; expected equal, inverse_vol or min_variance"
        )
    return _MODES[key]


def _naive_timestamp(value: Any) -> pd.Timestamp | None:
    if value is None:
        return None
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    try:
        ts = pd.Timestamp(value)
    except Exception:
        return None
    if ts is pd.NaT or pd.isna(ts):
        return None
    if ts.tzinfo is not None:
        ts = ts.tz_convert("Asia/Shanghai").tz_localize(None)
    return ts.normalize()


def _as_symbol(value: Any) -> str:
    if isinstance(value, bytes):
        return value.decode("utf-8")
    return str(value)


def _coerce_scores(scores: Any, as_of: Any) -> tuple[pd.DataFrame, pd.Timestamp | None]:
    """Return a single-signal scores frame and the derived signal date."""
    if scores is None:
        return pd.DataFrame(columns=["symbol"]), _naive_timestamp(as_of)

    if isinstance(scores, pd.DataFrame):
        df = scores.copy()
    elif isinstance(scores, pd.Series):
        df = scores.rename("score").reset_index()
        # A Series indexed by symbol: the reset index column holds the symbol.
        if "symbol" not in df.columns:
            rename = {}
            for col in df.columns:
                if col in ("index", "level_0") or col == scores.index.name:
                    rename[col] = "symbol"
                    break
            df = df.rename(columns=rename)
        if "symbol" not in df.columns and len(df.columns) >= 1:
            df = df.rename(columns={df.columns[0]: "symbol"})
    elif isinstance(scores, Mapping):
        if not scores:
            return pd.DataFrame(columns=["symbol"]), _naive_timestamp(as_of)
        rows: list[dict[str, Any]] = []
        for key, value in scores.items():
            if isinstance(value, Mapping):
                row = {"symbol": key, **dict(value)}
            else:
                row = {"symbol": key, "score": value}
            rows.append(row)
        df = pd.DataFrame(rows)
    elif isinstance(scores, (list, tuple)) and all(
        isinstance(x, str) for x in scores
    ):
        df = pd.DataFrame({"symbol": list(scores)})
    else:
        try:
            df = pd.DataFrame(scores)
        except Exception as exc:  # pragma: no cover - defensive
            raise InputError(f"cannot interpret scores as a table: {exc}") from exc

    if "symbol" not in df.columns:
        raise InputError("scores must contain a 'symbol' column")
    if df["symbol"].isna().any():
        raise InputError("scores contains a missing symbol")
    df["symbol"] = df["symbol"].map(_as_symbol)
    if df["symbol"].duplicated().any():
        dups = sorted(df.loc[df["symbol"].duplicated(), "symbol"].unique())[:5]
        raise InputError(f"duplicate symbols in scores: {dups}")

    cutoff = _naive_timestamp(as_of)
    if "signal_date" in df.columns:
        dates = pd.to_datetime(df["signal_date"], errors="coerce")
        dates = dates.map(_naive_timestamp)
        if cutoff is None:
            unique = pd.Series([d for d in dates if d is not None]).unique()
            if len(unique) > 1:
                raise InputError(
                    "scores contains multiple signal dates; call make_weights per signal "
                    "or pass as_of explicitly"
                )
            if len(unique) == 1:
                cutoff = unique[0]
        if cutoff is not None:
            mask = dates.notna() & dates.map(lambda d: d == cutoff if d is not None else False)
            df = df.loc[mask].copy()
        df["signal_date"] = [d if d is not None else pd.NaT for d in dates[mask if cutoff is not None else slice(None)]]

    df = df.reset_index(drop=True)
    return df, cutoff


def _coerce_pre_weights(pre_weights: Any) -> pd.Series:
    if pre_weights is None:
        return pd.Series(dtype=float, name="target_weight")
    if isinstance(pre_weights, pd.DataFrame):
        df = pre_weights.copy()
        if df.empty:
            return pd.Series(dtype=float, name="target_weight")
        if "symbol" in df.columns:
            if "target_weight" in df.columns:
                col = "target_weight"
            elif "weight" in df.columns:
                col = "weight"
            elif "pre_weight" in df.columns:
                col = "pre_weight"
            else:
                numeric = [
                    c for c in df.columns if c != "symbol" and pd.api.types.is_numeric_dtype(df[c])
                ]
                if not numeric:
                    raise InputError("pre_weights frame needs a weight column")
                col = numeric[-1]
            s = pd.Series(
                pd.to_numeric(df[col], errors="coerce").to_numpy(),
                index=df["symbol"].map(_as_symbol).to_numpy(),
                name="target_weight",
            )
        elif "target_weight" in df.columns:
            s = df["target_weight"].copy()
            s.index = s.index.map(_as_symbol)
            s.name = "target_weight"
        elif "weight" in df.columns:
            s = df["weight"].copy()
            s.index = s.index.map(_as_symbol)
            s.name = "target_weight"
        elif df.shape[1] == 1:
            s = df.iloc[:, 0].copy()
            s.index = s.index.map(_as_symbol)
            s.name = "target_weight"
        else:
            raise InputError("cannot interpret pre_weights frame")
    elif isinstance(pre_weights, pd.Series):
        s = pre_weights.copy()
        s.index = s.index.map(_as_symbol)
        s.name = "target_weight"
    elif isinstance(pre_weights, Mapping):
        s = pd.Series(
            {_as_symbol(k): v for k, v in pre_weights.items()},
            dtype=float,
            name="target_weight",
        )
    elif isinstance(pre_weights, (list, tuple)):
        if not pre_weights:
            s = pd.Series(dtype=float, name="target_weight")
        elif isinstance(pre_weights[0], Mapping):
            s = _coerce_pre_weights(pd.DataFrame(pre_weights))
        else:
            raise InputError("pre_weights list must contain mappings with symbol and weight")
    else:
        raise InputError("pre_weights must be a mapping, Series or DataFrame")

    s = pd.to_numeric(s, errors="coerce")
    if s.index.has_duplicates:
        raise InputError("duplicate symbols in pre_weights")
    if s.isna().any():
        bad = sorted(s.index[s.isna()].tolist())[:5]
        raise InputError(f"pre_weights contains missing values: {bad}")
    if (s.to_numpy(dtype=float) < 0).any() or not np.isfinite(s.to_numpy(dtype=float)).all():
        raise InputError("pre_weights must be finite and non-negative")
    # Zero-weight legacy entries carry no position and need not be listed.
    return s.astype(float)


def _history_window(
    history: Any,
    symbols: list[str],
    window: int,
    cutoff: pd.Timestamp | None,
) -> tuple[pd.DataFrame | None, str | None, dict[str, Any]]:
    """Return the trailing complete return window, or (None, reason, audit)."""
    audit: dict[str, Any] = {"window": window, "history_rows": 0, "cutoff": cutoff}
    if history is None:
        return None, "history_missing", audit
    if isinstance(history, pd.DataFrame):
        h = history.copy()
    else:
        try:
            h = pd.DataFrame(history)
        except Exception:
            return None, "history_not_tabular", audit
    if h.empty:
        return None, "history_empty", audit
    h.columns = [_as_symbol(c) for c in h.columns]
    if h.columns.duplicated().any():
        raise InputError("history has duplicate column names")

    if not isinstance(h.index, pd.DatetimeIndex):
        if "date" in h.columns:
            h = h.set_index("date")
        try:
            h.index = pd.to_datetime(h.index, errors="coerce")
        except Exception:
            return None, "history_index_not_dates", audit
    if not isinstance(h.index, pd.DatetimeIndex) or h.index.isna().any():
        return None, "history_index_not_dates", audit
    if h.index.tz is not None:
        h.index = h.index.tz_convert("Asia/Shanghai").tz_localize(None)
    h.index = h.index.normalize()
    if h.index.has_duplicates:
        raise InputError("history has duplicate dates")
    h = h.sort_index()

    if cutoff is not None:
        # Strictly before the signal date: no signal-day or future return can leak.
        h = h.loc[h.index < cutoff]
    audit["history_rows"] = int(len(h))

    missing = [s for s in symbols if s not in h.columns]
    if missing:
        audit["missing_symbols"] = missing[:10]
        return None, "history_missing_symbols", audit
    if len(h) < window:
        audit["history_rows"] = int(len(h))
        return None, f"insufficient_history: need {window} rows before signal, got {len(h)}", audit

    w = h.loc[:, symbols].tail(window).copy()
    w = w.apply(pd.to_numeric, errors="coerce")
    if w.isna().any().any() or not np.isfinite(w.to_numpy(dtype=float)).all():
        audit["history_rows"] = int(len(h))
        return None, f"insufficient_history: missing returns in trailing {window} rows", audit
    audit["history_rows"] = int(len(h))
    return w.astype(float), None, audit


def _repair_capped_simplex(
    weights: np.ndarray, cap: float, target_sum: float = 1.0
) -> np.ndarray | None:
    """Project small numerical error onto {0 <= w <= cap, sum(w) = target_sum}."""
    w = np.asarray(weights, dtype=float).copy()
    if w.ndim != 1 or w.size == 0:
        return None
    if not np.isfinite(w).all():
        return None
    if target_sum > cap * w.size + 1e-9:
        return None
    w = np.clip(w, 0.0, cap)

    for _ in range(200):
        diff = target_sum - float(w.sum())
        if abs(diff) <= 1e-15:
            break
        if diff > 0:
            room = cap - w
            mask = room > 1e-15
            if not mask.any():
                return None
            if room[mask].sum() < diff - 1e-13:
                return None
            add = diff * room[mask] / room[mask].sum()
            add = np.minimum(add, room[mask])
            w[mask] += add
        else:
            mask = w > 1e-15
            if not mask.any():
                return None
            if w[mask].sum() < -diff - 1e-13:
                return None
            sub = (-diff) * w[mask] / w[mask].sum()
            sub = np.minimum(sub, w[mask])
            w[mask] -= sub
    if abs(float(w.sum()) - target_sum) > 1e-9:
        return None
    if (w < -1e-12).any() or (w > cap + 1e-12).any():
        return None
    return np.clip(w, 0.0, cap)


def _equal_weights(n: int, cap: float) -> np.ndarray | None:
    if n <= 0:
        return None
    w = np.full(n, 1.0 / n, dtype=float)
    if float(w.max()) <= cap + 1e-12:
        # Make the sum numerically exact without changing the equal weights.
        w = w * (1.0 / float(w.sum()))
        if (w > cap + 1e-10).any():
            return None
        return w
    return _repair_capped_simplex(w, cap)


def _inverse_vol_weights(vols: np.ndarray, cap: float) -> np.ndarray | None:
    n = vols.size
    if n == 0 or not np.isfinite(vols).all() or (vols <= 0).any():
        return None
    if n * cap < 1.0 - 1e-9:
        return None
    inverse = 1.0 / vols
    w = np.zeros(n, dtype=float)
    free = np.ones(n, dtype=bool)
    remaining = 1.0
    for _ in range(n + 2):
        if not free.any():
            break
        base = inverse[free]
        total = float(base.sum())
        if not np.isfinite(total) or total <= 0:
            return None
        alloc = remaining * base / total
        over = alloc > cap + 1e-12
        if not over.any():
            w[free] = alloc
            free[:] = False
            break
        idx = np.flatnonzero(free)[over]
        w[idx] = cap
        free[idx] = False
        remaining -= cap * int(idx.size)
        if remaining < -1e-9:
            return None
    if free.any():
        return None
    return _repair_capped_simplex(w, cap)


def _min_variance_weights(
    window: pd.DataFrame, cap: float
) -> tuple[np.ndarray | None, str | None, dict[str, Any]]:
    """Ledoit-Wolf covariance + SLSQP minimum-variance weights."""
    audit: dict[str, Any] = {}
    x = window.to_numpy(dtype=float)
    if x.shape[0] < _COV_WINDOW:
        return None, "insufficient_history", audit
    if not np.isfinite(x).all():
        return None, "insufficient_history: non-finite returns", audit
    n = x.shape[1]
    try:
        lw = sklearn_covariance.LedoitWolf().fit(x)
        cov = np.asarray(lw.covariance_, dtype=float)
        audit["shrinkage"] = float(getattr(lw, "shrinkage_", np.nan))
    except Exception as exc:  # pragma: no cover - depends on numerical input
        return None, f"min_variance_covariance_failed: {type(exc).__name__}: {exc}", audit
    if cov.shape != (n, n) or not np.isfinite(cov).all():
        return None, "min_variance_covariance_failed: non-finite covariance", audit
    cov = 0.5 * (cov + cov.T)

    w0 = np.full(n, 1.0 / n, dtype=float)
    bounds = [(0.0, float(cap))] * n
    constraints = [{"type": "eq", "fun": lambda w: float(np.sum(w) - 1.0)}]

    def objective(w: np.ndarray) -> float:
        return float(w @ cov @ w)

    try:
        res = optimize.minimize(
            objective,
            w0,
            method="SLSQP",
            bounds=bounds,
            constraints=constraints,
            options={"maxiter": 1000, "ftol": 1e-12, "disp": False},
        )
    except Exception as exc:
        return None, f"min_variance_solver_failed: {type(exc).__name__}: {exc}", audit
    audit["solver_success"] = bool(getattr(res, "success", False))
    audit["solver_message"] = str(getattr(res, "message", ""))
    audit["solver_nit"] = int(getattr(res, "nit", 0) or 0)
    if not bool(getattr(res, "success", False)):
        return None, f"min_variance_solver_failed: {audit['solver_message']}", audit
    raw = np.asarray(getattr(res, "x", []), dtype=float)
    if raw.shape != (n,) or not np.isfinite(raw).all():
        return None, "min_variance_solver_failed: non-finite weights", audit
    # Contract checks: sum error < 1e-7 and bounds within the configured cap.
    if abs(float(raw.sum()) - 1.0) > 1e-7:
        return None, "min_variance_solver_failed: weights do not sum to one", audit
    if (raw < -1e-8).any() or (raw > cap + 1e-8).any():
        return None, "min_variance_solver_failed: weights violate bounds", audit
    repaired = _repair_capped_simplex(raw, cap)
    if repaired is None:
        return None, "min_variance_solver_failed: could not normalise weights", audit
    if abs(float(repaired.sum()) - 1.0) > 1e-7 or (repaired > cap + 1e-9).any():
        return None, "min_variance_solver_failed: repaired weights violate constraints", audit
    audit["objective"] = objective(repaired)
    return repaired, None, audit


def _empty_output(score_columns: list[str]) -> pd.DataFrame:
    cols = list(_BASE_COLUMNS) + ["used_mode"] + [
        c for c in score_columns if c not in _BASE_COLUMNS and c != "used_mode"
    ]
    return pd.DataFrame({c: pd.Series(dtype="object") for c in cols})


def _assemble_output(
    scores_df: pd.DataFrame,
    selected: list[str],
    old_only: list[str],
    weights: dict[str, float],
    info: dict[str, Any],
    cutoff: pd.Timestamp | None,
) -> pd.DataFrame:
    """Build the public weights frame, including old names at zero when required."""
    selected_set = set(selected)
    required = set(_BASE_COLUMNS)
    extra_cols = [c for c in scores_df.columns if c not in required or c == "symbol"]
    base = scores_df.loc[:, extra_cols].copy()
    base["symbol"] = base["symbol"].map(_as_symbol)

    old_rows = pd.DataFrame({"symbol": old_only})
    for col in base.columns:
        if col != "symbol":
            old_rows[col] = np.nan
    if not old_rows.empty:
        if "signal_date" in base.columns and cutoff is not None:
            old_rows["signal_date"] = cutoff
        elif "signal_date" in base.columns:
            old_rows["signal_date"] = pd.NaT
        frames = [base, old_rows.reindex(columns=base.columns)]
        out = pd.concat(frames, ignore_index=True)
    else:
        out = base.copy()

    if out.empty:
        return _empty_output(extra_cols)

    out["symbol"] = out["symbol"].map(_as_symbol)
    out["target_weight"] = out["symbol"].map(weights).fillna(0.0).astype(float)
    out["eligible"] = out["symbol"].isin(selected_set)
    out["feasible"] = bool(info["feasible"])
    reason = info.get("fallback_reason")
    out["fallback_reason"] = reason if reason is not None else ""
    out["used_mode"] = info.get("used_mode", "none")

    ordered = ["symbol", "target_weight", "eligible", "feasible", "fallback_reason", "used_mode"]
    ordered += [c for c in out.columns if c not in ordered]
    out = out.loc[:, ordered]
    out = out.sort_values("symbol", kind="mergesort").reset_index(drop=True)
    return out


def _sanitise_old_weights(
    pre: pd.Series, cap: float
) -> tuple[dict[str, float], bool, bool]:
    """Return (weights, valid, no_trade) for retaining the old book."""
    vals = pre.astype(float).copy()
    vals = vals.clip(lower=0.0)
    vals = vals.clip(upper=cap)
    total = float(vals.sum())
    if total > 1.0 + 1e-12:
        vals = vals * (1.0 / total)
        vals = vals.clip(upper=cap)
    weights = {str(k): float(v) for k, v in vals.items()}
    valid = bool(
        all(np.isfinite(v) and v >= -1e-12 and v <= cap + 1e-9 for v in weights.values())
        and sum(weights.values()) <= 1.0 + 1e-7
    )
    no_trade = not weights or all(abs(v) <= 1e-15 for v in weights.values())
    return weights, valid, no_trade


def make_weights(
    scores: Any,
    pre_weights: Any,
    history: Any,
    mode: str,
    config: Mapping[str, Any] | None,
    *,
    as_of: Any = None,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Construct target weights for one signal date.

    Parameters
    ----------
    scores:
        Per-signal predictions/top-k list.  A DataFrame with ``symbol`` (and
        optionally ``score``, ``rank``, ``signal_date``), a Series indexed by
        symbol, a mapping symbol -> score, or an iterable of symbols.
    pre_weights:
        Previous/actual weights, mapping, Series or DataFrame with
        ``symbol`` and a weight column.  Old names absent from ``scores``
        receive target weight zero (unless the old book is retained).
    history:
        Wide daily-return panel, index=date, columns=symbol.  Only rows
        strictly before the signal date are considered when it is known.
    mode:
        ``equal``, ``inverse_vol`` or ``min_variance``.
    config:
        Parsed QuantLab config; uses ``max_weight`` (default 1.0) and
        optionally ``random_state`` for future extensions.
    as_of:
        Optional signal date override.  When given, history is cut strictly
        before this date and scores are filtered to it when possible.

    Returns
    -------
    (weights_df, info)
        ``weights_df`` has ``symbol, target_weight, eligible, feasible,
        fallback_reason`` (plus score metadata and ``used_mode``).
        ``info`` contains ``feasible`` (requested method succeeded directly),
        ``fallback``, ``fallback_reason``, ``used_mode``, ``weights_valid``
        (returned book satisfies constraints), ``no_trade`` (do not send
        rebalance orders for this signal), ``trade`` (recommended action),
        counts and window metadata.  ``used_mode="retain"`` returns the old
        book for reporting but recommends no rebalance; ``used_mode="equal"``
        with ``fallback=True`` is an executable equal-weight fallback.
    """
    cfg = dict(config or {})
    requested_mode = _normalise_mode(mode)
    cap = float(cfg.get("max_weight", 1.0))
    if not (np.isfinite(cap) and 0.0 < cap <= 1.0):
        raise InputError(f"config max_weight must be in (0, 1], got {cap!r}")
    required_names = int(math.ceil(1.0 / cap - 1e-9))

    scores_df, cutoff = _coerce_scores(scores, as_of)
    selected = scores_df["symbol"].tolist()
    pre = _coerce_pre_weights(pre_weights)
    old_only = sorted([s for s in pre.index if s not in set(selected) and abs(pre[s]) > 0.0])

    info: dict[str, Any] = {
        "requested_mode": requested_mode,
        "used_mode": "none",
        "feasible": False,
        "fallback": False,
        "fallback_reason": None,
        "weights_valid": False,
        "no_trade": True,
        "trade": False,
        "n_names": len(selected),
        "required_names": required_names,
        "max_weight": cap,
        "n_old_names": int(len(pre)),
        "as_of": cutoff,
        "window": 0,
    }

    # An empty selection must never be turned into a "sell everything" order.
    if not selected:
        info["fallback_reason"] = "empty_scores"
        info["empty"] = True
        out = _empty_output([c for c in scores_df.columns if c != "symbol"])
        return out, info

    equal_feasible = len(selected) * cap >= 1.0 - 1e-9
    info["window"] = _VOL_WINDOW if requested_mode == "inverse_vol" else (
        _COV_WINDOW if requested_mode == "min_variance" else 0
    )

    reason: str | None = None
    used_mode = requested_mode
    weights_arr: np.ndarray | None = None
    audit: dict[str, Any] = {}

    if not equal_feasible:
        # 19 names with a 5% cap: full investment is not feasible at all.
        reason = (
            "insufficient_names_for_cap: "
            f"need at least {required_names} names at cap {cap:.4g}, got {len(selected)}"
        )
        used_mode = "retain" if len(pre) else "none"
    elif requested_mode == "equal":
        weights_arr = _equal_weights(len(selected), cap)
        if weights_arr is None:
            reason = "equal_weight_infeasible"
        used_mode = "equal"
    elif requested_mode == "inverse_vol":
        window_df, w_reason, hist_audit = _history_window(
            history, selected, _VOL_WINDOW, cutoff
        )
        audit.update(hist_audit)
        if window_df is None:
            reason = w_reason or "insufficient_history"
        else:
            vols = window_df.std(axis=0, ddof=1).to_numpy(dtype=float)
            audit["volatility"] = {
                s: float(v) for s, v in zip(selected, vols)
            }
            zero = [s for s, v in zip(selected, vols) if not np.isfinite(v) or v <= 0]
            if zero:
                reason = f"zero_or_undefined_volatility: {','.join(zero[:10])}"
            else:
                weights_arr = _inverse_vol_weights(vols, cap)
                if weights_arr is None:
                    reason = "inverse_vol_cap_redistribution_failed"
                else:
                    used_mode = "inverse_vol"
    elif requested_mode == "min_variance":
        window_df, w_reason, hist_audit = _history_window(
            history, selected, _COV_WINDOW, cutoff
        )
        audit.update(hist_audit)
        if window_df is None:
            reason = w_reason or "insufficient_history"
        else:
            weights_arr, mv_reason, mv_audit = _min_variance_weights(window_df, cap)
            audit.update(mv_audit)
            if weights_arr is None:
                reason = mv_reason or "min_variance_failed"
            else:
                used_mode = "min_variance"

    info.update(audit)

    if weights_arr is not None:
        # Direct success of the requested method.
        n = len(selected)
        arr = np.asarray(weights_arr, dtype=float)
        if (
            arr.shape != (n,)
            or not np.isfinite(arr).all()
            or (arr < -1e-12).any()
            or (arr > cap + 1e-9).any()
            or abs(float(arr.sum()) - 1.0) > 1e-7
        ):
            weights_arr = None
            reason = "constructed_weights_failed_constraints"
        else:
            weights = {
                s: float(v) for s, v in zip(selected, np.clip(arr, 0.0, cap))
            }
            target_weights = {s: weights.get(s, 0.0) for s in selected + old_only}
            info["feasible"] = True
            info["used_mode"] = used_mode
            info["fallback"] = False
            info["fallback_reason"] = None
            out = _assemble_output(scores_df, selected, old_only, target_weights, info, cutoff)
            tw = out["target_weight"].to_numpy(dtype=float)
            valid = bool(
                np.isfinite(tw).all()
                and (tw >= -1e-12).all()
                and (tw <= cap + 1e-9).all()
                and tw.sum() <= 1.0 + 1e-7
            )
            no_trade = bool(out.empty or np.all(np.abs(tw) <= 1e-15))
            info["weights_valid"] = valid
            info["no_trade"] = no_trade
            info["trade"] = bool(valid and not no_trade)
            info["weight_sum"] = float(tw.sum())
            return out, info

    # ---- Fallbacks -----------------------------------------------------------------
    fallback_reason = reason or "unknown_failure"
    info["fallback"] = True
    info["fallback_reason"] = fallback_reason

    # Preferred fallback when equal weight over the same list is feasible.
    if equal_feasible:
        arr = _equal_weights(len(selected), cap)
        if arr is not None:
            weights = {s: float(v) for s, v in zip(selected, np.clip(arr, 0.0, cap))}
            target_weights = {s: weights.get(s, 0.0) for s in selected + old_only}
            info["used_mode"] = "equal"
            info["feasible"] = False
            out = _assemble_output(scores_df, selected, old_only, target_weights, info, cutoff)
            tw = out["target_weight"].to_numpy(dtype=float)
            valid = bool(
                np.isfinite(tw).all()
                and (tw >= -1e-12).all()
                and (tw <= cap + 1e-9).all()
                and tw.sum() <= 1.0 + 1e-7
            )
            no_trade = bool(out.empty or np.all(np.abs(tw) <= 1e-15))
            info["weights_valid"] = valid
            info["no_trade"] = no_trade
            info["trade"] = bool(valid and not no_trade)
            info["weight_sum"] = float(tw.sum())
            info["fallback_used_mode"] = "equal"
            return out, info

    # Not enough names: retain old positions, do not buy the new list.
    if len(pre):
        old_weights, old_valid, old_no_trade = _sanitise_old_weights(pre, cap)
        target_weights = {s: 0.0 for s in selected}
        target_weights.update(old_weights)
        info["used_mode"] = "retain"
        info["weights_valid"] = old_valid
        # The old book is returned for reporting, but retaining positions is
        # the fallback action; no rebalance orders should be sent.
        info["no_trade"] = True
        info["trade"] = False
        info["weight_sum"] = float(sum(target_weights.values()))
        out = _assemble_output(scores_df, selected, old_only, target_weights, info, cutoff)
        return out, info

    # Nothing to retain and no feasible equal book: return explicit zero targets.
    target_weights = {s: 0.0 for s in selected}
    info["used_mode"] = "none"
    info["weights_valid"] = False
    info["no_trade"] = True
    info["trade"] = False
    info["weight_sum"] = 0.0
    out = _assemble_output(scores_df, selected, old_only, target_weights, info, cutoff)
    return out, info
