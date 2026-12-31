"""Strict-window price/volume features and point-in-time financial features.

Design notes (see ``docs/AGENT_TASKBOOK_v2.md`` section 4.2 and
``docs/IMPLEMENTATION_CONTRACT.md`` Module B):

* Every signal-day feature uses only information available at that day's
  close.  A factor is computed per security on the full trading-day history
  and then selected; a security's pre-membership history is never truncated.
* Windows are strict: a suspended day, a missing bar, a non-positive price or
  a missing turnover breaks the window instead of being forward-filled.
* ``MOMn = P_t / P_{t-n} - 1`` needs ``n + 1`` consecutive valid prices;
  ``REV5 = 1 - P_t / P_{t-5}`` needs 6; ``VOLn`` is the sample standard
  deviation (``ddof=1``) of ``n`` consecutive valid daily returns (which also
  needs ``n + 1`` valid prices); ``TURNn`` is the mean of ``n`` valid
  turnover values.
* ``make_fundamentals`` is an optional extension.  It applies ``available_at``
  point-in-time visibility, rebuilds every report period from the versions
  visible at the signal time, and builds trailing-twelve-month (TTM) values
  before computing EP/BP/SP/ROE/ROA and related ratios.
"""

from __future__ import annotations

import datetime as _dt
import math
from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np
import pandas as pd

from quantlab.errors import DataValidationError, InputError

from ._common import (
    SHANGHAI_TZ,
    coerce_numeric,
    ensure_columns,
    ensure_dataframe,
    ensure_unique,
    extract_date_series,
    normalize_symbols,
    to_naive_dates,
    to_nullable_bool,
    to_shanghai_aware,
)

# Canonical order of the eight price/volume factors used by the main experiment.
FACTOR_NAMES: tuple[str, ...] = (
    "MOM20",
    "MOM60",
    "MOM120",
    "REV5",
    "VOL20",
    "VOL60",
    "TURN20",
    "TURN60",
)
_MOMENTUM_WINDOWS: dict[str, int] = {"MOM20": 20, "MOM60": 60, "MOM120": 120}
_REVERSAL_WINDOW = 5
_VOL_WINDOWS: dict[str, int] = {"VOL20": 20, "VOL60": 60}
_TURN_WINDOWS: dict[str, int] = {"TURN20": 20, "TURN60": 60}

_BARS_REQUIRED = ("date", "symbol", "adj_close", "turnover", "status", "is_st")

# Optional financial-feature extension.
FUNDAMENTAL_FEATURE_COLUMNS: tuple[str, ...] = (
    "EP",
    "BP",
    "SP",
    "ROE",
    "ROA",
    "DEBT_RATIO",
    "OCF_TO_ASSETS",
    "LOG_MCAP",
)
_FUNDAMENTAL_VALUE_COLUMNS: tuple[str, ...] = (
    "net_profit_ytd",
    "equity",
    "revenue_ytd",
    "assets",
    "liabilities",
    "ocf_ytd",
)
FUNDAMENTAL_COLUMNS: tuple[str, ...] = (
    "date",
    "symbol",
    *FUNDAMENTAL_FEATURE_COLUMNS,
    "report_end",
    "fundamental_available_at",
    "fundamental_version",
)


# ---------------------------------------------------------------------------
# Small frame builders
# ---------------------------------------------------------------------------
def _empty_features(factors: list[str]) -> pd.DataFrame:
    data: dict[str, Any] = {
        "symbol": pd.Series([], dtype=object),
        "date": pd.Series([], dtype="datetime64[ns]"),
    }
    for name in factors:
        data[name] = pd.Series([], dtype="float64")
    data["status"] = pd.Series([], dtype=object)
    data["is_st"] = pd.Series([], dtype="boolean")
    return pd.DataFrame(data)


def _empty_fundamentals() -> pd.DataFrame:
    data: dict[str, Any] = {
        "date": pd.Series([], dtype="datetime64[ns]"),
        "symbol": pd.Series([], dtype=object),
    }
    for name in FUNDAMENTAL_FEATURE_COLUMNS:
        data[name] = pd.Series([], dtype="float64")
    data["report_end"] = pd.Series([], dtype="datetime64[ns]")
    data["fundamental_available_at"] = pd.Series(
        [], dtype="datetime64[ns, Asia/Shanghai]"
    )
    data["fundamental_version"] = pd.Series([], dtype=object)
    return pd.DataFrame(data, columns=list(FUNDAMENTAL_COLUMNS))


