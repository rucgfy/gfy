"""Deterministic synthetic snapshot generator for QuantLab.

The synthetic snapshot is an *engineering* fixture, never evidence about real
securities.  Everything is driven by ``numpy.random.default_rng(config["seed"])``
and weekday dates between ``config["warmup_start"]`` and ``config["data_end"]``.

Design summary
--------------
* 64 symbols ``SIM0001``..``SIM0064``; 60 are members at every point in time.
* The first July trading day of each year (2014..2025 for the demo horizon)
  rotates 4 names: the 4 longest-tenured members leave and the 4 names that
  have waited longest enter.  All 64 symbols are used; bars before inclusion
  are retained.
* Prices are positive log-normal random walks with a common market shock plus
  independent idiosyncratic shocks; raw and adjusted prices coincide because
  the synthetic main snapshot has no corporate actions (the events table is an
  empty, fully typed table).
* ``benchmark`` is a synthetic common-factor price index, ``exposures`` carry
  static industry labels and close-based market caps, ``security_rules`` carry
  approximate +/-10% limits and lot rules, and ``fundamentals`` are annual
  reports whose ``available_at`` is after the report period end (with a small
  number of later restatements).
"""

from __future__ import annotations

from collections import deque
from datetime import timedelta
from pathlib import Path
from typing import Any, Mapping

import numpy as np
import pandas as pd

from ..artifacts import PROJECT_ROOT, sha256_file, utc_now_iso, write_json
from ..errors import DataValidationError, InputError
from .validate import (
    SCHEMA_VERSION,
    SCHEMAS,
    TABLE_ORDER,
    empty_table,
    validate_tables,
)

SOURCE = "synthetic"
SOURCE_KIND = "synthetic"
N_SYMBOLS = 64
N_MEMBERS = 60
N_REPLACEMENTS = 4
INDUSTRIES: tuple[str, ...] = (
    "Technology",
    "Financials",
    "Consumer",
    "Industrials",
    "Materials",
    "Healthcare",
)
BENCHMARK_INDEX_CODE = "SIMIDX"
BENCHMARK_RETURN_TYPE = "price"
LIMIT_UP_MULTIPLIER = 1.10
LIMIT_DOWN_MULTIPLIER = 0.90
LOT_SIZE = 100
GENERATOR_VERSION = "1.0"

_COLUMN_DOCS: dict[str, dict[str, str]] = {
    "calendar": {
        "date": "Trading day (weekday), tz-naive `YYYY-MM-DD`.",
    },
    "members": {
        "symbol": "Security code string, `SIM0001`..`SIM0064`.",
        "in_date": "First date on which the security is a member (inclusive).",
        "out_date": "First date on which the security is no longer a member (exclusive); empty = still a member at data end.",
    },
    "bars": {
        "date": "Trading day, tz-naive `YYYY-MM-DD`.",
        "symbol": "Security code string.",
        "open": "Raw opening price in CNY (positive).",
        "close": "Raw closing price in CNY (positive).",
        "adj_open": "Dividend/split-adjusted opening price; equals `open` in this synthetic snapshot.",
        "adj_close": "Dividend/split-adjusted closing price; equals `close` in this synthetic snapshot.",
        "turnover": "Daily turnover as a decimal fraction (0.01 = 1%), non-negative.",
        "status": "`normal` or `suspended`; all rows in this snapshot are `normal`.",
        "volume": "Traded volume in shares, non-negative integer (round lots of 100).",
        "is_st": "Boolean ST flag; all rows in this snapshot are `False`.",
    },
    "security_rules": {
        "date": "Trading day.",
        "symbol": "Security code string.",
        "buy_min": "Minimum buy quantity in shares (100).",
        "buy_step": "Buy quantity step in shares (100).",
        "sell_step": "Sell quantity step in shares (100).",
        "limit_up": "Approximate upper limit price = round(previous close * 1.10, 2).",
        "limit_down": "Approximate lower limit price = round(previous close * 0.90, 2).",
        "has_limit": "Whether the +/-10% limit applies (always True here).",
        "can_buy_open": "Whether a buy at the open price is possible (open < limit_up).",
        "can_sell_open": "Whether a sell at the open price is possible (open > limit_down).",
    },
    "events": {
        "event_id": "Unique event identifier.",
        "symbol": "Security code string.",
        "type": "Event type: dividend / stock_bonus / stock_split / split / delisting.",
        "record_date": "Record date (entitlement register date).",
        "effective_date": "Ex-date / effective date.",
        "pay_date": "Cash payment date (may be empty when not applicable).",
        "cash_per_share": "Cash per share in CNY (may be empty when not applicable).",
        "share_multiplier": "Share multiplier for bonus/split events (e.g. 2.0 = 1 share becomes 2).",
        "settlement_price": "Settlement price per share for delistings (may be empty when unknown).",
    },
    "benchmark": {
        "date": "Trading day.",
        "close": "Synthetic index close, starts at 1000 on the first trading day.",
        "index_code": "Synthetic index identifier (`SIMIDX`).",
        "return_type": "`price` (price index) or `total_return`; this snapshot uses `price` and pays no dividends.",
    },
    "fundamentals": {
        "symbol": "Security code string.",
        "report_end": "Report period end (annual report: 31 December).",
        "available_at": "First instant the report became public; Asia/Shanghai timezone-aware ISO timestamp. Filter with `available_at <= cutoff`.",
        "version": "Report version: 1 = original filing, 2 = restatement (a later, separate row).",
        "net_profit_ytd": "Year-to-date net profit attributable to shareholders, CNY.",
        "equity": "Shareholders' equity, CNY.",
        "revenue_ytd": "Year-to-date revenue, CNY.",
        "assets": "Total assets, CNY; equals liabilities + equity.",
        "liabilities": "Total liabilities, CNY.",
        "ocf_ytd": "Year-to-date operating cash flow, CNY.",
    },
    "exposures": {
        "date": "Trading day.",
        "symbol": "Security code string.",
        "industry": "Static synthetic industry label (assigned independently of returns).",
        "market_cap": "Total market cap in CNY = raw close * total shares outstanding.",
    },
}


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def _safe_token(value: Any, name: str) -> str:
    token = str(value).strip()
    if not token or token in {".", ".."} or any(c in token for c in '\\/:*?"<>|') or ".." in token:
        raise InputError(f"invalid {name}: {value!r} (use a simple directory name)")
    return token


