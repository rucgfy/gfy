"""Independent artifact verification and two-run reproducibility comparison."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Optional

import numpy as np
import pandas as pd

from ..artifacts import PROJECT_ROOT, sha256_file, utc_now_iso
from ..config import config_for_manifest
from ..errors import InputError

TOL = 1e-8
MONEY_TOL = 0.01

BASE_FILES = [
    "manifest.json", "config.json", "report.md",
    "figures/nav.png", "figures/drawdown.png", "figures/ic.png", "figures/quintiles.png", "figures/costs.png",
    "ledger/nav_daily.csv", "ledger/orders.parquet", "ledger/trades.parquet",
    "ledger/positions.parquet", "ledger/cashflows.parquet",
    "metrics/summary.csv", "metrics/monthly_returns.csv", "metrics/annual_returns.csv",
    "metrics/top30_metrics.csv", "metrics/comparisons.csv", "metrics/stress.csv", "metrics/excluded_periods.csv",
    "research/scores.parquet", "research/targets.parquet", "research/labels.parquet",
    "research/monthly_ic.csv", "research/quintile_returns.csv",
    "audit/schedule.csv", "audit/coverage.csv", "audit/experiment_log.csv",
]
DEMO_FILES = BASE_FILES + [
    "research/predictions.parquet", "research/model_predictions.parquet",
    "research/features.parquet", "ledger/open_equity_marks.parquet", "ledger/terminal_open.parquet",
    "ledger/rejects.parquet", "audit/fold_audit.csv", "audit/model_trials.csv",
    "audit/strategy_targets.parquet", "audit/weight_audit.csv",
]


class CheckLog:
    def __init__(self) -> None:
        self.checks: list[dict] = []

    def add(self, name: str, ok: bool, detail: str = "") -> None:
        self.checks.append({"name": name, "passed": bool(ok), "detail": str(detail)})

    def check(self, name: str, ok: bool, detail: str = "") -> bool:
        self.add(name, ok, detail)
        return bool(ok)

    @property
    def passed(self) -> bool:
        return all(c["passed"] for c in self.checks)

    @property
    def errors(self) -> list[str]:
        return [f"{c['name']}: {c['detail']}" for c in self.checks if not c["passed"]]


def _num(x) -> float:
    return float(pd.to_numeric(x, errors="coerce"))


def _verify_accounting(run_dir: Path, manifest: Mapping[str, Any], log: CheckLog) -> None:
    cfg = manifest.get("config", {})
    initial_cash = float(cfg.get("initial_cash", 1.0))
    nav_path = run_dir / "ledger" / "nav_daily.csv"
    if not nav_path.exists():
        log.check("ledger.nav_daily_exists", False, str(nav_path))
        return
    nav = pd.read_csv(nav_path)
    required = {"date", "cash", "receivable", "stock_value", "equity", "nav"}
    log.check("ledger.nav_daily_columns", required.issubset(nav.columns), f"missing={sorted(required - set(nav.columns))}")
    if not required.issubset(nav.columns) or nav.empty:
        return
    nav["date"] = pd.to_datetime(nav["date"], errors="coerce")
    gap = (nav["cash"] + nav["receivable"] + nav["stock_value"] - nav["equity"]).abs()
    tol = np.maximum(1e-6, 1e-9 * nav["equity"].abs())
    log.check("ledger.accounting_identity", bool((gap <= tol).all()), f"max_abs_gap={gap.max():.8g}")
    log.check("ledger.nonnegative_cash", bool((nav["cash"] >= -1e-6).all()), f"min_cash={nav['cash'].min():.4f}")
    log.check("ledger.positive_equity", bool((nav["equity"] > 0).all()), f"min_equity={nav['equity'].min():.4f}")
    nav_err = (pd.to_numeric(nav["nav"], errors="coerce") - nav["equity"] / initial_cash).abs()
    log.check("ledger.nav_equals_equity_over_initial", bool((nav_err <= 1e-7 * np.maximum(1.0, nav["nav"].abs())).all()),
              f"max_abs_gap={nav_err.max():.3g}")
    if "drawdown" in nav.columns:
        log.check("ledger.drawdown_nonpositive", bool((pd.to_numeric(nav["drawdown"], errors="coerce").fillna(0) <= 1e-12).all()))
    log.check("ledger.nav_dates_unique_by_strategy", not nav.duplicated(["sample", "strategy_id", "date"]).any() if "strategy_id" in nav.columns else not nav.duplicated(["date"]).any())

    for name in ["orders", "trades", "positions", "cashflows"]:
        path = run_dir / "ledger" / f"{name}.parquet"
        if not path.exists():
            log.check(f"ledger.{name}_exists", False, str(path))
            continue
        try:
            df = pd.read_parquet(path)
            log.check(f"ledger.{name}_readable", True, f"rows={len(df)}")
        except Exception as exc:
            log.check(f"ledger.{name}_readable", False, str(exc))
            continue
        if name == "positions" and not df.empty:
            qty = pd.to_numeric(df.get("qty"), errors="coerce")
            log.check("ledger.no_short_positions", bool((qty >= -1e-9).all()), f"min_qty={qty.min()}")
            if {"qty", "mark_price", "market_value"}.issubset(df.columns):
                err = (df["qty"] * df["mark_price"] - df["market_value"]).abs()
                log.check("ledger.position_market_value", bool((err <= np.maximum(1e-4, 1e-8 * df["market_value"].abs())).all()),
                          f"max_abs_gap={err.max():.5g}")
        if name == "trades" and not df.empty:
            log.check("ledger.trades_have_no_zero_qty", bool((pd.to_numeric(df["fill_qty"], errors="coerce") > 0).all()))
            if {"notional", "fee"}.issubset(df.columns):
                fees_cfg = cfg.get("fees") if isinstance(cfg, Mapping) else None
                structured = isinstance(fees_cfg, Mapping) and bool(fees_cfg.get("enabled", False))
                if structured:
                    from ..backtest.fees import load_fee_schedule
                    schedule = load_fee_schedule(fees_cfg)
                    fee_vals = pd.to_numeric(df["fee"], errors="coerce")
                    exp_total = []
                    exp_comm = []
                    exp_stamp = []
                    exp_transfer = []
                    for row in df.itertuples(index=False):
                        parts = schedule.fee_for_fill(str(row.side), float(row.notional), pd.Timestamp(row.date))
                        exp_total.append(parts["total"])
                        exp_comm.append(parts["commission"])
                        exp_stamp.append(parts["stamp_duty"])
                        exp_transfer.append(parts["transfer_fee"])
                    exp_total_s = pd.Series(exp_total, index=df.index, dtype=float)
                    err = (fee_vals - exp_total_s).abs()
                    log.check("ledger.fees_match_schedule", bool((err <= 1e-6).all()),
                              f"structured fee max_abs_gap={err.max():.5g}")
                    comp_cols = ["commission", "stamp_duty", "transfer_fee"]
                    if set(comp_cols).issubset(df.columns):
                        comp_err = (
                            pd.to_numeric(df["commission"], errors="coerce").fillna(0.0)
                            + pd.to_numeric(df["stamp_duty"], errors="coerce").fillna(0.0)
                            + pd.to_numeric(df["transfer_fee"], errors="coerce").fillna(0.0)
                            - fee_vals.fillna(0.0)
                        ).abs()
                        log.check("ledger.fee_components_sum_to_total", bool((comp_err <= 1e-6).all()),
                                  f"max_abs_gap={comp_err.max():.5g}")
                        for col, exp_vals in [("commission", exp_comm), ("stamp_duty", exp_stamp), ("transfer_fee", exp_transfer)]:
                            e = (pd.to_numeric(df[col], errors="coerce") - pd.Series(exp_vals, index=df.index, dtype=float)).abs()
                            log.check(f"ledger.{col}_matches_schedule", bool((e <= 1e-6).all()), f"max_abs_gap={e.max():.5g}")
                else:
                    bps = float(cfg.get("cost_bps_each_side", 5.0))
                    exp = pd.to_numeric(df["notional"], errors="coerce") * bps / 10000.0
                    err = (pd.to_numeric(df["fee"], errors="coerce") - exp).abs()
                    log.check("ledger.fees_match_bps", bool((err <= np.maximum(1e-4, 1e-9 * exp.abs())).all()),
                              f"bps={bps} max_abs_gap={err.max():.5g}")
        if name == "orders" and not df.empty and {"requested_qty", "filled_qty", "rejected_qty"}.issubset(df.columns):
            diff = (pd.to_numeric(df["requested_qty"], errors="coerce") - pd.to_numeric(df["filled_qty"], errors="coerce")
                    - pd.to_numeric(df["rejected_qty"], errors="coerce")).abs()
            log.check("ledger.order_qty_conservation", bool((diff <= 1e-8).all()), f"max_abs_gap={diff.max():.5g}")
        if name == "cashflows" and not df.empty:
            log.check("ledger.cashflows_present", True, f"types={sorted(df['cashflow_type'].dropna().unique().tolist()) if 'cashflow_type' in df.columns else 'n/a'}")

    # Reconcile terminal open vs last nav/period if available.
    term_path = run_dir / "ledger" / "terminal_open.parquet"
    if term_path.exists():
        try:
            term = pd.read_parquet(term_path)
            if not term.empty and {"sample", "strategy_id", "equity"}.issubset(term.columns):
                log.check("ledger.terminal_open_positive", bool((pd.to_numeric(term["equity"], errors="coerce") > 0).all()))
        except Exception as exc:
            log.check("ledger.terminal_open_readable", False, str(exc))


def _verify_time(run_dir: Path, manifest: Mapping[str, Any], log: CheckLog) -> None:
    fold_path = run_dir / "audit" / "fold_audit.csv"
    if not fold_path.exists():
        log.add("time.fold_audit_optional", True, "not present (smoke)")
        return
    try:
        fa = pd.read_csv(fold_path)
    except Exception as exc:
        log.check("time.fold_audit_readable", False, str(exc))
        return
    log.check("time.fold_audit_rows", len(fa) > 0, f"rows={len(fa)}")
    if not fa.empty and "train_max_label_end" in fa.columns and "validation_start" in fa.columns:
        tr = pd.to_datetime(fa["train_max_label_end"], errors="coerce", utc=True)
        vs = pd.to_datetime(fa["validation_start"], errors="coerce", utc=True)
        ok = (tr.isna() | vs.isna() | (tr < vs)).all()
        log.check("time.train_purged_before_validation_start", bool(ok), "train label_end must be < validation_start")
    if not fa.empty and "val_max_label_end" in fa.columns and "fit_asof" in fa.columns:
        vmax = pd.to_datetime(fa["val_max_label_end"], errors="coerce", utc=True)
        fit = pd.to_datetime(fa["fit_asof"], errors="coerce", utc=True)
        ok = (vmax.isna() | fit.isna() | (vmax < fit)).all()
        log.check("time.val_matured_before_fit_asof", bool(ok), "validation label_end must be < fit_asof")
    if not fa.empty and "test_score_rows" in fa.columns and "test_score_months" in fa.columns:
        log.check("time.test_months_present", bool((pd.to_numeric(fa["test_score_months"], errors="coerce") > 0).all()))

    pred_path = run_dir / "research" / "predictions.parquet"
    if pred_path.exists():
        p = pd.read_parquet(pred_path)
        if not p.empty and {"signal_date", "training_cutoff"}.issubset(p.columns):
            sd = pd.to_datetime(p["signal_date"], errors="coerce", utc=True)
            cut = pd.to_datetime(p["training_cutoff"], errors="coerce", utc=True)
            ok = (sd > cut).all()
            log.check("time.predictions_after_training_cutoff", bool(ok), "signal_date must be after fit_asof")
        if not p.empty and {"model_id", "signal_date", "symbol"}.issubset(p.columns):
            log.check("time.prediction_keys_unique", not p.duplicated(["model_id", "signal_date", "symbol"]).any())
    lab_path = run_dir / "research" / "labels.parquet"
    if lab_path.exists():
        lab = pd.read_parquet(lab_path)
        if not lab.empty and {"signal_date", "label_end"}.issubset(lab.columns):
            log.check("time.label_end_after_entry", bool((pd.to_datetime(lab["label_end"], errors="coerce", utc=True)
                                                          > pd.to_datetime(lab["signal_date"], errors="coerce", utc=True)).fillna(False).all()))


def _verify_synthetic_disclosure(run_dir: Path, manifest: Mapping[str, Any], log: CheckLog) -> None:
    if not manifest.get("synthetic"):
        return
    rep = (run_dir / "report.md").read_text(encoding="utf-8") if (run_dir / "report.md").exists() else ""
    log.check("disclosure.report_says_synthetic", ("模拟数据" in rep or "合成数据" in rep), "report must visibly label synthetic")
    log.check("disclosure.report_not_claiming_real", ("真实市场表现" not in rep or "不是" in rep or "不能" in rep),
              "report must not present synthetic as real")
    if manifest.get("run_level") == "S1_offline":
        log.check("disclosure.s1_is_demo", manifest.get("stage") == "demo", "S1 offline is only the demo stage")


def _compare_frames(path_rel: str, a: Path, b: Path, keys: list[str], numeric: list[str], log: CheckLog) -> None:
    pa, pb = a / path_rel, b / path_rel
    if not pa.exists() or not pb.exists():
        log.check(f"compare.{path_rel}.exists", False, "missing in one run")
        return
    try:
        if pa.suffix == ".parquet":
            da, db = pd.read_parquet(pa), pd.read_parquet(pb)
        else:
            da, db = pd.read_csv(pa), pd.read_csv(pb)
    except Exception as exc:
        log.check(f"compare.{path_rel}.readable", False, str(exc))
        return
    if da.empty and db.empty:
        log.check(f"compare.{path_rel}", True, "both empty")
        return
    if da.empty or db.empty:
        log.check(f"compare.{path_rel}.shape", False, f"rows {len(da)} vs {len(db)}")
        return
    for d in (da, db):
        for k in keys:
            if k in d.columns and k not in {"sample"}:
                if "date" in k or "signal" in k or "execution" in k:
                    d[k] = pd.to_datetime(d[k], errors="coerce").astype(str)
    keys = [k for k in keys if k in da.columns and k in db.columns]
    try:
        ma = da.sort_values(keys).reset_index(drop=True)
        mb = db.sort_values(keys).reset_index(drop=True)
    except Exception as exc:
        log.check(f"compare.{path_rel}.sortable", False, str(exc))
        return
    if len(ma) != len(mb):
        log.check(f"compare.{path_rel}.rows", False, f"{len(ma)} vs {len(mb)}")
        return
    ok = True
    detail = ""
    for c in numeric:
        if c not in ma.columns or c not in mb.columns:
            continue
        va = pd.to_numeric(ma[c], errors="coerce")
        vb = pd.to_numeric(mb[c], errors="coerce")
        same_nan = va.isna() & vb.isna()
        diff = (va - vb).abs()
        bad = (~same_nan) & ((diff > TOL) | (va.isna() ^ vb.isna()))
        if bad.any():
            ok = False
            detail = f"{c}: {int(bad.sum())} mismatches, max={diff.max():.3g}"
            break
    log.check(f"compare.{path_rel}", bool(ok), detail + f" rows={len(ma)}")


def verify_run(run_id: str, compare_run_id: Optional[str] = None, *, runs_root: Optional[Path] = None) -> dict:
    root = Path(runs_root) if runs_root is not None else (PROJECT_ROOT / "runs")
    run_dir = root / run_id
    log = CheckLog()
    if not run_dir.exists():
        raise InputError(f"run not found: {run_id}")
    try:
        manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    except Exception as exc:
        result = {"run_id": run_id, "passed": False, "checks": [{"name": "manifest.readable", "passed": False, "detail": str(exc)}], "errors": [str(exc)]}
        return result

    stage = manifest.get("stage")
    required = DEMO_FILES if stage in {"demo", "dev", "final"} else BASE_FILES
    missing = [f for f in required if not (run_dir / f).exists()]
    log.check("artifacts.required_files_exist", not missing, f"missing={missing}")

    # Hash verification: manifest.outputs must match files currently on disk.
    outputs = manifest.get("outputs", {})
    bad_hash = []
    for rel, expected in outputs.items():
        p = run_dir / rel
        if not p.exists():
            bad_hash.append(f"{rel}:missing")
        elif sha256_file(p) != expected:
            bad_hash.append(f"{rel}:changed")
    log.check("artifacts.hashes_match_manifest", not bad_hash, f"mismatches={bad_hash[:8]}")

    # Input snapshot hashes.
    inp = manifest.get("input_snapshot", {})
    src, snap = inp.get("source"), inp.get("snapshot")
    if src and snap and inp.get("files"):
        d = PROJECT_ROOT / "data" / "processed" / src / snap
        bad = []
        for rel, expected in inp["files"].items():
            p = d / rel
            if not p.exists() or sha256_file(p) != expected:
                bad.append(rel)
        log.check("input_snapshot.hashes_match", not bad, f"mismatches={bad[:8]}")

    _verify_accounting(run_dir, manifest, log)
    _verify_time(run_dir, manifest, log)
    _verify_synthetic_disclosure(run_dir, manifest, log)

    # Core artifact sanity.
    try:
        sm = pd.read_csv(run_dir / "metrics" / "summary.csv")
        if stage != "smoke":
            log.check("metrics.summary_not_empty", not sm.empty)
            log.check("metrics.has_six_strategies", {"A_equal_weight", "B_equal_score", "C_ridge", "D_lightgbm", "E1_inverse_vol", "E2_min_variance"}.issubset(set(sm["strategy_id"])),
                      f"strategies={sorted(sm['strategy_id'].unique())}")
        else:
            log.check("metrics.summary_not_empty", not sm.empty)
    except Exception as exc:
        log.check("metrics.summary_readable", False, str(exc))
    try:
        mi = pd.read_csv(run_dir / "research" / "monthly_ic.csv")
        if stage != "smoke":
            log.check("research.monthly_ic_has_models", {"equal_score", "ridge", "lightgbm"}.issubset(set(mi["model_id"])), f"models={sorted(mi['model_id'].dropna().unique())}")
            log.check("research.monthly_ic_has_two_samples", {"dev", "holdout"}.issubset(set(mi["sample"])) if stage == "demo" else True)
    except Exception as exc:
        log.check("research.monthly_ic_readable", False, str(exc))

    compare_info = None
    if compare_run_id:
        other = root / compare_run_id
        if not other.exists():
            log.check("compare.run_exists", False, str(other))
        else:
            # Config compatibility is expected for a reproducibility pair.
            m2 = json.loads((other / "manifest.json").read_text(encoding="utf-8"))
            log.check("compare.same_config", config_for_manifest(manifest.get("config", {})) == config_for_manifest(m2.get("config", {})),
                      "configs differ")
            _compare_frames("metrics/monthly_returns.csv", run_dir, other,
                            ["sample", "strategy_id", "signal_date"], ["return", "turnover", "fees"], log)
            _compare_frames("research/predictions.parquet", run_dir, other,
                            ["model_id", "signal_date", "symbol"], ["score"], log)
            _compare_frames("ledger/positions.parquet", run_dir, other,
                            ["sample", "strategy_id", "date", "symbol"], ["qty", "market_value"], log)
            _compare_frames("metrics/summary.csv", run_dir, other, ["sample", "strategy_id"],
                            ["mean_monthly_return", "annualized_return", "sharpe_ratio", "max_drawdown"], log)
            compare_info = {"other_run": compare_run_id, "compared_files": ["metrics/monthly_returns.csv", "research/predictions.parquet", "ledger/positions.parquet", "metrics/summary.csv"]}

    passed = log.passed
    result = {
        "run_id": run_id,
        "passed": passed,
        "verified_utc": utc_now_iso(),
        "stage": stage,
        "run_level": manifest.get("run_level"),
        "synthetic": manifest.get("synthetic"),
        "checks": log.checks,
        "n_checks": len(log.checks),
        "n_failed": len(log.errors),
        "errors": log.errors,
        "compare": compare_info,
        "limits": [
            "verify checks artifact lineage, accounting identities, purge audit and synthetic disclosure; it does not prove absence of all forms of look-ahead by itself.",
            "unit/integration/AppTest evidence lives in pytest output (tests.xml) and is not re-run inside verify.",
            "5bp cost is a scenario assumption, not a verified broker fee schedule.",
        ],
    }
    try:
        (run_dir / "verification.json").write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")
    except Exception:
        pass
    return result