# ---------------------------------------------------------------------------
# Price / volume features
# ---------------------------------------------------------------------------
def make_daily_features(
    bars: pd.DataFrame,
    calendar: pd.DataFrame | pd.Series | Sequence[Any],
    factors: Sequence[str] | None = None,
) -> pd.DataFrame:
    """Build strict-window daily factors for every security in ``bars``.

    Parameters
    ----------
    bars:
        Normalised daily bars with at least ``date, symbol, adj_close,
        turnover, status, is_st``.  Rows may be in any order; duplicate
        ``(symbol, date)`` rows are rejected rather than silently deduplicated.
    calendar:
        Trading calendar (``date`` column, Series, index or iterable).  The
        output is a full ``symbol x calendar-day`` panel: days with no bar are
        kept with ``status`` missing and all factor values NaN so that a
        missing day visibly breaks a strict window.
    factors:
        Subset of :data:`FACTOR_NAMES`; ``None`` means all eight in canonical
        order.

    Returns
    -------
    DataFrame with columns ``symbol, date, <factors>, status, is_st`` sorted by
    ``symbol, date``.  ``status`` is the bar status (missing when the security
    had no row that day); ``is_st`` is a nullable boolean.
    """

    ensure_dataframe(bars, table="bars")
    ensure_columns(bars, list(_BARS_REQUIRED), table="bars")

    if factors is None:
        requested = list(FACTOR_NAMES)
    elif isinstance(factors, str):
        requested = [factors]
    else:
        requested = [str(f) for f in factors]
    if len(set(requested)) != len(requested):
        raise InputError(f"duplicate factor names requested: {requested}")
    unknown = [f for f in requested if f not in FACTOR_NAMES]
    if unknown:
        raise InputError(
            f"unknown factor(s) {unknown}; supported: {list(FACTOR_NAMES)}"
        )

    cal = extract_date_series(calendar, column="date", name="calendar")
    if bool(cal.isna().any()):
        raise DataValidationError("calendar contains missing dates")
    if bool(cal.duplicated().any()):
        examples = cal[cal.duplicated(keep=False)].head(3).tolist()
        raise DataValidationError(f"calendar contains duplicate dates, e.g. {examples}")
    cal = cal.sort_values().reset_index(drop=True)
    if cal.empty:
        return _empty_features(requested)

    b = bars.copy()
    b["date"] = to_naive_dates(b["date"], name="bars.date")
    if bool(b["date"].isna().any()):
        raise DataValidationError("bars.date contains missing dates")
    b["symbol"] = normalize_symbols(b["symbol"], name="bars.symbol")

    dup = b.duplicated(subset=["symbol", "date"], keep=False)
    if bool(dup.any()):
        examples = b.loc[dup, ["symbol", "date"]].head(3).to_dict("records")
        raise DataValidationError(
            f"bars: duplicate keys on ['symbol', 'date'] ({int(dup.sum())} rows), e.g. {examples}"
        )

    outside = ~b["date"].isin(cal)
    if bool(outside.any()):
        examples = b.loc[outside, ["symbol", "date"]].head(3).to_dict("records")
        raise DataValidationError(
            f"bars contains {int(outside.sum())} row(s) whose date is not in calendar, e.g. {examples}"
        )

    cal_index = pd.DatetimeIndex(cal.to_numpy())
    parts: list[pd.DataFrame] = []

    for sym, group in b.groupby("symbol", sort=True):
        g = group.sort_values("date").set_index("date").reindex(cal_index)

        status = g["status"].astype(object)
        normal = status.eq("normal").fillna(False).to_numpy(dtype=bool)

        price = coerce_numeric(g["adj_close"], name="bars.adj_close").to_numpy(dtype="float64")
        price = np.where(normal & np.isfinite(price) & (price > 0.0), price, np.nan)
        price_s = pd.Series(price, index=cal_index)

        turnover = coerce_numeric(g["turnover"], name="bars.turnover").to_numpy(dtype="float64")
        turnover = np.where(
            normal & np.isfinite(turnover) & (turnover >= 0.0), turnover, np.nan
        )
        turnover_s = pd.Series(turnover, index=cal_index)

        returns = price_s.pct_change(fill_method=None)

        values: dict[str, pd.Series] = {}
        for name in requested:
            if name in _MOMENTUM_WINDOWS:
                n = _MOMENTUM_WINDOWS[name]
                complete = price_s.rolling(n + 1, min_periods=n + 1).count() == n + 1
                values[name] = (price_s / price_s.shift(n) - 1.0).where(complete)
            elif name == "REV5":
                complete = price_s.rolling(_REVERSAL_WINDOW + 1, min_periods=_REVERSAL_WINDOW + 1).count() == (
                    _REVERSAL_WINDOW + 1
                )
                values[name] = (1.0 - price_s / price_s.shift(_REVERSAL_WINDOW)).where(complete)
            elif name in _VOL_WINDOWS:
                n = _VOL_WINDOWS[name]
                valid_returns = returns.rolling(n, min_periods=n).count() == n
                values[name] = returns.rolling(n, min_periods=n).std(ddof=1).where(valid_returns)
            elif name in _TURN_WINDOWS:
                n = _TURN_WINDOWS[name]
                values[name] = turnover_s.rolling(n, min_periods=n).mean()
            else:  # pragma: no cover - guarded above
                raise InputError(f"unsupported factor {name!r}")

        part = pd.DataFrame(index=cal_index)
        part["symbol"] = sym
        for name in requested:
            part[name] = values[name].astype("float64").to_numpy()
        part["status"] = status.to_numpy()
        part["is_st"] = pd.array(to_nullable_bool(g["is_st"]), dtype="boolean")
        part.index.name = "date"
        part = part.reset_index()
        parts.append(part)

    if not parts:
        return _empty_features(requested)

    out = pd.concat(parts, ignore_index=True)
    out["is_st"] = to_nullable_bool(out["is_st"]).astype("boolean")
    out = out.sort_values(["symbol", "date"], kind="mergesort").reset_index(drop=True)
    return out[["symbol", "date", *requested, "status", "is_st"]]


