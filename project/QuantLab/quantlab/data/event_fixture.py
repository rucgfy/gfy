"""Synthetic abnormal-event snapshot `events01` and continuous-account scenarios.

SYNTHETIC ENGINEERING VALIDATION ONLY -- this is not real market data, not a
real index, and never evidence about real trading performance.

The snapshot is hand-authored (no RNG) so that every fill, rejection, corporate
action and cash movement can be reconciled to a closed-form calculation.  It
models seven synthetic securities (symbols `A`..`G`) on a weekdays-only
calendar (2024-01-02 .. 2024-05-31) and exercises:

* A: held name dropped from the index and suspended on the rebalance entry date
     -> sell rejected, target buy shrunk to what cash (not unsold market value)
     can fund; later resumption and sale; next period continues from the real book.
* B: open at limit-up cannot be bought; open at limit-down cannot be sold;
     both recover in a later period.
* C: cash dividend -- record-date entitlement lock, ex-date price adjustment and
     receivable, pay-date cash conversion, no double counting of return.
* D: 2-for-1 stock bonus (share count doubles, price halves, equity unchanged)
     and a delisting settled at `settlement_price` through receivable -> cash.
* E: one five-period continuous account combining the above with fees, rejects,
     cashflows, split/dividend/delisting and period-by-period reconciliation.

Public entry points
-------------------
`build_events01_tables()`   in-memory canonical tables (also used by tests)
`generate_events01(root)`   write raw CSVs + data dictionary + raw manifest
`run_event_scenarios(root)` regenerate snapshot (optional), ingest it, run all
                             scenarios and write `runs/s1_5/events/` evidence
`run_scenarios(tables)`     run all scenario strategies on given tables
`make_schedule(periods)`    deterministic signal/entry schedule helper

Run `python -m quantlab.data.event_fixture` from the project root to regenerate
the snapshot and the evidence directory.
"""

from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path
from typing import Any, Mapping

import numpy as np
import pandas as pd

from ..artifacts import PROJECT_ROOT, code_fingerprint, sha256_file, utc_now_iso, write_json
from ..backtest.engine import run_strategy
from ..errors import DataValidationError
from .ingest import ingest_snapshot, load_snapshot, raw_snapshot_dir
from .validate import (
    BOOL_COLUMNS,
    DATE_COLUMNS,
    FLOAT_COLUMNS,
    INT_COLUMNS,
    SCHEMAS,
    TABLE_ORDER,
    TZ_COLUMNS,
    validate_tables,
)

SOURCE = "synthetic"
SNAPSHOT = "events01"
GENERATOR = "quantlab.data.event_fixture"
GENERATOR_VERSION = "1.0"
BENCHMARK_CODE = "EVTIDX"
BENCHMARK_LEVEL = 1000.0
LOT = 100
COST_BPS = 5.0
DISCLAIMER = (
    "SYNTHETIC ENGINEERING VALIDATION ONLY. events01 is a hand-authored fixture, "
    "not real market data, not a real index, and not evidence about real trading performance."
)

TIMELINE_START = "2024-01-02"
TIMELINE_END = "2024-05-31"
SIGNAL_DATES = ("2024-01-02", "2024-01-31", "2024-02-29", "2024-03-29", "2024-04-30")
ENTRY_DATES = ("2024-01-03", "2024-02-01", "2024-03-01", "2024-04-01", "2024-05-01")

G_LAST_BAR = "2024-04-30"
SUSPENDED_DATES: dict[str, tuple[str, ...]] = {
    "A": ("2024-02-01", "2024-02-02", "2024-02-05", "2024-02-06"),
}
#: (symbol, date) -> ("cash", per-share dividend) | ("split", share multiplier).
#: Used only to build the exchange's ex-rights reference price for that day's limits.
EX_DATE_REFERENCE: dict[tuple[str, str], tuple[str, float]] = {
    ("E", "2024-04-01"): ("cash", 1.00),
    ("F", "2024-05-01"): ("split", 2.0),
}

SYMBOLS = ("A", "B", "C", "D", "E", "F", "G")
BASE_PRICE = {"A": 10.00, "B": 20.00, "C": 10.00, "D": 10.00, "E": 20.00, "F": 30.00, "G": 8.00}
PRICE_CHANGES: dict[str, tuple[tuple[str, float], ...]] = {
    "A": (),
    "B": (),
    "C": (("2024-02-01", 11.00),),
    "D": (("2024-03-01", 9.00),),
    "E": (("2024-04-01", 19.00),),
    "F": (("2024-05-01", 15.00),),
    "G": (),
}
TOTAL_SHARES = {
    "A": 1_000_000_000.0,
    "B": 800_000_000.0,
    "C": 500_000_000.0,
    "D": 600_000_000.0,
    "E": 700_000_000.0,
    "F": 300_000_000.0,
    "G": 200_000_000.0,
}
INDUSTRY = {
    "A": "Industrials",
    "B": "Technology",
    "C": "Technology",
    "D": "Materials",
    "E": "Consumer",
    "F": "Healthcare",
    "G": "Financials",
}
SYMBOL_ROLES = {
    "A": "held name removed from index; suspended 2024-02-01..2024-02-06; resumes 2024-02-07",
    "B": "enters index 2024-02-01; the cash-constrained target buy",
    "C": "opens at limit-up 11.00 on 2024-02-01 (cannot buy); normal from 2024-02-02",
    "D": "opens at limit-down 9.00 on 2024-03-01 (cannot sell); normal from 2024-03-04",
    "E": "1.00/share cash dividend: record 2024-03-29, ex 2024-04-01 (20.00 -> 19.00), pay 2024-04-03",
    "F": "2-for-1 stock bonus: record 2024-04-30, ex 2024-05-01 (30.00 -> 15.00), no cash pay date",
    "G": "delisted: record 2024-04-30, effective 2024-05-01 at settlement_price 6.50, pay 2024-05-06; no bars from 2024-05-01",
}
MEMBER_ROWS = (
    # symbol, in_date, out_date (None = still a member at data end)
    ("A", "2024-01-02", "2024-02-01"),
    ("B", "2024-02-01", None),
    ("C", "2024-01-02", None),
    ("D", "2024-01-02", None),
    ("E", "2024-01-02", None),
    ("F", "2024-01-02", None),
    ("G", "2024-01-02", "2024-05-01"),
)
EVENT_ROWS: tuple[dict[str, Any], ...] = (
    {
        "event_id": "EVT-DIV-E-20240329",
        "symbol": "E",
        "type": "dividend",
        "record_date": "2024-03-29",
        "effective_date": "2024-04-01",
        "pay_date": "2024-04-03",
        "cash_per_share": 1.00,
        "share_multiplier": np.nan,
        "settlement_price": np.nan,
    },
    {
        "event_id": "EVT-SPLIT-F-20240430",
        "symbol": "F",
        "type": "stock_bonus",
        "record_date": "2024-04-30",
        "effective_date": "2024-05-01",
        "pay_date": pd.NaT,
        "cash_per_share": 0.0,
        "share_multiplier": 2.0,
        "settlement_price": np.nan,
    },
    {
        "event_id": "EVT-DELIST-G-20240430",
        "symbol": "G",
        "type": "delisting",
        "record_date": "2024-04-30",
        "effective_date": "2024-05-01",
        "pay_date": "2024-05-06",
        "cash_per_share": 0.0,
        "share_multiplier": np.nan,
        "settlement_price": 6.50,
    },
)


# ---------------------------------------------------------------------------
# Scenario definitions (inputs only -- expected values live in the tests and in
# the hand-check table built by _hand_checks, never fed back into the engine).
# ---------------------------------------------------------------------------

SCENARIOS: tuple[dict[str, Any], ...] = (
    {
        "key": "A_suspended_sell",
        "strategy_id": "EVT-A",
        "description": "A dropped from index and suspended -> sell rejected; B capped by cash; resume and sell later; next period from real book",
        "periods": 3,
        "initial_cash": 100_000.0,
        "targets": (
            ("2024-01-02", "A", 0.95),
            ("2024-01-31", "B", 1.00),
            ("2024-02-29", "B", 1.00),
        ),
    },
    {
        "key": "B_limit_blocks",
        "strategy_id": "EVT-B",
        "description": "C opens limit-up (buy rejected) and D opens limit-down (sell rejected) on entry dates; both recover in later periods",
        "periods": 4,
        "initial_cash": 50_000.0,
        "targets": (
            ("2024-01-02", "C", 0.45),
            ("2024-01-02", "D", 0.45),
            ("2024-01-31", "C", 0.80),
            ("2024-01-31", "D", 0.10),
            ("2024-02-29", "C", 0.80),
            ("2024-02-29", "D", 0.00),
            ("2024-03-29", "C", 0.80),
            ("2024-03-29", "D", 0.00),
        ),
    },
    {
        "key": "C_dividend",
        "strategy_id": "EVT-C",
        "description": "Cash dividend lifecycle: record close lock, ex-date receivable and price drop, pay-date cash; equity does not jump",
        "periods": 5,
        "initial_cash": 100_000.0,
        "targets": (("2024-01-02", "E", 0.90),),
    },
    {
        "key": "D_split",
        "strategy_id": "EVT-D1",
        "description": "2-for-1 stock bonus: 3,000 -> 6,000 shares, mark 30.00 -> 15.00, equity unchanged",
        "periods": 5,
        "initial_cash": 100_000.0,
        "targets": (("2024-01-02", "F", 0.90),),
    },
    {
        "key": "D_delisting",
        "strategy_id": "EVT-D2",
        "description": "Delisting settled at 6.50/share: removal and receivable at effective date, cash at pay date, loss recognised once",
        "periods": 5,
        "initial_cash": 100_000.0,
        "targets": (("2024-01-02", "G", 0.90),),
    },
    {
        "key": "E_continuous",
        "strategy_id": "EVT-E",
        "description": "Five-period continuous account: rejected sells/buys, limit blocks, dividend, split, delisting, fees and full cash reconciliation",
        "periods": 5,
        "initial_cash": 100_000.0,
        "targets": (
            ("2024-01-02", "A", 0.30),
            ("2024-01-02", "D", 0.20),
            ("2024-01-02", "E", 0.20),
            ("2024-01-02", "F", 0.15),
            ("2024-01-02", "G", 0.10),
            ("2024-01-31", "B", 0.25),
            ("2024-01-31", "C", 0.15),
            ("2024-01-31", "D", 0.10),
            ("2024-01-31", "E", 0.20),
            ("2024-01-31", "F", 0.15),
            ("2024-01-31", "G", 0.10),
            ("2024-02-29", "B", 0.25),
            ("2024-02-29", "C", 0.15),
            ("2024-02-29", "D", 0.00),
            ("2024-02-29", "E", 0.20),
            ("2024-02-29", "F", 0.15),
            ("2024-02-29", "G", 0.10),
            ("2024-03-29", "B", 0.30),
            ("2024-03-29", "C", 0.15),
            ("2024-03-29", "D", 0.00),
            ("2024-03-29", "E", 0.00),
            ("2024-03-29", "F", 0.15),
            ("2024-03-29", "G", 0.10),
            ("2024-04-30", "B", 0.30),
            ("2024-04-30", "C", 0.15),
            ("2024-04-30", "F", 0.15),
            ("2024-04-30", "G", 0.10),
        ),
    },
)
SCENARIO_BY_KEY = {spec["key"]: spec for spec in SCENARIOS}


