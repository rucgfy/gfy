"""S1.5 cost/account experiment: date-aware fees, minimum commission and account size."""

from __future__ import annotations

import argparse
import copy
import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from ..artifacts import PROJECT_ROOT, code_fingerprint, utc_now_iso, write_json
from ..backtest.engine import run_strategy
from ..backtest.fees import load_fee_schedule
from ..config import load_config
from ..data.ingest import load_snapshot
from ..reporting.performance import daily_returns_from_nav, summarise_strategy

ACCOUNT_SIZES = [100_000.0, 300_000.0, 1_000_000.0, 10_000_000.0]
FEE_TABLE: dict[str, Any] = {
    "enabled": True,
    "commission_bps": 2.5,
    "min_commission": 5.0,
    "transfer_fee_bps": 0.1,
    "stamp_duty_schedule": [
        {"effective_from": "2008-09-19", "bps": 10.0},
        {"effective_from": "2023-08-28", "bps": 5.0},
    ],
}


def _ledger_metrics(res: dict[str, Any], size: float) -> dict[str, Any]:
    trades = res["trades"].copy()
    orders = res["orders"].copy()
    nav = res["nav_daily"].copy()
    mr = res["monthly_returns"].copy()
    sm = summarise_strategy(
        sample="dev", strategy_id="D_lightgbm", monthly_returns=mr, nav_daily=nav,
        benchmark_returns=None, annual_rf=0.0, trading_days=252,
    )
    notional = pd.to_numeric(trades["notional"], errors="coerce") if not trades.empty else pd.Series(dtype=float)
    fee = pd.to_numeric(trades["fee"], errors="coerce") if not trades.empty else pd.Series(dtype=float)
    comm = pd.to_numeric(trades["commission"], errors="coerce") if "commission" in trades.columns else fee
    stamp = pd.to_numeric(trades["stamp_duty"], errors="coerce") if "stamp_duty" in trades.columns else pd.Series(0.0, index=trades.index)
    transfer = pd.to_numeric(trades["transfer_fee"], errors="coerce") if "transfer_fee" in trades.columns else pd.Series(0.0, index=trades.index)
    buys = trades.loc[trades["side"] == "buy"] if not trades.empty else trades
    sells = trades.loc[trades["side"] == "sell"] if not trades.empty else trades
    buy_notional = float(pd.to_numeric(buys["notional"], errors="coerce").sum()) if not buys.empty else 0.0
    sell_notional = float(pd.to_numeric(sells["notional"], errors="coerce").sum()) if not sells.empty else 0.0
    total_notional = float(notional.sum())
    min_comm_count = int((pd.to_numeric(comm, errors="coerce").fillna(0.0).round(2) == 5.0).sum())
    below_20k = int((notional < 20_000.0).sum())
    eq = pd.to_numeric(nav["equity"], errors="coerce")
    cash = pd.to_numeric(nav["cash"], errors="coerce")
    avg_cash_weight = float((cash / eq).dropna().mean()) if len(nav) else float("nan")
    out = {
        "strategy_id": "D_lightgbm",
        "initial_cash": float(size),
        "final_equity": float(res["terminal_open"]["equity"].iloc[0]),
        "final_nav": float(res["terminal_open"]["nav"].iloc[0]),
        "annualized_return": sm.get("annualized_return"),
        "annualized_volatility": sm.get("annualized_volatility"),
        "sharpe_ratio": sm.get("sharpe_ratio"),
        "max_drawdown": sm.get("max_drawdown"),
        "mean_turnover_one_way": sm.get("mean_turnover_one_way"),
        "total_fees": float(fee.sum()),
        "total_commission": float(comm.sum()),
        "total_stamp_duty": float(stamp.sum()),
        "total_transfer_fee": float(transfer.sum()),
        "buy_notional": buy_notional,
        "sell_notional": sell_notional,
        "total_notional": total_notional,
        "effective_fee_bps": float(fee.sum() / total_notional * 10000.0) if total_notional > 0 else float("nan"),
        "effective_commission_bps": float(comm.sum() / total_notional * 10000.0) if total_notional > 0 else float("nan"),
        "realized_stamp_duty_sell_bps": float(stamp.sum() / sell_notional * 10000.0) if sell_notional > 0 else float("nan"),
        "realized_transfer_bps": float(transfer.sum() / total_notional * 10000.0) if total_notional > 0 else float("nan"),
        "avg_cash_weight": avg_cash_weight,
        "n_orders": int(len(orders)),
        "n_fills": int(len(trades)),
        "n_partial_orders": int((orders["status"] == "partial").sum()) if not orders.empty and "status" in orders.columns else 0,
        "n_rejected_orders": int((orders["status"] == "rejected").sum()) if not orders.empty and "status" in orders.columns else 0,
        "n_min_commission_trades": min_comm_count,
        "min_commission_share": min_comm_count / len(trades) if len(trades) else float("nan"),
        "n_trades_below_20k": below_20k,
        "share_trades_below_20k": below_20k / len(trades) if len(trades) else float("nan"),
    }
    return out


