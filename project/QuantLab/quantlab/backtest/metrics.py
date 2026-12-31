"""Performance metrics for the QuantLab backtest.

Conventions
-----------
* NAV is total equity divided by initial equity.  The historical peak includes
  an initial NAV of 1, so drawdown is ``nav / running_peak - 1`` and max
  drawdown is reported as a positive loss.
* Volatility is the sample standard deviation (``ddof=1``) of daily returns
  times ``sqrt(periods_per_year)`` (252 by default).
* Sharpe uses daily excess returns over
  ``(1 + annual_rf) ** (1 / periods_per_year) - 1``, with the same sample
  standard deviation, times ``sqrt(periods_per_year)``.
* Annualized return is geometric.  With dates it uses elapsed calendar days
  (365-day year); with no dates it uses the number of return intervals and
  ``periods_per_year``.
* Information ratio uses the mean and sample standard deviation of active
  daily returns on dates where strategy and benchmark are both present,
  annualized by ``sqrt(periods_per_year)``.  Frequency-mismatched inputs (e.g.
  a monthly benchmark against daily strategy returns) return NA.
* A one-way turnover is ``(buy_notional + sell_notional) / (2 * pre_trade_equity)``.
* Undefined/short/zero-denominator cases return ``NaN``.  A single-month
  sample is not annualized in :func:`compute_summary`.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

import numpy as np
import pandas as pd

from ..errors import InputError

__all__ = [
    "max_drawdown",
    "annualized_volatility",
    "sharpe_ratio",
    "annualized_return",
    "information_ratio",
    "turnover_one_way",
    "compute_summary",
]

_NA = float("nan")


def _is_scalar(value: Any) -> bool:
    return isinstance(value, (int, float, np.integer, np.floating)) and not isinstance(
        value, bool
    )


def _to_datetime_index(index: Any) -> pd.DatetimeIndex | None:
    if isinstance(index, pd.DatetimeIndex):
        idx = index
    elif isinstance(index, pd.RangeIndex):
        return None
    elif isinstance(index, pd.Index) and pd.api.types.is_numeric_dtype(index.dtype):
        # A positional integer index must never be interpreted as epoch dates.
        return None
    else:
        try:
            parsed = pd.to_datetime(index, errors="coerce")
        except Exception:
            return None
        if not isinstance(parsed, pd.DatetimeIndex) or pd.isna(parsed).any():
            return None
        idx = parsed
    if idx.tz is not None:
        idx = idx.tz_convert("Asia/Shanghai").tz_localize(None)
    return idx.normalize()


def _to_nav_series(nav: Any) -> pd.Series:
    """Coerce a NAV array, Series or nav_daily frame to a numeric Series."""
    if isinstance(nav, pd.DataFrame):
        df = nav.copy()
        if "date" in df.columns:
            df = df.set_index("date")
        col = None
        for candidate in ("nav", "equity", "value"):
            if candidate in df.columns:
                col = candidate
                break
        if col is None:
            numeric = [c for c in df.columns if pd.api.types.is_numeric_dtype(df[c])]
            if len(numeric) == 1:
                col = numeric[0]
            else:
                raise InputError("nav frame needs a 'nav' or 'equity' column")
        s = pd.to_numeric(df[col], errors="coerce")
    elif isinstance(nav, pd.Series):
        s = pd.to_numeric(nav, errors="coerce").copy()
    else:
        try:
            s = pd.Series(pd.to_numeric(pd.Series(nav), errors="coerce"))
        except Exception as exc:
            raise InputError(f"cannot interpret nav: {exc}") from exc
    s = s.astype(float)
    idx = _to_datetime_index(s.index)
    if idx is not None:
        s.index = idx
        if s.index.has_duplicates:
            s = s.loc[~s.index.duplicated(keep="last")]
        s = s.sort_index()
    return s


def _to_return_series(returns: Any) -> pd.Series:
    """Coerce returns.  A frame with only a close column becomes pct_change."""
    if isinstance(returns, pd.DataFrame):
        df = returns.copy()
        if "date" in df.columns:
            df = df.set_index("date")
        col = None
        for candidate in (
            "return",
            "returns",
            "benchmark_return",
            "daily_return",
            "ret",
            "active_return",
        ):
            if candidate in df.columns:
                col = candidate
                break
        if col is None and "close" in df.columns:
            s = pd.to_numeric(df["close"], errors="coerce").pct_change()
        elif col is not None:
            s = pd.to_numeric(df[col], errors="coerce")
        else:
            numeric = [c for c in df.columns if pd.api.types.is_numeric_dtype(df[c])]
            if len(numeric) == 1:
                s = pd.to_numeric(df[numeric[0]], errors="coerce")
            else:
                raise InputError("return frame needs a return column")
    elif isinstance(returns, pd.Series):
        s = pd.to_numeric(returns, errors="coerce").copy()
    else:
        try:
            s = pd.Series(pd.to_numeric(pd.Series(returns), errors="coerce"))
        except Exception as exc:
            raise InputError(f"cannot interpret returns: {exc}") from exc
    s = s.astype(float)
    idx = _to_datetime_index(s.index)
    if idx is not None:
        s.index = idx
        if s.index.has_duplicates:
            s = s.loc[~s.index.duplicated(keep="last")]
        s = s.sort_index()
    return s


def _finite_sample(s: pd.Series) -> pd.Series:
    return s.replace([np.inf, -np.inf], np.nan).dropna()


def _is_constant(s: pd.Series) -> bool:
    """True for an effectively constant series (floating-point safe)."""
    if len(s) < 2:
        return True
    arr = s.to_numpy(dtype=float)
    return bool(np.allclose(arr, arr[0], rtol=0.0, atol=1e-15))


def max_drawdown(nav: Any, *, include_initial: bool = True) -> float:
    """Maximum peak-to-trough loss as a positive fraction.

    For NAV ``[1, 1.2, 0.9, 1.1]`` this returns ``0.25``.  An initial NAV of
    1 participates in the running peak by default.
    """
    s = _finite_sample(_to_nav_series(nav))
    if s.empty:
        return _NA
    values = s.to_numpy(dtype=float)
    if (values <= 0).any():
        return _NA
    if include_initial:
        peaks = np.maximum.accumulate(np.concatenate(([1.0], values)))[1:]
    else:
        peaks = np.maximum.accumulate(values)
    drawdowns = values / peaks - 1.0
    return float(max(0.0, -np.nanmin(drawdowns)))


def annualized_volatility(
    returns: Any, periods_per_year: float = 252.0
) -> float:
    """Sample daily std (ddof=1) times sqrt(periods_per_year)."""
    if periods_per_year is None or not np.isfinite(periods_per_year) or periods_per_year <= 0:
        raise InputError("periods_per_year must be positive")
    s = _finite_sample(_to_return_series(returns))
    if len(s) < 2:
        return _NA
    if _is_constant(s):
        return 0.0
    std = float(s.std(ddof=1))
    if not np.isfinite(std):
        return _NA
    return float(std * math.sqrt(float(periods_per_year)))


def sharpe_ratio(
    returns: Any,
    annual_rf: float = 0.0,
    periods_per_year: float = 252.0,
) -> float:
    """Annualized mean/std ratio of daily excess returns (sample std)."""
    if periods_per_year is None or not np.isfinite(periods_per_year) or periods_per_year <= 0:
        raise InputError("periods_per_year must be positive")
    annual_rf = float(annual_rf)
    if not np.isfinite(annual_rf) or annual_rf <= -1.0:
        raise InputError("annual_rf must be finite and greater than -1")
    s = _finite_sample(_to_return_series(returns))
    if len(s) < 2:
        return _NA
    if _is_constant(s):
        return _NA
    daily_rf = (1.0 + annual_rf) ** (1.0 / float(periods_per_year)) - 1.0
    excess = s - daily_rf
    std = float(excess.std(ddof=1))
    if not np.isfinite(std) or std <= 0:
        return _NA
    return float(float(excess.mean()) / std * math.sqrt(float(periods_per_year)))


def annualized_return(
    nav: Any,
    dates: Any = None,
    periods_per_year: float = 252.0,
) -> float:
    """Geometric annualized return from start/end NAV.

    If date information is available (``dates`` argument or a DatetimeIndex
    on ``nav``), elapsed calendar days are used with a 365-day year.  Without
    dates the number of return intervals and ``periods_per_year`` are used.
    """
    s = _finite_sample(_to_nav_series(nav))
    if len(s) < 2:
        return _NA
    start = float(s.iloc[0])
    end = float(s.iloc[-1])
    if start <= 0 or end < 0:
        return _NA
    total = end / start - 1.0
    if total <= -1.0 or not np.isfinite(total):
        return _NA

    date_index: pd.DatetimeIndex | None = None
    if dates is not None:
        try:
            d = pd.to_datetime(pd.Series(dates), errors="coerce")
            if len(d) != len(s):
                raise InputError("dates length must match nav length")
            if d.notna().all():
                date_index = pd.DatetimeIndex(d.to_numpy())
        except InputError:
            raise
        except Exception:
            date_index = None
    if date_index is None and isinstance(s.index, pd.DatetimeIndex):
        date_index = s.index
    elif date_index is None:
        date_index = _to_datetime_index(s.index)

    if date_index is not None and len(date_index) >= 2:
        if date_index.tz is not None:
            date_index = date_index.tz_convert("Asia/Shanghai").tz_localize(None)
        days = float((date_index[-1] - date_index[0]).total_seconds() / 86400.0)
        if days <= 0 or not np.isfinite(days):
            return _NA
        return float((end / start) ** (365.0 / days) - 1.0)

    intervals = len(s) - 1
    if intervals <= 0:
        return _NA
    return float((end / start) ** (float(periods_per_year) / intervals) - 1.0)


def _series_with_dates(s: pd.Series) -> pd.Series:
    idx = _to_datetime_index(s.index)
    if idx is not None:
        s = s.copy()
        s.index = idx
    return s


def information_ratio(
    strategy_returns: Any,
    benchmark_returns: Any,
    periods_per_year: float = 252.0,
) -> float:
    """Annualized mean active return / tracking error (sample std)."""
    if periods_per_year is None or not np.isfinite(periods_per_year) or periods_per_year <= 0:
        raise InputError("periods_per_year must be positive")
    sr = _series_with_dates(_finite_sample(_to_return_series(strategy_returns)))
    br = _series_with_dates(_finite_sample(_to_return_series(benchmark_returns)))
    if sr.empty or br.empty:
        return _NA
    s_dated = isinstance(sr.index, pd.DatetimeIndex)
    b_dated = isinstance(br.index, pd.DatetimeIndex)

    # Guard against comparing daily active returns with a monthly series.
    if s_dated and b_dated and len(sr) >= 3 and len(br) >= 3:
        s_gap = np.median(np.diff(sr.index.asi8)) / 86_400_000_000_000.0
        b_gap = np.median(np.diff(br.index.asi8)) / 86_400_000_000_000.0
        if b_gap > 7.0 and s_gap < 7.0:
            return _NA

    if s_dated and b_dated:
        common = sr.index.intersection(br.index)
        if len(common) < 2:
            return _NA
        a = sr.loc[common].astype(float)
        b = br.loc[common].astype(float)
    elif not s_dated and not b_dated:
        if len(sr) != len(br):
            return _NA
        a = pd.Series(sr.to_numpy(dtype=float))
        b = pd.Series(br.to_numpy(dtype=float))
    else:
        # One side is dated and the other is a bare aligned array.
        if len(sr) != len(br):
            return _NA
        a = pd.Series(sr.to_numpy(dtype=float))
        b = pd.Series(br.to_numpy(dtype=float))

    active = (a - b).dropna()
    if len(active) < 2:
        return _NA
    if _is_constant(active):
        return _NA
    std = float(active.std(ddof=1))
    if not np.isfinite(std) or std <= 0:
        return _NA
    return float(float(active.mean()) / std * math.sqrt(float(periods_per_year)))


def _numeric_1d(value: Any) -> np.ndarray:
    arr = np.asarray(value, dtype=float)
    if arr.ndim == 0:
        arr = arr.reshape(1)
    return arr.ravel()


def _turnover_from_trades(trades: pd.DataFrame, pre_trade_equity: Any) -> float:
    df = trades.copy()
    notional_col = "notional" if "notional" in df.columns else None
    if notional_col is None:
        raise InputError("trades frame needs a 'notional' column")
    df["_notional"] = pd.to_numeric(df[notional_col], errors="coerce").fillna(0.0)
    side = df["side"].astype(str).str.lower()
    df["_buy"] = np.where(side == "buy", df["_notional"], 0.0)
    df["_sell"] = np.where(side == "sell", df["_notional"], 0.0)
    date_col = "date" if "date" in df.columns else (
        "execution_date" if "execution_date" in df.columns else None
    )
    if date_col is None:
        buy = float(df["_buy"].sum())
        sell = float(df["_sell"].sum())
        if _is_scalar(pre_trade_equity):
            return _turnover_value(buy, sell, float(pre_trade_equity))
        raise InputError("trades need a date column to align with pre_trade_equity")
    df["_date"] = pd.to_datetime(df[date_col], errors="coerce").dt.normalize()
    grouped = df.groupby("_date", sort=True)[["_buy", "_sell"]].sum()

    if _is_scalar(pre_trade_equity):
        eq = pd.Series(float(pre_trade_equity), index=grouped.index, dtype=float)
    elif isinstance(pre_trade_equity, pd.Series):
        eq = pre_trade_equity.copy()
        eq.index = _to_datetime_index(eq.index) if _to_datetime_index(eq.index) is not None else eq.index
        eq = pd.to_numeric(eq, errors="coerce")
        eq = eq.reindex(grouped.index)
    elif isinstance(pre_trade_equity, Mapping):
        mapped = {}
        for key, value in pre_trade_equity.items():
            try:
                mapped[pd.Timestamp(key).normalize()] = float(value)
            except Exception:
                continue
        eq = pd.Series(mapped, dtype=float).reindex(grouped.index)
    elif isinstance(pre_trade_equity, pd.DataFrame):
        if "date" not in pre_trade_equity.columns or "pre_trade_equity" not in pre_trade_equity.columns:
            raise InputError("pre_trade_equity frame needs date and pre_trade_equity columns")
        eq = pd.Series(
            pd.to_numeric(pre_trade_equity["pre_trade_equity"], errors="coerce").to_numpy(),
            index=pd.to_datetime(pre_trade_equity["date"]).dt.normalize().to_numpy(),
        ).reindex(grouped.index)
    else:
        raise InputError("pre_trade_equity must be a scalar, date-indexed Series/mapping or frame")
    if eq.isna().any() or (eq <= 0).any():
        return _NA
    per_date = (grouped["_buy"] + grouped["_sell"]) / (2.0 * eq.astype(float))
    return float(np.nansum(per_date.to_numpy(dtype=float)))


def _turnover_value(
    buy_notional: Any, sell_notional: Any, pre_trade_equity: Any
) -> Any:
    """Elementwise one-way turnover; scalar in -> float out."""
    scalar = _is_scalar(buy_notional) and _is_scalar(sell_notional) and _is_scalar(
        pre_trade_equity
    )
    buy = _numeric_1d(buy_notional) if not _is_scalar(buy_notional) else np.array(
        [float(buy_notional)]
    )
    sell = _numeric_1d(sell_notional) if not _is_scalar(sell_notional) else np.array(
        [float(sell_notional)]
    )
    eq = _numeric_1d(pre_trade_equity) if not _is_scalar(pre_trade_equity) else np.array(
        [float(pre_trade_equity)]
    )
    lengths = {len(buy), len(sell), len(eq)}
    if len(lengths) > 1:
        # Broadcast scalar inputs against an array of rebalance rows.
        if not any(length == 1 for length in lengths):
            raise InputError(
                "buy_notional, sell_notional and pre_trade_equity must have equal lengths"
            )
        buy, sell, eq = np.broadcast_arrays(buy, sell, eq)
        buy, sell, eq = buy.astype(float), sell.astype(float), eq.astype(float)
    with np.errstate(divide="ignore", invalid="ignore"):
        ratio = (buy + sell) / (2.0 * eq)
    ratio = np.where((eq > 0) & np.isfinite(buy) & np.isfinite(sell) & np.isfinite(eq), ratio, np.nan)
    if scalar:
        return float(ratio[0])
    if isinstance(pre_trade_equity, pd.Series):
        return pd.Series(ratio, index=pre_trade_equity.index)
    return ratio


def turnover_one_way(
    buy_notional: Any,
    sell_notional: Any = None,
    pre_trade_equity: Any = None,
) -> Any:
    """One-way turnover = (buy notional + sell notional) / (2 * pre-trade equity).

    Accepted forms
    --------------
    * ``turnover_one_way(buy, sell, pre_equity)`` -- numeric scalars or aligned
      arrays; returns a float for scalars and an array/Series otherwise.
    * ``turnover_one_way(trades, pre_equity)`` -- a trade frame with
      ``side, notional`` and a date column.  Per-rebalance one-way turnovers
      are summed; ``pre_equity`` may be a scalar, a date-indexed Series, a
      date -> value mapping, or a frame with ``date, pre_trade_equity``.
    * ``turnover_one_way(frame, pre_equity)`` -- a frame with
      ``buy_notional`` and ``sell_notional`` columns; computed per row and
      summed.
    """
    if isinstance(buy_notional, pd.DataFrame):
        df = buy_notional
        if {"side", "notional"}.issubset(df.columns):
            eq = pre_trade_equity if pre_trade_equity is not None else sell_notional
            if eq is None:
                raise InputError("turnover_one_way(trades, pre_equity) needs pre-trade equity")
            return _turnover_from_trades(df, eq)
        if {"buy_notional", "sell_notional"}.issubset(df.columns):
            buy = pd.to_numeric(df["buy_notional"], errors="coerce").fillna(0.0).to_numpy(dtype=float)
            sell = pd.to_numeric(df["sell_notional"], errors="coerce").fillna(0.0).to_numpy(dtype=float)
            if pre_trade_equity is not None:
                eq = pre_trade_equity
            elif sell_notional is not None:
                # turnover_one_way(frame, pre_equity) positional form
                eq = sell_notional
            elif "pre_trade_equity" in df.columns:
                eq = pd.to_numeric(df["pre_trade_equity"], errors="coerce").to_numpy(dtype=float)
            elif "equity" in df.columns:
                eq = pd.to_numeric(df["equity"], errors="coerce").to_numpy(dtype=float)
            else:
                raise InputError("turnover frame needs pre_trade_equity or equity")
            vals = _turnover_value(buy, sell, eq)
            return float(np.nansum(np.asarray(vals, dtype=float)))
        raise InputError("unrecognised turnover frame")
    if sell_notional is None or pre_trade_equity is None:
        raise InputError(
            "turnover_one_way requires buy_notional, sell_notional and pre_trade_equity"
        )
    return _turnover_value(buy_notional, sell_notional, pre_trade_equity)


def _month_count(index: pd.DatetimeIndex | None) -> int | None:
    if index is None or len(index) == 0:
        return None
    periods = pd.Series(index).dt.to_period("M").unique()
    return int(len(periods))


def _benchmark_annualized(returns: pd.Series) -> float:
    if returns.empty:
        return _NA
    total = float(np.prod(1.0 + returns.to_numpy(dtype=float)) - 1.0)
    if total <= -1.0 or not np.isfinite(total):
        return _NA
    idx = _to_datetime_index(returns.index)
    if idx is not None and len(idx) >= 2:
        days = (idx[-1] - idx[0]).total_seconds() / 86400.0
        if days > 0:
            return float((1.0 + total) ** (365.0 / days) - 1.0)
    n = len(returns) - 1
    if n <= 0:
        return _NA
    return float((1.0 + total) ** (252.0 / n) - 1.0)


def compute_summary(
    strategy_nav: Any,
    benchmark_returns: Any = None,
    *,
    annual_rf: float = 0.0,
    periods_per_year: float = 252.0,
) -> dict[str, Any]:
    """Compute a compact risk/return summary from a strategy NAV series.

    ``strategy_nav`` may be a Series/array or a nav_daily frame with a
    ``nav``/``equity`` column (a ``turnover`` column is used for turnover
    statistics when present).  ``benchmark_returns`` is a daily return
    Series/frame aligned by date or an equal-length array.  A one-calendar-
    month sample is deliberately not annualized.
    """
    raw_nav = strategy_nav
    nav = _finite_sample(_to_nav_series(strategy_nav))
    out: dict[str, Any] = {
        "n_obs": int(len(nav)),
        "n_returns": int(max(len(nav) - 1, 0)),
        "start_date": None,
        "end_date": None,
        "total_return": _NA,
        "annualized_return": _NA,
        "annualized_volatility": _NA,
        "sharpe_ratio": _NA,
        "max_drawdown": _NA,
        "information_ratio": _NA,
        "calmar_ratio": _NA,
        "benchmark_total_return": _NA,
        "benchmark_annualized_return": _NA,
        "annual_rf": float(annual_rf),
        "periods_per_year": float(periods_per_year),
    }

    has_dates = isinstance(nav.index, pd.DatetimeIndex) and len(nav) >= 2
    if has_dates:
        out["start_date"] = nav.index[0].strftime("%Y-%m-%d")
        out["end_date"] = nav.index[-1].strftime("%Y-%m-%d")
    if len(nav) == 0:
        return out
    if len(nav) >= 1 and nav.iloc[0] > 0:
        out["total_return"] = float(nav.iloc[-1] / nav.iloc[0] - 1.0)

    nav_returns = nav.pct_change(fill_method=None).replace(
        [np.inf, -np.inf], np.nan
    ).dropna()
    out["n_returns"] = int(len(nav_returns))
    out["max_drawdown"] = max_drawdown(nav)

    single_month = bool(has_dates and (_month_count(nav.index) or 0) < 2)
    if not single_month:
        out["annualized_return"] = annualized_return(
            nav, periods_per_year=periods_per_year
        )
        out["annualized_volatility"] = annualized_volatility(
            nav_returns, periods_per_year=periods_per_year
        )
        out["sharpe_ratio"] = sharpe_ratio(
            nav_returns, annual_rf=annual_rf, periods_per_year=periods_per_year
        )

    # Optional turnover statistics from the engine's nav_daily frame.
    if isinstance(raw_nav, pd.DataFrame) and "turnover" in raw_nav.columns:
        tdf = raw_nav.copy()
        if "date" in tdf.columns:
            tdf = tdf.set_index("date")
        turnover = pd.to_numeric(tdf["turnover"], errors="coerce").fillna(0.0)
        positive = turnover[turnover > 0]
        initial = 0.0
        if "is_initial_build" in tdf.columns:
            initial_mask = tdf["is_initial_build"].fillna(False).astype(bool)
            initial = float(turnover[initial_mask].sum())
            positive = positive[~initial_mask.reindex(positive.index).fillna(False)]
        out["total_turnover_one_way"] = float(turnover.sum())
        out["initial_build_turnover"] = initial
        out["mean_rebalance_turnover"] = (
            float(positive.mean()) if len(positive) else _NA
        )
        out["n_rebalances"] = int(len(positive))
        idx = _to_datetime_index(tdf.index)
        if idx is not None:
            monthly = turnover.groupby(pd.Series(idx, index=turnover.index).dt.to_period("M")).sum()
            out["mean_monthly_turnover"] = float(monthly.mean()) if len(monthly) else _NA

    if benchmark_returns is not None:
        try:
            br = _finite_sample(_series_with_dates(_to_return_series(benchmark_returns)))
        except InputError:
            br = pd.Series(dtype=float)
        if not br.empty:
            out["benchmark_total_return"] = float(
                np.prod(1.0 + br.to_numpy(dtype=float)) - 1.0
            )
            out["benchmark_annualized_return"] = _benchmark_annualized(br)
            if not single_month:
                out["information_ratio"] = information_ratio(
                    nav_returns, br, periods_per_year=periods_per_year
                )

    if (
        np.isfinite(out["annualized_return"])
        and np.isfinite(out["max_drawdown"])
        and out["max_drawdown"] > 0
    ):
        out["calmar_ratio"] = float(
            out["annualized_return"] / out["max_drawdown"]
        )
    return out