# ---------------------------------------------------------------------------
# Snapshot construction
# ---------------------------------------------------------------------------


def _trading_dates() -> pd.DatetimeIndex:
    dates = pd.bdate_range(TIMELINE_START, TIMELINE_END)
    required = {pd.Timestamp(x) for x in (*SIGNAL_DATES, *ENTRY_DATES, TIMELINE_END)}
    missing = sorted(d for d in required if d not in set(dates))
    if missing:
        raise AssertionError(f"schedule dates missing from weekdays calendar: {missing}")
    return dates


def _price_series(symbol: str, dates: pd.DatetimeIndex) -> pd.Series:
    changes = [(pd.Timestamp(d), float(p)) for d, p in PRICE_CHANGES.get(symbol, ())]
    values: list[float] = []
    for day in dates:
        price = float(BASE_PRICE[symbol])
        for start, value in changes:
            if day >= start:
                price = value
        values.append(price)
    return pd.Series(values, index=pd.DatetimeIndex(dates), dtype="float64")


def _suspended_set(symbol: str) -> set[pd.Timestamp]:
    return {pd.Timestamp(d) for d in SUSPENDED_DATES.get(symbol, ())}


def _canonical(name: str, df: pd.DataFrame) -> pd.DataFrame:
    """Cast a frame to the canonical dtypes expected by validate_tables/ingest."""

    out = df.copy()
    for c in SCHEMAS[name]:
        if c not in out.columns:
            raise AssertionError(f"missing column {name}.{c}")
        if c in DATE_COLUMNS.get(name, ()):
            out[c] = pd.to_datetime(out[c]).astype("datetime64[ns]")
        elif c in TZ_COLUMNS.get(name, ()):
            out[c] = pd.to_datetime(out[c], utc=True).dt.tz_convert("Asia/Shanghai")
        elif c in BOOL_COLUMNS.get(name, ()):
            out[c] = out[c].astype(bool)
        elif c in INT_COLUMNS.get(name, ()):
            out[c] = pd.to_numeric(out[c], errors="raise").astype("int64")
        elif c in FLOAT_COLUMNS.get(name, ()):
            out[c] = pd.to_numeric(out[c], errors="coerce").astype("float64")
        else:
            out[c] = out[c].astype(object)
    return out.loc[:, SCHEMAS[name]].reset_index(drop=True)


def build_events01_tables() -> dict[str, pd.DataFrame]:
    """Return the complete canonical `events01` snapshot as eight DataFrames."""

    dates = _trading_dates()

    # ---- bars -------------------------------------------------------------
    bar_rows: list[dict[str, Any]] = []
    closes: dict[str, pd.Series] = {}
    for symbol in SYMBOLS:
        sym_dates = dates[dates <= pd.Timestamp(G_LAST_BAR)] if symbol == "G" else dates
        prices = _price_series(symbol, sym_dates)
        closes[symbol] = prices
        suspended = _suspended_set(symbol)
        for day, price in prices.items():
            is_suspended = day in suspended
            bar_rows.append(
                {
                    "date": day,
                    "symbol": symbol,
                    "open": float(price),
                    "close": float(price),
                    "adj_open": float(price),
                    "adj_close": float(price),
                    "turnover": 0.0 if is_suspended else 0.01,
                    "status": "suspended" if is_suspended else "normal",
                    "volume": 0 if is_suspended else 100_000,
                    "is_st": False,
                }
            )
    bars = _canonical("bars", pd.DataFrame(bar_rows))

    # ---- security rules ---------------------------------------------------
    rule_rows: list[dict[str, Any]] = []
    for symbol in SYMBOLS:
        prices = closes[symbol]
        prev = prices.shift(1)
        prev.iloc[0] = prices.iloc[0]
        suspended = _suspended_set(symbol)
        for day, close in prices.items():
            reference = float(prev.loc[day])
            adjustment = EX_DATE_REFERENCE.get((symbol, day.strftime("%Y-%m-%d")))
            if adjustment is not None:
                kind, amount = adjustment
                reference = reference - float(amount) if kind == "cash" else reference / float(amount)
            limit_up = float(round(reference * 1.10, 2))
            limit_down = float(round(reference * 0.90, 2))
            normal = day not in suspended
            rule_rows.append(
                {
                    "date": day,
                    "symbol": symbol,
                    "buy_min": LOT,
                    "buy_step": LOT,
                    "sell_step": LOT,
                    "limit_up": limit_up,
                    "limit_down": limit_down,
                    "has_limit": True,
                    "can_buy_open": bool(normal and float(close) < limit_up - 1e-9),
                    "can_sell_open": bool(normal and float(close) > limit_down + 1e-9),
                }
            )
    rules = _canonical("security_rules", pd.DataFrame(rule_rows))

    # ---- members ----------------------------------------------------------
    members = _canonical(
        "members",
        pd.DataFrame(
            [
                {"symbol": symbol, "in_date": in_date, "out_date": out_date}
                for symbol, in_date, out_date in MEMBER_ROWS
            ]
        ),
    )

    # ---- events -----------------------------------------------------------
    events = _canonical("events", pd.DataFrame(list(EVENT_ROWS)))

    # ---- benchmark --------------------------------------------------------
    benchmark = _canonical(
        "benchmark",
        pd.DataFrame(
            [
                {
                    "date": day,
                    "close": BENCHMARK_LEVEL,
                    "index_code": BENCHMARK_CODE,
                    "return_type": "price",
                }
                for day in dates
            ]
        ),
    )

    # ---- fundamentals (synthetic placeholders, not used by the scenarios) --
    fundamental_rows: list[dict[str, Any]] = []
    for i, symbol in enumerate(SYMBOLS):
        equity = 5_000_000_000.0 + i * 100_000_000.0
        liabilities = 4_000_000_000.0
        fundamental_rows.append(
            {
                "symbol": symbol,
                "report_end": "2023-12-31",
                "available_at": "2024-03-20T16:00:00+08:00",
                "version": 1,
                "net_profit_ytd": 900_000_000.0 + i * 10_000_000.0,
                "equity": equity,
                "revenue_ytd": 8_000_000_000.0,
                "assets": equity + liabilities,
                "liabilities": liabilities,
                "ocf_ytd": 1_100_000_000.0,
            }
        )
    fundamentals = _canonical("fundamentals", pd.DataFrame(fundamental_rows))

    # ---- exposures --------------------------------------------------------
    exposure_rows: list[dict[str, Any]] = []
    for row in bars.itertuples(index=False):
        exposure_rows.append(
            {
                "date": row.date,
                "symbol": row.symbol,
                "industry": INDUSTRY[str(row.symbol)],
                "market_cap": round(float(row.close) * TOTAL_SHARES[str(row.symbol)], 2),
            }
        )
    exposures = _canonical("exposures", pd.DataFrame(exposure_rows))

    calendar = _canonical("calendar", pd.DataFrame({"date": dates}))

    tables = {
        "calendar": calendar,
        "members": members,
        "bars": bars,
        "security_rules": rules,
        "events": events,
        "benchmark": benchmark,
        "fundamentals": fundamentals,
        "exposures": exposures,
    }
    return {name: tables[name] for name in TABLE_ORDER}


# ---------------------------------------------------------------------------
# Raw snapshot writing (manifest + data dictionary)
# ---------------------------------------------------------------------------


def _write_raw_csv(df: pd.DataFrame, path: Path) -> None:
    out = df.copy()
    for c in out.columns:
        if c == "available_at":
            out[c] = out[c].map(lambda x: None if pd.isna(x) else pd.Timestamp(x).isoformat())
        elif pd.api.types.is_datetime64_any_dtype(out[c]) and not isinstance(out[c].dtype, pd.DatetimeTZDtype):
            out[c] = out[c].dt.strftime("%Y-%m-%d")
    out.to_csv(path, index=False, encoding="utf-8", lineterminator="\n")


