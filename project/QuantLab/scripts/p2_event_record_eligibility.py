"""P2.2 record-date eligibility fixture, reconciliation and report.

SYNTHETIC ENGINEERING VALIDATION ONLY -- this fixture is hand-authored, uses no
random numbers and is not real market data, a real index or a real calendar.
It tests the corporate-action entitlement rules of the raw-price account ledger:
eligibility is locked at the record-date close, bonus/split shares and cash
dividends are recognised at the ex-date, cash is paid at the pay date, and a
later sale or purchase cannot create a second entitlement.

Run from the repository root:
    .\.venv\Scripts\python.exe scripts\p2_event_record_eligibility.py

Outputs: runs/synthetic_v2/p2_event_fixture/ and
reports/synthetic_v2/tables/p2_event_*.csv + the Chinese report.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from functools import lru_cache
from pathlib import Path
from typing import Any, Mapping

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from quantlab.artifacts import code_fingerprint, sha256_file, utc_now_iso, write_json  # noqa: E402
from quantlab.backtest.engine import run_strategy  # noqa: E402
from quantlab.backtest.ledger import LedgerState, apply_event  # noqa: E402

DISCLAIMER = "合成数据，仅用于方法与工程验证（SYNTHETIC ENGINEERING VALIDATION ONLY）"

# ---------------------------------------------------------------------------
# Fixture constants (all hand-authored; no RNG)
# ---------------------------------------------------------------------------
CAL_START = pd.Timestamp("2024-01-02")
CAL_END = pd.Timestamp("2024-03-13")
RECORD_DATE = pd.Timestamp("2024-02-29")
EFFECTIVE_DATE = pd.Timestamp("2024-03-06")
PAY_DATE = pd.Timestamp("2024-03-08")
TERMINAL_OPEN = pd.Timestamp("2024-03-13")
INITIAL_CASH = 20_000.0
COST_BPS = 5.0
LOT = 100
PRE_PRICE = 10.0

#: symbol -> (ex-date price, event_id, event type, cash/share, multiplier, pay date)
SYMBOL_EVENTS: dict[str, dict[str, Any]] = {
    "DIV": {
        "ex_price": 9.0,
        "event_id": "P22-DIV-20240229",
        "type": "cash_dividend",
        "cash_per_share": 1.0,
        "share_multiplier": float("nan"),
        "pay_date": PAY_DATE,
    },
    "BON": {
        "ex_price": 5.0,
        "event_id": "P22-BON-20240229",
        "type": "stock_bonus",
        "cash_per_share": 0.0,
        "share_multiplier": 2.0,
        "pay_date": pd.NaT,
    },
    "COMBO": {
        "ex_price": 6.0,
        "event_id": "P22-COMBO-20240229",
        "type": "stock_bonus_cash_dividend",
        "cash_per_share": 1.0,
        "share_multiplier": 1.5,
        "pay_date": PAY_DATE,
    },
}

KEY_DATES = (
    "2024-01-03",
    "2024-02-29",
    "2024-03-01",
    "2024-03-04",
    "2024-03-05",
    "2024-03-06",
    "2024-03-07",
    "2024-03-08",
    "2024-03-11",
    "2024-03-13",
)

BUG_ID = "P2.2-BUG-01"
BUG_ROOT_CAUSE = (
    "quantlab/backtest/ledger.py::_apply_effective 原实现用当前持仓 held 乘以 "
    "share_multiplier 计算送转，未使用登记日收盘锁定的 eligible_qty。"
)

# Pre-fix observations recorded in this session (before the authorised ledger.py fix).
PRE_FIX_LEDGER_SHA256 = "2DE67C17663A2DCF957DA60BC8C728EEB3606468832A0AB83856B74C7E431BB2"
PRE_FIX_CODE_FINGERPRINT = "b8d0c96279dcf727a164052e8a16f325bfadf061e596dcce18d0fa71e2ebe1e1"


# ---------------------------------------------------------------------------
# Scenario matrix: hand-derived expectations
# ---------------------------------------------------------------------------
SCENARIO_SPECS: tuple[dict[str, Any], ...] = (
    {
        "key": "hold_combo",
        "strategy_id": "P22-HOLD-COMBO",
        "symbol": "COMBO",
        "event_id": "P22-COMBO-20240229",
        "schedule": "standard",
        "targets": (("2024-01-02", "COMBO", 0.50),),
        "description": "登记日持 1000 股并一直持有；10送5派1，送转在生效日、现金在到账日",
        "expected": {
            "eligible_qty": 1000.0, "record_close_qty": 1000.0,
            "record_close_cash": 9995.0, "record_close_equity": 19995.0,
            "pre_ex_equity": 19995.0, "shares_added": 500.0,
            "receivable": 1000.0, "payment": 1000.0,
            "ex_cash": 9995.0, "ex_equity": 19995.0,
            "prepay_cash": 9995.0, "prepay_receivable": 1000.0,
            "pay_cash": 10995.0, "pay_equity": 19995.0, "pay_qty": 1500.0,
            "terminal_cash": 10995.0, "terminal_stock": 9000.0,
            "terminal_equity": 19995.0, "total_fees": 5.0,
            "n_trades": 1, "n_orders": 1, "n_rejects": 0,
            "buy_qty": 1000.0, "buy_date": "2024-01-03",
            "sell_qty": 0.0, "sell_date": "",
            "between_sell_qty": 0.0, "between_buy_qty": 0.0,
            "share_rows": 1, "recv_rows": 1, "pay_rows": 1,
            "record_rows": 1, "event_rows_total": 4,
            "last_event_date": "2024-03-08",
        },
    },
    {
        "key": "sell_all_cash",
        "strategy_id": "P22-SELL-ALL-CASH",
        "symbol": "DIV",
        "event_id": "P22-DIV-20240229",
        "schedule": "standard",
        "targets": (("2024-01-02", "DIV", 0.50), ("2024-02-29", "DIV", 0.00)),
        "description": "登记日持 1000 股，次日 3/1 全部卖出；现金红利 1.00/股仍按 1000 股确认",
        "expected": {
            "eligible_qty": 1000.0, "record_close_qty": 1000.0,
            "record_close_cash": 9995.0, "record_close_equity": 19995.0,
            "pre_ex_equity": 19990.0, "shares_added": 0.0,
            "receivable": 1000.0, "payment": 1000.0,
            "ex_cash": 19990.0, "ex_equity": 20990.0,
            "prepay_cash": 19990.0, "prepay_receivable": 1000.0,
            "pay_cash": 20990.0, "pay_equity": 20990.0, "pay_qty": 0.0,
            "terminal_cash": 20990.0, "terminal_stock": 0.0,
            "terminal_equity": 20990.0, "total_fees": 10.0,
            "n_trades": 2, "n_orders": 2, "n_rejects": 0,
            "buy_qty": 1000.0, "buy_date": "2024-01-03",
            "sell_qty": 1000.0, "sell_date": "2024-03-01",
            "between_sell_qty": 1000.0, "between_buy_qty": 0.0,
            "share_rows": 0, "recv_rows": 1, "pay_rows": 1,
            "record_rows": 1, "event_rows_total": 3,
            "last_event_date": "2024-03-08",
        },
    },
    {
        "key": "sell_part_cash",
        "strategy_id": "P22-SELL-PART-CASH",
        "symbol": "DIV",
        "event_id": "P22-DIV-20240229",
        "schedule": "standard",
        "targets": (("2024-01-02", "DIV", 0.50), ("2024-02-29", "DIV", 0.30)),
        "description": "登记日持 1000 股，次日 3/1 卖 500 留 500；现金红利按 1000 股而非 500 股确认",
        "expected": {
            "eligible_qty": 1000.0, "record_close_qty": 1000.0,
            "record_close_cash": 9995.0, "record_close_equity": 19995.0,
            "pre_ex_equity": 19992.5, "shares_added": 0.0,
            "receivable": 1000.0, "payment": 1000.0,
            "ex_cash": 14992.5, "ex_equity": 20492.5,
            "prepay_cash": 14992.5, "prepay_receivable": 1000.0,
            "pay_cash": 15992.5, "pay_equity": 20492.5, "pay_qty": 500.0,
            "terminal_cash": 15992.5, "terminal_stock": 4500.0,
            "terminal_equity": 20492.5, "total_fees": 7.5,
            "n_trades": 2, "n_orders": 2, "n_rejects": 0,
            "buy_qty": 1000.0, "buy_date": "2024-01-03",
            "sell_qty": 500.0, "sell_date": "2024-03-01",
            "between_sell_qty": 500.0, "between_buy_qty": 0.0,
            "share_rows": 0, "recv_rows": 1, "pay_rows": 1,
            "record_rows": 1, "event_rows_total": 3,
            "last_event_date": "2024-03-08",
        },
    },
    {
        "key": "sell_all_bonus",
        "strategy_id": "P22-SELL-ALL-BONUS",
        "symbol": "BON",
        "event_id": "P22-BON-20240229",
        "schedule": "standard",
        "targets": (("2024-01-02", "BON", 0.50), ("2024-02-29", "BON", 0.00)),
        "description": "登记日持 1000 股，次日 3/1 全部卖出；1:1 送转的 1000 股送股不因卖出取消",
        "expected": {
            "eligible_qty": 1000.0, "record_close_qty": 1000.0,
            "record_close_cash": 9995.0, "record_close_equity": 19995.0,
            "pre_ex_equity": 19990.0, "shares_added": 1000.0,
            "receivable": 0.0, "payment": 0.0,
            "ex_cash": 19990.0, "ex_equity": 24990.0,
            "prepay_cash": 19990.0, "prepay_receivable": 0.0,
            "pay_cash": 19990.0, "pay_equity": 24990.0, "pay_qty": 1000.0,
            "terminal_cash": 19990.0, "terminal_stock": 5000.0,
            "terminal_equity": 24990.0, "total_fees": 10.0,
            "n_trades": 2, "n_orders": 2, "n_rejects": 0,
            "buy_qty": 1000.0, "buy_date": "2024-01-03",
            "sell_qty": 1000.0, "sell_date": "2024-03-01",
            "between_sell_qty": 1000.0, "between_buy_qty": 0.0,
            "share_rows": 1, "recv_rows": 0, "pay_rows": 0,
            "record_rows": 1, "event_rows_total": 2,
            "last_event_date": "2024-03-06",
        },
    },
    {
        "key": "sell_part_bonus",
        "strategy_id": "P22-SELL-PART-BONUS",
        "symbol": "BON",
        "event_id": "P22-BON-20240229",
        "schedule": "standard",
        "targets": (("2024-01-02", "BON", 0.50), ("2024-02-29", "BON", 0.30)),
        "description": "登记日持 1000 股，次日 3/1 卖 500 留 500；应得 1000 股送股，ex 后共 1500 股",
        "expected": {
            "eligible_qty": 1000.0, "record_close_qty": 1000.0,
            "record_close_cash": 9995.0, "record_close_equity": 19995.0,
            "pre_ex_equity": 19992.5, "shares_added": 1000.0,
            "receivable": 0.0, "payment": 0.0,
            "ex_cash": 14992.5, "ex_equity": 22492.5,
            "prepay_cash": 14992.5, "prepay_receivable": 0.0,
            "pay_cash": 14992.5, "pay_equity": 22492.5, "pay_qty": 1500.0,
            "terminal_cash": 14992.5, "terminal_stock": 7500.0,
            "terminal_equity": 22492.5, "total_fees": 7.5,
            "n_trades": 2, "n_orders": 2, "n_rejects": 0,
            "buy_qty": 1000.0, "buy_date": "2024-01-03",
            "sell_qty": 500.0, "sell_date": "2024-03-01",
            "between_sell_qty": 500.0, "between_buy_qty": 0.0,
            "share_rows": 1, "recv_rows": 0, "pay_rows": 0,
            "record_rows": 1, "event_rows_total": 2,
            "last_event_date": "2024-03-06",
        },
    },
    {
        "key": "sell_part_combo",
        "strategy_id": "P22-SELL-PART-COMBO",
        "symbol": "COMBO",
        "event_id": "P22-COMBO-20240229",
        "schedule": "standard",
        "targets": (("2024-01-02", "COMBO", 0.50), ("2024-02-29", "COMBO", 0.30)),
        "description": "10送5派1；登记日持 1000 股，次日卖 500 留 500；应得 500 送股+1000 现金",
        "expected": {
            "eligible_qty": 1000.0, "record_close_qty": 1000.0,
            "record_close_cash": 9995.0, "record_close_equity": 19995.0,
            "pre_ex_equity": 19992.5, "shares_added": 500.0,
            "receivable": 1000.0, "payment": 1000.0,
            "ex_cash": 14992.5, "ex_equity": 21992.5,
            "prepay_cash": 14992.5, "prepay_receivable": 1000.0,
            "pay_cash": 15992.5, "pay_equity": 21992.5, "pay_qty": 1000.0,
            "terminal_cash": 15992.5, "terminal_stock": 6000.0,
            "terminal_equity": 21992.5, "total_fees": 7.5,
            "n_trades": 2, "n_orders": 2, "n_rejects": 0,
            "buy_qty": 1000.0, "buy_date": "2024-01-03",
            "sell_qty": 500.0, "sell_date": "2024-03-01",
            "between_sell_qty": 500.0, "between_buy_qty": 0.0,
            "share_rows": 1, "recv_rows": 1, "pay_rows": 1,
            "record_rows": 1, "event_rows_total": 4,
            "last_event_date": "2024-03-08",
        },
    },
    {
        "key": "buy_after_record",
        "strategy_id": "P22-BUY-AFTER-RECORD",
        "symbol": "COMBO",
        "event_id": "P22-COMBO-20240229",
        "schedule": "standard",
        "targets": (("2024-03-01", "COMBO", 0.50),),
        "description": "登记日空仓，3/4 买入 1000 股；10送5派1 均不应获得（现金与送转都不应确认）",
        "expected": {
            "eligible_qty": 0.0, "record_close_qty": 0.0,
            "record_close_cash": 20000.0, "record_close_equity": 20000.0,
            "pre_ex_equity": 19995.0, "shares_added": 0.0,
            "receivable": 0.0, "payment": 0.0,
            "ex_cash": 9995.0, "ex_equity": 15995.0,
            "prepay_cash": 9995.0, "prepay_receivable": 0.0,
            "pay_cash": 9995.0, "pay_equity": 15995.0, "pay_qty": 1000.0,
            "terminal_cash": 9995.0, "terminal_stock": 6000.0,
            "terminal_equity": 15995.0, "total_fees": 5.0,
            "n_trades": 1, "n_orders": 1, "n_rejects": 0,
            "buy_qty": 1000.0, "buy_date": "2024-03-04",
            "sell_qty": 0.0, "sell_date": "",
            "between_sell_qty": 0.0, "between_buy_qty": 1000.0,
            "share_rows": 0, "recv_rows": 0, "pay_rows": 0,
            "record_rows": 1, "event_rows_total": 1,
            "last_event_date": "2024-02-29",
        },
    },
    {
        "key": "record_date_buy",
        "strategy_id": "P22-RECORD-DATE-BUY",
        "symbol": "COMBO",
        "event_id": "P22-COMBO-20240229",
        "schedule": "record_date",
        "targets": (("2024-02-28", "COMBO", 0.50),),
        "description": "边界：登记日 2/29 开盘买入 1000 股并持有到收盘，登记日收盘持仓计入资格",
        "expected": {
            "eligible_qty": 1000.0, "record_close_qty": 1000.0,
            "record_close_cash": 9995.0, "record_close_equity": 19995.0,
            "pre_ex_equity": 19995.0, "shares_added": 500.0,
            "receivable": 1000.0, "payment": 1000.0,
            "ex_cash": 9995.0, "ex_equity": 19995.0,
            "prepay_cash": 9995.0, "prepay_receivable": 1000.0,
            "pay_cash": 10995.0, "pay_equity": 19995.0, "pay_qty": 1500.0,
            "terminal_cash": 10995.0, "terminal_stock": 9000.0,
            "terminal_equity": 19995.0, "total_fees": 5.0,
            "n_trades": 1, "n_orders": 1, "n_rejects": 0,
            "buy_qty": 1000.0, "buy_date": "2024-02-29",
            "sell_qty": 0.0, "sell_date": "",
            "between_sell_qty": 0.0, "between_buy_qty": 0.0,
            "share_rows": 1, "recv_rows": 1, "pay_rows": 1,
            "record_rows": 1, "event_rows_total": 4,
            "last_event_date": "2024-03-08",
        },
    },
    {
        "key": "record_date_sell",
        "strategy_id": "P22-RECORD-DATE-SELL",
        "symbol": "COMBO",
        "event_id": "P22-COMBO-20240229",
        "schedule": "record_date",
        "targets": (("2024-01-02", "COMBO", 0.50), ("2024-02-28", "COMBO", 0.00)),
        "description": "边界：登记日 2/29 开盘卖出全部 1000 股，收盘不持有，不享有本次权益",
        "expected": {
            "eligible_qty": 0.0, "record_close_qty": 0.0,
            "record_close_cash": 19990.0, "record_close_equity": 19990.0,
            "pre_ex_equity": 19990.0, "shares_added": 0.0,
            "receivable": 0.0, "payment": 0.0,
            "ex_cash": 19990.0, "ex_equity": 19990.0,
            "prepay_cash": 19990.0, "prepay_receivable": 0.0,
            "pay_cash": 19990.0, "pay_equity": 19990.0, "pay_qty": 0.0,
            "terminal_cash": 19990.0, "terminal_stock": 0.0,
            "terminal_equity": 19990.0, "total_fees": 10.0,
            "n_trades": 2, "n_orders": 2, "n_rejects": 0,
            "buy_qty": 1000.0, "buy_date": "2024-01-03",
            "sell_qty": 1000.0, "sell_date": "2024-02-29",
            "between_sell_qty": 0.0, "between_buy_qty": 0.0,
            "share_rows": 0, "recv_rows": 0, "pay_rows": 0,
            "record_rows": 1, "event_rows_total": 1,
            "last_event_date": "2024-02-29",
        },
    },
    {
        "key": "sell_all_combo",
        "strategy_id": "P22-SELL-ALL-COMBO",
        "symbol": "COMBO",
        "event_id": "P22-COMBO-20240229",
        "schedule": "standard",
        "targets": (("2024-01-02", "COMBO", 0.50), ("2024-02-29", "COMBO", 0.00)),
        "description": "10送5派1；登记日持 1000 股，次日全部卖出；应得 500 送股+1000 现金",
        "expected": {
            "eligible_qty": 1000.0, "record_close_qty": 1000.0,
            "record_close_cash": 9995.0, "record_close_equity": 19995.0,
            "pre_ex_equity": 19990.0, "shares_added": 500.0,
            "receivable": 1000.0, "payment": 1000.0,
            "ex_cash": 19990.0, "ex_equity": 23990.0,
            "prepay_cash": 19990.0, "prepay_receivable": 1000.0,
            "pay_cash": 20990.0, "pay_equity": 23990.0, "pay_qty": 500.0,
            "terminal_cash": 20990.0, "terminal_stock": 3000.0,
            "terminal_equity": 23990.0, "total_fees": 10.0,
            "n_trades": 2, "n_orders": 2, "n_rejects": 0,
            "buy_qty": 1000.0, "buy_date": "2024-01-03",
            "sell_qty": 1000.0, "sell_date": "2024-03-01",
            "between_sell_qty": 1000.0, "between_buy_qty": 0.0,
            "share_rows": 1, "recv_rows": 1, "pay_rows": 1,
            "record_rows": 1, "event_rows_total": 4,
            "last_event_date": "2024-03-08",
        },
    },
)
SCENARIO_BY_KEY = {spec["key"]: spec for spec in SCENARIO_SPECS}

# Pre-fix engine results for the five affected scenarios (recorded before the
# ledger.py fix; used only in the before/after evidence table and report).
PRE_FIX_SCENARIO_RESULTS: dict[str, dict[str, float]] = {
    "sell_all_bonus": {"ex_qty": 0.0, "shares_added": 0.0, "ex_equity": 19990.0, "terminal_equity": 19990.0},
    "sell_part_bonus": {"ex_qty": 1000.0, "shares_added": 500.0, "ex_equity": 19992.5, "terminal_equity": 19992.5},
    "sell_part_combo": {"ex_qty": 750.0, "shares_added": 250.0, "ex_equity": 20492.5, "terminal_equity": 20492.5},
    "buy_after_record": {"ex_qty": 1500.0, "shares_added": 500.0, "ex_equity": 18995.0, "terminal_equity": 18995.0},
    "sell_all_combo": {"ex_qty": 0.0, "shares_added": 0.0, "ex_equity": 20990.0, "terminal_equity": 20990.0},
}


# ---------------------------------------------------------------------------
# Fixture construction
# ---------------------------------------------------------------------------
def _targets_frame(rows: tuple[tuple[str, str, float], ...]) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {"signal_date": pd.Timestamp(signal_date), "symbol": symbol, "target_weight": float(weight)}
            for signal_date, symbol, weight in rows
        ],
        columns=["signal_date", "symbol", "target_weight"],
    )


def _standard_schedule() -> pd.DataFrame:
    rows = [
        ("2024-01-02", "2024-01-03", "2024-02-29", "2024-03-01"),
        ("2024-02-29", "2024-03-01", "2024-03-01", "2024-03-04"),
        ("2024-03-01", "2024-03-04", "2024-03-04", "2024-03-05"),
        ("2024-03-04", "2024-03-05", "2024-03-12", "2024-03-13"),
    ]
    return pd.DataFrame(
        [
            {
                "signal_date": pd.Timestamp(s),
                "entry_date": pd.Timestamp(e),
                "next_signal_date": pd.Timestamp(ns),
                "next_entry_date": pd.Timestamp(ne),
            }
            for s, e, ns, ne in rows
        ]
    )


def _record_date_schedule() -> pd.DataFrame:
    rows = [
        ("2024-01-02", "2024-01-03", "2024-02-28", "2024-02-29"),
        ("2024-02-28", "2024-02-29", "2024-03-12", "2024-03-13"),
    ]
    return pd.DataFrame(
        [
            {
                "signal_date": pd.Timestamp(s),
                "entry_date": pd.Timestamp(e),
                "next_signal_date": pd.Timestamp(ns),
                "next_entry_date": pd.Timestamp(ne),
            }
            for s, e, ns, ne in rows
        ]
    )


@lru_cache(maxsize=1)
def build_fixture() -> dict[str, Any]:
    """Build the deterministic P2.2 synthetic market, schedules and targets."""
    dates = pd.bdate_range(CAL_START, CAL_END)
    bar_rows: list[dict[str, Any]] = []
    rule_rows: list[dict[str, Any]] = []
    for symbol, meta in SYMBOL_EVENTS.items():
        for day in dates:
            price = PRE_PRICE if day < EFFECTIVE_DATE else float(meta["ex_price"])
            bar_rows.append(
                {
                    "date": day,
                    "symbol": symbol,
                    "open": price,
                    "close": price,
                    "status": "normal",
                }
            )
            rule_rows.append(
                {
                    "date": day,
                    "symbol": symbol,
                    "buy_min": LOT,
                    "buy_step": LOT,
                    "sell_step": LOT,
                    "limit_up": round(price * 1.10, 2),
                    "limit_down": round(price * 0.90, 2),
                    "has_limit": False,
                    "can_buy_open": True,
                    "can_sell_open": True,
                }
            )
    event_rows = [
        {
            "event_id": str(meta["event_id"]),
            "symbol": symbol,
            "type": str(meta["type"]),
            "record_date": RECORD_DATE,
            "effective_date": EFFECTIVE_DATE,
            "pay_date": meta["pay_date"],
            "cash_per_share": float(meta["cash_per_share"]),
            "share_multiplier": meta["share_multiplier"],
            "settlement_price": float("nan"),
        }
        for symbol, meta in SYMBOL_EVENTS.items()
    ]
    bars = pd.DataFrame(bar_rows)
    rules = pd.DataFrame(rule_rows)
    events = pd.DataFrame(event_rows)
    calendar = pd.DataFrame({"date": dates})
    schedules = {"standard": _standard_schedule(), "record_date": _record_date_schedule()}
    targets = {spec["key"]: _targets_frame(spec["targets"]) for spec in SCENARIO_SPECS}
    market = {
        "bars": bars,
        "security_rules": rules,
        "events": events,
        "calendar": calendar,
    }
    return {
        "calendar": calendar,
        "bars": bars,
        "security_rules": rules,
        "events": events,
        "market": market,
        "schedules": schedules,
        "targets": targets,
    }


@lru_cache(maxsize=1)
def run_p2_scenarios() -> dict[str, dict[str, Any]]:
    """Run all P2.2 strategies on the independent fixture (deterministic)."""
    fixture = build_fixture()
    outputs: dict[str, dict[str, Any]] = {}
    for spec in SCENARIO_SPECS:
        outputs[spec["key"]] = run_strategy(
            fixture["schedules"][spec["schedule"]],
            fixture["targets"][spec["key"]],
            fixture["market"],
            {"initial_cash": INITIAL_CASH, "cost_bps_each_side": COST_BPS},
            strategy_id=str(spec["strategy_id"]),
        )
    return outputs


# ---------------------------------------------------------------------------
# Accessors / reconciliation helpers
# ---------------------------------------------------------------------------
def _nav_value(out: Mapping[str, Any], date: Any, field: str) -> float:
    frame = out["nav_daily"]
    sel = frame.loc[frame["date"] == pd.Timestamp(date)]
    if len(sel) != 1:
        raise KeyError(f"expected one nav_daily row on {date}, found {len(sel)}")
    return float(sel.iloc[0][field])


def _pos_value(out: Mapping[str, Any], date: Any, symbol: str, field: str = "qty") -> float:
    frame = out["positions"]
    sel = frame.loc[(frame["date"] == pd.Timestamp(date)) & (frame["symbol"] == symbol)]
    if sel.empty:
        return 0.0
    return float(sel.iloc[0][field])


def _terminal_value(out: Mapping[str, Any], field: str) -> float:
    return float(out["terminal_open"].iloc[0][field])


def _date_join(values: Any) -> str:
    if values is None:
        return ""
    series = pd.Series(list(values))
    if series.empty:
        return ""
    dates = pd.to_datetime(series).dropna().dt.strftime("%Y-%m-%d")
    return ";".join(sorted(set(dates)))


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


def _event_cashflows(out: Mapping[str, Any], event_id: str) -> pd.DataFrame:
    cf = out["cashflows"]
    return cf.loc[cf["event_id"] == event_id].copy()


def _eligible_from_note(note: Any) -> float | None:
    match = re.search(r"eligible_qty=([-+0-9.eE]+)", str(note))
    return float(match.group(1)) if match else None


def _pre_ex_qty_expected(spec: Mapping[str, Any]) -> float:
    """Hand-derived quantity held on 2024-03-05 (before the ex-date)."""
    exp = spec["expected"]
    return (
        float(exp["record_close_qty"])
        - float(exp["between_sell_qty"])
        + float(exp["between_buy_qty"])
    )


CHECK_COLUMNS = [
    "scenario",
    "group",
    "metric",
    "expected",
    "actual",
    "difference",
    "tolerance",
    "passed",
    "requirement",
    "bug_id",
]


def _scenario_actuals(spec: Mapping[str, Any], out: Mapping[str, Any]) -> dict[str, Any]:
    """Extract all compared quantities from one engine run."""
    symbol = str(spec["symbol"])
    event_id = str(spec["event_id"])
    cf = out["cashflows"]
    ev = _event_cashflows(out, event_id)
    rec = ev.loc[ev["cashflow_type"] == "event_record"]
    shr = ev.loc[ev["cashflow_type"] == "share_adjustment"]
    rcv = ev.loc[ev["cashflow_type"] == "dividend_receivable"]
    pay = ev.loc[ev["cashflow_type"] == "dividend_payment"]
    trades = out["trades"]
    buys = trades.loc[trades["side"] == "buy"]
    sells = trades.loc[trades["side"] == "sell"]
    between = trades.loc[(trades["date"] > RECORD_DATE) & (trades["date"] < EFFECTIVE_DATE)]
    between_sells = between.loc[between["side"] == "sell"]
    between_buys = between.loc[between["side"] == "buy"]
    eligible = None
    if len(rec):
        eligible = _eligible_from_note(rec.iloc[0].get("note"))
    last_event_date = ""
    if len(ev):
        last_event_date = pd.Timestamp(ev["date"].max()).strftime("%Y-%m-%d")
    last_expected = pd.Timestamp(str(spec["expected"]["last_event_date"]))
    late_rows = int((ev["date"] > last_expected).sum()) if len(ev) else 0
    early_mask = ev["cashflow_type"].isin(
        ["share_adjustment", "dividend_receivable", "dividend_payment"]
    ) & (ev["date"] < EFFECTIVE_DATE)
    early_rows = int(early_mask.sum()) if len(ev) else 0
    return {
        "eligible_qty": eligible,
        "record_close_qty": _pos_value(out, RECORD_DATE, symbol),
        "record_close_cash": _nav_value(out, RECORD_DATE, "cash"),
        "record_close_equity": _nav_value(out, RECORD_DATE, "equity"),
        "record_close_receivable": _nav_value(out, RECORD_DATE, "receivable"),
        "pre_ex_equity": _nav_value(out, "2024-03-05", "equity"),
        "pre_ex_qty": _pos_value(out, "2024-03-05", symbol),
        "shares_added": float(shr["shares_delta"].sum()) if len(shr) else 0.0,
        "share_rows": int(len(shr)),
        "share_dates": _date_join(shr["date"]) if len(shr) else "",
        "receivable": float(rcv["receivable_delta"].sum()) if len(rcv) else 0.0,
        "recv_rows": int(len(rcv)),
        "recv_dates": _date_join(rcv["date"]) if len(rcv) else "",
        "payment": float(pay["amount"].sum()) if len(pay) else 0.0,
        "pay_rows": int(len(pay)),
        "pay_dates": _date_join(pay["date"]) if len(pay) else "",
        "ex_cash": _nav_value(out, EFFECTIVE_DATE, "cash"),
        "ex_receivable": _nav_value(out, EFFECTIVE_DATE, "receivable"),
        "ex_equity": _nav_value(out, EFFECTIVE_DATE, "equity"),
        "ex_qty": _pos_value(out, EFFECTIVE_DATE, symbol),
        "prepay_cash": _nav_value(out, "2024-03-07", "cash"),
        "prepay_receivable": _nav_value(out, "2024-03-07", "receivable"),
        "pay_cash": _nav_value(out, PAY_DATE, "cash"),
        "pay_receivable": _nav_value(out, PAY_DATE, "receivable"),
        "pay_equity": _nav_value(out, PAY_DATE, "equity"),
        "pay_qty": _pos_value(out, PAY_DATE, symbol),
        "pay_qty_after": _pos_value(out, "2024-03-12", symbol),
        "terminal_cash": _terminal_value(out, "cash"),
        "terminal_stock": _terminal_value(out, "stock_value"),
        "terminal_equity": _terminal_value(out, "equity"),
        "total_fees": float(trades["fee"].sum()) if len(trades) else 0.0,
        "n_trades": int(len(trades)),
        "n_orders": int(len(out["orders"])),
        "n_rejects": int(len(out["rejects"])),
        "buy_qty": float(buys["fill_qty"].sum()) if len(buys) else 0.0,
        "buy_date": _date_join(buys["date"]) if len(buys) else "",
        "sell_qty": float(sells["fill_qty"].sum()) if len(sells) else 0.0,
        "sell_date": _date_join(sells["date"]) if len(sells) else "",
        "between_sell_qty": float(between_sells["fill_qty"].sum()) if len(between_sells) else 0.0,
        "between_buy_qty": float(between_buys["fill_qty"].sum()) if len(between_buys) else 0.0,
        "record_rows": int(len(rec)),
        "event_rows_total": int(len(ev)),
        "last_event_date": last_event_date,
        "early_event_rows": early_rows,
        "late_event_rows": late_rows,
        "max_nav_identity_error": _max_identity_error(out["nav_daily"]),
        "max_open_identity_error": _max_identity_error(out["open_equity_marks"]),
        "cashflow_sum": float(cf["amount"].sum()) if len(cf) else 0.0,
        "cashflow_fee_sum": float(cf["fee"].sum()) if len(cf) else 0.0,
        "nav_fee_sum": float(out["nav_daily"]["fees"].sum()),
    }


def evaluate_scenarios(outputs: Mapping[str, Mapping[str, Any]] | None = None) -> pd.DataFrame:
    """Evaluate every hand-derived expectation against the engine output."""
    outputs = run_p2_scenarios() if outputs is None else outputs
    rows: list[dict[str, Any]] = []
    for spec in SCENARIO_SPECS:
        key = str(spec["key"])
        out = outputs[key]
        exp = spec["expected"]
        actual = _scenario_actuals(spec, out)
        bug = BUG_ID if key in PRE_FIX_SCENARIO_RESULTS else ""

        def add(
            group: str,
            metric: str,
            expected: Any,
            actual_value: Any,
            *,
            tolerance: float = 1e-6,
            requirement: str = "",
        ) -> None:
            if isinstance(expected, str):
                passed = str(actual_value) == str(expected)
                difference: Any = ""
                tol_out: Any = 0
            else:
                try:
                    diff = float(actual_value) - float(expected)
                except (TypeError, ValueError):
                    diff = float("nan")
                passed = bool(np.isfinite(diff) and abs(diff) <= float(tolerance))
                difference = diff
                tol_out = float(tolerance)
            rows.append(
                {
                    "scenario": key,
                    "group": group,
                    "metric": metric,
                    "expected": expected,
                    "actual": actual_value,
                    "difference": difference,
                    "tolerance": tol_out,
                    "passed": passed,
                    "requirement": requirement,
                    "bug_id": bug if not passed else "",
                }
            )

        # --- trades actually executed before/after the record date -------------
        add("trades", "n_trades", exp["n_trades"], actual["n_trades"], tolerance=0, requirement="夹具交易日历与成交笔数")
        add("trades", "n_orders", exp["n_orders"], actual["n_orders"], tolerance=0, requirement="全部订单应成交（无拒单）")
        add("trades", "n_rejects", exp["n_rejects"], actual["n_rejects"], tolerance=0, requirement="夹具不触发拒单")
        add("trades", "buy_qty", exp["buy_qty"], actual["buy_qty"], requirement="买入数量")
        add("trades", "buy_date", exp["buy_date"], actual["buy_date"], requirement="买入执行日")
        add("trades", "sell_qty", exp["sell_qty"], actual["sell_qty"], requirement="卖出数量")
        add("trades", "sell_date", exp["sell_date"], actual["sell_date"], requirement="卖出执行日")
        add("trades", "between_sell_qty", exp["between_sell_qty"], actual["between_sell_qty"], requirement="登记日与生效日之间卖出的数量")
        add("trades", "between_buy_qty", exp["between_buy_qty"], actual["between_buy_qty"], requirement="登记日与生效日之间买入的数量")

        # --- record-date eligibility lock ---------------------------------------
        add("eligibility", "eligible_qty", exp["eligible_qty"], actual["eligible_qty"], requirement="登记日收盘锁定的 eligible_qty")
        add("eligibility", "record_close_qty", exp["record_close_qty"], actual["record_close_qty"], requirement="登记日收盘持仓")
        add("eligibility", "record_close_cash", exp["record_close_cash"], actual["record_close_cash"], requirement="登记日收盘现金")
        add("eligibility", "record_close_equity", exp["record_close_equity"], actual["record_close_equity"], requirement="登记日收盘权益")
        add("eligibility", "record_close_receivable", 0.0, actual["record_close_receivable"], requirement="登记日收盘尚无应收")

        # --- bonus / split shares -----------------------------------------------
        add("share_entitlement", "shares_added", exp["shares_added"], actual["shares_added"], requirement="送转股数 = eligible_qty x (multiplier - 1)")
        add("share_entitlement", "share_rows", exp["share_rows"], actual["share_rows"], tolerance=0, requirement="share_adjustment 行数")
        expected_share_dates = "2024-03-06" if exp["shares_added"] > 0 else ""
        add("share_entitlement", "share_dates", expected_share_dates, actual["share_dates"], requirement="送转只在 effective_date 确认")
        add("share_entitlement", "ex_qty", exp["pay_qty"], actual["ex_qty"], requirement="生效日收盘持仓（含送转）")
        add("share_entitlement", "pay_qty", exp["pay_qty"], actual["pay_qty"], requirement="到账日持仓不再因送转变化")

        # --- cash dividend ------------------------------------------------------
        add("cash_entitlement", "receivable_delta", exp["receivable"], actual["receivable"], requirement="应收 = eligible_qty x cash_per_share")
        add("cash_entitlement", "recv_rows", exp["recv_rows"], actual["recv_rows"], tolerance=0, requirement="dividend_receivable 行数")
        expected_recv_dates = "2024-03-06" if exp["receivable"] > 0 else ""
        add("cash_entitlement", "recv_dates", expected_recv_dates, actual["recv_dates"], requirement="应收只在 effective_date 确认")
        add("cash_entitlement", "cash_paid", exp["payment"], actual["payment"], requirement="现金到账 = 应收")
        add("cash_entitlement", "pay_rows", exp["pay_rows"], actual["pay_rows"], tolerance=0, requirement="dividend_payment 行数")
        expected_pay_dates = "2024-03-08" if exp["payment"] > 0 else ""
        add("cash_entitlement", "pay_dates", expected_pay_dates, actual["pay_dates"], requirement="现金只在 pay_date 到账")

        # --- timing / no early or duplicate recognition -------------------------
        add("timing", "pre_ex_equity", exp["pre_ex_equity"], actual["pre_ex_equity"], requirement="生效日前一日权益")
        add("timing", "pre_ex_qty", _pre_ex_qty_expected(spec), actual["pre_ex_qty"], requirement="生效日前一日持仓")
        add("timing", "ex_cash", exp["ex_cash"], actual["ex_cash"], requirement="生效日现金（现金红利尚未到账）")
        add("timing", "ex_receivable", exp["receivable"], actual["ex_receivable"], requirement="生效日应收余额")
        add("timing", "ex_equity", exp["ex_equity"], actual["ex_equity"], requirement="生效日权益")
        add("timing", "prepay_cash", exp["prepay_cash"], actual["prepay_cash"], requirement="生效日与到账日之间现金不变")
        add("timing", "prepay_receivable", exp["prepay_receivable"], actual["prepay_receivable"], requirement="生效日与到账日之间应收不变")
        add("timing", "pay_cash", exp["pay_cash"], actual["pay_cash"], requirement="到账日现金")
        add("timing", "pay_receivable", 0.0, actual["pay_receivable"], requirement="到账日应收清零")
        add("timing", "pay_equity", exp["pay_equity"], actual["pay_equity"], requirement="到账日权益（仅应收转现金，不跳变）")
        add("timing", "early_event_rows", 0, actual["early_event_rows"], tolerance=0, requirement="生效日前不得提前确认送转/应收/到账")
        add("timing", "late_event_rows", 0, actual["late_event_rows"], tolerance=0, requirement="应到账日之后不得再出现事件行")
        add("timing", "last_event_date", exp["last_event_date"], actual["last_event_date"], requirement="最后一笔事件现金流日期")
        add("timing", "event_rows_total", exp["event_rows_total"], actual["event_rows_total"], tolerance=0, requirement="事件现金流总行数（含登记）")
        add("timing", "record_rows", exp["record_rows"], actual["record_rows"], tolerance=0, requirement="event_record 行数")
        add("timing", "pay_qty_after", exp["pay_qty"], actual["pay_qty_after"], requirement="到账日后持仓不再变化")

        # --- accounting identities and cashflow reconciliation ------------------
        add("identity", "max_nav_identity_error", 0.0, actual["max_nav_identity_error"], tolerance=1e-9, requirement="现金+应收+持仓=权益（收盘）")
        add("identity", "max_open_identity_error", 0.0, actual["max_open_identity_error"], tolerance=1e-9, requirement="现金+应收+持仓=权益（开盘）")
        add("identity", "cashflow_sum", exp["terminal_cash"], actual["cashflow_sum"], requirement="现金流 amount 合计 = 期末现金")
        add("identity", "cashflow_fee_sum", exp["total_fees"], actual["cashflow_fee_sum"], requirement="现金流费用合计 = 交易费用")
        add("identity", "nav_fee_sum", exp["total_fees"], actual["nav_fee_sum"], requirement="NAV 费用合计 = 交易费用")
        add("identity", "total_fees", exp["total_fees"], actual["total_fees"], requirement="交易费用合计")

        # --- terminal account ---------------------------------------------------
        add("terminal", "terminal_cash", exp["terminal_cash"], actual["terminal_cash"], requirement="期末现金")
        add("terminal", "terminal_stock", exp["terminal_stock"], actual["terminal_stock"], requirement="期末持仓市值")
        add("terminal", "terminal_equity", exp["terminal_equity"], actual["terminal_equity"], requirement="期末权益")
    return pd.DataFrame(rows, columns=CHECK_COLUMNS)


def compute_hand_checks() -> pd.DataFrame:
    """Run all hand-derived checks against the current engine output."""
    return evaluate_scenarios()


# ---------------------------------------------------------------------------
# Direct ledger timing / idempotency probe
# ---------------------------------------------------------------------------
PROBE_SYMBOLS = {"combo": "COMBO", "cash": "DIV", "bonus": "BON"}


def _probe_steps(probe: str) -> list[tuple[str, Any, Any]]:
    common = [
        ("record_open", RECORD_DATE, "open"),
        ("record_close", RECORD_DATE, "close"),
        ("pre_ex_open", pd.Timestamp("2024-03-05"), "open"),
        ("ex_open_first", EFFECTIVE_DATE, "open"),
        ("ex_open_repeat", EFFECTIVE_DATE, "open"),
    ]
    if probe == "bonus":
        return common + [
            ("post_ex_open", pd.Timestamp("2024-03-11"), "open"),
            ("immediate_after_processed", None, None),
        ]
    return common + [
        ("between_open", pd.Timestamp("2024-03-07"), "open"),
        ("pay_open_first", PAY_DATE, "open"),
        ("pay_open_repeat", PAY_DATE, "open"),
        ("post_pay_open", pd.Timestamp("2024-03-11"), "open"),
        ("immediate_after_processed", None, None),
    ]


def ledger_timing_probe() -> pd.DataFrame:
    """Walk apply_event through record/ex/pay stages and repeated calls."""
    fixture = build_fixture()
    events = {str(row["symbol"]): row for row in fixture["events"].to_dict("records")}
    rows: list[dict[str, Any]] = []
    for probe, symbol in PROBE_SYMBOLS.items():
        event = events[symbol]
        eid = str(event["event_id"])
        state = LedgerState(cash=0.0, positions={symbol: 1000.0})

        def snapshot() -> dict[str, Any]:
            ent = state.entitlements.get(eid)
            return {
                "cash": float(state.cash),
                "receivable": float(state.receivable),
                "position": float(state.positions.get(symbol, 0.0)),
                "eligible_qty": None if ent is None else float(ent.get("eligible_qty", 0.0)),
                "recorded": bool(ent and ent.get("recorded")),
                "applied": bool(ent and ent.get("applied")),
                "paid": bool(ent and ent.get("paid")),
                "processed": bool(eid in state.processed_events),
            }

        for step, date, phase in _probe_steps(probe):
            before = snapshot()
            apply_event(state, event, date=date, phase=phase)
            after = snapshot()
            changed = any(before[key] != after[key] for key in before)
            rows.append(
                {
                    "probe": probe,
                    "symbol": symbol,
                    "event_id": eid,
                    "step": step,
                    "date": "" if date is None else pd.Timestamp(date).strftime("%Y-%m-%d"),
                    "phase": "" if phase is None else str(phase),
                    **after,
                    "state_changed": bool(changed),
                }
            )
    out = pd.DataFrame(rows)
    out["date"] = out["date"].replace("", pd.NA)
    return out


def evaluate_ledger_probe(probe: pd.DataFrame | None = None) -> pd.DataFrame:
    df = ledger_timing_probe() if probe is None else probe
    checks: list[tuple[str, str, str, Any]] = [
        ("combo", "record_open", "recorded", False),
        ("combo", "record_open", "processed", False),
        ("combo", "record_close", "eligible_qty", 1000.0),
        ("combo", "record_close", "recorded", True),
        ("combo", "record_close", "applied", False),
        ("combo", "record_close", "receivable", 0.0),
        ("combo", "pre_ex_open", "state_changed", False),
        ("combo", "ex_open_first", "position", 1500.0),
        ("combo", "ex_open_first", "receivable", 1000.0),
        ("combo", "ex_open_first", "cash", 0.0),
        ("combo", "ex_open_first", "applied", True),
        ("combo", "ex_open_first", "paid", False),
        ("combo", "ex_open_first", "processed", False),
        ("combo", "ex_open_repeat", "state_changed", False),
        ("combo", "ex_open_repeat", "position", 1500.0),
        ("combo", "ex_open_repeat", "receivable", 1000.0),
        ("combo", "between_open", "state_changed", False),
        ("combo", "between_open", "cash", 0.0),
        ("combo", "between_open", "receivable", 1000.0),
        ("combo", "pay_open_first", "cash", 1000.0),
        ("combo", "pay_open_first", "receivable", 0.0),
        ("combo", "pay_open_first", "paid", True),
        ("combo", "pay_open_first", "processed", True),
        ("combo", "pay_open_first", "position", 1500.0),
        ("combo", "pay_open_repeat", "state_changed", False),
        ("combo", "pay_open_repeat", "cash", 1000.0),
        ("combo", "post_pay_open", "state_changed", False),
        ("combo", "immediate_after_processed", "state_changed", False),
        ("cash", "record_close", "eligible_qty", 1000.0),
        ("cash", "ex_open_first", "position", 1000.0),
        ("cash", "ex_open_first", "receivable", 1000.0),
        ("cash", "ex_open_first", "cash", 0.0),
        ("cash", "ex_open_first", "applied", True),
        ("cash", "ex_open_first", "paid", False),
        ("cash", "ex_open_first", "processed", False),
        ("cash", "ex_open_repeat", "state_changed", False),
        ("cash", "between_open", "state_changed", False),
        ("cash", "between_open", "receivable", 1000.0),
        ("cash", "pay_open_first", "cash", 1000.0),
        ("cash", "pay_open_first", "receivable", 0.0),
        ("cash", "pay_open_first", "processed", True),
        ("cash", "pay_open_repeat", "state_changed", False),
        ("cash", "post_pay_open", "state_changed", False),
        ("bonus", "record_close", "eligible_qty", 1000.0),
        ("bonus", "ex_open_first", "position", 2000.0),
        ("bonus", "ex_open_first", "receivable", 0.0),
        ("bonus", "ex_open_first", "paid", True),
        ("bonus", "ex_open_first", "processed", True),
        ("bonus", "ex_open_repeat", "state_changed", False),
        ("bonus", "post_ex_open", "state_changed", False),
        ("bonus", "immediate_after_processed", "state_changed", False),
    ]
    rows: list[dict[str, Any]] = []
    indexed = df.set_index(["probe", "step"])
    for probe_name, step, metric, expected in checks:
        try:
            actual = indexed.loc[(probe_name, step), metric]
        except KeyError:
            actual = None
        if isinstance(actual, (bool, np.bool_)):
            actual = bool(actual)
        if isinstance(expected, bool):
            passed = bool(actual) is expected
            difference: Any = ""
            tolerance: Any = 0
        else:
            diff = float(actual) - float(expected)
            passed = abs(diff) <= 1e-9
            difference = diff
            tolerance = 1e-9
        rows.append(
            {
                "probe": probe_name,
                "step": step,
                "metric": metric,
                "expected": expected,
                "actual": actual,
                "difference": difference,
                "tolerance": tolerance,
                "passed": bool(passed),
                "requirement": "分阶段推进、重复调用不重复确认、到账时点",
            }
        )
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# Derived tables
# ---------------------------------------------------------------------------
def scenario_summary(checks: pd.DataFrame, outputs: Mapping[str, Mapping[str, Any]] | None = None) -> pd.DataFrame:
    outputs = run_p2_scenarios() if outputs is None else outputs
    rows: list[dict[str, Any]] = []
    for spec in SCENARIO_SPECS:
        key = str(spec["key"])
        exp = spec["expected"]
        act = _scenario_actuals(spec, outputs[key])
        sub = checks.loc[checks["scenario"] == key]
        n_checks = int(len(sub))
        n_passed = int(sub["passed"].sum())
        n_failed = n_checks - n_passed
        meta = SYMBOL_EVENTS[str(spec["symbol"])]
        rows.append(
            {
                "scenario": key,
                "strategy_id": spec["strategy_id"],
                "symbol": spec["symbol"],
                "event_id": spec["event_id"],
                "event_type": meta["type"],
                "description": spec["description"],
                "record_date": RECORD_DATE.strftime("%Y-%m-%d"),
                "effective_date": EFFECTIVE_DATE.strftime("%Y-%m-%d"),
                "pay_date": "" if pd.isna(meta["pay_date"]) else pd.Timestamp(meta["pay_date"]).strftime("%Y-%m-%d"),
                "initial_cash": INITIAL_CASH,
                "cost_bps_each_side": COST_BPS,
                "eligible_expected": exp["eligible_qty"],
                "eligible_actual": act["eligible_qty"],
                "shares_added_expected": exp["shares_added"],
                "shares_added_actual": act["shares_added"],
                "receivable_expected": exp["receivable"],
                "receivable_actual": act["receivable"],
                "payment_expected": exp["payment"],
                "payment_actual": act["payment"],
                "qty_after_ex_expected": exp["pay_qty"],
                "qty_after_ex_actual": act["ex_qty"],
                "terminal_equity_expected": exp["terminal_equity"],
                "terminal_equity_actual": act["terminal_equity"],
                "terminal_equity_gap": act["terminal_equity"] - exp["terminal_equity"],
                "n_checks": n_checks,
                "n_passed": n_passed,
                "n_failed": n_failed,
                "all_checks_pass": bool(n_failed == 0),
                "status": "通过" if n_failed == 0 else "未通过/待修复",
                "bug_id": "" if n_failed == 0 else BUG_ID,
                "failed_metrics": ";".join(sub.loc[~sub["passed"], "metric"].astype(str)) if n_failed else "",
            }
        )
    return pd.DataFrame(rows)


def entitlement_audit(checks: pd.DataFrame, outputs: Mapping[str, Mapping[str, Any]] | None = None) -> pd.DataFrame:
    outputs = run_p2_scenarios() if outputs is None else outputs
    rows: list[dict[str, Any]] = []
    for spec in SCENARIO_SPECS:
        key = str(spec["key"])
        exp = spec["expected"]
        act = _scenario_actuals(spec, outputs[key])
        sub = checks.loc[checks["scenario"] == key]
        n_failed = int((~sub["passed"]).sum())
        meta = SYMBOL_EVENTS[str(spec["symbol"])]
        rows.append(
            {
                "scenario": key,
                "event_id": spec["event_id"],
                "symbol": spec["symbol"],
                "event_type": meta["type"],
                "record_date": RECORD_DATE.strftime("%Y-%m-%d"),
                "effective_date": EFFECTIVE_DATE.strftime("%Y-%m-%d"),
                "pay_date": "" if pd.isna(meta["pay_date"]) else pd.Timestamp(meta["pay_date"]).strftime("%Y-%m-%d"),
                "eligible_expected": exp["eligible_qty"],
                "eligible_reported": act["eligible_qty"],
                "record_rows_expected": exp["record_rows"],
                "record_rows_actual": act["record_rows"],
                "shares_added_expected": exp["shares_added"],
                "shares_added_actual": act["shares_added"],
                "share_rows_expected": exp["share_rows"],
                "share_rows_actual": act["share_rows"],
                "share_dates_expected": "2024-03-06" if exp["shares_added"] > 0 else "",
                "share_dates_actual": act["share_dates"],
                "receivable_expected": exp["receivable"],
                "receivable_actual": act["receivable"],
                "recv_rows_expected": exp["recv_rows"],
                "recv_rows_actual": act["recv_rows"],
                "recv_dates_expected": "2024-03-06" if exp["receivable"] > 0 else "",
                "recv_dates_actual": act["recv_dates"],
                "payment_expected": exp["payment"],
                "payment_actual": act["payment"],
                "pay_rows_expected": exp["pay_rows"],
                "pay_rows_actual": act["pay_rows"],
                "pay_dates_expected": "2024-03-08" if exp["payment"] > 0 else "",
                "pay_dates_actual": act["pay_dates"],
                "event_rows_expected": exp["event_rows_total"],
                "event_rows_actual": act["event_rows_total"],
                "last_event_date_expected": exp["last_event_date"],
                "last_event_date_actual": act["last_event_date"],
                "early_rows": act["early_event_rows"],
                "late_rows": act["late_event_rows"],
                "all_entitlement_checks_pass": bool(n_failed == 0),
                "failed_metrics": ";".join(sub.loc[~sub["passed"], "metric"].astype(str)) if n_failed else "",
            }
        )
    return pd.DataFrame(rows)


def timeline_table(outputs: Mapping[str, Mapping[str, Any]] | None = None) -> pd.DataFrame:
    outputs = run_p2_scenarios() if outputs is None else outputs
    rows: list[dict[str, Any]] = []
    for spec in SCENARIO_SPECS:
        key = str(spec["key"])
        out = outputs[key]
        symbol = str(spec["symbol"])
        for date_text in KEY_DATES:
            date = pd.Timestamp(date_text)
            if date == TERMINAL_OPEN:
                term = out["terminal_open"].iloc[0]
                rows.append(
                    {
                        "scenario": key,
                        "symbol": symbol,
                        "date": date_text,
                        "phase": "terminal_open",
                        "cash": float(term["cash"]),
                        "receivable": float(term["receivable"]),
                        "stock_value": float(term["stock_value"]),
                        "equity": float(term["equity"]),
                        "qty": np.nan,
                    }
                )
            else:
                nav = out["nav_daily"]
                sel = nav.loc[nav["date"] == date]
                if sel.empty:
                    continue
                row = sel.iloc[0]
                rows.append(
                    {
                        "scenario": key,
                        "symbol": symbol,
                        "date": date_text,
                        "phase": "close",
                        "cash": float(row["cash"]),
                        "receivable": float(row["receivable"]),
                        "stock_value": float(row["stock_value"]),
                        "equity": float(row["equity"]),
                        "qty": _pos_value(out, date, symbol),
                    }
                )
    return pd.DataFrame(rows)


def bug_repro_table(outputs: Mapping[str, Mapping[str, Any]] | None = None) -> pd.DataFrame:
    outputs = run_p2_scenarios() if outputs is None else outputs
    rows: list[dict[str, Any]] = []
    for key, pre in PRE_FIX_SCENARIO_RESULTS.items():
        spec = SCENARIO_BY_KEY[key]
        act = _scenario_actuals(spec, outputs[key])
        exp = spec["expected"]
        rows.append(
            {
                "scenario": key,
                "bug_id": BUG_ID,
                "symbol": spec["symbol"],
                "event_id": spec["event_id"],
                "eligible_qty_expected": exp["eligible_qty"],
                "eligible_reported": act["eligible_qty"],
                "shares_added_expected": exp["shares_added"],
                "shares_added_pre_fix": pre["shares_added"],
                "shares_added_post_fix": act["shares_added"],
                "qty_after_ex_expected": exp["pay_qty"],
                "qty_after_ex_pre_fix": pre["ex_qty"],
                "qty_after_ex_post_fix": act["ex_qty"],
                "equity_after_ex_expected": exp["ex_equity"],
                "equity_after_ex_pre_fix": pre["ex_equity"],
                "equity_after_ex_post_fix": act["ex_equity"],
                "terminal_equity_expected": exp["terminal_equity"],
                "terminal_equity_pre_fix": pre["terminal_equity"],
                "terminal_equity_post_fix": act["terminal_equity"],
                "status_before": "未通过（修复前）",
                "status_after": "通过（修复后）" if abs(act["terminal_equity"] - exp["terminal_equity"]) <= 1e-6 else "未通过",
                "root_cause": BUG_ROOT_CAUSE,
            }
        )
    return pd.DataFrame(rows)


def identity_table(outputs: Mapping[str, Mapping[str, Any]] | None = None) -> pd.DataFrame:
    outputs = run_p2_scenarios() if outputs is None else outputs
    rows: list[dict[str, Any]] = []
    for spec in SCENARIO_SPECS:
        key = str(spec["key"])
        out = outputs[key]
        act = _scenario_actuals(spec, out)
        exp = spec["expected"]
        term = out["terminal_open"].iloc[0]
        rows.append(
            {
                "scenario": key,
                "max_nav_identity_error": act["max_nav_identity_error"],
                "max_open_identity_error": act["max_open_identity_error"],
                "cashflow_sum": act["cashflow_sum"],
                "terminal_cash": exp["terminal_cash"],
                "cashflow_minus_terminal_cash": act["cashflow_sum"] - exp["terminal_cash"],
                "fees_trades": act["total_fees"],
                "fees_nav": act["nav_fee_sum"],
                "fees_cashflow": act["cashflow_fee_sum"],
                "fees_expected": exp["total_fees"],
                "equity_identity_ok": bool(act["max_nav_identity_error"] <= 1e-9 and act["max_open_identity_error"] <= 1e-9),
                "cashflow_ok": bool(abs(act["cashflow_sum"] - exp["terminal_cash"]) <= 1e-6),
                "fees_ok": bool(abs(act["total_fees"] - exp["total_fees"]) <= 1e-6 and abs(act["nav_fee_sum"] - exp["total_fees"]) <= 1e-6 and abs(act["cashflow_fee_sum"] - exp["total_fees"]) <= 1e-6),
            }
        )
    return pd.DataFrame(rows)


def minimal_ledger_repro() -> dict[str, dict[str, Any]]:
    """Re-run the three minimal direct-ledger cases (post-fix)."""
    ev = {
        "event_id": "MIN-BON",
        "symbol": "BON",
        "type": "stock_bonus",
        "record_date": "2024-02-29",
        "effective_date": "2024-03-06",
        "pay_date": None,
        "cash_per_share": 0.0,
        "share_multiplier": 2.0,
    }
    evc = {
        "event_id": "MIN-DIV",
        "symbol": "DIV",
        "type": "cash_dividend",
        "record_date": "2024-02-29",
        "effective_date": "2024-03-06",
        "pay_date": "2024-03-08",
        "cash_per_share": 1.0,
    }
    seller = LedgerState(cash=0.0, positions={"BON": 1000.0})
    apply_event(seller, ev, date="2024-02-29", phase="close")
    seller.positions["BON"] = 0.0
    apply_event(seller, ev, date="2024-03-06", phase="open")
    buyer = LedgerState(cash=0.0, positions={})
    apply_event(buyer, ev, date="2024-02-29", phase="close")
    buyer.positions["BON"] = 1000.0
    apply_event(buyer, ev, date="2024-03-06", phase="open")
    cash = LedgerState(cash=0.0, positions={"DIV": 1000.0})
    apply_event(cash, evc, date="2024-02-29", phase="close")
    cash.positions["DIV"] = 0.0
    apply_event(cash, evc, date="2024-03-06", phase="open")
    return {
        "seller_all": {
            "eligible_qty": seller.entitlements["MIN-BON"]["eligible_qty"],
            "position": seller.positions.get("BON", 0.0),
            "shares_added": seller.entitlements["MIN-BON"]["shares_added"],
        },
        "buyer_after_record": {
            "eligible_qty": buyer.entitlements["MIN-BON"]["eligible_qty"],
            "position": buyer.positions.get("BON", 0.0),
            "shares_added": buyer.entitlements["MIN-BON"]["shares_added"],
        },
        "cash_seller_all": {
            "eligible_qty": cash.entitlements["MIN-DIV"]["eligible_qty"],
            "receivable": cash.receivable,
        },
    }


def events01_baseline() -> dict[str, Any]:
    """Verify the original events01 73 hand checks without writing any artifact."""
    from quantlab.data.event_fixture import _hand_checks, build_events01_tables, run_scenarios as run_events01

    tables = build_events01_tables()
    outputs = run_events01(tables)
    hand = _hand_checks(outputs)
    by_scenario = {str(k): int(v) for k, v in hand["scenario"].value_counts().to_dict().items()}
    stored_path = ROOT / "runs" / "s1_5" / "events" / "hand_checks.csv"
    stored: dict[str, Any] = {"path": str(stored_path.relative_to(ROOT)), "exists": stored_path.is_file()}
    if stored_path.is_file():
        stored_df = pd.read_csv(stored_path)
        stored.update(
            {
                "rows": int(len(stored_df)),
                "passed": int(stored_df["passed"].sum()),
                "all_passed": bool(stored_df["passed"].all()),
                "sha256": sha256_file(stored_path),
            }
        )
    return {
        "n_checks": int(len(hand)),
        "n_passed": int(hand["passed"].sum()),
        "all_passed": bool(hand["passed"].all()),
        "by_scenario": by_scenario,
        "stored_evidence": stored,
    }


# ---------------------------------------------------------------------------
# File writing / pytest evidence / manifest
# ---------------------------------------------------------------------------
def _write_csv(df: pd.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    out = df.copy()
    for col in out.columns:
        if pd.api.types.is_datetime64_any_dtype(out[col]) and not isinstance(
            out[col].dtype, pd.DatetimeTZDtype
        ):
            out[col] = out[col].dt.strftime("%Y-%m-%d")
        elif out[col].dtype == object:
            out[col] = out[col].map(_csv_cell)
    out.to_csv(path, index=False, encoding="utf-8", lineterminator="\n")


def _csv_cell(value: Any) -> Any:
    if value is None:
        return ""
    if isinstance(value, pd.Timestamp):
        return value.strftime("%Y-%m-%d")
    try:
        if pd.isna(value):
            return ""
    except (TypeError, ValueError):
        pass
    return value


def _parse_junit(path: Path) -> dict[str, int]:
    empty = {"tests": 0, "passed": 0, "failures": 0, "errors": 0, "skipped": 0, "xfailed": 0}
    if not path.is_file():
        return empty
    root = ET.parse(path).getroot()
    suites = [root] if root.tag == "testsuite" else list(root.findall(".//testsuite"))
    tests = failures = errors = skipped = xfailed = 0
    for suite in suites:
        tests += int(suite.attrib.get("tests", 0))
        failures += int(suite.attrib.get("failures", 0))
        errors += int(suite.attrib.get("errors", 0))
        skipped += int(suite.attrib.get("skipped", 0))
        for case in suite.findall("testcase"):
            if any(
                child.attrib.get("type") == "pytest.xfail"
                for child in case.findall("skipped")
            ):
                xfailed += 1
    return {
        "tests": int(tests),
        "passed": int(tests - failures - errors - skipped),
        "failures": int(failures),
        "errors": int(errors),
        "skipped": int(skipped),
        "xfailed": int(xfailed),
    }


def _pytest_entry(
    target: str, run_dir: Path, root: Path, slug: str
) -> dict[str, Any]:
    target_path = ROOT / target
    if not target_path.is_file():
        return {
            "status": "not_run",
            "target": target,
            "exit_code": None,
            "tests": 0,
            "passed": 0,
            "failures": 0,
            "errors": 0,
            "skipped": 0,
            "xfailed": 0,
            "command": "",
            "junit": "",
            "log": "",
        }
    junit = run_dir / f"pytest_{slug}.xml"
    log = run_dir / f"pytest_{slug}.log"
    cmd = [
        sys.executable,
        "-m",
        "pytest",
        target,
        "-q",
        "--color=no",
        f"--junitxml={junit}",
    ]
    proc = subprocess.run(
        cmd,
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    log_text = proc.stdout or ""
    if proc.stderr:
        log_text += "\n[stderr]\n" + proc.stderr
    log.write_text(log_text, encoding="utf-8", newline="\n")
    parsed = _parse_junit(junit)
    return {
        "status": "completed",
        "target": target,
        "exit_code": int(proc.returncode),
        **parsed,
        "command": " ".join(cmd),
        "junit": str(junit),
        "log": str(log),
        "summary_line": next(
            (
                line.strip()
                for line in reversed(log_text.splitlines())
                if line.strip() and (" passed" in line or " failed" in line or "error" in line)
            ),
            "",
        ),
    }


def _write_fixture_artifacts(run_dir: Path, fixture: Mapping[str, Any]) -> dict[str, Any]:
    fixture_dir = run_dir / "fixture"
    fixture_dir.mkdir(parents=True, exist_ok=True)
    files: dict[str, Path] = {
        "calendar": fixture_dir / "calendar.csv",
        "bars": fixture_dir / "bars.csv",
        "security_rules": fixture_dir / "security_rules.csv",
        "events": fixture_dir / "events.csv",
    }
    for name, path in files.items():
        _write_csv(fixture[name], path)
    schedule_frames = []
    for name, frame in fixture["schedules"].items():
        tmp = frame.copy()
        tmp.insert(0, "schedule", name)
        schedule_frames.append(tmp)
    schedules = pd.concat(schedule_frames, ignore_index=True)
    _write_csv(schedules, fixture_dir / "schedules.csv")
    target_frames = []
    for key, frame in fixture["targets"].items():
        tmp = frame.copy()
        tmp.insert(0, "scenario", key)
        target_frames.append(tmp)
    targets = pd.concat(target_frames, ignore_index=True)
    _write_csv(targets, fixture_dir / "targets.csv")
    files["schedules"] = fixture_dir / "schedules.csv"
    files["targets"] = fixture_dir / "targets.csv"
    manifest = {
        "schema_version": 1,
        "kind": "synthetic_event_fixture",
        "is_synthetic": True,
        "disclaimer": DISCLAIMER,
        "generated_at": utc_now_iso(),
        "calendar": {
            "first_day": CAL_START.strftime("%Y-%m-%d"),
            "last_day": CAL_END.strftime("%Y-%m-%d"),
            "n_trading_days": int(len(fixture["calendar"])),
            "rule": "all weekdays in range; not a real exchange calendar",
        },
        "dates": {
            "record_date": RECORD_DATE.strftime("%Y-%m-%d"),
            "effective_date": EFFECTIVE_DATE.strftime("%Y-%m-%d"),
            "pay_date": PAY_DATE.strftime("%Y-%m-%d"),
            "terminal_open": TERMINAL_OPEN.strftime("%Y-%m-%d"),
        },
        "initial_cash": INITIAL_CASH,
        "cost_bps_each_side": COST_BPS,
        "lot": LOT,
        "symbols": list(SYMBOL_EVENTS),
        "events": fixture["events"].to_dict("records"),
        "counts": {
            "calendar": int(len(fixture["calendar"])),
            "bars": int(len(fixture["bars"])),
            "security_rules": int(len(fixture["security_rules"])),
            "events": int(len(fixture["events"])),
            "schedules": int(len(schedules)),
            "targets": int(len(targets)),
        },
        "files": {
            str(path.relative_to(fixture_dir)): {
                "sha256": sha256_file(path),
                "bytes": int(path.stat().st_size),
            }
            for path in files.values()
        },
    }
    # events contain Timestamps/NaT; serialise through a JSON-safe copy.
    manifest["events"] = [
        {
            "event_id": str(row["event_id"]),
            "symbol": str(row["symbol"]),
            "type": str(row["type"]),
            "record_date": pd.Timestamp(row["record_date"]).strftime("%Y-%m-%d"),
            "effective_date": pd.Timestamp(row["effective_date"]).strftime("%Y-%m-%d"),
            "pay_date": "" if pd.isna(row["pay_date"]) else pd.Timestamp(row["pay_date"]).strftime("%Y-%m-%d"),
            "cash_per_share": float(row["cash_per_share"]),
            "share_multiplier": None if pd.isna(row["share_multiplier"]) else float(row["share_multiplier"]),
        }
        for row in fixture["events"].to_dict("records")
    ]
    write_json(fixture_dir / "fixture_manifest.json", manifest)
    return {"dir": fixture_dir, "manifest": manifest}


def _write_ledgers(run_dir: Path, outputs: Mapping[str, Mapping[str, Any]]) -> list[Path]:
    written: list[Path] = []
    ledger_root = run_dir / "ledgers"
    for spec in SCENARIO_SPECS:
        key = str(spec["key"])
        out = outputs[key]
        target = ledger_root / key
        target.mkdir(parents=True, exist_ok=True)
        for table in (
            "orders",
            "trades",
            "rejects",
            "cashflows",
            "nav_daily",
            "positions",
            "monthly_returns",
            "open_equity_marks",
            "terminal_open",
        ):
            path = target / f"{table}.csv"
            _write_csv(out[table], path)
            written.append(path)
        config = {
            "scenario": key,
            "strategy_id": spec["strategy_id"],
            "description": spec["description"],
            "symbol": spec["symbol"],
            "event_id": spec["event_id"],
            "schedule": spec["schedule"],
            "initial_cash": INITIAL_CASH,
            "cost_bps_each_side": COST_BPS,
            "targets": [
                {"signal_date": pd.Timestamp(s).strftime("%Y-%m-%d"), "symbol": sym, "target_weight": float(w)}
                for s, sym, w in spec["targets"]
            ],
        }
        path = target / "config.json"
        write_json(path, config)
        written.append(path)
    return written


PRE_FIX_MINIMAL_REPRO: dict[str, dict[str, float]] = {
    "seller_all": {"eligible_qty": 1000.0, "position": 0.0, "shares_added": 0.0},
    "buyer_after_record": {"eligible_qty": 0.0, "position": 2000.0, "shares_added": 1000.0},
    "cash_seller_all": {"eligible_qty": 1000.0, "receivable": 1000.0},
}


def minimal_repro_table(minimal: Mapping[str, Mapping[str, Any]]) -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    pre = PRE_FIX_MINIMAL_REPRO
    cases = [
        ("seller_all", "position_after_ex", "position", 0.0, 1000.0, "登记日持 1,000 股、3/1 全部卖出；应得 1,000 股送股"),
        ("seller_all", "shares_added", "shares_added", 0.0, 1000.0, "登记日持 1,000 股、3/1 全部卖出；shares_added 应为 1,000"),
        ("buyer_after_record", "position_after_ex", "position", 1000.0, 1000.0, "登记日空仓、3/4 买入 1,000 股；不送股，持仓仍 1,000"),
        ("buyer_after_record", "shares_added", "shares_added", 0.0, 0.0, "登记日空仓、3/4 买入 1,000 股；shares_added 应为 0"),
        ("cash_seller_all", "receivable_after_ex", "receivable", 1000.0, 1000.0, "同日程现金红利：登记日 1,000 股、卖出后 ex 应收仍为 1,000（现金腿修复前后均正确）"),
    ]
    for case, metric, field, pre_expected, post_expected, note in cases:
        post_value = float(minimal[case][field])
        rows.append(
            {
                "case": case,
                "metric": metric,
                "eligible_qty": float(minimal[case]["eligible_qty"]),
                "pre_fix": float(pre[case].get(field, float("nan"))),
                "expected": float(post_expected),
                "post_fix": post_value,
                "passed_after": bool(abs(post_value - float(post_expected)) <= 1e-9),
                "note": note,
            }
        )
    return pd.DataFrame(rows)


def test_results_table(pytest_results: Mapping[str, Mapping[str, Any]]) -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    for key, label in (
        ("events01_baseline", "events01 原测试"),
        ("p2_record_date_eligibility", "P2.2 新测试"),
    ):
        res = pytest_results.get(key, {})
        rows.append(
            {
                "suite": label,
                "target": res.get("target", ""),
                "status": res.get("status", "not_run"),
                "exit_code": res.get("exit_code"),
                "tests": res.get("tests", 0),
                "passed": res.get("passed", 0),
                "failures": res.get("failures", 0),
                "errors": res.get("errors", 0),
                "skipped": res.get("skipped", 0),
                "xfailed": res.get("xfailed", 0),
                "command": res.get("command", ""),
                "log": res.get("log", ""),
                "summary_line": res.get("summary_line", ""),
            }
        )
    return pd.DataFrame(rows)


def _sha256_entry(path: Path) -> dict[str, Any]:
    return {"sha256": sha256_file(path), "bytes": int(path.stat().st_size)}


def write_evidence(
    root: Path | str | None = None,
    *,
    skip_pytest: bool = False,
    allow_failures: bool = False,
) -> dict[str, Any]:
    root_path = Path(root).resolve() if root is not None else ROOT
    run_dir = root_path / "runs" / "synthetic_v2" / "p2_event_fixture"
    tables_dir = root_path / "reports" / "synthetic_v2" / "tables"
    run_dir.mkdir(parents=True, exist_ok=True)
    tables_dir.mkdir(parents=True, exist_ok=True)
    generated_at = utc_now_iso()

    fixture = build_fixture()
    outputs = run_p2_scenarios()
    checks = compute_hand_checks()
    summary = scenario_summary(checks, outputs)
    audit = entitlement_audit(checks, outputs)
    timeline = timeline_table(outputs)
    probe = ledger_timing_probe()
    probe_checks = evaluate_ledger_probe(probe)
    bug = bug_repro_table(outputs)
    identity = identity_table(outputs)
    minimal = minimal_ledger_repro()
    minimal_table = minimal_repro_table(minimal)

    try:
        baseline = events01_baseline()
    except Exception as exc:  # keep evidence even if the legacy helper changes
        baseline = {
            "n_checks": 0,
            "n_passed": 0,
            "all_passed": False,
            "by_scenario": {},
            "stored_evidence": {},
            "error": repr(exc),
        }

    if skip_pytest:
        pytest_results = {
            "events01_baseline": {"status": "not_run", "target": "tests/test_event_scenarios.py"},
            "p2_record_date_eligibility": {
                "status": "not_run",
                "target": "tests/test_p2_record_date_eligibility.py",
            },
        }
    else:
        pytest_results = {
            "events01_baseline": _pytest_entry(
                "tests/test_event_scenarios.py", run_dir, root_path, "events01_baseline"
            ),
            "p2_record_date_eligibility": _pytest_entry(
                "tests/test_p2_record_date_eligibility.py",
                run_dir,
                root_path,
                "p2_record_date_eligibility",
            ),
        }
    test_results = test_results_table(pytest_results)

    fixture_artifacts = _write_fixture_artifacts(run_dir, fixture)
    ledgers_written = _write_ledgers(run_dir, outputs)

    tables: dict[str, pd.DataFrame] = {
        "p2_event_scenario_summary.csv": summary,
        "p2_event_hand_checks.csv": checks,
        "p2_event_entitlement_audit.csv": audit,
        "p2_event_timeline.csv": timeline,
        "p2_event_ledger_timing.csv": probe,
        "p2_event_ledger_probe_checks.csv": probe_checks,
        "p2_event_bug_repro.csv": bug,
        "p2_event_identity.csv": identity,
        "p2_event_minimal_repro.csv": minimal_table,
        "p2_event_test_results.csv": test_results,
    }
    for name, frame in tables.items():
        _write_csv(frame, run_dir / name)
        _write_csv(frame, tables_dir / name)

    ledger_path = ROOT / "quantlab" / "backtest" / "ledger.py"
    post_ledger_sha = sha256_file(ledger_path)
    post_fingerprint = code_fingerprint()
    patch_path = run_dir / "ledger_p2_event_fix.patch"
    try:
        patch_proc = subprocess.run(
            ["git", "diff", "--", "quantlab/backtest/ledger.py"],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if patch_proc.returncode == 0 and patch_proc.stdout.strip():
            patch_path.write_text(patch_proc.stdout, encoding="utf-8", newline="\n")
    except Exception:
        pass

    pytest_ok = True
    for res in pytest_results.values():
        if res.get("status") == "not_run":
            continue
        if (
            res.get("exit_code") != 0
            or res.get("failures", 0)
            or res.get("errors", 0)
        ):
            pytest_ok = False
    checks_ok = bool(checks["passed"].all() and probe_checks["passed"].all())
    baseline_ok = bool(baseline.get("all_passed"))
    all_ok = bool(checks_ok and baseline_ok and pytest_ok)
    bug_status = "fixed_verified" if all_ok else "open_or_unverified"

    scenario_counts = {
        str(r.scenario): {
            "n_checks": int(r.n_checks),
            "n_passed": int(r.n_passed),
            "n_failed": int(r.n_failed),
            "all_checks_pass": bool(r.all_checks_pass),
            "status": str(r.status),
        }
        for r in summary.itertuples(index=False)
    }
    checks_json = {
        "schema_version": 1,
        "generated_at": generated_at,
        "disclaimer": DISCLAIMER,
        "synthetic": True,
        "fixture": {
            "path": str((run_dir / "fixture").relative_to(root_path)).replace("\\", "/"),
            "calendar": "2024-01-02..2024-03-13 weekdays (not a real exchange calendar)",
            "record_date": RECORD_DATE.strftime("%Y-%m-%d"),
            "effective_date": EFFECTIVE_DATE.strftime("%Y-%m-%d"),
            "pay_date": PAY_DATE.strftime("%Y-%m-%d"),
            "initial_cash": INITIAL_CASH,
            "cost_bps_each_side": COST_BPS,
            "lot": LOT,
            "n_symbols": len(SYMBOL_EVENTS),
            "n_scenarios": len(SCENARIO_SPECS),
        },
        "hand_checks": {
            "n_checks": int(len(checks)),
            "n_passed": int(checks["passed"].sum()),
            "n_failed": int(len(checks) - checks["passed"].sum()),
            "all_passed": bool(checks["passed"].all()),
            "by_group": {
                str(k): int(v) for k, v in checks["group"].value_counts().to_dict().items()
            },
        },
        "scenarios": scenario_counts,
        "ledger_probe_checks": {
            "n_checks": int(len(probe_checks)),
            "n_passed": int(probe_checks["passed"].sum()),
            "all_passed": bool(probe_checks["passed"].all()),
        },
        "minimal_ledger_repro": minimal,
        "events01_baseline": baseline,
        "pytest": pytest_results,
        "bug": {
            "id": BUG_ID,
            "status": bug_status,
            "root_cause": BUG_ROOT_CAUSE,
            "pre_fix_ledger_sha256": PRE_FIX_LEDGER_SHA256,
            "post_fix_ledger_sha256": post_ledger_sha,
            "pre_fix_code_fingerprint": PRE_FIX_CODE_FINGERPRINT,
            "post_fix_code_fingerprint": post_fingerprint,
            "affected_scenarios_before_fix": sorted(PRE_FIX_SCENARIO_RESULTS),
            "fix_file": "quantlab/backtest/ledger.py",
            "fix_function": "_apply_effective",
            "patch": str(patch_path.relative_to(root_path)).replace("\\", "/") if patch_path.is_file() else "",
            "note": "Lead authorised the narrow ledger.py fix after receiving the minimal reproduction; no other shared business code was changed.",
        },
        "exit_criteria": {
            "hand_checks_all_pass": bool(checks["passed"].all()),
            "ledger_probe_all_pass": bool(probe_checks["passed"].all()),
            "events01_73_all_pass": baseline_ok,
            "pytest_all_pass": bool(pytest_ok),
            "pytest_skipped": bool(skip_pytest),
            "all_ok": all_ok,
            "allow_failures": bool(allow_failures),
        },
    }
    write_json(run_dir / "p2_event_checks.json", checks_json)
    write_json(tables_dir / "p2_event_checks.json", checks_json)

    readme_text = "\n".join(
        [
            "# P2.2 登记日资格夹具运行目录",
            "",
            f"> {DISCLAIMER}。",
            "",
            "本目录由 `scripts/p2_event_record_eligibility.py` 生成，所有数据均为程序构造。",
            "",
            "## 结构",
            "",
            "- `fixture/`：独立夹具（calendar / bars / security_rules / events / schedules / targets / fixture_manifest.json）。",
            "- `ledgers/<scenario>/`：引擎输出的 orders、trades、rejects、cashflows、nav_daily、positions、monthly_returns、open_equity_marks、terminal_open 与 config.json。",
            "- `p2_event_*.csv` / `p2_event_checks.json`：本报告与 `reports/synthetic_v2/tables/` 使用的手算核对、权益对账、时间线、账本探针、缺陷修复前后对照与测试结果。",
            "- `pytest_*.xml` / `pytest_*.log`：原 events01 测试与 P2.2 新测试的 JUnit 与日志。",
            "- `ledger_p2_event_fix.patch`：经 lead 授权对 `quantlab/backtest/ledger.py` 的唯一共享代码改动（送转权益逻辑）。",
            "",
            "## 复现",
            "",
            "```powershell",
            "cd F:\\量化\\QuantLab",
            ".\\.venv\\Scripts\\python.exe scripts\\p2_event_record_eligibility.py",
            ".\\.venv\\Scripts\\python.exe -m pytest tests/test_event_scenarios.py -q",
            ".\\.venv\\Scripts\\python.exe -m pytest tests/test_p2_record_date_eligibility.py -q",
            "```",
            "",
            "默认会重跑两次 pytest 并重写本目录与 `reports/synthetic_v2/tables/p2_event_*`；可用 `--skip-pytest` 仅做账本对账。",
            "`ledger.py` 修复前的最小复现与修复前观测值记录在 `reports/synthetic_v2/p2_record_date_eligibility.md` 及 `p2_event_bug_repro.csv`。",
            "",
        ]
    )
    (run_dir / "README.md").write_text(readme_text, encoding="utf-8", newline="\n")

    # Hash all generated artifacts (excluding the manifest itself).
    artifacts: dict[str, dict[str, Any]] = {}
    for path in sorted(run_dir.rglob("*")):
        if path.is_file() and path.name != "run_manifest.json":
            rel = str(path.relative_to(root_path)).replace("\\", "/")
            artifacts[rel] = _sha256_entry(path)
    for path in sorted(tables_dir.glob("p2_event_*")):
        if path.is_file():
            rel = str(path.relative_to(root_path)).replace("\\", "/")
            artifacts[rel] = _sha256_entry(path)
    manifest = {
        "schema_version": 1,
        "kind": "p2_event_record_eligibility_run",
        "generated_at": generated_at,
        "disclaimer": DISCLAIMER,
        "synthetic": True,
        "command": " ".join(sys.argv),
        "working_directory": str(ROOT),
        "python": sys.version.split()[0],
        "platform": sys.platform,
        "code": {
            "pre_fix_ledger_sha256": PRE_FIX_LEDGER_SHA256,
            "post_fix_ledger_sha256": post_ledger_sha,
            "pre_fix_code_fingerprint": PRE_FIX_CODE_FINGERPRINT,
            "post_fix_code_fingerprint": post_fingerprint,
        },
        "bug": checks_json["bug"],
        "exit_criteria": checks_json["exit_criteria"],
        "hand_checks": checks_json["hand_checks"],
        "ledger_probe_checks": checks_json["ledger_probe_checks"],
        "events01_baseline": baseline,
        "pytest": pytest_results,
        "fixture_counts": fixture_artifacts["manifest"]["counts"],
        "artifacts": artifacts,
    }
    write_json(run_dir / "run_manifest.json", manifest)
    return {
        "root": str(root_path),
        "run_dir": str(run_dir),
        "tables_dir": str(tables_dir),
        "ok": all_ok,
        "checks": f"{int(checks["passed"].sum())}/{len(checks)}",
        "probe_checks": f"{int(probe_checks["passed"].sum())}/{len(probe_checks)}",
        "events01": f"{baseline.get("n_passed")}/{baseline.get("n_checks")}",
        "pytest": {k: v.get("summary_line", v.get("status")) for k, v in pytest_results.items()},
        "bug_status": bug_status,
        "exit_code": 0 if (all_ok or allow_failures) else 1,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="P2.2 record-date eligibility fixture and reconciliation")
    parser.add_argument("--root", default=str(ROOT), help="project root for outputs (default: repository root)")
    parser.add_argument("--skip-pytest", action="store_true", help="do not run the two pytest suites")
    parser.add_argument("--allow-failures", action="store_true", help="exit 0 even when checks fail")
    args = parser.parse_args(argv)
    result = write_evidence(args.root, skip_pytest=args.skip_pytest, allow_failures=args.allow_failures)
    print(f"run_dir: {result['run_dir']}")
    print(f"hand_checks: {result['checks']}  probe_checks: {result['probe_checks']}  events01: {result['events01']}")
    print(f"pytest: {result['pytest']}")
    print(f"bug_status: {result['bug_status']}  exit_code: {result['exit_code']}")
    return int(result["exit_code"])


if __name__ == "__main__":
    raise SystemExit(main())