def run_cost_experiment(out_dir: str | Path | None = None) -> dict[str, Any]:
    out = Path(out_dir) if out_dir is not None else (PROJECT_ROOT / "runs" / "s1_5" / "costs")
    out.mkdir(parents=True, exist_ok=True)
    cfg = load_config(str(PROJECT_ROOT / "configs" / "demo.toml"))
    base_run = PROJECT_ROOT / "runs" / "demo-clean-01"
    if not (base_run / "audit" / "strategy_targets.parquet").exists():
        raise FileNotFoundError("baseline demo-clean-01 targets are required for the cost experiment")
    sched_all = pd.read_csv(base_run / "audit" / "schedule.csv")
    sched_all["signal_date"] = pd.to_datetime(sched_all["signal_date"])
    for c in ("entry_date", "next_signal_date", "next_entry_date"):
        sched_all[c] = pd.to_datetime(sched_all[c])
    sched = sched_all.loc[sched_all["signal_date"].dt.year.isin([2020, 2021, 2022, 2023, 2024])].copy()
    targets = pd.read_parquet(base_run / "audit" / "strategy_targets.parquet")
    targets["signal_date"] = pd.to_datetime(targets["signal_date"])
    d_tg = targets.loc[(targets["sample"] == "dev") & (targets["strategy_id"] == "D_lightgbm")].copy()
    d_tg = d_tg.loc[d_tg["signal_date"].isin(set(sched["signal_date"]))].drop(columns=["strategy_id", "sample"], errors="ignore")
    tables = load_snapshot("synthetic", "sim42", date_cutoff=cfg["dev_end"], config=cfg)
    market = {k: tables[k] for k in ("bars", "security_rules", "events", "calendar")}
    rows: list[dict[str, Any]] = []
    for size in ACCOUNT_SIZES:
        cfg_f = copy.deepcopy(cfg)
        cfg_f["fees"] = copy.deepcopy(FEE_TABLE)
        res = run_strategy(sched, d_tg, market, cfg_f, strategy_id="D_lightgbm", initial_cash=float(size))
        row = _ledger_metrics(res, size)
        row["fee_model"] = "structured_date_aware"
        rows.append(row)
        sub = out / f"size_{int(size)}" / "ledger"
        sub.mkdir(parents=True, exist_ok=True)
        for name in (
            "orders", "trades", "rejects", "cashflows", "nav_daily",
            "positions", "terminal_open", "open_equity_marks", "monthly_returns",
        ):
            obj = res[name]
            if isinstance(obj, pd.DataFrame):
                obj = obj.copy()
                if "sample" not in obj.columns:
                    obj.insert(0, "sample", "dev")
                if name in ("nav_daily", "open_equity_marks", "monthly_returns"):
                    obj.to_csv(sub / f"{name}.csv", index=False)
                else:
                    obj.to_parquet(sub / f"{name}.parquet", index=False)
    # Fixed-bps 10m reference (same targets) for interpreting the dated fee schedule.
    res_fixed = run_strategy(sched, d_tg, market, cfg, strategy_id="D_lightgbm", initial_cash=10_000_000.0)
    fixed_row = _ledger_metrics(res_fixed, 10_000_000.0)
    fixed_row["fee_model"] = "legacy_5bp"
    fixed_row["total_commission"] = fixed_row["total_fees"]
    rows.append(fixed_row)
    summary = pd.DataFrame(rows)
    summary["account_size"] = summary["initial_cash"].map(lambda x: f"{int(x):,}")
    summary.to_csv(out / "summary.csv", index=False)
    # Fee boundary checks directly from the model.
    fs = load_fee_schedule(FEE_TABLE)
    boundary = []
    for d in ["2023-08-25", "2023-08-27", "2023-08-28", "2023-08-29"]:
        for side in ("buy", "sell"):
            f = fs.fee_for_fill(side, 100_000.0, d)
            boundary.append({"trade_date": d, "side": side, "notional": 100_000.0, **f})
    pd.DataFrame(boundary).to_csv(out / "fee_boundary_checks.csv", index=False)
    sizes = []
    for notional in [3_333.33, 10_000.0, 20_000.0, 33_333.33, 100_000.0]:
        f = fs.fee_for_fill("buy", notional, "2024-06-03")
        f["effective_commission_bps"] = f["commission"] / notional * 10000.0
        sizes.append({"notional": notional, **f})
    pd.DataFrame(sizes).to_csv(out / "min_commission_checks.csv", index=False)
    manifest = {
        "generated_utc": utc_now_iso(),
        "code_fingerprint": code_fingerprint(),
        "config_path": "configs/demo.toml",
        "baseline_targets": "runs/demo-clean-01/audit/strategy_targets.parquet (sample=dev, strategy=D_lightgbm)",
        "n_periods": int(len(sched)),
        "account_sizes": ACCOUNT_SIZES,
        "fee_table": FEE_TABLE,
        "notes": ["Synthetic engineering validation only; fee table is a scenario assumption, not a live broker contract.", "Slippage and market impact are not modelled."],
    }
    write_json(out / "manifest.json", manifest)
    print(summary[["account_size", "fee_model", "final_equity", "annualized_return", "total_fees", "effective_fee_bps", "avg_cash_weight", "n_partial_orders", "n_rejected_orders", "n_min_commission_trades"]].to_string(index=False))
    return {"summary": summary.to_dict("records"), "out": str(out)}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m quantlab.experiments.cost_accounts")
    p.add_argument("--out", default=None)
    args = p.parse_args(argv)
    run_cost_experiment(args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