def _config_date(config: Mapping[str, Any], key: str) -> pd.Timestamp:
    if key not in config:
        raise InputError(f"fixture config is missing required key {key!r}")
    try:
        ts = pd.Timestamp(config[key])
    except Exception as exc:  # noqa: BLE001
        raise InputError(f"config {key!r} must be a date (YYYY-MM-DD), got {config[key]!r}") from exc
    if pd.isna(ts):
        raise InputError(f"config {key!r} must be a date (YYYY-MM-DD), got {config[key]!r}")
    if ts.tzinfo is not None:
        ts = ts.tz_convert("Asia/Shanghai").tz_localize(None)
    return ts.normalize()


# ---------------------------------------------------------------------------
# Table builders
# ---------------------------------------------------------------------------


def _build_members(dates: pd.DatetimeIndex, symbols: np.ndarray) -> tuple[pd.DataFrame, list[dict[str, Any]]]:
    """Build non-overlapping membership intervals with a July rotation."""

    rows: list[dict[str, Any]] = []
    open_start: dict[str, pd.Timestamp] = {}
    tenure: deque[str] = deque(symbols[:N_MEMBERS].tolist())
    bench: deque[str] = deque(symbols[N_MEMBERS:].tolist())
    for s in tenure:
        open_start[s] = pd.Timestamp(dates[0])

    rotations: list[dict[str, Any]] = []
    for year in range(int(dates[0].year), int(dates[-1].year) + 1):
        july = dates[(dates.year == year) & (dates.month == 7)]
        if len(july) == 0:
            continue
        rot = pd.Timestamp(july[0])
        exits = [tenure.popleft() for _ in range(N_REPLACEMENTS)]
        for s in exits:
            rows.append({"symbol": s, "in_date": open_start.pop(s), "out_date": rot})
            bench.append(s)
        entrants = [bench.popleft() for _ in range(N_REPLACEMENTS)]
        for s in entrants:
            open_start[s] = rot
            tenure.append(s)
        rotations.append(
            {
                "date": rot,
                "exits": exits,
                "entrants": entrants,
            }
        )
    for s, start in open_start.items():
        rows.append({"symbol": s, "in_date": start, "out_date": pd.NaT})

    members = pd.DataFrame(rows, columns=["symbol", "in_date", "out_date"])
    members["in_date"] = pd.to_datetime(members["in_date"]).astype("datetime64[ns]")
    members["out_date"] = pd.to_datetime(members["out_date"]).astype("datetime64[ns]")
    members = members.sort_values(["symbol", "in_date"], kind="mergesort").reset_index(drop=True)
    return members, rotations