def _render_data_dictionary(tables: Mapping[str, pd.DataFrame]) -> str:
    """Deterministic (timestamp-free) data dictionary for events01."""

    dates = _trading_dates()
    lines: list[str] = []
    lines.append("# QuantLab abnormal-event synthetic snapshot — `events01`")
    lines.append("")
    lines.append(f"> **{DISCLAIMER}**")
    lines.append("")
    lines.append("## Snapshot overview")
    lines.append("")
    lines.append("| item | value |")
    lines.append("|---|---|")
    lines.append(f"| source / source_kind | `{SOURCE}` / `synthetic` |")
    lines.append(f"| snapshot | `{SNAPSHOT}` |")
    lines.append(f"| generator | `{GENERATOR}` (generator version {GENERATOR_VERSION}) |")
    lines.append("| randomness | none — every price, rule, event and membership interval is hand-authored and deterministic |")
    lines.append(f"| calendar | weekdays from {TIMELINE_START} to {TIMELINE_END} ({len(dates)} days); NOT a real A-share calendar |")
    lines.append("| symbols | " + ", ".join(f"`{s}`" for s in SYMBOLS) + " |")
    lines.append(f"| events | {len(tables['events'])} corporate-action rows |")
    lines.append(f"| bars / rules / exposures rows | {len(tables['bars'])} / {len(tables['security_rules'])} / {len(tables['exposures'])} |")
    lines.append("")
    lines.append("## Symbol roles")
    lines.append("")
    lines.append("| symbol | role in the scenarios |")
    lines.append("|---|---|")
    for symbol in SYMBOLS:
        lines.append(f"| `{symbol}` | {SYMBOL_ROLES[symbol]} |")
    lines.append("")
    lines.append("## Key calendar dates")
    lines.append("")
    lines.append("| kind | date(s) |")
    lines.append("|---|---|")
    lines.append(f"| signal dates | {', '.join(SIGNAL_DATES)} |")
    lines.append(f"| entry (execution) dates | {', '.join(ENTRY_DATES)} |")
    lines.append(f"| terminal open date | {TIMELINE_END} |")
    lines.append("| A suspension | 2024-02-01, 2024-02-02, 2024-02-05, 2024-02-06 (resumes 2024-02-07) |")
    lines.append("| C limit-up open | 2024-02-01 (open = limit_up = 11.00) |")
    lines.append("| D limit-down open | 2024-03-01 (open = limit_down = 9.00) |")
    lines.append("| E dividend | record 2024-03-29, ex 2024-04-01, pay 2024-04-03 |")
    lines.append("| F stock bonus | record 2024-04-30, ex 2024-05-01 |")
    lines.append("| G delisting | record 2024-04-30, effective 2024-05-01, pay 2024-05-06 |")
    lines.append("")
    lines.append("## Events table (authoritative rows)")
    lines.append("")
    lines.append("| event_id | symbol | type | record_date | effective_date | pay_date | cash_per_share | share_multiplier | settlement_price |")
    lines.append("|---|---|---|---|---|---|---|---|---|")
    for r in tables["events"].to_dict("records"):
        pay = "" if pd.isna(r["pay_date"]) else pd.Timestamp(r["pay_date"]).strftime("%Y-%m-%d")
        mult = "" if pd.isna(r["share_multiplier"]) else f"{float(r['share_multiplier']):g}"
        settle = "" if pd.isna(r["settlement_price"]) else f"{float(r['settlement_price']):.2f}"
        lines.append(
            f"| `{r['event_id']}` | `{r['symbol']}` | `{r['type']}` | "
            f"{pd.Timestamp(r['record_date']).strftime('%Y-%m-%d')} | "
            f"{pd.Timestamp(r['effective_date']).strftime('%Y-%m-%d')} | {pay} | "
            f"{float(r['cash_per_share']):.2f} | {mult} | {settle} |"
        )
    lines.append("")
    lines.append("## Conventions and self-consistency rules")
    lines.append("")
    lines.append("- **Dates** are timezone-naive `datetime64[ns]` day stamps in Asia/Shanghai; CSV dates are `YYYY-MM-DD`. Only `fundamentals.available_at` is timezone-aware.")
    lines.append("- **Calendar** is every weekday in the range, with no exchange holidays. The synthetic calendar intentionally includes dates such as 2024-05-01; this is a fixture, not a trading calendar.")
    lines.append("- **Raw prices**: `open == close` on every bar. Prices are constant per symbol except on event/limit dates: C 10.00 -> 11.00 on 2024-02-01; D 10.00 -> 9.00 on 2024-03-01; E 20.00 -> 19.00 on 2024-04-01 (1.00 dividend); F 30.00 -> 15.00 on 2024-05-01 (2-for-1). G has no bars from 2024-05-01.")
    lines.append("- **Adjusted prices**: in this fixture `adj_open == open` and `adj_close == close`. The engine is a raw-price account engine; the raw ex-date prices already embed the corporate-action price adjustment. `adj_*` is NOT a back-adjusted total-return series here and must not be used for multi-period return computations.")
    lines.append("- **Suspension**: A's suspended bars carry the last reliable price (10.00), zero volume and zero turnover, and `status='suspended'`; their rule rows carry `can_buy_open=False`, `can_sell_open=False`. The engine ignores suspended closes for marking (last reliable price is used and `stale_days` increments) and rejects orders on status='suspended' with reason `suspended`.")
    lines.append("- **Limits**: `has_limit=True` for every bar. Limits are built from the previous close, except on an ex-rights/ex-dividend date where they use the ex-rights reference price: E on 2024-04-01 uses (20.00 - 1.00) = 19.00 -> limit_up 20.90, limit_down 17.10; F on 2024-05-01 uses 30.00 / 2 = 15.00 -> limit_up 16.50, limit_down 13.50. `can_buy_open = normal and open < limit_up`; `can_sell_open = normal and open > limit_down`. Hence C on 2024-02-01 (open 11.00 == limit_up 11.00) is `can_buy_open=False` and D on 2024-03-01 (open 9.00 == limit_down 9.00) is `can_sell_open=False`.")
    lines.append("- **Membership**: intervals are left-closed, right-open (`in_date <= d < out_date`). A is a member through 2024-01-31 and leaves on 2024-02-01; B enters on 2024-02-01; G leaves on 2024-05-01 (delisting). Membership is descriptive here: the backtest engine does not enforce membership, strategy targets encode the index decisions.")
    lines.append("- **Corporate-action timing** used by the engine and ledger: at the record-date close the eligible quantity is locked; at the ex-date open share counts are adjusted / receivables are booked, *before* that day's open trades; at the pay-date open the receivable moves to cash. The event id is marked processed only after every applicable stage completes, so re-application is idempotent and never pays twice.")
    lines.append("- **G delisting**: no bar from 2024-05-01; at the effective-date open the event removes the holding and books receivable = held shares x 6.50 (in the D_delisting scenario: 11,200 x 6.50 = 72,800.00); the pay-date open (2024-05-06) converts it to cash. The event is attached to a bar on 2024-04-30 for the record date.")
    lines.append("- **Fundamentals/benchmark/exposures** are complete, positive and internally consistent enough to pass the shared validator, but are synthetic placeholders not consumed by any scenario; benchmark `EVTIDX` is a flat 1000.00 price index.")
    lines.append("")
    lines.append("## Table notes")
    lines.append("")
    for name in TABLE_ORDER:
        df = tables[name]
        lines.append(f"- `{name}.csv`: {len(df):,} rows; columns: {', '.join(SCHEMAS[name])}.")
    lines.append("")
    lines.append("## Known limitations (non-claims)")
    lines.append("")
    lines.append("- Not real data; not a real index; not a real trading calendar; constant prices and volumes except on the listed event/limit dates. No intraday path, no slippage, no taxes/stamp duty, no dividend tax, no subscription rights or odd-lot mechanics beyond board lots.")
    lines.append("- Only a 5 bps per-side fee is modelled; fees are rounded only by floating-point arithmetic, exactly as the broker computes them.")
    lines.append("- Limit-hit behaviour is represented by explicit `can_buy_open`/`can_sell_open` flags; in reality limit orders can queue and fill intraday, which this daily open-price engine does not model.")
    lines.append("- A suspended holding is marked at its last reliable price (never to zero); the synthetic price is unchanged, so no revaluation gap is asserted.")
    lines.append("- The engine treats the target list as the whole portfolio and does not read `members`; index membership changes are applied by target changes in the scenarios.")
    lines.append("")
    return "\n".join(lines)


def generate_events01(root: Path | str | None = None, *, snapshot: str = SNAPSHOT) -> Path:
    """Write the raw `events01` snapshot and return its raw directory.

    The tables are validated before any file is written; blocking validation
    errors raise `DataValidationError` and leave no partial snapshot behind.
    """

    root_path = Path(root).resolve() if root is not None else PROJECT_ROOT
    token = str(snapshot).strip()
    if not token or token in {".", ".."} or ".." in token or any(c in token for c in '\\/:*?"<>|'):
        raise ValueError(f"invalid snapshot name: {snapshot!r}")
    tables = build_events01_tables()
    quality = validate_tables(tables)
    if not quality["ok"]:
        head = "; ".join(
            f"{e['table']}.{e['check']}: {e['message']}" for e in quality["errors"][:5]
        )
        raise DataValidationError(f"events01 snapshot failed its own validation: {head}")
    out_dir = root_path / "data" / "raw" / SOURCE / token
    out_dir.mkdir(parents=True, exist_ok=True)

    files: dict[str, dict[str, Any]] = {}
    for name in TABLE_ORDER:
        path = out_dir / f"{name}.csv"
        _write_raw_csv(tables[name], path)
        files[f"{name}.csv"] = {
            "sha256": sha256_file(path),
            "bytes": int(path.stat().st_size),
            "rows": int(len(tables[name])),
            "columns": list(SCHEMAS[name]),
        }
    dictionary = _render_data_dictionary(tables)
    dict_path = out_dir / "_data_dictionary.md"
    dict_path.write_text(dictionary, encoding="utf-8", newline="\n")
    files[dict_path.name] = {
        "sha256": sha256_file(dict_path),
        "bytes": int(dict_path.stat().st_size),
    }

    manifest: dict[str, Any] = {
        "schema_version": 1,
        "kind": "raw",
        "source": SOURCE,
        "source_kind": "synthetic",
        "is_synthetic": True,
        "disclaimer": DISCLAIMER,
        "snapshot": token,
        "seed": None,
        "generator": GENERATOR,
        "generator_version": GENERATOR_VERSION,
        "generated_at": utc_now_iso(),
        "config_dates": {"warmup_start": TIMELINE_START, "data_end": TIMELINE_END},
        "calendar": {
            "first_trading_day": str(_trading_dates()[0].date()),
            "last_trading_day": str(_trading_dates()[-1].date()),
            "n_trading_days": int(len(_trading_dates())),
            "rule": "all weekdays in [2024-01-02, 2024-05-31]; NOT a real exchange calendar",
        },
        "counts": {name: int(len(tables[name])) for name in TABLE_ORDER},
        "symbols": list(SYMBOLS),
        "symbol_roles": dict(SYMBOL_ROLES),
        "key_dates": {
            "signal_dates": list(SIGNAL_DATES),
            "entry_dates": list(ENTRY_DATES),
            "terminal_open_date": TIMELINE_END,
        },
        "events": [
            {
                "event_id": str(r["event_id"]),
                "symbol": str(r["symbol"]),
                "type": str(r["type"]),
                "record_date": pd.Timestamp(r["record_date"]).strftime("%Y-%m-%d"),
                "effective_date": pd.Timestamp(r["effective_date"]).strftime("%Y-%m-%d"),
                "pay_date": None if pd.isna(r["pay_date"]) else pd.Timestamp(r["pay_date"]).strftime("%Y-%m-%d"),
                "cash_per_share": None if pd.isna(r["cash_per_share"]) else float(r["cash_per_share"]),
                "share_multiplier": None if pd.isna(r["share_multiplier"]) else float(r["share_multiplier"]),
                "settlement_price": None if pd.isna(r["settlement_price"]) else float(r["settlement_price"]),
            }
            for r in tables["events"].to_dict("records")
        ],
        "validation": {
            "ok": bool(quality["ok"]),
            "error_count": int(quality.get("error_count", 0)),
            "warning_count": int(quality.get("warning_count", 0)),
            "checks_passed": int(quality.get("n_checks_passed", 0)),
            "checks_total": int(quality.get("n_checks", 0)),
        },
        "files": files,
        "data_dictionary": "_data_dictionary.md",
        "notes": [
            DISCLAIMER,
            "Hand-authored deterministic fixture: no RNG; prices are constant except on event/limit dates.",
            "events table is authoritative: E cash dividend, F 2-for-1 stock bonus, G delisting at 6.50.",
            "adj_open == open and adj_close == close; not a back-adjusted total-return series.",
        ],
    }
    write_json(out_dir / "_manifest.json", manifest)
    return out_dir


