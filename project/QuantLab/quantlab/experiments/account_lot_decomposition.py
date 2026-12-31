"""P1.3 account lot and minimum-commission decomposition (synthetic research).

Runs four continuous 100,000 CNY accounts on the same demo-clean-01 sim42 dev
D_lightgbm Top30 targets and the same 58 holding periods.  Only the trading unit
(buy_min / buy_step / sell_step = 100 or 1) and the minimum commission (CNY 5 or
0) change; the date-aware commission, stamp-duty and transfer-fee schedule is
the one documented in cost_accounts.FEE_TABLE.  No real data, broker or live
trading is involved.  The output is engineering and methodology evidence only.

Reference numbers from the task book are kept as comparison constants only;
they never enter the simulation or the metric calculations.
"""

from __future__ import annotations

import argparse
import copy
import math
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

import numpy as np
import pandas as pd

from ..artifacts import (
    PROJECT_ROOT,
    code_fingerprint,
    environment_info,
    git_info,
    sha256_file,
    utc_now_iso,
    write_json,
)
from ..backtest.engine import run_strategy
from ..backtest.fees import load_fee_schedule
from ..config import load_config
from ..data.ingest import load_snapshot
from ..portfolio.orders import round_buy_qty
from ..reporting.performance import (
    annualized_return_from_monthly,
    summarise_strategy,
    total_return_from_monthly,
)
from .cost_accounts import FEE_TABLE

INITIAL_CASH = 100_000.0
STRATEGY_ID = "D_lightgbm"
BASELINE_RUN = PROJECT_ROOT / "runs" / "demo-clean-01"
DEFAULT_OUT_DIR = PROJECT_ROOT / "runs" / "synthetic_v2" / "p1_3_accounts"
DEFAULT_REPORTS_DIR = PROJECT_ROOT / "reports" / "synthetic_v2"
PERIOD_YEARS = (2020, 2021, 2022, 2023, 2024)
FIG_NAME = "p1_3_account_lot_cash.png"

LEDGER_FILES = (
    "orders",
    "trades",
    "rejects",
    "cashflows",
    "nav_daily",
    "positions",
    "terminal_open",
    "open_equity_marks",
    "monthly_returns",
)

GROUPS: tuple[dict[str, Any], ...] = (
    {
        "group": "lot100_mincomm5",
        "lot": 100,
        "min_commission": 5.0,
        "label": "100-share board lot, CNY 5 minimum commission",
        "short_label": "100 sh / CNY 5",
    },
    {
        "group": "lot100_mincomm0",
        "lot": 100,
        "min_commission": 0.0,
        "label": "100-share board lot, no minimum commission",
        "short_label": "100 sh / CNY 0",
    },
    {
        "group": "lot1_mincomm5",
        "lot": 1,
        "min_commission": 5.0,
        "label": "1-share counterfactual lot, CNY 5 minimum commission",
        "short_label": "1 sh / CNY 5",
    },
    {
        "group": "lot1_mincomm0",
        "lot": 1,
        "min_commission": 0.0,
        "label": "1-share counterfactual lot, no minimum commission",
        "short_label": "1 sh / CNY 0",
    },
)
GROUP_KEYS = tuple(g["group"] for g in GROUPS)
GROUP_BY_KEY = {g["group"]: g for g in GROUPS}

# Reference values copied from the task book P1.3 table.  They are used only
# by reference_check(); the simulation never reads them.
REFERENCE_TABLE: dict[str, dict[str, float]] = {
    "lot100_mincomm5": {"annualized_return_pct": 14.65, "avg_cash_weight_pct": 33.32, "rebalance_avg_positions": 24.53},
    "lot100_mincomm0": {"annualized_return_pct": 16.49, "avg_cash_weight_pct": 32.13, "rebalance_avg_positions": 24.83},
    "lot1_mincomm5": {"annualized_return_pct": 21.13, "avg_cash_weight_pct": 0.22, "rebalance_avg_positions": 30.00},
    "lot1_mincomm0": {"annualized_return_pct": 23.28, "avg_cash_weight_pct": 0.32, "rebalance_avg_positions": 30.00},
}
REFERENCE_SOURCE = "task book P1.3 table (2026-12-28); S1.5 report and runs/s1_5/costs/summary.csv 100k row"
REFERENCE_S151_100K: tuple[dict[str, Any], ...] = (
    {"metric": "final_equity", "reference": 193626.59, "tolerance": 0.01, "unit": "CNY"},
    {"metric": "annualized_volatility_pct", "reference": 10.93, "tolerance": 0.005, "unit": "pct"},
    {"metric": "max_drawdown_pct", "reference": 13.10, "tolerance": 0.005, "unit": "pct"},
    {"metric": "total_fees", "reference": 10061.41, "tolerance": 0.01, "unit": "CNY"},
    {"metric": "total_commission", "reference": 7845.00, "tolerance": 0.01, "unit": "CNY"},
    {"metric": "total_stamp_duty", "reference": 2164.57, "tolerance": 0.01, "unit": "CNY"},
    {"metric": "total_transfer_fee", "reference": 51.84, "tolerance": 0.01, "unit": "CNY"},
    {"metric": "buy_notional", "reference": 2604504.0, "tolerance": 0.01, "unit": "CNY"},
    {"metric": "sell_notional", "reference": 2571914.0, "tolerance": 0.01, "unit": "CNY"},
    {"metric": "total_notional", "reference": 5176418.0, "tolerance": 0.01, "unit": "CNY"},
    {"metric": "effective_fee_bps", "reference": 19.44, "tolerance": 0.005, "unit": "bps"},
    {"metric": "n_fills", "reference": 1569, "tolerance": 0.0, "unit": "count"},
    {"metric": "n_min_commission_trades", "reference": 1569, "tolerance": 0.0, "unit": "count"},
    {"metric": "n_orders", "reference": 1569, "tolerance": 0.0, "unit": "count"},
)

# 2x2 effect definitions.  Weights map group -> multiplier on a summary metric.
EFFECT_DEFINITIONS: tuple[dict[str, Any], ...] = (
    {
        "effect_id": "lot_widen_at_mincomm5",
        "effect_kind": "effect",
        "definition": "Y(1 share, 5 CNY) - Y(100 shares, 5 CNY): relax lot at minimum commission 5",
        "weights": {"lot1_mincomm5": 1.0, "lot100_mincomm5": -1.0},
    },
    {
        "effect_id": "lot_widen_at_mincomm0",
        "effect_kind": "effect",
        "definition": "Y(1 share, 0 CNY) - Y(100 shares, 0 CNY): relax lot at minimum commission 0",
        "weights": {"lot1_mincomm0": 1.0, "lot100_mincomm0": -1.0},
    },
    {
        "effect_id": "remove_mincomm_at_lot100",
        "effect_kind": "effect",
        "definition": "Y(100 shares, 0 CNY) - Y(100 shares, 5 CNY): remove minimum commission at 100-share lot",
        "weights": {"lot100_mincomm0": 1.0, "lot100_mincomm5": -1.0},
    },
    {
        "effect_id": "remove_mincomm_at_lot1",
        "effect_kind": "effect",
        "definition": "Y(1 share, 0 CNY) - Y(1 share, 5 CNY): remove minimum commission at 1-share lot",
        "weights": {"lot1_mincomm0": 1.0, "lot1_mincomm5": -1.0},
    },
    {
        "effect_id": "interaction_did",
        "effect_kind": "interaction",
        "definition": "difference-in-differences = [Y(1,0)-Y(1,5)] - [Y(100,0)-Y(100,5)] = [Y(1,0)-Y(100,0)] - [Y(1,5)-Y(100,5)]",
        "weights": {"lot1_mincomm0": 1.0, "lot1_mincomm5": -1.0, "lot100_mincomm0": -1.0, "lot100_mincomm5": 1.0},
    },
    {
        "effect_id": "total_gap_lot1_mincomm0_minus_lot100_mincomm5",
        "effect_kind": "total",
        "definition": "Y(1 share, 0 CNY) - Y(100 shares, 5 CNY): total gap between corner cells",
        "weights": {"lot1_mincomm0": 1.0, "lot100_mincomm5": -1.0},
    },
    {
        "effect_id": "identity_lot_at_5_plus_remove_at_lot1_minus_total",
        "effect_kind": "identity_check",
        "definition": "E_lot(5) + E_commission(lot=1) - total gap; algebraically zero",
        "weights": {},
    },
    {
        "effect_id": "identity_lot_at_0_plus_remove_at_lot100_minus_total",
        "effect_kind": "identity_check",
        "definition": "E_lot(0) + E_commission(lot=100) - total gap; algebraically zero",
        "weights": {},
    },
    {
        "effect_id": "mechanical_sum_lot_at_5_plus_remove_at_lot100_minus_total",
        "effect_kind": "identity_check",
        "definition": "naive sum E_lot(5)+E_commission(lot=100) minus total gap = -interaction_did",
        "weights": {},
    },
)

