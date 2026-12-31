"""Performance statistics built from a ledger's NAV and holding-period returns.

The taskbook defines the annualized-return convention as a geometric
annualization over the realised start/end dates, volatility as the sample
standard deviation of daily returns times sqrt(252), and drawdown on the daily
NAV including the initial peak.  We keep those definitions explicit here so
the report never mixes monthly and daily quantities.
"""

from __future__ import annotations

from typing import Optional

import numpy as np
import pandas as pd


def max_drawdown(nav: pd.Series) -> float:
    """Maximum drawdown as a positive loss; initial peak 1 is included."""

    x = pd.Series(nav, dtype="float64").dropna().reset_index(drop=True)
    if x.empty:
        return float("nan")
    x = pd.concat([pd.Series([1.0]), x], ignore_index=True)
    peak = x.cummax()
    dd = x / peak - 1.0
    return float(max(0.0, -dd.min()))


def annualized_volatility(daily_returns: pd.Series, trading_days: int = 252) -> float:
    x = pd.Series(daily_returns, dtype="float64").dropna()
    if len(x) < 2:
        return float("nan")
    sd = float(x.std(ddof=1))
    if not np.isfinite(sd) or sd == 0:
        return 0.0
    return float(sd * np.sqrt(trading_days))


def sharpe_ratio(
    daily_returns: pd.Series,
    annual_rf: float = 0.0,
    trading_days: int = 252,
) -> float:
    x = pd.Series(daily_returns, dtype="float64").dropna()
    if len(x) < 2:
        return float("nan")
    sd = float(x.std(ddof=1))
    if not np.isfinite(sd) or sd == 0:
        return float("nan")
    rf_daily = (1.0 + float(annual_rf)) ** (1.0 / trading_days) - 1.0
    excess = x - rf_daily
    return float(excess.mean() / sd * np.sqrt(trading_days))


def annualized_return_from_monthly(monthly_returns: pd.Series) -> float:
    """Annualize the compounded monthly holding-period returns."""

    r = pd.Series(monthly_returns, dtype="float64").dropna()
    if r.empty:
        return float("nan")
    total = float(np.prod(1.0 + r.to_numpy()) - 1.0)
    n = len(r)
    if total <= -1:
        return float("nan")
    return float((1.0 + total) ** (12.0 / n) - 1.0)


def total_return_from_monthly(monthly_returns: pd.Series) -> float:
    r = pd.Series(monthly_returns, dtype="float64").dropna()
    if r.empty:
        return float("nan")
    return float(np.prod(1.0 + r.to_numpy()) - 1.0)


def information_ratio(
    strategy_returns: pd.Series,
    benchmark_returns: pd.Series,
    trading_days: int = 252,
) -> float:
    s = pd.Series(strategy_returns, dtype="float64")
    b = pd.Series(benchmark_returns, dtype="float64")
    both = pd.concat([s.rename("s"), b.rename("b")], axis=1).dropna()
    if len(both) < 2:
        return float("nan")
    active = both["s"] - both["b"]
    sd = float(active.std(ddof=1))
    if not np.isfinite(sd) or sd == 0:
        return float("nan")
    return float(active.mean() / sd * np.sqrt(trading_days))


def daily_returns_from_nav(nav_daily: pd.DataFrame, nav_col: str = "nav") -> pd.Series:
    """Daily close-to-close returns with date index; no return for first row."""

    d = nav_daily.copy()
    d["date"] = pd.to_datetime(d["date"])
    d = d.sort_values("date").drop_duplicates("date", keep="last")
    s = pd.Series(pd.to_numeric(d[nav_col], errors="coerce").to_numpy(), index=pd.DatetimeIndex(d["date"]))
    return s.pct_change(fill_method=None).dropna()


def summarise_strategy(
    *,
    sample: str,
    strategy_id: str,
    monthly_returns: pd.DataFrame,
    nav_daily: pd.DataFrame,
    benchmark_returns: Optional[pd.Series] = None,
    annual_rf: float = 0.0,
    trading_days: int = 252,
) -> dict:
    """Summarise one (sample, strategy) pair.

    ``monthly_returns`` is the open-to-open holding-period return table from
    the engine.  ``nav_daily`` is the daily close mark table from the same
    account.  The two are deliberately reported separately: total/annualized
    return use the holding-period series; volatility/Sharpe/drawdown use the
    daily close NAV.  The terminal open mark is not treated as a second day.
    """

    if "sample" in monthly_returns.columns:
        m = monthly_returns.loc[monthly_returns["sample"] == sample]
    else:
        m = monthly_returns
    if "sample" in nav_daily.columns:
        nd = nav_daily.loc[nav_daily["sample"] == sample]
    else:
        nd = nav_daily
    r = pd.to_numeric(m.get("return", pd.Series(dtype=float)), errors="coerce").dropna()
    nd = nd.sort_values("date") if not nd.empty else nd
    dr = daily_returns_from_nav(nd) if not nd.empty else pd.Series(dtype=float)
    nav = pd.to_numeric(nd.get("nav", pd.Series(dtype=float)), errors="coerce").dropna() if not nd.empty else pd.Series(dtype=float)

    total = total_return_from_monthly(r)
    ann = annualized_return_from_monthly(r)
    vol = annualized_volatility(dr, trading_days)
    sharpe = sharpe_ratio(dr, annual_rf, trading_days)
    mdd = max_drawdown(nav)
    ir = information_ratio(dr, benchmark_returns, trading_days) if benchmark_returns is not None else float("nan")
    avg_m = float(r.mean()) if len(r) else float("nan")
    win = float((r > 0).mean()) if len(r) else float("nan")
    calmar = float(ann / mdd) if mdd and np.isfinite(mdd) and mdd > 0 and np.isfinite(ann) else float("nan")

    out = {
        "sample": sample,
        "strategy_id": strategy_id,
        "n_months": int(len(r)),
        "n_daily": int(len(dr)),
        "mean_monthly_return": avg_m,
        "median_monthly_return": float(r.median()) if len(r) else float("nan"),
        "monthly_win_rate": win,
        "total_return": total,
        "annualized_return": ann,
        "annualized_volatility": vol,
        "sharpe_ratio": sharpe,
        "max_drawdown": mdd,
        "calmar_ratio": calmar,
        "information_ratio": ir,
        "annual_rf": float(annual_rf),
        "trading_days": int(trading_days),
    }
    if "turnover" in m.columns:
        t = pd.to_numeric(m["turnover"], errors="coerce").dropna()
        out["mean_turnover_one_way"] = float(t.mean()) if len(t) else float("nan")
        out["n_turnover_obs"] = int(len(t))
    if "fees" in nd.columns:
        out["total_fees"] = float(pd.to_numeric(nd["fees"], errors="coerce").fillna(0).sum())
    return out