# ---------------------------------------------------------------------------
# Scenario execution
# ---------------------------------------------------------------------------


def make_schedule(periods: int) -> pd.DataFrame:
    """Return the deterministic schedule for the first `periods` holding periods."""

    n = int(periods)
    if not 1 <= n <= len(SIGNAL_DATES):
        raise ValueError(f"periods must be between 1 and {len(SIGNAL_DATES)}, got {periods!r}")
    terminal = ENTRY_DATES[n] if n < len(ENTRY_DATES) else TIMELINE_END
    rows: list[dict[str, Any]] = []
    for i in range(n):
        last = i == n - 1
        rows.append(
            {
                "signal_date": pd.Timestamp(SIGNAL_DATES[i]),
                "entry_date": pd.Timestamp(ENTRY_DATES[i]),
                "next_signal_date": pd.Timestamp(
                    SIGNAL_DATES[i + 1] if i + 1 < len(SIGNAL_DATES) else TIMELINE_END
                ),
                "next_entry_date": pd.Timestamp(terminal if last else ENTRY_DATES[i + 1]),
            }
        )
    return pd.DataFrame(rows)


def _targets_frame(spec: Mapping[str, Any]) -> pd.DataFrame:
    rows = [
        {
            "signal_date": pd.Timestamp(signal_date),
            "symbol": str(symbol),
            "target_weight": float(weight),
        }
        for signal_date, symbol, weight in spec["targets"]
    ]
    return pd.DataFrame(rows, columns=["signal_date", "symbol", "target_weight"])


def events01_market(tables: Mapping[str, pd.DataFrame] | None = None) -> dict[str, pd.DataFrame]:
    """Return the market mapping accepted by `engine.run_strategy`."""

    data = build_events01_tables() if tables is None else tables
    return {
        "bars": data["bars"],
        "security_rules": data["security_rules"],
        "events": data["events"],
        "calendar": data["calendar"],
    }


def run_scenarios(tables: Mapping[str, pd.DataFrame] | None = None) -> dict[str, dict[str, Any]]:
    """Run all six scenario strategies on the events01 market."""

    market = events01_market(tables)
    outputs: dict[str, dict[str, Any]] = {}
    for spec in SCENARIOS:
        outputs[spec["key"]] = run_strategy(
            make_schedule(int(spec["periods"])),
            _targets_frame(spec),
            market,
            {"initial_cash": float(spec["initial_cash"]), "cost_bps_each_side": COST_BPS},
            strategy_id=str(spec["strategy_id"]),
        )
    return outputs


# ---------------------------------------------------------------------------
# Reconciliation and hand-check tables
# ---------------------------------------------------------------------------


def _qty_text(value: float) -> str:
    if abs(float(value) - round(float(value))) < 1e-8:
        return str(int(round(float(value))))
    return f"{float(value):.4f}"


def _positions_on(out: Mapping[str, Any], date: str) -> str:
    pos = out["positions"]
    if pos.empty:
        return ""
    sub = pos.loc[pos["date"] == pd.Timestamp(date)]
    if sub.empty:
        return ""
    return "; ".join(
        f"{r.symbol}:{_qty_text(r.qty)}"
        for r in sub.sort_values("symbol").itertuples(index=False)
    )


def _max_identity_error(frame: pd.DataFrame) -> float:
    if frame.empty:
        return 0.0
    err = (
        frame["cash"].astype(float)
        + frame["receivable"].astype(float)
        + frame["stock_value"].astype(float)
        - frame["equity"].astype(float)
    ).abs()
    return float(err.max())


def _reject_reasons(out: Mapping[str, Any]) -> str:
    rejects = out["rejects"]
    if rejects.empty:
        return ""
    ordered = rejects.sort_values(["date", "order_id"], kind="mergesort")
    return ";".join(dict.fromkeys(str(x) for x in ordered["reason"]))