EFFECT_METRICS: tuple[dict[str, Any], ...] = (
    {"metric": "annualized_return_pp", "field": "annualized_return", "scale": 100.0, "unit": "percentage_points"},
    {"metric": "annualized_gross_return_pp", "field": "annualized_gross_return", "scale": 100.0, "unit": "percentage_points"},
    {"metric": "average_daily_cash_weight_pp", "field": "avg_cash_weight", "scale": 100.0, "unit": "percentage_points"},
    {"metric": "rebalance_close_cash_weight_pp", "field": "avg_cash_weight_at_rebalance", "scale": 100.0, "unit": "percentage_points"},
    {"metric": "annualized_volatility_pp", "field": "annualized_volatility", "scale": 100.0, "unit": "percentage_points"},
    {"metric": "max_drawdown_pp", "field": "max_drawdown", "scale": 100.0, "unit": "percentage_points"},
    {"metric": "sharpe_ratio", "field": "sharpe_ratio", "scale": 1.0, "unit": "ratio"},
    {"metric": "final_equity_cny", "field": "final_equity", "scale": 1.0, "unit": "CNY"},
    {"metric": "total_fees_cny", "field": "total_fees", "scale": 1.0, "unit": "CNY"},
    {"metric": "effective_fee_bps", "field": "effective_fee_bps", "scale": 1.0, "unit": "bps"},
    {"metric": "rebalance_avg_positions", "field": "rebalance_avg_positions", "scale": 1.0, "unit": "count"},
    {"metric": "mean_abs_weight_dev_realized_pp", "field": "mean_abs_weight_dev_realized", "scale": 100.0, "unit": "percentage_points"},
    {"metric": "n_targets_not_held", "field": "n_targets_not_held", "scale": 1.0, "unit": "target_periods"},
)


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def _round_cent_half_up(value: float) -> float:
    out = float(Decimal(repr(float(value))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
    return 0.0 if out == 0 else out


def _abs_max(values: Iterable[float]) -> float:
    arr = np.asarray(list(values), dtype=float)
    arr = arr[np.isfinite(arr)]
    if arr.size == 0:
        return 0.0
    return float(np.abs(arr).max())


def _to_dt(series: pd.Series) -> pd.Series:
    out = pd.to_datetime(series, errors="coerce")
    if getattr(out.dt, "tz", None) is not None:
        out = out.dt.tz_convert("Asia/Shanghai").dt.tz_localize(None)
    return out.dt.normalize()


def _write_csv(df: pd.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path, index=False, encoding="utf-8", date_format="%Y-%m-%d")


def _add_sample(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    if "sample" not in out.columns:
        out.insert(0, "sample", "dev")
    return out


def _file_rel(path: Path) -> str:
    try:
        return path.resolve().relative_to(PROJECT_ROOT.resolve()).as_posix()
    except Exception:
        return path.as_posix()


def _sha_or_empty(path: Path) -> str:
    return sha256_file(path) if path.exists() else ""


def _text(value: Any) -> str:
    if value is None:
        return ""
    try:
        if pd.isna(value):
            return ""
    except Exception:
        pass
    return str(value)


# ---------------------------------------------------------------------------
# Inputs, lot override and fee table
# ---------------------------------------------------------------------------


def load_experiment(base_run: str | Path | None = None, config_path: str | Path | None = None) -> dict[str, Any]:
    base = Path(base_run) if base_run is not None else BASELINE_RUN
    if not base.is_absolute():
        base = PROJECT_ROOT / base
    cfg_path = Path(config_path) if config_path is not None else PROJECT_ROOT / "configs" / "demo.toml"
    if not cfg_path.is_absolute():
        cfg_path = PROJECT_ROOT / cfg_path
    targets_path = base / "audit" / "strategy_targets.parquet"
    schedule_path = base / "audit" / "schedule.csv"
    if not targets_path.exists():
        raise FileNotFoundError("baseline targets not found: " + str(targets_path))
    if not schedule_path.exists():
        raise FileNotFoundError("baseline schedule not found: " + str(schedule_path))
    cfg = load_config(str(cfg_path))
    schedule_all = pd.read_csv(schedule_path)
    schedule_all["signal_date"] = _to_dt(schedule_all["signal_date"])
    for col in ("entry_date", "next_signal_date", "next_entry_date"):
        if col in schedule_all.columns:
            schedule_all[col] = _to_dt(schedule_all[col])
    schedule = schedule_all.loc[schedule_all["signal_date"].dt.year.isin(list(PERIOD_YEARS))].copy().reset_index(drop=True)
    targets_all = pd.read_parquet(targets_path)
    targets_all["signal_date"] = _to_dt(targets_all["signal_date"])
    targets = targets_all.loc[
        (targets_all["sample"] == "dev") & (targets_all["strategy_id"] == STRATEGY_ID)
    ].copy()
    targets = targets.loc[targets["signal_date"].isin(set(schedule["signal_date"]))].copy()
    targets = targets.drop(columns=["strategy_id", "sample"], errors="ignore")
    targets["symbol"] = targets["symbol"].astype(str)
    targets = targets.sort_values(["signal_date", "symbol"], kind="mergesort").reset_index(drop=True)
    if len(schedule) == 0:
        raise ValueError("no schedule rows in the selected signal years")
    if len(targets) == 0:
        raise ValueError("no D_lightgbm dev targets for the selected schedule")
    tables = load_snapshot("synthetic", "sim42", date_cutoff=cfg["dev_end"], config=cfg)
    bars = tables["bars"].copy()
    bars["date"] = _to_dt(bars["date"])
    bars["symbol"] = bars["symbol"].astype(str)
    bars["open"] = pd.to_numeric(bars["open"], errors="coerce")
    bars["close"] = pd.to_numeric(bars["close"], errors="coerce")
    market = {
        "bars": bars,
        "security_rules": tables["security_rules"].copy(),
        "events": tables["events"].copy(),
        "calendar": tables["calendar"].copy(),
    }
    return {
        "base_run": base,
        "config_path": cfg_path,
        "config": cfg,
        "schedule": schedule,
        "targets": targets,
        "bars": bars,
        "market": market,
        "tables": tables,
        "targets_path": targets_path,
        "schedule_path": schedule_path,
    }


def override_lot_rules(rules: pd.DataFrame, lot: int) -> pd.DataFrame:
    """Set buy_min, buy_step and sell_step on every dated as-of rule row."""
    out = rules.copy()
    for col in ("buy_min", "buy_step", "sell_step"):
        if col not in out.columns:
            raise ValueError("security_rules missing column " + col)
        out[col] = int(lot)
    return out


def build_fee_table(min_commission: float) -> dict[str, Any]:
    table = copy.deepcopy(FEE_TABLE)
    table["min_commission"] = float(min_commission)
    table["enabled"] = True
    return table


def run_group_account(group_spec: Mapping[str, Any], inputs: Mapping[str, Any]) -> dict[str, Any]:
    market = dict(inputs["market"])
    market["security_rules"] = override_lot_rules(inputs["market"]["security_rules"], int(group_spec["lot"]))
    cfg = copy.deepcopy(inputs["config"])
    cfg["fees"] = build_fee_table(float(group_spec["min_commission"]))
    return run_strategy(
        inputs["schedule"],
        inputs["targets"],
        market,
        cfg,
        strategy_id=STRATEGY_ID,
        initial_cash=INITIAL_CASH,
    )


def build_target_audit(
    *,
    schedule: pd.DataFrame,
    targets: pd.DataFrame,
    bars: pd.DataFrame,
    result: Mapping[str, Any],
    group: str,
    lot: int,
    min_commission: float,
) -> pd.DataFrame:
    """Recompute target quantities for every target-period and join the ledger."""
    nav = result["nav_daily"].copy()
    nav["date"] = _to_dt(nav["date"])
    nav_index = nav.set_index("date")
    pos = result["positions"].copy()
    pos["date"] = _to_dt(pos["date"])
    pos_maps: dict[pd.Timestamp, dict[str, float]] = {}
    if len(pos):
        for day, grp in pos.groupby("date", sort=False):
            pos_maps[pd.Timestamp(day)] = {str(s): float(q) for s, q in zip(grp["symbol"], grp["qty"])}
    orders = result["orders"]
    order_map: dict[tuple[pd.Timestamp, str], dict[str, Any]] = {}
    if len(orders):
        for rec in orders.to_dict("records"):
            key = (pd.Timestamp(rec["signal_date"]), str(rec["symbol"]))
            if key in order_map:
                raise ValueError("duplicate order for signal/symbol: " + str(key))
            order_map[key] = rec
    trades = result["trades"]
    trade_by_order: dict[str, dict[str, Any]] = {}
    if len(trades):
        for rec in trades.to_dict("records"):
            oid = str(rec["order_id"])
            if oid in trade_by_order:
                raise ValueError("more than one trade for order " + oid)
            trade_by_order[oid] = rec
    close_map = {
        (pd.Timestamp(d), str(s)): float(p)
        for d, s, p in bars[["date", "symbol", "close"]].itertuples(index=False)
    }
    rows: list[dict[str, Any]] = []
    for srow in schedule.itertuples(index=False):
        sig = pd.Timestamp(srow.signal_date)
        entry = pd.Timestamp(srow.entry_date)
        if sig not in nav_index.index:
            raise ValueError("signal date missing from nav_daily: " + str(sig.date()))
        sig_eq = float(nav_index.loc[sig, "equity"])
        tg = targets.loc[targets["signal_date"] == sig]
        sig_pos = pos_maps.get(sig, {})
        entry_pos = pos_maps.get(entry, {})
        for trow in tg.itertuples(index=False):
            sym = str(trow.symbol)
            tw = float(trow.target_weight)
            px = close_map[(sig, sym)]
            raw = tw * sig_eq / px
            tq = int(round_buy_qty(raw, int(lot), int(lot)))
            cur = float(sig_pos.get(sym, 0.0))
            qa = float(entry_pos.get(sym, 0.0))
            o = order_map.get((sig, sym))
            if o is not None:
                if int(round(float(o["target_qty"]))) != tq:
                    raise AssertionError("target_qty mismatch for " + sym + " " + str(sig.date()))
                if abs(float(o["current_qty"]) - cur) > 1e-9:
                    raise AssertionError("current_qty mismatch for " + sym + " " + str(sig.date()))
            trade = trade_by_order.get(str(o["order_id"])) if o is not None else None
            side = str(o["side"]) if o is not None else None
            status = str(o["status"]) if o is not None else None
            cls = classify_target_period(
                target_qty=tq,
                qty_after=qa,
                order_present=o is not None,
                side=side,
                status=status,
            )
            rows.append(
                {
                    "group": group,
                    "lot": int(lot),
                    "min_commission": float(min_commission),
                    "signal_date": sig,
                    "entry_date": entry,
                    "symbol": sym,
                    "target_weight": tw,
                    "signal_close": px,
                    "signal_equity": sig_eq,
                    "raw_qty": float(raw),
                    "target_qty": int(tq),
                    "current_qty": cur,
                    "order_present": o is not None,
                    "order_id": None if o is None else str(o["order_id"]),
                    "side": side,
                    "priority": None if o is None else float(o["priority"]),
                    "requested_qty": None if o is None else float(o["requested_qty"]),
                    "filled_qty": None if o is None else float(o["filled_qty"]),
                    "rejected_qty": None if o is None else float(o["rejected_qty"]),
                    "order_status": status,
                    "reject_reason": _text(o["reason"]) if o is not None else "",
                    "fill_price": np.nan if trade is None else float(trade["fill_price"]),
                    "notional": 0.0 if trade is None else float(trade["notional"]),
                    "commission": 0.0 if trade is None else float(trade["commission"]),
                    "stamp_duty": 0.0 if trade is None else float(trade["stamp_duty"]),
                    "transfer_fee": 0.0 if trade is None else float(trade["transfer_fee"]),
                    "fee": 0.0 if trade is None else float(trade["fee"]),
                    "trade_id": None if trade is None else str(trade["trade_id"]),
                    "qty_after": qa,
                    "held_after": bool(qa > 0),
                    "target_not_held": bool(qa <= 0),
                    "underfilled_held": bool(qa > 0 and qa < tq),
                    "classification": cls,
                }
            )
    audit = pd.DataFrame(rows)
    audit = audit.sort_values(["signal_date", "symbol"], kind="mergesort").reset_index(drop=True)
    return audit


def classify_target_period(
    *,
    target_qty: int,
    qty_after: float,
    order_present: bool,
    side: str | None,
    status: str | None,
) -> str:
    """Classify one target-period from ledger evidence only.

    Categories separate a target that was never ordered because the rounded
    target quantity is zero from a target whose submitted buy order was fully
    or partly rejected for cash, and from a held target that was underfilled
    at the rounded target.
    """
    tq = int(target_qty)
    held = float(qty_after) > 1e-9
    if not held:
        if tq == 0:
            if order_present:
                return "not_held_lot_rounding_zero_exit_order"
            return "not_held_lot_rounding_zero_no_order"
        if order_present and side == "buy" and status == "rejected":
            return "not_held_buy_order_rejected"
        return "not_held_other"
    if float(qty_after) < tq - 1e-9:
        if order_present and side == "buy" and status == "partial":
            return "held_underfilled_partial_fill"
        if order_present and side == "buy" and status == "rejected":
            return "held_underfilled_buy_rejected"
        return "held_underfilled_other"
    return "held_at_rounded_target"


def build_weight_deviation(
    *,
    audit: pd.DataFrame,
    positions: pd.DataFrame,
    nav: pd.DataFrame,
    schedule: pd.DataFrame,
    group: str,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Planned (signal-close) and realized (entry-close) target weight deviation."""
    pos = positions.copy()
    pos["date"] = _to_dt(pos["date"])
    nav_d = nav.copy()
    nav_d["date"] = _to_dt(nav_d["date"])
    nav_index = nav_d.set_index("date")
    pos_maps: dict[pd.Timestamp, pd.DataFrame] = {}
    if len(pos):
        for day, grp in pos.groupby("date", sort=False):
            pos_maps[pd.Timestamp(day)] = grp.set_index("symbol")
    rows: list[dict[str, Any]] = []
    for srow in schedule.itertuples(index=False):
        sig = pd.Timestamp(srow.signal_date)
        entry = pd.Timestamp(srow.entry_date)
        a = audit.loc[audit["signal_date"] == sig].copy()
        eq_entry = float(nav_index.loc[entry, "equity"])
        p = pos_maps.get(entry)
        actual_all: dict[str, float] = {}
        if p is not None and len(p):
            for sym, mv in zip(p.index, p["market_value"]):
                actual_all[str(sym)] = float(mv) / eq_entry
        target_set = set(a["symbol"].astype(str))
        planned = a["target_qty"].astype(float) * a["signal_close"].astype(float) / a["signal_equity"].astype(float)
        realized = pd.Series([actual_all.get(str(s), 0.0) for s in a["symbol"]], index=a.index, dtype=float)
        target_w = a["target_weight"].astype(float)
        nontarget_weight = float(sum(v for s, v in actual_all.items() if s not in target_set))
        actual_sum_targets = float(realized.sum())
        cash_weight = float(nav_index.loc[entry, "cash"]) / eq_entry
        receivable_weight = float(nav_index.loc[entry, "receivable"]) / eq_entry
        identity_error = abs(actual_sum_targets + nontarget_weight + cash_weight + receivable_weight - 1.0)
        rows.append(
            {
                "group": group,
                "signal_date": sig,
                "entry_date": entry,
                "n_targets": int(len(a)),
                "n_targets_held": int(a["held_after"].sum()),
                "n_targets_not_held": int(a["target_not_held"].sum()),
                "n_targets_zero_target_qty": int((a["target_qty"] == 0).sum()),
                "n_positions": int(len(actual_all)),
                "n_nontarget_positions": int(len([s for s in actual_all if s not in target_set])),
                "target_weight_sum": float(target_w.sum()),
                "planned_weight_sum": float(planned.sum()),
                "actual_weight_sum_targets": actual_sum_targets,
                "actual_weight_sum_all": float(sum(actual_all.values())),
                "nontarget_weight": nontarget_weight,
                "cash_weight": cash_weight,
                "receivable_weight": receivable_weight,
                "weight_identity_error": identity_error,
                "mean_abs_dev_planned": float((planned - target_w).abs().mean()),
                "max_abs_dev_planned": float((planned - target_w).abs().max()),
                "sum_abs_dev_planned": float((planned - target_w).abs().sum()),
                "mean_abs_dev_realized": float((realized - target_w).abs().mean()),
                "max_abs_dev_realized": float((realized - target_w).abs().max()),
                "sum_abs_dev_realized": float((realized - target_w).abs().sum()),
                "mean_signed_dev_realized": float((realized - target_w).mean()),
                "mean_abs_dev_gap": float((realized - planned).abs().mean()),
            }
        )
    df = pd.DataFrame(rows)
    summary = {
        "mean_abs_weight_dev_planned": float(df["mean_abs_dev_planned"].mean()),
        "mean_abs_weight_dev_realized": float(df["mean_abs_dev_realized"].mean()),
        "mean_abs_weight_dev_gap": float(df["mean_abs_dev_gap"].mean()),
        "max_abs_weight_dev_realized": float(df["max_abs_dev_realized"].max()),
        "mean_cash_weight_at_rebalance": float(df["cash_weight"].mean()),
        "mean_actual_weight_sum_targets": float(df["actual_weight_sum_targets"].mean()),
        "mean_nontarget_weight": float(df["nontarget_weight"].mean()),
        "max_weight_identity_error": float(df["weight_identity_error"].max()),
        "mean_n_targets_held": float(df["n_targets_held"].mean()),
        "mean_n_targets_not_held": float(df["n_targets_not_held"].mean()),
    }
    return df, summary


# ---------------------------------------------------------------------------
# Account summary metrics
# ---------------------------------------------------------------------------


def _sum_col(df: pd.DataFrame, col: str) -> float:
    if len(df) == 0 or col not in df.columns:
        return 0.0
    return float(pd.to_numeric(df[col], errors="coerce").fillna(0.0).sum())


def _mean_col(df: pd.DataFrame, col: str) -> float:
    if len(df) == 0 or col not in df.columns:
        return float("nan")
    return float(pd.to_numeric(df[col], errors="coerce").mean())


def summarise_group_account(
    *,
    group_spec: Mapping[str, Any],
    result: Mapping[str, Any],
    audit: pd.DataFrame,
    weight_summary: Mapping[str, Any],
    schedule: pd.DataFrame,
) -> dict[str, Any]:
    group = str(group_spec["group"])
    nav = result["nav_daily"].copy()
    nav["date"] = _to_dt(nav["date"])
    nav = nav.sort_values("date", kind="mergesort").reset_index(drop=True)
    open_rows = result["open_equity_marks"].copy()
    open_rows["date"] = _to_dt(open_rows["date"])
    monthly = result["monthly_returns"].copy()
    trades = result["trades"].copy()
    orders = result["orders"].copy()
    rejects = result["rejects"].copy()
    terminal = result["terminal_open"].iloc[0]
    sm = summarise_strategy(
        sample="dev",
        strategy_id=STRATEGY_ID,
        monthly_returns=monthly,
        nav_daily=nav,
        benchmark_returns=None,
        annual_rf=0.0,
        trading_days=252,
    )
    gross_ann = annualized_return_from_monthly(monthly["gross_return"])
    gross_total = total_return_from_monthly(monthly["gross_return"])
    cash_w = nav["cash"] / nav["equity"]
    first_signal = pd.Timestamp(result["info"]["first_signal_date"])
    ex_pre = cash_w.loc[nav["date"] != first_signal]
    is_rb = nav["is_rebalance"].astype(bool)
    rb_pos = nav.loc[is_rb, "n_positions"]
    open_entry = open_rows.loc[open_rows["is_entry"].astype(bool)]
    buy_trades = trades.loc[trades["side"] == "buy"] if len(trades) else trades
    sell_trades = trades.loc[trades["side"] == "sell"] if len(trades) else trades
    buy_orders = orders.loc[orders["side"] == "buy"] if len(orders) else orders
    sell_orders = orders.loc[orders["side"] == "sell"] if len(orders) else orders
    total_notional = _sum_col(trades, "notional")
    buy_notional = _sum_col(buy_trades, "notional")
    sell_notional = _sum_col(sell_trades, "notional")
    total_fees = _sum_col(trades, "fee")
    total_commission = _sum_col(trades, "commission")
    total_stamp = _sum_col(trades, "stamp_duty")
    total_transfer = _sum_col(trades, "transfer_fee")
    status_counts = orders["status"].value_counts().to_dict() if len(orders) else {}
    comm = pd.to_numeric(trades["commission"], errors="coerce") if len(trades) else pd.Series(dtype=float)
    comm_rounded = comm.round(2)
    n_min_comm = int((comm_rounded == 5.0).sum())
    n_comm_lt_5 = int((comm_rounded < 5.0 - 1e-9).sum())
    n_comm_zero = int((comm_rounded == 0.0).sum())
    n_below_20k = int((pd.to_numeric(trades["notional"], errors="coerce") < 20000.0).sum()) if len(trades) else 0
    cls_counts = audit["classification"].value_counts().to_dict()
    n_target_periods = int(len(audit))
    n_targets_held = int(audit["held_after"].sum())
    n_targets_not_held = int(audit["target_not_held"].sum())
    n_underfilled = int(audit["underfilled_held"].sum())
    rj = rejects.copy()
    if len(rj):
        rj = rj.merge(orders[["order_id", "status"]], on="order_id", how="left", suffixes=("", "_order"))
        full_rej = float(pd.to_numeric(rj.loc[rj["status"] == "rejected", "rejected_qty"], errors="coerce").fillna(0.0).sum())
        partial_rej = float(pd.to_numeric(rj.loc[rj["status"] == "partial", "rejected_qty"], errors="coerce").fillna(0.0).sum())
    else:
        full_rej = 0.0
        partial_rej = 0.0
    buy_req_qty = _sum_col(buy_orders, "requested_qty")
    buy_fill_qty = _sum_col(buy_orders, "filled_qty")
    sell_req_qty = _sum_col(sell_orders, "requested_qty")
    sell_fill_qty = _sum_col(sell_orders, "filled_qty")
    row = {
        "group": group,
        "label": str(group_spec["label"]),
        "lot": int(group_spec["lot"]),
        "min_commission": float(group_spec["min_commission"]),
        "initial_cash": INITIAL_CASH,
        "n_periods": int(len(schedule)),
        "n_months": int(len(monthly)),
        "n_days": int(len(nav)),
        "n_rebalance_periods": int(is_rb.sum()),
        "first_signal_date": pd.Timestamp(result["info"]["first_signal_date"]),
        "first_entry_date": pd.Timestamp(result["info"]["first_entry_date"]),
        "terminal_date": pd.Timestamp(result["info"]["terminal_date"]),
        "fee_model": str(result["info"]["fee_model"]),
        "fee_min_commission": float(result["info"]["fee_schedule"]["min_commission"]) if result["info"].get("fee_schedule") else np.nan,
        "final_equity": float(terminal["equity"]),
        "final_nav": float(terminal["nav"]),
        "total_return": float(sm["total_return"]),
        "annualized_return": float(sm["annualized_return"]),
        "annualized_gross_return": float(gross_ann),
        "total_return_gross": float(gross_total),
        "annualized_fee_drag": float(gross_ann - sm["annualized_return"]),
        "annualized_volatility": float(sm["annualized_volatility"]),
        "sharpe_ratio": float(sm["sharpe_ratio"]),
        "max_drawdown": float(sm["max_drawdown"]),
        "mean_turnover_one_way": float(sm["mean_turnover_one_way"]),
        "mean_monthly_return": float(sm["mean_monthly_return"]),
        "monthly_win_rate": float(sm["monthly_win_rate"]),
        "total_fees": total_fees,
        "total_commission": total_commission,
        "total_stamp_duty": total_stamp,
        "total_transfer_fee": total_transfer,
        "commission_share_of_fees": total_commission / total_fees if total_fees > 0 else np.nan,
        "stamp_duty_share_of_fees": total_stamp / total_fees if total_fees > 0 else np.nan,
        "transfer_fee_share_of_fees": total_transfer / total_fees if total_fees > 0 else np.nan,
        "buy_notional": buy_notional,
        "sell_notional": sell_notional,
        "total_notional": total_notional,
        "effective_fee_bps": total_fees / total_notional * 10000.0 if total_notional > 0 else np.nan,
        "effective_commission_bps": total_commission / total_notional * 10000.0 if total_notional > 0 else np.nan,
        "effective_stamp_duty_sell_bps": total_stamp / sell_notional * 10000.0 if sell_notional > 0 else np.nan,
        "effective_transfer_bps": total_transfer / total_notional * 10000.0 if total_notional > 0 else np.nan,
        "buy_fee_bps": _sum_col(buy_trades, "fee") / buy_notional * 10000.0 if buy_notional > 0 else np.nan,
        "sell_fee_bps": _sum_col(sell_trades, "fee") / sell_notional * 10000.0 if sell_notional > 0 else np.nan,
        "avg_cash_weight": float(cash_w.mean()),
        "avg_cash_weight_ex_preentry": float(ex_pre.mean()),
        "median_cash_weight": float(cash_w.median()),
        "max_cash_weight": float(cash_w.max()),
        "min_cash_weight": float(cash_w.min()),
        "max_cash_weight_ex_preentry": float(ex_pre.max()),
        "rebalance_avg_positions": float(rb_pos.mean()),
        "rebalance_min_positions": int(rb_pos.min()),
        "rebalance_max_positions": int(rb_pos.max()),
        "rebalance_avg_positions_open_pretrade": float(open_entry["n_positions"].mean()),
        "daily_avg_positions": float(nav["n_positions"].mean()),
        "avg_cash_weight_at_rebalance": float(weight_summary["mean_cash_weight_at_rebalance"]),
        "mean_abs_weight_dev_planned": float(weight_summary["mean_abs_weight_dev_planned"]),
        "mean_abs_weight_dev_realized": float(weight_summary["mean_abs_weight_dev_realized"]),
        "mean_abs_weight_dev_gap": float(weight_summary["mean_abs_weight_dev_gap"]),
        "max_abs_weight_dev_realized": float(weight_summary["max_abs_weight_dev_realized"]),
        "mean_actual_weight_sum_targets": float(weight_summary["mean_actual_weight_sum_targets"]),
        "mean_nontarget_weight": float(weight_summary["mean_nontarget_weight"]),
        "max_weight_identity_error": float(weight_summary["max_weight_identity_error"]),
        "n_orders": int(len(orders)),
        "n_fills": int(len(trades)),
        "n_buy_orders": int(len(buy_orders)),
        "n_sell_orders": int(len(sell_orders)),
        "n_buy_fills": int(len(buy_trades)),
        "n_sell_fills": int(len(sell_trades)),
        "n_orders_filled": int(status_counts.get("filled", 0)),
        "n_partial_orders": int(status_counts.get("partial", 0)),
        "n_rejected_orders": int(status_counts.get("rejected", 0)),
        "n_buy_orders_filled": int(((buy_orders["status"] == "filled").sum()) if len(buy_orders) else 0),
        "n_buy_orders_partial": int(((buy_orders["status"] == "partial").sum()) if len(buy_orders) else 0),
        "n_buy_orders_rejected": int(((buy_orders["status"] == "rejected").sum()) if len(buy_orders) else 0),
        "n_sell_orders_filled": int(((sell_orders["status"] == "filled").sum()) if len(sell_orders) else 0),
        "n_reject_rows": int(len(rejects)),
        "n_reject_rows_buy": int((rejects["side"] == "buy").sum()) if len(rejects) else 0,
        "rejected_shares_total": _sum_col(rejects, "rejected_qty"),
        "rejected_shares_full_rejection": full_rej,
        "rejected_shares_partial_remainder": partial_rej,
        "buy_requested_qty": buy_req_qty,
        "buy_filled_qty": buy_fill_qty,
        "buy_fill_rate_qty": buy_fill_qty / buy_req_qty if buy_req_qty > 0 else np.nan,
        "sell_requested_qty": sell_req_qty,
        "sell_filled_qty": sell_fill_qty,
        "n_min_commission_trades": n_min_comm,
        "min_commission_share": n_min_comm / len(trades) if len(trades) else np.nan,
        "n_trades_commission_lt_5": n_comm_lt_5,
        "n_zero_commission_trades": n_comm_zero,
        "n_trades_below_20k": n_below_20k,
        "share_trades_below_20k": n_below_20k / len(trades) if len(trades) else np.nan,
        "n_target_periods": n_target_periods,
        "n_targets_per_period_mean": float(audit.groupby("signal_date").size().mean()),
        "n_targets_held": n_targets_held,
        "n_targets_not_held": n_targets_not_held,
        "share_targets_held": n_targets_held / n_target_periods if n_target_periods else np.nan,
        "n_underfilled_held_target_periods": n_underfilled,
        "n_target_qty_zero": int((audit["target_qty"] == 0).sum()),
        "n_not_held_lot_rounding_zero_no_order": int(cls_counts.get("not_held_lot_rounding_zero_no_order", 0)),
        "n_not_held_lot_rounding_zero_exit_order": int(cls_counts.get("not_held_lot_rounding_zero_exit_order", 0)),
        "n_not_held_buy_order_rejected": int(cls_counts.get("not_held_buy_order_rejected", 0)),
        "n_not_held_other": int(cls_counts.get("not_held_other", 0)),
        "n_held_underfilled_partial_fill": int(cls_counts.get("held_underfilled_partial_fill", 0)),
        "n_held_underfilled_buy_rejected": int(cls_counts.get("held_underfilled_buy_rejected", 0)),
        "n_held_underfilled_other": int(cls_counts.get("held_underfilled_other", 0)),
        "n_held_at_rounded_target": int(cls_counts.get("held_at_rounded_target", 0)),
        "sum_fee_drag": float(pd.to_numeric(monthly["fee_drag"], errors="coerce").sum()),
    }
    return row


# ---------------------------------------------------------------------------
# Effects, interaction and single-path sensitivity
# ---------------------------------------------------------------------------


def build_effects_table(summary: pd.DataFrame) -> pd.DataFrame:
    idx = summary.set_index("group")
    per_metric: dict[str, dict[str, float]] = {}
    for mdef in EFFECT_METRICS:
        field = str(mdef["field"])
        scale = float(mdef["scale"])
        vals: dict[str, float] = {}
        for eff in EFFECT_DEFINITIONS:
            if eff["effect_kind"] == "identity_check":
                continue
            total = 0.0
            for g, w in eff["weights"].items():
                total += float(w) * float(idx.loc[g, field])
            vals[str(eff["effect_id"])] = total * scale
        total_gap = vals["total_gap_lot1_mincomm0_minus_lot100_mincomm5"]
        vals["identity_lot_at_5_plus_remove_at_lot1_minus_total"] = (
            vals["lot_widen_at_mincomm5"] + vals["remove_mincomm_at_lot1"] - total_gap
        )
        vals["identity_lot_at_0_plus_remove_at_lot100_minus_total"] = (
            vals["lot_widen_at_mincomm0"] + vals["remove_mincomm_at_lot100"] - total_gap
        )
        vals["mechanical_sum_lot_at_5_plus_remove_at_lot100_minus_total"] = (
            vals["lot_widen_at_mincomm5"] + vals["remove_mincomm_at_lot100"] - total_gap
        )
        per_metric[str(mdef["metric"])] = vals
    rows: list[dict[str, Any]] = []
    for eff in EFFECT_DEFINITIONS:
        eid = str(eff["effect_id"])
        for mdef in EFFECT_METRICS:
            metric = str(mdef["metric"])
            rows.append(
                {
                    "effect_id": eid,
                    "effect_kind": str(eff["effect_kind"]),
                    "definition": str(eff["definition"]),
                    "metric": metric,
                    "value": float(per_metric[metric][eid]),
                    "unit": str(mdef["unit"]),
                    "note": (
                        "single deterministic path; no sampling error" if eff["effect_kind"] in ("effect", "interaction", "total")
                        else "algebraic identity; expected 0 up to floating tolerance"
                    ),
                }
            )
    return pd.DataFrame(rows)


def build_2x2_table(summary: pd.DataFrame) -> pd.DataFrame:
    idx = summary.set_index("group")
    fields = (
        ("annualized_return_pct", "annualized_return", 100.0),
        ("annualized_gross_return_pct", "annualized_gross_return", 100.0),
        ("annualized_fee_drag_pp", "annualized_fee_drag", 100.0),
        ("annualized_volatility_pct", "annualized_volatility", 100.0),
        ("max_drawdown_pct", "max_drawdown", 100.0),
        ("sharpe_ratio", "sharpe_ratio", 1.0),
        ("final_equity_cny", "final_equity", 1.0),
        ("total_fees_cny", "total_fees", 1.0),
        ("effective_fee_bps", "effective_fee_bps", 1.0),
        ("avg_cash_weight_pct", "avg_cash_weight", 100.0),
        ("rebalance_avg_positions", "rebalance_avg_positions", 1.0),
        ("rebalance_avg_positions_open_pretrade", "rebalance_avg_positions_open_pretrade", 1.0),
        ("mean_abs_weight_dev_planned_pct", "mean_abs_weight_dev_planned", 100.0),
        ("mean_abs_weight_dev_realized_pct", "mean_abs_weight_dev_realized", 100.0),
        ("n_targets_not_held", "n_targets_not_held", 1.0),
        ("n_rejected_orders", "n_rejected_orders", 1.0),
        ("n_partial_orders", "n_partial_orders", 1.0),
    )
    rows: list[dict[str, Any]] = []
    for label, field, scale in fields:
        row: dict[str, Any] = {"metric": label}
        for g in GROUP_KEYS:
            row[g] = float(idx.loc[g, field]) * scale
        rows.append(row)
    return pd.DataFrame(rows)


def build_path_sensitivity_table(summary: pd.DataFrame) -> pd.DataFrame:
    """First-order cash-weight sensitivity to a hypothetical asset return level.

    These are analytical illustrations, not reruns.  They use each group s
    realized average daily cash weight and assume cash earns zero and the
    invested portfolio earns the quoted annual return.  Compounding, changing
    weights, fees, lot rounding and selection changes are ignored.
    """
    idx = summary.set_index("group")
    w = {g: float(idx.loc[g, "avg_cash_weight"]) for g in GROUP_KEYS}
    assumptions = (-0.30, -0.20, -0.10, 0.0, 0.10, 0.20, 0.30)
    note = (
        "first-order analytical sensitivity using realized average daily cash weight; "
        "cash earns 0; not a rerun; ignores compounding, time-varying weights, fees, "
        "lot rounding and selection changes"
    )
    rows: list[dict[str, Any]] = []
    for r in assumptions:
        for g in GROUP_KEYS:
            rows.append({
                "annual_asset_return_assumption": r,
                "assumption_pct": r * 100.0,
                "metric": "first_order_cash_drag_by_group",
                "group_or_effect": g,
                "value_pp": w[g] * r * 100.0,
                "formula": "avg_cash_weight * r * 100",
                "note": note,
            })
        lot5 = (w["lot100_mincomm5"] - w["lot1_mincomm5"]) * r * 100.0
        lot0 = (w["lot100_mincomm0"] - w["lot1_mincomm0"]) * r * 100.0
        rem100 = (w["lot100_mincomm5"] - w["lot100_mincomm0"]) * r * 100.0
        rem1 = (w["lot1_mincomm5"] - w["lot1_mincomm0"]) * r * 100.0
        inter = lot0 - lot5
        total = lot5 + rem1
        rows.append({
            "annual_asset_return_assumption": r,
            "assumption_pct": r * 100.0,
            "metric": "lot_effect_at_mincomm5_cash_first_order",
            "group_or_effect": "lot1_mincomm5 - lot100_mincomm5",
            "value_pp": lot5,
            "formula": "(w(lot100_mincomm5) - w(lot1_mincomm5)) * r * 100",
            "note": note,
        })
        rows.append({
            "annual_asset_return_assumption": r,
            "assumption_pct": r * 100.0,
            "metric": "lot_effect_at_mincomm0_cash_first_order",
            "group_or_effect": "lot1_mincomm0 - lot100_mincomm0",
            "value_pp": lot0,
            "formula": "(w(lot100_mincomm0) - w(lot1_mincomm0)) * r * 100",
            "note": note,
        })
        rows.append({
            "annual_asset_return_assumption": r,
            "assumption_pct": r * 100.0,
            "metric": "remove_mincomm_at_lot100_cash_first_order",
            "group_or_effect": "lot100_mincomm0 - lot100_mincomm5",
            "value_pp": rem100,
            "formula": "(w(lot100_mincomm5) - w(lot100_mincomm0)) * r * 100",
            "note": note,
        })
        rows.append({
            "annual_asset_return_assumption": r,
            "assumption_pct": r * 100.0,
            "metric": "remove_mincomm_at_lot1_cash_first_order",
            "group_or_effect": "lot1_mincomm0 - lot1_mincomm5",
            "value_pp": rem1,
            "formula": "(w(lot1_mincomm5) - w(lot1_mincomm0)) * r * 100",
            "note": note,
        })
        rows.append({
            "annual_asset_return_assumption": r,
            "assumption_pct": r * 100.0,
            "metric": "interaction_did_cash_first_order",
            "group_or_effect": "interaction (lot effect at 0 minus lot effect at 5)",
            "value_pp": inter,
            "formula": "lot0 - lot5",
            "note": note,
        })
        rows.append({
            "annual_asset_return_assumption": r,
            "assumption_pct": r * 100.0,
            "metric": "total_gap_cash_first_order",
            "group_or_effect": "lot1_mincomm0 - lot100_mincomm5",
            "value_pp": total,
            "formula": "lot5 + remove_mincomm_at_lot1",
            "note": note,
        })
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# Reference reproduction checks (comparison only)
# ---------------------------------------------------------------------------


def build_reference_check(summary: pd.DataFrame) -> pd.DataFrame:
    idx = summary.set_index("group")
    rows: list[dict[str, Any]] = []
    task_specs = (
        ("annualized_return_pct", "annualized_return", 100.0),
        ("avg_cash_weight_pct", "avg_cash_weight", 100.0),
        ("rebalance_avg_positions", "rebalance_avg_positions", 1.0),
    )
    for g in GROUP_KEYS:
        refs = REFERENCE_TABLE[g]
        for metric, field, scale in task_specs:
            obs = float(idx.loc[g, field]) * scale
            refv = float(refs[metric])
            diff = obs - refv
            rounded = round(obs, 2)
            rows.append({
                "reference_type": "taskbook_p1_3",
                "group": g,
                "metric": metric,
                "reference_source": REFERENCE_SOURCE,
                "reference_value": refv,
                "observed_value": obs,
                "abs_diff": abs(diff),
                "tolerance": 0.0050001,
                "observed_rounded_2dp": rounded,
                "match_rounded_2dp": bool(abs(rounded - refv) < 1e-9),
                "passed": bool(abs(diff) <= 0.0050001),
            })
    hist_fields = {
        "final_equity": ("final_equity", 1.0),
        "annualized_volatility_pct": ("annualized_volatility", 100.0),
        "max_drawdown_pct": ("max_drawdown", 100.0),
        "total_fees": ("total_fees", 1.0),
        "total_commission": ("total_commission", 1.0),
        "total_stamp_duty": ("total_stamp_duty", 1.0),
        "total_transfer_fee": ("total_transfer_fee", 1.0),
        "buy_notional": ("buy_notional", 1.0),
        "sell_notional": ("sell_notional", 1.0),
        "total_notional": ("total_notional", 1.0),
        "effective_fee_bps": ("effective_fee_bps", 1.0),
        "n_fills": ("n_fills", 1.0),
        "n_min_commission_trades": ("n_min_commission_trades", 1.0),
        "n_orders": ("n_orders", 1.0),
    }
    for spec in REFERENCE_S151_100K:
        metric = str(spec["metric"])
        field, scale = hist_fields[metric]
        obs = float(idx.loc["lot100_mincomm5", field]) * scale
        refv = float(spec["reference"])
        tol = float(spec["tolerance"])
        diff = obs - refv
        rows.append({
            "reference_type": "s1_5_historical_100k",
            "group": "lot100_mincomm5",
            "metric": metric,
            "reference_source": "S1.5 report and runs/s1_5/costs/summary.csv 100k row",
            "reference_value": refv,
            "observed_value": obs,
            "abs_diff": abs(diff),
            "tolerance": tol,
            "observed_rounded_2dp": round(obs, 2),
            "match_rounded_2dp": bool(abs(round(obs, 2) - refv) < 1e-9),
            "passed": bool(abs(diff) <= tol + 1e-9),
        })
    return pd.DataFrame(rows)


HISTORICAL_LEDGER_DIR = PROJECT_ROOT / "runs" / "s1_5" / "costs" / "size_100000" / "ledger"
HIST_EXT = {
    "orders": "parquet",
    "trades": "parquet",
    "rejects": "parquet",
    "cashflows": "parquet",
    "positions": "parquet",
    "terminal_open": "parquet",
    "nav_daily": "csv",
    "open_equity_marks": "csv",
    "monthly_returns": "csv",
}
DATE_COLUMNS = {
    "date", "signal_date", "execution_date", "next_signal_date", "next_entry_date",
    "start_date", "end_date",
}


def crosscheck_historical_ledger(
    our_group_dir: str | Path,
    historical_dir: str | Path | None = None,
    group: str = "lot100_mincomm5",
) -> pd.DataFrame:
    hist = Path(historical_dir) if historical_dir is not None else HISTORICAL_LEDGER_DIR
    rows: list[dict[str, Any]] = []
    if not hist.exists():
        for name in LEDGER_FILES:
            rows.append({
                "group": group,
                "table": name,
                "status": "not_available",
                "detail": "historical ledger directory not found: " + str(hist),
                "passed": None,
            })
        return pd.DataFrame(rows)
    for name in LEDGER_FILES:
        ext = HIST_EXT[name]
        old_path = hist / (name + "." + ext)
        our_path = Path(our_group_dir) / (name + ".csv")
        if not old_path.exists() or not our_path.exists():
            rows.append({
                "group": group,
                "table": name,
                "status": "not_available",
                "detail": "missing file: " + str(old_path if not old_path.exists() else our_path),
                "passed": None,
            })
            continue
        old = pd.read_parquet(old_path) if ext == "parquet" else pd.read_csv(old_path)
        our = pd.read_csv(our_path)
        if "sample" in old.columns:
            old = old.drop(columns=["sample"])
        if "sample" in our.columns:
            our = our.drop(columns=["sample"])
        cols_match = set(old.columns) == set(our.columns)
        common = [c for c in old.columns if c in our.columns]
        rows_equal = len(old) == len(our)
        n_str = 0
        n_num = 0
        max_diff = 0.0
        if rows_equal:
            for col in common:
                if col in DATE_COLUMNS:
                    a = _to_dt(pd.Series(our[col])).dt.strftime("%Y-%m-%d").fillna("")
                    b = _to_dt(pd.Series(old[col])).dt.strftime("%Y-%m-%d").fillna("")
                    n_str += int((a.reset_index(drop=True) != b.reset_index(drop=True)).sum())
                elif pd.api.types.is_numeric_dtype(old[col]) or pd.api.types.is_numeric_dtype(our[col]):
                    a = pd.to_numeric(our[col], errors="coerce").reset_index(drop=True)
                    b = pd.to_numeric(old[col], errors="coerce").reset_index(drop=True)
                    close = np.isclose(a.to_numpy(dtype=float), b.to_numpy(dtype=float), rtol=0.0, atol=1e-8, equal_nan=True)
                    n_num += int((~close).sum())
                    finite = np.isfinite(a.to_numpy(dtype=float)) & np.isfinite(b.to_numpy(dtype=float))
                    if finite.any():
                        max_diff = max(max_diff, float(np.max(np.abs(a.to_numpy(dtype=float)[finite] - b.to_numpy(dtype=float)[finite]))))
                else:
                    a = our[col].fillna("").astype(str).reset_index(drop=True)
                    b = old[col].fillna("").astype(str).reset_index(drop=True)
                    n_str += int((a != b).sum())
        passed = bool(cols_match and rows_equal and n_str == 0 and n_num == 0)
        missing_cols = sorted(set(old.columns) - set(our.columns)) + sorted(set(our.columns) - set(old.columns))
        rows.append({
            "group": group,
            "table": name,
            "status": "compared",
            "our_rows": int(len(our)),
            "historical_rows": int(len(old)),
            "columns_match": bool(cols_match),
            "missing_or_extra_columns": ";".join(missing_cols),
            "n_string_or_date_mismatches": int(n_str),
            "n_numeric_mismatches": int(n_num),
            "max_abs_numeric_diff": float(max_diff),
            "passed": passed,
            "detail": "historical 100k structured-fee run, size_100000 ledger",
        })
    return pd.DataFrame(rows)


def build_unbought_reasons(
    audit_by_group: Mapping[str, pd.DataFrame],
    orders_by_group: Mapping[str, pd.DataFrame],
    rejects_by_group: Mapping[str, pd.DataFrame],
) -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    for g in GROUP_KEYS:
        a = audit_by_group[g]
        o = orders_by_group[g]
        r = rejects_by_group[g]
        cls = a["classification"].value_counts().to_dict()
        buy_o = o.loc[o["side"] == "buy"] if len(o) else o
        sell_o = o.loc[o["side"] == "sell"] if len(o) else o
        if len(r):
            rj = r.merge(o[["order_id", "status"]], on="order_id", how="left")
            full_rej = float(pd.to_numeric(rj.loc[rj["status"] == "rejected", "rejected_qty"], errors="coerce").fillna(0.0).sum())
            part_rej = float(pd.to_numeric(rj.loc[rj["status"] == "partial", "rejected_qty"], errors="coerce").fillna(0.0).sum())
        else:
            full_rej = 0.0
            part_rej = 0.0
        n_not_held = int(a["target_not_held"].sum())
        n_held = int(a["held_after"].sum())
        n_periods = int(len(a))
        cat_not_held = (
            int(cls.get("not_held_lot_rounding_zero_no_order", 0))
            + int(cls.get("not_held_lot_rounding_zero_exit_order", 0))
            + int(cls.get("not_held_buy_order_rejected", 0))
            + int(cls.get("not_held_other", 0))
        )
        cat_held = (
            int(cls.get("held_at_rounded_target", 0))
            + int(cls.get("held_underfilled_partial_fill", 0))
            + int(cls.get("held_underfilled_buy_rejected", 0))
            + int(cls.get("held_underfilled_other", 0))
        )
        underfilled_orders = buy_o.loc[pd.to_numeric(buy_o["filled_qty"], errors="coerce") < pd.to_numeric(buy_o["requested_qty"], errors="coerce")] if len(buy_o) else buy_o
        rows.append({
            "group": g,
            "n_target_periods": n_periods,
            "n_targets_held": n_held,
            "n_targets_not_held": n_not_held,
            "share_targets_held": n_held / n_periods if n_periods else np.nan,
            "n_held_at_rounded_target": int(cls.get("held_at_rounded_target", 0)),
            "n_held_underfilled_partial_fill": int(cls.get("held_underfilled_partial_fill", 0)),
            "n_held_underfilled_buy_rejected": int(cls.get("held_underfilled_buy_rejected", 0)),
            "n_held_underfilled_other": int(cls.get("held_underfilled_other", 0)),
            "n_underfilled_held_target_periods": int(a["underfilled_held"].sum()),
            "n_not_held_lot_rounding_zero_no_order": int(cls.get("not_held_lot_rounding_zero_no_order", 0)),
            "n_not_held_lot_rounding_zero_exit_order": int(cls.get("not_held_lot_rounding_zero_exit_order", 0)),
            "n_not_held_buy_order_rejected": int(cls.get("not_held_buy_order_rejected", 0)),
            "n_not_held_other": int(cls.get("not_held_other", 0)),
            "n_target_qty_zero": int((a["target_qty"] == 0).sum()),
            "n_target_qty_zero_no_order": int(cls.get("not_held_lot_rounding_zero_no_order", 0)),
            "n_target_qty_zero_exit_order": int(cls.get("not_held_lot_rounding_zero_exit_order", 0)),
            "target_counts_sum_ok": bool(cat_not_held == n_not_held and cat_held == n_held and (cat_not_held + cat_held == n_periods)),
            "n_orders": int(len(o)),
            "n_buy_orders": int(len(buy_o)),
            "n_sell_orders": int(len(sell_o)),
            "n_buy_orders_filled": int(((buy_o["status"] == "filled").sum()) if len(buy_o) else 0),
            "n_buy_orders_partial": int(((buy_o["status"] == "partial").sum()) if len(buy_o) else 0),
            "n_buy_orders_rejected": int(((buy_o["status"] == "rejected").sum()) if len(buy_o) else 0),
            "n_sell_orders_filled": int(((sell_o["status"] == "filled").sum()) if len(sell_o) else 0),
            "n_underfilled_buy_orders": int(len(underfilled_orders)),
            "n_reject_rows": int(len(r)),
            "n_rejected_orders": int(((o["status"] == "rejected").sum()) if len(o) else 0),
            "n_partial_orders": int(((o["status"] == "partial").sum()) if len(o) else 0),
            "rejected_shares_total": _sum_col(r, "rejected_qty"),
            "rejected_shares_full_rejection": full_rej,
            "rejected_shares_partial_remainder": part_rej,
            "buy_requested_qty": _sum_col(buy_o, "requested_qty"),
            "buy_filled_qty": _sum_col(buy_o, "filled_qty"),
            "buy_fill_rate_qty": _sum_col(buy_o, "filled_qty") / _sum_col(buy_o, "requested_qty") if _sum_col(buy_o, "requested_qty") > 0 else np.nan,
        })
    return pd.DataFrame(rows)


def build_order_outcomes(orders_by_group: Mapping[str, pd.DataFrame]) -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    for g in GROUP_KEYS:
        o = orders_by_group[g]
        combos = [("all", "all")] + [(s, st) for s in ("buy", "sell") for st in ("filled", "partial", "rejected")]
        for side, status in combos:
            sub = o if side == "all" else o.loc[o["side"] == side]
            if status != "all":
                sub = sub.loc[sub["status"] == status]
            rows.append({
                "group": g,
                "side": side,
                "status": status,
                "n_orders": int(len(sub)),
                "requested_qty": _sum_col(sub, "requested_qty"),
                "filled_qty": _sum_col(sub, "filled_qty"),
                "rejected_qty": _sum_col(sub, "rejected_qty"),
                "notional": _sum_col(sub, "notional"),
                "fee": _sum_col(sub, "fee"),
            })
    return pd.DataFrame(rows)


def build_reject_reasons(
    rejects_by_group: Mapping[str, pd.DataFrame],
    orders_by_group: Mapping[str, pd.DataFrame],
) -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    for g in GROUP_KEYS:
        r = rejects_by_group[g]
        o = orders_by_group[g]
        if not len(r):
            rows.append({
                "group": g,
                "reason": "(no reject rows)",
                "n_reject_rows": 0,
                "requested_qty": 0.0,
                "rejected_qty": 0.0,
                "n_partial_orders": 0,
                "n_rejected_orders": 0,
            })
            continue
        rj = r.merge(o[["order_id", "status"]], on="order_id", how="left")
        for reason, grp in rj.groupby("reason", sort=True):
            rows.append({
                "group": g,
                "reason": _text(reason),
                "n_reject_rows": int(len(grp)),
                "requested_qty": _sum_col(grp, "requested_qty"),
                "rejected_qty": _sum_col(grp, "rejected_qty"),
                "n_partial_orders": int((grp["status"] == "partial").sum()),
                "n_rejected_orders": int((grp["status"] == "rejected").sum()),
            })
    return pd.DataFrame(rows)


def build_unfilled_targets(audit_by_group: Mapping[str, pd.DataFrame]) -> pd.DataFrame:
    frames = []
    keep = [
        "group", "lot", "min_commission", "signal_date", "entry_date", "symbol",
        "target_weight", "signal_close", "signal_equity", "raw_qty", "target_qty",
        "current_qty", "order_present", "side", "requested_qty", "filled_qty",
        "rejected_qty", "order_status", "reject_reason", "qty_after", "classification",
    ]
    for g in GROUP_KEYS:
        a = audit_by_group[g]
        sub = a.loc[a["classification"] != "held_at_rounded_target", keep].copy()
        frames.append(sub)
    if not frames:
        return pd.DataFrame(columns=keep)
    out = pd.concat(frames, ignore_index=True)
    return out.sort_values(["group", "signal_date", "symbol"], kind="mergesort").reset_index(drop=True)


def select_rebalance_hand_date(orders_by_group: Mapping[str, pd.DataFrame], schedule: pd.DataFrame) -> pd.Timestamp:
    o = orders_by_group["lot1_mincomm5"].copy()
    o["execution_date"] = _to_dt(o["execution_date"])
    dates = sorted(pd.Timestamp(d) for d in o["execution_date"].dropna().unique())
    for d in dates:
        st = set(o.loc[o["execution_date"] == d, "status"].astype(str))
        if "partial" in st and "rejected" in st:
            return d
    for d in dates:
        st = set(o.loc[o["execution_date"] == d, "status"].astype(str))
        if st & {"partial", "rejected"}:
            return d
    entries = sorted(pd.Timestamp(d) for d in schedule["entry_date"].dropna().unique())
    return entries[1] if len(entries) > 1 else entries[0]


def build_hand_calculation(
    *,
    group_spec: Mapping[str, Any],
    result: Mapping[str, Any],
    audit: pd.DataFrame,
    bars: pd.DataFrame,
    schedule: pd.DataFrame,
    entry_date: pd.Timestamp,
    label: str,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    group = str(group_spec["group"])
    lot = int(group_spec["lot"])
    min_comm = float(group_spec["min_commission"])
    entry = pd.Timestamp(entry_date)
    srow = schedule.loc[schedule["entry_date"] == entry]
    if len(srow) != 1:
        raise ValueError("entry date not found uniquely in schedule: " + str(entry.date()))
    sig = pd.Timestamp(srow.iloc[0]["signal_date"])
    nav = result["nav_daily"].copy()
    nav["date"] = _to_dt(nav["date"])
    nav_index = nav.set_index("date")
    open_rows = result["open_equity_marks"].copy()
    open_rows["date"] = _to_dt(open_rows["date"])
    open_row = open_rows.loc[(open_rows["date"] == entry) & (open_rows["is_entry"].astype(bool))]
    if len(open_row) != 1:
        raise ValueError("entry open row not found for " + str(entry.date()))
    open_row = open_row.iloc[0]
    cash_start = float(open_row["cash"])
    receivable_start = float(open_row["receivable"])
    equity_start = float(open_row["equity"])
    pos = result["positions"].copy()
    pos["date"] = _to_dt(pos["date"])
    def _pos_map(day: pd.Timestamp) -> dict[str, dict[str, float]]:
        p = pos.loc[pos["date"] == day]
        out: dict[str, dict[str, float]] = {}
        for rec in p.to_dict("records"):
            out[str(rec["symbol"])] = {"qty": float(rec["qty"]), "market_value": float(rec["market_value"]), "mark_price": float(rec["mark_price"])}
        return out
    pos_sig = _pos_map(sig)
    pos_entry = _pos_map(entry)
    orders = result["orders"].copy()
    orders["signal_date"] = _to_dt(orders["signal_date"])
    orders["execution_date"] = _to_dt(orders["execution_date"])
    day_orders = orders.loc[orders["execution_date"] == entry].copy()
    order_map: dict[str, dict[str, Any]] = {}
    for rec in day_orders.to_dict("records"):
        sym = str(rec["symbol"])
        if sym in order_map:
            raise ValueError("more than one order for symbol on date: " + sym)
        order_map[sym] = rec
    trades = result["trades"].copy()
    trades["date"] = _to_dt(trades["date"])
    day_trades = trades.loc[trades["date"] == entry].copy()
    trade_by_order: dict[str, dict[str, Any]] = {}
    for rec in day_trades.to_dict("records"):
        trade_by_order[str(rec["order_id"])] = rec
    cashflows = result["cashflows"].copy()
    cashflows["date"] = _to_dt(cashflows["date"])
    day_cf = cashflows.loc[cashflows["date"] == entry].copy().reset_index(drop=True)
    cf_by_trade: dict[str, dict[str, Any]] = {}
    seq_map: dict[str, int] = {}
    seq = 0
    for rec in day_cf.to_dict("records"):
        tid = rec.get("trade_id")
        if tid is not None and not (isinstance(tid, float) and math.isnan(tid)) and str(tid) != "":
            seq += 1
            seq_map[str(tid)] = seq
            cf_by_trade[str(tid)] = rec
    close_map = {
        (pd.Timestamp(d), str(s)): float(p)
        for d, s, p in bars[["date", "symbol", "close"]].itertuples(index=False)
    }
    audit_sub = audit.loc[audit["signal_date"] == sig].copy()
    target_map = {str(rec["symbol"]): rec for rec in audit_sub.to_dict("records")}
    symbols = sorted(set(target_map) | set(order_map) | set(pos_sig) | set(pos_entry))
    signal_equity = float(nav_index.loc[sig, "equity"])
    rows: list[dict[str, Any]] = []
    for sym in symbols:
        tr = target_map.get(sym)
        in_target = tr is not None
        tw = float(tr["target_weight"]) if in_target else 0.0
        raw_qty = float(tr["raw_qty"]) if in_target else 0.0
        rounded_target = int(tr["target_qty"]) if in_target else 0
        cur_sig = float(pos_sig.get(sym, {}).get("qty", 0.0))
        o = order_map.get(sym)
        oid = str(o["order_id"]) if o is not None else None
        t = trade_by_order.get(oid) if oid is not None else None
        cf = cf_by_trade.get(str(t["trade_id"])) if t is not None else None
        fill_qty = float(t["fill_qty"]) if t is not None else 0.0
        notional = float(t["notional"]) if t is not None else 0.0
        fee = float(t["fee"]) if t is not None else 0.0
        side = str(o["side"]) if o is not None else ""
        status = str(o["status"]) if o is not None else ""
        reason = _text(o["reason"]) if o is not None else ""
        qty_after = float(pos_entry.get(sym, {}).get("qty", 0.0))
        entry_close = close_map.get((entry, sym), np.nan)
        sig_close = close_map.get((sig, sym), np.nan)
        if o is not None:
            note = status + (": " + reason if reason else "")
        elif in_target:
            if rounded_target == 0:
                note = "target budget below one board lot: rounded target 0, no order"
            elif rounded_target == int(round(cur_sig)):
                note = "already at rounded target: no order"
            else:
                note = "no order"
        else:
            note = "not a target and no order"
        rows.append({
            "group": group, "label": str(group_spec["label"]), "lot": lot, "min_commission": min_comm,
            "hand_case": label, "signal_date": sig, "entry_date": entry, "symbol": sym,
            "in_target": bool(in_target), "target_weight": tw, "signal_close": sig_close,
            "signal_equity": signal_equity, "raw_target_qty": raw_qty, "rounded_target_qty": rounded_target,
            "current_qty_at_signal": cur_sig, "order_present": o is not None, "order_id": oid,
            "side": side, "priority": None if o is None else float(o["priority"]),
            "requested_qty": None if o is None else float(o["requested_qty"]),
            "order_target_qty": None if o is None else float(o["target_qty"]),
            "order_current_qty": None if o is None else float(o["current_qty"]),
            "filled_qty": fill_qty, "rejected_qty": 0.0 if o is None else float(o["rejected_qty"]),
            "order_status": status, "reject_reason": reason,
            "fill_price": np.nan if t is None else float(t["fill_price"]), "notional": notional,
            "commission": 0.0 if t is None else float(t["commission"]),
            "stamp_duty": 0.0 if t is None else float(t["stamp_duty"]),
            "transfer_fee": 0.0 if t is None else float(t["transfer_fee"]), "fee": fee,
            "trade_id": None if t is None else str(t["trade_id"]),
            "execution_seq": seq_map.get(str(t["trade_id"])) if t is not None else np.nan,
            "cash_before_ledger": np.nan if cf is None else float(cf["cash_after"]) - float(cf["amount"]),
            "cash_after_ledger": np.nan if cf is None else float(cf["cash_after"]),
            "qty_after": qty_after, "entry_close": entry_close, "note": note,
        })
    detail = pd.DataFrame(rows)
    detail["_sort_seq"] = pd.to_numeric(detail["execution_seq"], errors="coerce").fillna(999999)
    detail = detail.sort_values(["_sort_seq", "symbol"], kind="mergesort").drop(columns=["_sort_seq"]).reset_index(drop=True)
    running = cash_start
    before_calc: list[float] = []
    after_calc: list[float] = []
    for rec in detail.to_dict("records"):
        if pd.notna(rec["execution_seq"]):
            if str(rec["side"]) == "sell":
                amount = float(rec["notional"]) - float(rec["fee"])
            else:
                amount = -(float(rec["notional"]) + float(rec["fee"]))
            before_calc.append(running)
            running += amount
            after_calc.append(running)
        else:
            before_calc.append(np.nan)
            after_calc.append(np.nan)
    detail["cash_before_calc"] = before_calc
    detail["cash_after_calc"] = after_calc
    executed = detail.loc[pd.notna(detail["execution_seq"])].copy()
    row_cash_diff = _abs_max(pd.to_numeric(executed["cash_after_calc"], errors="coerce") - pd.to_numeric(executed["cash_after_ledger"], errors="coerce"))
    nav_entry = nav_index.loc[entry]
    cash_end_ledger = float(nav_entry["cash"])
    receivable_ledger = float(nav_entry["receivable"])
    stock_value_ledger = float(nav_entry["stock_value"])
    equity_ledger = float(nav_entry["equity"])
    sell_notional = float(pd.to_numeric(executed.loc[executed["side"] == "sell", "notional"], errors="coerce").fillna(0.0).sum())
    sell_fee = float(pd.to_numeric(executed.loc[executed["side"] == "sell", "fee"], errors="coerce").fillna(0.0).sum())
    buy_notional = float(pd.to_numeric(executed.loc[executed["side"] == "buy", "notional"], errors="coerce").fillna(0.0).sum())
    buy_fee = float(pd.to_numeric(executed.loc[executed["side"] == "buy", "fee"], errors="coerce").fillna(0.0).sum())
    non_trade_amount = float(cashflows.loc[(cashflows["date"] == entry) & (~cashflows["cashflow_type"].isin(["trade_buy", "trade_sell"])), "amount"].sum())
    cash_end_calc = cash_start + sell_notional - sell_fee - buy_notional - buy_fee + non_trade_amount
    stock_value_calc = float((pd.to_numeric(detail["qty_after"], errors="coerce").fillna(0.0) * pd.to_numeric(detail["entry_close"], errors="coerce")).sum())
    equity_calc = cash_end_calc + receivable_ledger + stock_value_calc
    target_rows = detail.loc[detail["in_target"]]
    actual_weight_targets = float((pd.to_numeric(target_rows["qty_after"], errors="coerce").fillna(0.0) * pd.to_numeric(target_rows["entry_close"], errors="coerce")).sum()) / equity_ledger if equity_ledger > 0 else np.nan
    summary = {
        "group": group, "label": str(group_spec["label"]), "lot": lot, "min_commission": min_comm,
        "hand_case": label, "signal_date": sig, "entry_date": entry,
        "cash_start": cash_start, "receivable_start": receivable_start, "equity_start": equity_start,
        "sell_notional": sell_notional, "sell_fee": sell_fee, "buy_notional": buy_notional, "buy_fee": buy_fee,
        "non_trade_cash_amount": non_trade_amount, "total_fee": sell_fee + buy_fee,
        "cash_end_calc": cash_end_calc, "cash_end_ledger": cash_end_ledger, "cash_diff": cash_end_calc - cash_end_ledger,
        "stock_value_calc": stock_value_calc, "stock_value_ledger": stock_value_ledger, "stock_value_diff": stock_value_calc - stock_value_ledger,
        "receivable_ledger": receivable_ledger, "equity_calc": equity_calc, "equity_ledger": equity_ledger, "equity_diff": equity_calc - equity_ledger,
        "max_row_cash_diff": row_cash_diff, "n_rows": int(len(detail)), "n_target_rows": int(detail["in_target"].sum()),
        "n_orders_at_date": int(len(day_orders)), "n_fills_at_date": int(len(day_trades)),
        "n_buy_orders": int((day_orders["side"] == "buy").sum()) if len(day_orders) else 0,
        "n_sell_orders": int((day_orders["side"] == "sell").sum()) if len(day_orders) else 0,
        "n_partial_orders": int((day_orders["status"] == "partial").sum()) if len(day_orders) else 0,
        "n_rejected_orders": int((day_orders["status"] == "rejected").sum()) if len(day_orders) else 0,
        "n_no_order_targets": int((detail["in_target"] & (~detail["order_present"])).sum()),
        "n_target_qty_zero_no_order": int(((detail["in_target"]) & (detail["rounded_target_qty"] == 0) & (~detail["order_present"])).sum()),
        "n_targets_held": int(((detail["in_target"]) & (detail["qty_after"] > 0)).sum()),
        "target_weight_sum": float(detail.loc[detail["in_target"], "target_weight"].sum()),
        "actual_weight_sum_targets": actual_weight_targets,
        "cash_weight_ledger": cash_end_ledger / equity_ledger if equity_ledger > 0 else np.nan,
        "n_nontarget_rows": int((~detail["in_target"]).sum()),
    }
    return detail, summary


def replay_buy_cash_constraints(
    *,
    result: Mapping[str, Any],
    lot: int,
    fee_table: Mapping[str, Any],
    bars: pd.DataFrame,
) -> dict[str, Any]:
    schedule = load_fee_schedule(fee_table)
    open_rows = result["open_equity_marks"].copy()
    open_rows["date"] = _to_dt(open_rows["date"])
    orders = result["orders"].copy()
    orders["execution_date"] = _to_dt(orders["execution_date"])
    trades = result["trades"].copy()
    trades["date"] = _to_dt(trades["date"])
    nav = result["nav_daily"].copy()
    nav["date"] = _to_dt(nav["date"])
    nav_cash = {pd.Timestamp(d): float(c) for d, c in zip(nav["date"], nav["cash"])}
    open_price = {(pd.Timestamp(d), str(s)): float(p) for d, s, p in bars[["date", "symbol", "open"]].itertuples(index=False)}
    reject_rows = result["rejects"]
    reject_map: dict[str, float] = {}
    if len(reject_rows):
        for rec in reject_rows.to_dict("records"):
            oid = str(rec["order_id"])
            reject_map[oid] = reject_map.get(oid, 0.0) + float(rec["rejected_qty"])
    stats: dict[str, Any] = {
        "n_entry_days": 0, "n_sell_fills": 0, "n_buy_orders": 0, "n_fill_price_mismatch": 0,
        "n_missing_open_price": 0, "n_fill_above_request_violations": 0,
        "n_fill_not_compliant_violations": 0, "n_fill_cost_violations": 0, "max_fill_overage": 0.0,
        "n_status_violations": 0, "n_underfilled_orders": 0, "n_next_step_checks": 0,
        "n_next_step_affordable_violations": 0, "min_next_step_shortfall": float("inf"),
        "n_reject_row_violations": 0, "max_end_cash_diff": 0.0, "n_end_cash_mismatch": 0,
    }
    entry_rows = open_rows.loc[open_rows["is_entry"].astype(bool)].sort_values("date", kind="mergesort")
    for orow in entry_rows.itertuples(index=False):
        day = pd.Timestamp(orow.date)
        stats["n_entry_days"] += 1
        cash = float(orow.cash)
        day_sells = trades.loc[(trades["date"] == day) & (trades["side"] == "sell")]
        for t in day_sells.itertuples(index=False):
            opx = open_price.get((day, str(t.symbol)), np.nan)
            stats["n_sell_fills"] += 1
            if not np.isfinite(opx) or abs(float(t.fill_price) - opx) > 1e-6:
                stats["n_fill_price_mismatch"] += 1
            cash += float(t.notional) - float(t.fee)
        day_buys = orders.loc[(orders["execution_date"] == day) & (orders["side"] == "buy")].copy()
        if len(day_buys):
            day_buys["_prio"] = pd.to_numeric(day_buys["priority"], errors="coerce").fillna(-np.inf)
            day_buys = day_buys.sort_values(["_prio", "symbol"], ascending=[False, True], kind="mergesort")
        for o in day_buys.itertuples(index=False):
            sym = str(o.symbol)
            price = open_price.get((day, sym), np.nan)
            req = int(round(float(o.requested_qty)))
            fill = int(round(float(o.filled_qty)))
            status = str(o.status)
            stats["n_buy_orders"] += 1
            if not np.isfinite(price) or price <= 0:
                stats["n_missing_open_price"] += 1
                continue
            if req < lot:
                compliant = 0
            else:
                compliant = lot + ((req - lot) // lot) * lot
            if fill > compliant:
                stats["n_fill_above_request_violations"] += 1
            if fill > 0 and (fill < lot or (fill - lot) % lot != 0):
                stats["n_fill_not_compliant_violations"] += 1
            cost_fill = 0.0 if fill == 0 else fill * price + schedule.fee_for_fill("buy", fill * price, day)["total"]
            if cost_fill > cash + 1e-6:
                stats["n_fill_cost_violations"] += 1
                stats["max_fill_overage"] = max(stats["max_fill_overage"], cost_fill - cash)
            expected_status = "rejected" if fill == 0 else ("filled" if fill >= req else "partial")
            if status != expected_status:
                stats["n_status_violations"] += 1
            if fill < req:
                stats["n_underfilled_orders"] += 1
                if fill < compliant:
                    next_q = fill + lot if fill > 0 else lot
                    cost_next = next_q * price + schedule.fee_for_fill("buy", next_q * price, day)["total"]
                    stats["n_next_step_checks"] += 1
                    shortfall = cost_next - cash
                    stats["min_next_step_shortfall"] = min(stats["min_next_step_shortfall"], shortfall)
                    if cost_next <= cash + 1e-6:
                        stats["n_next_step_affordable_violations"] += 1
                rr = reject_map.get(str(o.order_id))
                if rr is None or abs(float(rr) - (req - fill)) > 1e-9:
                    stats["n_reject_row_violations"] += 1
            cash -= cost_fill
        nav_c = nav_cash.get(day, np.nan)
        diff = abs(cash - nav_c)
        stats["max_end_cash_diff"] = max(stats["max_end_cash_diff"], diff)
        if diff > 1e-6:
            stats["n_end_cash_mismatch"] += 1
    if not math.isfinite(stats["min_next_step_shortfall"]):
        stats["min_next_step_shortfall"] = float("nan")
    return stats


def validate_group_result(
    *,
    result: Mapping[str, Any],
    group_spec: Mapping[str, Any],
    audit: pd.DataFrame,
    weight_dev: pd.DataFrame,
    schedule: pd.DataFrame,
    targets: pd.DataFrame,
    bars: pd.DataFrame,
    fee_table: Mapping[str, Any],
) -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    group = str(group_spec["group"])
    lot = int(group_spec["lot"])
    min_comm = float(group_spec["min_commission"])
    def add(check: str, description: str, observed: Any, condition: str, passed: bool, tolerance: float | None = None, detail: str = "") -> None:
        rows.append({"group": group, "lot": lot, "min_commission": min_comm, "check": check, "description": description, "observed": observed, "condition": condition, "tolerance": tolerance, "passed": bool(passed), "detail": detail})
    nav = result["nav_daily"].copy()
    nav["date"] = _to_dt(nav["date"])
    nav = nav.sort_values("date", kind="mergesort").reset_index(drop=True)
    open_rows = result["open_equity_marks"].copy()
    open_rows["date"] = _to_dt(open_rows["date"])
    open_rows = open_rows.sort_values("date", kind="mergesort").reset_index(drop=True)
    terminal = result["terminal_open"].iloc[0]
    trades = result["trades"].copy()
    orders = result["orders"].copy()
    orders["signal_date"] = _to_dt(orders["signal_date"])
    orders["execution_date"] = _to_dt(orders["execution_date"])
    rejects = result["rejects"].copy()
    cashflows = result["cashflows"].copy()
    cashflows["date"] = _to_dt(cashflows["date"])
    cashflows = cashflows.sort_values("date", kind="mergesort").reset_index(drop=True)
    monthly = result["monthly_returns"].copy()
    positions = result["positions"].copy()
    positions["date"] = _to_dt(positions["date"])
    trades["date"] = _to_dt(trades["date"])
    sched = load_fee_schedule(fee_table)
    err = _abs_max(nav["cash"] + nav["receivable"] + nav["stock_value"] - nav["equity"])
    add("nav_equity_identity", "cash + receivable + stock_value == equity on every nav_daily row", err, "max abs error <= 1e-6", err <= 1e-6, 1e-6)
    err = _abs_max(open_rows["cash"] + open_rows["receivable"] + open_rows["stock_value"] - open_rows["equity"])
    add("open_equity_identity", "cash + receivable + stock_value == equity on every open_equity_marks row", err, "max abs error <= 1e-6", err <= 1e-6, 1e-6)
    err = abs(float(terminal["cash"]) + float(terminal["receivable"]) + float(terminal["stock_value"]) - float(terminal["equity"]))
    add("terminal_equity_identity", "cash + receivable + stock_value == equity on terminal_open", err, "max abs error <= 1e-6", err <= 1e-6, 1e-6)
    min_cash = float(pd.to_numeric(nav["cash"], errors="coerce").min())
    add("nav_nonnegative_cash", "nav_daily cash is never negative", min_cash, "min >= -1e-9", min_cash >= -1e-9, 1e-9)
    min_open_cash = float(pd.to_numeric(open_rows["cash"], errors="coerce").min())
    add("open_nonnegative_cash", "open_equity_marks cash is never negative", min_open_cash, "min >= -1e-9", min_open_cash >= -1e-9, 1e-9)
    min_cf_cash = float(pd.to_numeric(cashflows["cash_after"], errors="coerce").min()) if len(cashflows) else INITIAL_CASH
    add("cashflow_nonnegative_cash", "cashflows cash_after is never negative", min_cf_cash, "min >= -1e-9", min_cf_cash >= -1e-9, 1e-9)
    first = nav.iloc[0]
    err = max(abs(float(first["cash"]) - INITIAL_CASH), abs(float(first["equity"]) - INITIAL_CASH), abs(float(first["nav"]) - 1.0))
    add("nav_initial_state", "first nav row is all cash at initial_cash with nav 1.0", err, "max abs error <= 1e-9", err <= 1e-9, 1e-9)
    err = _abs_max(pd.to_numeric(nav["nav"], errors="coerce") - pd.to_numeric(nav["equity"], errors="coerce") / INITIAL_CASH)
    add("nav_equals_equity_over_initial", "nav equals equity / initial_cash on every nav row", err, "max abs error <= 1e-9", err <= 1e-9, 1e-9)
    pos_agg = positions.groupby("date").agg(pos_stock_value=("market_value", "sum"), pos_n=("symbol", "size")).reset_index()
    m = nav[["date", "stock_value", "n_positions"]].merge(pos_agg, on="date", how="left")
    m["pos_stock_value"] = pd.to_numeric(m["pos_stock_value"], errors="coerce").fillna(0.0)
    m["pos_n"] = pd.to_numeric(m["pos_n"], errors="coerce").fillna(0.0)
    err = _abs_max(m["pos_stock_value"] - m["stock_value"])
    add("position_market_value_identity", "sum of position market_value equals nav stock_value each day", err, "max abs error <= 1e-6", err <= 1e-6, 1e-6)
    errn = _abs_max(m["pos_n"] - m["n_positions"])
    add("position_count_identity", "position row count equals nav n_positions each day", errn, "max abs error <= 1e-9", errn <= 1e-9, 1e-9)
    final_date = positions["date"].max() if len(positions) else None
    final_pos = positions.loc[positions["date"] == final_date].set_index("symbol")["qty"] if len(positions) else pd.Series(dtype=float)
    buy_shares = trades.loc[trades["side"] == "buy"].groupby("symbol")["fill_qty"].sum() if len(trades) else pd.Series(dtype=float)
    sell_shares = trades.loc[trades["side"] == "sell"].groupby("symbol")["fill_qty"].sum() if len(trades) else pd.Series(dtype=float)
    syms = sorted(set(final_pos.index.astype(str)) | set(buy_shares.index.astype(str)) | set(sell_shares.index.astype(str)))
    qty_err = 0.0
    for s in syms:
        lhs = float(final_pos.get(s, 0.0))
        rhs = float(buy_shares.get(s, 0.0)) - float(sell_shares.get(s, 0.0))
        qty_err = max(qty_err, abs(lhs - rhs))
    add("final_positions_from_trades", "final position quantity equals cumulative buys minus sells per symbol", qty_err, "max abs error <= 1e-9", qty_err <= 1e-9, 1e-9)
    qty_violations = 0
    qty_checked = 0
    def _check_qty(series: pd.Series) -> None:
        nonlocal qty_violations, qty_checked
        vals = pd.to_numeric(series, errors="coerce").dropna().astype(float)
        qty_checked += int(len(vals))
        if lot == 100:
            bad = (vals < 0) | (np.abs(vals - np.round(vals / 100.0) * 100.0) > 1e-6) | ((vals > 0) & (vals < 100 - 1e-9))
        else:
            bad = (vals < 0) | (np.abs(vals - np.round(vals)) > 1e-9) | ((vals > 0) & (vals < 1 - 1e-9))
        qty_violations += int(bad.sum())
    for col in ("target_qty", "current_qty", "requested_qty", "filled_qty", "rejected_qty"):
        if col in orders.columns:
            _check_qty(orders[col])
    for col in ("fill_qty", "requested_qty"):
        if col in trades.columns:
            _check_qty(trades[col])
    if "qty" in positions.columns:
        _check_qty(positions["qty"])
    for col in ("target_qty", "current_qty", "requested_qty", "filled_qty", "rejected_qty"):
        if col in audit.columns:
            _check_qty(audit[col])
    add("lot_quantities", "all order, trade, position and audit quantities are integers compliant with the configured lot", qty_violations, "violations == 0", qty_violations == 0, 0.0, "checked=" + str(qty_checked))
    viol = int((pd.to_numeric(orders["filled_qty"], errors="coerce") + pd.to_numeric(orders["rejected_qty"], errors="coerce") - pd.to_numeric(orders["requested_qty"], errors="coerce")).abs().gt(1e-9).sum()) if len(orders) else 0
    add("order_fill_conservation", "filled_qty + rejected_qty == requested_qty for every order", viol, "violations == 0", viol == 0, 0.0)
    tc = trades.groupby("order_id").agg(n=("fill_qty", "size"), q=("fill_qty", "sum")) if len(trades) else pd.DataFrame(columns=["n", "q"])
    if len(orders):
        mm = orders.merge(tc, left_on="order_id", right_index=True, how="left")
        mm["n"] = pd.to_numeric(mm["n"], errors="coerce").fillna(0.0)
        mm["q"] = pd.to_numeric(mm["q"], errors="coerce").fillna(0.0)
        bad_link = int((((mm["filled_qty"] > 0) & ((mm["n"] != 1) | ((mm["q"] - mm["filled_qty"]).abs() > 1e-9)))).sum())
        bad_link += int((((mm["filled_qty"] == 0) & (mm["n"] != 0))).sum())
    else:
        bad_link = 0
    bad_link += int((~trades["order_id"].isin(orders["order_id"])).sum()) if len(trades) else 0
    add("trade_order_link", "each filled order has exactly one matching trade; rejected orders have none", bad_link, "violations == 0", bad_link == 0, 0.0)
    so = orders.loc[orders["side"] == "sell"] if len(orders) else orders
    bad_sell = int(((so["status"] != "filled") | ((pd.to_numeric(so["filled_qty"], errors="coerce") - pd.to_numeric(so["requested_qty"], errors="coerce")).abs() > 1e-9)).sum()) if len(so) else 0
    add("sell_orders_complete", "every sell order is fully filled", bad_sell, "violations == 0", bad_sell == 0, 0.0)
    expected_counts = targets.groupby("signal_date").size().sort_index()
    actual_counts = audit.groupby("signal_date").size().sort_index()
    bad_cov = 0
    if not actual_counts.equals(expected_counts):
        bad_cov += 1
    bad_cov += int(audit.duplicated(["signal_date", "symbol"]).sum())
    if set(actual_counts.index) != set(expected_counts.index):
        bad_cov += 1
    add("target_audit_coverage", "one audit row per target symbol per signal date", bad_cov, "violations == 0", bad_cov == 0, 0.0, "rows=" + str(len(audit)) + " signals=" + str(len(expected_counts)))
    sub = audit.loc[audit["order_present"]].merge(orders[["signal_date", "symbol", "target_qty", "current_qty"]], on=["signal_date", "symbol"], how="left", suffixes=("", "_order"))
    bad_match = int(sub["target_qty_order"].isna().sum()) if len(sub) else 0
    if len(sub):
        bad_match += int((pd.to_numeric(sub["target_qty"], errors="coerce") != pd.to_numeric(sub["target_qty_order"], errors="coerce")).sum())
        bad_match += int(((pd.to_numeric(sub["current_qty"], errors="coerce") - pd.to_numeric(sub["current_qty_order"], errors="coerce")).abs() > 1e-9).sum())
    target_keys = set(zip(audit["signal_date"], audit["symbol"].astype(str)))
    ord_target = 0
    if len(orders):
        ord_target = int(sum(1 for s, sym in zip(orders["signal_date"], orders["symbol"].astype(str)) if (pd.Timestamp(s), sym) in target_keys))
    bad_match += abs(ord_target - int(audit["order_present"].sum()))
    add("target_audit_matches_orders", "recomputed target_qty/current_qty match order rows", bad_match, "violations == 0", bad_match == 0, 0.0)
    exp_qty = pd.Series([int(round_buy_qty(float(tw) * float(eq) / float(px), lot, lot)) for tw, eq, px in zip(audit["target_weight"], audit["signal_equity"], audit["signal_close"])], index=audit.index)
    bad_round = int((exp_qty.astype(int) != audit["target_qty"].astype(int)).sum())
    add("target_qty_rounding_rule", "target_qty equals round_buy_qty(target_weight * signal_equity / signal_close)", bad_round, "violations == 0", bad_round == 0, 0.0)
    if len(trades):
        comp_sum = pd.to_numeric(trades["commission"], errors="coerce") + pd.to_numeric(trades["stamp_duty"], errors="coerce") + pd.to_numeric(trades["transfer_fee"], errors="coerce")
        err = _abs_max(comp_sum - pd.to_numeric(trades["fee"], errors="coerce"))
    else:
        err = 0.0
    add("fee_components_sum", "commission + stamp_duty + transfer_fee == fee for every trade", err, "max abs error <= 1e-9", err <= 1e-9, 1e-9)
    maxdiff = 0.0
    bad_fee = 0
    bad_comm = 0
    n_eq5 = 0
    n_lt5 = 0
    n_zero = 0
    if len(trades):
        for rec in trades.to_dict("records"):
            d = pd.Timestamp(rec["date"])
            exp = sched.fee_for_fill(str(rec["side"]), float(rec["notional"]), d)
            dd = max(abs(float(rec["commission"]) - float(exp["commission"])), abs(float(rec["stamp_duty"]) - float(exp["stamp_duty"])), abs(float(rec["transfer_fee"]) - float(exp["transfer_fee"])), abs(float(rec["fee"]) - float(exp["total"])))
            maxdiff = max(maxdiff, dd)
            if dd > 1e-9:
                bad_fee += 1
            raw = float(rec["notional"]) * sched.commission_bps / 10000.0
            exp_comm = _round_cent_half_up(max(raw, min_comm))
            if abs(exp_comm - float(rec["commission"])) > 1e-9:
                bad_comm += 1
            c = round(float(rec["commission"]), 2)
            if abs(c - 5.0) < 1e-9:
                n_eq5 += 1
            if c < 5.0 - 1e-9:
                n_lt5 += 1
            if c == 0.0:
                n_zero += 1
    add("fee_recompute_vs_schedule", "every trade fee component matches the date-aware schedule", bad_fee, "violations == 0", bad_fee == 0, 0.0, "max_abs_diff=" + str(maxdiff))
    add("commission_min_rule", "commission equals round_cent(max(notional * commission_bps / 10000, min_commission))", bad_comm, "violations == 0", bad_comm == 0, 0.0, "min_commission=" + str(min_comm) + "; n_comm_eq_5=" + str(n_eq5) + "; n_comm_lt_5=" + str(n_lt5) + "; n_zero_comm=" + str(n_zero))
    trade_fee = _sum_col(trades, "fee")
    cf_trade_fee = float(pd.to_numeric(cashflows.loc[cashflows["cashflow_type"].isin(["trade_buy", "trade_sell"]), "fee"], errors="coerce").fillna(0.0).sum())
    nav_fee = _sum_col(nav, "fees")
    monthly_fee = _sum_col(monthly, "fees")
    info_fee = float(result["info"]["fee_totals"]["total"])
    err = max(abs(nav_fee - trade_fee), abs(monthly_fee - trade_fee), abs(cf_trade_fee - trade_fee), abs(info_fee - trade_fee))
    add("fee_conservation_total", "trade fees equal nav, monthly, cashflow and info fee totals", err, "max abs error <= 1e-6", err <= 1e-6, 1e-6)
    info = result["info"]["fee_totals"]
    err = max(abs(float(info["commission"]) - _sum_col(trades, "commission")), abs(float(info["stamp_duty"]) - _sum_col(trades, "stamp_duty")), abs(float(info["transfer_fee"]) - _sum_col(trades, "transfer_fee")), abs(float(info["total"]) - _sum_col(trades, "fee")))
    add("fee_conservation_components", "info fee components equal trade component sums", err, "max abs error <= 1e-9", err <= 1e-9, 1e-9)
    tr_day = trades.assign(_d=trades["date"]).groupby("_d")["fee"].sum() if len(trades) else pd.Series(dtype=float)
    nav_day = nav.groupby("date")["fees"].sum()
    dd = pd.concat([tr_day.rename("trade"), nav_day.rename("nav")], axis=1).fillna(0.0)
    err = _abs_max(dd["trade"] - dd["nav"])
    add("nav_daily_fees_match_trades_by_date", "nav_daily fees equal the sum of trade fees on each date", err, "max abs error <= 1e-6", err <= 1e-6, 1e-6)
    if len(trades):
        cf_sub = cashflows.loc[cashflows["cashflow_type"].isin(["trade_buy", "trade_sell"])].copy()
        mm2 = trades.merge(cf_sub[["trade_id", "fee", "commission", "stamp_duty", "transfer_fee", "notional"]], on="trade_id", suffixes=("", "_cf"))
        err = max(_abs_max(pd.to_numeric(mm2[c], errors="coerce") - pd.to_numeric(mm2[c + "_cf"], errors="coerce")) for c in ("fee", "commission", "stamp_duty", "transfer_fee", "notional"))
        n_cf = len(mm2)
    else:
        err = 0.0
        n_cf = 0
    add("trade_cashflow_components_match", "trade cashflow rows carry the same notional, fee and components as the trades", err, "max abs error <= 1e-9", err <= 1e-9, 1e-9, "matched_rows=" + str(n_cf))
    if len(trades):
        err = _abs_max(pd.to_numeric(trades["notional"], errors="coerce") - pd.to_numeric(trades["fill_qty"], errors="coerce") * pd.to_numeric(trades["fill_price"], errors="coerce"))
    else:
        err = 0.0
    add("trade_notional_identity", "notional equals fill_qty * fill_price for every trade", err, "max abs error <= 1e-6", err <= 1e-6, 1e-6)
    buys_cf = cashflows.loc[cashflows["cashflow_type"] == "trade_buy"]
    sells_cf = cashflows.loc[cashflows["cashflow_type"] == "trade_sell"]
    err_buy = _abs_max(pd.to_numeric(buys_cf["amount"], errors="coerce") + pd.to_numeric(buys_cf["notional"], errors="coerce") + pd.to_numeric(buys_cf["fee"], errors="coerce")) if len(buys_cf) else 0.0
    err_sell = _abs_max(pd.to_numeric(sells_cf["amount"], errors="coerce") - pd.to_numeric(sells_cf["notional"], errors="coerce") + pd.to_numeric(sells_cf["fee"], errors="coerce")) if len(sells_cf) else 0.0
    add("cashflow_amount_rules", "buy amount = -(notional+fee); sell amount = notional-fee", max(err_buy, err_sell), "max abs error <= 1e-9", max(err_buy, err_sell) <= 1e-9, 1e-9)
    running = 0.0
    cf_errs: list[float] = []
    for rec in cashflows.to_dict("records"):
        running += float(rec["amount"])
        cf_errs.append(abs(running - float(rec["cash_after"])))
    err_run = _abs_max(cf_errs)
    err_sum = abs(float(pd.to_numeric(cashflows["amount"], errors="coerce").sum()) - float(terminal["cash"]))
    add("cashflow_running_reconcile", "cash_after equals running initial_cash + sum(amount); sum(amount) reconciles terminal cash", max(err_run, err_sum), "max abs error <= 1e-6", max(err_run, err_sum) <= 1e-6, 1e-6)
    cf_last = cashflows.groupby("date")["cash_after"].last()
    all_dates = sorted(set(nav["date"]) | set(cf_last.index))
    cash_series = pd.Series(np.nan, index=pd.DatetimeIndex(all_dates), dtype=float)
    for d, v in cf_last.items():
        cash_series.loc[pd.Timestamp(d)] = float(v)
    cash_series = cash_series.sort_index().ffill().fillna(INITIAL_CASH)
    expected_cash = cash_series.reindex(pd.DatetimeIndex(nav["date"])).to_numpy(dtype=float)
    err_daily = _abs_max(pd.to_numeric(nav["cash"], errors="coerce").to_numpy(dtype=float) - expected_cash)
    add("cashflow_daily_cash_matches_nav", "nav_daily cash equals the cumulative cashflow ledger on every date", err_daily, "max abs error <= 1e-6", err_daily <= 1e-6, 1e-6)
    nav_dates = nav["date"].to_numpy()
    nav_cash_arr = pd.to_numeric(nav["cash"], errors="coerce").to_numpy(dtype=float)
    open_errs: list[float] = []
    for o in open_rows.itertuples(index=False):
        pos = int(np.searchsorted(nav_dates, np.datetime64(pd.Timestamp(o.date)), side="left")) - 1
        exp_cash = INITIAL_CASH if pos < 0 else float(nav_cash_arr[pos])
        open_errs.append(abs(float(o.cash) - exp_cash))
    err_open = _abs_max(open_errs)
    add("open_cash_matches_prior_close", "entry/open cash equals the previous close cash (no overnight cash movement)", err_open, "max abs error <= 1e-6", err_open <= 1e-6, 1e-6)
    if len(buys_cf):
        cash_before = pd.to_numeric(buys_cf["cash_after"], errors="coerce") - pd.to_numeric(buys_cf["amount"], errors="coerce")
        over = pd.to_numeric(buys_cf["notional"], errors="coerce") + pd.to_numeric(buys_cf["fee"], errors="coerce") - cash_before
        max_over = float(over.max())
        n_over = int((over > 1e-6).sum())
    else:
        max_over = 0.0
        n_over = 0
    add("buy_cash_feasibility", "every buy fill costs no more than cash available before the fill", max_over, "max overage <= 1e-6; violations == 0", max_over <= 1e-6, 1e-6, "violations=" + str(n_over))
    stats = replay_buy_cash_constraints(result=result, lot=lot, fee_table=fee_table, bars=bars)
    add("cash_constraint_next_lot_unaffordable", "each partial or rejected buy cannot afford one more compliant step at that point in the buy sequence", stats["n_next_step_affordable_violations"], "violations == 0", stats["n_next_step_affordable_violations"] == 0, 0.0, "checked=" + str(stats["n_next_step_checks"]) + "; underfilled_orders=" + str(stats["n_underfilled_orders"]) + "; min_next_step_shortfall=" + str(stats["min_next_step_shortfall"]))
    add("cash_replay_end_cash_matches_nav", "replayed entry-day cash (sells then buys in priority order) equals nav close cash", stats["max_end_cash_diff"], "max abs error <= 1e-6", stats["max_end_cash_diff"] <= 1e-6, 1e-6, "entry_days=" + str(stats["n_entry_days"]) + "; mismatches=" + str(stats["n_end_cash_mismatch"]))
    replay_bad = stats["n_fill_cost_violations"] + stats["n_status_violations"] + stats["n_reject_row_violations"] + stats["n_fill_not_compliant_violations"] + stats["n_fill_above_request_violations"] + stats["n_missing_open_price"] + stats["n_fill_price_mismatch"]
    add("cash_order_outcomes_replay", "replayed buy fills, statuses and reject rows match the ledger", replay_bad, "violations == 0", replay_bad == 0, 0.0, "buy_orders=" + str(stats["n_buy_orders"]) + "; fill_cost_violations=" + str(stats["n_fill_cost_violations"]) + "; max_fill_overage=" + str(stats["max_fill_overage"]) + "; status_violations=" + str(stats["n_status_violations"]) + "; reject_row_violations=" + str(stats["n_reject_row_violations"]))
    if len(trades):
        mp = trades.merge(bars[["date", "symbol", "open"]], on=["date", "symbol"], how="left")
        err_price = _abs_max(pd.to_numeric(mp["fill_price"], errors="coerce") - pd.to_numeric(mp["open"], errors="coerce"))
    else:
        err_price = 0.0
    add("fill_price_equals_open", "fill price equals the execution-day open (no slippage model)", err_price, "max abs error <= 1e-6", err_price <= 1e-6, 1e-6)
    start_eq = pd.to_numeric(monthly["start_equity"], errors="coerce").to_numpy(dtype=float)
    end_eq = pd.to_numeric(monthly["end_equity"], errors="coerce").to_numpy(dtype=float)
    ret = pd.to_numeric(monthly["return"], errors="coerce").to_numpy(dtype=float)
    fees_m = pd.to_numeric(monthly["fees"], errors="coerce").to_numpy(dtype=float)
    gross_m = pd.to_numeric(monthly["gross_return"], errors="coerce").to_numpy(dtype=float)
    fdrag = pd.to_numeric(monthly["fee_drag"], errors="coerce").to_numpy(dtype=float)
    if len(monthly):
        e1 = float(np.max(np.abs(end_eq / start_eq - 1.0 - ret)))
        e2 = float(np.max(np.abs((end_eq + fees_m) / start_eq - 1.0 - gross_m)))
        e3 = float(np.max(np.abs(gross_m - ret - fdrag)))
        e4 = float(np.max(np.abs(start_eq[1:] - end_eq[:-1]))) if len(monthly) > 1 else 0.0
        e5 = abs(float(start_eq[0]) - INITIAL_CASH)
        e6 = abs(float(end_eq[-1]) - float(terminal["equity"]))
        err_m = max(e1, e2, e3, e4, e5, e6)
    else:
        err_m = 0.0
    add("monthly_returns_identity", "monthly return, gross return, fee drag, equity chain, initial and terminal equity reconcile", err_m, "max abs error <= 1e-6", err_m <= 1e-6, 1e-6)
    if len(monthly):
        prod_nav = float(np.prod(1.0 + ret))
        err = max(abs(prod_nav - float(terminal["nav"])), abs(INITIAL_CASH * prod_nav - float(terminal["equity"])))
    else:
        err = 0.0
    add("monthly_compounds_to_terminal", "compounded monthly returns equal terminal NAV and terminal equity", err, "max abs error <= 1e-6", err <= 1e-6, 1e-6)
    err = abs(float(terminal["nav"]) - float(terminal["equity"]) / INITIAL_CASH)
    add("terminal_nav_identity", "terminal nav equals terminal equity / initial_cash", err, "max abs error <= 1e-9", err <= 1e-9, 1e-9)
    err_w = _abs_max(pd.to_numeric(weight_dev["weight_identity_error"], errors="coerce"))
    add("rebalance_weight_identity", "target actual weights + non-target weights + cash + receivable = 1 at each rebalance close", err_w, "max abs error <= 1e-9", err_w <= 1e-9, 1e-9)
    max_non = float(pd.to_numeric(weight_dev["nontarget_weight"], errors="coerce").max()) if len(weight_dev) else 0.0
    add("no_nontarget_holdings_at_rebalance", "no non-target holdings remain at rebalance close", max_non, "max weight <= 1e-12", max_non <= 1e-12, 1e-12)
    period_bad = int(len(monthly) != len(schedule)) + int(len(audit) != len(targets)) + int(int(weight_dev["n_targets_not_held"].sum()) != int(audit["target_not_held"].sum()))
    add("period_and_target_counts", "ledger periods and target-period counts agree with the schedule and targets", period_bad, "violations == 0", period_bad == 0, 0.0, "months=" + str(len(monthly)) + "; schedule=" + str(len(schedule)) + "; audit_rows=" + str(len(audit)) + "; target_rows=" + str(len(targets)))
    if len(rejects):
        reasons = rejects["reason"].fillna("").astype(str).str.strip()
        bad_r = int((reasons == "").sum()) + int((~reasons.str.contains("insufficient_cash")).sum())
        rdetail = "; ".join(str(k) + ":" + str(v) for k, v in rejects["reason"].fillna("").astype(str).value_counts().to_dict().items())
    else:
        bad_r = 0
        rdetail = "no reject rows"
    add("reject_rows_reason_known", "every reject row has a reason and is explained by insufficient_cash", bad_r, "violations == 0", bad_r == 0, 0.0, rdetail)
    return pd.DataFrame(rows)


def plot_cash_and_positions(
    group_results: Mapping[str, Mapping[str, Any]],
    summary: pd.DataFrame,
    out_path: str | Path,
) -> Path:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.ticker import PercentFormatter
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    colors = {"lot100_mincomm5": "#1f77b4", "lot100_mincomm0": "#ff7f0e", "lot1_mincomm5": "#2ca02c", "lot1_mincomm0": "#d62728"}
    idx = summary.set_index("group")
    fig, axes = plt.subplots(2, 2, figsize=(13.5, 8.6))
    ax_cash, ax_pos, ax_bar_pos, ax_bar_cash = axes[0, 0], axes[0, 1], axes[1, 0], axes[1, 1]
    for g in GROUP_KEYS:
        nav = group_results[g]["nav_daily"].copy()
        nav["date"] = _to_dt(nav["date"])
        nav = nav.sort_values("date", kind="mergesort")
        cw = pd.to_numeric(nav["cash"], errors="coerce") / pd.to_numeric(nav["equity"], errors="coerce") * 100.0
        ax_cash.plot(nav["date"], cw, color=colors[g], linewidth=1.0, alpha=0.9, label=GROUP_BY_KEY[g]["short_label"])
        ax_pos.plot(nav["date"], pd.to_numeric(nav["n_positions"], errors="coerce"), color=colors[g], linewidth=0.9, alpha=0.85, drawstyle="steps-post", label=GROUP_BY_KEY[g]["short_label"])
    ax_cash.set_title("Daily cash weight (% of equity)")
    ax_cash.set_ylabel("cash / equity (%)")
    ax_cash.yaxis.set_major_formatter(PercentFormatter(xmax=100.0, decimals=0))
    ax_cash.grid(alpha=0.25)
    ax_cash.legend(fontsize=7.5, loc="upper right")
    ax_pos.set_title("Daily number of positions (nav_daily rows)")
    ax_pos.set_ylabel("positions held")
    ax_pos.grid(alpha=0.25)
    ax_pos.legend(fontsize=7.5, loc="best")
    short = [GROUP_BY_KEY[g]["short_label"] for g in GROUP_KEYS]
    pos_vals = [float(idx.loc[g, "rebalance_avg_positions"]) for g in GROUP_KEYS]
    cash_vals = [float(idx.loc[g, "avg_cash_weight"]) * 100.0 for g in GROUP_KEYS]
    bars1 = ax_bar_pos.bar(short, pos_vals, color=[colors[g] for g in GROUP_KEYS], alpha=0.9)
    ax_bar_pos.set_title("Rebalance-day average holdings (close rows, n=58)")
    ax_bar_pos.set_ylabel("positions")
    ax_bar_pos.set_ylim(0, max(pos_vals) * 1.22 if pos_vals else 1)
    for b, v in zip(bars1, pos_vals):
        ax_bar_pos.text(b.get_x() + b.get_width() / 2.0, b.get_height() + 0.15, f"{v:.2f}", ha="center", va="bottom", fontsize=8)
    ax_bar_pos.grid(axis="y", alpha=0.25)
    bars2 = ax_bar_cash.bar(short, cash_vals, color=[colors[g] for g in GROUP_KEYS], alpha=0.9)
    ax_bar_cash.set_title("Average daily cash weight (nav rows, n=1261)")
    ax_bar_cash.set_ylabel("cash / equity (%)")
    ax_bar_cash.yaxis.set_major_formatter(PercentFormatter(xmax=100.0, decimals=0))
    ax_bar_cash.set_ylim(0, max(cash_vals) * 1.22 if cash_vals else 1)
    for b, v in zip(bars2, cash_vals):
        ax_bar_cash.text(b.get_x() + b.get_width() / 2.0, b.get_height() + 0.8, f"{v:.2f}%", ha="center", va="bottom", fontsize=8)
    ax_bar_cash.grid(axis="y", alpha=0.25)
    fig.suptitle("Synthetic P1.3: 100,000 CNY account - lot size and minimum-commission decomposition", fontsize=12.5)
    fig.text(0.5, 0.012, "Synthetic data, engineering validation only. 58 periods (2020-01-31 signal to 2024-12-02 terminal); D_lightgbm Top30; only lot size and minimum commission changed.", ha="center", fontsize=8)
    fig.tight_layout(rect=(0.0, 0.035, 1.0, 0.955))
    fig.savefig(out, dpi=180, bbox_inches="tight")
    plt.close(fig)
    return out


def _artifact_entry(path: Path, category: str, group: str = "") -> dict[str, Any]:
    rows: Any = ""
    if path.suffix.lower() == ".csv":
        try:
            with path.open("r", encoding="utf-8") as fh:
                rows = max(sum(1 for _ in fh) - 1, 0)
        except Exception:
            rows = ""
    return {"category": category, "group": group, "file": _file_rel(path), "rows": rows, "bytes": int(path.stat().st_size), "sha256": sha256_file(path)}


def run_account_lot_decomposition(
    *,
    base_run: str | Path | None = None,
    out_dir: str | Path | None = None,
    reports_dir: str | Path | None = None,
    historical_ledger_dir: str | Path | None = None,
    make_figure: bool = True,
) -> dict[str, Any]:
    out = Path(out_dir) if out_dir is not None else DEFAULT_OUT_DIR
    if not out.is_absolute():
        out = PROJECT_ROOT / out
    reports = Path(reports_dir) if reports_dir is not None else DEFAULT_REPORTS_DIR
    if not reports.is_absolute():
        reports = PROJECT_ROOT / reports
    tables = reports / "tables"
    figures = reports / "figures"
    out.mkdir(parents=True, exist_ok=True)
    tables.mkdir(parents=True, exist_ok=True)
    figures.mkdir(parents=True, exist_ok=True)
    inputs = load_experiment(base_run)
    schedule = inputs["schedule"]
    targets = inputs["targets"]
    bars = inputs["bars"]
    results: dict[str, dict[str, Any]] = {}
    audits: dict[str, pd.DataFrame] = {}
    weight_devs: dict[str, pd.DataFrame] = {}
    weight_summaries: dict[str, dict[str, Any]] = {}
    summaries: list[dict[str, Any]] = []
    orders_by_group: dict[str, pd.DataFrame] = {}
    rejects_by_group: dict[str, pd.DataFrame] = {}
    for spec in GROUPS:
        g = str(spec["group"])
        res = run_group_account(spec, inputs)
        results[g] = res
        group_dir = out / g
        group_dir.mkdir(parents=True, exist_ok=True)
        for name in LEDGER_FILES:
            _write_csv(_add_sample(res[name]), group_dir / (name + ".csv"))
        audit = build_target_audit(schedule=schedule, targets=targets, bars=bars, result=res, group=g, lot=int(spec["lot"]), min_commission=float(spec["min_commission"]))
        audits[g] = audit
        _write_csv(audit, group_dir / "target_audit.csv")
        wd, wsum = build_weight_deviation(audit=audit, positions=res["positions"], nav=res["nav_daily"], schedule=schedule, group=g)
        weight_devs[g] = wd
        weight_summaries[g] = wsum
        summaries.append(summarise_group_account(group_spec=spec, result=res, audit=audit, weight_summary=wsum, schedule=schedule))
        orders_by_group[g] = res["orders"]
        rejects_by_group[g] = res["rejects"]
        write_json(group_dir / "config.json", {"group": g, "label": spec["label"], "lot": int(spec["lot"]), "min_commission": float(spec["min_commission"]), "fee_table": build_fee_table(float(spec["min_commission"])), "initial_cash": INITIAL_CASH, "strategy_id": STRATEGY_ID, "n_periods": int(len(schedule)), "baseline_run": _file_rel(inputs["base_run"])})
    summary = pd.DataFrame(summaries)
    audit_all = pd.concat([audits[g] for g in GROUP_KEYS], ignore_index=True)
    weight_all = pd.concat([weight_devs[g] for g in GROUP_KEYS], ignore_index=True)
    audit_all = audit_all.sort_values(["group", "signal_date", "symbol"], kind="mergesort").reset_index(drop=True)
    weight_all = weight_all.sort_values(["group", "signal_date"], kind="mergesort").reset_index(drop=True)
    effects = build_effects_table(summary)
    two_by_two = build_2x2_table(summary)
    path_sensitivity = build_path_sensitivity_table(summary)
    reference = build_reference_check(summary)
    unbought = build_unbought_reasons(audits, orders_by_group, rejects_by_group)
    order_outcomes = build_order_outcomes(orders_by_group)
    reject_reasons = build_reject_reasons(rejects_by_group, orders_by_group)
    unfilled_targets = build_unfilled_targets(audits)
    weight_summary_df = pd.DataFrame([{"group": g, **weight_summaries[g]} for g in GROUP_KEYS])
    fee_cols = ["group", "lot", "min_commission", "total_fees", "total_commission", "total_stamp_duty", "total_transfer_fee", "commission_share_of_fees", "stamp_duty_share_of_fees", "transfer_fee_share_of_fees", "buy_notional", "sell_notional", "total_notional", "effective_fee_bps", "effective_commission_bps", "effective_stamp_duty_sell_bps", "effective_transfer_bps", "buy_fee_bps", "sell_fee_bps", "n_fills", "n_buy_fills", "n_sell_fills", "n_min_commission_trades", "min_commission_share", "n_trades_commission_lt_5", "n_zero_commission_trades", "n_trades_below_20k", "share_trades_below_20k"]
    fee_breakdown = summary[fee_cols].copy()
    group_config = pd.DataFrame([{"group": spec["group"], "label": spec["label"], "lot": int(spec["lot"]), "min_commission": float(spec["min_commission"]), "commission_bps": float(FEE_TABLE["commission_bps"]), "transfer_fee_bps": float(FEE_TABLE["transfer_fee_bps"]), "stamp_duty_schedule": ";".join(str(x["effective_from"]) + ":" + str(x["bps"]) + "bp" for x in FEE_TABLE["stamp_duty_schedule"]), "fee_model": "structured_date_aware", "initial_cash": INITIAL_CASH, "strategy_id": STRATEGY_ID, "n_periods": int(len(schedule))} for spec in GROUPS])
    check_frames: list[pd.DataFrame] = []
    for spec in GROUPS:
        g = str(spec["group"])
        check_frames.append(validate_group_result(result=results[g], group_spec=spec, audit=audits[g], weight_dev=weight_devs[g], schedule=schedule, targets=targets, bars=bars, fee_table=build_fee_table(float(spec["min_commission"]))))
    checks = pd.concat(check_frames, ignore_index=True)
    checks_summary = checks.groupby("group").agg(n_checks=("passed", "size"), n_passed=("passed", "sum")).reset_index()
    checks_summary["n_failed"] = checks_summary["n_checks"] - checks_summary["n_passed"]
    checks_summary["all_passed"] = checks_summary["n_failed"] == 0
    checks_summary["_order"] = checks_summary["group"].map({g: i for i, g in enumerate(GROUP_KEYS)})
    checks_summary = checks_summary.sort_values("_order").drop(columns=["_order"]).reset_index(drop=True)
    historical = crosscheck_historical_ledger(out / "lot100_mincomm5", historical_ledger_dir)
    first_entry = pd.Timestamp(schedule["entry_date"].iloc[0])
    rb_entry = select_rebalance_hand_date(orders_by_group, schedule)
    first_label = "first_build_" + first_entry.strftime("%Y-%m-%d")
    rb_label = "rebalance_" + rb_entry.strftime("%Y-%m-%d")
    hand_first_details: list[pd.DataFrame] = []
    hand_first_summaries: list[dict[str, Any]] = []
    hand_rb_details: list[pd.DataFrame] = []
    hand_rb_summaries: list[dict[str, Any]] = []
    for spec in GROUPS:
        g = str(spec["group"])
        d1, s1 = build_hand_calculation(group_spec=spec, result=results[g], audit=audits[g], bars=bars, schedule=schedule, entry_date=first_entry, label=first_label)
        hand_first_details.append(d1)
        hand_first_summaries.append(s1)
        d2, s2 = build_hand_calculation(group_spec=spec, result=results[g], audit=audits[g], bars=bars, schedule=schedule, entry_date=rb_entry, label=rb_label)
        hand_rb_details.append(d2)
        hand_rb_summaries.append(s2)
    hand_first = pd.concat(hand_first_details, ignore_index=True)
    hand_first_summary = pd.DataFrame(hand_first_summaries)
    hand_rb = pd.concat(hand_rb_details, ignore_index=True)
    hand_rb_summary = pd.DataFrame(hand_rb_summaries)
    _write_csv(summary, tables / "p1_3_summary.csv")
    _write_csv(fee_breakdown, tables / "p1_3_fee_breakdown.csv")
    _write_csv(effects, tables / "p1_3_effects.csv")
    _write_csv(two_by_two, tables / "p1_3_2x2_metrics.csv")
    _write_csv(path_sensitivity, tables / "p1_3_path_sensitivity.csv")
    _write_csv(reference, tables / "p1_3_reference_check.csv")
    _write_csv(weight_all, tables / "p1_3_target_weight_deviation.csv")
    _write_csv(weight_summary_df, tables / "p1_3_target_weight_deviation_summary.csv")
    _write_csv(unbought, tables / "p1_3_unbought_reasons.csv")
    _write_csv(order_outcomes, tables / "p1_3_order_outcomes.csv")
    _write_csv(reject_reasons, tables / "p1_3_reject_reasons.csv")
    _write_csv(unfilled_targets, tables / "p1_3_unfilled_targets.csv")
    _write_csv(checks, tables / "p1_3_validation_checks.csv")
    _write_csv(checks_summary, tables / "p1_3_validation_summary.csv")
    _write_csv(historical, tables / "p1_3_historical_ledger_crosscheck.csv")
    _write_csv(_add_sample(hand_first), tables / "p1_3_hand_calc_first_build.csv")
    _write_csv(hand_first_summary, tables / "p1_3_hand_calc_first_build_summary.csv")
    _write_csv(_add_sample(hand_rb), tables / "p1_3_hand_calc_rebalance.csv")
    _write_csv(hand_rb_summary, tables / "p1_3_hand_calc_rebalance_summary.csv")
    _write_csv(group_config, tables / "p1_3_group_config.csv")
    _write_csv(summary, out / "summary.csv")
    _write_csv(checks, out / "checks.csv")
    _write_csv(reference, out / "reference_check.csv")
    _write_csv(group_config, out / "group_config.csv")
    fig_path = figures / FIG_NAME
    if make_figure:
        plot_cash_and_positions(results, summary, fig_path)
    else:
        fig_path = None
    readme_lines = [
        "# P1.3 account lot and minimum-commission decomposition (run directory)",
        "",
        "**Synthetic data, engineering and methodology validation only.** No real data, broker or live trading is involved.",
        "",
        "The four groups use the same demo-clean-01 sim42 dev D_lightgbm Top30 targets, the same " + str(len(schedule)) + " holding periods and 100,000 CNY initial cash. Only the trading unit (buy_min/buy_step/sell_step) and the minimum commission change; the date-aware commission (2.5 bp), transfer fee (0.1 bp) and sell stamp duty (10 bp from 2008-09-19, 5 bp from 2023-08-28) are unchanged.",
        "",
        "## Groups",
        "",
        "| group | lot | min commission | final equity (CNY) | annualized return | annualized vol | max drawdown | total fees (CNY) | effective fee (bp) | avg daily cash weight | rebalance avg holdings |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for r in summary.itertuples(index=False):
        readme_lines.append(f"| {r.group} | {r.lot} | {r.min_commission:.0f} | {r.final_equity:,.2f} | {r.annualized_return*100:.2f}% | {r.annualized_volatility*100:.2f}% | {r.max_drawdown*100:.2f}% | {r.total_fees:,.2f} | {r.effective_fee_bps:.2f} | {r.avg_cash_weight*100:.2f}% | {r.rebalance_avg_positions:.2f} |")
    readme_lines += [
        "",
        "Reference table reproduced: " + str(bool(reference["passed"].all())) + " (" + str(int(reference["passed"].sum())) + "/" + str(int(len(reference))) + " rows passed). Self-consistency validation: " + str(int(checks["passed"].sum())) + "/" + str(int(len(checks))) + " checks passed.",
        "",
        "## Files",
        "",
        "- `<group>/orders.csv, trades.csv, rejects.csv, cashflows.csv, nav_daily.csv, positions.csv, terminal_open.csv, open_equity_marks.csv, monthly_returns.csv`: independent continuous-account ledgers.",
        "- `<group>/target_audit.csv`: one row per target symbol per signal with raw/rounded target quantity, order, fill, reject and classification.",
        "- `summary.csv`, `checks.csv`, `reference_check.csv`, `group_config.csv`: copies of the main report tables.",
        "- `manifest.json`: inputs, code and ledger hashes, configuration and key effect numbers.",
        "- `artifact_manifest.csv`: SHA-256 and row counts for every generated artifact.",
        "- Report note: `reports/synthetic_v2/p1_3_account_note.md`; tables: `reports/synthetic_v2/tables/p1_3_*.csv`; figure: `reports/synthetic_v2/figures/p1_3_account_lot_cash.png`.",
        "",
        "## Reproduce",
        "",
        "```powershell",
        "Set-Location -LiteralPath F:\\量化\\QuantLab",
        ".\\.venv\\Scripts\\python.exe scripts\\p1_3_account_lot.py",
        ".\\.venv\\Scripts\\python.exe -m pytest tests\\test_account_lot_decomposition.py -q",
        "```",
        "",
        "## Denominator notes",
        "",
        "- Average daily cash weight = mean of nav_daily cash/equity over all " + str(int(len(results[GROUP_KEYS[0]]["nav_daily"]))) + " rows. The first row (2020-01-31, before the first entry) is 100% cash, so it raises the 1-share averages; the reference table uses this all-row definition.",
        "- Rebalance-day average holdings = mean of nav_daily n_positions on the " + str(int(summary["n_rebalance_periods"].iloc[0])) + " is_rebalance close rows. The open_equity_marks is_entry rows are pre-trade and are reported separately as rebalance_avg_positions_open_pretrade.",
        "- Reference values are comparison constants only and are not used to generate any result.",
        "",
    ]
    (out / "README.md").write_text("\n".join(readme_lines) + "\n", encoding="utf-8")
    entries: list[dict[str, Any]] = []
    for spec in GROUPS:
        g = str(spec["group"])
        for name in list(LEDGER_FILES) + ["target_audit"]:
            entries.append(_artifact_entry(out / g / (name + ".csv"), "run_ledger", g))
        entries.append(_artifact_entry(out / g / "config.json", "group_config", g))
    for name in ("summary.csv", "checks.csv", "reference_check.csv", "group_config.csv"):
        entries.append(_artifact_entry(out / name, "run_root_copy"))
    entries.append(_artifact_entry(out / "README.md", "run_readme"))
    for p in sorted(tables.glob("p1_3_*.csv")):
        if p.name == "p1_3_artifact_manifest.csv":
            continue
        entries.append(_artifact_entry(p, "report_table"))
    if fig_path is not None and fig_path.exists():
        entries.append(_artifact_entry(fig_path, "figure"))
    artifact_df = pd.DataFrame(entries)
    artifact_path = tables / "p1_3_artifact_manifest.csv"
    _write_csv(artifact_df, artifact_path)
    _write_csv(artifact_df, out / "artifact_manifest.csv")
    ledger_manifest: dict[str, Any] = {}
    for spec in GROUPS:
        g = str(spec["group"])
        gd = out / g
        led: dict[str, Any] = {}
        for name in list(LEDGER_FILES) + ["target_audit"]:
            p = gd / (name + ".csv")
            with p.open("r", encoding="utf-8") as fh:
                rows = max(sum(1 for _ in fh) - 1, 0)
            led[name] = {"file": _file_rel(p), "rows": rows, "bytes": int(p.stat().st_size), "sha256": sha256_file(p)}
        p = gd / "config.json"
        led["config"] = {"file": _file_rel(p), "bytes": int(p.stat().st_size), "sha256": sha256_file(p)}
        ledger_manifest[g] = led
    rules = inputs["market"]["security_rules"]
    original_rules = {col: sorted(int(x) for x in pd.to_numeric(rules[col], errors="coerce").dropna().unique()) for col in ("buy_min", "buy_step", "sell_step")}
    eff_ann = effects.loc[effects["metric"] == "annualized_return_pp"].set_index("effect_id")["value"].to_dict()
    source_files = ["quantlab/experiments/account_lot_decomposition.py", "scripts/p1_3_account_lot.py", "tests/test_account_lot_decomposition.py", "quantlab/experiments/cost_accounts.py", "quantlab/backtest/engine.py", "quantlab/backtest/broker.py", "quantlab/backtest/fees.py", "quantlab/portfolio/orders.py", "configs/demo.toml"]
    gi = git_info()
    manifest = {
        "experiment": "P1.3 account lot and minimum-commission decomposition",
        "generated_utc": utc_now_iso(),
        "code_fingerprint": code_fingerprint(),
        "code_fingerprint_note": "New module quantlab/experiments/account_lot_decomposition.py is inside the hashed package; shared business modules were not edited by this experiment. Baseline old fingerprint remains valid only for the pre-P1.3 source set.",
        "git": {"commit": gi.get("commit"), "dirty": gi.get("dirty")},
        "environment": environment_info(),
        "inputs": {"baseline_run": _file_rel(inputs["base_run"]), "targets": {"file": _file_rel(inputs["targets_path"]), "sha256": sha256_file(inputs["targets_path"])}, "schedule": {"file": _file_rel(inputs["schedule_path"]), "sha256": sha256_file(inputs["schedule_path"])}, "config": {"file": _file_rel(inputs["config_path"]), "sha256": sha256_file(inputs["config_path"])}, "snapshot": "synthetic/sim42", "snapshot_processed_manifest": {"file": "data/processed/synthetic/sim42/manifest.json", "sha256": _sha_or_empty(PROJECT_ROOT / "data" / "processed" / "synthetic" / "sim42" / "manifest.json")}, "snapshot_security_rules": {"file": "data/processed/synthetic/sim42/security_rules.parquet", "sha256": _sha_or_empty(PROJECT_ROOT / "data" / "processed" / "synthetic" / "sim42" / "security_rules.parquet")}, "snapshot_bars": {"file": "data/processed/synthetic/sim42/bars.parquet", "sha256": _sha_or_empty(PROJECT_ROOT / "data" / "processed" / "synthetic" / "sim42" / "bars.parquet")}},
        "parameters": {"strategy_id": STRATEGY_ID, "sample": "dev", "initial_cash": INITIAL_CASH, "signal_years": list(PERIOD_YEARS), "n_periods": int(len(schedule)), "n_targets": int(len(targets)), "targets_per_period": int(targets.groupby("signal_date").size().iloc[0]), "first_signal_date": str(pd.Timestamp(schedule["signal_date"].iloc[0]).date()), "first_entry_date": str(pd.Timestamp(schedule["entry_date"].iloc[0]).date()), "last_signal_date": str(pd.Timestamp(schedule["signal_date"].iloc[-1]).date()), "terminal_date": str(pd.Timestamp(schedule["next_entry_date"].iloc[-1]).date()), "only_changed": ["trading unit: buy_min/buy_step/sell_step", "minimum commission"], "fee_table_base": copy.deepcopy(FEE_TABLE), "fees_date_aware": True},
        "groups": [{"group": spec["group"], "label": spec["label"], "lot": int(spec["lot"]), "min_commission": float(spec["min_commission"]), "fee_table": build_fee_table(float(spec["min_commission"]))} for spec in GROUPS],
        "rule_override": {"table": "market[security_rules] (as-of dated frame consumed by engine._make_rules_lookup)", "fields_set": ["buy_min", "buy_step", "sell_step"], "rows": int(len(rules)), "original_values": original_rules, "other_rule_fields_unchanged": True, "note": "All dated rule rows were set to the group lot; other fields (limits, tradability flags) and dates were not changed. Engine has no config-level security_rules override; the market table is the effective route."},
        "reference_values": {"source": REFERENCE_SOURCE, "table": REFERENCE_TABLE, "s1_5_100k": list(REFERENCE_S151_100K), "usage": "comparison only; never read by the simulation or metrics"},
        "effects_annualized_return_pp": {k: float(v) for k, v in eff_ann.items()},
        "verification": {"reference_rows": int(len(reference)), "reference_passed": int(reference["passed"].sum()), "reference_all_passed": bool(reference["passed"].all()), "checks_rows": int(len(checks)), "checks_passed": int(checks["passed"].sum()), "checks_failed": int((~checks["passed"]).sum()), "checks_all_passed": bool(checks["passed"].all()), "historical_crosscheck_all_passed": None if historical["passed"].isna().any() else bool(historical["passed"].all())},
        "hand_calculation": {"first_build_date": str(first_entry.date()), "rebalance_date": str(rb_entry.date())},
        "outputs": {"out_dir": _file_rel(out), "tables": _file_rel(tables), "figure": _file_rel(fig_path) if fig_path is not None else None, "artifact_manifest": {"file": _file_rel(artifact_path), "sha256": sha256_file(artifact_path), "row_count": int(len(artifact_df))}, "note": "reports/synthetic_v2/p1_3_account_note.md"},
        "source_files_sha256": {f: _sha_or_empty(PROJECT_ROOT / f) for f in source_files},
        "ledgers": ledger_manifest,
        "notes": ["Synthetic engineering validation only; no real data, broker or live trading.", "1-share lot is a counterfactual; minimum commission is a scenario assumption, not a live broker contract.", "Reference values from the task book and S1.5 are comparison constants only.", "Single price path: the 1-share groups had more invested capital in a rising path; this does not establish that 1-share trading necessarily raises returns.", "Average daily cash weight includes the 2020-01-31 pre-entry row at 100% cash. Rebalance average holdings use post-trade nav close rows; open is_entry rows are pre-trade.", "Slippage and market impact are not modelled; no shared business module was edited by this experiment."],
    }
    write_json(out / "manifest.json", manifest)
    return {
        "summary": summary, "effects": effects, "two_by_two": two_by_two, "path_sensitivity": path_sensitivity, "reference": reference,
        "weight_dev": weight_all, "weight_summary": weight_summary_df, "target_audit": audit_all, "unbought": unbought,
        "order_outcomes": order_outcomes, "reject_reasons": reject_reasons, "unfilled_targets": unfilled_targets, "checks": checks,
        "checks_summary": checks_summary, "historical_crosscheck": historical, "hand_first": hand_first, "hand_first_summary": hand_first_summary,
        "hand_rebalance": hand_rb, "hand_rebalance_summary": hand_rb_summary, "group_config": group_config, "artifact_manifest": artifact_df,
        "manifest": manifest, "results": results, "paths": {"out_dir": out, "tables_dir": tables, "figures_dir": figures, "figure": fig_path, "artifact_manifest": artifact_path},
        "hand_dates": {"first_entry": first_entry, "rebalance": rb_entry},
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m quantlab.experiments.account_lot_decomposition")
    parser.add_argument("--base-run", default=None, help="baseline demo run directory with audit/strategy_targets.parquet")
    parser.add_argument("--out", default=None, help="run output directory (default runs/synthetic_v2/p1_3_accounts)")
    parser.add_argument("--reports-dir", default=None, help="report directory (default reports/synthetic_v2)")
    parser.add_argument("--historical-ledger-dir", default=None, help="optional historical 100k ledger directory for cross-check")
    parser.add_argument("--no-figure", action="store_true", help="skip figure generation")
    args = parser.parse_args(argv)
    result = run_account_lot_decomposition(base_run=args.base_run, out_dir=args.out, reports_dir=args.reports_dir, historical_ledger_dir=args.historical_ledger_dir, make_figure=not args.no_figure)
    summary = result["summary"]
    cols = ["group", "lot", "min_commission", "final_equity", "annualized_return", "annualized_volatility", "max_drawdown", "total_fees", "effective_fee_bps", "avg_cash_weight", "rebalance_avg_positions"]
    print(summary[cols].to_string(index=False))
    print()
    print("checks passed: " + str(int(result["checks"]["passed"].sum())) + "/" + str(int(len(result["checks"]))))
    print("reference passed: " + str(int(result["reference"]["passed"].sum())) + "/" + str(int(len(result["reference"]))))
    print("historical crosscheck: " + str(result["manifest"]["verification"]["historical_crosscheck_all_passed"]))
    print("outputs: " + str(result["paths"]["out_dir"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())