def _build_fundamentals(
    rng: np.random.Generator,
    dates: pd.DatetimeIndex,
    data_end: pd.Timestamp,
    symbols: np.ndarray,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Annual simulated reports with point-in-time availability and a few restatements."""

    n_sym = len(symbols)
    base_year = int(dates[0].year) - 1
    end_year = int(data_end.year)
    report_years = list(range(base_year, end_year + 1))
    data_end_exclusive = data_end + timedelta(days=1)

    rev_base = rng.lognormal(mean=np.log(8.0e9), sigma=0.65, size=n_sym)
    rev_growth = np.clip(rng.normal(0.08, 0.06, size=n_sym), -0.05, 0.30)
    margin = np.clip(rng.normal(0.10, 0.04, size=n_sym), 0.01, 0.30)
    equity_base = rng.lognormal(mean=np.log(5.0e9), sigma=0.55, size=n_sym)
    leverage = rng.uniform(0.45, 1.40, size=n_sym)
    ocf_ratio = rng.uniform(0.55, 1.50, size=n_sym)

    rows: list[dict[str, Any]] = []
    n_original = 0
    n_corrections = 0
    correction_keys: list[tuple[str, str, str]] = []
    avail_dates: list[pd.Timestamp] = []

    for i, sym in enumerate(symbols):
        for y in report_years:
            report_end = pd.Timestamp(year=y, month=12, day=31)
            # Annual report publication: between 15 March and 25 April of year y+1,
            # 16:00 Asia/Shanghai.  No annual report is available before 15 March.
            offset = (i * 7 + (y - base_year) * 11) % 42
            avail_day = pd.Timestamp(year=y + 1, month=3, day=15) + timedelta(days=offset)
            avail_local = avail_day + timedelta(hours=16)
            if avail_local >= data_end_exclusive:
                continue

            age = y - base_year
            revenue = rev_base[i] * (1.0 + rev_growth[i]) ** age * (1.0 + rng.normal(0.0, 0.025))
            profit = revenue * margin[i] * (1.0 + rng.normal(0.0, 0.06))
            equity = equity_base[i] * (1.07 ** age) + 0.55 * profit
            liabilities = max(equity, 1.0) * leverage[i]
            ocf = profit * ocf_ratio[i] * (1.0 + rng.normal(0.0, 0.10))

            revenue_r = round(float(revenue), 2)
            profit_r = round(float(profit), 2)
            equity_r = round(float(equity), 2)
            liab_r = round(float(liabilities), 2)
            assets_r = round(equity_r + liab_r, 2)
            ocf_r = round(float(ocf), 2)

            rows.append(
                {
                    "symbol": str(sym),
                    "report_end": report_end,
                    "available_at": avail_local,
                    "version": 1,
                    "net_profit_ytd": profit_r,
                    "equity": equity_r,
                    "revenue_ytd": revenue_r,
                    "assets": assets_r,
                    "liabilities": liab_r,
                    "ocf_ytd": ocf_r,
                }
            )
            n_original += 1
            avail_dates.append(avail_local)

            # A small, deterministic subset of reports gets a later restatement:
            # every 9th symbol, every third report year (y - base_year) % 3 == 2.
            if (i % 9 == 0) and ((y - base_year) % 3 == 2):
                corr_offset = 120 + (i * 3 + (y % 5)) % 40
                corr_local = avail_day + timedelta(days=corr_offset, hours=18, minutes=30)
                if corr_local >= data_end_exclusive:
                    continue
                d_rev = round(float(rng.uniform(0.01, 0.04)), 4) * (1.0 if rng.random() < 0.5 else -1.0)
                d_np = round(float(rng.uniform(0.04, 0.15)), 4) * (1.0 if rng.random() < 0.5 else -1.0)
                d_ocf = round(float(rng.uniform(0.03, 0.12)), 4) * (1.0 if rng.random() < 0.5 else -1.0)
                revenue2 = round(revenue_r * (1.0 + d_rev), 2)
                profit2 = round(profit_r * (1.0 + d_np), 2)
                equity2 = round(equity_r + (profit2 - profit_r), 2)
                assets2 = round(equity2 + liab_r, 2)
                ocf2 = round(ocf_r * (1.0 + d_ocf), 2)
                rows.append(
                    {
                        "symbol": str(sym),
                        "report_end": report_end,
                        "available_at": corr_local,
                        "version": 2,
                        "net_profit_ytd": profit2,
                        "equity": equity2,
                        "revenue_ytd": revenue2,
                        "assets": assets2,
                        "liabilities": liab_r,
                        "ocf_ytd": ocf2,
                    }
                )
                n_corrections += 1
                correction_keys.append((str(sym), str(report_end.date()), str(corr_local.date())))
                avail_dates.append(corr_local)

    fundamentals = pd.DataFrame(rows)
    fundamentals["report_end"] = pd.to_datetime(fundamentals["report_end"]).astype("datetime64[ns]")
    fundamentals["available_at"] = pd.to_datetime(fundamentals["available_at"]).dt.tz_localize("Asia/Shanghai")
    fundamentals["version"] = fundamentals["version"].astype("int64")
    for c in ("net_profit_ytd", "equity", "revenue_ytd", "assets", "liabilities", "ocf_ytd"):
        fundamentals[c] = fundamentals[c].astype("float64")
    fundamentals = fundamentals.sort_values(
        ["symbol", "report_end", "available_at", "version"], kind="mergesort"
    ).reset_index(drop=True)
    meta = {
        "rows": int(len(fundamentals)),
        "original_reports": int(n_original),
        "restatements": int(n_corrections),
        "report_years": [int(y) for y in sorted({int(x.year) for x in fundamentals["report_end"]})],
        "first_available_at": min(avail_dates).isoformat() if avail_dates else None,
        "last_available_at": max(avail_dates).isoformat() if avail_dates else None,
        "correction_examples": correction_keys[:5],
    }
    return fundamentals, meta


def _build_tables(
    dates: pd.DatetimeIndex, seed: int, data_end: pd.Timestamp
) -> tuple[dict[str, pd.DataFrame], dict[str, Any]]:
    rng = np.random.default_rng(seed)
    n = len(dates)
    m = N_SYMBOLS
    symbols = np.array([f"SIM{i:04d}" for i in range(1, m + 1)], dtype=object)

    # ---- security characteristics -------------------------------------
    base_price = np.clip(np.exp(rng.normal(np.log(18.0), 0.45, size=m)), 5.0, 120.0)
    float_shares = np.clip(
        np.round(np.exp(rng.normal(np.log(6.0e8), 0.45, size=m)) / 1e4) * 1e4, 5.0e7, 3.0e9
    )
    total_ratio = rng.uniform(1.15, 1.90, size=m)
    total_shares = np.round(float_shares * total_ratio / 1e4) * 1e4
    industry_cycle = np.array(INDUSTRIES, dtype=object)[np.arange(m) % len(INDUSTRIES)]
    industry_for_symbol = industry_cycle[rng.permutation(m)]

    # ---- common + idiosyncratic return shocks --------------------------
    mkt_overnight = rng.normal(0.00005, 0.0040, size=n)
    mkt_intraday = rng.normal(0.00015, 0.0085, size=n)
    idio_overnight = rng.normal(0.0, 0.0090, size=(n, m))
    idio_intraday = rng.normal(0.0, 0.0140, size=(n, m))

    log_overnight = mkt_overnight[:, None] + idio_overnight
    log_intraday = mkt_intraday[:, None] + idio_intraday
    log_close = np.log(base_price)[None, :] + np.cumsum(log_overnight + log_intraday, axis=0)
    log_open = log_close - log_intraday
    open_px = np.maximum(np.round(np.exp(log_open), 2), 0.01)
    close_px = np.maximum(np.round(np.exp(log_close), 2), 0.01)
    adj_open = open_px.copy()
    adj_close = close_px.copy()
    prev_close = np.vstack([base_price[None, :], close_px[:-1]])

    # ---- turnover / volume --------------------------------------------
    turnover_base = np.exp(rng.normal(np.log(0.011), 0.45, size=m))
    turnover_noise = rng.normal(0.0, 0.55, size=(n, m))
    turnover = turnover_base[None, :] * np.exp(turnover_noise) * (1.0 + 2.5 * np.abs(mkt_intraday[:, None]))
    turnover = np.round(np.clip(turnover, 0.0001, 0.35), 6)
    volume = np.maximum(np.floor(turnover * float_shares[None, :] / LOT_SIZE) * LOT_SIZE, LOT_SIZE).astype("int64")

    date_rep = np.repeat(dates.values, m)
    symbol_tile = np.tile(symbols, n)
    flat_dates = pd.to_datetime(date_rep)

    bars = pd.DataFrame(
        {
            "date": flat_dates,
            "symbol": symbol_tile,
            "open": open_px.ravel(),
            "close": close_px.ravel(),
            "adj_open": adj_open.ravel(),
            "adj_close": adj_close.ravel(),
            "turnover": turnover.ravel(),
            "status": np.full(n * m, "normal", dtype=object),
            "volume": volume.ravel(),
            "is_st": np.zeros(n * m, dtype=bool),
        }
    )

    # ---- security rules ------------------------------------------------
    limit_up = np.round(prev_close * LIMIT_UP_MULTIPLIER, 2)
    limit_down = np.round(prev_close * LIMIT_DOWN_MULTIPLIER, 2)
    can_buy_open = open_px < limit_up
    can_sell_open = open_px > limit_down
    security_rules = pd.DataFrame(
        {
            "date": flat_dates,
            "symbol": symbol_tile,
            "buy_min": np.full(n * m, LOT_SIZE, dtype="int64"),
            "buy_step": np.full(n * m, LOT_SIZE, dtype="int64"),
            "sell_step": np.full(n * m, LOT_SIZE, dtype="int64"),
            "limit_up": limit_up.ravel(),
            "limit_down": limit_down.ravel(),
            "has_limit": np.ones(n * m, dtype=bool),
            "can_buy_open": can_buy_open.ravel(),
            "can_sell_open": can_sell_open.ravel(),
        }
    )

    # ---- exposures -----------------------------------------------------
    market_cap = np.round(close_px * total_shares[None, :], 2)
    exposures = pd.DataFrame(
        {
            "date": flat_dates,
            "symbol": symbol_tile,
            "industry": np.tile(industry_for_symbol, n),
            "market_cap": market_cap.ravel(),
        }
    )

    # ---- benchmark -----------------------------------------------------
    market_simple = np.exp(mkt_overnight + mkt_intraday) - 1.0
    bench_close = 1000.0 * np.cumprod(1.0 + market_simple)
    benchmark = pd.DataFrame(
        {
            "date": dates.values,
            "close": np.round(bench_close, 4),
            "index_code": BENCHMARK_INDEX_CODE,
            "return_type": BENCHMARK_RETURN_TYPE,
        }
    )

    # ---- members / fundamentals / events --------------------------------
    members, rotations = _build_members(dates, symbols)
    fundamentals, fundamentals_meta = _build_fundamentals(rng, dates, data_end, symbols)
    events = empty_table("events")
    calendar = pd.DataFrame({"date": dates.values})

    tables = {
        "calendar": calendar,
        "members": members,
        "bars": bars,
        "security_rules": security_rules,
        "events": events,
        "benchmark": benchmark,
        "fundamentals": fundamentals,
        "exposures": exposures,
    }
    # canonical column order
    tables = {name: tables[name][SCHEMAS[name]].copy() for name in TABLE_ORDER}

    meta: dict[str, Any] = {
        "symbols": [str(s) for s in symbols],
        "rotations": rotations,
        "fundamentals": fundamentals_meta,
        "data_end": pd.Timestamp(data_end),
        "limit_up_open_blocks": int((~can_buy_open).sum()),
        "limit_down_open_blocks": int((~can_sell_open).sum()),
        "first_trading_day": dates[0],
        "last_trading_day": dates[-1],
        "n_trading_days": n,
        "industry_for_symbol": {str(s): str(ind) for s, ind in zip(symbols, industry_for_symbol)},
        "total_shares": {str(s): float(x) for s, x in zip(symbols, total_shares)},
    }
    return tables, meta


# ---------------------------------------------------------------------------
# Data dictionary / manifest rendering
# ---------------------------------------------------------------------------


def _render_data_dictionary(
    snapshot: str,
    seed: int,
    dates: pd.DatetimeIndex,
    tables: Mapping[str, pd.DataFrame],
    meta: Mapping[str, Any],
) -> str:
    lines: list[str] = []
    lines.append(f"# QuantLab synthetic snapshot data dictionary — `{snapshot}`")
    lines.append("")
    lines.append(
        "> **SYNTHETIC / 模拟数据 — NOT REAL MARKET DATA.** This snapshot is a deterministic "
        "engineering fixture for QuantLab. It must never be presented as evidence about real "
        "securities or real trading performance."
    )
    lines.append("")
    lines.append("## Snapshot overview")
    lines.append("")
    lines.append("| item | value |")
    lines.append("|---|---|")
    lines.append(f"| source / source_kind | `{SOURCE}` / `{SOURCE_KIND}` |")
    lines.append(f"| snapshot | `{snapshot}` |")
    lines.append(f"| generator | `quantlab.data.fixture` (generator version {GENERATOR_VERSION}) |")
    lines.append(f"| RNG | `numpy.random.default_rng({seed})` |")
    lines.append(
        f"| config date range | warmup_start = {dates[0].date()}, data_end = {pd.Timestamp(meta['data_end']).date()} |"
    )
    lines.append(f"| first / last trading day | {dates[0].date()} / {dates[-1].date()} (all weekdays, synthetic) |")
    lines.append(f"| trading days | {len(dates)} |")
    lines.append(f"| symbols | {N_SYMBOLS} (`SIM0001`..`SIM0064`) |")
    lines.append(f"| members at any instant | {N_MEMBERS} |")
    lines.append(f"| membership rows | {len(tables['members'])} |")
    lines.append(f"| bars rows | {len(tables['bars']):,} |")
    lines.append(f"| security_rules rows | {len(tables['security_rules']):,} |")
    lines.append(f"| exposures rows | {len(tables['exposures']):,} |")
    lines.append(f"| benchmark rows | {len(tables['benchmark']):,} |")
    lines.append(f"| fundamentals rows | {len(tables['fundamentals']):,} |")
    lines.append(f"| events rows | {len(tables['events'])} (empty typed table by design) |")
    lines.append("")
    lines.append("## Conventions and units")
    lines.append("")
    lines.append("- All dates are **timezone-naive** `datetime64[ns]` day stamps representing Asia/Shanghai trading dates; CSV dates are `YYYY-MM-DD`.")
    lines.append("- `fundamentals.available_at` is the only timezone-aware column: Asia/Shanghai ISO-8601 timestamps (e.g. `2024-03-20T16:00:00+08:00`). Point-in-time filtering is `available_at <= cutoff` (the cutoff date includes the whole day).")
    lines.append("- `members` intervals are **left-closed, right-open**: a symbol is a member on `d` iff `in_date <= d < out_date`; an empty `out_date` means still a member at data end.")
    lines.append("- Prices are in CNY per share and strictly positive. Raw and adjusted prices coincide in this snapshot because it has no corporate actions.")
    lines.append("- `turnover` is a decimal fraction (0.01 = 1%), not a percent number. `volume` is in shares. `market_cap` is in CNY.")
    lines.append("- Monetary fundamentals are in CNY; flows (`*_ytd`) are year-to-date. Negative values are allowed for profit/equity/OCF in general; the simulated values are positive here.")
    lines.append(
        "- All snapshot outputs are sorted by primary key. Primary keys: "
        + "; ".join(f"`{t}` = ({', '.join(_pk(t))})" for t in TABLE_ORDER)
        + "."
    )
    lines.append("")
    lines.append("## Synthetic data-generating process")
    lines.append("")
    lines.append("### Prices and benchmark")
    lines.append("")
    lines.append("- Daily log returns are a common market shock plus independent idiosyncratic shocks: an overnight component (open vs previous close) and an intraday component (close vs open). Both are mean-zero normal with small positive drift; prices are exponentiated, rounded to 0.01 CNY, and floored at 0.01.")
    lines.append("- The synthetic benchmark `SIMIDX` is a price index starting at 1000 and compounding the common market return `exp(mkt_overnight + mkt_intraday) - 1`. It is not a real index and pays no dividends (`return_type=price`).")
    lines.append("- No selection signal is constructed from future returns: membership is a deterministic schedule (below) and all prices depend only on same-day/idiosyncratic random shocks.")
    lines.append("- `turnover` is a positive log-normal symbol baseline times noise, scaled mildly by absolute market return and clipped to [0.0001, 0.35]. `volume` = floor(turnover * float shares / 100) * 100 shares.")
    lines.append("")
    lines.append("### Membership and rotation")
    lines.append("")
    lines.append(f"- Initially {N_MEMBERS} symbols (`SIM0001`–`SIM0060`) are members from {dates[0].date()}; `SIM0061`–`SIM0064` start on the bench.")
    lines.append(f"- On the first July trading day of every year, {N_REPLACEMENTS} members leave and {N_REPLACEMENTS} enter: the longest-tenured members exit and the names that have waited longest re-enter. All {N_SYMBOLS} symbols are used; pre-inclusion bars are retained for warm-up/history.")
    lines.append("- Membership is always exactly 60 names at the close of every trading day; no interval overlaps; exited names may re-enter after at least one full year on the bench.")
    lines.append("")
    lines.append("| rotation date | exits | entrants |")
    lines.append("|---|---|---|")
    for r in meta["rotations"]:
        lines.append(f"| {pd.Timestamp(r['date']).date()} | {', '.join(r['exits'])} | {', '.join(r['entrants'])} |")
    lines.append("")
    lines.append("### Security rules")
    lines.append("")
    lines.append("- Lot rules: `buy_min=100`, `buy_step=100`, `sell_step=100` shares.")
    lines.append("- Limits are an approximation from the previous raw close: `limit_up = round(prev_close * 1.10, 2)`, `limit_down = round(prev_close * 0.90, 2)` (`has_limit=True`). No ST (5%) / board-specific limits are modelled.")
    lines.append(f"- `can_buy_open = open < limit_up` and `can_sell_open = open > limit_down`. In this snapshot {meta['limit_up_open_blocks']} bar(s) opened at/above limit-up and {meta['limit_down_open_blocks']} opened at/below limit-down.")
    lines.append("")
    lines.append("### Exposures, fundamentals, events")
    lines.append("")
    lines.append("- `industry` is a static, arbitrary synthetic label assigned independently of returns; `market_cap = raw close * total shares outstanding` (same-day close, known at the close).")
    lines.append(f"- `fundamentals` contains {meta['fundamentals']['original_reports']} simulated annual original reports (report_end 31 December, `version=1`) for report years {meta['fundamentals']['report_years']}, published between 15 March and 25 April of the following year at 16:00 Asia/Shanghai, plus {meta['fundamentals']['restatements']} later restatements (`version=2`, 120–159 days after the original).")
    lines.append("- A restatement is a separate row with its own later `available_at`; the original row remains in the table. Use `available_at <= cutoff` and, for a given report, the latest available version. `assets = liabilities + equity` holds for every row.")
    lines.append("- `events.csv` is present with the full schema but **zero rows**: this snapshot deliberately models no corporate actions, suspensions, ST names, limit-hit executions or delistings. Deterministic small fixtures for those cases live in `tests/test_data_layer.py` (and downstream layer tests), not in this snapshot.")
    lines.append("")
    lines.append("## Tables")
    lines.append("")
    for name in TABLE_ORDER:
        df = tables[name]
        lines.append(f"### `{name}.csv` — {len(df):,} rows")
        lines.append("")
        lines.append(f"Primary key: ({', '.join(_pk(name))})")
        lines.append("")
        lines.append("| column | dtype | description |")
        lines.append("|---|---|---|")
        for c in SCHEMAS[name]:
            dtype = _dtype_label(df[c])
            desc = _COLUMN_DOCS.get(name, {}).get(c, "")
            lines.append(f"| `{c}` | {dtype} | {desc} |")
        lines.append("")
        if name == "members":
            open_rows = int(df["out_date"].isna().sum())
            lines.append(f"Rows with an open interval (`out_date` empty): {open_rows}. Rotations create non-overlapping adjacent intervals; exited names can re-enter in a later interval.")
            lines.append("")
        if name == "events":
            lines.append("The empty table is intentional and authoritative for this synthetic snapshot: it means 'no corporate actions', not 'unknown corporate actions'. Tests for dividend/split/delisting event handling build their own small deterministic fixtures.")
            lines.append("")
        if name == "fundamentals":
            lines.append(f"Report years present: {meta['fundamentals']['report_years']}. First/last `available_at`: {meta['fundamentals']['first_available_at']} / {meta['fundamentals']['last_available_at']}. Restatement examples: {meta['fundamentals']['correction_examples']}.")
            lines.append("")
        if name == "benchmark":
            lines.append(f"`index_code={BENCHMARK_INDEX_CODE}`, `return_type={BENCHMARK_RETURN_TYPE}`. The index is a synthetic common-factor price index, not a real benchmark.")
            lines.append("")
    lines.append("## Files and manifests")
    lines.append("")
    lines.append("- Raw CSVs live in `data/raw/synthetic/<snapshot>/` (UTF-8, header row, `YYYY-MM-DD` dates).")
    lines.append("- `_manifest.json` records SHA-256 and row counts for every raw file, the seed, date range and generator. It never hashes itself.")
    lines.append("- `data/processed/synthetic/<snapshot>/` holds the normalized Parquet tables, `quality.json` and `manifest.json` (raw input hashes + processed output hashes); `data/database/research.duckdb` exposes same-named views for each normalized table.")
    lines.append("")
    lines.append("## Point-in-time and cutoff rules")
    lines.append("")
    lines.append("- `load_snapshot(source, snapshot, date_cutoff=D)` truncates: `calendar/bars/security_rules/exposures/benchmark` by `date <= D`; `members` by `in_date <= D` (whole intervals kept, left-closed/right-open); `events` by `effective_date <= D` and `record_date <= D`; `fundamentals` by `available_at` <= end of day D (Asia/Shanghai).")
    lines.append("- Never use a symbol before its `in_date` or a fundamental row before its `available_at`. Membership exits are part of the interval and must not be back-filled from a later roster.")
    lines.append("- Fundamental announcement dates for one year happen after the previous year's signal dates: e.g. a 2023 annual report is published in March/April 2024 and therefore cannot be used for a 2024-01-31 signal.")
    lines.append("")
    lines.append("## Known limitations (non-claims)")
    lines.append("")
    lines.append("- Weekdays only: no real exchange holidays (e.g. 2014-01-01 is a synthetic trading day by construction) and no Chinese New Year gaps. This is not a real A-share calendar.")
    lines.append("- No corporate actions, dividends, splits, suspensions, ST names, delistings or limit-hit events in the main snapshot; `adj_open == open`, `adj_close == close`, `status == normal`, `is_st == False`, `events` empty.")
    lines.append("- Only annual fundamentals (no quarterly reports); values are simulated, not from any company. `industry` labels are arbitrary and static.")
    lines.append("- Benchmark is a synthetic common-factor index, not a published index. `market_cap` uses same-day close; it is known at that day's close, not at the open.")
    lines.append("- Membership rotation dates are weekdays; because the synthetic calendar is weekdays only, the first July trading day can fall on 1–3 July.")
    lines.append("")
    return "\n".join(lines)


def _pk(name: str) -> list[str]:
    from .validate import PRIMARY_KEYS

    return PRIMARY_KEYS[name]


def _dtype_label(s: pd.Series) -> str:
    if isinstance(s.dtype, pd.DatetimeTZDtype):
        return "datetime64[ns, Asia/Shanghai]"
    if pd.api.types.is_datetime64_any_dtype(s):
        return "datetime64[ns] (naive date)"
    if pd.api.types.is_bool_dtype(s):
        return "bool"
    if pd.api.types.is_integer_dtype(s):
        return "int64"
    if pd.api.types.is_float_dtype(s):
        return "float64"
    return "string"


# ---------------------------------------------------------------------------
# CSV writing
# ---------------------------------------------------------------------------


def _write_csv(df: pd.DataFrame, path: Path) -> None:
    out = df.copy()
    for c in out.columns:
        if c == "available_at":
            out[c] = out[c].map(lambda x: None if pd.isna(x) else pd.Timestamp(x).isoformat())
        elif pd.api.types.is_datetime64_any_dtype(out[c]) and not isinstance(out[c].dtype, pd.DatetimeTZDtype):
            out[c] = out[c].dt.strftime("%Y-%m-%d")
    out.to_csv(path, index=False, encoding="utf-8", lineterminator="\n")


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------


def generate_fixture(config: Mapping[str, Any], snapshot: str, root: Path | None = None) -> Path:
    """Generate a deterministic synthetic snapshot and return its raw directory.

    Parameters
    ----------
    config:
        Parsed config dict (e.g. ``quantlab.config.load_config``).  Uses
        ``seed``, ``warmup_start`` and ``data_end``.
    snapshot:
        Snapshot name, e.g. ``sim42``.  Output goes to
        ``<root>/data/raw/synthetic/<snapshot>/``.
    root:
        Project root; defaults to the repository root.  Tests pass ``tmp_path``.

    Returns
    -------
    pathlib.Path
        The raw snapshot directory containing the eight CSV tables,
        ``_manifest.json`` and ``_data_dictionary.md``.
    """

    if not isinstance(config, Mapping):
        raise InputError("generate_fixture expects the parsed config dict")
    token = _safe_token(snapshot, "snapshot")
    seed = int(config.get("seed", 42))
    warmup_start = _config_date(config, "warmup_start")
    data_end = _config_date(config, "data_end")
    if warmup_start > data_end:
        raise InputError(f"warmup_start ({warmup_start.date()}) must not be after data_end ({data_end.date()})")

    dates = pd.bdate_range(warmup_start, data_end)
    if len(dates) == 0:
        raise InputError(f"no weekdays between warmup_start={warmup_start.date()} and data_end={data_end.date()}")
    dates = pd.DatetimeIndex(dates)

    root_path = Path(root).resolve() if root is not None else PROJECT_ROOT
    out_dir = root_path / "data" / "raw" / SOURCE / token
    out_dir.mkdir(parents=True, exist_ok=True)

    tables, meta = _build_tables(dates, seed, data_end)

    # Sanity checks before persisting: never emit a snapshot that fails its own contract.
    quality = validate_tables(tables)
    if not quality["ok"]:  # pragma: no cover - would indicate a generator bug
        raise DataValidationError(
            "generated synthetic snapshot failed its own validation: "
            + "; ".join(f"{e['table']}.{e['check']}: {e['message']}" for e in quality["errors"][:5])
        )

    files: dict[str, dict[str, Any]] = {}
    for name in TABLE_ORDER:
        path = out_dir / f"{name}.csv"
        _write_csv(tables[name], path)
        files[f"{name}.csv"] = {
            "sha256": sha256_file(path),
            "bytes": path.stat().st_size,
            "rows": int(len(tables[name])),
            "columns": SCHEMAS[name],
        }

    dictionary = _render_data_dictionary(token, seed, dates, tables, meta)
    dict_path = out_dir / "_data_dictionary.md"
    dict_path.write_text(dictionary, encoding="utf-8", newline="\n")
    files[dict_path.name] = {
        "sha256": sha256_file(dict_path),
        "bytes": dict_path.stat().st_size,
    }

    manifest: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "kind": "raw",
        "source": SOURCE,
        "source_kind": SOURCE_KIND,
        "is_synthetic": True,
        "snapshot": token,
        "seed": seed,
        "generator": "quantlab.data.fixture",
        "generator_version": GENERATOR_VERSION,
        "generated_at": utc_now_iso(),
        "config_dates": {
            "warmup_start": str(warmup_start.date()),
            "data_end": str(data_end.date()),
        },
        "calendar": {
            "first_trading_day": str(dates[0].date()),
            "last_trading_day": str(dates[-1].date()),
            "n_trading_days": int(len(dates)),
            "rule": "all weekdays (Mon-Fri) in [warmup_start, data_end]; NOT a real exchange calendar",
        },
        "counts": {name: int(len(tables[name])) for name in TABLE_ORDER},
        "symbols": meta["symbols"],
        "membership": {
            "initial_members": N_MEMBERS,
            "replacements_per_year": N_REPLACEMENTS,
            "rotations": [
                {
                    "date": str(pd.Timestamp(r["date"]).date()),
                    "exits": r["exits"],
                    "entrants": r["entrants"],
                }
                for r in meta["rotations"]
            ],
        },
        "fundamentals": meta["fundamentals"],
        "security_rules_notes": {
            "limit_rule": "round(prev_close * 1.10 / 0.90, 2); approximate",
            "limit_up_open_blocks": meta["limit_up_open_blocks"],
            "limit_down_open_blocks": meta["limit_down_open_blocks"],
        },
        "files": files,
        "data_dictionary": "_data_dictionary.md",
        "notes": [
            "SYNTHETIC engineering fixture; not evidence about real securities.",
            "Weekdays only; no real holidays, suspensions, ST, corporate actions or limit hits are modelled in this snapshot.",
            "adjusted prices equal raw prices; events is an empty typed table.",
        ],
    }
    write_json(out_dir / "_manifest.json", manifest)
    return out_dir


__all__ = ["generate_fixture", "SOURCE", "SOURCE_KIND", "N_SYMBOLS", "N_MEMBERS", "N_REPLACEMENTS"]