def _summary_and_reconciliations(
    outputs: Mapping[str, Mapping[str, Any]],
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    summary_rows: list[dict[str, Any]] = []
    period_rows: list[dict[str, Any]] = []
    account_rows: list[dict[str, Any]] = []
    for spec in SCENARIOS:
        key = spec["key"]
        out = outputs[key]
        initial = float(spec["initial_cash"])
        trades = out["trades"]
        orders = out["orders"]
        rejects = out["rejects"]
        cashflows = out["cashflows"]
        nav = out["nav_daily"]
        monthly = out["monthly_returns"]
        terminal = out["terminal_open"].iloc[0]
        open_marks = out["open_equity_marks"]

        fees_trades = float(trades["fee"].sum()) if not trades.empty else 0.0
        fees_nav = float(nav["fees"].sum()) if not nav.empty else 0.0
        fees_cashflow = float(cashflows["fee"].sum()) if not cashflows.empty else 0.0
        cashflow_sum = float(cashflows["amount"].sum()) if not cashflows.empty else 0.0
        terminal_cash = float(terminal["cash"])
        terminal_equity = float(terminal["equity"])
        terminal_nav = float(terminal["nav"])
        compounded = float(np.prod(1.0 + monthly["return"].to_numpy(dtype=float)))
        max_nav_error = _max_identity_error(nav)
        max_open_error = _max_identity_error(open_marks)
        cash_ok = abs(cashflow_sum - terminal_cash) <= 1e-6
        fees_ok = (
            abs(fees_trades - fees_nav) <= 1e-6
            and abs(fees_trades - fees_cashflow) <= 1e-6
        )
        nav_ok = abs(compounded - terminal_nav) <= 1e-9 and abs(
            terminal_nav - terminal_equity / initial
        ) <= 1e-12
        identity_ok = max_nav_error <= 1e-6 and max_open_error <= 1e-6
        all_ok = bool(cash_ok and fees_ok and nav_ok and identity_ok)

        status_counts = orders["status"].value_counts().to_dict() if not orders.empty else {}
        summary_rows.append(
            {
                "scenario": key,
                "strategy_id": spec["strategy_id"],
                "description": spec["description"],
                "periods": int(len(monthly)),
                "initial_cash": initial,
                "terminal_equity": terminal_equity,
                "terminal_nav": terminal_nav,
                "total_return": terminal_equity / initial - 1.0,
                "total_fees": fees_trades,
                "turnover": float(nav["turnover"].sum()) if not nav.empty else 0.0,
                "n_orders": int(len(orders)),
                "n_filled_orders": int(status_counts.get("filled", 0)),
                "n_partial_orders": int(status_counts.get("partial", 0)),
                "n_rejected_orders": int(status_counts.get("rejected", 0)),
                "n_fills": int(len(trades)),
                "n_reject_rows": int(len(rejects)),
                "reject_reasons": _reject_reasons(out),
                "final_positions": _positions_on(out, str(pd.Timestamp(nav["date"].max()).date())),
                "max_identity_error": max(max_nav_error, max_open_error),
                "all_checks_pass": all_ok,
            }
        )

        prior_end = initial
        for i, row in monthly.reset_index(drop=True).iterrows():
            start_equity = float(row["start_equity"])
            end_equity = float(row["end_equity"])
            chain_ok = abs(start_equity - prior_end) <= 1e-6
            period_rows.append(
                {
                    "scenario": key,
                    "strategy_id": spec["strategy_id"],
                    "period": int(i + 1),
                    "signal_date": pd.Timestamp(row["signal_date"]),
                    "start_date": pd.Timestamp(row["start_date"]),
                    "end_date": pd.Timestamp(row["end_date"]),
                    "start_equity": start_equity,
                    "end_equity": end_equity,
                    "net_return": float(row["return"]),
                    "gross_return": float(row["gross_return"]),
                    "fees": float(row["fees"]),
                    "fee_drag": float(row["fee_drag"]),
                    "turnover": float(row["turnover"]),
                    "n_trades": int(row["n_trades"]),
                    "start_nav": float(row["start_nav"]),
                    "end_nav": float(row["end_nav"]),
                    "prior_end_equity": prior_end,
                    "chain_ok": bool(chain_ok),
                }
            )
            prior_end = end_equity

        account_rows.append(
            {
                "scenario": key,
                "strategy_id": spec["strategy_id"],
                "initial_cash": initial,
                "terminal_equity": terminal_equity,
                "terminal_nav": terminal_nav,
                "total_return": terminal_equity / initial - 1.0,
                "compounded_return": compounded - 1.0,
                "terminal_cash": terminal_cash,
                "terminal_receivable": float(terminal["receivable"]),
                "terminal_stock_value": float(terminal["stock_value"]),
                "cashflow_amount_sum": cashflow_sum,
                "cashflow_fee_sum": fees_cashflow,
                "trades_fee_sum": fees_trades,
                "nav_fee_sum": fees_nav,
                "max_nav_identity_error": max_nav_error,
                "max_open_identity_error": max_open_error,
                "n_periods": int(len(monthly)),
                "n_orders": int(len(orders)),
                "n_trades": int(len(trades)),
                "n_reject_rows": int(len(rejects)),
                "cashflow_reconcile": bool(cash_ok),
                "fee_reconcile": bool(fees_ok),
                "nav_reconcile": bool(nav_ok),
                "identity_reconcile": bool(identity_ok),
                "all_checks_pass": all_ok,
            }
        )

    return (
        pd.DataFrame(summary_rows),
        pd.DataFrame(period_rows),
        pd.DataFrame(account_rows),
    )


def _hand_checks(outputs: Mapping[str, Mapping[str, Any]]) -> pd.DataFrame:
    """Compare independently hand-derived literals with engine output.

    These expected values come from closed-form calculations written out in
    `README.md` and in `tests/test_event_scenarios.py`; they are never read
    back from the engine.
    """

    def nav_value(out: Mapping[str, Any], date: str, field: str) -> float:
        frame = out["nav_daily"]
        sel = frame.loc[frame["date"] == pd.Timestamp(date)]
        if sel.empty:
            raise KeyError(f"no nav_daily row for {date}")
        return float(sel.iloc[0][field])

    def pos_value(out: Mapping[str, Any], date: str, symbol: str, field: str = "qty") -> float:
        frame = out["positions"]
        sel = frame.loc[(frame["date"] == pd.Timestamp(date)) & (frame["symbol"] == symbol)]
        if sel.empty:
            return 0.0
        return float(sel.iloc[0][field])

    def terminal(out: Mapping[str, Any], field: str) -> float:
        return float(out["terminal_open"].iloc[0][field])

    def trade_fees(out: Mapping[str, Any]) -> float:
        return float(out["trades"]["fee"].sum()) if not out["trades"].empty else 0.0

    def cf_sum(out: Mapping[str, Any], ctype: str, field: str) -> float:
        cf = out["cashflows"]
        sel = cf.loc[cf["cashflow_type"] == ctype]
        return float(sel[field].sum()) if not sel.empty else 0.0

    def cf_count(out: Mapping[str, Any], ctype: str) -> float:
        cf = out["cashflows"]
        return float((cf["cashflow_type"] == ctype).sum())

    def max_identity(out: Mapping[str, Any]) -> float:
        return max(
            _max_identity_error(out["nav_daily"]),
            _max_identity_error(out["open_equity_marks"]),
        )

    checks: list[tuple[str, str, Any, float, Any]] = [
        # --- A: suspended sell, cash-constrained B buy, resume, next period ---
        ("A_suspended_sell", "terminal_equity", 99_856.00, 1e-6, lambda o: terminal(o, "equity")),
        ("A_suspended_sell", "feb1_cash", 950.50, 1e-6, lambda o: nav_value(o, "2024-02-01", "cash")),
        ("A_suspended_sell", "feb1_equity", 99_950.50, 1e-6, lambda o: nav_value(o, "2024-02-01", "equity")),
        ("A_suspended_sell", "feb1_qty_A", 9_500.0, 1e-9, lambda o: pos_value(o, "2024-02-01", "A")),
        ("A_suspended_sell", "feb1_qty_B", 200.0, 1e-9, lambda o: pos_value(o, "2024-02-01", "B")),
        ("A_suspended_sell", "feb6_stale_days_A", 4.0, 1e-9, lambda o: pos_value(o, "2024-02-06", "A", "stale_days")),
        ("A_suspended_sell", "feb7_stale_days_A", 0.0, 1e-9, lambda o: pos_value(o, "2024-02-07", "A", "stale_days")),
        ("A_suspended_sell", "mar1_qty_B", 4_900.0, 1e-9, lambda o: pos_value(o, "2024-03-01", "B")),
        ("A_suspended_sell", "mar1_cash", 1_856.00, 1e-6, lambda o: nav_value(o, "2024-03-01", "cash")),
        ("A_suspended_sell", "total_fees", 144.00, 1e-6, trade_fees),
        ("A_suspended_sell", "reject_rows", 2.0, 0, lambda o: float(len(o["rejects"]))),
        ("A_suspended_sell", "reject_reasons", "suspended;insufficient_cash", 0, _reject_reasons),
        # --- B: limit-up buy block, limit-down sell block, recovery ---
        ("B_limit_blocks", "terminal_equity", 51_758.95, 1e-6, lambda o: terminal(o, "equity")),
        ("B_limit_blocks", "feb1_equity", 52_169.00, 1e-6, lambda o: nav_value(o, "2024-02-01", "equity")),
        ("B_limit_blocks", "feb1_qty_C", 2_200.0, 1e-9, lambda o: pos_value(o, "2024-02-01", "C")),
        ("B_limit_blocks", "feb1_cash", 23_969.00, 1e-6, lambda o: nav_value(o, "2024-02-01", "cash")),
        ("B_limit_blocks", "mar1_qty_D", 400.0, 1e-9, lambda o: pos_value(o, "2024-03-01", "D")),
        ("B_limit_blocks", "mar1_cash", 7_460.75, 1e-6, lambda o: nav_value(o, "2024-03-01", "cash")),
        ("B_limit_blocks", "apr1_qty_D", 0.0, 1e-9, lambda o: pos_value(o, "2024-04-01", "D")),
        ("B_limit_blocks", "total_fees", 41.05, 1e-6, trade_fees),
        ("B_limit_blocks", "reject_rows", 2.0, 0, lambda o: float(len(o["rejects"]))),
        ("B_limit_blocks", "reject_reasons", "cannot_buy_open;cannot_sell_open", 0, _reject_reasons),
        # --- C: dividend lifecycle ---
        ("C_dividend", "terminal_equity", 99_955.00, 1e-6, lambda o: terminal(o, "equity")),
        ("C_dividend", "mar29_receivable", 0.00, 1e-6, lambda o: nav_value(o, "2024-03-29", "receivable")),
        ("C_dividend", "apr1_receivable", 4_500.00, 1e-6, lambda o: nav_value(o, "2024-04-01", "receivable")),
        ("C_dividend", "apr1_equity", 99_955.00, 1e-6, lambda o: nav_value(o, "2024-04-01", "equity")),
        ("C_dividend", "apr2_receivable", 4_500.00, 1e-6, lambda o: nav_value(o, "2024-04-02", "receivable")),
        ("C_dividend", "apr3_cash", 14_455.00, 1e-6, lambda o: nav_value(o, "2024-04-03", "cash")),
        ("C_dividend", "apr3_receivable", 0.00, 1e-6, lambda o: nav_value(o, "2024-04-03", "receivable")),
        ("C_dividend", "apr3_equity", 99_955.00, 1e-6, lambda o: nav_value(o, "2024-04-03", "equity")),
        ("C_dividend", "dividend_receivable_rows", 1.0, 0, lambda o: cf_count(o, "dividend_receivable")),
        ("C_dividend", "dividend_payment_rows", 1.0, 0, lambda o: cf_count(o, "dividend_payment")),
        ("C_dividend", "dividend_payment_amount", 4_500.00, 1e-6, lambda o: cf_sum(o, "dividend_payment", "amount")),
        ("C_dividend", "total_fees", 45.00, 1e-6, trade_fees),
        # --- D1: stock bonus ---
        ("D_split", "terminal_equity", 99_955.00, 1e-6, lambda o: terminal(o, "equity")),
        ("D_split", "apr30_qty_F", 3_000.0, 1e-9, lambda o: pos_value(o, "2024-04-30", "F")),
        ("D_split", "may1_qty_F", 6_000.0, 1e-9, lambda o: pos_value(o, "2024-05-01", "F")),
        ("D_split", "may1_mark_F", 15.00, 1e-6, lambda o: pos_value(o, "2024-05-01", "F", "mark_price")),
        ("D_split", "may1_equity", 99_955.00, 1e-6, lambda o: nav_value(o, "2024-05-01", "equity")),
        ("D_split", "may1_cash", 9_955.00, 1e-6, lambda o: nav_value(o, "2024-05-01", "cash")),
        ("D_split", "share_adjustment_shares_delta", 3_000.00, 1e-6, lambda o: cf_sum(o, "share_adjustment", "shares_delta")),
        ("D_split", "total_fees", 45.00, 1e-6, trade_fees),
        # --- D2: delisting ---
        ("D_delisting", "terminal_equity", 83_155.20, 1e-6, lambda o: terminal(o, "equity")),
        ("D_delisting", "apr30_equity", 99_955.20, 1e-6, lambda o: nav_value(o, "2024-04-30", "equity")),
        ("D_delisting", "may1_receivable", 72_800.00, 1e-6, lambda o: nav_value(o, "2024-05-01", "receivable")),
        ("D_delisting", "may1_equity", 83_155.20, 1e-6, lambda o: nav_value(o, "2024-05-01", "equity")),
        ("D_delisting", "may6_cash", 83_155.20, 1e-6, lambda o: nav_value(o, "2024-05-06", "cash")),
        ("D_delisting", "may6_receivable", 0.00, 1e-6, lambda o: nav_value(o, "2024-05-06", "receivable")),
        ("D_delisting", "may6_equity", 83_155.20, 1e-6, lambda o: nav_value(o, "2024-05-06", "equity")),
        ("D_delisting", "delisting_settlement_amount", 72_800.00, 1e-6, lambda o: cf_sum(o, "delisting_settlement", "amount")),
        ("D_delisting", "total_fees", 44.80, 1e-6, trade_fees),
        # --- E: five-period continuous account ---
        ("E_continuous", "terminal_equity", 97_195.95, 1e-6, lambda o: terminal(o, "equity")),
        ("E_continuous", "terminal_cash", 42_895.95, 1e-6, lambda o: terminal(o, "cash")),
        ("E_continuous", "feb1_cash", 1_334.70, 1e-6, lambda o: nav_value(o, "2024-02-01", "cash")),
        ("E_continuous", "feb29_qty_A", 3_000.0, 1e-9, lambda o: pos_value(o, "2024-02-29", "A")),
        ("E_continuous", "feb29_qty_B", 1_000.0, 1e-9, lambda o: pos_value(o, "2024-02-29", "B")),
        ("E_continuous", "feb29_qty_C", 0.0, 1e-9, lambda o: pos_value(o, "2024-02-29", "C")),
        ("E_continuous", "mar1_cash", 13_010.55, 1e-6, lambda o: nav_value(o, "2024-03-01", "cash")),
        ("E_continuous", "mar1_qty_D", 900.0, 1e-9, lambda o: pos_value(o, "2024-03-01", "D")),
        ("E_continuous", "apr1_cash", 34_195.95, 1e-6, lambda o: nav_value(o, "2024-04-01", "cash")),
        ("E_continuous", "apr1_receivable", 900.00, 1e-6, lambda o: nav_value(o, "2024-04-01", "receivable")),
        ("E_continuous", "apr3_cash", 35_095.95, 1e-6, lambda o: nav_value(o, "2024-04-03", "cash")),
        ("E_continuous", "apr30_equity", 98_995.95, 1e-6, lambda o: nav_value(o, "2024-04-30", "equity")),
        ("E_continuous", "may1_qty_F", 800.0, 1e-9, lambda o: pos_value(o, "2024-05-01", "F")),
        ("E_continuous", "may1_cash", 35_095.95, 1e-6, lambda o: nav_value(o, "2024-05-01", "cash")),
        ("E_continuous", "may1_receivable", 7_800.00, 1e-6, lambda o: nav_value(o, "2024-05-01", "receivable")),
        ("E_continuous", "may1_equity", 97_195.95, 1e-6, lambda o: nav_value(o, "2024-05-01", "equity")),
        ("E_continuous", "may6_cash", 42_895.95, 1e-6, lambda o: nav_value(o, "2024-05-06", "cash")),
        ("E_continuous", "total_fees", 104.05, 1e-6, trade_fees),
        ("E_continuous", "reject_rows", 4.0, 0, lambda o: float(len(o["rejects"]))),
        ("E_continuous", "total_orders", 18.0, 0, lambda o: float(len(o["orders"]))),
        ("E_continuous", "total_trades", 15.0, 0, lambda o: float(len(o["trades"]))),
        ("E_continuous", "max_identity_error", 0.0, 1e-8, max_identity),
    ]

    rows: list[dict[str, Any]] = []
    for scenario, metric, expected, tolerance, getter in checks:
        out = outputs[scenario]
        actual = getter(out)
        if isinstance(expected, str):
            passed = str(actual) == expected
            difference: Any = ""
            tol_text: Any = 0
        else:
            difference = float(actual) - float(expected)
            passed = abs(difference) <= float(tolerance)
            tol_text = float(tolerance)
        rows.append(
            {
                "scenario": scenario,
                "metric": metric,
                "expected": expected,
                "actual": actual,
                "difference": difference,
                "tolerance": tol_text,
                "passed": bool(passed),
            }
        )
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# Evidence writing
# ---------------------------------------------------------------------------


def _write_csv(df: pd.DataFrame, path: Path) -> None:
    out = df.copy()
    for c in out.columns:
        if pd.api.types.is_datetime64_any_dtype(out[c]) and not isinstance(out[c].dtype, pd.DatetimeTZDtype):
            out[c] = out[c].dt.strftime("%Y-%m-%d")
    out.to_csv(path, index=False, encoding="utf-8", lineterminator="\n")


def _tag(key: str, df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    out.insert(0, "scenario", key)
    return out


def _concat_outputs(
    outputs: Mapping[str, Mapping[str, Any]], table: str
) -> pd.DataFrame:
    frames: list[pd.DataFrame] = []
    for spec in SCENARIOS:
        frame = outputs[spec["key"]][table]
        if frame is None or frame.empty:
            continue
        frames.append(_tag(spec["key"], frame))
    if not frames:
        return pd.DataFrame(columns=["scenario"])
    return pd.concat(frames, ignore_index=True, sort=False)


def _hand_period_rows(out: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Period table with narrative notes for the README."""

    notes = {
        1: "建仓 A/D/E/F/G，费用 47.30",
        2: "A 停牌卖出被拒；C 涨停买入被拒；B 仅成交 1,000；W_end 含 3/1 开盘 D 跌停 -900",
        3: "A 复牌卖出；D 跌停卖出被拒；B/C 加仓；E 除息净影响 0",
        4: "D/E 卖出（E 除息日卖出仍收息）；B 加仓；4/3 收息；W_end 含 5/1 开盘 G 退市 -1,800（F 拆股不影响权益）",
        5: "4/30 无订单；5/6 G 到账；权益不变",
    }
    rows: list[dict[str, Any]] = []
    monthly = out["monthly_returns"]
    for i, r in monthly.reset_index(drop=True).iterrows():
        rows.append(
            {
                "period": int(i + 1),
                "signal_date": pd.Timestamp(r["signal_date"]).strftime("%Y-%m-%d"),
                "start_equity": float(r["start_equity"]),
                "end_equity": float(r["end_equity"]),
                "net_return": float(r["return"]),
                "fees": float(r["fees"]),
                "note": notes.get(int(i + 1), ""),
            }
        )
    return rows


def _render_readme(
    outputs: Mapping[str, Mapping[str, Any]],
    summary: pd.DataFrame,
    account: pd.DataFrame,
    hand: pd.DataFrame,
    raw_dir: Path,
    processed_dir: Path | None,
) -> str:
    lines: list[str] = []
    lines.append("# events01 — 异常事件快照与连续账户对账证据（合成工程验证）")
    lines.append("")
    lines.append(f"> **{DISCLAIMER}**")
    lines.append("")
    lines.append("本目录由 `quantlab.data.event_fixture.run_event_scenarios()` 生成，用于验证量化回测引擎在停牌、涨跌停、现金分红、送转、退市与多期连续账户下的行为。所有数值均为合成数据上的工程核对，**不构成任何真实业绩或投资建议**。")
    lines.append("")
    lines.append("## 复现")
    lines.append("")
    lines.append("```powershell")
    lines.append(".\\.venv\\Scripts\\python.exe -m quantlab.data.event_fixture")
    lines.append(".\\.venv\\Scripts\\python.exe -m pytest -q tests/test_event_scenarios.py")
    lines.append("```")
    lines.append("")
    lines.append(f"- 原始快照：`{raw_dir.as_posix()}`（8 张 CSV + `_data_dictionary.md` + `_manifest.json`）")
    if processed_dir is not None:
        lines.append(f"- 处理结果：`{processed_dir.as_posix()}`（Parquet + `quality.json` + `manifest.json`）")
    lines.append("- 所有场景账户统一使用 5 bps 单边费用、100 股整手、无滑点、无税费/印花税。")
    lines.append("- 说明：`ingest_snapshot` 按现有实现会把 `data/database/research.duckdb` 的同名视图重指向 `events01`。本次交付生成证据后已将共享视图恢复为 `sim42`，以免影响其他实验；重新运行本脚本会再次指向 `events01`（events01 的 processed Parquet/manifest 始终保留）。")
    lines.append("")
    lines.append("## 场景与结果总览")
    lines.append("")
    lines.append("| 场景 | 策略 | 期数 | 初始资金 | 期末权益 | 总费用 | 订单/成交/拒单行 | 拒单原因 | 对账 |")
    lines.append("|---|---|---:|---:|---:|---:|---|---|---|")
    for r in summary.itertuples(index=False):
        lines.append(
            f"| {r.scenario} | {r.strategy_id} | {int(r.periods)} | {r.initial_cash:,.2f} | "
            f"{r.terminal_equity:,.2f} | {r.total_fees:,.2f} | "
            f"{int(r.n_orders)}/{int(r.n_fills)}/{int(r.n_reject_rows)} | {r.reject_reasons or '—'} | "
            f"{'PASS' if r.all_checks_pass else 'FAIL'} |"
        )
    lines.append("")
    lines.append("逐期对账见 `reconciliation.csv`（每期期初=上期期末、费用、gross/net、净值链），账户级对账见 `account_reconciliation.csv`（现金流合计=期末现金、费用三处一致、月度收益连乘=期末净值、每日 `cash+receivable+stock=equity`）。")
    lines.append("")
    lines.append("## 逐场景手算与实跑核对")
    lines.append("")
    lines.append("### A. 调出+停牌：卖不出不能当现金（`A_suspended_sell`，3 期）")
    lines.append("")
    lines.append("- 1/2 信号 A=95%；1/3 开盘 10.00 买 9,500 股：notional 95,000.00，费 47.50，现金 4,952.50，权益 99,952.50。")
    lines.append("- 1/31 信号目标 B=100%（A 调出指数）。NAV 99,952.50，B 收盘 20.00 → 目标 4,900 股（`floor(99,952.50/20)` 取整手）。")
    lines.append("- 2/1 开盘：A 停牌（2/1、2/2、2/5、2/6），卖 9,500 被拒 `suspended`；B 目标 4,900 股但只有现金 4,952.50 可用：`floor(4,952.50/(20x1.0005)) -> 247 股 -> 200 股`，成交 200 股（notional 4,000.00，费 2.00，现金 950.50），余 4,700 股拒单 `insufficient_cash`。A 的 95,000 市值**未**计入可买现金。")
    lines.append("- 2/1 收盘：A 9,500x10.00=95,000.00；B 200x20.00=4,000.00；现金 950.50；权益 99,950.50；A 停牌第 1 天 `stale_days=1`（2/6 为 4，2/7 复牌归 0）。")
    lines.append("- 2/29 信号从真实持仓继续：A 仍 9,500、B 仅 200；目标 B 4,900 → 买 4,700；A 卖 9,500。3/1 开盘（A 已复牌 10.00）：卖 A 得 95,000.00-47.50；买 B 4,700 股花 94,000.00+47.00；期末现金 1,856.00、B 4,900 股、权益 99,856.00。")
    lines.append("- 费用合计 47.50+2.00+47.50+47.00=144.00；100,000-144.00=99,856.00，与期末权益一致；现金流合计=期末现金 1,856.00。")
    lines.append("")
    lines.append("### B. 开盘涨停不能买 / 开盘跌停不能卖（`B_limit_blocks`，4 期）")
    lines.append("")
    lines.append("- 1/3 建仓 C 2,200 股、D 2,200 股（各 22,000.00，费各 11.00），现金 5,978.00，权益 49,978.00。")
    lines.append("- 2/1：C 开盘 11.00=涨停价 11.00（`can_buy_open=False`），目标买 1,700 股被拒 `cannot_buy_open`；D 正常，卖 1,800 股@10.00（费 9.00），现金 23,969.00。收盘 C 2,200x11.00、D 400x10.00、权益 52,169.00。")
    lines.append("- 3/1：D 开盘 9.00=跌停价 9.00（`can_sell_open=False`），卖 400 股被拒 `cannot_sell_open`；C 已恢复可买，买 1,500 股@11.00（16,500.00+8.25），现金 7,460.75；C 3,700 股，D 仍 400 股，权益 51,760.75。")
    lines.append("- 4/1：D 恢复，卖 400 股@9.00（3,600.00-1.80），现金 11,058.95；期末权益 51,758.95。费用合计 22.00+9.00+8.25+1.80=41.05；价格与费用核对：50,000-41.05-400(D 亏损)+2,200(C 升值)=51,758.95。")
    lines.append("- 期界归属：2/1 开盘 C 由 10.00→11.00 的 +2,200.00 计入第 1 期（1/3→2/1）的期末 W_end（第 1 期期末 52,178.00），因此第 2 期期初=52,178.00；第 2 期期末 51,769.00 含 3/1 开盘 D 由 10.00→9.00 的 -400.00（第 2 期净收益 -0.7839%，费用仅 9.00）；第 3 期期末 51,760.75；第 4 期期末 51,758.95。")
    lines.append("")
    lines.append("### C. 现金分红：登记日锁定、除息日价格调整、到账日转换（`C_dividend`，5 期）")
    lines.append("")
    lines.append("- 1/3 买 E 4,500 股@20.00：notional 90,000.00，费 45.00，现金 9,955.00，权益 99,955.00。")
    lines.append("- 3/29 收盘登记：锁定 4,500 股（`event_record`，eligible_qty=4500）；收盘权益仍 99,955.00。")
    lines.append("- 4/1 除息：E 价格 20.00→19.00，应收款 +4,500.00；现金 9,955.00、股票 4,500x19.00=85,500.00、应收 4,500.00、权益 99,955.00——**权益不跳变**。4/2 应收仍 4,500.00。")
    lines.append("- 4/3 到账：现金 9,955.00+4,500.00=14,455.00，应收 0，股票 85,500.00，权益仍 99,955.00；`dividend_receivable` 与 `dividend_payment` 各恰好 1 行，金额 4,500.00 只确认一次。")
    lines.append("- 月度收益：首期 99,955/100,000-1（全部来自 45.00 费用），之后各期 0；费用合计 45.00。")
    lines.append("")
    lines.append("### D. 送转与退市（`D_split` / `D_delisting`，各 5 期）")
    lines.append("")
    lines.append("- 送转 F：1/3 买 3,000 股@30.00（费 45.00，现金 9,955.00，权益 99,955.00）；4/30 收盘仍 3,000 股@30.00；5/1 除权 30.00→15.00，份额 3,000→6,000 股，`share_adjustment` 记录 +3,000 股，股票市值 90,000.00、现金 9,955.00、权益 99,955.00 **不跳变**；期末 99,955.00。")
    lines.append("- 退市 G：1/3 买 11,200 股@8.00（notional 89,600.00，费 44.80，现金 10,355.20，权益 99,955.20）；4/30 收盘权益 99,955.20；5/1 生效：移除 11,200 股、按 6.50 计应收 11,200x6.50=72,800.00，权益 10,355.20+72,800.00=83,155.20（确认亏损 16,800.00）；5/6 到账：现金 10,355.20+72,800.00=83,155.20、应收 0、权益仍 83,155.20；期末 83,155.20。费用 44.80。")
    lines.append("- 注意：引擎把 5/1 开盘前的除权/退市计入**上一期**（P4）的期末 W_end（4/1→5/1 的月度收益包含 16,800.00 退市损失）；5/1 起的 P5 期间收益为 0。这是引擎约定的期界归属，不是重复确认。")
    lines.append("")
    lines.append("### E. 连续五期账户（`E_continuous`，5 期）")
    lines.append("")
    lines.append("| 期间 | 信号日 | 期初权益 | 期末权益 | 净收益 | 费用 | 说明 |")
    lines.append("|---|---|---:|---:|---:|---:|---|")
    for r in _hand_period_rows(outputs["E_continuous"]):
        lines.append(
            f"| P{r['period']} | {r['signal_date']} | {r['start_equity']:,.2f} | {r['end_equity']:,.2f} | "
            f"{r['net_return']*100:+.4f}% | {r['fees']:.2f} | {r['note']} |"
        )
    lines.append("")
    lines.append("- 1/3 建仓：A 3,000、D 2,000、E 1,000、F 500、G 1,200，notional 94,600.00，费 47.30，现金 5,352.70，权益 99,952.70。")
    lines.append("- 2/1：A 停牌卖 3,000 被拒；C 涨停买 1,400 被拒；D 卖 1,100、E 卖 100、F 卖 100 成交；B 目标 1,200 仅成交 1,000（余 200 `insufficient_cash`）；现金 1,334.70，权益 99,934.70（费用 18.00）。")
    lines.append("- 3/1 开盘：D 跌停开盘 9.00，P2 的 W_end 先确认 D 价格损失 900.00（P2 期末 99,034.70、P2 费用 18.00，净收益 -0.9184%）；随后 A 复牌卖 3,000 成交；D 卖 900 被拒（跌停）；B 买 200、C 买 1,300 成交；现金 13,010.55，D 仍持 900 股（市值 9.00），3/1 收盘权益 99,010.55（费用 24.15 计入 P3）。")
    lines.append("- 4/1：D 卖 900@9.00、E 卖 900@19.00 成交（E 登记日 3/29 已锁定，除息日卖出仍享 900.00 分红），B 买 200@20.00；现金 34,195.95，应收 900.00，权益 98,995.95（费用 14.60）；4/3 分红到账现金 35,095.95，权益不变。")
    lines.append("- 4/30 信号不产生订单（目标股数与实际持仓完全一致）；5/1：F 400→800 股（15.00）、G 退市移除并计应收 7,800.00；现金 35,095.95、应收 7,800.00、股票 54,300.00、权益 97,195.95；5/6 G 到账现金 42,895.95，权益不变；期末权益 97,195.95、现金 42,895.95。")
    lines.append("- 费用合计 47.30+18.00+24.15+14.60=104.05；全期权益桥：100,000-104.05-900(D)-1,800(G)=97,195.95（E 的分红 900.00 与其除息价格下调 900.00 相抵，净影响 0）。订单 18、成交 15、拒单行 4（A 3,000 suspended；B 200 insufficient_cash；C 1,400 cannot_buy_open；D 900 cannot_sell_open）。")
    lines.append("")
    lines.append("## 账本与引擎观察（只记录，不修改核心）")
    lines.append("")
    lines.append("1. **期界归属**：引擎的 period return = W_end/W_start-1，W_start 为 entry 日开盘交易前权益（已应用当日开盘前的除权/退市/到账事件），W_end 为下一 entry 日（或 terminal）开盘交易前权益。因此建仓日费用计入新一期；除息日/退市生效日落在期界开盘时，其公允价值变动计入上一期。我们的手算与 `reconciliation.csv` 均按此口径。")
    lines.append("2. **涨跌停参考价**：引擎不计算涨跌停，只信任 `security_rules.can_buy_open/can_sell_open`（显式布尔优先，缺失时才回退用开盘价与 limit 比较）。本快照在除权日 E(4/1) 用除息参考价 19.00 设定 20.90/17.10，在 F(5/1) 用除权参考价 15.00 设定 16.50/13.50；若机械用前收盘 30.00 算 ±10%，F 在 5/1 会被错误标成 `cannot_sell_open`。真实数据接入时应按除权参考价生成规则。")
    lines.append("3. **停牌定价的细节**：日终 `mark` 忽略 `status='suspended'` 的收盘价，改用上一可靠价并累加 `stale_days`；但信号日 `plan_orders` 的 `close_prices` 会用 `close_raw`（含停牌 bar 的 close）。本快照令停牌日 close=上一可靠价（10.00），两者一致；若真实数据里停牌 bar 的 close 是陈旧/异常值，计划与估值可能出现口径差。")
    lines.append("4. **退市与调仓的交互**：退市生效日开盘时事件先移除持仓；若此前信号仍对退市股下卖单，broker 会因无 bar（`missing_open`）或无持仓（`insufficient_position`）拒单。本快照 4/30 对 G 的目标权重恰好等于其现有股数（1,200 股），因此不生成订单，避免了该交互；生产化时建议 planner 识别即将退市/长期停牌标的并取消或转为结算指令。")
    lines.append("5. **事件阶段的日志粒度**：若除息日与到账日相同，`_event_logrows` 只看到应收净变动为 0，会只记录 `dividend_payment` 而不单列 `dividend_receivable`（金额不错，只是明细少一行）。本快照将到账日与除息日/生效日分开（E：4/1→4/3；G：5/1→5/6），因此应收与到账两个阶段都能在 `cashflows.csv` 中核对。")
    lines.append("6. **送转/退市的适用范围**：`ledger` 在生效日用**届时全部持仓**计算送转股数与退市结算，而不是用登记日锁定的 `eligible_qty`；本快照在登记日与生效日之间没有交易（相邻交易日），故两者相等。若真实场景在登记日与生效日之间还有交易日并发生买卖，送转/退市金额可能与登记日权益不符，需要扩展事件模型（按 eligible_qty 结算）——本次未改核心，仅记录。")
    lines.append("7. **未建模项**：无 T+1 卖出测试场景（引擎支持，但本快照买入次日才可能卖出）、无印花税/过户费/红利税、无零股/配股/要约收购、无盘中路径与滑点、无涨跌停排队成交；费用只有 5 bps 单边。")
    lines.append("")
    lines.append("## 文件清单")
    lines.append("")
    lines.append("- `scenario_summary.csv`：六个场景的账户级摘要（期末权益、费用、订单/成交/拒单、拒单原因、是否通过）。")
    lines.append("- `reconciliation.csv`：逐期对账（期初=上期期末、gross/net、费用、净值链、`chain_ok`）。")
    lines.append("- `account_reconciliation.csv`：账户级对账（现金流合计 vs 期末现金、费用三处一致、月度连乘 vs 期末净值、恒等式最大误差）。")
    lines.append(f"- `hand_checks.csv`：手算期望值 vs 实跑值（全部场景共 {len(hand)} 项检查）。")
    lines.append("- `ledger/`：`orders.csv`、`trades.csv`、`rejects.csv`、`cashflows.csv`、`nav_daily.csv`、`positions.csv`、`monthly_returns.csv`、`open_equity_marks.csv`、`terminal_open.csv`。")
    lines.append("- `events01_raw_manifest.json` / `events01_processed_manifest.json` / `events01_quality.json` / `events01_data_dictionary.md`：快照来源、哈希、校验与数据字典副本。")
    lines.append("- `run_manifest.json`：本证据目录的生成时间、代码指纹与所有产物 SHA-256。")
    lines.append("")
    lines.append("## 局限")
    lines.append("")
    lines.append("- 全部为合成数据工程验证；不能作为任何真实策略、真实标的或真实收益的证据。")
    lines.append("- 周历为工作日，不含真实节假日；价格在非事件日恒定，属于“可手算优先”的简化设计，不代表真实价格路径。")
    lines.append("- 快照只覆盖 7 个标的、5 个调仓期；事件类型限于现金分红、2:1 送转、退市结算，未覆盖配股、增发、换股合并、要约收购、现金选择权等。")
    lines.append("- 基准 `EVTIDX` 为恒定 1000.00 的合成价格指数，仅用于满足快照完整性，不参与任何对比结论。")
    lines.append("")
    return "\n".join(lines)


def run_event_scenarios(
    root: Path | str | None = None,
    out_dir: Path | str | None = None,
    *,
    regenerate_snapshot: bool = True,
    ingest: bool = True,
) -> dict[str, Any]:
    """Generate events01, ingest it, run all scenarios and write evidence.

    Parameters
    ----------
    root:
        Project root. Defaults to the QuantLab repository root. Tests pass a
        temporary root so they never touch the shared data/database.
    out_dir:
        Evidence directory. Defaults to `<root>/runs/s1_5/events`.
    regenerate_snapshot:
        Re-write the raw `events01` snapshot (default True).
    ingest:
        Run `ingest_snapshot('synthetic', 'events01')` and load the processed
        tables back through `load_snapshot` (default True).
    """

    root_path = Path(root).resolve() if root is not None else PROJECT_ROOT
    evidence_dir = (
        Path(out_dir).resolve()
        if out_dir is not None
        else root_path / "runs" / "s1_5" / "events"
    )
    raw_dir = (
        generate_events01(root_path)
        if regenerate_snapshot
        else raw_snapshot_dir(SOURCE, SNAPSHOT, root_path)
    )
    ingest_info: dict[str, Any] | None = None
    processed_dir: Path | None = None
    if ingest:
        ingest_info = ingest_snapshot(SOURCE, SNAPSHOT, root=root_path)
        processed_dir = Path(ingest_info["snapshot_dir"])
        tables = load_snapshot(SOURCE, SNAPSHOT, root=root_path)
        if int(len(tables["bars"])) != int(len(build_events01_tables()["bars"])):
            raise AssertionError("ingested events01 bars do not match the generated snapshot")
    else:
        tables = build_events01_tables()

    outputs = run_scenarios(tables)
    summary, reconciliation, account = _summary_and_reconciliations(outputs)
    hand = _hand_checks(outputs)

    evidence_dir.mkdir(parents=True, exist_ok=True)
    ledger_dir = evidence_dir / "ledger"
    ledger_dir.mkdir(parents=True, exist_ok=True)

    _write_csv(summary, evidence_dir / "scenario_summary.csv")
    _write_csv(reconciliation, evidence_dir / "reconciliation.csv")
    _write_csv(account, evidence_dir / "account_reconciliation.csv")
    _write_csv(hand, evidence_dir / "hand_checks.csv")

    ledger_specs = [
        ("orders", "orders"),
        ("trades", "trades"),
        ("rejects", "rejects"),
        ("cashflows", "cashflows"),
        ("nav_daily", "nav_daily"),
        ("positions", "positions"),
        ("monthly_returns", "monthly_returns"),
        ("open_equity_marks", "open_equity_marks"),
        ("terminal_open", "terminal_open"),
    ]
    for table, filename in ledger_specs:
        combined = _concat_outputs(outputs, table)
        _write_csv(combined, ledger_dir / f"{filename}.csv")

    # Snapshot provenance copies
    copies: dict[str, tuple[Path, Path]] = {
        "events01_data_dictionary.md": (raw_dir / "_data_dictionary.md", evidence_dir / "events01_data_dictionary.md"),
        "events01_raw_manifest.json": (raw_dir / "_manifest.json", evidence_dir / "events01_raw_manifest.json"),
    }
    if processed_dir is not None:
        copies["events01_processed_manifest.json"] = (
            processed_dir / "manifest.json",
            evidence_dir / "events01_processed_manifest.json",
        )
        copies["events01_quality.json"] = (
            processed_dir / "quality.json",
            evidence_dir / "events01_quality.json",
        )
    for _label, (src, dst) in copies.items():
        if src.exists():
            shutil.copyfile(src, dst)

    readme = _render_readme(outputs, summary, account, hand, raw_dir, processed_dir)
    (evidence_dir / "README.md").write_text(readme, encoding="utf-8", newline="\n")

    # Hashes of every artifact except the run manifest itself.
    artifacts: dict[str, dict[str, Any]] = {}
    for path in sorted(evidence_dir.rglob("*")):
        if not path.is_file() or path.name == "run_manifest.json":
            continue
        rel = path.relative_to(evidence_dir).as_posix()
        entry: dict[str, Any] = {"sha256": sha256_file(path), "bytes": int(path.stat().st_size)}
        if path.suffix == ".csv":
            try:
                entry["rows"] = int(len(pd.read_csv(path)))
            except Exception:  # pragma: no cover - defensive
                pass
        artifacts[rel] = entry

    run_manifest = {
        "schema_version": 1,
        "kind": "event_scenario_evidence",
        "synthetic": True,
        "disclaimer": DISCLAIMER,
        "snapshot": SNAPSHOT,
        "generated_at": utc_now_iso(),
        "generator": GENERATOR,
        "generator_version": GENERATOR_VERSION,
        "root": root_path.as_posix(),
        "raw_dir": raw_dir.as_posix(),
        "processed_dir": processed_dir.as_posix() if processed_dir is not None else None,
        "evidence_dir": evidence_dir.as_posix(),
        "scenario_keys": [spec["key"] for spec in SCENARIOS],
        "cost_bps_each_side": COST_BPS,
        "ingested": bool(ingest),
        "snapshot_validation": (
            {
                "ok": bool(ingest_info["quality"].get("ok", False)),
                "error_count": int(ingest_info["quality"].get("error_count", 0)),
                "warning_count": int(ingest_info["quality"].get("warning_count", 0)),
            }
            if ingest_info is not None
            else {"ok": None, "error_count": None, "warning_count": None}
        ),
        "hand_checks": {
            "n_checks": int(len(hand)),
            "n_passed": int(hand["passed"].sum()),
            "all_passed": bool(hand["passed"].all()),
        },
        "all_account_reconciliations_pass": bool(account["all_checks_pass"].all()),
        "code_fingerprint": code_fingerprint(),
        "artifacts": artifacts,
        "reproduce": [
            "python -m quantlab.data.event_fixture",
            "pytest -q tests/test_event_scenarios.py",
        ],
    }
    write_json(evidence_dir / "run_manifest.json", run_manifest)

    return {
        "root": root_path.as_posix(),
        "out_dir": evidence_dir.as_posix(),
        "raw_dir": raw_dir.as_posix(),
        "processed_dir": processed_dir.as_posix() if processed_dir is not None else None,
        "quality": ingest_info["quality"] if ingest_info is not None else None,
        "outputs": outputs,
        "summary": summary,
        "reconciliation": reconciliation,
        "account_reconciliation": account,
        "hand_checks": hand,
        "run_manifest": run_manifest,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Generate the synthetic events01 snapshot and abnormal-event reconciliation evidence."
    )
    parser.add_argument("--root", default=None, help="Project root (defaults to the repository root)")
    parser.add_argument("--out-dir", default=None, help="Evidence directory (defaults to runs/s1_5/events)")
    parser.add_argument("--skip-ingest", action="store_true", help="Write raw snapshot only; skip ingest_snapshot")
    args = parser.parse_args(argv)
    result = run_event_scenarios(
        root=args.root,
        out_dir=args.out_dir,
        regenerate_snapshot=True,
        ingest=not args.skip_ingest,
    )
    summary = result["summary"]
    payload = {
        "disclaimer": DISCLAIMER,
        "out_dir": result["out_dir"],
        "raw_dir": result["raw_dir"],
        "processed_dir": result["processed_dir"],
        "hand_checks_all_passed": bool(result["hand_checks"]["passed"].all()),
        "hand_checks": f"{int(result['hand_checks']['passed'].sum())}/{len(result['hand_checks'])}",
        "all_account_reconciliations_pass": bool(result["account_reconciliation"]["all_checks_pass"].all()),
        "scenarios": [
            {
                "scenario": r.scenario,
                "terminal_equity": round(float(r.terminal_equity), 2),
                "total_fees": round(float(r.total_fees), 2),
                "n_orders": int(r.n_orders),
                "n_fills": int(r.n_fills),
                "n_reject_rows": int(r.n_reject_rows),
                "reject_reasons": r.reject_reasons,
                "all_checks_pass": bool(r.all_checks_pass),
            }
            for r in summary.itertuples(index=False)
        ],
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