# ---------------------------------------------------------------------------
# Optional point-in-time financial features
# ---------------------------------------------------------------------------
def make_fundamentals(
    fundamentals: pd.DataFrame,
    exposures: pd.DataFrame | None = None,
    signal_dates: Any = None,
    calendar: Any = None,
) -> pd.DataFrame:
    """Build point-in-time financial features at ``signal_dates``.

    Parameters
    ----------
    fundamentals:
        Normalised fundamentals snapshot with ``symbol, report_end,
        available_at, version`` and the cumulative YTD columns ``net_profit_ytd,
        equity, revenue_ytd, assets, liabilities, ocf_ytd``.  Missing value
        columns are treated as entirely unavailable (all-NaN).
    exposures:
        Optional ``date, symbol, market_cap`` table.  Market capitalisation is
        matched by exact signal date (no stale forward fill); without it only
        the ratios that do not need market cap are populated.
    signal_dates:
        Dates at which to snapshot the visible fundamentals.  If omitted, the
        calendar dates (or, without a calendar, the exposure dates) are used.
    calendar:
        Optional trading calendar used to derive ``signal_dates``.

    Returns
    -------
    DataFrame keyed by ``date, symbol`` (sorted) with ``EP, BP, SP, ROE, ROA,
    DEBT_RATIO, OCF_TO_ASSETS, LOG_MCAP`` plus audit columns ``report_end``,
    ``fundamental_available_at`` and ``fundamental_version``.

    Point-in-time rules
    -------------------
    * A signal is formed at 15:00 Asia/Shanghai on ``signal_date``.  A
      time-of-day ``available_at`` is usable when ``available_at <= 15:00``
      that day.  Following the taskbook's conservative convention for
      date-only announcements, an ``available_at`` at exactly 00:00:00 is
      treated as a date-only announcement and only becomes usable on the
      first signal date strictly after that date.
    * For every report period only the latest version visible at the signal
      time is used; an earlier version is not overwritten by a later
      correction until that correction itself is available.  The newest
      visible ``report_end`` is the current report.
    * TTM: annual reports use the full-year YTD value; otherwise
      ``TTM = prior-year annual + current YTD - prior-year same-period YTD``
      for profit, revenue and operating cash flow.  If any component is not
      available the TTM value is NaN.
    * ``EP = TTM net profit / market cap``, ``BP = equity / market cap``,
      ``SP = TTM revenue / market cap``; ``ROE = TTM net profit / average
      equity`` and ``ROA = TTM net profit / average assets`` where the average
      is the prior-year same-period balance and the current balance;
      ``DEBT_RATIO = liabilities / assets``; ``OCF_TO_ASSETS = TTM OCF /
      current assets``; ``LOG_MCAP = ln(market cap)``.  Non-finite or
      non-positive denominators produce NaN.

    These are raw features: no cross-sectional winsorisation, standardisation
    or industry/size neutralisation is applied here.  The financial branch is
    an extension and is not part of the eight-factor main experiment.
    """

    ensure_dataframe(fundamentals, table="fundamentals")
    ensure_columns(
        fundamentals, ["symbol", "report_end", "available_at", "version"], table="fundamentals"
    )

    f = fundamentals.copy()
    f["symbol"] = normalize_symbols(f["symbol"], name="fundamentals.symbol")
    f["report_end"] = to_naive_dates(f["report_end"], name="fundamentals.report_end")
    if bool(f["report_end"].isna().any()):
        raise DataValidationError("fundamentals.report_end contains missing dates")
    f["available_at"] = to_shanghai_aware(f["available_at"], name="fundamentals.available_at")
    if bool(f["available_at"].isna().any()):
        raise DataValidationError("fundamentals.available_at contains missing timestamps")
    if bool(f["version"].isna().any()):
        raise DataValidationError("fundamentals.version contains missing values")
    for col in _FUNDAMENTAL_VALUE_COLUMNS:
        if col not in f.columns:
            f[col] = np.nan
        f[col] = coerce_numeric(f[col], name=f"fundamentals.{col}")
    ensure_unique(f, ["symbol", "report_end", "version"], table="fundamentals")

    # ---- signal dates -----------------------------------------------------
    if signal_dates is None:
        if calendar is not None:
            sig = extract_date_series(calendar, column="date", name="calendar")
            if bool(sig.isna().any()):
                raise DataValidationError("calendar contains missing dates")
            if bool(sig.duplicated().any()):
                raise DataValidationError("calendar contains duplicate dates")
            sig = sig.sort_values().reset_index(drop=True)
        elif exposures is not None:
            ensure_dataframe(exposures, table="exposures")
            ensure_columns(exposures, ["date"], table="exposures")
            sig = to_naive_dates(exposures["date"], name="exposures.date")
            sig = sig.dropna().drop_duplicates().sort_values().reset_index(drop=True)
        else:
            raise InputError(
                "make_fundamentals requires signal_dates, or calendar/exposures to derive them"
            )
    else:
        if isinstance(signal_dates, (pd.Series, pd.Index)):
            raw_sig: Any = signal_dates
        elif isinstance(signal_dates, (str, pd.Timestamp, np.datetime64, _dt.date, _dt.datetime)):
            raw_sig = [signal_dates]
        else:
            raw_sig = list(signal_dates)
        sig = to_naive_dates(raw_sig, name="signal_dates")
        if bool(sig.isna().any()):
            raise DataValidationError("signal_dates contains missing dates")
        sig = sig.drop_duplicates().sort_values().reset_index(drop=True)

    if len(sig) == 0:
        return _empty_fundamentals()

    # ---- exposures --------------------------------------------------------
    mcap_by_symbol: dict[str, dict[pd.Timestamp, float]] = {}
    exposure_symbols: set[str] = set()
    if exposures is not None:
        ensure_dataframe(exposures, table="exposures")
        ensure_columns(exposures, ["date", "symbol", "market_cap"], table="exposures")
        exp = exposures.copy()
        exp["date"] = to_naive_dates(exp["date"], name="exposures.date")
        if bool(exp["date"].isna().any()):
            raise DataValidationError("exposures.date contains missing dates")
        exp["symbol"] = normalize_symbols(exp["symbol"], name="exposures.symbol")
        exp["market_cap"] = coerce_numeric(exp["market_cap"], name="exposures.market_cap")
        ensure_unique(exp, ["date", "symbol"], table="exposures")
        exposure_symbols = set(exp["symbol"].unique().tolist())
        for sym, group in exp.groupby("symbol", sort=False):
            mcap_by_symbol[str(sym)] = dict(
                zip(group["date"].tolist(), group["market_cap"].tolist())
            )

    symbols = sorted(set(f["symbol"].unique().tolist()) | exposure_symbols)
    if not symbols:
        return _empty_fundamentals()

    # ---- signal-time arithmetic ------------------------------------------
    n_sig = len(sig)
    sig_list: list[pd.Timestamp] = sig.tolist()
    sig_ns = sig.astype("datetime64[ns]").astype("int64").to_numpy()
    sig_ts = sig.dt.tz_localize(SHANGHAI_TZ) + pd.Timedelta(15 * 60, unit="m")
    sig_ts_ns = sig_ts.dt.tz_convert("UTC").astype("int64").to_numpy()

    fund_groups = {str(k): v.reset_index(drop=True) for k, v in f.groupby("symbol", sort=False)}
    empty_rows = f.iloc[0:0].reset_index(drop=True)

    frames: list[pd.DataFrame] = []
    for sym in symbols:
        rows = fund_groups.get(sym, empty_rows)
        n_rows = len(rows)

        first_idx = np.empty(n_rows, dtype="int64")
        order = np.empty(0, dtype="int64")
        if n_rows:
            avail = rows["available_at"]
            local_date = avail.dt.tz_localize(None).dt.normalize()
            date_only = (
                (avail.dt.hour == 0)
                & (avail.dt.minute == 0)
                & (avail.dt.second == 0)
                & (avail.dt.microsecond == 0)
            ).to_numpy(dtype=bool)
            local_ns = local_date.astype("datetime64[ns]").astype("int64").to_numpy()
            first_idx[date_only] = np.searchsorted(sig_ns, local_ns[date_only], side="right")
            not_date_only = ~date_only
            avail_ns = avail.dt.tz_convert("UTC").astype("int64").to_numpy()
            first_idx[not_date_only] = np.searchsorted(
                sig_ts_ns, avail_ns[not_date_only], side="left"
            )

            # Within the same first-visible signal: later announcement wins,
            # and a higher version breaks ties on identical availability.
            version_num = pd.to_numeric(rows["version"], errors="coerce")
            if bool(version_num.notna().all()):
                version_key: Any = version_num.to_numpy(dtype="float64")
            else:
                version_key = rows["version"].astype(str).to_numpy(dtype=object)
            events = pd.DataFrame(
                {
                    "first": first_idx,
                    "avail": avail_ns,
                    "vkey": version_key,
                    "pos": np.arange(n_rows, dtype="int64"),
                }
            )
            events = events.sort_values(["first", "avail", "vkey"], kind="mergesort")
            order = events["pos"].to_numpy(dtype="int64")

        features_arr = {c: np.full(n_sig, np.nan, dtype="float64") for c in FUNDAMENTAL_FEATURE_COLUMNS}
        report_ends: list[Any] = [pd.NaT] * n_sig
        available_list: list[Any] = [pd.NaT] * n_sig
        version_list: list[Any] = [pd.NA] * n_sig

        def fval(row_idx: int | None, col: str) -> float:
            if row_idx is None:
                return float("nan")
            v = rows.at[row_idx, col]
            return float(v) if pd.notna(v) else float("nan")

        by_end: dict[pd.Timestamp, int] = {}
        latest_end: pd.Timestamp | None = None
        # Core fundamentals (TTM flows and balance-sheet ratios) only change
        # when the chosen report version(s) change.  Cache by the row indices
        # of (current, prior annual, prior same period) so a long calendar does
        # not recompute them every day; only market-cap ratios vary daily.
        core_cache: dict[tuple[int, int, int], tuple[float, ...]] = {}
        cap_map = mcap_by_symbol.get(sym)
        pos = 0
        n_order = len(order)
        for i in range(n_sig):
            while pos < n_order and int(first_idx[order[pos]]) == i:
                ridx = int(order[pos])
                end = rows.at[ridx, "report_end"]
                by_end[end] = ridx
                if latest_end is None or end > latest_end:
                    latest_end = end
                pos += 1
            if latest_end is None:
                continue

            cur_idx = by_end[latest_end]
            prior_annual = pd.Timestamp(year=latest_end.year - 1, month=12, day=31)
            prior_same = (latest_end - pd.DateOffset(years=1)).normalize()
            pa_idx = by_end.get(prior_annual)
            ps_idx = by_end.get(prior_same)

            cache_key = (
                int(cur_idx),
                -1 if pa_idx is None else int(pa_idx),
                -1 if ps_idx is None else int(ps_idx),
            )
            core = core_cache.get(cache_key)
            if core is None:
                if latest_end.month == 12:
                    ttm_profit = fval(cur_idx, "net_profit_ytd")
                    ttm_revenue = fval(cur_idx, "revenue_ytd")
                    ttm_ocf = fval(cur_idx, "ocf_ytd")
                elif pa_idx is not None and ps_idx is not None:
                    ttm_profit = (
                        fval(pa_idx, "net_profit_ytd")
                        + fval(cur_idx, "net_profit_ytd")
                        - fval(ps_idx, "net_profit_ytd")
                    )
                    ttm_revenue = (
                        fval(pa_idx, "revenue_ytd")
                        + fval(cur_idx, "revenue_ytd")
                        - fval(ps_idx, "revenue_ytd")
                    )
                    ttm_ocf = (
                        fval(pa_idx, "ocf_ytd")
                        + fval(cur_idx, "ocf_ytd")
                        - fval(ps_idx, "ocf_ytd")
                    )
                else:
                    ttm_profit = ttm_revenue = ttm_ocf = float("nan")

                equity = fval(cur_idx, "equity")
                assets = fval(cur_idx, "assets")
                liabilities = fval(cur_idx, "liabilities")
                ps_equity = fval(ps_idx, "equity") if ps_idx is not None else float("nan")
                ps_assets = fval(ps_idx, "assets") if ps_idx is not None else float("nan")
                avg_equity = (equity + ps_equity) / 2.0
                avg_assets = (assets + ps_assets) / 2.0
                core = (
                    ttm_profit,
                    ttm_revenue,
                    ttm_ocf,
                    equity,
                    assets,
                    liabilities,
                    avg_equity,
                    avg_assets,
                )
                core_cache[cache_key] = core

            (
                ttm_profit,
                ttm_revenue,
                ttm_ocf,
                equity,
                assets,
                liabilities,
                avg_equity,
                avg_assets,
            ) = core

            mcap = float("nan")
            if cap_map is not None:
                raw_cap = cap_map.get(sig_list[i], float("nan"))
                mcap = float(raw_cap) if pd.notna(raw_cap) else float("nan")
            mcap_ok = math.isfinite(mcap) and mcap > 0.0

            features_arr["EP"][i] = (
                ttm_profit / mcap
                if mcap_ok and math.isfinite(ttm_profit)
                else float("nan")
            )
            features_arr["BP"][i] = (
                equity / mcap if mcap_ok and math.isfinite(equity) else float("nan")
            )
            features_arr["SP"][i] = (
                ttm_revenue / mcap
                if mcap_ok and math.isfinite(ttm_revenue)
                else float("nan")
            )
            features_arr["ROE"][i] = (
                ttm_profit / avg_equity
                if math.isfinite(ttm_profit)
                and math.isfinite(avg_equity)
                and avg_equity > 0.0
                else float("nan")
            )
            features_arr["ROA"][i] = (
                ttm_profit / avg_assets
                if math.isfinite(ttm_profit)
                and math.isfinite(avg_assets)
                and avg_assets > 0.0
                else float("nan")
            )
            features_arr["DEBT_RATIO"][i] = (
                liabilities / assets
                if math.isfinite(assets)
                and assets > 0.0
                and math.isfinite(liabilities)
                else float("nan")
            )
            features_arr["OCF_TO_ASSETS"][i] = (
                ttm_ocf / assets
                if math.isfinite(ttm_ocf)
                and math.isfinite(assets)
                and assets > 0.0
                else float("nan")
            )
            features_arr["LOG_MCAP"][i] = math.log(mcap) if mcap_ok else float("nan")

            report_ends[i] = latest_end
            available_list[i] = rows.at[cur_idx, "available_at"]
            version_list[i] = rows.at[cur_idx, "version"]

        frame = pd.DataFrame(
            {
                "date": pd.Series(sig_list, dtype="datetime64[ns]"),
                "symbol": sym,
                **{c: features_arr[c] for c in FUNDAMENTAL_FEATURE_COLUMNS},
            }
        )
        frame["report_end"] = pd.to_datetime(pd.Series(report_ends))
        frame["fundamental_available_at"] = pd.Series(
            available_list, dtype="datetime64[ns, Asia/Shanghai]"
        )
        frame["fundamental_version"] = pd.Series(version_list, dtype=object)
        frames.append(frame)

    if not frames:
        return _empty_fundamentals()
    out = pd.concat(frames, ignore_index=True)
    out = out.sort_values(["date", "symbol"], kind="mergesort").reset_index(drop=True)
    return out[list(FUNDAMENTAL_COLUMNS)]
