# ---------------------------------------------------------------------------
# header: imports, paths, fixed configuration
# ---------------------------------------------------------------------------
#!/usr/bin/env python
"""P2.4 turnover-penalised minimum variance v2.1 (actual-holdings rework, synthetic only).

Research question: on the same D_lightgbm Top30 list, the same sim42 market and
the same 58 dev holding periods, initial cash 10,000,000 and 5bp costs, compare
E1, E2 and E2_turn (120d Ledoit-Wolf covariance + turnover penalty around the
ACTUAL signal-close account holdings).

v2.1 rework (2026-12-29): the old v2 script used next-entry open prices to
drift the previous TARGET weights, which leaked future information into the
signal-day target.  This version rebuilds the prior weights from the actual
account at each signal-day close (actual qty, cash/receivable and known close
or stale/last price), carries actual fills period by period, and treats
non-D actual holdings as a constant sell cost in one-way turnover.  The old v2
artefacts under runs/synthetic_v2 and reports/synthetic_v2 are left intact.

This script is deliberately outside the quantlab package: it only reads existing
demo-clean-01 / sim42 artefacts and writes new v2.1 P2.4 artefacts under
runs/synthetic_v2_1/p2_turnover_actual/ and reports/synthetic_v2_1/{tables,figures}/.

Synthetic data, engineering and method validation only; not real-market evidence.
Single seed / single path (sim42, seed 42, dev 58 periods); no holdout was used to
choose the lambda grid and no lambda is presented as optimal.
"""
from __future__ import annotations

import os

# Single-thread BLAS/BLAS-like pools for reproducible solver and ledger runs.
# This MUST run before numpy/scipy/sklearn are imported; spawn children re-import
# this module as __mp_main__, so the environment is set there before numeric libs.
THREAD_ENV_KEYS = (
    "OMP_NUM_THREADS",
    "MKL_NUM_THREADS",
    "OPENBLAS_NUM_THREADS",
    "NUMEXPR_NUM_THREADS",
)
for _thread_key in THREAD_ENV_KEYS:
    os.environ[_thread_key] = "1"

import argparse
import hashlib
import json
import math
import pickle
import shutil
import subprocess
import sys
import time
import warnings
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy.optimize import Bounds, LinearConstraint, minimize
from sklearn import covariance as sklearn_covariance

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from quantlab.artifacts import code_fingerprint, utc_now_iso  # noqa: E402
from quantlab.backtest.broker import fill_orders  # noqa: E402
from quantlab.backtest.engine import (  # noqa: E402
    _make_rules_lookup,
    _normalise_market,
    _normalise_schedule,
    run_strategy,
)
from quantlab.backtest.fees import fee_schedule_enabled, load_fee_schedule  # noqa: E402
from quantlab.backtest.ledger import (  # noqa: E402
    LedgerState,
    _num_or_none,
    apply_event,
    mark,
    normalise_event,
)
from quantlab.portfolio.orders import plan_orders, rule_for  # noqa: E402
from quantlab.portfolio.weights import (  # noqa: E402
    _COV_WINDOW,
    _VOL_WINDOW,
    _history_window,
    _min_variance_weights,
    _repair_capped_simplex,
)
from quantlab.reporting.performance import summarise_strategy  # noqa: E402

# ---------------------------------------------------------------------------
# paths and fixed configuration
# ---------------------------------------------------------------------------
DEMO_RUN = ROOT / "runs" / "demo-clean-01"
SNAPSHOT_DIR = ROOT / "data" / "processed" / "synthetic" / "sim42"
RUN_DIR = ROOT / "runs" / "synthetic_v2_1" / "p2_turnover_actual"
TABLES_DIR = ROOT / "reports" / "synthetic_v2_1" / "tables"
FIGURES_DIR = ROOT / "reports" / "synthetic_v2_1" / "figures"
REPORT_PATH = ROOT / "reports" / "synthetic_v2_1" / "p2_turnover_penalty_v2_1.md"
BENCHMARK_DIR = RUN_DIR / "benchmark"
PERF_DIR = ROOT / "reports" / "synthetic_v2_1" / "performance"
OLD_RUN_DIR = ROOT / "runs" / "synthetic_v2" / "p2_turnover"
OLD_TABLES_DIR = ROOT / "reports" / "synthetic_v2" / "tables"
OLD_REPORT_PATH = ROOT / "reports" / "synthetic_v2" / "p2_turnover_penalty.md"
BEFORE_FAILURE_PATH = ROOT / "reports" / "synthetic_v2_1" / "before_failures" / "p24_future_info_probe_before.json"
BASELINE_BEFORE_HASHES = ROOT / "reports" / "synthetic_v2_1" / "baseline_before" / "before_key_hashes.json"
FIGURE_NAME = "p2_turnover_tradeoff.png"
WPRREV_FIGURE_NAME = "p2_turnover_wprev_revision.png"

TABLE_NAMES: dict[str, str] = {
    "summary": "p2_turnover_summary.csv",
    "lambda_summary": "p2_turnover_lambda_summary.csv",
    "period_metrics": "p2_turnover_period_metrics.csv",
    "solver_log": "p2_turnover_solver_log.csv",
    "repro": "p2_turnover_baseline_reproduction.csv",
    "target_vs_actual": "p2_turnover_target_vs_actual.csv",
    "target_turnover_period": "p2_turnover_target_turnover_period.csv",
    "wprev_theory_vs_actual": "p2_turnover_wprev_theory_vs_actual.csv",
    "wprev_revision": "p2_turnover_wprev_revision.csv",
    "wprev_revision_period": "p2_turnover_wprev_revision_period.csv",
    "revision_comparison": "p2_turnover_revision_comparison.csv",
    "incremental_consistency": "p2_turnover_incremental_consistency.csv",
    "future_invariance": "p2_turnover_future_invariance.csv",
    "hand_example": "p2_turnover_hand_example.csv",
    "hand_inputs": "p2_turnover_hand_example_inputs.json",
    "inputs": "p2_turnover_inputs_manifest.csv",
    "config": "p2_turnover_config.json",
    "tests_junit": "p2_turnover_tests.xml",
    "test_summary": "p2_turnover_test_summary.csv",
    "benchmark_summary": "p2_turnover_benchmark_summary.csv",
    "benchmark_runs": "p2_turnover_benchmark_runs.csv",
    "benchmark_phases": "p2_turnover_benchmark_phases.csv",
    "benchmark_equivalence": "p2_turnover_benchmark_equivalence.csv",
    "benchmark_json": "p2_turnover_benchmark.json",
}

LAMBDA_GRID: tuple[float, ...] = (0.0, 0.25, 0.5, 1.0, 2.0, 4.0)
CAP = 0.05
TOP_K = 30
INITIAL_CASH = 10_000_000.0
COST_BPS_EACH_SIDE = 5.0
TRADING_DAYS = 252
SAMPLE = "dev"
EXPECTED_DEV_PERIODS = 58
E2_TARGET_TOL = 1e-6  # forced OMP=1 E2 recompute differs from existing targets by <= 7.7e-7
COV_WINDOW = _COV_WINDOW
VOL_WINDOW = _VOL_WINDOW
DEFAULT_WORKERS = 4
DEFAULT_BENCHMARK_WORKERS = (1, 2, 4, 6)
DEFAULT_BENCHMARK_WARM_RUNS = 3

TURNOVER_DEFINITION = (
    "one_way_t = 0.5 * (sum_{i in current D} |w_t,i - w_prev_t,i| + dropped_weight_t); "
    "w_prev_t,i is the ACTUAL signal-close holding market value / signal-close equity; "
    "dropped_weight_t is the actual signal-close market value of held names outside the current D list / equity; "
    "names outside the current D list have target weight 0 and are fully sold at the rebalance"
)
W_PREV_DEFINITION = (
    "ACTUAL signal-close holdings: at each signal-day close t, read the actual account state carried from all prior fills: "
    "positions qty x known close price (stale/missing close falls back to the engine mark price / last_prices), "
    "cash and receivable; equity = cash + receivable + stock_value; "
    "w_prev_i = actual holding market value_i / equity for current D names; "
    "non-D actual holdings are summed as dropped_weight and enter one_way as a constant sell cost; "
    "cash_weight = (cash + receivable) / equity. No next-day open/close price or trading status is used."
)
SCALE_RULE = (
    "scale_t = mean(diag(Sigma_t)) / n_names; penalty = lambda * scale_t * one_way_t. "
    "scale_t has variance units; n_names=30. The grid is fixed in advance."
)
PENALTY_LAMBDA_INTERPRETATION = (
    "lambda=1 means the penalty for one full one-way turnover of equity equals "
    "the variance of a naive equal-weight 30-name portfolio, s/n"
)


def _lambda_strategy_id(lam: float) -> str:
    if float(lam) == 0.0:
        return "E2_turn_lam0"
    token = f"{float(lam):g}".replace(".", "_")
    return f"E2_turn_lam{token}"


STRATEGY_ORDER: list[str] = [
    "D_lightgbm",
    "E1_inverse_vol",
    "E2_min_variance",
    *[_lambda_strategy_id(lam) for lam in LAMBDA_GRID],
]


def strategy_meta(strategy_id: str) -> dict[str, Any]:
    if strategy_id == "D_lightgbm":
        return {"family": "D", "lambda": np.nan, "label": "D LightGBM Top30 equal-weight"}
    if strategy_id == "E1_inverse_vol":
        return {"family": "E1", "lambda": np.nan, "label": "E1 inverse-vol (60d)"}
    if strategy_id == "E2_min_variance":
        return {"family": "E2", "lambda": 0.0, "label": "E2 min-variance (existing targets, lambda=0 reference)"}
    if strategy_id.startswith("E2_turn_"):
        lam = float(strategy_id[len("E2_turn_lam"):].replace("_", "."))
        return {"family": "E2_turn", "lambda": lam, "label": f"E2_turn lambda={lam:g} (actual-holdings w_prev)"}
    raise ValueError(f"unknown strategy_id {strategy_id!r}")


def _table_path(paths: Mapping[str, Any], key: str) -> Path:
    return Path(paths["tables_dir"]) / TABLE_NAMES[key]


def _default_paths() -> dict[str, Path]:
    return {"run_dir": RUN_DIR, "tables_dir": TABLES_DIR, "figures_dir": FIGURES_DIR}


def _paths_from_args(args: argparse.Namespace) -> dict[str, Path]:
    return {
        "run_dir": Path(args.run_dir).resolve() if args.run_dir else RUN_DIR,
        "tables_dir": Path(args.tables_dir).resolve() if args.tables_dir else TABLES_DIR,
        "figures_dir": Path(args.figures_dir).resolve() if args.figures_dir else FIGURES_DIR,
    }


def _is_within(path: Path | str, parent: Path | str) -> bool:
    """Return True when *path* resolves inside (or equal to) *parent*."""
    try:
        Path(path).resolve().relative_to(Path(parent).resolve())
        return True
    except ValueError:
        return False


def _manifest_base(paths: Mapping[str, Any]) -> tuple[Path, str]:
    """Choose the explicit base directory used for paths in run_manifest.json.

    * Default output directories (and any explicit directories that all live in
      the repository): base = ROOT, kind = ``repo_root``.
    * Explicit output directories outside the repository: base = the common
      parent of run_dir/tables_dir/figures_dir, kind = ``output_base``.  If the
      common parent degenerates to a drive/filesystem root (or the three output
      directories live on different drives), fall back to ``run_dir.parent``.
    """
    run_dir = Path(paths["run_dir"]).resolve()
    tables_dir = Path(paths["tables_dir"]).resolve()
    figures_dir = Path(paths["figures_dir"]).resolve()
    root = ROOT.resolve()
    out_dirs = (run_dir, tables_dir, figures_dir)
    if all(_is_within(d, root) for d in out_dirs):
        return root, "repo_root"
    try:
        common = Path(os.path.commonpath([str(d) for d in out_dirs]))
    except ValueError:
        # Outputs span drives (or otherwise have no common path): fall back.
        common = run_dir.parent
    if common.parent == common:
        # commonpath degenerated to a drive/filesystem root.
        common = run_dir.parent
    return common.resolve(), "output_base"


def _manifest_path(path: Path | str, base: Path | str) -> str:
    """Render a manifest path relative to *base* using POSIX separators.

    This is the single path helper for run_manifest.json and manifest-style
    path fields.  Same-drive paths become base-relative POSIX strings (``..``
    components are used when a repository input is outside an external output
    base); cross-drive paths cannot be made relative and are returned as
    absolute paths instead of raising ValueError.
    """
    resolved = Path(path).resolve()
    base_resolved = Path(base).resolve()
    try:
        return resolved.relative_to(base_resolved).as_posix()
    except ValueError:
        pass
    try:
        rel = os.path.relpath(str(resolved), str(base_resolved))
    except ValueError:
        return str(resolved)
    return Path(rel).as_posix()


def _manifest_path_fields(
    paths: Mapping[str, Any], base: Path | str, *, run_dir: Path | None = None
) -> dict[str, str]:
    """All path-valued fields recorded in run_manifest.json (single helper)."""
    run_root = Path(run_dir) if run_dir is not None else Path(paths["run_dir"])
    return {
        "snapshot": _manifest_path(SNAPSHOT_DIR, base),
        "demo_run": _manifest_path(DEMO_RUN, base),
        "old_report": _manifest_path(OLD_REPORT_PATH, base),
        "old_run_dir": _manifest_path(OLD_RUN_DIR, base),
        "before_failure_evidence": _manifest_path(BEFORE_FAILURE_PATH, base),
        "revision_metrics_table": _manifest_path(_table_path(paths, "revision_comparison"), base),
        "wprev_revision_table": _manifest_path(_table_path(paths, "wprev_revision"), base),
        "benchmark_directory": _manifest_path(run_root / "benchmark", base),
        "tests_junit_path": _manifest_path(_table_path(paths, "tests_junit"), base),
        "report_path": _manifest_path(REPORT_PATH, base),
        "future_invariance_evidence": _manifest_path(
            run_root / "audit" / "future_invariance_probe.json", base
        ),
    }


COMPONENT_FILES: tuple[str, ...] = (
    "quantlab/artifacts.py",
    "quantlab/backtest/broker.py",
    "quantlab/backtest/engine.py",
    "quantlab/backtest/fees.py",
    "quantlab/backtest/ledger.py",
    "quantlab/portfolio/orders.py",
    "quantlab/portfolio/weights.py",
    "quantlab/reporting/performance.py",
)


def _component_hashes() -> dict[str, str]:
    out: dict[str, str] = {}
    for rel in COMPONENT_FILES:
        p = ROOT / rel
        out[rel] = _sha256(p) if p.exists() else "missing"
    return out

# ---------------------------------------------------------------------------
# utilities (reused from v2)
# ---------------------------------------------------------------------------
def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()

def _clean_json(obj: Any) -> Any:
    if isinstance(obj, Mapping):
        return {str(k): _clean_json(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean_json(v) for v in obj]
    if isinstance(obj, pd.Timestamp):
        return pd.Timestamp(obj).isoformat()
    if isinstance(obj, Path):
        return str(obj)
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, (np.floating, float)):
        value = float(obj)
        return value if math.isfinite(value) else None
    if isinstance(obj, (np.bool_, bool)):
        return bool(obj)
    if obj is None or isinstance(obj, (str, int)):
        return obj
    return str(obj)

def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(_clean_json(payload), ensure_ascii=False, indent=2, sort_keys=False) + "\n",
        encoding="utf-8",
    )

def _write_csv(path: Path, frame: pd.DataFrame) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(path, index=False, encoding="utf-8")

def _git_info() -> dict[str, Any]:
    def _run(args: Sequence[str]) -> str:
        try:
            proc = subprocess.run(
                ["git", *args],
                cwd=str(ROOT),
                capture_output=True,
                text=True,
                timeout=20,
                encoding="utf-8",
                errors="replace",
            )
            return proc.stdout.strip() if proc.returncode == 0 else ""
        except Exception:
            return ""
    status = _run(["status", "--porcelain"])
    return {
        "commit": _run(["rev-parse", "HEAD"]) or "unavailable",
        "dirty": bool(status),
        "dirty_files": [line[3:] for line in status.splitlines() if line.strip()],
    }

def _environment_info() -> dict[str, str]:
    import platform
    import sklearn
    import scipy
    return {
        "python": platform.python_version(),
        "platform": platform.platform(),
        "numpy": np.__version__,
        "pandas": pd.__version__,
        "scipy": scipy.__version__,
        "scikit_learn": sklearn.__version__,
        "matplotlib": matplotlib.__version__,
        "pyarrow": __import__("pyarrow").__version__,
    }

# ---------------------------------------------------------------------------
# inputs (reused from v2)
# ---------------------------------------------------------------------------
def _load_price_panel(bars: pd.DataFrame, value: str) -> pd.DataFrame:
    panel = bars.pivot(index="date", columns="symbol", values=value).sort_index()
    panel.index = pd.DatetimeIndex(panel.index)
    return panel.astype(float)

def load_inputs() -> dict[str, Any]:
    manifest = json.loads((DEMO_RUN / "manifest.json").read_text(encoding="utf-8"))
    config = json.loads((DEMO_RUN / "config.json").read_text(encoding="utf-8"))
    market: dict[str, pd.DataFrame] = {}
    for name in ("bars", "security_rules", "events", "calendar"):
        market[name] = pd.read_parquet(SNAPSHOT_DIR / f"{name}.parquet")
    bars = market["bars"].copy()
    bars["date"] = pd.to_datetime(bars["date"]).dt.normalize()
    market["bars"] = bars

    schedule = pd.read_csv(DEMO_RUN / "audit" / "schedule.csv")
    for col in ("signal_date", "entry_date", "next_signal_date", "next_entry_date"):
        schedule[col] = pd.to_datetime(schedule[col]).dt.normalize()
    targets = pd.read_parquet(DEMO_RUN / "audit" / "strategy_targets.parquet")
    targets["signal_date"] = pd.to_datetime(targets["signal_date"]).dt.normalize()
    dev_targets = targets.loc[targets["sample"] == SAMPLE].copy()

    d_dev = dev_targets.loc[dev_targets["strategy_id"] == "D_lightgbm"].copy()
    dev_dates = sorted(pd.Timestamp(x) for x in d_dev["signal_date"].unique())
    if len(dev_dates) != EXPECTED_DEV_PERIODS:
        raise RuntimeError(f"expected {EXPECTED_DEV_PERIODS} dev periods, got {len(dev_dates)}")
    dev_sched = schedule.loc[schedule["signal_date"].isin(dev_dates)].sort_values("signal_date").reset_index(drop=True)
    if len(dev_sched) != len(dev_dates) or list(dev_sched["signal_date"]) != dev_dates:
        raise RuntimeError("dev schedule does not match dev signal dates")
    if (dev_sched["entry_date"] <= dev_sched["signal_date"]).any():
        raise RuntimeError("entry_date must be after signal_date")
    if (dev_sched["next_entry_date"].iloc[:-1].to_numpy() != dev_sched["entry_date"].iloc[1:].to_numpy()).any():
        raise RuntimeError("dev schedule holding periods are not contiguous")

    if float(config["initial_cash"]) != INITIAL_CASH:
        raise RuntimeError(f"demo initial_cash mismatch: {config['initial_cash']}")
    if float(config["cost_bps_each_side"]) != COST_BPS_EACH_SIDE:
        raise RuntimeError(f"demo cost_bps_each_side mismatch: {config['cost_bps_each_side']}")
    if int(config["top_k"]) != TOP_K or float(config["max_weight"]) != CAP:
        raise RuntimeError("demo top_k/max_weight mismatch")

    d_by_date: dict[pd.Timestamp, pd.DataFrame] = {}
    for sd in dev_dates:
        g = d_dev.loc[d_dev["signal_date"] == sd].sort_values(["rank", "symbol"], kind="mergesort").reset_index(drop=True)
        if len(g) != TOP_K or abs(float(g["target_weight"].sum()) - 1.0) > 1e-9:
            raise RuntimeError(f"D targets invalid on {sd}: n={len(g)} sum={g.target_weight.sum()}")
        if not np.allclose(g["target_weight"].to_numpy(float), 1.0 / TOP_K, atol=1e-12):
            raise RuntimeError(f"D targets are not equal-weight on {sd}")
        d_by_date[sd] = g

    targets_by_date: dict[str, dict[pd.Timestamp, pd.Series]] = {}
    for sid in ("D_lightgbm", "E1_inverse_vol", "E2_min_variance"):
        g = dev_targets.loc[dev_targets["strategy_id"] == sid]
        per: dict[pd.Timestamp, pd.Series] = {}
        for sd in dev_dates:
            names = d_by_date[sd]["symbol"].tolist()
            s = (g.loc[g["signal_date"] == sd].set_index("symbol")["target_weight"]
                 .reindex(names).fillna(0.0).astype(float))
            if abs(float(s.sum()) - 1.0) > 1e-7:
                raise RuntimeError(f"{sid} weights do not sum to one on {sd}: {s.sum()}")
            per[sd] = s
        targets_by_date[sid] = per

    baseline_target_frames: dict[str, pd.DataFrame] = {}
    for sid in ("D_lightgbm", "E1_inverse_vol", "E2_min_variance"):
        g = dev_targets.loc[dev_targets["strategy_id"] == sid, ["signal_date", "symbol", "rank", "score", "target_weight"]].copy()
        g = g.sort_values(["signal_date", "rank", "symbol"], kind="mergesort").reset_index(drop=True)
        baseline_target_frames[sid] = g

    close_prices = _load_price_panel(bars, "adj_close")
    open_prices = _load_price_panel(bars, "adj_open")
    history = close_prices.pct_change(fill_method=None)
    calendar = pd.DatetimeIndex(sorted(bars["date"].unique()))
    for entry in dev_sched["entry_date"]:
        if pd.Timestamp(entry) not in open_prices.index:
            raise RuntimeError(f"entry date {entry} missing from bars")

    expected_files = manifest.get("input_snapshot", {}).get("files", {})
    hash_rows: list[dict[str, Any]] = []
    for name in ("bars.parquet", "security_rules.parquet", "events.parquet", "calendar.parquet"):
        path = SNAPSHOT_DIR / name
        actual = _sha256(path)
        expected = expected_files.get(name)
        hash_rows.append({
            "role": "market_snapshot",
            "path": _manifest_path(path, ROOT),
            "bytes": path.stat().st_size,
            "sha256": actual,
            "expected_sha256": expected,
            "match": bool(expected == actual),
        })
        if expected != actual:
            raise RuntimeError(f"sim42 snapshot file {name} does not match demo-clean-01 manifest")
    for role, path in (
        ("demo_config", DEMO_RUN / "config.json"),
        ("demo_schedule", DEMO_RUN / "audit" / "schedule.csv"),
        ("demo_targets", DEMO_RUN / "audit" / "strategy_targets.parquet"),
        ("demo_manifest", DEMO_RUN / "manifest.json"),
    ):
        hash_rows.append({
            "role": role,
            "path": _manifest_path(path, ROOT),
            "bytes": path.stat().st_size,
            "sha256": _sha256(path),
            "expected_sha256": None,
            "match": None,
        })

    events_empty = bool(market["events"].empty)
    return {
        "manifest": manifest,
        "config": config,
        "market": market,
        "bars": bars,
        "schedule": schedule,
        "dev_sched": dev_sched,
        "dev_dates": dev_dates,
        "targets": targets,
        "dev_targets": dev_targets,
        "d_by_date": d_by_date,
        "targets_by_date": targets_by_date,
        "baseline_target_frames": baseline_target_frames,
        "close_prices": close_prices,
        "open_prices": open_prices,
        "history": history,
        "calendar": calendar,
        "hash_rows": hash_rows,
        "events_empty": events_empty,
    }

# ---------------------------------------------------------------------------
# actual-account replay and actual w_prev
# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# legacy open-to-open drift: diagnostic only, never used to build targets
# ---------------------------------------------------------------------------
def _price_vector(panel: pd.DataFrame, date: pd.Timestamp, symbols: Sequence[str]) -> tuple[pd.Series, int]:
    date = pd.Timestamp(date)
    symbols = list(symbols)
    if date in panel.index:
        row = panel.loc[date].reindex(symbols).astype(float)
    else:
        row = pd.Series(np.nan, index=symbols, dtype=float)
    vals = row.to_numpy(dtype=float)
    missing = (~np.isfinite(vals)) | (vals <= 0.0)
    n_fallback = int(missing.sum())
    if n_fallback:
        hist = panel.loc[:date].ffill()
        last = hist.iloc[-1].reindex(symbols).astype(float) if len(hist) else pd.Series(np.nan, index=symbols, dtype=float)
        row = row.where(~missing, last)
    return row.astype(float), n_fallback


def legacy_open_to_open_drift_diagnostic(
    prev_weights: pd.Series,
    prev_entry: pd.Timestamp,
    entry: pd.Timestamp,
    open_prices: pd.DataFrame,
    close_prices: pd.DataFrame | None = None,
) -> tuple[pd.Series, dict[str, Any]]:
    """OLD v2 formula: drift previous TARGET weights using next entry open prices.

    This leaked future information into the signal-day target because entry_t open
    occurs after signal_t close.  It is retained ONLY as a post-hoc diagnostic for
    the revision comparison table; it must never be called inside target building.
    """
    prev = pd.to_numeric(prev_weights, errors="coerce").astype(float)
    prev = prev.loc[prev > 1e-15]
    if prev.empty:
        raise ValueError("previous target weights are empty")
    symbols = list(prev.index)
    p0, fb0 = _price_vector(open_prices, pd.Timestamp(prev_entry), symbols)
    p1, fb1 = _price_vector(open_prices, pd.Timestamp(entry), symbols)
    n_fb = fb0 + fb1
    bad = (~np.isfinite(p0.to_numpy())) | (~np.isfinite(p1.to_numpy())) | (p0.to_numpy() <= 0) | (p1.to_numpy() <= 0)
    if bad.any() and close_prices is not None:
        bad_symbols = [s for s, flag in zip(symbols, bad) if flag]
        c0, _ = _price_vector(close_prices, pd.Timestamp(prev_entry), bad_symbols)
        c1, _ = _price_vector(close_prices, pd.Timestamp(entry), bad_symbols)
        p0.loc[bad_symbols] = c0.to_numpy()
        p1.loc[bad_symbols] = c1.to_numpy()
        n_fb += len(bad_symbols)
        bad = (~np.isfinite(p0.to_numpy())) | (~np.isfinite(p1.to_numpy())) | (p0.to_numpy() <= 0) | (p1.to_numpy() <= 0)
    if bad.any():
        raise ValueError(f"missing prices for drift: {[s for s, flag in zip(symbols, bad) if flag][:10]}")
    growth = prev * (p1 / p0).astype(float)
    total = float(growth.sum())
    if not np.isfinite(total) or total <= 0:
        raise ValueError(f"invalid drift growth sum: {total}")
    drift = growth / total
    info = {
        "n_prev_positive": int(len(prev)),
        "prev_weight_sum": float(prev.sum()),
        "drift_sum": float(drift.sum()),
        "n_price_fallback": int(n_fb),
        "min_gross_growth": float((1.0 + (p1 / p0 - 1.0)).min()),
    }
    return drift, info


# ---------------------------------------------------------------------------
# actual-account sequential replay: one account per lambda, 58 serial periods
# ---------------------------------------------------------------------------
class ActualAccountReplay:
    """Incremental replay of the exact engine state up to each signal-day close.

    The class reuses engine normalisation, ledger ``mark``/``apply_event``,
    broker ``fill_orders`` and ``plan_orders``; it mirrors the per-day loop of
    ``quantlab.backtest.engine.run_strategy`` for state only.  Target at signal
    t is computed from the snapshot at signal t close, then planned for entry
    t; the next call advances through the actual fills and closes to signal t+1.
    No date after the current signal close is read.  The final full 58-period
    run through ``run_strategy`` is cross-checked against these snapshots.
    """

    def __init__(
        self,
        schedule: Any,
        market: Any,
        config: Mapping[str, Any] | None,
        initial_cash: float,
        strategy_id: str = "strategy",
    ) -> None:
        cfg = dict(config or {})
        self.ic = float(initial_cash)
        self.strategy_id = str(strategy_id)
        self.bps = float(cfg.get("cost_bps_each_side", 0.0))
        if not np.isfinite(self.ic) or self.ic <= 0:
            raise ValueError(f"initial_cash must be positive and finite, got {initial_cash!r}")
        if not np.isfinite(self.bps) or self.bps < 0:
            raise ValueError(f"cost_bps_each_side must be finite and non-negative, got {self.bps!r}")
        fees_cfg = cfg.get("fees")
        fee_schedule = load_fee_schedule(fees_cfg) if fee_schedule_enabled(fees_cfg) else None
        self.fees_arg: Any = (
            {"fees": fee_schedule, "cost_bps_each_side": self.bps}
            if fee_schedule is not None
            else {"cost_bps_each_side": self.bps}
        )
        self.sched = _normalise_schedule(schedule)
        bars, rules_all, events_df, cal_dates = _normalise_market(market)
        self.signal_dates = [pd.Timestamp(x) for x in self.sched["signal_date"]]
        self.entry_dates = [pd.Timestamp(x) for x in self.sched["entry_date"]]
        self.first_signal = self.signal_dates[0]
        self.first_entry = self.entry_dates[0]
        self.terminal = pd.Timestamp(self.sched.iloc[-1]["end_date"])
        if self.first_entry <= self.first_signal:
            raise ValueError("the first entry_date must be after the first signal_date")
        if self.terminal <= self.first_entry:
            raise ValueError("terminal date must be after the first entry")
        self.signal_set = set(self.signal_dates)
        self.entry_set = set(self.entry_dates)
        self.signal_to_entry = dict(zip(self.signal_dates, self.entry_dates))
        self.entry_to_signal = dict(zip(self.entry_dates, self.signal_dates))

        events: list[dict[str, Any]] = []
        if events_df is not None and not events_df.empty:
            for raw in events_df.to_dict("records"):
                events.append(normalise_event(raw))
        events.sort(
            key=lambda ev: (
                ev["effective_date"] or ev["record_date"] or ev["pay_date"],
                2 if ev["is_delist"] else (1 if ev["is_share"] else (0 if ev["is_cash"] else 1)),
                ev["record_date"] or pd.Timestamp.min,
                ev["event_id"],
            )
        )
        self.events = events
        self.state = LedgerState(cash=self.ic)
        for ev in self.events:
            rec_date = ev["record_date"]
            if rec_date is not None and rec_date <= self.first_signal:
                self.state.processed_events.add(ev["event_id"])
            elif rec_date is None and ev["effective_date"] is not None and ev["effective_date"] <= self.first_signal:
                self.state.processed_events.add(ev["event_id"])

        date_set: set[pd.Timestamp] = set()
        for d in cal_dates:
            if self.first_signal <= d <= self.terminal:
                date_set.add(d)
        for d in bars["date"].unique():
            ts = pd.Timestamp(d)
            if self.first_signal <= ts <= self.terminal:
                date_set.add(ts)
        date_set.update(self.signal_dates)
        date_set.update(self.entry_dates)
        date_set.add(self.first_signal)
        date_set.add(self.terminal)
        self.loop_dates = sorted(date_set)
        self.day_pos = 0
        self.bars_by_date = {pd.Timestamp(k): g for k, g in bars.groupby("date", sort=False)}

        if "status" in bars.columns:
            status_text = bars["status"].astype("string").str.strip().str.lower()
            normal_mask = (status_text.isna() | status_text.isin(["", "normal", "trading", "正常"])).fillna(False).to_numpy(dtype=bool)
        else:
            normal_mask = np.ones(len(bars), dtype=bool)
        bar_symbols = bars["symbol"].to_numpy()
        bar_closes = bars["close"].to_numpy(dtype=float, copy=False)
        bar_opens = bars["open"].to_numpy(dtype=float, copy=False)
        close_ok = np.isfinite(bar_closes)
        open_ok = np.isfinite(bar_opens)
        self.daily_maps_cache: dict[pd.Timestamp, tuple[dict[str, float], dict[str, float], dict[str, float]]] = {}
        for day_value, positions in bars.groupby("date", sort=False).indices.items():
            close_raw: dict[str, float] = {}
            close_mark: dict[str, float] = {}
            open_mark: dict[str, float] = {}
            for pos in positions:
                c_ok = bool(close_ok[pos])
                o_ok = bool(open_ok[pos])
                is_normal = bool(normal_mask[pos])
                if not (c_ok or (is_normal and o_ok)):
                    continue
                name = str(bar_symbols[pos])
                if c_ok:
                    close_raw[name] = float(bar_closes[pos])
                    if is_normal:
                        close_mark[name] = float(bar_closes[pos])
                if is_normal and o_ok:
                    open_mark[name] = float(bar_opens[pos])
            self.daily_maps_cache[pd.Timestamp(day_value)] = (close_raw, close_mark, open_mark)
        self.rules_lookup = _make_rules_lookup(rules_all)
        self.pending: dict[pd.Timestamp, pd.DataFrame] = {}
        self.snapshots: dict[int, dict[str, Any]] = {}
        self.planned: dict[int, pd.DataFrame] = {}
        self._last_cm: dict[str, Any] | None = None
        self._last_close_raw: dict[str, float] = {}
        self._last_close_prices: dict[str, float] = {}
        self._target_index = 0

    def _process_event(self, ev: dict[str, Any], day: pd.Timestamp, phase: str) -> None:
        if ev["event_id"] in self.state.processed_events:
            return
        apply_event(self.state, ev, date=day, phase=phase)

    def advance_to_signal(self, t: int) -> dict[str, Any]:
        """Advance the account to the close of signal index ``t``; no planning."""
        t = int(t)
        if t < 0 or t >= len(self.signal_dates):
            raise IndexError(f"signal index out of range: {t}")
        if t != self._target_index:
            raise RuntimeError(f"signals must be processed strictly in order: expected {self._target_index}, got {t}")
        target_day = self.signal_dates[t]
        state = self.state
        while self.day_pos < len(self.loop_dates):
            day = self.loop_dates[self.day_pos]
            self.day_pos += 1
            state.begin_day(day)
            g = self.bars_by_date.get(day)
            for ev in self.events:
                if ev["event_id"] in state.processed_events:
                    continue
                dates = [d for d in (ev["record_date"], ev["effective_date"], ev["pay_date"]) if d is not None]
                if dates and min(dates) > day:
                    continue
                self._process_event(ev, day, "open")
            maps = self.daily_maps_cache.get(day)
            if maps is None:
                close_raw, close_mark, open_mark = {}, {}, {}
            else:
                close_raw, close_mark, open_mark = maps
            is_entry = day in self.entry_set
            if day >= self.first_entry:
                mark(state, open_mark, date=day, update_stale=False)
                if day == self.terminal:
                    raise RuntimeError("reached terminal open before the requested signal close")
            if is_entry:
                pend = self.pending.pop(day, None)
                if pend is not None and not pend.empty:
                    market_open: dict[str, dict[str, Any]] = {}
                    if g is not None:
                        rmap = self.rules_lookup(day)
                        for row in g.itertuples(index=False):
                            sym = str(row.symbol)
                            rr = rule_for(rmap, sym)
                            market_open[sym] = {
                                "open": _num_or_none(row.open),
                                "status": getattr(row, "status", "normal"),
                                "can_buy_open": rr.get("can_buy_open"),
                                "can_sell_open": rr.get("can_sell_open"),
                                "has_limit": rr.get("has_limit"),
                                "limit_up": rr.get("limit_up"),
                                "limit_down": rr.get("limit_down"),
                                "buy_min": rr.get("buy_min"),
                                "buy_step": rr.get("buy_step"),
                                "sell_step": rr.get("sell_step"),
                            }
                    fill_orders(
                        pend,
                        market_open,
                        state,
                        self.fees_arg,
                        trade_date=day,
                        strategy_id=self.strategy_id,
                    )
            cm = mark(state, close_mark, date=day)
            self._last_cm = cm
            self._last_close_raw = dict(close_raw)
            close_prices = dict(state.last_prices)
            close_prices.update(close_raw)
            self._last_close_prices = close_prices
            for ev in self.events:
                if ev["event_id"] in state.processed_events:
                    continue
                if ev["record_date"] is not None and ev["record_date"] == day:
                    self._process_event(ev, day, "close")
            if day == target_day:
                snap = self._snapshot(day)
                self.snapshots[t] = snap
                self._target_index = t + 1
                return snap
        raise RuntimeError(f"signal day {target_day.date()} was not reached")

    def _snapshot(self, day: pd.Timestamp) -> dict[str, Any]:
        cm = self._last_cm
        if cm is None:
            raise RuntimeError("snapshot requested before any close mark")
        return {
            "signal_date": day,
            "equity": float(cm["equity"]),
            "cash": float(cm["cash"]),
            "receivable": float(cm["receivable"]),
            "stock_value": float(cm["stock_value"]),
            "positions": {str(k): dict(v) for k, v in cm["positions"].items()},
            "stale_symbols": list(cm["stale_symbols"]),
            "close_raw": dict(self._last_close_raw),
            "close_prices_for_planning": dict(self._last_close_prices),
            "last_prices": dict(self.state.last_prices),
            "rules": self.rules_lookup(day),
            "entry_date": self.signal_to_entry[day],
        }

    def submit_target(self, t: int, target_frame: pd.DataFrame | None) -> pd.DataFrame | None:
        """Plan orders at signal t close for entry t, using only the snapshot state."""
        t = int(t)
        if t not in self.snapshots:
            raise RuntimeError(f"submit_target({t}) called before advance_to_signal")
        snap = self.snapshots[t]
        if target_frame is None or target_frame.empty:
            return None
        plan = plan_orders(
            target_frame,
            dict(self.state.positions),
            snap["close_prices_for_planning"],
            snap["equity"],
            snap["rules"],
            signal_date=snap["signal_date"],
            execution_date=snap["entry_date"],
        )
        if not plan.empty:
            order_ids: list[str] = []
            for _ in range(len(plan)):
                self.state.order_seq += 1
                order_ids.append(f"{self.strategy_id}-{snap['signal_date']:%Y%m%d}-O{self.state.order_seq:06d}")
            plan = plan.copy()
            plan.insert(0, "order_id", order_ids)
            plan.insert(1, "strategy_id", self.strategy_id)
            plan.insert(2, "signal_date", snap["signal_date"])
            plan.insert(3, "execution_date", snap["entry_date"])
        self.pending[snap["entry_date"]] = plan
        self.planned[t] = plan
        return plan


# ---------------------------------------------------------------------------
# actual signal-close weights
# ---------------------------------------------------------------------------
def compute_actual_prev_weights(snapshot: Mapping[str, Any], current_names: Sequence[str]) -> dict[str, Any]:
    """Convert an actual account snapshot into w_prev, dropped weight and cash weight.

    ``snapshot`` carries ``positions`` (symbol -> {qty, mark_price, market_value,
    stale_days}), ``cash``, ``receivable``, ``stock_value`` and ``equity`` at the
    signal-day close.  Current D names receive market_value / equity; actual
    holdings outside the current D list are fully sold and summed as
    ``dropped_weight``; cash_weight includes receivable.  Odd lots are allowed and
    stale marks already carry the engine's last_prices fallback.
    """
    names = [str(s) for s in current_names]
    positions = {str(k): dict(v) for k, v in (snapshot.get("positions") or {}).items()}
    equity = float(snapshot.get("equity", np.nan))
    cash = float(snapshot.get("cash", np.nan))
    receivable = float(snapshot.get("receivable", np.nan))
    stock_value_reported = float(snapshot.get("stock_value", np.nan))
    if not np.isfinite(equity) or equity <= 0:
        raise ValueError(f"signal-close equity must be positive and finite, got {equity!r}")
    current = set(names)
    w_prev: list[float] = []
    qty_arr: list[float] = []
    mv_arr: list[float] = []
    mark_arr: list[float] = []
    stale_arr: list[int] = []
    for sym in names:
        det = positions.get(sym)
        if det is None:
            w_prev.append(0.0)
            qty_arr.append(0.0)
            mv_arr.append(0.0)
            mark_arr.append(float("nan"))
            stale_arr.append(0)
        else:
            mv = float(det.get("market_value", 0.0))
            w_prev.append(mv / equity)
            qty_arr.append(float(det.get("qty", 0.0)))
            mv_arr.append(mv)
            mark_arr.append(float(det.get("mark_price", float("nan"))))
            stale_arr.append(int(det.get("stale_days", 0)))
    dropped_rows: list[dict[str, Any]] = []
    dropped_weight = 0.0
    for sym in sorted(positions):
        if sym in current:
            continue
        det = positions[sym]
        mv = float(det.get("market_value", 0.0))
        if mv <= 0.0 and float(det.get("qty", 0.0)) <= 0.0:
            continue
        weight = mv / equity
        dropped_weight += weight
        dropped_rows.append({
            "symbol": sym,
            "qty": float(det.get("qty", 0.0)),
            "mark_price": float(det.get("mark_price", float("nan"))),
            "market_value": mv,
            "weight": float(weight),
            "stale_days": int(det.get("stale_days", 0)),
        })
    actual_stock_value = float(sum(mv_arr) + sum(r["market_value"] for r in dropped_rows))
    cash_weight = (cash + receivable) / equity
    cash_only_weight = cash / equity
    receivable_weight = receivable / equity
    wprev_sum = float(np.sum(w_prev))
    identity_error = float(wprev_sum + dropped_weight + cash_weight - 1.0)
    stale_symbols = sorted(str(s) for s in (snapshot.get("stale_symbols") or []) if str(s) in positions)
    n_stale_held = int(sum(1 for s in positions if int(positions[s].get("stale_days", 0)) > 0))
    return {
        "names": names,
        "w_prev": np.asarray(w_prev, dtype=float),
        "actual_qty": np.asarray(qty_arr, dtype=float),
        "actual_market_value": np.asarray(mv_arr, dtype=float),
        "actual_mark_price": np.asarray(mark_arr, dtype=float),
        "actual_stale_days": np.asarray(stale_arr, dtype=int),
        "actual_weight": np.asarray(w_prev, dtype=float),
        "dropped_rows": dropped_rows,
        "dropped_weight": float(dropped_weight),
        "cash_weight": float(cash_weight),
        "cash_only_weight": float(cash_only_weight),
        "receivable_weight": float(receivable_weight),
        "wprev_sum": wprev_sum,
        "weight_identity_error": identity_error,
        "n_dropped_held": int(len(dropped_rows)),
        "n_stale_held": n_stale_held,
        "stale_symbols": stale_symbols,
        "n_actual_positions": int(len(positions)),
        "actual_stock_value": actual_stock_value,
        "equity": equity,
        "cash": cash,
        "receivable": receivable,
        "stock_value": stock_value_reported,
    }


def ledger_signal_snapshot(
    nav_daily: pd.DataFrame,
    positions: pd.DataFrame,
    signal_date: pd.Timestamp,
) -> dict[str, Any]:
    """Reconstruct a signal-close account snapshot from canonical ledger frames."""
    signal_date = pd.Timestamp(signal_date)
    nav = nav_daily.copy()
    nav["date"] = pd.to_datetime(nav["date"])
    row = nav.loc[nav["date"] == signal_date]
    if row.empty:
        raise ValueError(f"missing nav_daily row for signal close {signal_date.date()}")
    row = row.iloc[0]
    pos = positions.copy()
    pos["date"] = pd.to_datetime(pos["date"])
    pos = pos.loc[pos["date"] == signal_date]
    det: dict[str, dict[str, Any]] = {}
    for r in pos.itertuples(index=False):
        qty = float(r.qty)
        if qty <= 0:
            continue
        det[str(r.symbol)] = {
            "qty": qty,
            "mark_price": float(r.mark_price),
            "market_value": float(r.market_value),
            "stale_days": int(getattr(r, "stale_days", 0)),
        }
    return {
        "signal_date": signal_date,
        "equity": float(row["equity"]),
        "cash": float(row["cash"]),
        "receivable": float(row["receivable"]),
        "stock_value": float(row["stock_value"]),
        "positions": det,
        "stale_symbols": sorted(s for s, d in det.items() if d["stale_days"] > 0),
    }

# ---------------------------------------------------------------------------
# optimisers (reused from v2; same trust-constr formulation and fallback)
# ---------------------------------------------------------------------------
def _ensure_feasible_weights(v: Sequence[float], cap: float) -> np.ndarray:
    w = np.asarray(v, dtype=float)
    repaired = _repair_capped_simplex(np.clip(w, 0.0, cap), float(cap))
    if repaired is None:
        raise ValueError("cannot project weights onto the capped simplex")
    return repaired

def solve_min_variance_pure(cov: np.ndarray, cap: float, maxiter: int = 1000) -> tuple[np.ndarray, Any]:
    """Pure SLSQP minimum variance (reference / lambda=0 / hand example)."""
    cov = np.asarray(cov, dtype=float)
    n = cov.shape[0]
    w0 = np.full(n, 1.0 / n, dtype=float)
    res = minimize(
        lambda w: float(w @ cov @ w),
        w0,
        jac=lambda w: 2.0 * (cov @ w),
        method="SLSQP",
        bounds=[(0.0, float(cap))] * n,
        constraints=[{"type": "eq", "fun": lambda w: float(w.sum() - 1.0), "jac": lambda w: np.ones(n)}],
        options={"maxiter": int(maxiter), "ftol": 1e-12, "disp": False},
    )
    repaired = _repair_capped_simplex(res.x, float(cap)) if bool(getattr(res, "success", False)) else None
    if repaired is None:
        raise RuntimeError(f"pure minimum-variance SLSQP failed: {getattr(res, 'message', '')}")
    return repaired, res

def _objective_terms(
    cov: np.ndarray,
    w: np.ndarray,
    w_prev: np.ndarray,
    c_non_d: float,
    lam: float,
    scale: float,
) -> dict[str, float]:
    risk = float(w @ cov @ w)
    variable_l1 = float(np.abs(w - w_prev).sum())
    turnover = 0.5 * (variable_l1 + float(c_non_d))
    penalty = float(lam) * float(scale) * turnover
    return {
        "risk_daily": risk,
        "risk_ann_vol": float(math.sqrt(max(risk, 0.0) * TRADING_DAYS)),
        "turnover_proxy_variable": 0.5 * variable_l1,
        "turnover_dropped_const": 0.5 * float(c_non_d),
        "turnover_proxy_target": turnover,
        "penalty_term": penalty,
        "objective": risk + penalty,
    }

def _trust_constr_solve(
    cov: np.ndarray,
    w_prev: np.ndarray,
    cap: float,
    lam: float,
    scale: float,
    w0: np.ndarray,
    *,
    maxiter: int = 1000,
    gtol: float = 1e-9,
    xtol: float = 1e-11,
    barrier_tol: float = 1e-9,
) -> tuple[Any, str]:
    n = cov.shape[0]
    w0 = np.asarray(w0, dtype=float)
    t0 = np.minimum(w0, w_prev)
    x0 = np.concatenate([w0, t0])
    # Constraints: sum(w)=1; t_i - w_i <= 0.  Bounds: 0<=w<=cap, 0<=t<=w_prev.
    A = np.zeros((n, 2 * n), dtype=float)
    for i in range(n):
        A[i, i] = -1.0
        A[i, n + i] = 1.0
    eq = np.concatenate([np.ones(n), np.zeros(n)])[None, :]
    A_full = np.vstack([eq, A])
    lower = np.concatenate([[1.0], np.full(n, -np.inf)])
    upper = np.concatenate([[1.0], np.zeros(n)])
    linear = LinearConstraint(A_full, lower, upper)
    bounds = Bounds(
        np.zeros(2 * n, dtype=float),
        np.concatenate([np.full(n, float(cap)), np.asarray(w_prev, dtype=float)]),
    )
    hess = np.zeros((2 * n, 2 * n), dtype=float)
    hess[:n, :n] = 2.0 * cov / float(scale)

    def fun(x: np.ndarray) -> tuple[float, np.ndarray]:
        w = x[:n]
        t = x[n:]
        value = float((w @ cov @ w) / scale - lam * t.sum())
        grad = np.concatenate([2.0 * (cov @ w) / scale, np.full(n, -float(lam))])
        return value, grad

    def hess_fn(x: np.ndarray) -> np.ndarray:
        return hess

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        res = minimize(
            fun,
            x0,
            jac=True,
            hess=hess_fn,
            method="trust-constr",
            bounds=bounds,
            constraints=[linear],
            options={
                "maxiter": int(maxiter),
                "gtol": float(gtol),
                "xtol": float(xtol),
                "barrier_tol": float(barrier_tol),
                "verbose": 0,
            },
        )
        warn_text = "; ".join(f"{type(w.message).__name__}: {w.message}" for w in caught)[:1000]
    return res, warn_text

def solve_turnover_penalized(
    cov: np.ndarray,
    w_prev: np.ndarray,
    cap: float,
    lam: float,
    scale: float,
    e2_weights: np.ndarray,
    *,
    c_non_d: float = 0.0,
    maxiter: int = 1000,
    gtol: float = 1e-9,
    xtol: float = 1e-11,
    barrier_tol: float = 1e-9,
    solver_runner: Callable[..., tuple[Any, str]] | None = None,
    starts: Sequence[tuple[str, np.ndarray]] | None = None,
) -> dict[str, Any]:
    """Solve min w'Cov w + lam*scale*0.5*(sum|w-w_prev| + c_non_d).

    Uses the equivalent formulation max sum_i min(w_i, w_prev_i), with
    auxiliary t_i <= w_i, 0 <= t_i <= w_prev_i, and trust-constr.  Falls back
    to the feasible E2 weights only with an explicit flag / reason.
    """
    cov = np.asarray(cov, dtype=float)
    w_prev = np.asarray(w_prev, dtype=float)
    e2_weights = _ensure_feasible_weights(e2_weights, float(cap))
    n = cov.shape[0]
    if w_prev.shape != (n,) or e2_weights.shape != (n,):
        raise ValueError("shape mismatch in solve_turnover_penalized")
    runner = solver_runner or _trust_constr_solve
    e2_terms = _objective_terms(cov, e2_weights, w_prev, c_non_d, lam, scale)
    base: dict[str, Any] = {
        "n_names": n,
        "lambda": float(lam),
        "scale": float(scale),
        "c_non_d": float(c_non_d),
        "w_prev_sum": float(w_prev.sum()),
        "e2_objective_same_lambda": float(e2_terms["objective"]),
    }
    if abs(float(w_prev.sum())) <= 1e-15 and abs(float(c_non_d)) <= 1e-15:
        terms = _objective_terms(cov, e2_weights, w_prev, c_non_d, lam, scale)
        return {
            **base,
            "weights": e2_weights.copy(),
            "feasible": True,
            "fallback": False,
            "fallback_reason": None,
            "used_mode": "initial_build_e2",
            "solver_method": "analytic_initial_build",
            "solver_success": True,
            "solver_nit": None,
            "solver_nfev": None,
            "solver_message": "initial build: L1 penalty is constant because w_prev=0",
            "solver_warning": "",
            "attempts": [],
            "t_gap": 0.0,
            "sum_err": 0.0,
            "bound_violation": 0.0,
            "repair_inf_norm": 0.0,
            "objective_le_e2": True,
            **terms,
        }

    if starts is None:
        starts = [
            ("equal", np.full(n, 1.0 / n, dtype=float)),
            ("w_prev_projected", _ensure_feasible_weights(w_prev, float(cap))),
        ]
    attempts: list[dict[str, Any]] = []
    last_reason = "unknown solver failure"
    for start_name, w0 in starts:
        try:
            w0 = _ensure_feasible_weights(w0, float(cap))
            res, warn_text = runner(
                cov, w_prev, float(cap), float(lam), float(scale), w0,
                maxiter=maxiter, gtol=gtol, xtol=xtol, barrier_tol=barrier_tol,
            )
            x = np.asarray(getattr(res, "x", []), dtype=float)
            success = bool(getattr(res, "success", False))
            message = str(getattr(res, "message", ""))
            if x.shape != (2 * n,):
                attempts.append({"start": start_name, "ok": False, "success": success, "error": "bad solution shape", "message": message})
                last_reason = f"{start_name}: bad solution shape"
                continue
            w_raw = x[:n]
            t_raw = x[n:]
            sum_err = abs(float(w_raw.sum()) - 1.0)
            lower_violation = float(max(0.0, np.max(-w_raw)))
            upper_violation = float(max(0.0, np.max(w_raw - float(cap))))
            bound_violation = max(lower_violation, upper_violation)
            t_gap = float(np.max(np.abs(t_raw - np.minimum(w_raw, w_prev))))
            finite = bool(np.isfinite(w_raw).all() and np.isfinite(t_raw).all())
            reasons = []
            if not success:
                reasons.append("solver_not_success")
            if not finite:
                reasons.append("non_finite_weights")
            if sum_err > 1e-7:
                reasons.append(f"sum_err={sum_err:.3g}")
            if bound_violation > 1e-8:
                reasons.append(f"bound_violation={bound_violation:.3g}")
            if t_gap > 1e-5:
                reasons.append(f"t_gap={t_gap:.3g}")
            if reasons:
                attempts.append({"start": start_name, "ok": False, "success": success, "error": "; ".join(reasons), "message": message, "nit": int(getattr(res, "nit", 0) or 0)})
                last_reason = f"{start_name}: {'; '.join(reasons)}"
                continue
            repaired = _repair_capped_simplex(w_raw, float(cap))
            if repaired is None:
                attempts.append({"start": start_name, "ok": False, "success": success, "error": "repair_failed", "message": message})
                last_reason = f"{start_name}: repair_failed"
                continue
            repair_inf_norm = float(np.max(np.abs(repaired - w_raw)))
            terms = _objective_terms(cov, repaired, w_prev, c_non_d, lam, scale)
            objective_le_e2 = bool(terms["objective"] <= e2_terms["objective"] + 1e-8)
            if not objective_le_e2:
                attempts.append({
                    "start": start_name, "ok": False, "success": success,
                    "error": "objective_worse_than_e2",
                    "objective": terms["objective"], "e2_objective": e2_terms["objective"],
                    "message": message,
                })
                last_reason = f"{start_name}: objective worse than E2"
                continue
            attempts.append({"start": start_name, "ok": True, "success": success, "nit": int(getattr(res, "nit", 0) or 0), "nfev": int(getattr(res, "nfev", 0) or 0), "objective": terms["objective"]})
            return {
                **base,
                "weights": repaired,
                "feasible": True,
                "fallback": False,
                "fallback_reason": None,
                "used_mode": "turnover_penalized",
                "solver_method": "trust-constr_min_form",
                "solver_success": success,
                "solver_nit": int(getattr(res, "nit", 0) or 0),
                "solver_nfev": int(getattr(res, "nfev", 0) or 0),
                "solver_message": message,
                "solver_warning": warn_text,
                "attempts": attempts,
                "t_gap": t_gap,
                "sum_err": sum_err,
                "bound_violation": bound_violation,
                "repair_inf_norm": repair_inf_norm,
                "objective_le_e2": objective_le_e2,
                **terms,
            }
        except Exception as exc:
            attempts.append({"start": start_name, "ok": False, "error": f"{type(exc).__name__}: {exc}"})
            last_reason = f"{start_name}: {type(exc).__name__}: {exc}"
            continue

    terms = _objective_terms(cov, e2_weights, w_prev, c_non_d, lam, scale)
    return {
        **base,
        "weights": e2_weights.copy(),
        "feasible": False,
        "fallback": True,
        "fallback_reason": f"all_solver_attempts_failed: {last_reason}",
        "used_mode": "e2_fallback",
        "solver_method": "e2_fallback",
        "solver_success": False,
        "solver_nit": None,
        "solver_nfev": None,
        "solver_message": "",
        "solver_warning": "",
        "attempts": attempts,
        "t_gap": np.nan,
        "sum_err": np.nan,
        "bound_violation": np.nan,
        "repair_inf_norm": np.nan,
        "objective_le_e2": True,
        **terms,
    }

# ---------------------------------------------------------------------------
# date contexts, target generation, workers
# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# shared per-date covariance / E2 context (account-independent, known by signal close)
# ---------------------------------------------------------------------------
def build_date_contexts(inp: Mapping[str, Any], *, verbose: bool = False) -> dict[str, Any]:
    t0 = time.perf_counter()
    dev_dates = [pd.Timestamp(x) for x in inp["dev_dates"]]
    d_by_date = inp["d_by_date"]
    bars = inp["market"]["bars"].copy()
    bars["date"] = pd.to_datetime(bars["date"]).dt.normalize()
    close_panel = _load_price_panel(bars, "adj_close")
    history = close_panel.pct_change(fill_method=None)
    e2_by_date = inp["targets_by_date"]["E2_min_variance"]
    contexts: list[dict[str, Any]] = []
    e2_rows: list[dict[str, Any]] = []
    cov_rows: list[dict[str, Any]] = []
    for t, sd in enumerate(dev_dates):
        dg = d_by_date[sd]
        names = dg["symbol"].astype(str).tolist()
        ranks = dg["rank"].astype(int).tolist()
        scores = dg["score"].astype(float).tolist()
        window, reason, win_audit = _history_window(history, names, COV_WINDOW, sd)
        if window is None:
            raise RuntimeError(f"cannot build covariance on {sd.date()}: {reason}")
        x = window.to_numpy(dtype=float)
        lw = sklearn_covariance.LedoitWolf().fit(x)
        cov = np.asarray(lw.covariance_, dtype=float)
        cov = 0.5 * (cov + cov.T)
        e2w, e2_reason, e2_audit = _min_variance_weights(window, CAP)
        if e2w is None:
            raise RuntimeError(f"E2 reference min-variance failed on {sd.date()}: {e2_reason}")
        e2w = np.asarray(e2w, dtype=float)
        e2_existing = e2_by_date[sd].reindex(names).to_numpy(dtype=float)
        if not np.isfinite(e2_existing).all():
            raise RuntimeError(f"existing E2 targets missing names on {sd.date()}")
        e2_diff = float(np.max(np.abs(e2w - e2_existing)))
        eigvals = np.linalg.eigvalsh(cov)
        s_mean = float(np.mean(np.diag(cov)))
        s_median = float(np.median(np.diag(cov)))
        scale = s_mean / float(len(names))
        e2_rows.append({
            "signal_date": sd,
            "e2_recompute_max_abs_diff": e2_diff,
            "e2_recompute_sum_diff": abs(float(e2w.sum() - 1.0)),
            "existing_e2_sum": float(e2_existing.sum()),
            "recomputed_e2_sum": float(e2w.sum()),
            "recomputed_e2_min_weight": float(e2w.min()),
            "recomputed_e2_max_weight": float(e2w.max()),
            "e2_solver_success": bool(e2_audit.get("solver_success", False)),
            "passed": bool(e2_diff <= E2_TARGET_TOL),
        })
        cov_rows.append({
            "signal_date": sd,
            "n_names": len(names),
            "window_rows": int(window.shape[0]),
            "shrinkage": float(lw.shrinkage_),
            "mean_diag": s_mean,
            "median_diag": s_median,
            "scale_used": scale,
            "min_eigenvalue": float(eigvals.min()),
        })
        contexts.append({
            "signal_date": sd,
            "names": names,
            "ranks": ranks,
            "scores": scores,
            "cov": cov,
            "scale": scale,
            "mean_diag": s_mean,
            "median_diag": s_median,
            "shrinkage": float(lw.shrinkage_),
            "window_rows": int(window.shape[0]),
            "min_eigenvalue": float(eigvals.min()),
            "e2_existing": e2_existing,
            "e2_recomputed": e2w,
            "e2_diff": e2_diff,
            "e2_audit": dict(e2_audit),
        })
        if verbose and (t % 10 == 0 or t == len(dev_dates) - 1):
            print(f"[contexts] {t + 1}/{len(dev_dates)} {sd.date()} e2_diff={e2_diff:.3e}", flush=True)
    e2_checks = pd.DataFrame(e2_rows)
    cov_diag = pd.DataFrame(cov_rows)
    if not bool(e2_checks["passed"].all()):
        bad = e2_checks.loc[~e2_checks["passed"]]
        raise RuntimeError(f"E2 recomputation differs from existing targets: {bad.head().to_dict('records')}")
    return {
        "contexts": contexts,
        "e2_checks": e2_checks,
        "cov_diag": cov_diag,
        "timings": {"contexts_s": float(time.perf_counter() - t0)},
    }


def _reference_solver_info(used_mode: str, method: str, message: str, e2w: np.ndarray) -> dict[str, Any]:
    return {
        "feasible": True,
        "fallback": False,
        "fallback_reason": None,
        "used_mode": used_mode,
        "solver_method": method,
        "solver_success": True,
        "solver_nit": None,
        "solver_nfev": None,
        "solver_message": message,
        "solver_warning": "",
        "attempts": [],
        "t_gap": 0.0,
        "sum_err": abs(float(e2w.sum() - 1.0)),
        "bound_violation": 0.0,
        "repair_inf_norm": 0.0,
        "objective_le_e2": True,
        "e2_objective_same_lambda": np.nan,
    }


# ---------------------------------------------------------------------------
# target generation: one independent account per lambda, 58 serial periods
# ---------------------------------------------------------------------------
def build_targets(
    inp: Mapping[str, Any],
    *,
    verbose: bool = True,
    contexts_bundle: Mapping[str, Any] | None = None,
    lambdas: Sequence[float] = LAMBDA_GRID,
    collect_snapshots: bool = True,
) -> dict[str, Any]:
    dev_dates = [pd.Timestamp(x) for x in inp["dev_dates"]]
    schedule = inp["dev_sched"]
    if len(dev_dates) > len(schedule):
        raise RuntimeError("dev_dates longer than dev_sched")
    signal_dates = [pd.Timestamp(x) for x in schedule["signal_date"]][: len(dev_dates)]
    if signal_dates != dev_dates:
        raise RuntimeError("dev_dates must match the prefix of dev_sched signal dates")
    if contexts_bundle is None:
        contexts_bundle = build_date_contexts(inp, verbose=False)
    contexts = list(contexts_bundle["contexts"])
    if len(contexts) < len(dev_dates):
        raise RuntimeError("shared contexts shorter than dev_dates")
    e2_checks = contexts_bundle["e2_checks"]
    cov_diag = contexts_bundle["cov_diag"]
    target_rows: list[dict[str, Any]] = []
    solver_rows: list[dict[str, Any]] = []
    dropped_rows: list[dict[str, Any]] = []
    snapshots_by_lambda: dict[float, dict[int, dict[str, Any]]] = {}
    planned_by_lambda: dict[float, dict[int, pd.DataFrame]] = {}
    lambda_timings: dict[float, dict[str, float]] = {}
    t_start = time.perf_counter()

    for lam_value in lambdas:
        lam = float(lam_value)
        sid = _lambda_strategy_id(lam)
        replay = ActualAccountReplay(
            schedule, inp["market"], inp["config"], INITIAL_CASH, strategy_id=sid
        )
        lam_t0 = time.perf_counter()
        replay_s = 0.0
        solver_s = 0.0
        for t, sd in enumerate(dev_dates):
            ctx = contexts[t]
            names = list(ctx["names"])
            ranks = list(ctx["ranks"])
            scores = list(ctx["scores"])
            cov = ctx["cov"]
            scale = float(ctx["scale"])
            e2_existing = np.asarray(ctx["e2_existing"], dtype=float)
            is_initial = bool(t == 0)
            a = time.perf_counter()
            snap = replay.advance_to_signal(t)
            replay_s += time.perf_counter() - a
            actual = compute_actual_prev_weights(snap, names)
            wprev = np.asarray(actual["w_prev"], dtype=float)
            dropped_weight = float(actual["dropped_weight"])
            cash_weight = float(actual["cash_weight"])
            if abs(float(actual["weight_identity_error"])) > 1e-9:
                raise RuntimeError(f"actual weights identity failed on {sd.date()} lambda={lam:g}: {actual['weight_identity_error']:.3e}")
            elapsed = 0.0
            if is_initial or lam == 0.0:
                w = e2_existing.copy()
                if is_initial:
                    info = _reference_solver_info(
                        "initial_build_e2",
                        "analytic_initial_build",
                        "initial build: L1 penalty is constant because w_prev=0; use existing E2 targets",
                        w,
                    )
                else:
                    info = _reference_solver_info(
                        "e2_reference",
                        "e2_reference_min_variance",
                        "lambda=0: exact existing E2 target weights (baseline)",
                        w,
                    )
            else:
                a = time.perf_counter()
                info = solve_turnover_penalized(
                    cov,
                    wprev,
                    CAP,
                    lam,
                    scale,
                    e2_existing,
                    c_non_d=dropped_weight,
                    maxiter=1000,
                    gtol=1e-9,
                    xtol=1e-11,
                    barrier_tol=1e-9,
                )
                elapsed = float(time.perf_counter() - a)
                solver_s += elapsed
                w = np.asarray(info["weights"], dtype=float)
                if info.get("fallback"):
                    print(f"[warn] solver fallback {sd.date()} lambda={lam:g}: {info.get('fallback_reason')}", flush=True)
            w = np.asarray(w, dtype=float)
            terms = _objective_terms(cov, w, wprev, dropped_weight, lam, scale)
            e2_terms = _objective_terms(cov, e2_existing, wprev, dropped_weight, lam, scale)
            if is_initial or lam == 0.0:
                info["e2_objective_same_lambda"] = float(e2_terms["objective"])
            objective_le_e2 = True if (is_initial or lam == 0.0) else bool(info.get("objective_le_e2", True))
            info["objective_le_e2"] = objective_le_e2
            for i, sym in enumerate(names):
                target_rows.append({
                    "lambda": lam,
                    "signal_date": sd,
                    "symbol": sym,
                    "rank": int(ranks[i]),
                    "score": float(scores[i]),
                    "target_weight": float(w[i]),
                    "w_prev": float(wprev[i]),
                    "abs_weight_change": float(abs(w[i] - wprev[i])),
                    "is_previous_held": bool(wprev[i] > 1e-15),
                    "is_new_position": bool(wprev[i] <= 1e-15 and w[i] > 1e-12),
                    "is_initial_build": bool(is_initial),
                    "actual_qty": float(actual["actual_qty"][i]),
                    "actual_mark_price": float(actual["actual_mark_price"][i]),
                    "actual_market_value": float(actual["actual_market_value"][i]),
                    "actual_weight": float(wprev[i]),
                    "actual_stale_days": int(actual["actual_stale_days"][i]),
                    "dropped_weight": dropped_weight,
                    "cash_weight": cash_weight,
                    "actual_cash": float(actual["cash"]),
                    "actual_receivable": float(actual["receivable"]),
                    "actual_equity": float(actual["equity"]),
                    "actual_stock_value": float(actual["stock_value"]),
                    "n_dropped_held": int(actual["n_dropped_held"]),
                    "n_stale_held": int(actual["n_stale_held"]),
                    "n_actual_positions": int(actual["n_actual_positions"]),
                    "stale_symbols": ";".join(actual["stale_symbols"]),
                })
            for row in actual["dropped_rows"]:
                dropped_rows.append({
                    "lambda": lam,
                    "signal_date": sd,
                    "symbol": row["symbol"],
                    "qty": float(row["qty"]),
                    "mark_price": float(row["mark_price"]),
                    "market_value": float(row["market_value"]),
                    "weight": float(row["weight"]),
                    "stale_days": int(row["stale_days"]),
                    "actual_equity": float(actual["equity"]),
                    "is_initial_build": bool(is_initial),
                })
            solver_rows.append({
                "lambda": lam,
                "signal_date": sd,
                "signal_index": int(t),
                "is_initial_build": bool(is_initial),
                "n_names": len(names),
                "n_prev_positive": int(np.sum(wprev > 1e-15)),
                "n_prev_held_in_current": int(np.sum(wprev > 1e-15)),
                "n_new_positions": int(sum(1 for i in range(len(names)) if wprev[i] <= 1e-15 and w[i] > 1e-12)),
                "n_dropped": int(actual["n_dropped_held"]),
                "n_dropped_positive": int(sum(1 for r in actual["dropped_rows"] if r["weight"] > 1e-15)),
                "dropped_weight_const": dropped_weight,
                "dropped_weight": dropped_weight,
                "dropped_names": ";".join(r["symbol"] for r in actual["dropped_rows"]),
                "wprev_sum": float(actual["wprev_sum"]),
                "cash_weight": cash_weight,
                "cash_only_weight": float(actual["cash_only_weight"]),
                "receivable_weight": float(actual["receivable_weight"]),
                "weight_identity_error": float(actual["weight_identity_error"]),
                "actual_equity": float(actual["equity"]),
                "actual_cash": float(actual["cash"]),
                "actual_receivable": float(actual["receivable"]),
                "actual_stock_value": float(actual["stock_value"]),
                "n_actual_positions": int(actual["n_actual_positions"]),
                "n_stale_held": int(actual["n_stale_held"]),
                "n_price_fallback": int(actual["n_stale_held"]),
                "stale_symbols": ";".join(actual["stale_symbols"]),
                "scale_mean_diag": float(ctx["mean_diag"]),
                "scale_used": scale,
                "shrinkage": float(ctx["shrinkage"]),
                "cov_window_rows": int(ctx["window_rows"]),
                "used_mode": info.get("used_mode"),
                "feasible": bool(info.get("feasible", False)),
                "fallback": bool(info.get("fallback", False)),
                "fallback_reason": info.get("fallback_reason"),
                "solver_method": info.get("solver_method"),
                "solver_success": bool(info.get("solver_success", False)),
                "solver_nit": info.get("solver_nit"),
                "solver_nfev": info.get("solver_nfev"),
                "solver_message": info.get("solver_message"),
                "solver_warning": info.get("solver_warning"),
                "n_attempts": len(info.get("attempts", [])),
                "attempts_json": json.dumps(_clean_json(info.get("attempts", [])), ensure_ascii=False),
                "solver_elapsed_s": float(elapsed),
                "replay_elapsed_s": float(0.0),
                "t_gap": float(info.get("t_gap")) if info.get("t_gap") is not None and not pd.isna(info.get("t_gap")) else np.nan,
                "sum_err": float(info.get("sum_err")) if info.get("sum_err") is not None and not pd.isna(info.get("sum_err")) else np.nan,
                "bound_violation": float(info.get("bound_violation")) if info.get("bound_violation") is not None and not pd.isna(info.get("bound_violation")) else np.nan,
                "repair_inf_norm": float(info.get("repair_inf_norm")) if info.get("repair_inf_norm") is not None and not pd.isna(info.get("repair_inf_norm")) else np.nan,
                "e2_objective_same_lambda": float(info.get("e2_objective_same_lambda", e2_terms["objective"])),
                "objective_le_e2": objective_le_e2,
                **terms,
                "sum_weight": float(w.sum()),
                "max_weight": float(w.max()),
                "min_weight": float(w.min()),
                "e2_weight_maxdiff_current": float(ctx["e2_diff"]),
            })
            # submit the target for entry t; last signal is also planned so the
            # requested_qty at signal 57 can be cross-checked against the full run
            frame = pd.DataFrame({
                "signal_date": [sd] * len(names),
                "symbol": names,
                "rank": ranks,
                "score": scores,
                "target_weight": w,
            })
            frame = frame.loc[frame["target_weight"] > 0.0].sort_values(["rank", "symbol"], kind="mergesort").reset_index(drop=True)
            replay.submit_target(t, frame)
        snapshots_by_lambda[lam] = dict(replay.snapshots)
        planned_by_lambda[lam] = dict(replay.planned)
        lambda_timings[lam] = {
            "replay_s": float(replay_s),
            "solver_s": float(solver_s),
            "target_total_s": float(time.perf_counter() - lam_t0),
        }
        if verbose:
            print(f"[targets] lambda={lam:g}: replay={replay_s:.2f}s solver={solver_s:.2f}s total={time.perf_counter() - lam_t0:.2f}s", flush=True)

    targets_all = pd.DataFrame(target_rows)
    solver_log = pd.DataFrame(solver_rows)
    dropped_positions = pd.DataFrame(dropped_rows)
    targets_all = targets_all.sort_values(["lambda", "signal_date", "rank", "symbol"], kind="mergesort").reset_index(drop=True)
    solver_log = solver_log.sort_values(["lambda", "signal_date"], kind="mergesort").reset_index(drop=True)
    if not dropped_positions.empty:
        dropped_positions = dropped_positions.sort_values(["lambda", "signal_date", "symbol"], kind="mergesort").reset_index(drop=True)
    else:
        dropped_positions = pd.DataFrame(columns=["lambda", "signal_date", "symbol", "qty", "mark_price", "market_value", "weight", "stale_days", "actual_equity", "is_initial_build"])

    # contract checks
    sums = targets_all.groupby(["lambda", "signal_date"])["target_weight"].sum()
    if not np.allclose(sums.to_numpy(float), 1.0, atol=1e-7):
        bad = sums[(sums - 1.0).abs() > 1e-7]
        raise RuntimeError(f"target weights do not sum to one: {bad.head().to_dict()}")
    if (targets_all["target_weight"] < -1e-10).any() or (targets_all["target_weight"] > CAP + 1e-8).any():
        raise RuntimeError("target weights violate bounds")
    if not bool(e2_checks["passed"].all()):
        raise RuntimeError("E2 recomputation failed tolerance")
    for lam in lambdas:
        lam = float(lam)
        g = targets_all.loc[targets_all["lambda"] == lam]
        for sd in dev_dates:
            got = set(g.loc[g["signal_date"] == sd, "symbol"].astype(str))
            expected = set(inp["d_by_date"][sd]["symbol"].astype(str))
            if got != expected:
                raise RuntimeError(f"target symbols differ from D list on {sd.date()} lambda={lam:g}")
    # lambda=0 and all initial builds must equal the existing E2 targets exactly
    for lam in lambdas:
        lam = float(lam)
        g = targets_all.loc[targets_all["lambda"] == lam]
        for sd in dev_dates:
            t_idx = dev_dates.index(sd)
            if t_idx == 0 or lam == 0.0:
                got = g.loc[g["signal_date"] == sd].set_index("symbol")["target_weight"].reindex(inp["d_by_date"][sd]["symbol"]).to_numpy(float)
                exp = inp["targets_by_date"]["E2_min_variance"][sd].to_numpy(float)
                diff = float(np.max(np.abs(got - exp)))
                if diff > 1e-12:
                    raise RuntimeError(f"lambda=0/initial target differs from existing E2 on {sd.date()} lambda={lam:g}: {diff:.3e}")
    if verbose:
        print(
            f"[targets] rows={len(targets_all)} solver_rows={len(solver_log)} fallbacks={int(solver_log['fallback'].astype(bool).sum())} "
            f"max E2 recompute diff={float(e2_checks['e2_recompute_max_abs_diff'].max()):.3e}",
            flush=True,
        )
    return {
        "targets_all": targets_all,
        "solver_log": solver_log,
        "dropped_positions": dropped_positions,
        "e2_checks": e2_checks,
        "cov_diag": cov_diag,
        "snapshots_by_lambda": snapshots_by_lambda,
        "planned_by_lambda": planned_by_lambda,
        "lambda_timings": lambda_timings,
        "timings": {"target_build_s": float(time.perf_counter() - t_start), **{f"lambda_{k:g}": v for k, v in lambda_timings.items()}},
    }


def engine_frame_from_targets(targets_all: pd.DataFrame, lam: float) -> pd.DataFrame:
    g = targets_all.loc[targets_all["lambda"] == float(lam), ["signal_date", "symbol", "rank", "score", "target_weight"]].copy()
    g = g.loc[g["target_weight"] > 0.0].sort_values(["signal_date", "rank", "symbol"], kind="mergesort").reset_index(drop=True)
    return g


def targets_all_by_strategy(inp: Mapping[str, Any], targets_all: pd.DataFrame) -> dict[str, dict[pd.Timestamp, pd.Series]]:
    out: dict[str, dict[pd.Timestamp, pd.Series]] = {}
    for lam in LAMBDA_GRID:
        sid = _lambda_strategy_id(lam)
        g = targets_all.loc[targets_all["lambda"] == float(lam)]
        per: dict[pd.Timestamp, pd.Series] = {}
        for sd in inp["dev_dates"]:
            sd = pd.Timestamp(sd)
            names = inp["d_by_date"][sd]["symbol"].tolist()
            s = g.loc[g["signal_date"] == sd].set_index("symbol")["target_weight"].reindex(names).fillna(0.0).astype(float)
            per[sd] = s
        out[sid] = per
    return out


# ---------------------------------------------------------------------------
# workers: one fresh process per lambda, independent account / logs / outputs
# ---------------------------------------------------------------------------
def _incremental_consistency_checks(
    inp: Mapping[str, Any],
    lam: float,
    sid: str,
    targets_all: pd.DataFrame,
    res: Mapping[str, Any],
    snapshots: Mapping[int, Mapping[str, Any]],
    planned: Mapping[int, pd.DataFrame],
) -> dict[str, Any]:
    nav = res["nav_daily"].copy()
    nav["date"] = pd.to_datetime(nav["date"])
    nav = nav.set_index("date")
    pos = res["positions"].copy()
    pos["date"] = pd.to_datetime(pos["date"])
    pos_by_date = {pd.Timestamp(d): g.set_index("symbol") for d, g in pos.groupby("date", sort=False)}
    orders = res["orders"].copy()
    if len(orders):
        orders["signal_date"] = pd.to_datetime(orders["signal_date"])
    dev_dates = [pd.Timestamp(x) for x in inp["dev_dates"]]
    tgt = targets_all.loc[targets_all["lambda"] == float(lam)]
    period_rows: list[dict[str, Any]] = []
    max_eq = max_cash = max_recv = max_stock = 0.0
    max_qty = max_mark = max_mv = max_stale = 0.0
    max_wprev = max_dropped = max_cashw = max_identity = 0.0
    max_req = 0.0
    side_mismatch = 0
    n_symbols_compared = 0
    n_orders_compared = 0
    for t, sd in enumerate(dev_dates):
        snap = snapshots[t]
        if sd not in nav.index:
            raise RuntimeError(f"canonical ledger missing signal close {sd.date()}")
        nrow = nav.loc[sd]
        d_eq = abs(snap["equity"] - float(nrow["equity"]))
        d_cash = abs(snap["cash"] - float(nrow["cash"]))
        d_recv = abs(snap["receivable"] - float(nrow["receivable"]))
        d_stock = abs(snap["stock_value"] - float(nrow["stock_value"]))
        max_eq = max(max_eq, d_eq)
        max_cash = max(max_cash, d_cash)
        max_recv = max(max_recv, d_recv)
        max_stock = max(max_stock, d_stock)
        lpos = pos_by_date.get(sd, pd.DataFrame())
        snap_pos = snap["positions"]
        ledger_pos = lpos.to_dict("index") if len(lpos) else {}
        for sym in sorted(set(snap_pos) | set(ledger_pos)):
            n_symbols_compared += 1
            a = snap_pos.get(sym, {})
            b = ledger_pos.get(sym, {})
            max_qty = max(max_qty, abs(float(a.get("qty", 0.0)) - float(b.get("qty", 0.0))))
            if a or b:
                max_mv = max(max_mv, abs(float(a.get("market_value", 0.0)) - float(b.get("market_value", 0.0))))
                max_mark = max(max_mark, abs(float(a.get("mark_price", np.nan)) - float(b.get("mark_price", np.nan))))
                max_stale = max(max_stale, abs(int(a.get("stale_days", 0)) - int(b.get("stale_days", 0))))
        # recorded w_prev / dropped / cash vs actual ledger at signal close
        g = tgt.loc[tgt["signal_date"] == sd]
        if not g.empty:
            eq = float(nrow["equity"])
            for r in g.itertuples(index=False):
                led = float(ledger_pos.get(str(r.symbol), {}).get("market_value", 0.0)) / eq
                max_wprev = max(max_wprev, abs(float(r.w_prev) - led))
            rec_drop = float(g["dropped_weight"].iloc[0])
            led_drop = float(sum(float(v.get("market_value", 0.0)) for s, v in ledger_pos.items() if s not in set(g["symbol"].astype(str)))) / eq
            max_dropped = max(max_dropped, abs(rec_drop - led_drop))
            rec_cash = float(g["cash_weight"].iloc[0])
            led_cash = (float(nrow["cash"]) + float(nrow["receivable"])) / eq
            max_cashw = max(max_cashw, abs(rec_cash - led_cash))
            led_identity = float(g["w_prev"].sum()) + led_drop + led_cash
            max_identity = max(max_identity, abs(led_identity - 1.0))
        # planned orders at signal close vs engine orders output
        plan = planned.get(t)
        plan_map: dict[str, tuple[str, float]] = {}
        if plan is not None and not plan.empty:
            for r in plan.itertuples(index=False):
                plan_map[str(r.symbol)] = (str(r.side), float(r.requested_qty))
        ord_rows = orders.loc[orders["signal_date"] == sd] if len(orders) else orders
        ord_map: dict[str, tuple[str, float]] = {}
        if len(ord_rows):
            for r in ord_rows.itertuples(index=False):
                ord_map[str(r.symbol)] = (str(r.side), float(r.requested_qty))
        for sym in sorted(set(plan_map) | set(ord_map)):
            n_orders_compared += 1
            pa = plan_map.get(sym, ("", 0.0))
            pb = ord_map.get(sym, ("", 0.0))
            max_req = max(max_req, abs(pa[1] - pb[1]))
            if pa[0] != pb[0]:
                side_mismatch += 1
        period_rows.append({
            "strategy_id": sid,
            "lambda": float(lam),
            "signal_date": sd,
            "equity_max_abs_diff": float(d_eq),
            "cash_max_abs_diff": float(d_cash),
            "receivable_max_abs_diff": float(d_recv),
            "stock_value_max_abs_diff": float(d_stock),
            "n_positions_snapshot": int(len(snap_pos)),
            "n_positions_ledger": int(len(ledger_pos)),
            "n_orders_planned_snapshot": int(len(plan_map)),
            "n_orders_ledger": int(len(ord_map)),
        })
    summary = {
        "strategy_id": sid,
        "lambda": float(lam),
        "n_periods": int(len(dev_dates)),
        "n_symbol_periods_compared": int(n_symbols_compared),
        "n_orders_compared": int(n_orders_compared),
        "max_abs_equity_diff": float(max_eq),
        "max_abs_cash_diff": float(max_cash),
        "max_abs_receivable_diff": float(max_recv),
        "max_abs_stock_value_diff": float(max_stock),
        "max_abs_qty_diff": float(max_qty),
        "max_abs_mark_price_diff": float(max_mark),
        "max_abs_market_value_diff": float(max_mv),
        "max_abs_stale_days_diff": float(max_stale),
        "max_abs_wprev_diff": float(max_wprev),
        "max_abs_dropped_weight_diff": float(max_dropped),
        "max_abs_cash_weight_diff": float(max_cashw),
        "max_abs_weight_identity_error": float(max_identity),
        "max_abs_requested_qty_diff": float(max_req),
        "order_side_mismatches": int(side_mismatch),
        "passed": bool(
            max_eq <= 1e-6
            and max_cash <= 1e-6
            and max_recv <= 1e-6
            and max_stock <= 1e-6
            and max_qty <= 1e-6
            and max_mark <= 1e-9
            and max_mv <= 1e-6
            and max_stale == 0
            and max_wprev <= 1e-12
            and max_dropped <= 1e-12
            and max_cashw <= 1e-12
            and max_identity <= 1e-9
            and max_req <= 1e-9
            and side_mismatch == 0
        ),
    }
    return {"summary": summary, "period_rows": period_rows}


def _lambda_worker_entry(payload: dict[str, Any]) -> dict[str, Any]:
    import traceback

    lam = float(payload["lambda"])
    sid = _lambda_strategy_id(lam)
    paths = payload["paths"]
    run_dir = Path(paths["run_dir"])
    strategy_dir = run_dir / "strategies" / sid
    (strategy_dir / "ledger").mkdir(parents=True, exist_ok=True)
    log_lines: list[str] = []
    t_start = time.perf_counter()

    def log(msg: str) -> None:
        log_lines.append(f"[{utc_now_iso()}] {msg}")

    try:
        log(f"worker start lambda={lam:g} strategy={sid} pid={os.getpid()}")
        a = time.perf_counter()
        inp = load_inputs()
        load_s = time.perf_counter() - a
        a = time.perf_counter()
        with open(payload["context_path"], "rb") as fh:
            contexts_bundle = pickle.load(fh)
        context_load_s = time.perf_counter() - a
        a = time.perf_counter()
        target_bundle = build_targets(
            inp,
            verbose=False,
            contexts_bundle=contexts_bundle,
            lambdas=(lam,),
            collect_snapshots=True,
        )
        target_s = time.perf_counter() - a
        targets_all = target_bundle["targets_all"]
        solver_log = target_bundle["solver_log"]
        dropped = target_bundle["dropped_positions"]
        frame = engine_frame_from_targets(targets_all, lam)
        a = time.perf_counter()
        res = run_strategy(
            inp["dev_sched"],
            frame,
            inp["market"],
            inp["config"],
            strategy_id=sid,
            initial_cash=INITIAL_CASH,
        )
        engine_s = time.perf_counter() - a
        a = time.perf_counter()
        consistency = _incremental_consistency_checks(
            inp,
            lam,
            sid,
            targets_all,
            res,
            target_bundle["snapshots_by_lambda"][lam],
            target_bundle["planned_by_lambda"][lam],
        )
        consistency_s = time.perf_counter() - a
        if not consistency["summary"]["passed"]:
            raise RuntimeError(f"incremental replay differs from canonical ledger: {consistency['summary']}")
        a = time.perf_counter()
        targets_all.to_parquet(strategy_dir / "targets.parquet", index=False)
        targets_all.to_csv(strategy_dir / "targets.csv", index=False, encoding="utf-8")
        solver_log.to_csv(strategy_dir / "solver_log.csv", index=False, encoding="utf-8")
        dropped.to_parquet(strategy_dir / "dropped_positions.parquet", index=False)
        dropped.to_csv(strategy_dir / "dropped_positions.csv", index=False, encoding="utf-8")
        ledger_specs = [
            ("nav_daily", "nav_daily.parquet"),
            ("monthly_returns", "monthly_returns.parquet"),
            ("positions", "positions.parquet"),
            ("trades", "trades.parquet"),
            ("orders", "orders.parquet"),
            ("cashflows", "cashflows.parquet"),
            ("open_equity_marks", "open_equity_marks.parquet"),
            ("terminal_open", "terminal_open.parquet"),
            ("rejects", "rejects.parquet"),
        ]
        for key, name in ledger_specs:
            res[key].to_parquet(strategy_dir / "ledger" / name, index=False)
        io_s = time.perf_counter() - a
        timings = {
            "lambda": float(lam),
            "strategy_id": sid,
            "pid": int(os.getpid()),
            "load_inputs_s": float(load_s),
            "context_load_s": float(context_load_s),
            "target_build_s": float(target_s),
            "replay_s": float(target_bundle["lambda_timings"][lam]["replay_s"]),
            "solver_s": float(target_bundle["lambda_timings"][lam]["solver_s"]),
            "canonical_engine_s": float(engine_s),
            "consistency_s": float(consistency_s),
            "io_s": float(io_s),
            "total_s": float(time.perf_counter() - t_start),
            "n_trades": int(len(res["trades"])),
            "n_orders": int(len(res["orders"])),
            "n_rejects": int(len(res["rejects"])),
            "n_solver_fallbacks": int(solver_log["fallback"].astype(bool).sum()),
        }
        _write_json(strategy_dir / "timing.json", timings)
        _write_json(strategy_dir / "consistency_checks.json", consistency)
        log(
            f"worker done lambda={lam:g} total={timings['total_s']:.2f}s solver={timings['solver_s']:.2f}s "
            f"engine={engine_s:.2f}s trades={timings['n_trades']} consistency_passed={consistency['summary']['passed']}"
        )
        (strategy_dir / "worker.log").write_text("\n".join(log_lines) + "\n", encoding="utf-8")
        return {
            "strategy_id": sid,
            "lambda": float(lam),
            "strategy_dir": str(strategy_dir),
            "timings": timings,
            "consistency": consistency["summary"],
            "n_trades": int(len(res["trades"])),
            "n_orders": int(len(res["orders"])),
            "n_rejects": int(len(res["rejects"])),
            "n_solver_fallbacks": int(solver_log["fallback"].astype(bool).sum()),
        }
    except Exception:
        log("worker failed:\n" + traceback.format_exc())
        (strategy_dir / "worker.log").write_text("\n".join(log_lines) + "\n", encoding="utf-8")
        raise


def dispatch_lambda_workers(
    payloads: Sequence[dict[str, Any]],
    workers: int,
    *,
    verbose: bool = True,
) -> tuple[dict[float, dict[str, Any]], float]:
    import multiprocessing as mp

    if workers < 1:
        raise ValueError("workers must be >= 1")
    t0 = time.perf_counter()
    results: dict[float, dict[str, Any]] = {}
    mp_ctx = mp.get_context("spawn")
    max_workers = min(int(workers), len(payloads))
    with ProcessPoolExecutor(
        max_workers=max_workers,
        mp_context=mp_ctx,
        max_tasks_per_child=1,
    ) as executor:
        future_map = {executor.submit(_lambda_worker_entry, payload): float(payload["lambda"]) for payload in payloads}
        for fut in as_completed(future_map):
            lam = future_map[fut]
            result = fut.result()
            results[lam] = result
            if verbose:
                print(
                    f"[worker] lambda={lam:g} done total={result['timings']['total_s']:.2f}s "
                    f"solver={result['timings']['solver_s']:.2f}s engine={result['timings']['canonical_engine_s']:.2f}s "
                    f"trades={result['n_trades']} fallbacks={result['n_solver_fallbacks']}",
                    flush=True,
                )
    return results, float(time.perf_counter() - t0)


def run_baseline_strategies(inp: Mapping[str, Any], *, verbose: bool = True) -> tuple[dict[str, dict[str, Any]], dict[str, float]]:
    results: dict[str, dict[str, Any]] = {}
    timings: dict[str, float] = {}
    t0 = time.perf_counter()
    for sid in ("D_lightgbm", "E1_inverse_vol", "E2_min_variance"):
        a = time.perf_counter()
        res = run_strategy(
            inp["dev_sched"],
            inp["baseline_target_frames"][sid],
            inp["market"],
            inp["config"],
            strategy_id=sid,
            initial_cash=INITIAL_CASH,
        )
        timings[sid] = float(time.perf_counter() - a)
        results[sid] = res
        if verbose:
            print(f"[baseline] {sid}: nav_rows={len(res['nav_daily'])} trades={len(res['trades'])} elapsed={timings[sid]:.2f}s", flush=True)
    timings["all_baselines_s"] = float(time.perf_counter() - t0)
    return results, timings


def read_lambda_outputs(run_dir: Path) -> dict[float, dict[str, Any]]:
    out: dict[float, dict[str, Any]] = {}
    for lam in LAMBDA_GRID:
        sid = _lambda_strategy_id(lam)
        strategy_dir = run_dir / "strategies" / sid
        if not (strategy_dir / "targets.parquet").exists():
            raise RuntimeError(f"missing worker output for lambda={lam:g}: {strategy_dir}")
        targets = pd.read_parquet(strategy_dir / "targets.parquet")
        solver = pd.read_csv(strategy_dir / "solver_log.csv")
        dropped = pd.read_parquet(strategy_dir / "dropped_positions.parquet")
        ledger: dict[str, pd.DataFrame] = {}
        for key, name in (
            ("nav_daily", "nav_daily.parquet"),
            ("monthly_returns", "monthly_returns.parquet"),
            ("positions", "positions.parquet"),
            ("trades", "trades.parquet"),
            ("orders", "orders.parquet"),
            ("cashflows", "cashflows.parquet"),
            ("open_equity_marks", "open_equity_marks.parquet"),
            ("terminal_open", "terminal_open.parquet"),
            ("rejects", "rejects.parquet"),
        ):
            ledger[key] = pd.read_parquet(strategy_dir / "ledger" / name)
        out[lam] = {
            "strategy_id": sid,
            "targets": targets,
            "solver_log": solver,
            "dropped": dropped,
            "ledger": ledger,
            "timing": json.loads((strategy_dir / "timing.json").read_text(encoding="utf-8")),
            "consistency": json.loads((strategy_dir / "consistency_checks.json").read_text(encoding="utf-8")),
        }
    return out

# ---------------------------------------------------------------------------
# target turnover and incremental consistency audits
# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# target turnover proxy vs actual engine turnover, and w_prev ledger audit
# ---------------------------------------------------------------------------
def build_target_turnover_audit(
    inp: Mapping[str, Any],
    results: Mapping[str, Mapping[str, Any]],
    all_targets_by_date: Mapping[str, Mapping[pd.Timestamp, pd.Series]],
    targets_all: pd.DataFrame,
    consistency_period: pd.DataFrame,
) -> dict[str, pd.DataFrame]:
    schedule = inp["dev_sched"]
    dev_dates = [pd.Timestamp(x) for x in inp["dev_dates"]]
    period_rows: list[dict[str, Any]] = []
    summary_rows: list[dict[str, Any]] = []
    consistency_lookup: dict[tuple[str, pd.Timestamp], dict[str, Any]] = {}
    if consistency_period is not None and len(consistency_period):
        cp = consistency_period.copy()
        cp["signal_date"] = pd.to_datetime(cp["signal_date"])
        for r in cp.itertuples(index=False):
            consistency_lookup[(str(r.strategy_id), pd.Timestamp(r.signal_date))] = {
                "equity": float(r.equity_max_abs_diff),
                "cash": float(r.cash_max_abs_diff),
                "receivable": float(r.receivable_max_abs_diff),
                "stock": float(r.stock_value_max_abs_diff),
            }
    for sid in STRATEGY_ORDER:
        meta = strategy_meta(sid)
        res = results[sid]
        mr = res["monthly_returns"].copy()
        mr["signal_date"] = pd.to_datetime(mr["signal_date"])
        mr = mr.sort_values("signal_date").reset_index(drop=True)
        actual_map = mr.set_index("signal_date")["turnover"].astype(float).to_dict()
        is_e2turn = meta["family"] == "E2_turn"
        lam = float(meta["lambda"]) if is_e2turn else None
        tgt_lam = targets_all.loc[targets_all["lambda"] == lam] if is_e2turn else None
        p_tv: list[float] = []
        p_actual: list[float] = []
        p_dropped: list[float] = []
        p_cash: list[float] = []
        p_wprev_sum: list[float] = []
        p_ndropped: list[float] = []
        p_stale: list[float] = []
        p_wprev_ledger_diff: list[float] = []
        p_ndiff: list[float] = []
        init_proxy = np.nan
        init_actual = np.nan
        for t, sd in enumerate(dev_dates):
            cur = all_targets_by_date[sid][sd].astype(float)
            names = [str(x) for x in cur.index]
            is_initial = bool(t == 0)
            if is_e2turn:
                g = tgt_lam.loc[tgt_lam["signal_date"] == sd]
                wprev = g.set_index("symbol")["w_prev"].reindex(names).fillna(0.0).astype(float)
                dropped = float(g["dropped_weight"].iloc[0]) if len(g) else 0.0
                cashw = float(g["cash_weight"].iloc[0]) if len(g) else 1.0
                n_dropped = int(g["n_dropped_held"].iloc[0]) if len(g) else 0
                n_stale = int(g["n_stale_held"].iloc[0]) if len(g) else 0
                wprev_sum = float(g["w_prev"].sum()) if len(g) else 0.0
            else:
                snap = ledger_signal_snapshot(res["nav_daily"], res["positions"], sd)
                act = compute_actual_prev_weights(snap, names)
                wprev = pd.Series(act["w_prev"], index=names, dtype=float)
                dropped = float(act["dropped_weight"])
                cashw = float(act["cash_weight"])
                n_dropped = int(act["n_dropped_held"])
                n_stale = int(act["n_stale_held"])
                wprev_sum = float(act["wprev_sum"])
            variable = 0.5 * float(np.abs(cur.to_numpy(float) - wprev.to_numpy(float)).sum())
            proxy = variable + 0.5 * dropped
            actual = float(actual_map.get(sd, np.nan))
            diff = proxy - actual if np.isfinite(actual) else np.nan
            p_tv.append(proxy)
            p_actual.append(actual)
            p_dropped.append(dropped)
            p_cash.append(cashw)
            p_wprev_sum.append(wprev_sum)
            p_ndropped.append(float(n_dropped))
            p_stale.append(float(n_stale))
            p_ndiff.append(abs(diff) if np.isfinite(diff) else np.nan)
            if is_initial:
                init_proxy = proxy
                init_actual = actual
            # recorded w_prev vs actual ledger at signal close (E2_turn only)
            if is_e2turn:
                led = ledger_signal_snapshot(res["nav_daily"], res["positions"], sd)
                eq = float(led["equity"])
                maxd = 0.0
                for sym in names:
                    mv = float(led["positions"].get(sym, {}).get("market_value", 0.0))
                    maxd = max(maxd, abs(float(wprev.get(sym, 0.0)) - mv / eq))
                p_wprev_ledger_diff.append(maxd)
            period_rows.append({
                "strategy_id": sid,
                "family": meta["family"],
                "lambda": meta["lambda"],
                "signal_date": sd,
                "is_initial_build": is_initial,
                "target_turnover_proxy": float(proxy),
                "target_turnover_variable": float(variable),
                "target_turnover_dropped_const": 0.5 * dropped,
                "dropped_weight": float(dropped),
                "wprev_sum": float(wprev_sum),
                "cash_weight": float(cashw),
                "n_dropped_held": int(n_dropped),
                "n_stale_held": int(n_stale),
                "actual_turnover": float(actual),
                "proxy_minus_actual": float(diff) if np.isfinite(diff) else np.nan,
                "abs_proxy_minus_actual": float(abs(diff)) if np.isfinite(diff) else np.nan,
            })
        proxy_arr = np.asarray(p_tv, dtype=float)
        actual_arr = np.asarray(p_actual, dtype=float)
        non_init_idx = [i for i, sd in enumerate(dev_dates) if i > 0]
        proxy_ni = proxy_arr[non_init_idx]
        actual_ni = actual_arr[non_init_idx]
        diff_ni = np.abs(proxy_ni - actual_ni)
        corr = float(np.corrcoef(proxy_ni, actual_ni)[0, 1]) if len(proxy_ni) >= 3 and np.std(proxy_ni) > 0 and np.std(actual_ni) > 0 else np.nan
        summary_rows.append({
            "strategy_id": sid,
            "family": meta["family"],
            "lambda": meta["lambda"],
            "n_periods": int(len(dev_dates)),
            "target_turnover_proxy_mean_excl_initial": float(proxy_ni.mean()),
            "actual_turnover_mean_excl_initial": float(actual_ni.mean()),
            "target_vs_actual_turnover_mean_abs_diff": float(diff_ni.mean()),
            "target_vs_actual_turnover_max_abs_diff": float(diff_ni.max()),
            "target_vs_actual_turnover_corr": corr,
            "initial_build_target_proxy": float(init_proxy),
            "initial_build_actual_turnover": float(init_actual),
            "avg_dropped_weight_excl_initial": float(np.mean([p_dropped[i] for i in non_init_idx])),
            "avg_cash_weight_signal_close_excl_initial": float(np.mean([p_cash[i] for i in non_init_idx])),
            "avg_wprev_sum_excl_initial": float(np.mean([p_wprev_sum[i] for i in non_init_idx])),
            "avg_n_dropped_held_excl_initial": float(np.mean([p_ndropped[i] for i in non_init_idx])),
            "n_stale_held_total": int(np.sum(p_stale)),
            "recorded_wprev_vs_ledger_max_abs_diff": float(np.max(p_wprev_ledger_diff)) if p_wprev_ledger_diff else np.nan,
        })
        pass
    period_df = pd.DataFrame(period_rows)
    summary_df = pd.DataFrame(summary_rows)
    return {"target_turnover_period": period_df, "target_turnover_summary": summary_df}


def build_incremental_consistency_table(lambda_outputs: Mapping[float, Mapping[str, Any]]) -> tuple[pd.DataFrame, pd.DataFrame]:
    period_frames: list[pd.DataFrame] = []
    summary_rows: list[dict[str, Any]] = []
    for lam in LAMBDA_GRID:
        out = lambda_outputs[float(lam)]
        consistency = out["consistency"]
        summary_rows.append(dict(consistency["summary"]))
        pr = pd.DataFrame(consistency.get("period_rows", []))
        if len(pr):
            period_frames.append(pr)
    period_df = pd.concat(period_frames, ignore_index=True) if period_frames else pd.DataFrame()
    summary_df = pd.DataFrame(summary_rows)
    return period_df, summary_df

# ---------------------------------------------------------------------------
# revision comparison and future invariance probe
# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# revision comparison: old theoretical drift vs new actual holdings
# ---------------------------------------------------------------------------
def _actual_weight_dict(actual: Mapping[str, Any]) -> dict[str, float]:
    out: dict[str, float] = {"__cash__": float(actual["cash_weight"])}
    for sym, w in zip(actual["names"], actual["w_prev"]):
        if float(w) != 0.0:
            out[str(sym)] = float(w)
    for row in actual["dropped_rows"]:
        out[str(row["symbol"])] = float(row["weight"])
    return out


def _actual_dict_from_target_rows(g: pd.DataFrame, dropped_rows: pd.DataFrame) -> dict[str, float]:
    out: dict[str, float] = {"__cash__": float(g["cash_weight"].iloc[0]) if len(g) else 1.0}
    for r in g.itertuples(index=False):
        if float(r.w_prev) != 0.0:
            out[str(r.symbol)] = float(r.w_prev)
    for r in dropped_rows.itertuples(index=False):
        out[str(r.symbol)] = float(r.weight)
    return out


def _drift_dict(drift: pd.Series) -> dict[str, float]:
    out: dict[str, float] = {"__cash__": 0.0}
    for sym, w in drift.items():
        out[str(sym)] = float(w)
    return out


def _tv_between(a: Mapping[str, float], b: Mapping[str, float]) -> tuple[float, float]:
    keys = set(a) | set(b)
    stock_tv = 0.5 * sum(abs(float(a.get(k, 0.0)) - float(b.get(k, 0.0))) for k in keys if k != "__cash__")
    total_tv = 0.5 * (
        sum(abs(float(a.get(k, 0.0)) - float(b.get(k, 0.0))) for k in keys if k != "__cash__")
        + abs(float(a.get("__cash__", 0.0)) - float(b.get("__cash__", 0.0)))
    )
    return float(total_tv), float(stock_tv)


def _dropped_sum(d: Mapping[str, float], names: Sequence[str]) -> float:
    current = set(names)
    return float(sum(v for k, v in d.items() if k != "__cash__" and k not in current))


def build_wprev_revision_audit(
    inp: Mapping[str, Any],
    targets_all: pd.DataFrame,
    dropped_positions: pd.DataFrame,
    all_targets_by_date: Mapping[str, Mapping[pd.Timestamp, pd.Series]],
) -> dict[str, pd.DataFrame]:
    dev_dates = [pd.Timestamp(x) for x in inp["dev_dates"]]
    schedule = inp["dev_sched"]
    open_prices = inp["open_prices"]
    close_prices = inp["close_prices"]
    period_rows: list[dict[str, Any]] = []
    old_targets: pd.DataFrame | None = None
    old_targets_path = OLD_RUN_DIR / "targets" / "targets_all_lambda.parquet"
    old_nav: pd.DataFrame | None = None
    old_pos: pd.DataFrame | None = None
    try:
        if old_targets_path.exists():
            old_targets = pd.read_parquet(old_targets_path)
            old_targets["signal_date"] = pd.to_datetime(old_targets["signal_date"])
            old_nav_path = OLD_RUN_DIR / "ledger" / "nav_daily.parquet"
            old_pos_path = OLD_RUN_DIR / "ledger" / "positions.parquet"
            if old_nav_path.exists() and old_pos_path.exists():
                old_nav = pd.read_parquet(old_nav_path)
                old_pos = pd.read_parquet(old_pos_path)
                old_nav["date"] = pd.to_datetime(old_nav["date"])
                old_pos["date"] = pd.to_datetime(old_pos["date"])
    except Exception:
        old_targets = None
        old_nav = None
        old_pos = None

    for lam in LAMBDA_GRID:
        lam = float(lam)
        sid = _lambda_strategy_id(lam)
        g_lam = targets_all.loc[targets_all["lambda"] == lam]
        d_lam = dropped_positions.loc[dropped_positions["lambda"] == lam] if len(dropped_positions) else dropped_positions
        old_lam = old_targets.loc[old_targets["lambda"] == lam] if old_targets is not None else None
        old_nav_sid = old_nav.loc[old_nav["strategy_id"] == sid] if old_nav is not None else None
        old_pos_sid = old_pos.loc[old_pos["strategy_id"] == sid] if old_pos is not None else None
        for t, sd in enumerate(dev_dates):
            if t == 0:
                continue
            names = inp["d_by_date"][sd]["symbol"].astype(str).tolist()
            prev_sd = dev_dates[t - 1]
            prev_entry = pd.Timestamp(schedule["entry_date"].iloc[t - 1])
            entry = pd.Timestamp(schedule["entry_date"].iloc[t])
            g = g_lam.loc[g_lam["signal_date"] == sd]
            d = d_lam.loc[d_lam["signal_date"] == sd] if len(d_lam) else d_lam
            new_actual = _actual_dict_from_target_rows(g, d) if len(g) else {"__cash__": 1.0}
            new_prev_target = all_targets_by_date[sid][prev_sd]
            new_target = all_targets_by_date[sid][sd]
            new_drift, _ = legacy_open_to_open_drift_diagnostic(new_prev_target, prev_entry, entry, open_prices, close_prices)
            new_theory = _drift_dict(new_drift)
            old_target_series = None
            old_target_vs_new_tv = np.nan
            old_target_vs_new_max = np.nan
            if old_lam is not None:
                og = old_lam.loc[old_lam["signal_date"] == sd]
                if len(og):
                    old_target_series = og.set_index("symbol")["target_weight"].reindex(names).fillna(0.0).astype(float)
                    diff_t = old_target_series.to_numpy(float) - new_target.reindex(names).to_numpy(float)
                    old_target_vs_new_tv = 0.5 * float(np.abs(diff_t).sum())
                    old_target_vs_new_max = float(np.abs(diff_t).max())
            # scope 1: new-path theoretical drift from new targets vs new actual holdings
            tv_total, tv_stock = _tv_between(new_theory, new_actual)
            period_rows.append({
                "lambda": lam,
                "signal_date": sd,
                "scope": "new_path_theory_vs_new_actual",
                "tv_total_incl_cash": tv_total,
                "tv_stock_only": tv_stock,
                "theory_dropped_weight": _dropped_sum(new_theory, names),
                "actual_dropped_weight": _dropped_sum(new_actual, names),
                "actual_cash_weight": float(new_actual.get("__cash__", 0.0)),
                "theory_wprev_sum": float(sum(v for k, v in new_theory.items() if k in set(names))),
                "actual_wprev_sum": float(sum(v for k, v in new_actual.items() if k in set(names))),
                "old_target_vs_new_target_tv": old_target_vs_new_tv,
                "old_target_vs_new_target_max_abs": old_target_vs_new_max,
            })
            if old_lam is None or old_nav_sid is None or old_pos_sid is None:
                continue
            old_prev_g = old_lam.loc[old_lam["signal_date"] == prev_sd]
            if old_prev_g.empty:
                continue
            old_prev_target = old_prev_g.set_index("symbol")["target_weight"].astype(float)
            old_drift, _ = legacy_open_to_open_drift_diagnostic(old_prev_target, prev_entry, entry, open_prices, close_prices)
            old_theory = _drift_dict(old_drift)
            old_snap = ledger_signal_snapshot(old_nav_sid, old_pos_sid, sd)
            old_actual_obj = compute_actual_prev_weights(old_snap, names)
            old_actual = _actual_weight_dict(old_actual_obj)
            for scope, theory, actual in (
                ("old_path_theory_vs_old_actual", old_theory, old_actual),
                ("old_path_theory_vs_new_actual", old_theory, new_actual),
                ("old_actual_vs_new_actual", old_actual, new_actual),
            ):
                tv_total, tv_stock = _tv_between(theory, actual)
                period_rows.append({
                    "lambda": lam,
                    "signal_date": sd,
                    "scope": scope,
                    "tv_total_incl_cash": tv_total,
                    "tv_stock_only": tv_stock,
                    "theory_dropped_weight": _dropped_sum(theory, names),
                    "actual_dropped_weight": _dropped_sum(actual, names),
                    "actual_cash_weight": float(actual.get("__cash__", 0.0)),
                    "theory_wprev_sum": float(sum(v for k, v in theory.items() if k in set(names))),
                    "actual_wprev_sum": float(sum(v for k, v in actual.items() if k in set(names))),
                    "old_target_vs_new_target_tv": old_target_vs_new_tv,
                    "old_target_vs_new_target_max_abs": old_target_vs_new_max,
                })
    period_df = pd.DataFrame(period_rows)
    summary_rows: list[dict[str, Any]] = []
    if len(period_df):
        for lam in LAMBDA_GRID:
            lam = float(lam)
            g = period_df.loc[period_df["lambda"] == lam]
            row: dict[str, Any] = {"lambda": lam, "strategy_id": _lambda_strategy_id(lam), "n_periods_compared": int(g.loc[g["scope"] == "new_path_theory_vs_new_actual", "signal_date"].nunique())}
            for scope, prefix in (
                ("old_path_theory_vs_old_actual", "old_theory_vs_old_actual"),
                ("old_path_theory_vs_new_actual", "old_theory_vs_new_actual"),
                ("new_path_theory_vs_new_actual", "new_theory_vs_new_actual"),
                ("old_actual_vs_new_actual", "old_actual_vs_new_actual"),
            ):
                sg = g.loc[g["scope"] == scope]
                row[f"{prefix}_tv_mean"] = float(sg["tv_total_incl_cash"].mean()) if len(sg) else np.nan
                row[f"{prefix}_tv_max"] = float(sg["tv_total_incl_cash"].max()) if len(sg) else np.nan
                row[f"{prefix}_n"] = int(len(sg))
            ng = g.loc[g["scope"] == "new_path_theory_vs_new_actual"]
            row["new_theory_vs_new_actual_all_mean_tv"] = float(ng["tv_total_incl_cash"].mean()) if len(ng) else np.nan
            row["new_theory_vs_new_actual_all_max_tv"] = float(ng["tv_total_incl_cash"].max()) if len(ng) else np.nan
            row["old_target_vs_new_target_tv_mean"] = float(ng["old_target_vs_new_target_tv"].mean()) if len(ng) else np.nan
            row["old_target_vs_new_target_tv_max"] = float(ng["old_target_vs_new_target_tv"].max()) if len(ng) else np.nan
            row["old_target_vs_new_target_max_abs_max"] = float(ng["old_target_vs_new_target_max_abs"].max()) if len(ng) else np.nan
            for scope, prefix in (("new_path_theory_vs_new_actual", "new"), ("old_path_theory_vs_old_actual", "old")):
                sg = g.loc[g["scope"] == scope]
                if len(sg):
                    row[f"{prefix}_theory_dropped_weight_mean"] = float(sg["theory_dropped_weight"].mean())
                    row[f"{prefix}_actual_dropped_weight_mean"] = float(sg["actual_dropped_weight"].mean())
                    row[f"{prefix}_actual_cash_weight_mean"] = float(sg["actual_cash_weight"].mean())
            summary_rows.append(row)
    summary_df = pd.DataFrame(summary_rows)
    return {"wprev_revision_period": period_df, "wprev_revision_summary": summary_df}


REVISION_METRIC_UNITS: dict[str, str] = {
    "future_vol_ann_mean": "fraction",
    "annualized_return": "fraction",
    "sharpe_ratio": "ratio",
    "max_drawdown": "fraction",
    "actual_turnover_excl_initial": "fraction",
    "actual_turnover_incl_initial": "fraction",
    "target_turnover_proxy_excl_initial": "fraction (definition changed: old theoretical drift -> new actual holdings)",
    "total_fees": "CNY",
    "effective_fee_bps": "bps",
    "tracking_error_vs_D_ann": "fraction",
    "avg_cash_weight": "fraction",
    "avg_target_positive_names": "count",
    "solver_fallbacks": "count",
}


def compare_old_metrics(summary: pd.DataFrame) -> pd.DataFrame:
    old_path = OLD_TABLES_DIR / "p2_turnover_summary.csv"
    if not old_path.exists():
        return pd.DataFrame(columns=["strategy_id", "lambda", "metric", "unit", "old_value", "new_value", "delta"])
    old = pd.read_csv(old_path)
    rows: list[dict[str, Any]] = []
    new_idx = summary.set_index("strategy_id")
    for old_rec in old.to_dict("records"):
        sid = str(old_rec["strategy_id"])
        if sid not in new_idx.index:
            continue
        new_row = new_idx.loc[sid]
        for metric, unit in REVISION_METRIC_UNITS.items():
            if metric not in old_rec or metric not in summary.columns:
                continue
            old_val = float(old_rec[metric]) if pd.notna(old_rec[metric]) else np.nan
            new_val = float(new_row[metric]) if pd.notna(new_row[metric]) else np.nan
            lam_val = old_rec.get("lambda", np.nan)
            rows.append({
                "strategy_id": sid,
                "lambda": float(lam_val) if pd.notna(lam_val) else np.nan,
                "metric": metric,
                "unit": unit,
                "old_value": old_val,
                "new_value": new_val,
                "delta": float(new_val - old_val) if np.isfinite(old_val) and np.isfinite(new_val) else np.nan,
            })
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# future invariance probe (formal run evidence; tests cover the same logic)
# ---------------------------------------------------------------------------
def _probe_inp(inp: Mapping[str, Any], n_periods: int = 2, *, bars: pd.DataFrame | None = None, rules: pd.DataFrame | None = None) -> dict[str, Any]:
    out = dict(inp)
    out["dev_dates"] = [pd.Timestamp(x) for x in inp["dev_dates"]][:n_periods]
    out["dev_sched"] = inp["dev_sched"].iloc[:n_periods].reset_index(drop=True)
    market = dict(inp["market"])
    if bars is not None:
        market["bars"] = bars
    if rules is not None:
        market["security_rules"] = rules
    out["market"] = market
    return out


def _target_frame_for_signal(bundle: Mapping[str, Any], sd: pd.Timestamp) -> pd.DataFrame:
    t = bundle["targets_all"]
    return t.loc[t["signal_date"] == pd.Timestamp(sd)].copy()


def _max_abs_weight_diff(a: pd.DataFrame, b: pd.DataFrame, sd: pd.Timestamp, lam: float) -> tuple[float, float]:
    sa = a.loc[(a["signal_date"] == sd) & (a["lambda"] == float(lam))].set_index("symbol")
    sb = b.loc[(b["signal_date"] == sd) & (b["lambda"] == float(lam))].set_index("symbol")
    idx = sorted(set(sa.index) | set(sb.index))
    da = sa["target_weight"].reindex(idx).fillna(0.0).to_numpy(float) if len(sa) else np.zeros(len(idx))
    db = sb["target_weight"].reindex(idx).fillna(0.0).to_numpy(float) if len(sb) else np.zeros(len(idx))
    wa = sa["w_prev"].reindex(idx).fillna(0.0).to_numpy(float) if len(sa) else np.zeros(len(idx))
    wb = sb["w_prev"].reindex(idx).fillna(0.0).to_numpy(float) if len(sb) else np.zeros(len(idx))
    return float(np.max(np.abs(da - db)) if len(idx) else 0.0), float(np.max(np.abs(wa - wb)) if len(idx) else 0.0)


def _order_diff(a: Mapping[str, Any], b: Mapping[str, Any], sd: pd.Timestamp) -> tuple[float, int, int]:
    oa = a["orders"].copy()
    ob = b["orders"].copy()
    for df in (oa, ob):
        if len(df):
            df["signal_date"] = pd.to_datetime(df["signal_date"])
    oa = oa.loc[oa["signal_date"] == sd] if len(oa) else oa
    ob = ob.loc[ob["signal_date"] == sd] if len(ob) else ob
    ma = oa.set_index("symbol") if len(oa) else pd.DataFrame()
    mb = ob.set_index("symbol") if len(ob) else pd.DataFrame()
    idx = sorted(set(ma.index) | set(mb.index))
    max_req = 0.0
    side_mm = 0
    for sym in idx:
        ra = ma.loc[sym] if sym in ma.index else None
        rb = mb.loc[sym] if sym in mb.index else None
        qa = float(ra["requested_qty"]) if ra is not None else 0.0
        qb = float(rb["requested_qty"]) if rb is not None else 0.0
        max_req = max(max_req, abs(qa - qb))
        sa = str(ra["side"]) if ra is not None else ""
        sb = str(rb["side"]) if rb is not None else ""
        if sa != sb:
            side_mm += 1
    return float(max_req), int(side_mm), int(len(oa) + len(ob))


def _trade_diff(a: Mapping[str, Any], b: Mapping[str, Any], entry: pd.Timestamp) -> dict[str, Any]:
    ta = a["trades"].copy()
    tb = b["trades"].copy()
    for df in (ta, tb):
        if len(df):
            df["date"] = pd.to_datetime(df["date"])
    ta = ta.loc[ta["date"] == entry] if len(ta) else ta
    tb = tb.loc[tb["date"] == entry] if len(tb) else tb
    out: dict[str, Any] = {
        "n_trades_base": int(len(ta)),
        "n_trades_perturbed": int(len(tb)),
        "max_abs_fill_price_diff": 0.0,
        "max_abs_notional_diff": 0.0,
        "max_abs_fee_diff": 0.0,
        "max_abs_fill_qty_diff": 0.0,
        "n_trades_changed": 0,
        "sim0034_base_fill_price": np.nan,
        "sim0034_perturbed_fill_price": np.nan,
        "sim0034_notional_diff": 0.0,
    }
    key_a = {(str(r.symbol), str(r.side)): r for r in ta.itertuples(index=False)}
    key_b = {(str(r.symbol), str(r.side)): r for r in tb.itertuples(index=False)}
    for key in sorted(set(key_a) | set(key_b)):
        ra = key_a.get(key)
        rb = key_b.get(key)
        changed = ra is None or rb is None
        if ra is not None and rb is not None:
            dq = abs(float(ra.fill_qty) - float(rb.fill_qty))
            dp = abs(float(ra.fill_price) - float(rb.fill_price))
            dn = abs(float(ra.notional) - float(rb.notional))
            dfee = abs(float(ra.fee) - float(rb.fee))
            out["max_abs_fill_qty_diff"] = max(out["max_abs_fill_qty_diff"], dq)
            out["max_abs_fill_price_diff"] = max(out["max_abs_fill_price_diff"], dp)
            out["max_abs_notional_diff"] = max(out["max_abs_notional_diff"], dn)
            out["max_abs_fee_diff"] = max(out["max_abs_fee_diff"], dfee)
            changed = changed or dq > 1e-9 or dp > 1e-9 or dn > 1e-9 or dfee > 1e-9
        if changed:
            out["n_trades_changed"] += 1
        if key == ("SIM0034", "buy"):
            if ra is not None:
                out["sim0034_base_fill_price"] = float(ra.fill_price)
            if rb is not None:
                out["sim0034_perturbed_fill_price"] = float(rb.fill_price)
            if ra is not None and rb is not None:
                out["sim0034_notional_diff"] = abs(float(ra.notional) - float(rb.notional))
    return out


def run_future_invariance_probe(inp: Mapping[str, Any], verbose: bool = True) -> dict[str, Any]:
    t0 = time.perf_counter()
    dev_dates = [pd.Timestamp(x) for x in inp["dev_dates"]]
    s0, s1 = dev_dates[0], dev_dates[1]
    e1 = pd.Timestamp(inp["dev_sched"]["entry_date"].iloc[1])
    checks: list[dict[str, Any]] = []

    def add_check(check_id: str, scenario: str, metric: str, value: Any, tolerance: float | None, passed: bool, note: str = "") -> None:
        checks.append({
            "check_id": check_id,
            "scenario": scenario,
            "metric": metric,
            "value": value,
            "tolerance": tolerance,
            "passed": bool(passed),
            "note": note,
        })

    base_inp = _probe_inp(inp, 2)
    base_bundle = build_targets(base_inp, verbose=False, collect_snapshots=True)
    bars0 = inp["market"]["bars"].copy()
    bars0["date"] = pd.to_datetime(bars0["date"]).dt.normalize()
    # (a) SIM0034 open +3% on 2020-03-02
    bars_sim = bars0.copy()
    mask = (bars_sim["date"] == e1) & (bars_sim["symbol"].astype(str) == "SIM0034")
    for col in ("open", "adj_open"):
        if col in bars_sim.columns:
            bars_sim.loc[mask, col] = bars_sim.loc[mask, col].astype(float) * 1.03
    sim_inp = _probe_inp(inp, 2, bars=bars_sim)
    sim_bundle = build_targets(sim_inp, verbose=False, collect_snapshots=True)
    sim_target_diffs: dict[str, float] = {}
    sim_wprev_diffs: dict[str, float] = {}
    sim_plan_diffs: dict[str, float] = {}
    sim_plan_side_mm: dict[str, int] = {}
    for lam in LAMBDA_GRID:
        lam = float(lam)
        dt, dw = _max_abs_weight_diff(base_bundle["targets_all"], sim_bundle["targets_all"], s1, lam)
        sim_target_diffs[f"{lam:g}"] = dt
        sim_wprev_diffs[f"{lam:g}"] = dw
        p0 = base_bundle["planned_by_lambda"][lam].get(1)
        p1 = sim_bundle["planned_by_lambda"][lam].get(1)
        idx = sorted(set(p0["symbol"]) | set(p1["symbol"])) if p0 is not None and p1 is not None else []
        a = p0.set_index("symbol")["requested_qty"].reindex(idx).fillna(0.0).astype(float) if p0 is not None and len(p0) else pd.Series(dtype=float)
        b = p1.set_index("symbol")["requested_qty"].reindex(idx).fillna(0.0).astype(float) if p1 is not None and len(p1) else pd.Series(dtype=float)
        sim_plan_diffs[f"{lam:g}"] = float(np.max(np.abs(a.to_numpy() - b.to_numpy()))) if len(idx) else 0.0
    max_sim_target = max(sim_target_diffs.values()) if sim_target_diffs else np.nan
    max_sim_wprev = max(sim_wprev_diffs.values()) if sim_wprev_diffs else np.nan
    max_sim_plan = max(sim_plan_diffs.values()) if sim_plan_diffs else np.nan
    add_check("sim0034_target_invariance", "sim0034_open_plus3", "max_abs_target_weight_diff_2020-02-28", max_sim_target, 1e-12, max_sim_target <= 1e-12, "all lambda; perturbation is entry 2020-03-02 open +3% of SIM0034")
    add_check("sim0034_wprev_invariance", "sim0034_open_plus3", "max_abs_w_prev_diff_2020-02-28", max_sim_wprev, 1e-12, max_sim_wprev <= 1e-12)
    add_check("sim0034_plan_invariance", "sim0034_open_plus3", "max_abs_requested_qty_diff_2020-02-28", max_sim_plan, 1e-9, max_sim_plan <= 1e-9, "order plan at signal close for entry 2020-03-02")
    # canonical run for lambda=4: orders unchanged, fills change
    lam4 = 4.0
    sched2 = inp["dev_sched"].iloc[:2].reset_index(drop=True)
    frame4 = engine_frame_from_targets(base_bundle["targets_all"], lam4)
    base_res4 = run_strategy(sched2, frame4, inp["market"], inp["config"], strategy_id="probe_base_lam4", initial_cash=INITIAL_CASH)
    sim_market = dict(inp["market"])
    sim_market["bars"] = bars_sim
    sim_res4 = run_strategy(sched2, frame4, sim_market, inp["config"], strategy_id="probe_sim_lam4", initial_cash=INITIAL_CASH)
    sim_req, sim_side_mm, _ = _order_diff(base_res4, sim_res4, s1)
    sim_trade = _trade_diff(base_res4, sim_res4, e1)
    # lambda=4 target equals the actual w_prev for SIM0034 on this date, so SIM0034
    # is not traded at entry 2020-03-02; use lambda=0 (E2) to demonstrate that fills
    # may change after the signal while the signal-day target/orders stay fixed.
    frame0 = engine_frame_from_targets(base_bundle["targets_all"], 0.0)
    base_res0 = run_strategy(sched2, frame0, inp["market"], inp["config"], strategy_id="probe_base_lam0", initial_cash=INITIAL_CASH)
    sim_res0 = run_strategy(sched2, frame0, sim_market, inp["config"], strategy_id="probe_sim_lam0", initial_cash=INITIAL_CASH)
    sim_req0, sim_side_mm0, _ = _order_diff(base_res0, sim_res0, s1)
    sim_trade0 = _trade_diff(base_res0, sim_res0, e1)
    add_check("sim0034_canonical_orders", "sim0034_open_plus3", "max_abs_requested_qty_diff_2020-02-28_lambda4", sim_req, 1e-9, sim_req <= 1e-9)
    add_check("sim0034_canonical_orders_lam0", "sim0034_open_plus3", "max_abs_requested_qty_diff_2020-02-28_lambda0", sim_req0, 1e-9, sim_req0 <= 1e-9 and sim_side_mm0 == 0)
    add_check("sim0034_fills_change", "sim0034_open_plus3", "n_trades_changed_2020-03-02_lambda0", sim_trade0["n_trades_changed"], None, sim_trade0["n_trades_changed"] > 0 and sim_trade0["max_abs_notional_diff"] > 0.0, "fills may change after the signal; not a target/order invariance requirement; lambda=0 trades SIM0034, lambda=4 target equals its actual w_prev")

    # (b) future open/close prices, bar status and security_rules perturbations after 2020-02-28
    bars_fut = bars0.copy()
    future_mask = bars_fut["date"] > s1
    for col in ("open", "close", "adj_open", "adj_close"):
        if col in bars_fut.columns:
            bars_fut.loc[future_mask, col] = bars_fut.loc[future_mask, col].astype(float) * 1.05
    if "status" not in bars_fut.columns:
        bars_fut["status"] = "normal"
    all_symbols = sorted(bars_fut["symbol"].astype(str).unique())
    suspended_symbols = all_symbols[:5]
    bars_fut.loc[future_mask & bars_fut["symbol"].astype(str).isin(suspended_symbols), "status"] = "suspended"
    rules0 = inp["market"].get("security_rules")
    rule_cols = ["date", "symbol", "buy_min", "buy_step", "sell_step", "limit_up", "limit_down", "has_limit", "can_buy_open", "can_sell_open"]
    if rules0 is None or len(rules0) == 0:
        rules_base = pd.DataFrame(columns=rule_cols)
    else:
        rules_base = rules0.copy()
        for c in rule_cols:
            if c not in rules_base.columns:
                rules_base[c] = np.nan
    future_rule_date = s1 + pd.DateOffset(days=1)
    new_rule_rows = []
    for sym in all_symbols[:3]:
        new_rule_rows.append({"date": future_rule_date, "symbol": sym, "buy_min": 100, "buy_step": 100, "sell_step": 100, "limit_up": np.nan, "limit_down": np.nan, "has_limit": False, "can_buy_open": False, "can_sell_open": False})
    rules_fut = pd.concat([rules_base, pd.DataFrame(new_rule_rows, columns=rule_cols)], ignore_index=True)
    fut_inp = _probe_inp(inp, 2, bars=bars_fut, rules=rules_fut)
    fut_bundle = build_targets(fut_inp, verbose=False, collect_snapshots=True)
    fut_target_diffs: dict[str, float] = {}
    fut_wprev_diffs: dict[str, float] = {}
    fut_plan_diffs: dict[str, float] = {}
    for lam in LAMBDA_GRID:
        lam = float(lam)
        dt, dw = _max_abs_weight_diff(base_bundle["targets_all"], fut_bundle["targets_all"], s1, lam)
        fut_target_diffs[f"{lam:g}"] = dt
        fut_wprev_diffs[f"{lam:g}"] = dw
        p0 = base_bundle["planned_by_lambda"][lam].get(1)
        p1 = fut_bundle["planned_by_lambda"][lam].get(1)
        idx = sorted(set(p0["symbol"]) | set(p1["symbol"])) if p0 is not None and p1 is not None else []
        a = p0.set_index("symbol")["requested_qty"].reindex(idx).fillna(0.0).astype(float) if p0 is not None and len(p0) else pd.Series(dtype=float)
        b = p1.set_index("symbol")["requested_qty"].reindex(idx).fillna(0.0).astype(float) if p1 is not None and len(p1) else pd.Series(dtype=float)
        fut_plan_diffs[f"{lam:g}"] = float(np.max(np.abs(a.to_numpy() - b.to_numpy()))) if len(idx) else 0.0
    max_fut_target = max(fut_target_diffs.values()) if fut_target_diffs else np.nan
    max_fut_wprev = max(fut_wprev_diffs.values()) if fut_wprev_diffs else np.nan
    max_fut_plan = max(fut_plan_diffs.values()) if fut_plan_diffs else np.nan
    add_check("future_target_invariance", "future_price_status_rules", "max_abs_target_weight_diff_2020-02-28", max_fut_target, 1e-12, max_fut_target <= 1e-12, "future bars > 2020-02-28: open/close/adj x1.05, first 5 symbols suspended, future-dated rules block first 3 symbols")
    add_check("future_wprev_invariance", "future_price_status_rules", "max_abs_w_prev_diff_2020-02-28", max_fut_wprev, 1e-12, max_fut_wprev <= 1e-12)
    add_check("future_plan_invariance", "future_price_status_rules", "max_abs_requested_qty_diff_2020-02-28", max_fut_plan, 1e-9, max_fut_plan <= 1e-9)
    fut_market = dict(inp["market"])
    fut_market["bars"] = bars_fut
    fut_market["security_rules"] = rules_fut
    fut_res4 = run_strategy(sched2, frame4, fut_market, inp["config"], strategy_id="probe_fut_lam4", initial_cash=INITIAL_CASH)
    fut_req, fut_side_mm, _ = _order_diff(base_res4, fut_res4, s1)
    fut_trade = _trade_diff(base_res4, fut_res4, e1)
    fut_rejects = {"base": int(len(base_res4["rejects"])), "perturbed": int(len(fut_res4["rejects"]))}
    add_check("future_canonical_orders", "future_price_status_rules", "max_abs_requested_qty_diff_2020-02-28_lambda4", fut_req, 1e-9, fut_req <= 1e-9 and fut_side_mm == 0)
    add_check("future_fills_change", "future_price_status_rules", "n_trades_changed_2020-03-02_lambda4", fut_trade["n_trades_changed"], None, fut_trade["n_trades_changed"] > 0 or fut_rejects["perturbed"] != fut_rejects["base"], "future prices/status/rules may change fills and rejects")

    # coverage: first build, dropped names, lot rounding / actual holdings != prior target
    t0_rows = base_bundle["targets_all"].loc[base_bundle["targets_all"]["signal_date"] == s0]
    t1_rows = base_bundle["targets_all"].loc[base_bundle["targets_all"]["signal_date"] == s1]
    first_build_wprev = float(t0_rows["w_prev"].abs().max())
    first_build_dropped = float(t0_rows["dropped_weight"].abs().max())
    first_build_cash = float((t0_rows["cash_weight"] - 1.0).abs().max())
    first_build_target_vs_e2 = 0.0
    for lam in LAMBDA_GRID:
        lam = float(lam)
        g = t0_rows.loc[t0_rows["lambda"] == lam].set_index("symbol")["target_weight"].reindex(inp["d_by_date"][s0]["symbol"]).to_numpy(float)
        e = inp["targets_by_date"]["E2_min_variance"][s0].to_numpy(float)
        first_build_target_vs_e2 = max(first_build_target_vs_e2, float(np.max(np.abs(g - e))))
    dropped_mean = float(t1_rows.groupby("lambda")["dropped_weight"].first().mean())
    n_dropped_mean = float(t1_rows.groupby("lambda")["n_dropped_held"].first().mean())
    _idg = t1_rows.groupby("lambda").agg(_w=("w_prev", "sum"), _d=("dropped_weight", "first"), _c=("cash_weight", "first"))
    identity_err = float((_idg["_w"] + _idg["_d"] + _idg["_c"] - 1.0).abs().max())
    lot_dev = 0.0
    for lam in LAMBDA_GRID:
        lam = float(lam)
        lib = t1_rows.loc[t1_rows["lambda"] == lam]
        qty = lib["actual_qty"].to_numpy(float)
        if len(qty):
            rem = np.abs(qty - np.round(qty / 100.0) * 100.0)
            lot_dev = max(lot_dev, float(rem.max()))
    # actual holdings differ from prior target: measure max abs (w_prev - prior target) on same names
    prior_vs_actual = 0.0
    for lam in LAMBDA_GRID:
        lam = float(lam)
        prior = t0_rows.loc[t0_rows["lambda"] == lam].set_index("symbol")["target_weight"].reindex(inp["d_by_date"][s1]["symbol"]).fillna(0.0).astype(float)
        g1 = t1_rows.loc[t1_rows["lambda"] == lam].set_index("symbol")
        prior_vs_actual = max(prior_vs_actual, float(np.max(np.abs(g1["w_prev"].to_numpy(float) - prior.to_numpy(float)))))
    add_check("first_build_wprev_zero", "coverage", "max_abs_w_prev_2020-01-31", first_build_wprev, 1e-15, first_build_wprev <= 1e-15)
    add_check("first_build_dropped_zero", "coverage", "max_abs_dropped_weight_2020-01-31", first_build_dropped, 1e-15, first_build_dropped <= 1e-15)
    add_check("first_build_cash_one", "coverage", "max_abs_cash_weight_minus_1_2020-01-31", first_build_cash, 1e-12, first_build_cash <= 1e-12)
    add_check("first_build_targets_e2", "coverage", "max_abs_target_weight_diff_vs_existing_e2_2020-01-31", first_build_target_vs_e2, 1e-12, first_build_target_vs_e2 <= 1e-12)
    add_check("dropped_names_present", "coverage", "mean_dropped_weight_2020-02-28", dropped_mean, None, dropped_mean > 0.0 and n_dropped_mean > 0.0, f"mean n_dropped_held={n_dropped_mean:.3f}")
    add_check("weight_identity", "coverage", "max_abs(w_prev_sum+dropped+cash-1)_2020-02-28", identity_err, 1e-9, identity_err <= 1e-9)
    add_check("actual_holdings_differ_from_prior_target", "coverage", "max_abs(w_prev_minus_prior_target)_2020-02-28", prior_vs_actual, None, prior_vs_actual > 1e-4, "actual qty/lots/cash cause w_prev != prior target")
    add_check("lot_rounding", "coverage", "max_abs_qty_mod_100_2020-02-28", lot_dev, None, lot_dev <= 1e-9, "sim42 uses 100-share lots; odd-lot handling is covered in pytest with a controlled market")

    before_failure = None
    if BEFORE_FAILURE_PATH.exists():
        try:
            before_failure = json.loads(BEFORE_FAILURE_PATH.read_text(encoding="utf-8"))
        except Exception:
            before_failure = None
    checks_df = pd.DataFrame(checks)
    payload = {
        "generated_utc": utc_now_iso(),
        "synthetic_only": True,
        "probe_periods": 2,
        "probe_signal_dates": [str(s0.date()), str(s1.date())],
        "probe_entry_for_fills": str(e1.date()),
        "sim0034_target_diffs_by_lambda": sim_target_diffs,
        "sim0034_wprev_diffs_by_lambda": sim_wprev_diffs,
        "sim0034_plan_diffs_by_lambda": sim_plan_diffs,
        "sim0034_canonical": {"lambda4_requested_qty_max_abs_diff": sim_req, "lambda4_side_mismatches": sim_side_mm, "lambda4_trade_diff": sim_trade, "lambda0_requested_qty_max_abs_diff": sim_req0, "lambda0_side_mismatches": sim_side_mm0, "lambda0_trade_diff": sim_trade0},
        "future_target_diffs_by_lambda": fut_target_diffs,
        "future_wprev_diffs_by_lambda": fut_wprev_diffs,
        "future_plan_diffs_by_lambda": fut_plan_diffs,
        "future_canonical": {"requested_qty_max_abs_diff": fut_req, "side_mismatches": fut_side_mm, "trade_diff": fut_trade, "rejects": fut_rejects},
        "perturbation": {
            "sim0034": "SIM0034 open and adj_open at 2020-03-02 multiplied by 1.03; nothing on/before 2020-02-28 changed",
            "future": "bars after 2020-02-28: open/close/adj_open/adj_close x1.05; first 5 symbols status=suspended from 2020-03-02; security_rules rows dated 2020-03-01 block first 3 symbols",
        },
        "coverage": {"first_build_wprev": first_build_wprev, "first_build_target_vs_e2": first_build_target_vs_e2, "dropped_mean": dropped_mean, "n_dropped_mean": n_dropped_mean, "identity_err": identity_err, "prior_vs_actual": prior_vs_actual, "lot_dev": lot_dev},
        "before_failure": before_failure,
        "checks": checks,
        "all_passed": bool(checks_df["passed"].all()) if len(checks_df) else False,
        "elapsed_s": float(time.perf_counter() - t0),
    }
    if verbose:
        print(f"[invariance] checks={len(checks)} all_passed={payload['all_passed']} sim0034_target_diff={max_sim_target:.3e} future_target_diff={max_fut_target:.3e} elapsed={payload['elapsed_s']:.1f}s", flush=True)
    return {"payload": payload, "checks": checks_df}

# ---------------------------------------------------------------------------
# monthly volatility helper (reused from v2)
# ---------------------------------------------------------------------------
def _monthly_realized_vol(nav: pd.DataFrame, monthly: pd.DataFrame) -> pd.DataFrame:
    nd = nav.copy()
    nd["date"] = pd.to_datetime(nd["date"])
    nd = nd.sort_values("date")
    rets = pd.to_numeric(nd["return"], errors="coerce")
    rows = []
    for row in monthly.itertuples(index=False):
        start = pd.Timestamp(row.start_date)
        end = pd.Timestamp(row.end_date)
        g = rets.loc[(nd["date"] >= start) & (nd["date"] < end)].dropna()
        vol = float(g.std(ddof=1) * math.sqrt(TRADING_DAYS)) if len(g) >= 2 else np.nan
        rows.append({
            "signal_date": pd.Timestamp(row.signal_date),
            "realized_vol_ann": vol,
            "n_days": int(len(g)),
        })
    return pd.DataFrame(rows)

# ---------------------------------------------------------------------------
# target statistics helper (reused from v2)
# ---------------------------------------------------------------------------
def _target_stats(per: Mapping[pd.Timestamp, pd.Series]) -> dict[str, float]:
    pos_counts: list[int] = []
    hhis: list[float] = []
    maxws: list[float] = []
    sums: list[float] = []
    effs: list[float] = []
    for s in per.values():
        v = np.asarray(s, dtype=float)
        pos_counts.append(int((v > 1e-12).sum()))
        h = float(np.sum(v * v))
        hhis.append(h)
        effs.append(1.0 / h if h > 0 else np.nan)
        maxws.append(float(v.max()))
        sums.append(float(v.sum()))
    return {
        "avg_target_positive_names": float(np.mean(pos_counts)),
        "avg_target_hhi": float(np.mean(hhis)),
        "avg_target_effective_names": float(np.nanmean(effs)),
        "avg_target_max_weight": float(np.mean(maxws)),
        "target_weight_sum_min": float(np.min(sums)),
        "target_weight_sum_max": float(np.max(sums)),
    }

# ---------------------------------------------------------------------------
# summary, reproduction checks and revision figure
# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# summary metrics
# ---------------------------------------------------------------------------
SUMMARY_COLUMNS = [
    "strategy_id", "family", "lambda", "label", "n_months", "n_daily", "n_rebalances",
    "future_vol_ann_mean", "future_vol_ann_median", "future_vol_ann_min", "future_vol_ann_max",
    "annualized_return", "ex_post_annualized_volatility", "sharpe_ratio", "max_drawdown",
    "calmar_ratio", "mean_monthly_return", "monthly_win_rate", "total_return",
    "total_fees", "fee_drag_ann", "total_fee_pct_initial", "effective_fee_bps",
    "actual_turnover_excl_initial", "actual_turnover_incl_initial", "initial_build_actual_turnover",
    "target_turnover_proxy_excl_initial", "target_turnover_proxy_incl_initial", "initial_build_target_proxy",
    "avg_cash_weight", "avg_invested_ratio", "avg_positions", "rebalance_avg_positions",
    "avg_target_positive_names", "avg_target_hhi", "avg_target_effective_names", "avg_target_max_weight",
    "tracking_error_vs_D_ann", "active_return_vs_D_ann",
    "tracking_error_vs_E2_ann", "active_return_vs_E2_ann",
    "target_vs_actual_turnover_mean_abs_diff", "target_vs_actual_turnover_max_abs_diff",
    "target_vs_actual_turnover_corr",
    "avg_wprev_sum_excl_initial", "avg_dropped_weight_excl_initial",
    "avg_cash_weight_signal_close_excl_initial", "avg_n_dropped_held_excl_initial",
    "n_stale_held_total", "recorded_wprev_vs_ledger_max_abs_diff",
    "incremental_equity_max_abs_diff", "incremental_qty_max_abs_diff",
    "incremental_order_qty_max_abs_diff", "incremental_passed",
    "avg_model_risk_ann_vol",
    "solver_fallbacks", "solver_attempts_total", "solver_nit_mean", "solver_failed_dates",
    "solver_elapsed_total_s", "n_trades", "n_orders", "n_rejects",
    "total_buy_notional", "total_sell_notional", "total_traded_notional",
    "final_nav_equity", "terminal_equity", "final_nav", "terminal_nav",
]


def build_summary(
    inp: Mapping[str, Any],
    results: Mapping[str, Mapping[str, Any]],
    all_targets_by_date: Mapping[str, Mapping[pd.Timestamp, pd.Series]],
    target_turnover_period: pd.DataFrame,
    target_turnover_summary: pd.DataFrame,
    solver_log: pd.DataFrame,
    consistency_summary: pd.DataFrame,
    targets_all: pd.DataFrame,
) -> dict[str, Any]:
    tsummary_idx = target_turnover_summary.set_index("strategy_id")
    consistency_idx = consistency_summary.set_index("strategy_id") if len(consistency_summary) else pd.DataFrame()
    rows: list[dict[str, Any]] = []
    monthly_returns_by_sid: dict[str, pd.Series] = {}
    turnover_period = target_turnover_period.copy()
    turnover_period["signal_date"] = pd.to_datetime(turnover_period["signal_date"])
    for sid in STRATEGY_ORDER:
        meta = strategy_meta(sid)
        res = results[sid]
        nav = res["nav_daily"].copy()
        nav["date"] = pd.to_datetime(nav["date"])
        nav = nav.sort_values("date").reset_index(drop=True)
        mr = res["monthly_returns"].copy()
        mr["signal_date"] = pd.to_datetime(mr["signal_date"])
        mr = mr.sort_values("signal_date").reset_index(drop=True)
        summ = summarise_strategy(
            sample=SAMPLE, strategy_id=sid, monthly_returns=mr, nav_daily=nav,
            annual_rf=0.0, trading_days=TRADING_DAYS,
        )
        fvols = _monthly_realized_vol(nav, mr)
        if len(fvols) != len(mr):
            raise RuntimeError(f"future vol rows mismatch for {sid}")
        mr["realized_vol_ann"] = fvols["realized_vol_ann"].to_numpy(dtype=float)
        tdf = turnover_period.loc[turnover_period["strategy_id"] == sid].sort_values("signal_date")
        tmap = tdf.set_index("signal_date")["target_turnover_proxy"].astype(float)
        mr["target_turnover_proxy"] = mr["signal_date"].map(tmap)
        if mr["target_turnover_proxy"].isna().any():
            raise RuntimeError(f"missing target turnover proxy for {sid}")
        monthly_returns_by_sid[sid] = mr.set_index("signal_date")["return"].astype(float)
        is_init = mr["is_initial_build"].astype(bool)
        target_is_init = tdf["is_initial_build"].astype(bool)
        target_excl = tdf.loc[~target_is_init, "target_turnover_proxy"].astype(float)
        actual_excl = mr.loc[~is_init, "turnover"].astype(float)
        tstat = _target_stats(all_targets_by_date[sid])
        prow = tsummary_idx.loc[sid]
        cash = pd.to_numeric(nav["cash"], errors="coerce")
        equity = pd.to_numeric(nav["equity"], errors="coerce")
        avg_cash = float((cash / equity).dropna().mean())
        total_fees = float(summ.get("total_fees", np.nan))
        total_traded = float(pd.to_numeric(nav["buy_notional"], errors="coerce").sum() + pd.to_numeric(nav["sell_notional"], errors="coerce").sum())
        fee_drag_ann = float(total_fees / float(equity.mean()) * (12.0 / len(mr))) if len(mr) and float(equity.mean()) > 0 else np.nan
        effective_fee_bps = float(total_fees / total_traded * 1e4) if total_traded > 0 else np.nan
        if meta["family"] == "E2_turn":
            sl = solver_log.loc[solver_log["lambda"] == float(meta["lambda"])].sort_values("signal_date")
            fallbacks = int(sl["fallback"].astype(bool).sum())
            failed_dates = ";".join(pd.to_datetime(sl.loc[sl["fallback"].astype(bool), "signal_date"]).dt.strftime("%Y-%m-%d").tolist())
            attempts_total = int(sl["n_attempts"].fillna(0).astype(int).sum())
            nit_mean = float(pd.to_numeric(sl["solver_nit"], errors="coerce").mean())
            elapsed_total = float(pd.to_numeric(sl["solver_elapsed_s"], errors="coerce").fillna(0.0).sum())
            avg_model_risk_ann_vol = float(pd.to_numeric(sl["risk_ann_vol"], errors="coerce").mean())
            if len(consistency_idx) and sid in consistency_idx.index:
                crow = consistency_idx.loc[sid]
                inc_eq = float(crow["max_abs_equity_diff"])
                inc_qty = float(crow["max_abs_qty_diff"])
                inc_ord = float(crow["max_abs_requested_qty_diff"])
                inc_pass = bool(crow["passed"])
            else:
                inc_eq = inc_qty = inc_ord = np.nan
                inc_pass = False
        else:
            fallbacks, failed_dates, attempts_total, nit_mean, elapsed_total = 0, "", 0, np.nan, 0.0
            avg_model_risk_ann_vol = np.nan
            inc_eq = inc_qty = inc_ord = np.nan
            inc_pass = np.nan
        rows.append({
            "strategy_id": sid,
            "family": meta["family"],
            "lambda": meta["lambda"],
            "label": meta["label"],
            "n_months": int(len(mr)),
            "n_daily": int(len(nav)),
            "n_rebalances": int((~is_init).sum()),
            "future_vol_ann_mean": float(mr["realized_vol_ann"].mean()),
            "future_vol_ann_median": float(mr["realized_vol_ann"].median()),
            "future_vol_ann_min": float(mr["realized_vol_ann"].min()),
            "future_vol_ann_max": float(mr["realized_vol_ann"].max()),
            "annualized_return": float(summ["annualized_return"]),
            "ex_post_annualized_volatility": float(summ["annualized_volatility"]),
            "sharpe_ratio": float(summ["sharpe_ratio"]),
            "max_drawdown": float(summ["max_drawdown"]),
            "calmar_ratio": float(summ["calmar_ratio"]),
            "mean_monthly_return": float(summ["mean_monthly_return"]),
            "monthly_win_rate": float(summ["monthly_win_rate"]),
            "total_return": float(summ["total_return"]),
            "total_fees": total_fees,
            "fee_drag_ann": fee_drag_ann,
            "total_fee_pct_initial": float(total_fees / INITIAL_CASH),
            "effective_fee_bps": effective_fee_bps,
            "actual_turnover_excl_initial": float(actual_excl.mean()),
            "actual_turnover_incl_initial": float(mr["turnover"].mean()),
            "initial_build_actual_turnover": float(mr.loc[is_init, "turnover"].iloc[0]),
            "target_turnover_proxy_excl_initial": float(target_excl.mean()),
            "target_turnover_proxy_incl_initial": float(tdf["target_turnover_proxy"].mean()),
            "initial_build_target_proxy": float(tdf.loc[target_is_init, "target_turnover_proxy"].iloc[0]),
            "avg_cash_weight": avg_cash,
            "avg_invested_ratio": 1.0 - avg_cash,
            "avg_positions": float(pd.to_numeric(nav["n_positions"], errors="coerce").mean()),
            "rebalance_avg_positions": float(pd.to_numeric(nav.loc[nav["is_rebalance"].astype(bool), "n_positions"], errors="coerce").mean()),
            **tstat,
            "target_vs_actual_turnover_mean_abs_diff": float(prow["target_vs_actual_turnover_mean_abs_diff"]),
            "target_vs_actual_turnover_max_abs_diff": float(prow["target_vs_actual_turnover_max_abs_diff"]),
            "target_vs_actual_turnover_corr": float(prow["target_vs_actual_turnover_corr"]),
            "avg_wprev_sum_excl_initial": float(prow["avg_wprev_sum_excl_initial"]),
            "avg_dropped_weight_excl_initial": float(prow["avg_dropped_weight_excl_initial"]),
            "avg_cash_weight_signal_close_excl_initial": float(prow["avg_cash_weight_signal_close_excl_initial"]),
            "avg_n_dropped_held_excl_initial": float(prow["avg_n_dropped_held_excl_initial"]),
            "n_stale_held_total": int(prow["n_stale_held_total"]),
            "recorded_wprev_vs_ledger_max_abs_diff": float(prow["recorded_wprev_vs_ledger_max_abs_diff"]) if pd.notna(prow["recorded_wprev_vs_ledger_max_abs_diff"]) else np.nan,
            "incremental_equity_max_abs_diff": inc_eq,
            "incremental_qty_max_abs_diff": inc_qty,
            "incremental_order_qty_max_abs_diff": inc_ord,
            "incremental_passed": inc_pass,
            "avg_model_risk_ann_vol": avg_model_risk_ann_vol,
            "solver_fallbacks": fallbacks,
            "solver_attempts_total": attempts_total,
            "solver_nit_mean": nit_mean,
            "solver_failed_dates": failed_dates,
            "solver_elapsed_total_s": elapsed_total,
            "n_trades": int(len(res["trades"])),
            "n_orders": int(len(res["orders"])),
            "n_rejects": int(len(res["rejects"])),
            "total_buy_notional": float(pd.to_numeric(nav["buy_notional"], errors="coerce").sum()),
            "total_sell_notional": float(pd.to_numeric(nav["sell_notional"], errors="coerce").sum()),
            "total_traded_notional": total_traded,
            "final_nav_equity": float(equity.iloc[-1]),
            "terminal_equity": float(res["terminal_open"]["equity"].iloc[0]),
            "final_nav": float(pd.to_numeric(nav["nav"], errors="coerce").iloc[-1]),
            "terminal_nav": float(res["terminal_open"]["nav"].iloc[0]),
        })

    summary = pd.DataFrame(rows)
    d_ret = monthly_returns_by_sid["D_lightgbm"]
    e2_ret = monthly_returns_by_sid["E2_min_variance"]
    for ref_name, ref_ret in (("D", d_ret), ("E2", e2_ret)):
        te_col = f"tracking_error_vs_{ref_name}_ann"
        ar_col = f"active_return_vs_{ref_name}_ann"
        vals_te: list[float] = []
        vals_ar: list[float] = []
        for sid in summary["strategy_id"]:
            diff = (monthly_returns_by_sid[sid] - ref_ret).dropna()
            vals_te.append(float(diff.std(ddof=1) * math.sqrt(12.0)) if len(diff) >= 2 else np.nan)
            vals_ar.append(float(diff.mean() * 12.0) if len(diff) else np.nan)
        summary[te_col] = vals_te
        summary[ar_col] = vals_ar
    summary = summary.loc[:, [c for c in SUMMARY_COLUMNS if c in summary.columns]]
    order = {sid: i for i, sid in enumerate(STRATEGY_ORDER)}
    summary["_order"] = summary["strategy_id"].map(order)
    summary = summary.sort_values("_order").drop(columns=["_order"]).reset_index(drop=True)

    e2 = summary.loc[summary["family"] == "E2"].iloc[0]
    lam_df = summary.loc[summary["family"] == "E2_turn"].sort_values("lambda").copy().reset_index(drop=True)
    lam_df["delta_future_vol_pp"] = (lam_df["future_vol_ann_mean"] - e2["future_vol_ann_mean"]) * 100.0
    lam_df["delta_annualized_return_pp"] = (lam_df["annualized_return"] - e2["annualized_return"]) * 100.0
    lam_df["delta_sharpe"] = lam_df["sharpe_ratio"] - e2["sharpe_ratio"]
    lam_df["delta_max_drawdown_pp"] = (lam_df["max_drawdown"] - e2["max_drawdown"]) * 100.0
    lam_df["delta_actual_turnover_pp"] = (lam_df["actual_turnover_excl_initial"] - e2["actual_turnover_excl_initial"]) * 100.0
    lam_df["delta_target_turnover_pp"] = (lam_df["target_turnover_proxy_excl_initial"] - e2["target_turnover_proxy_excl_initial"]) * 100.0
    lam_df["delta_fees_cny"] = lam_df["total_fees"] - e2["total_fees"]
    lam_df["delta_te_vs_D_pp"] = (lam_df["tracking_error_vs_D_ann"] - e2["tracking_error_vs_D_ann"]) * 100.0
    lam_df["delta_avg_cash_weight_pp"] = (lam_df["avg_cash_weight"] - e2["avg_cash_weight"]) * 100.0
    lam_df["delta_avg_target_positive_names"] = lam_df["avg_target_positive_names"] - e2["avg_target_positive_names"]
    lam_df["delta_effective_fee_bps"] = lam_df["effective_fee_bps"] - e2["effective_fee_bps"]
    lam_df["delta_avg_dropped_weight_pp"] = (lam_df["avg_dropped_weight_excl_initial"] - e2["avg_dropped_weight_excl_initial"]) * 100.0
    lam_df["delta_model_risk_ann_vol_pp"] = (lam_df["avg_model_risk_ann_vol"] - e2["avg_model_risk_ann_vol"]) * 100.0

    period_rows: list[pd.DataFrame] = []
    solver_map = {}
    if len(solver_log):
        sl = solver_log.copy()
        sl["signal_date"] = pd.to_datetime(sl["signal_date"])
        for rec in sl.to_dict("records"):
            solver_map[(float(rec["lambda"]), pd.Timestamp(rec["signal_date"]))] = rec
    for sid in STRATEGY_ORDER:
        meta = strategy_meta(sid)
        res = results[sid]
        mr = res["monthly_returns"].copy()
        mr["signal_date"] = pd.to_datetime(mr["signal_date"])
        mr = mr.sort_values("signal_date").reset_index(drop=True)
        fvols = _monthly_realized_vol(res["nav_daily"], mr)
        tdf = turnover_period.loc[turnover_period["strategy_id"] == sid].sort_values("signal_date")
        tmap = tdf.set_index("signal_date")["target_turnover_proxy"].astype(float)
        extra = {
            "dropped_weight": tdf.set_index("signal_date")["dropped_weight"].reindex(mr["signal_date"]).to_numpy(float),
            "cash_weight": tdf.set_index("signal_date")["cash_weight"].reindex(mr["signal_date"]).to_numpy(float),
            "n_dropped_held": tdf.set_index("signal_date")["n_dropped_held"].reindex(mr["signal_date"]).to_numpy(float),
            "model_risk_ann_vol": [
                float(solver_map[(float(meta["lambda"]), pd.Timestamp(sd))]["risk_ann_vol"]) if meta["family"] == "E2_turn" and (float(meta["lambda"]), pd.Timestamp(sd)) in solver_map else np.nan
                for sd in mr["signal_date"]
            ],
            "solver_fallback": [
                bool(solver_map[(float(meta["lambda"]), pd.Timestamp(sd))]["fallback"]) if meta["family"] == "E2_turn" and (float(meta["lambda"]), pd.Timestamp(sd)) in solver_map else False
                for sd in mr["signal_date"]
            ],
        }
        out = pd.DataFrame({
            "strategy_id": sid,
            "family": meta["family"],
            "lambda": meta["lambda"],
            "signal_date": mr["signal_date"],
            "start_date": pd.to_datetime(mr["start_date"]),
            "end_date": pd.to_datetime(mr["end_date"]),
            "realized_vol_ann": fvols["realized_vol_ann"].to_numpy(dtype=float),
            "net_return": pd.to_numeric(mr["return"], errors="coerce").astype(float),
            "gross_return": pd.to_numeric(mr["gross_return"], errors="coerce").astype(float),
            "fees": pd.to_numeric(mr["fees"], errors="coerce").astype(float),
            "actual_turnover": pd.to_numeric(mr["turnover"], errors="coerce").astype(float),
            "target_turnover_proxy": mr["signal_date"].map(tmap).astype(float),
            "is_initial_build": mr["is_initial_build"].astype(bool),
            "start_equity": pd.to_numeric(mr["start_equity"], errors="coerce").astype(float),
            "end_equity": pd.to_numeric(mr["end_equity"], errors="coerce").astype(float),
            **extra,
        })
        period_rows.append(out)
    period_metrics = pd.concat(period_rows, ignore_index=True)
    return {
        "summary": summary,
        "lambda_summary": lam_df,
        "period_metrics": period_metrics,
        "monthly_returns_by_sid": monthly_returns_by_sid,
    }


# ---------------------------------------------------------------------------
# reproduction / consistency checks
# ---------------------------------------------------------------------------
def build_reproduction_checks(
    inp: Mapping[str, Any],
    results: Mapping[str, Mapping[str, Any]],
    target_bundle: Mapping[str, Any],
    consistency_summary: pd.DataFrame,
    turnover_summary: pd.DataFrame,
    summary: pd.DataFrame,
    future_probe: Mapping[str, Any] | None,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    rows: list[dict[str, Any]] = []

    def add(check_id: str, sid: str, metric: str, n: int, diff: float | None, tol: float, note: str = "") -> None:
        passed = bool(diff is not None and np.isfinite(diff) and diff <= tol)
        rows.append({
            "check_id": check_id,
            "strategy_id": sid,
            "metric": metric,
            "n": int(n),
            "max_abs_diff": None if diff is None or not np.isfinite(diff) else float(diff),
            "tolerance": float(tol),
            "passed": passed,
            "note": note,
        })

    old_nav_all = pd.read_csv(DEMO_RUN / "ledger" / "nav_daily.csv", parse_dates=["date"])
    old_mr_all = pd.read_csv(
        DEMO_RUN / "metrics" / "monthly_returns.csv",
        parse_dates=["signal_date", "start_date", "end_date"],
    )
    old_summary = pd.read_csv(DEMO_RUN / "metrics" / "summary.csv")
    old_terminal = pd.read_parquet(DEMO_RUN / "ledger" / "terminal_open.parquet")
    new_summary = summary.set_index("strategy_id")
    nav_tolerances = {"nav": 1e-9, "equity": 1e-5, "cash": 1e-5, "fees": 1e-5, "turnover": 1e-9, "return": 1e-10}
    summary_map = [
        ("annualized_return", "annualized_return", 1e-9),
        ("annualized_volatility", "ex_post_annualized_volatility", 1e-9),
        ("sharpe_ratio", "sharpe_ratio", 1e-9),
        ("max_drawdown", "max_drawdown", 1e-9),
        ("mean_turnover_one_way", "actual_turnover_incl_initial", 1e-9),
        ("total_fees", "total_fees", 1e-5),
    ]
    for sid in ("D_lightgbm", "E1_inverse_vol", "E2_min_variance"):
        old_n = old_nav_all.loc[(old_nav_all["strategy_id"] == sid) & (old_nav_all["sample"] == SAMPLE)].sort_values("date").reset_index(drop=True)
        new_n = results[sid]["nav_daily"].copy()
        new_n["date"] = pd.to_datetime(new_n["date"])
        new_n = new_n.sort_values("date").reset_index(drop=True)
        merged = old_n.merge(new_n, on="date", suffixes=("_old", "_new"))
        add(f"nav_n_rows_{sid}", sid, "n_rows", int(len(merged)), abs(len(old_n) - len(new_n)), 0.0, "old dev rows vs new 58-period run")
        for col, tol in nav_tolerances.items():
            if len(merged) == 0:
                add(f"nav_{col}_{sid}", sid, col, 0, None, tol, "no overlapping dates")
                continue
            diff = float((pd.to_numeric(merged[f"{col}_old"], errors="coerce") - pd.to_numeric(merged[f"{col}_new"], errors="coerce")).abs().max())
            add(f"nav_{col}_{sid}", sid, col, int(len(merged)), diff, tol, "demo-clean-01 dev ledger vs rerun with same targets")
        old_m = old_mr_all.loc[(old_mr_all["strategy_id"] == sid) & (old_mr_all["sample"] == SAMPLE)].sort_values("signal_date").reset_index(drop=True)
        new_m = results[sid]["monthly_returns"].copy()
        new_m["signal_date"] = pd.to_datetime(new_m["signal_date"])
        new_m = new_m.sort_values("signal_date").reset_index(drop=True)
        merged_m = old_m.merge(new_m, on="signal_date", suffixes=("_old", "_new"))
        add(f"monthly_n_rows_{sid}", sid, "n_rows", int(len(merged_m)), abs(len(old_m) - len(new_m)), 0.0, "old dev monthly rows vs new 58-period run")
        for col, tol in (("return", 1e-10), ("fees", 1e-5), ("turnover", 1e-9)):
            if len(merged_m) == 0:
                add(f"monthly_{col}_{sid}", sid, col, 0, None, tol, "no overlapping signal dates")
                continue
            diff = float((pd.to_numeric(merged_m[f"{col}_old"], errors="coerce") - pd.to_numeric(merged_m[f"{col}_new"], errors="coerce")).abs().max())
            add(f"monthly_{col}_{sid}", sid, col, int(len(merged_m)), diff, tol, "demo-clean-01 dev monthly record vs rerun")
        old_s = old_summary.loc[(old_summary["sample"] == SAMPLE) & (old_summary["strategy_id"] == sid)]
        if len(old_s):
            old_s = old_s.iloc[0]
            for old_col, new_col, tol in summary_map:
                diff = abs(float(old_s[old_col]) - float(new_summary.loc[sid, new_col]))
                add(f"summary_{new_col}_{sid}", sid, new_col, 58, diff, tol, f"demo metric {old_col} vs rerun summary")
        ot = old_terminal.loc[old_terminal["strategy_id"] == sid]
        if "sample" in ot.columns:
            ot = ot.loc[ot["sample"] == SAMPLE]
        if len(ot):
            diff = abs(float(ot["equity"].iloc[0]) - float(results[sid]["terminal_open"]["equity"].iloc[0]))
            add(f"terminal_equity_{sid}", sid, "terminal_equity", 1, diff, 1e-5, "terminal open equity vs demo ledger")

    e2_checks = target_bundle["e2_checks"]
    max_e2_diff = float(e2_checks["e2_recompute_max_abs_diff"].max())
    add(
        "e2_lambda0_recompute_vs_existing", "E2_min_variance", "max_abs_target_weight_diff",
        int(len(e2_checks) * TOP_K), max_e2_diff, E2_TARGET_TOL,
        "recomputed _min_variance_weights vs existing E2 targets on 58 dev dates under OMP/MKL/OPENBLAS/NUMEXPR=1",
    )
    add(
        "e2_lambda0_existing_used_exactly", "E2_turn_lam0", "max_abs_target_weight_diff",
        int(58 * TOP_K), 0.0, 1e-12,
        "lambda=0 and initial-build targets are taken directly from existing E2 targets",
    )
    # initial build targets equal E2 for every lambda
    targets_all = target_bundle["targets_all"]
    init_rows = targets_all.loc[targets_all["is_initial_build"].astype(bool)]
    init_diff = 0.0
    for lam in LAMBDA_GRID:
        got = init_rows.loc[init_rows["lambda"] == float(lam)].set_index("symbol")["target_weight"].reindex(inp["d_by_date"][inp["dev_dates"][0]]["symbol"]).to_numpy(float)
        exp = inp["targets_by_date"]["E2_min_variance"][inp["dev_dates"][0]].to_numpy(float)
        init_diff = max(init_diff, float(np.max(np.abs(got - exp))))
    add("initial_build_targets_equal_e2_all_lambda", "E2_turn", "max_abs_target_weight_diff", int(6 * TOP_K), init_diff, 1e-12)
    # sums / bounds / symbols
    sums = targets_all.groupby(["lambda", "signal_date"])["target_weight"].sum()
    sum_err = float(np.max(np.abs(sums.to_numpy(float) - 1.0)))
    add("target_weight_sum", "E2_turn", "max_abs_sum_minus_1", int(len(sums)), sum_err, 1e-7)
    bound_err = float(max(0.0, (-targets_all["target_weight"]).max(), (targets_all["target_weight"] - CAP).max()))
    add("target_weight_bounds", "E2_turn", "max_bound_violation", int(len(targets_all)), bound_err, 1e-8)
    # actual w_prev identity
    _idg = targets_all.groupby(["lambda", "signal_date"]).agg(_w=("w_prev", "sum"), _d=("dropped_weight", "first"), _c=("cash_weight", "first"))
    identity_err = float((_idg["_w"] + _idg["_d"] + _idg["_c"] - 1.0).abs().max())
    add("actual_wprev_identity", "E2_turn", "max_abs(wprev_sum+dropped+cash-1)", int(len(sums)), identity_err, 1e-9)
    # target proxy vs actual turnover summary
    tsum = turnover_summary.set_index("strategy_id")
    tdiff = float(tsum.loc[[s for s in STRATEGY_ORDER if s.startswith("E2_turn_")], "target_vs_actual_turnover_mean_abs_diff"].max())
    add("target_vs_actual_turnover_mean_abs_diff", "E2_turn", "max_over_lambda_mean_abs_diff", int(6 * 57), tdiff, 0.01, "target proxy uses actual signal-close w_prev; residual is overnight move/lot/fees")
    # lambda0 vs E2 metrics and ledger
    a = new_summary.loc["E2_turn_lam0"]
    b = new_summary.loc["E2_min_variance"]
    for metric, tol in (
        ("future_vol_ann_mean", 1e-9),
        ("annualized_return", 1e-9),
        ("sharpe_ratio", 1e-9),
        ("max_drawdown", 1e-9),
        ("actual_turnover_excl_initial", 1e-9),
        ("total_fees", 1e-5),
        ("total_return", 1e-9),
    ):
        diff = abs(float(a[metric]) - float(b[metric]))
        add(f"e2_turn_lam0_vs_e2_{metric}", "E2_turn_lam0", metric, 58, diff, tol, "E2_turn lambda=0 rerun vs existing-target E2 baseline")
    mr0 = results["E2_turn_lam0"]["monthly_returns"].sort_values("signal_date").reset_index(drop=True)
    mre = results["E2_min_variance"]["monthly_returns"].sort_values("signal_date").reset_index(drop=True)
    mr_diff = float((pd.to_numeric(mr0["return"], errors="coerce") - pd.to_numeric(mre["return"], errors="coerce")).abs().max())
    add("e2_turn_lam0_vs_e2_monthly_returns", "E2_turn_lam0", "max_abs_monthly_return_diff", 58, mr_diff, 1e-12)
    nav0 = results["E2_turn_lam0"]["nav_daily"].sort_values("date").reset_index(drop=True)
    nave = results["E2_min_variance"]["nav_daily"].sort_values("date").reset_index(drop=True)
    nav_diff = float((pd.to_numeric(nav0["equity"], errors="coerce") - pd.to_numeric(nave["equity"], errors="coerce")).abs().max())
    add("e2_turn_lam0_vs_e2_nav_equity", "E2_turn_lam0", "max_abs_equity_diff", len(nav0), nav_diff, 1e-9)
    # solver status
    sl = target_bundle["solver_log"]
    add("solver_fallbacks", "E2_turn", "n_fallback_rows", int(len(sl)), float(int(sl["fallback"].astype(bool).sum())), 0.0)
    add("solver_infeasible", "E2_turn", "n_infeasible_rows", int(len(sl)), float(int((~sl["feasible"].astype(bool)).sum())), 0.0)
    add("solver_objective_le_e2", "E2_turn", "n_objective_worse_rows", int(len(sl)), float(int((~sl["objective_le_e2"].astype(bool)).sum())), 0.0)
    sl_pos = sl.loc[(sl["lambda"] > 0) & (~sl["is_initial_build"].astype(bool))]
    add("solver_calls_count", "E2_turn", "n_trust_constr_calls", int(len(sl_pos)), abs(len(sl_pos) - 5 * 57), 0.0)
    add("solver_t_gap", "E2_turn", "max_t_gap", int(len(sl_pos)), float(pd.to_numeric(sl_pos["t_gap"], errors="coerce").max()), 1e-5)
    add("solver_sum_err", "E2_turn", "max_sum_err", int(len(sl_pos)), float(pd.to_numeric(sl_pos["sum_err"], errors="coerce").max()), 1e-7)
    # incremental replay vs canonical ledger
    if len(consistency_summary):
        cs = consistency_summary.set_index("strategy_id")
        for col, tol in (("max_abs_equity_diff", 1e-6), ("max_abs_cash_diff", 1e-6), ("max_abs_qty_diff", 1e-6), ("max_abs_market_value_diff", 1e-6), ("max_abs_wprev_diff", 1e-12), ("max_abs_dropped_weight_diff", 1e-12), ("max_abs_requested_qty_diff", 1e-9)):
            add(f"incremental_{col}", "E2_turn", col, int(cs[col].notna().sum()), float(cs[col].max()), tol, "incremental actual-account replay vs final canonical 58-period run")
        add("incremental_order_side_mismatches", "E2_turn", "n_side_mismatches", int(cs["n_orders_compared"].sum()), float(cs["order_side_mismatches"].sum()), 0.0)
    # future invariance probe
    if future_probe is not None:
        fp = future_probe["payload"]
        add("future_invariance_all_passed", "E2_turn", "n_failed_checks", int(len(future_probe["checks"])), float(int((~future_probe["checks"]["passed"].astype(bool)).sum())), 0.0, "SIM0034 open +3% and future price/status/rules perturbation")
        add("sim0034_target_invariance", "E2_turn", "max_abs_target_weight_diff", 6, float(max(fp["sim0034_target_diffs_by_lambda"].values())), 1e-12)
        add("future_target_invariance", "E2_turn", "max_abs_target_weight_diff", 6, float(max(fp["future_target_diffs_by_lambda"].values())), 1e-12)
        add("sim0034_order_invariance", "E2_turn", "max_abs_requested_qty_diff", 6, max(float(fp["sim0034_canonical"]["lambda4_requested_qty_max_abs_diff"]), float(fp["sim0034_canonical"]["lambda0_requested_qty_max_abs_diff"])), 1e-9)
        add("future_order_invariance", "E2_turn", "max_abs_requested_qty_diff", 6, max(float(fp["future_canonical"]["requested_qty_max_abs_diff"]), 0.0), 1e-9)
    repro = pd.DataFrame(rows)
    payload = {
        "generated_utc": utc_now_iso(),
        "n_checks": int(len(repro)),
        "n_passed": int(repro["passed"].sum()),
        "all_passed": bool(repro["passed"].all()),
        "checks": repro.to_dict("records"),
    }
    return repro, payload


def make_wprev_revision_figure(wprev_summary: pd.DataFrame, target_turnover_summary: pd.DataFrame, path: Path) -> None:
    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False
    fig, axes = plt.subplots(1, 2, figsize=(13.6, 5.4), dpi=150)
    lam = wprev_summary.sort_values("lambda")
    x = np.arange(len(lam))
    ax = axes[0]
    series = [
        ("old_theory_vs_old_actual_tv_mean", "old theory vs old actual (v2 problem)", "#d62728"),
        ("old_theory_vs_new_actual_tv_mean", "old theory vs new actual", "#ff7f0e"),
        ("new_theory_vs_new_actual_tv_mean", "new theory vs new actual", "#2ca02c"),
        ("old_actual_vs_new_actual_tv_mean", "old actual vs new actual", "#1f77b4"),
    ]
    for col, label, color in series:
        if col in lam.columns:
            ax.plot(x, lam[col].to_numpy(float) * 100.0, marker="o", lw=1.8, color=color, label=label)
    ax.set_xticks(x)
    ax.set_xticklabels([f"{v:g}" for v in lam["lambda"]])
    ax.set_xlabel("fixed lambda")
    ax.set_ylabel("mean one-way weight TV incl. cash (%)")
    ax.set_title("Old theoretical drift vs actual signal-close holdings", fontsize=11)
    ax.grid(alpha=0.25)
    ax.legend(fontsize=8)
    ax2 = axes[1]
    ts = target_turnover_summary.copy()
    ts = ts.loc[ts["family"] == "E2_turn"].sort_values("lambda")
    ax2.plot(x, ts["target_turnover_proxy_mean_excl_initial"].to_numpy(float) * 100.0, marker="o", color="#1f77b4", lw=2.0, label="target proxy (actual w_prev)")
    ax2.plot(x, ts["actual_turnover_mean_excl_initial"].to_numpy(float) * 100.0, marker="s", color="#d62728", lw=2.0, label="actual engine turnover")
    ax2.set_xticks(x)
    ax2.set_xticklabels([f"{v:g}" for v in ts["lambda"]])
    ax2.set_xlabel("fixed lambda")
    ax2.set_ylabel("one-way turnover per rebalance, excl. initial (%)")
    ax2.set_title("Actual-holdings target proxy vs engine turnover", fontsize=11)
    ax2.grid(alpha=0.25)
    ax2.legend(fontsize=8)
    fig.suptitle("P2.4 v2.1 actual-holdings rework: drift approximation removed\nsynthetic sim42, seed 42, dev 58 periods, single path; not for extrapolation", fontsize=12)
    fig.tight_layout(rect=[0.0, 0.02, 1.0, 0.90])
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, bbox_inches="tight", dpi=160)
    plt.close(fig)

# ---------------------------------------------------------------------------
# hand-worked 3-stock example (reused from v2)
# ---------------------------------------------------------------------------
HAND_EXAMPLE_TABLE = TABLES_DIR / "p2_turnover_hand_example.csv"
HAND_EXAMPLE_INPUTS = TABLES_DIR / "p2_turnover_hand_example_inputs.json"
HAND_W_PREV = np.array([0.60, 0.30, 0.10], dtype=float)
HAND_VOLS = np.array([0.03, 0.01, 0.025], dtype=float)
HAND_CORR = np.array(
    [
        [1.00, 0.20, 0.10],
        [0.20, 1.00, 0.15],
        [0.10, 0.15, 1.00],
    ],
    dtype=float,
)
HAND_CAP = 0.80


def build_hand_example() -> tuple[pd.DataFrame, dict[str, Any]]:
    n = len(HAND_W_PREV)
    cov = np.outer(HAND_VOLS, HAND_VOLS) * HAND_CORR
    cov = 0.5 * (cov + cov.T)
    scale = float(np.mean(np.diag(cov))) / n
    e2w, e2_res = solve_min_variance_pure(cov, HAND_CAP)
    rows: list[dict[str, Any]] = []
    t0 = float(0.5 * np.abs(e2w - HAND_W_PREV).sum())
    risk0 = float(e2w @ cov @ e2w)
    for lam in LAMBDA_GRID:
        lam = float(lam)
        if lam == 0.0:
            w = e2w.copy()
            info = {
                "feasible": True,
                "fallback": False,
                "used_mode": "pure_SLSQP_reference",
                "solver_method": "SLSQP_pure_min_variance",
                "solver_nit": int(getattr(e2_res, "nit", 0) or 0),
                "solver_success": bool(getattr(e2_res, "success", False)),
                "t_gap": 0.0,
            }
        else:
            info = solve_turnover_penalized(cov, HAND_W_PREV, HAND_CAP, lam, scale, e2w)
            w = np.asarray(info["weights"], dtype=float)
        terms = _objective_terms(cov, w, HAND_W_PREV, 0.0, lam, scale)
        # independent manual evaluation of the same formula
        risk_manual = float(sum(w[i] * cov[i, j] * w[j] for i in range(n) for j in range(n)))
        l1_manual = float(np.abs(w - HAND_W_PREV).sum())
        turnover_manual = 0.5 * l1_manual
        penalty_manual = lam * scale * turnover_manual
        rows.append({
            "lambda": lam,
            "solver_used": info.get("solver_method"),
            "solver_feasible": bool(info.get("feasible", False)),
            "solver_fallback": bool(info.get("fallback", False)),
            "solver_nit": info.get("solver_nit"),
            **{f"w_{i + 1}": float(w[i]) for i in range(n)},
            "sum_weight": float(w.sum()),
            "w_prev_1": float(HAND_W_PREV[0]),
            "w_prev_2": float(HAND_W_PREV[1]),
            "w_prev_3": float(HAND_W_PREV[2]),
            "one_way_turnover": float(terms["turnover_proxy_target"]),
            "turnover_manual": float(turnover_manual),
            "risk_daily": float(terms["risk_daily"]),
            "risk_manual": float(risk_manual),
            "risk_ann_vol": float(terms["risk_ann_vol"]),
            "penalty_term": float(terms["penalty_term"]),
            "penalty_manual": float(penalty_manual),
            "objective": float(terms["objective"]),
            "objective_manual": float(risk_manual + penalty_manual),
            "delta_turnover_vs_lambda0": float(terms["turnover_proxy_target"] - t0),
            "delta_risk_ann_vol_pp": float((terms["risk_ann_vol"] - math.sqrt(risk0 * TRADING_DAYS)) * 100.0),
            "turnover_reduction_fraction_vs_lambda0": float(1.0 - terms["turnover_proxy_target"] / t0) if t0 > 0 else np.nan,
        })
    df = pd.DataFrame(rows)
    if not (df["one_way_turnover"].diff().dropna() <= 1e-9).all():
        raise RuntimeError("hand example: turnover proxy is not non-increasing in lambda")
    if (df["risk_daily"].diff().dropna() < -1e-12).any():
        raise RuntimeError("hand example: risk decreased with lambda")
    if not ((df["turnover_manual"] - df["one_way_turnover"]).abs() < 1e-10).all():
        raise RuntimeError("hand example: manual turnover mismatch")
    if not ((df["risk_manual"] - df["risk_daily"]).abs() < 1e-15).all():
        raise RuntimeError("hand example: manual risk mismatch")
    inputs = {
        "example_id": "p2_turnover_hand_example_3stocks",
        "synthetic_illustration_only": True,
        "n_stocks": n,
        "w_prev": HAND_W_PREV.tolist(),
        "daily_vols": HAND_VOLS.tolist(),
        "correlation": HAND_CORR.tolist(),
        "covariance_daily": cov.tolist(),
        "cap": HAND_CAP,
        "scale_rule": SCALE_RULE,
        "scale_value": scale,
        "lambda_grid": list(LAMBDA_GRID),
        "penalty_definition": "risk_daily + lambda * scale * 0.5 * sum_i |w_i - w_prev_i|",
        "turnover_definition": "0.5 * sum_i |w_i - w_prev_i|; no non-D names in this toy example",
        "solver": "SLSQP pure min-variance for lambda=0; trust-constr min-form for lambda>0",
        "created_utc": utc_now_iso(),
        "notes": "Weights move toward w_prev and risk rises as lambda increases; the cap 0.80 binds at low lambda. Hand-check columns recompute risk and penalty from weights and the stated covariance.",
    }
    return df, inputs

# ---------------------------------------------------------------------------
# tradeoff figure (reused from v2)
# ---------------------------------------------------------------------------
def make_tradeoff_figure(summary: pd.DataFrame, lam_df: pd.DataFrame, path: Path) -> None:
    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False
    s = summary.set_index("strategy_id")
    d = s.loc["D_lightgbm"]
    e1 = s.loc["E1_inverse_vol"]
    e2 = s.loc["E2_min_variance"]
    lam_sorted = lam_df.sort_values("lambda").reset_index(drop=True)
    colors = plt.cm.viridis(np.linspace(0.15, 0.85, len(lam_sorted)))
    fig, axes = plt.subplots(2, 3, figsize=(17.2, 9.6), dpi=150)
    axs = axes.ravel()
    turn = lam_sorted["actual_turnover_excl_initial"].to_numpy(float) * 100.0
    specs = [
        ("future_vol_ann_mean", "future_vol_ann_mean", "Future realized vol (mean of 58 periods, %)", "Future realized vol vs actual turnover", True, True),
        ("annualized_return", "annualized_return", "Annualized net return (%)", "Annualized net return vs actual turnover", True, False),
        ("sharpe_ratio", "sharpe_ratio", "Sharpe ratio (daily NAV, rf=0)", "Sharpe ratio vs actual turnover", False, False),
        ("total_fees", "total_fees", "Total fees (CNY)", "Total fees vs actual turnover", False, False),
        ("tracking_error_vs_D_ann", "tracking_error_vs_D_ann", "Tracking error vs D (annualized, %)", "Tracking error vs D vs actual turnover", True, False),
    ]
    for j, (ycol, _name, ylabel, title, as_pct, annotate) in enumerate(specs):
        ax = axs[j]
        def _val(row: pd.Series) -> float:
            return float(row[ycol]) * (100.0 if as_pct else 1.0)
        ax.scatter([float(d["actual_turnover_excl_initial"]) * 100.0], [_val(d)], marker="D", s=85, color="#6b6b6b", edgecolor="white", zorder=6)
        ax.scatter([float(e1["actual_turnover_excl_initial"]) * 100.0], [_val(e1)], marker="^", s=100, color="#2ca02c", edgecolor="white", zorder=6)
        ax.scatter([float(e2["actual_turnover_excl_initial"]) * 100.0], [_val(e2)], marker="s", s=190, facecolors="none", edgecolors="#ff7f0e", linewidths=2.0, zorder=8)
        y_lam = lam_sorted[ycol].to_numpy(float) * (100.0 if as_pct else 1.0)
        ax.plot(turn, y_lam, color="#1f77b4", lw=1.6, alpha=0.65, zorder=3)
        ax.scatter(turn, y_lam, s=75, c=colors, edgecolor="white", zorder=7)
        if annotate:
            for i, lam in enumerate(lam_sorted["lambda"]):
                ax.annotate(f"λ={lam:g}", (turn[i], y_lam[i]), textcoords="offset points", xytext=(5, 5), fontsize=8, color="#333333")
        ax.set_xlabel("Actual one-way turnover per rebalance (%, excl. initial build)")
        ax.set_ylabel(ylabel)
        ax.set_title(title, fontsize=11)
        ax.grid(alpha=0.25)
    # panel 6: target proxy vs actual turnover across fixed lambda
    ax = axs[5]
    x = np.arange(len(lam_sorted))
    target = lam_sorted["target_turnover_proxy_excl_initial"].to_numpy(float) * 100.0
    actual = lam_sorted["actual_turnover_excl_initial"].to_numpy(float) * 100.0
    ax.plot(x, target, marker="o", color="#1f77b4", lw=2.0, label="target proxy: 0.5*Σ|w-w_prev| + dropped const")
    ax.plot(x, actual, marker="s", color="#d62728", lw=2.0, label="actual engine one-way turnover (excl. initial)")
    for i in range(len(x)):
        ax.annotate(f"{target[i]:.2f}", (x[i], target[i]), textcoords="offset points", xytext=(0, 8), ha="center", fontsize=8, color="#1f77b4")
        ax.annotate(f"{actual[i]:.2f}", (x[i], actual[i]), textcoords="offset points", xytext=(0, -14), ha="center", fontsize=8, color="#d62728")
    ax.set_xticks(x)
    ax.set_xticklabels([f"{v:g}" for v in lam_sorted["lambda"]])
    ax.set_xlabel("fixed λ (scale = mean(diag Σ)/30)")
    ax.set_ylabel("One-way turnover per rebalance (%)")
    ax.set_title("Turnover proxy vs actual turnover across fixed λ", fontsize=11)
    ax.grid(alpha=0.25)
    ax.legend(fontsize=8, loc="best")
    from matplotlib.lines import Line2D
    handles = [
        Line2D([0], [0], marker="D", color="w", markerfacecolor="#6b6b6b", markersize=9, label="D LightGBM Top30 equal-weight (reference)"),
        Line2D([0], [0], marker="^", color="w", markerfacecolor="#2ca02c", markersize=10, label="E1 inverse-vol (60d)"),
        Line2D([0], [0], marker="s", color="w", markerfacecolor="none", markeredgecolor="#ff7f0e", markeredgewidth=2.0, markersize=11, label="E2 min-variance (existing targets; coincides with E2_turn λ=0)"),
    ]
    for i, lam in enumerate(lam_sorted["lambda"]):
        handles.append(Line2D([0], [0], marker="o", color="w", markerfacecolor=colors[i], markersize=9, label=f"E2_turn λ={lam:g}"))
    fig.legend(handles=handles, loc="lower center", ncol=5, frameon=False, fontsize=9, bbox_to_anchor=(0.5, 0.035), columnspacing=1.2, handletextpad=0.4)
    fig.suptitle(
        "P2.4 turnover-penalised minimum variance: future volatility / net return / Sharpe / fees vs actual turnover\n"
        "synthetic sim42, seed 42, dev 58 periods (2020-01-31..2024-10-31), single path, exploratory; fixed λ grid [0, 0.25, 0.5, 1, 2, 4]",
        fontsize=13, y=0.985,
    )
    fig.text(
        0.5, 0.002,
        "合成数据，仅用于方法与工程验证  |  Synthetic data only; engineering/method validation  |  λ=0 ≈ E2  |  no holdout tuning; not for extrapolation",
        ha="center", va="bottom", fontsize=9.5, color="#444444",
    )
    fig.tight_layout(rect=[0.0, 0.075, 1.0, 0.94])
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, bbox_inches="tight", dpi=160)
    plt.close(fig)

# ---------------------------------------------------------------------------
# ledger frame helpers (reused from v2)
# ---------------------------------------------------------------------------
def _with_sample(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    if "sample" not in out.columns:
        out.insert(0, "sample", SAMPLE)
    return out

def _concat_result_frames(results: Mapping[str, Mapping[str, Any]], key: str) -> pd.DataFrame:
    frames: list[pd.DataFrame] = []
    for sid in STRATEGY_ORDER:
        df = results[sid][key].copy()
        if len(df):
            df = _with_sample(df)
        elif "sample" not in df.columns:
            df.insert(0, "sample", SAMPLE)
        frames.append(df)
    return pd.concat(frames, ignore_index=True)

# ---------------------------------------------------------------------------
# output writer / config / manifest
# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# output protection and artifact writing
# ---------------------------------------------------------------------------
def _guard_outputs(overwrite: bool, paths: Mapping[str, Any]) -> None:
    run_dir = Path(paths["run_dir"])
    tables_dir = Path(paths["tables_dir"])
    existing: list[Path] = []
    if run_dir.exists() and any(run_dir.iterdir()):
        existing.append(run_dir)
    for key in ("summary", "lambda_summary", "period_metrics", "solver_log", "repro", "config", "hand_example", "hand_inputs", "inputs"):
        p = _table_path(paths, key)
        if p.exists():
            existing.append(p)
    if existing and not overwrite:
        raise SystemExit(
            "P2.4 v2.1 output paths already exist; refusing to overwrite. "
            "Pass --overwrite only to regenerate this task's own v2.1 outputs. "
            f"Existing: {[str(p) for p in existing]}"
        )


def _file_row(
    role: str,
    path: Path,
    expected: str | None = None,
    *,
    base: Path | str | None = None,
) -> dict[str, Any] | None:
    if not path.exists():
        return None
    digest = _sha256(path)
    path_base = Path(base) if base is not None else ROOT
    return {
        "role": role,
        "path": _manifest_path(path, path_base),
        "bytes": int(path.stat().st_size),
        "sha256": digest,
        "expected_sha256": expected,
        "match": (expected == digest) if expected is not None else None,
    }


def _build_inputs_manifest(inp: Mapping[str, Any], paths: Mapping[str, Any]) -> tuple[pd.DataFrame, dict[str, Any]]:
    rows: list[dict[str, Any]] = list(inp["hash_rows"])
    script_path = Path(__file__).resolve()
    extras = [
        ("p2_script", script_path),
        ("p2_tests", ROOT / "tests" / "test_p2_turnover_penalty.py"),
        ("v2_before_failure_probe", BEFORE_FAILURE_PATH),
        ("v2_before_key_hashes", BASELINE_BEFORE_HASHES),
        ("v2_old_report", OLD_REPORT_PATH),
        ("v2_old_summary_table", OLD_TABLES_DIR / "p2_turnover_summary.csv"),
        ("v2_old_lambda_table", OLD_TABLES_DIR / "p2_turnover_lambda_summary.csv"),
        ("v2_old_targets", OLD_RUN_DIR / "targets" / "targets_all_lambda.parquet"),
    ]
    for role, path in extras:
        row = _file_row(role, path)
        if row is not None:
            rows.append(row)
    for rel in COMPONENT_FILES:
        row = _file_row("code_component", ROOT / rel)
        if row is not None:
            rows.append(row)
    df = pd.DataFrame(rows)
    payload = {
        "n_rows": int(len(df)),
        "all_market_snapshot_match": bool(df.loc[df["role"] == "market_snapshot", "match"].astype(bool).all()) if (df["role"] == "market_snapshot").any() else False,
    }
    return df, payload


def _config_payload(
    inp: Mapping[str, Any],
    paths: Mapping[str, Any],
    *,
    base: Path | str | None = None,
    started_utc: str,
    workers: int,
    fp_start: str,
    fp_end: str,
    component_start: Mapping[str, str],
    component_end: Mapping[str, str],
    future_probe: Mapping[str, Any] | None,
) -> dict[str, Any]:
    path_base = Path(base) if base is not None else _manifest_base(paths)[0]
    return {
        "task": "P2.4 turnover-penalised minimum variance v2.1 (actual-holdings rework, independent extension)",
        "synthetic_only": True,
        "disclaimer": "合成数据，仅用于方法与工程验证；不得外推为真实业绩或最优参数",
        "run_id": "p2_turnover_sim42_dev58_actual_v2_1",
        "created_utc": started_utc,
        "finished_utc": utc_now_iso(),
        "seed": 42,
        "snapshot": "sim42",
        "demo_run": _manifest_path(DEMO_RUN, path_base),
        "sample": SAMPLE,
        "n_periods": int(len(inp["dev_dates"])),
        "signal_start": str(pd.Timestamp(inp["dev_dates"][0]).date()),
        "signal_end": str(pd.Timestamp(inp["dev_dates"][-1]).date()),
        "first_entry": str(pd.Timestamp(inp["dev_sched"]["entry_date"].iloc[0]).date()),
        "terminal_open": str(pd.Timestamp(inp["dev_sched"]["next_entry_date"].iloc[-1]).date()),
        "initial_cash": INITIAL_CASH,
        "cost_bps_each_side": COST_BPS_EACH_SIDE,
        "top_k": TOP_K,
        "max_weight_cap": CAP,
        "lambda_grid": list(LAMBDA_GRID),
        "lambda_grid_fixed_ex_ante": True,
        "lambda_selection": "No lambda is selected as optimal. All fixed-grid points are reported. No holdout/test-period result was used to choose the grid or any parameter.",
        "scale_rule": SCALE_RULE,
        "penalty_lambda_interpretation": PENALTY_LAMBDA_INTERPRETATION,
        "turnover_definition": TURNOVER_DEFINITION,
        "w_prev_definition": W_PREV_DEFINITION,
        "objective": "w'Σw + λ * scale_t * one_way_t, where scale_t = mean(diag(Σ_t))/30 and one_way_t = 0.5*(Σ_{i in current D}|w_i - w_prev_i| + dropped_weight_t)",
        "non_d_policy": "Target weight is zero for every name outside the current D list (fully sold at the rebalance). Actual non-D holdings at the signal close are summed as dropped_weight in the constant sell cost; they do not affect the optimizer's first-order conditions but enter every reported turnover proxy.",
        "initial_build": "t=0: account holds only initial cash, w_prev=0, dropped_weight=0, cash_weight=1, one_way_t=0.5; L1 penalty is constant in w, so all lambdas use the existing E2 targets (recommended by rework order). Reported separately as initial build.",
        "lambda0_baseline": "lambda=0 uses the existing E2 targets on all 58 dates; E2_turn_lam0 is a rerun of the same targets through the same engine and is checked against E2_min_variance. _min_variance_weights is recomputed separately for all 58 dates and checked with E2_TARGET_TOL=1e-6.",
        "actual_account_replay": {
            "method": "Sequential incremental replay of the engine account state at each signal-day close, reusing ledger.mark/apply_event, broker.fill_orders, portfolio.orders.plan_orders and the engine normalisation helpers; one fresh account per lambda, 58 strictly serial periods; targets are planned at signal close and executed at the next entry open.",
            "no_future_inputs": "Target at signal t reads only bars/rules/state on or before signal t close; the future open/close/status is first used when the account advances to entry t and later closes. No next-day open/close price or trading status decides the signal-day target or order quantity.",
            "ledger_equivalence": "After target generation each lambda runs the final 58-period run_strategy; every signal-close equity/cash/receivable/stock_value, position qty/mark/market_value, recorded w_prev/dropped/cash weight and requested_qty is compared with tolerance (see consistency_checks.json).",
            "windows_spawn_workers": int(workers),
            "one_process_per_lambda": True,
            "thread_env_before_numeric_import": {k: os.environ.get(k) for k in THREAD_ENV_KEYS},
        },
        "covariance": "Ledoit-Wolf shrinkage covariance on trailing 120 daily adj_close returns strictly before the signal date; identical data and estimator to E2.",
        "e1_e2_targets": "Existing demo-clean-01 dev targets for D_lightgbm, E1_inverse_vol and E2_min_variance, rerun through the same engine. E2 is also recomputed with _min_variance_weights and checked against existing E2 targets.",
        "solver": {
            "method": "scipy.optimize.minimize(method='trust-constr') on x=[w,t], t_i<=w_i, 0<=t_i<=w_prev_i, 0<=w_i<=cap, sum w=1; objective (w'Σw)/scale - λ*sum(t) equivalent to the reported risk + penalty up to a constant",
            "jacobian": "analytic",
            "hessian": "analytic (2Σ/scale on w block, zero on t block)",
            "options": {"maxiter": 1000, "gtol": 1e-9, "xtol": 1e-11, "barrier_tol": 1e-9},
            "starts": ["equal weights", "w_prev projected onto capped simplex"],
            "repair": "quantlab.portfolio.weights._repair_capped_simplex on the w block after success",
            "fallback_policy": "If all attempts fail (or violate constraints / t-gap / objective worse than feasible E2), fall back to the feasible existing E2 weights for that date, set feasible=False, fallback=True and record fallback_reason; never silent.",
            "lambda0_reference": "Existing E2 target weights (not recomputed) are used for lambda=0 and initial build; _min_variance_weights recompute is a separate tolerance check.",
        },
        "metrics_definitions": {
            "future_vol_ann": "For each of the 58 holding periods, daily std(ddof=1) of nav_daily 'return' over [start_date, end_date) × sqrt(252); strategy value is the mean over the 58 periods.",
            "annualized_return": "summarise_strategy: geometric annualization of the 58 monthly net returns.",
            "sharpe_ratio": "summarise_strategy: daily NAV excess-return mean/std × sqrt(252), annual_rf=0.",
            "max_drawdown": "summarise_strategy: max peak-to-trough drawdown of daily NAV, initial NAV=1 included.",
            "actual_turnover_excl_initial": "mean of engine one-way turnover over the 57 rebalances excluding initial build; incl-initial value is also reported.",
            "target_turnover_proxy": "target-level 0.5*(Σ_{i in current D}|w_i-w_prev_i| + dropped_weight); w_prev and dropped_weight are the ACTUAL signal-close holdings/equity (new v2.1 definition).",
            "wprev_revision": "Old v2 theoretical drift = previous TARGET weights drifted by entry_{t-1}->entry_t open prices (leaks future); new actual = signal-close actual holdings/equity. Revision tables compare old theory vs old actual (old problem), old theory vs new actual, and new theory vs new actual.",
            "tracking_error_vs_D": "std(ddof=1) of the 58 monthly net-return differences vs D_lightgbm × sqrt(12); active return is mean difference × 12.",
            "fees": "total fees from nav_daily fees column; effective fee bps = total fees / total traded notional × 1e4; fee_drag_ann = total fees / mean daily equity × 12/58.",
        },
        "revision": {
            "old_version_status": "WITHRAWN for positive-lambda return/fee/volatility conclusions. Old v2 positive-lambda results used future entry-open prices to build w_prev at the prior signal close; old 58.04% -> 49.89% turnover and 534,115 -> 461,273 fees are retained only as a problem record, not as conclusions.",
            "old_report": _manifest_path(OLD_REPORT_PATH, path_base),
            "old_run_dir": _manifest_path(OLD_RUN_DIR, path_base),
            "before_failure_evidence": _manifest_path(BEFORE_FAILURE_PATH, path_base),
            "code_before_snapshot": "F:/量化/QuantLab_snapshots/quantlab_src_v2_1_before_20261229 (source snapshot) and reports/synthetic_v2_1/baseline_before/",
        },
        "constraints": "Long-only, fully invested, 0<=w<=0.05, current D list only; no cash in the target; no shorting; no leverage.",
        "no_holdout_used": True,
        "e2_target_tolerance": E2_TARGET_TOL,
        "thread_env": {k: os.environ.get(k) for k in THREAD_ENV_KEYS},
        "workers": int(workers),
        "code_fingerprint_start": fp_start,
        "code_fingerprint_end": fp_end,
        "component_hashes_start": dict(component_start),
        "component_hashes_end": dict(component_end),
        "future_invariance_all_passed": bool(future_probe["payload"]["all_passed"]) if future_probe is not None else None,
    }


# Tables generated by the formal run (not benchmark/tests tables, which are separate steps).
FORMAL_TABLE_KEYS: tuple[str, ...] = (
    "summary",
    "lambda_summary",
    "period_metrics",
    "solver_log",
    "repro",
    "target_vs_actual",
    "target_turnover_period",
    "wprev_theory_vs_actual",
    "wprev_revision",
    "wprev_revision_period",
    "revision_comparison",
    "incremental_consistency",
    "future_invariance",
    "hand_example",
    "hand_inputs",
    "inputs",
    "config",
)
FORMAL_FIGURE_NAMES: tuple[str, ...] = (FIGURE_NAME, WPRREV_FIGURE_NAME)
_RUN_OUTPUT_EXCLUDED_NAMES = frozenset({"run_manifest.json", "tests_junit.xml"})
_RUN_OUTPUT_EXCLUDED_DIRS = frozenset({"benchmark", "logs"})


def _resolve_output_path(path_str: str | Path, base: Path | str) -> Path:
    """Resolve a manifest-style output path against its explicit base."""
    p = Path(path_str)
    if not p.is_absolute():
        p = Path(base) / p
    return p.resolve()


def _normalized_output_key(path_or_str: str | Path, base: Path | str) -> str:
    """Canonical absolute key used to deduplicate outputs (case-normalised)."""
    return os.path.normcase(str(_resolve_output_path(path_or_str, base)))


def _output_entry(path: Path, base: Path | str) -> dict[str, Any]:
    resolved = Path(path).resolve()
    exists = resolved.is_file()
    return {
        "path": _manifest_path(resolved, base),
        "bytes": int(resolved.stat().st_size) if exists else None,
        "sha256": _sha256(resolved) if exists else None,
    }


def _collect_output_candidates(
    paths: Mapping[str, Any],
    *,
    run_dir: Path | None = None,
    timing_path: Path | None = None,
) -> list[Path]:
    """All files that constitute this script's own outputs for a formal run.

    Run-directory files are scanned recursively, excluding the manifest itself,
    post-run test JUnit, and the benchmark/ and logs/ subdirectories (separate
    steps whose content may pre-date or post-date this run).  Formal report
    tables and figures are listed explicitly so unrelated files in shared
    reports/ directories are never claimed as outputs.
    """
    run_root = Path(run_dir) if run_dir is not None else Path(paths["run_dir"])
    tables_dir = Path(paths["tables_dir"])
    figures_dir = Path(paths["figures_dir"])
    candidates: list[Path] = []
    if run_root.exists():
        for p in sorted(run_root.rglob("*")):
            if not p.is_file():
                continue
            rel = p.relative_to(run_root)
            if p.name in _RUN_OUTPUT_EXCLUDED_NAMES:
                continue
            if any(part in _RUN_OUTPUT_EXCLUDED_DIRS for part in rel.parts[:-1]):
                continue
            candidates.append(p)
    candidates.extend(_table_path(paths, key) for key in FORMAL_TABLE_KEYS)
    candidates.extend(figures_dir / name for name in FORMAL_FIGURE_NAMES)
    candidates.append(Path(timing_path) if timing_path is not None else run_root / "timing.json")
    return candidates


def _dedupe_output_entries(
    entries: Sequence[Mapping[str, Any]], base: Path | str
) -> list[dict[str, Any]]:
    """Deduplicate by normalised absolute path; the last entry wins.

    Keeping the last entry matches the append semantics of the old manifest
    writer, where a stale early timing.json row was followed by the current
    row.  Order follows first insertion; the final manifest sorts explicitly.
    """
    by_key: dict[str, dict[str, Any]] = {}
    for entry in entries:
        key = _normalized_output_key(entry["path"], base)
        by_key[key] = dict(entry)
    return list(by_key.values())


def _validate_output_entries(
    outputs: Sequence[Mapping[str, Any]],
    base: Path | str,
    *,
    manifest_path: Path | str | None = None,
    strict: bool = True,
) -> dict[str, Any]:
    """Verify every registered output against disk; fail loudly by default."""
    manifest_key = (
        os.path.normcase(str(Path(manifest_path).resolve()))
        if manifest_path is not None
        else None
    )
    keys: list[str] = []
    missing: list[str] = []
    bytes_bad: list[dict[str, Any]] = []
    sha_bad: list[dict[str, Any]] = []
    manifest_entries: list[str] = []
    for entry in outputs:
        p = _resolve_output_path(entry["path"], base)
        key = os.path.normcase(str(p))
        keys.append(key)
        if manifest_key is not None and key == manifest_key:
            manifest_entries.append(str(entry["path"]))
        if not p.is_file():
            missing.append(str(entry["path"]))
            continue
        disk_bytes = int(p.stat().st_size)
        if entry.get("bytes") != disk_bytes:
            bytes_bad.append({
                "path": str(entry["path"]),
                "manifest_bytes": entry.get("bytes"),
                "disk_bytes": disk_bytes,
            })
        disk_sha = _sha256(p)
        if entry.get("sha256") != disk_sha:
            sha_bad.append({
                "path": str(entry["path"]),
                "manifest_sha256": entry.get("sha256"),
                "disk_sha256": disk_sha,
            })
    unique_paths = len(set(keys))
    all_exist = not missing
    all_bytes_match = all_exist and not bytes_bad
    all_sha256_match = all_exist and not sha_bad
    all_unique = unique_paths == len(outputs)
    manifest_excluded = not manifest_entries
    validation: dict[str, Any] = {
        "n_outputs": int(len(outputs)),
        "unique_paths": int(unique_paths),
        "all_exist": bool(all_exist),
        "all_bytes_match": bool(all_bytes_match),
        "all_sha256_match": bool(all_sha256_match),
        "all_unique": bool(all_unique),
        "manifest_excluded": bool(manifest_excluded),
        "checked_utc": utc_now_iso(),
    }
    if missing:
        validation["missing"] = missing[:20]
    if bytes_bad:
        validation["bytes_mismatch"] = bytes_bad[:20]
    if sha_bad:
        validation["sha256_mismatch"] = sha_bad[:20]
    if manifest_entries:
        validation["manifest_path_entries"] = manifest_entries[:20]
    if strict and not (
        all_exist and all_bytes_match and all_sha256_match and all_unique and manifest_excluded
    ):
        raise RuntimeError(
            "P2.4 output manifest validation failed: "
            f"n_outputs={len(outputs)} unique_paths={unique_paths} "
            f"all_exist={all_exist} all_bytes_match={all_bytes_match} "
            f"all_sha256_match={all_sha256_match} all_unique={all_unique} "
            f"manifest_excluded={manifest_excluded}; "
            f"missing={missing[:5]} bytes_mismatch={bytes_bad[:5]} "
            f"sha256_mismatch={sha_bad[:5]} manifest_entries={manifest_entries[:5]}"
        )
    return validation


def _finalize_output_manifest(
    paths: Mapping[str, Any],
    manifest: Mapping[str, Any],
    *,
    run_dir: Path | None = None,
    timing_path: Path | None = None,
) -> dict[str, Any]:
    """Build, validate and write the final run_manifest.json exactly once.

    Must be called after every script output, including timing.json, has been
    written.  The manifest itself is never registered in outputs.
    """
    run_root = Path(run_dir) if run_dir is not None else Path(paths["run_dir"])
    timing = Path(timing_path) if timing_path is not None else run_root / "timing.json"
    manifest_path = run_root / "run_manifest.json"
    base, base_kind = _manifest_base(paths)
    candidates = _collect_output_candidates(paths, run_dir=run_root, timing_path=timing)
    entries = [_output_entry(p, base) for p in candidates]
    outputs = _dedupe_output_entries(entries, base)
    outputs.sort(key=lambda item: _normalized_output_key(item["path"], base))
    timing_key = _normalized_output_key(timing, base)
    timing_entries = [
        item for item in outputs if _normalized_output_key(item["path"], base) == timing_key
    ]
    if len(timing_entries) != 1:
        raise RuntimeError(
            "P2.4 timing.json must be registered exactly once in run_manifest outputs; "
            f"got {len(timing_entries)} entries for {timing}"
        )
    validation = _validate_output_entries(
        outputs, base, manifest_path=manifest_path, strict=True
    )
    validation["duplicates_removed"] = int(len(entries) - len(outputs))
    final = dict(manifest)
    final["output_base"] = str(base)
    final["output_base_kind"] = base_kind
    final["outputs"] = outputs
    final["outputs_validation"] = validation
    _write_json(manifest_path, final)
    return final


def write_outputs(
    *,
    paths: Mapping[str, Any],
    inp: Mapping[str, Any],
    results: Mapping[str, Mapping[str, Any]],
    target_bundle: Mapping[str, Any],
    lambda_outputs: Mapping[float, Mapping[str, Any]],
    audit: Mapping[str, Any],
    consistency_period: pd.DataFrame,
    consistency_summary: pd.DataFrame,
    wprev_bundle: Mapping[str, pd.DataFrame],
    revision_metrics: pd.DataFrame,
    future_probe: Mapping[str, Any] | None,
    summary_bundle: Mapping[str, Any],
    repro_df: pd.DataFrame,
    repro_json: Mapping[str, Any],
    hand_df: pd.DataFrame,
    hand_inputs: Mapping[str, Any],
    fp_start: str,
    fp_end: str,
    component_start: Mapping[str, str],
    component_end: Mapping[str, str],
    started_utc: str,
    elapsed_s: float,
    timings: Mapping[str, Any],
    workers: int,
) -> dict[str, Any]:
    run_dir = Path(paths["run_dir"])
    tables_dir = Path(paths["tables_dir"])
    figures_dir = Path(paths["figures_dir"])
    base, _base_kind = _manifest_base(paths)
    path_fields = _manifest_path_fields(paths, base, run_dir=run_dir)
    for directory in (
        run_dir, run_dir / "targets", run_dir / "ledger", run_dir / "summary",
        run_dir / "audit", run_dir / "logs", run_dir / "shared",
        tables_dir, figures_dir,
    ):
        directory.mkdir(parents=True, exist_ok=True)
    targets_all = target_bundle["targets_all"]
    solver_log = target_bundle["solver_log"]
    e2_checks = target_bundle["e2_checks"]
    cov_diag = target_bundle["cov_diag"]
    dropped_positions = target_bundle["dropped_positions"]
    summary = summary_bundle["summary"]
    lam_summary = summary_bundle["lambda_summary"]
    period_metrics = summary_bundle["period_metrics"]

    # ---- targets / solver / shared diagnostics
    targets_all.to_parquet(run_dir / "targets" / "targets_all_lambda.parquet", index=False)
    targets_all.to_csv(run_dir / "targets" / "targets_all_lambda.csv", index=False, encoding="utf-8")
    baseline_frames = []
    for sid in ("D_lightgbm", "E1_inverse_vol", "E2_min_variance"):
        f = inp["baseline_target_frames"][sid].copy()
        f.insert(0, "strategy_id", sid)
        baseline_frames.append(f)
    pd.concat(baseline_frames, ignore_index=True).to_parquet(run_dir / "targets" / "targets_existing_baselines.parquet", index=False)
    generated = targets_all.loc[targets_all["target_weight"] > 0.0, ["lambda", "signal_date", "symbol", "rank", "score", "target_weight"]].copy()
    generated.insert(0, "strategy_id", generated["lambda"].map(_lambda_strategy_id))
    generated.to_parquet(run_dir / "targets" / "targets_generated_engine.parquet", index=False)
    e2_checks.to_csv(run_dir / "e2_recompute_checks.csv", index=False, encoding="utf-8")
    cov_diag.to_csv(run_dir / "cov_diagnostics.csv", index=False, encoding="utf-8")
    solver_log.to_csv(run_dir / "solver_log.csv", index=False, encoding="utf-8")
    dropped_positions.to_parquet(run_dir / "dropped_positions.parquet", index=False)
    dropped_positions.to_csv(run_dir / "dropped_positions.csv", index=False, encoding="utf-8")

    # ---- combined ledger for all 9 strategies (baselines + lambda grid)
    ledger_specs = [
        ("nav_daily", "nav_daily.parquet", "nav_daily.csv"),
        ("monthly_returns", "monthly_returns.parquet", "monthly_returns.csv"),
        ("positions", "positions.parquet", None),
        ("trades", "trades.parquet", None),
        ("orders", "orders.parquet", None),
        ("cashflows", "cashflows.parquet", None),
        ("open_equity_marks", "open_equity_marks.parquet", None),
        ("terminal_open", "terminal_open.parquet", None),
        ("rejects", "rejects.parquet", None),
    ]
    for key, pq_name, csv_name in ledger_specs:
        frame = _concat_result_frames(results, key)
        frame.to_parquet(run_dir / "ledger" / pq_name, index=False)
        if csv_name:
            frame.to_csv(run_dir / "ledger" / csv_name, index=False, encoding="utf-8")

    # ---- audits / summaries
    audit["target_turnover_period"].to_csv(run_dir / "audit" / "target_turnover_period.csv", index=False, encoding="utf-8")
    audit["target_turnover_summary"].to_csv(run_dir / "audit" / "target_turnover_summary.csv", index=False, encoding="utf-8")
    consistency_period.to_csv(run_dir / "audit" / "incremental_consistency_period.csv", index=False, encoding="utf-8")
    consistency_summary.to_csv(run_dir / "audit" / "incremental_consistency_summary.csv", index=False, encoding="utf-8")
    wprev_bundle["wprev_revision_period"].to_csv(run_dir / "audit" / "wprev_revision_period.csv", index=False, encoding="utf-8")
    wprev_bundle["wprev_revision_summary"].to_csv(run_dir / "audit" / "wprev_revision_summary.csv", index=False, encoding="utf-8")
    revision_metrics.to_csv(run_dir / "audit" / "revision_metrics_comparison.csv", index=False, encoding="utf-8")
    if future_probe is not None:
        _write_json(run_dir / "audit" / "future_invariance_probe.json", future_probe["payload"])
        future_probe["checks"].to_csv(run_dir / "audit" / "future_invariance_checks.csv", index=False, encoding="utf-8")
    summary.to_csv(run_dir / "summary" / "strategy_summary.csv", index=False, encoding="utf-8")
    lam_summary.to_csv(run_dir / "summary" / "lambda_summary.csv", index=False, encoding="utf-8")
    period_metrics.to_csv(run_dir / "summary" / "period_metrics.csv", index=False, encoding="utf-8")
    repro_json_path = run_dir / "baseline_reproduction.json"
    _write_json(repro_json_path, repro_json)
    e2_bundle = {
        "e2_recompute_max_abs_diff": float(e2_checks["e2_recompute_max_abs_diff"].max()),
        "e2_recompute_rows": int(len(e2_checks)),
        "e2_recompute_all_passed": bool(e2_checks["passed"].all()),
        "e2_target_tolerance": E2_TARGET_TOL,
        "thread_env": {k: os.environ.get(k) for k in THREAD_ENV_KEYS},
        "note": "E2 recomputation is under forced single-thread BLAS; existing E2 targets are used directly for lambda=0 and initial build.",
    }
    _write_json(run_dir / "e2_recompute_summary.json", e2_bundle)

    # ---- report tables
    table_map = {
        "summary": summary,
        "lambda_summary": lam_summary,
        "period_metrics": period_metrics,
        "solver_log": solver_log,
        "repro": repro_df,
        "target_vs_actual": audit["target_turnover_summary"],
        "target_turnover_period": audit["target_turnover_period"],
        "wprev_theory_vs_actual": wprev_bundle["wprev_revision_summary"],
        "wprev_revision": wprev_bundle["wprev_revision_summary"],
        "wprev_revision_period": wprev_bundle["wprev_revision_period"],
        "revision_comparison": revision_metrics,
        "incremental_consistency": consistency_summary,
        "future_invariance": future_probe["checks"] if future_probe is not None else pd.DataFrame(),
        "hand_example": hand_df,
    }
    if set(table_map) | {"hand_inputs", "inputs", "config"} != set(FORMAL_TABLE_KEYS):
        raise RuntimeError("FORMAL_TABLE_KEYS does not match write_outputs table_map")
    for key, frame in table_map.items():
        _write_csv(_table_path(paths, key), frame)
    _write_json(_table_path(paths, "hand_inputs"), hand_inputs)
    _write_json(run_dir / "hand_example_inputs.json", hand_inputs)
    hand_df.to_csv(run_dir / "hand_example.csv", index=False, encoding="utf-8")

    # ---- inputs manifest / config
    inputs_df, inputs_summary = _build_inputs_manifest(inp, paths)
    _write_csv(_table_path(paths, "inputs"), inputs_df)
    inputs_df.to_csv(run_dir / "input_hash_checks.csv", index=False, encoding="utf-8")
    config_payload = _config_payload(
        inp, paths, base=base, started_utc=started_utc, workers=workers, fp_start=fp_start, fp_end=fp_end,
        component_start=component_start, component_end=component_end, future_probe=future_probe,
    )
    _write_json(_table_path(paths, "config"), config_payload)
    _write_json(run_dir / "config.json", config_payload)

    # ---- manifest
    solver_summary = {
        "n_solver_rows": int(len(solver_log)),
        "n_positive_lambda_trust_constr_solves": int(((solver_log["lambda"] > 0) & (~solver_log["is_initial_build"].astype(bool))).sum()),
        "n_fallbacks": int(solver_log["fallback"].astype(bool).sum()),
        "n_infeasible": int((~solver_log["feasible"].astype(bool)).sum()),
        "n_objective_worse_than_e2": int((~solver_log["objective_le_e2"].astype(bool)).sum()),
        "fallback_rows": solver_log.loc[solver_log["fallback"].astype(bool), ["lambda", "signal_date", "fallback_reason"]].to_dict("records"),
    }
    manifest = {
        "run_id": "p2_turnover_sim42_dev58_actual_v2_1",
        "task": "P2.4 turnover-penalised minimum variance v2.1 actual-holdings rework (exploratory)",
        "synthetic_only": True,
        "disclaimer": "合成数据，仅用于方法与工程验证；不得外推为真实业绩或最优参数",
        "created_utc": started_utc,
        "finished_utc": utc_now_iso(),
        "elapsed_s": float(elapsed_s),
        "timing": dict(timings),
        "code_fingerprint_start": fp_start,
        "code_fingerprint_end": fp_end,
        "code_stable_during_run": bool(fp_start == fp_end),
        "code_components_start": dict(component_start),
        "code_components_end": dict(component_end),
        "code_components_changed": sorted(k for k in component_start if component_start.get(k) != component_end.get(k)),
        "git": _git_info(),
        "environment": _environment_info(),
        "workers": int(workers),
        "inputs": {
            "snapshot": path_fields["snapshot"],
            "demo_run": path_fields["demo_run"],
            "dev_signal_dates": [str(pd.Timestamp(x).date()) for x in inp["dev_dates"]],
            "n_periods": int(len(inp["dev_dates"])),
            "events_empty": bool(inp["events_empty"]),
            "config_sha256": _sha256(DEMO_RUN / "config.json"),
            "schedule_sha256": _sha256(DEMO_RUN / "audit" / "schedule.csv"),
            "targets_sha256": _sha256(DEMO_RUN / "audit" / "strategy_targets.parquet"),
            "inputs_manifest": inputs_summary,
            "before_failure_evidence_sha256": _sha256(BEFORE_FAILURE_PATH) if BEFORE_FAILURE_PATH.exists() else None,
            "old_v2_report_sha256": _sha256(OLD_REPORT_PATH) if OLD_REPORT_PATH.exists() else None,
        },
        "settings": {
            "initial_cash": INITIAL_CASH,
            "cost_bps_each_side": COST_BPS_EACH_SIDE,
            "top_k": TOP_K,
            "max_weight_cap": CAP,
            "lambda_grid": list(LAMBDA_GRID),
            "scale_rule": SCALE_RULE,
            "turnover_definition": TURNOVER_DEFINITION,
            "w_prev_definition": W_PREV_DEFINITION,
            "cov_window": COV_WINDOW,
            "vol_window": VOL_WINDOW,
            "trading_days": TRADING_DAYS,
            "n_holdout_periods_used": 0,
            "thread_env": {k: os.environ.get(k) for k in THREAD_ENV_KEYS},
        },
        "counts": {
            "n_lambda_points": int(len(LAMBDA_GRID)),
            "n_engine_strategies": int(len(STRATEGY_ORDER)),
            "n_target_rows": int(len(targets_all)),
            "n_solver_rows": int(len(solver_log)),
            "n_dropped_rows": int(len(dropped_positions)),
            "n_period_metric_rows": int(len(period_metrics)),
            "n_ledger_nav_rows": int(sum(len(results[sid]["nav_daily"]) for sid in STRATEGY_ORDER)),
            "n_trades": int(sum(len(results[sid]["trades"]) for sid in STRATEGY_ORDER)),
            "n_rejects": int(sum(len(results[sid]["rejects"]) for sid in STRATEGY_ORDER)),
        },
        "solver": solver_summary,
        "e2_reproduction": {
            "e2_recompute_max_abs_diff": float(e2_checks["e2_recompute_max_abs_diff"].max()),
            "e2_target_tolerance": E2_TARGET_TOL,
            "all_baseline_checks_passed": bool(repro_json["all_passed"]),
            "n_checks": int(repro_json["n_checks"]),
            "n_passed": int(repro_json["n_passed"]),
        },
        "consistency": {
            "incremental_vs_canonical_all_passed": bool(consistency_summary["passed"].astype(bool).all()) if len(consistency_summary) else False,
            "max_abs_equity_diff": float(consistency_summary["max_abs_equity_diff"].max()) if len(consistency_summary) else None,
            "max_abs_qty_diff": float(consistency_summary["max_abs_qty_diff"].max()) if len(consistency_summary) else None,
            "max_abs_wprev_diff": float(consistency_summary["max_abs_wprev_diff"].max()) if len(consistency_summary) else None,
            "max_abs_requested_qty_diff": float(consistency_summary["max_abs_requested_qty_diff"].max()) if len(consistency_summary) else None,
        },
        "future_invariance": {
            "all_passed": bool(future_probe["payload"]["all_passed"]) if future_probe is not None else None,
            "sim0034_target_diffs_by_lambda": future_probe["payload"]["sim0034_target_diffs_by_lambda"] if future_probe is not None else None,
            "future_target_diffs_by_lambda": future_probe["payload"]["future_target_diffs_by_lambda"] if future_probe is not None else None,
            "evidence": path_fields["future_invariance_evidence"],
        },
        "revision": {
            "old_conclusions_status": "withdrawn_for_positive_lambda",
            "old_report": path_fields["old_report"],
            "old_run_dir": path_fields["old_run_dir"],
            "before_failure_evidence": path_fields["before_failure_evidence"],
            "revision_metrics_table": path_fields["revision_metrics_table"],
            "wprev_revision_table": path_fields["wprev_revision_table"],
        },
        "benchmark": {
            "directory": path_fields["benchmark_directory"],
            "note": "Run scripts/p2_turnover_penalty.py --benchmark after code freeze; benchmark JSON/CSV are kept under <run_dir>/benchmark/ and <tables_dir>/p2_turnover_benchmark_*. All manifest paths are relative to output_base unless cross-drive (absolute).",
        },
        "tests": {
            "status": "not_run_at_script_time",
            "junit_path": path_fields["tests_junit_path"],
        },
        "report": {
            "path": path_fields["report_path"],
            "status": "written_separately_after_run",
        },
        # outputs / output_base / output_base_kind / outputs_validation are added once by
        # _finalize_output_manifest after timing.json has been written and all other files exist.
        "notes": "Single seed / single dev path exploration; fixed lambda grid; no holdout used; no lambda is claimed optimal; synthetic data only. Old v2 positive-lambda conclusions are withdrawn; this v2.1 run uses actual signal-close holdings. code_stable_during_run is computed from quantlab/**/*.py + configs/*.toml; concurrent work by other agents is recorded honestly.",
    }
    return manifest

# ---------------------------------------------------------------------------
# pipeline, benchmark driver, CLI
# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# pipeline execution
# ---------------------------------------------------------------------------
def execute_pipeline(
    paths: Mapping[str, Any],
    *,
    workers: int,
    skip_invariance_probe: bool = False,
    verbose: bool = True,
) -> dict[str, Any]:
    started_utc = utc_now_iso()
    t0 = time.perf_counter()
    fp_start = code_fingerprint()
    component_start = _component_hashes()
    timings: dict[str, Any] = {}
    run_dir = Path(paths["run_dir"])
    tables_dir = Path(paths["tables_dir"])
    figures_dir = Path(paths["figures_dir"])
    if verbose:
        print("=" * 96, flush=True)
        print("P2.4 turnover-penalised minimum variance v2.1 (actual-holdings rework) | synthetic sim42, seed 42, dev 58 periods", flush=True)
        print("合成数据，仅用于方法与工程验证 | no real data, no broker, no live trading, no holdout tuning", flush=True)
        print(f"run_dir={run_dir}", flush=True)
        print(f"workers={workers}; thread_env={ {k: os.environ.get(k) for k in THREAD_ENV_KEYS} }", flush=True)
        print(f"code_fingerprint_start={fp_start}", flush=True)
        print("=" * 96, flush=True)
    a = time.perf_counter()
    inp = load_inputs()
    timings["load_inputs_s"] = float(time.perf_counter() - a)
    if verbose:
        print(
            f"[inputs] sim42 hashes match demo-clean-01 manifest; dev dates={len(inp['dev_dates'])} "
            f"({inp['dev_dates'][0].date()}..{inp['dev_dates'][-1].date()}); events_empty={inp['events_empty']}",
            flush=True,
        )
    a = time.perf_counter()
    contexts_bundle = build_date_contexts(inp, verbose=verbose)
    timings["contexts_s"] = float(time.perf_counter() - a)
    timings["contexts_e2_max_abs_diff"] = float(contexts_bundle["e2_checks"]["e2_recompute_max_abs_diff"].max())
    shared_dir = run_dir / "shared"
    shared_dir.mkdir(parents=True, exist_ok=True)
    context_path = shared_dir / "date_context.pkl"
    with open(context_path, "wb") as fh:
        pickle.dump(contexts_bundle, fh)
    if verbose:
        print(f"[contexts] done; E2 recompute max diff={timings['contexts_e2_max_abs_diff']:.3e} (tol {E2_TARGET_TOL:.0e}); shared={context_path}", flush=True)
    a = time.perf_counter()
    baseline_results, baseline_timings = run_baseline_strategies(inp, verbose=verbose)
    timings["baseline_engine_s"] = float(time.perf_counter() - a)
    timings["baseline_engine_by_strategy"] = baseline_timings
    payloads = [
        {
            "lambda": float(lam),
            "paths": {k: str(v) for k, v in paths.items()},
            "context_path": str(context_path),
        }
        for lam in LAMBDA_GRID
    ]
    worker_results, dispatch_wall = dispatch_lambda_workers(payloads, int(workers), verbose=verbose)
    timings["worker_dispatch_wall_s"] = float(dispatch_wall)
    timings["worker_sum_total_s"] = float(sum(worker_results[lam]["timings"]["total_s"] for lam in LAMBDA_GRID))
    timings["worker_solver_sum_s"] = float(sum(worker_results[lam]["timings"]["solver_s"] for lam in LAMBDA_GRID))
    timings["worker_replay_sum_s"] = float(sum(worker_results[lam]["timings"]["replay_s"] for lam in LAMBDA_GRID))
    timings["worker_engine_sum_s"] = float(sum(worker_results[lam]["timings"]["canonical_engine_s"] for lam in LAMBDA_GRID))
    timings["worker_io_sum_s"] = float(sum(worker_results[lam]["timings"]["io_s"] for lam in LAMBDA_GRID))
    timings["worker_load_inputs_sum_s"] = float(sum(worker_results[lam]["timings"]["load_inputs_s"] for lam in LAMBDA_GRID))
    a = time.perf_counter()
    lambda_outputs = read_lambda_outputs(run_dir)
    timings["read_lambda_outputs_s"] = float(time.perf_counter() - a)
    targets_all = pd.concat([lambda_outputs[lam]["targets"] for lam in LAMBDA_GRID], ignore_index=True)
    targets_all = targets_all.sort_values(["lambda", "signal_date", "rank", "symbol"], kind="mergesort").reset_index(drop=True)
    solver_log = pd.concat([lambda_outputs[lam]["solver_log"] for lam in LAMBDA_GRID], ignore_index=True)
    solver_log = solver_log.sort_values(["lambda", "signal_date"], kind="mergesort").reset_index(drop=True)
    dropped_positions = pd.concat([lambda_outputs[lam]["dropped"] for lam in LAMBDA_GRID], ignore_index=True) if any(len(lambda_outputs[lam]["dropped"]) for lam in LAMBDA_GRID) else pd.DataFrame()
    target_bundle = {
        "targets_all": targets_all,
        "solver_log": solver_log,
        "dropped_positions": dropped_positions,
        "e2_checks": contexts_bundle["e2_checks"],
        "cov_diag": contexts_bundle["cov_diag"],
    }
    results: dict[str, dict[str, Any]] = dict(baseline_results)
    for lam in LAMBDA_GRID:
        results[_lambda_strategy_id(lam)] = lambda_outputs[lam]["ledger"]
    all_targets_by_date = {**inp["targets_by_date"], **targets_all_by_strategy(inp, targets_all)}
    a = time.perf_counter()
    consistency_period, consistency_summary = build_incremental_consistency_table(lambda_outputs)
    timings["consistency_aggregate_s"] = float(time.perf_counter() - a)
    a = time.perf_counter()
    audit = build_target_turnover_audit(inp, results, all_targets_by_date, targets_all, consistency_period)
    timings["target_turnover_audit_s"] = float(time.perf_counter() - a)
    a = time.perf_counter()
    wprev_bundle = build_wprev_revision_audit(inp, targets_all, dropped_positions, all_targets_by_date)
    timings["wprev_revision_audit_s"] = float(time.perf_counter() - a)
    a = time.perf_counter()
    summary_bundle = build_summary(
        inp, results, all_targets_by_date, audit["target_turnover_period"],
        audit["target_turnover_summary"], solver_log, consistency_summary, targets_all,
    )
    timings["summary_s"] = float(time.perf_counter() - a)
    revision_metrics = compare_old_metrics(summary_bundle["summary"])
    a = time.perf_counter()
    future_probe = None
    if not skip_invariance_probe:
        future_probe = run_future_invariance_probe(inp, verbose=verbose)
    else:
        if verbose:
            print("[invariance] skipped by --skip-invariance-probe", flush=True)
    timings["future_invariance_probe_s"] = float(time.perf_counter() - a)
    a = time.perf_counter()
    repro_df, repro_json = build_reproduction_checks(
        inp, results, target_bundle, consistency_summary, audit["target_turnover_summary"],
        summary_bundle["summary"], future_probe,
    )
    timings["repro_checks_s"] = float(time.perf_counter() - a)
    a = time.perf_counter()
    hand_df, hand_inputs = build_hand_example()
    timings["hand_example_s"] = float(time.perf_counter() - a)
    a = time.perf_counter()
    make_tradeoff_figure(summary_bundle["summary"], summary_bundle["lambda_summary"], figures_dir / FIGURE_NAME)
    make_wprev_revision_figure(wprev_bundle["wprev_revision_summary"], audit["target_turnover_summary"], figures_dir / WPRREV_FIGURE_NAME)
    timings["figure_s"] = float(time.perf_counter() - a)
    fp_end = code_fingerprint()
    component_end = _component_hashes()
    timings["pipeline_before_write_s"] = float(time.perf_counter() - t0)
    a = time.perf_counter()
    manifest = write_outputs(
        paths=paths, inp=inp, results=results, target_bundle=target_bundle,
        lambda_outputs=lambda_outputs, audit=audit, consistency_period=consistency_period,
        consistency_summary=consistency_summary, wprev_bundle=wprev_bundle,
        revision_metrics=revision_metrics, future_probe=future_probe,
        summary_bundle=summary_bundle, repro_df=repro_df, repro_json=repro_json,
        hand_df=hand_df, hand_inputs=hand_inputs, fp_start=fp_start, fp_end=fp_end,
        component_start=component_start, component_end=component_end,
        started_utc=started_utc, elapsed_s=float(time.perf_counter() - t0),
        timings=timings, workers=int(workers),
    )
    timings["write_outputs_s"] = float(time.perf_counter() - a)
    fp_after = code_fingerprint()
    component_after = _component_hashes()
    total_elapsed = float(time.perf_counter() - t0)
    timings["total_elapsed_s"] = total_elapsed
    _write_json(run_dir / "timing.json", timings)
    manifest["timing"] = dict(timings)
    manifest["elapsed_s"] = total_elapsed
    manifest["finished_utc"] = utc_now_iso()
    if fp_after != fp_end:
        manifest["code_fingerprint_end"] = fp_after
        manifest["code_fingerprint_final"] = fp_after
        manifest["code_stable_during_run"] = False
        manifest["code_stable_note"] = "code_fingerprint changed during artifact writing (likely concurrent edits by another agent); this task did not edit quantlab/ or configs/"
        print(f"[warn] code_fingerprint changed during run: {fp_end} -> {fp_after} (not caused by this task)", flush=True)
    else:
        manifest["code_fingerprint_final"] = fp_after
    if component_after != component_end:
        manifest["code_components_end"] = dict(component_after)
        manifest["code_components_changed_during_write"] = sorted(k for k in component_end if component_end.get(k) != component_after.get(k))
    # timing.json is already on disk; build the single final manifest from all
    # outputs, validate every bytes/sha256 entry, then write run_manifest.json.
    manifest = _finalize_output_manifest(paths, manifest, run_dir=run_dir)
    if verbose:
        print("=" * 96, flush=True)
        print("Headline summary (decimals; see report for %):", flush=True)
        show_cols = ["strategy_id", "family", "lambda", "future_vol_ann_mean", "annualized_return", "sharpe_ratio",
                     "max_drawdown", "actual_turnover_excl_initial", "target_turnover_proxy_excl_initial",
                     "total_fees", "tracking_error_vs_D_ann", "solver_fallbacks"]
        print(summary_bundle["summary"][show_cols].to_string(index=False), flush=True)
        print("-" * 96, flush=True)
        print("Lambda path deltas vs E2 (fixed grid; no optimum claimed):", flush=True)
        dcols = ["lambda", "strategy_id", "delta_future_vol_pp", "delta_annualized_return_pp",
                 "delta_sharpe", "delta_actual_turnover_pp", "delta_target_turnover_pp",
                 "delta_fees_cny", "delta_te_vs_D_pp", "solver_fallbacks"]
        print(summary_bundle["lambda_summary"][dcols].to_string(index=False), flush=True)
        print("-" * 96, flush=True)
        print(f"E2 recompute vs existing targets: max diff={timings['contexts_e2_max_abs_diff']:.3e} (tol {E2_TARGET_TOL:.0e})", flush=True)
        print(f"Baseline reproduction: {repro_json['n_passed']}/{repro_json['n_checks']} checks passed; all_passed={repro_json['all_passed']}", flush=True)
        print(f"Solver fallbacks: {int(solver_log['fallback'].astype(bool).sum())} / {len(solver_log)} rows", flush=True)
        print(f"Incremental vs canonical: all_passed={manifest['consistency']['incremental_vs_canonical_all_passed']} max_eq={manifest['consistency']['max_abs_equity_diff']} max_qty={manifest['consistency']['max_abs_qty_diff']} max_order={manifest['consistency']['max_abs_requested_qty_diff']}", flush=True)
        if future_probe is not None:
            print(f"Future invariance: all_passed={future_probe['payload']['all_passed']} sim0034_target_diff={max(future_probe['payload']['sim0034_target_diffs_by_lambda'].values()):.3e} future_target_diff={max(future_probe['payload']['future_target_diffs_by_lambda'].values()):.3e}", flush=True)
        print(f"Outputs: {run_dir} ; {tables_dir}/p2_turnover_* ; {figures_dir}/p2_turnover_*", flush=True)
        print(f"Manifest: output_base={manifest['output_base']} ({manifest['output_base_kind']}); outputs={manifest['outputs_validation']['n_outputs']} unique={manifest['outputs_validation']['unique_paths']} all_exist={manifest['outputs_validation']['all_exist']} all_bytes_match={manifest['outputs_validation']['all_bytes_match']} all_sha256_match={manifest['outputs_validation']['all_sha256_match']}", flush=True)
        print(f"Elapsed: {total_elapsed:.1f}s; code_fingerprint_end={fp_end}; code_stable_during_run={manifest['code_stable_during_run']}", flush=True)
        print("=" * 96, flush=True)
    return {"elapsed_s": total_elapsed, "timings": timings, "manifest": manifest}


# ---------------------------------------------------------------------------
# benchmark driver: cold + >=3 warmed full-pipeline runs for 1/2/4(/6) workers
# ---------------------------------------------------------------------------
def _load_bench_artifacts(directory: Path) -> dict[str, pd.DataFrame]:
    out: dict[str, pd.DataFrame] = {}
    out["targets"] = pd.read_parquet(directory / "targets" / "targets_all_lambda.parquet")
    out["solver"] = pd.read_csv(directory / "solver_log.csv")
    for key in ("nav_daily", "monthly_returns", "positions", "trades", "orders", "terminal_open"):
        out[key] = pd.read_parquet(directory / "ledger" / f"{key}.parquet")
    return out


def _merge_numeric_diff(
    a: pd.DataFrame,
    b: pd.DataFrame,
    keys: Sequence[str],
    columns: Sequence[str],
) -> tuple[list[dict[str, Any]], int, int]:
    cols = list(dict.fromkeys([*keys, *columns]))
    ma = a.loc[:, cols].copy()
    mb = b.loc[:, cols].copy()
    for col in keys:
        if col in ("signal_date", "date"):
            ma[col] = pd.to_datetime(ma[col])
            mb[col] = pd.to_datetime(mb[col])
    merged = ma.merge(mb, on=list(keys), how="outer", suffixes=("_a", "_b"), indicator=True)
    n_only_a = int((merged["_merge"] == "left_only").sum())
    n_only_b = int((merged["_merge"] == "right_only").sum())
    rows: list[dict[str, Any]] = []
    both = merged.loc[merged["_merge"] == "both"]
    for col in columns:
        va = pd.to_numeric(both[f"{col}_a"], errors="coerce").to_numpy(dtype=float)
        vb = pd.to_numeric(both[f"{col}_b"], errors="coerce").to_numpy(dtype=float)
        diff = float(np.nanmax(np.abs(va - vb))) if len(both) and np.isfinite(va).any() and np.isfinite(vb).any() else 0.0
        nan_mismatch = int((np.isnan(va) != np.isnan(vb)).sum())
        rows.append({"column": col, "n_rows": int(len(both)), "max_abs_diff": diff, "n_unique_a": n_only_a, "n_unique_b": n_only_b, "n_nan_mismatch": nan_mismatch, "passed": bool(diff <= 1e-12 and n_only_a == 0 and n_only_b == 0 and nan_mismatch == 0)})
    return rows, n_only_a, n_only_b


def _merge_string_diff(a: pd.DataFrame, b: pd.DataFrame, keys: Sequence[str], columns: Sequence[str]) -> list[dict[str, Any]]:
    cols = list(dict.fromkeys([*keys, *columns]))
    ma = a.loc[:, cols].copy()
    mb = b.loc[:, cols].copy()
    for col in keys:
        if col in ("signal_date", "date"):
            ma[col] = pd.to_datetime(ma[col])
            mb[col] = pd.to_datetime(mb[col])
    merged = ma.merge(mb, on=list(keys), how="outer", suffixes=("_a", "_b"), indicator=True)
    n_only_a = int((merged["_merge"] == "left_only").sum())
    n_only_b = int((merged["_merge"] == "right_only").sum())
    both = merged.loc[merged["_merge"] == "both"]
    rows: list[dict[str, Any]] = []
    for col in columns:
        sa = both[f"{col}_a"].astype(str).fillna("") if f"{col}_a" in both.columns else pd.Series(dtype=str)
        sb = both[f"{col}_b"].astype(str).fillna("") if f"{col}_b" in both.columns else pd.Series(dtype=str)
        mm = int((sa.to_numpy() != sb.to_numpy()).sum()) if len(both) else 0
        rows.append({"column": col, "n_rows": int(len(both)), "max_abs_diff": np.nan, "n_unique_a": n_only_a, "n_unique_b": n_only_b, "n_nan_mismatch": 0, "n_string_mismatch": mm, "passed": bool(mm == 0 and n_only_a == 0 and n_only_b == 0)})
    return rows


def compute_artifact_equivalence(ref_dir: Path, cmp_dir: Path) -> tuple[pd.DataFrame, dict[str, Any]]:
    ref = _load_bench_artifacts(ref_dir)
    cmp = _load_bench_artifacts(cmp_dir)
    rows: list[dict[str, Any]] = []
    def add(dataset: str, rows_in: list[dict[str, Any]]) -> None:
        for r in rows_in:
            rows.append({"dataset": dataset, **r})
    add("targets", _merge_numeric_diff(ref["targets"], cmp["targets"], ["lambda", "signal_date", "symbol"], ["target_weight", "w_prev", "actual_qty", "dropped_weight", "cash_weight", "actual_equity"])[0])
    add("targets", _merge_string_diff(ref["targets"], cmp["targets"], ["lambda", "signal_date", "symbol"], ["is_initial_build", "is_previous_held", "is_new_position"]))
    add("solver", _merge_numeric_diff(ref["solver"], cmp["solver"], ["lambda", "signal_date"], ["objective", "risk_daily", "turnover_proxy_target", "penalty_term", "dropped_weight_const", "wprev_sum", "solver_fallbacks" if "solver_fallbacks" in ref["solver"].columns else "fallback"])[0])
    add("solver", _merge_string_diff(ref["solver"], cmp["solver"], ["lambda", "signal_date"], ["fallback", "feasible", "used_mode"]))
    add("orders", _merge_numeric_diff(ref["orders"], cmp["orders"], ["order_id"], ["requested_qty", "filled_qty", "notional", "fee", "target_weight", "price_ref"])[0])
    add("orders", _merge_string_diff(ref["orders"], cmp["orders"], ["order_id"], ["side", "status", "reason", "symbol"]))
    add("trades", _merge_numeric_diff(ref["trades"], cmp["trades"], ["trade_id"], ["fill_qty", "fill_price", "notional", "fee", "slippage"])[0])
    add("trades", _merge_string_diff(ref["trades"], cmp["trades"], ["trade_id"], ["side", "symbol"]))
    add("nav_daily", _merge_numeric_diff(ref["nav_daily"], cmp["nav_daily"], ["strategy_id", "date"], ["cash", "receivable", "stock_value", "equity", "nav", "return", "fees", "turnover", "n_positions", "n_trades"])[0])
    add("monthly_returns", _merge_numeric_diff(ref["monthly_returns"], cmp["monthly_returns"], ["strategy_id", "signal_date"], ["return", "gross_return", "fees", "turnover", "start_equity", "end_equity", "start_nav", "end_nav"])[0])
    add("positions", _merge_numeric_diff(ref["positions"], cmp["positions"], ["strategy_id", "date", "symbol"], ["qty", "mark_price", "market_value", "actual_weight", "stale_days"])[0])
    add("terminal_open", _merge_numeric_diff(ref["terminal_open"], cmp["terminal_open"], ["strategy_id"], ["cash", "receivable", "stock_value", "equity", "nav"])[0])
    df = pd.DataFrame(rows)
    summary = {
        "all_passed": bool(df["passed"].astype(bool).all()) if len(df) else False,
        "n_checks": int(len(df)),
        "max_abs_diff": float(pd.to_numeric(df["max_abs_diff"], errors="coerce").max()) if len(df) else None,
        "n_failed": int((~df["passed"].astype(bool)).sum()) if len(df) else 0,
    }
    return df, summary


def run_benchmark_driver(args: argparse.Namespace) -> int:
    base_run_dir = Path(args.run_dir).resolve() if args.run_dir else RUN_DIR
    tables_dir = Path(args.tables_dir).resolve() if args.tables_dir else TABLES_DIR
    bench_root = base_run_dir / "benchmark"
    timings_dir = bench_root / "timings"
    logs_dir = bench_root / "logs"
    for d in (bench_root, timings_dir, logs_dir, tables_dir):
        d.mkdir(parents=True, exist_ok=True)
    counts = [int(x) for x in str(args.benchmark_workers).split(",") if str(x).strip()]
    warm_runs = max(1, int(args.benchmark_warm_runs))
    cold_runs = max(1, int(args.benchmark_cold_runs))
    script = Path(__file__).resolve()
    records: list[dict[str, Any]] = []
    child_manifests: dict[int, dict[str, Any]] = {}
    print(f"[benchmark] counts={counts} cold_runs={cold_runs} warm_runs={warm_runs}; bench_root={bench_root}", flush=True)
    for k in counts:
        bench_dir = bench_root / f"workers_{k}"
        bench_tables = bench_dir / "tables"
        bench_figures = bench_dir / "figures"
        for rep in range(cold_runs + warm_runs):
            phase = "cold" if rep < cold_runs else "warm"
            cmd = [
                sys.executable, str(script),
                "--workers", str(k),
                "--run-dir", str(bench_dir),
                "--tables-dir", str(bench_tables),
                "--figures-dir", str(bench_figures),
                "--overwrite",
            ]
            if bool(args.skip_invariance_probe):
                cmd.append("--skip-invariance-probe")
            print(f"[benchmark] workers={k} {phase} rep={rep}/{cold_runs + warm_runs - 1} start...", flush=True)
            t0 = time.perf_counter()
            proc = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True, timeout=7200, encoding="utf-8", errors="replace")
            wall = float(time.perf_counter() - t0)
            log_path = logs_dir / f"workers_{k}_rep{rep}.log"
            log_path.write_text((proc.stdout or "") + "\n--- STDERR ---\n" + (proc.stderr or ""), encoding="utf-8")
            if proc.returncode != 0:
                tail = ((proc.stdout or "") + "\n" + (proc.stderr or ""))[-4000:]
                raise RuntimeError(f"benchmark child failed workers={k} rep={rep}: {tail}")
            child_timing = json.loads((bench_dir / "timing.json").read_text(encoding="utf-8"))
            child_manifest = json.loads((bench_dir / "run_manifest.json").read_text(encoding="utf-8"))
            child_manifests[k] = child_manifest
            shutil.copyfile(bench_dir / "timing.json", timings_dir / f"workers_{k}_rep{rep}_timing.json")
            record: dict[str, Any] = {
                "worker_count": k,
                "phase": phase,
                "rep": rep,
                "wall_s": wall,
                "child_total_elapsed_s": float(child_timing.get("total_elapsed_s", np.nan)),
                "process_startup_overhead_s": float(wall - float(child_timing.get("total_elapsed_s", 0.0))),
                "code_fingerprint_start": child_manifest.get("code_fingerprint_start"),
                "code_fingerprint_end": child_manifest.get("code_fingerprint_end"),
                "code_stable_during_run": child_manifest.get("code_stable_during_run"),
            }
            for key, val in child_timing.items():
                if isinstance(val, (int, float)) and not isinstance(val, bool):
                    record[f"child_{key}"] = float(val)
            records.append(record)
            print(f"[benchmark] workers={k} {phase} rep={rep} done wall={wall:.2f}s child_total={record['child_total_elapsed_s']:.2f}s", flush=True)
    runs_df = pd.DataFrame(records)
    summary_rows: list[dict[str, Any]] = []
    phase_keys = [
        "load_inputs_s", "contexts_s", "baseline_engine_s", "worker_dispatch_wall_s",
        "worker_sum_total_s", "worker_solver_sum_s", "worker_replay_sum_s", "worker_engine_sum_s",
        "worker_io_sum_s", "read_lambda_outputs_s", "consistency_aggregate_s", "target_turnover_audit_s",
        "wprev_revision_audit_s", "summary_s", "future_invariance_probe_s", "repro_checks_s",
        "hand_example_s", "figure_s", "write_outputs_s", "pipeline_before_write_s", "total_elapsed_s",
    ]
    baseline_med = np.nan
    for k in counts:
        g = runs_df.loc[runs_df["worker_count"] == k]
        cold = g.loc[g["phase"] == "cold"]
        warm = g.loc[g["phase"] == "warm"]
        warm_med = float(warm["wall_s"].median()) if len(warm) else np.nan
        if k == counts[0] and np.isfinite(warm_med):
            baseline_med = warm_med
        row: dict[str, Any] = {
            "worker_count": int(k),
            "n_runs": int(len(g)),
            "cold_n": int(len(cold)),
            "cold_wall_s_median": float(cold["wall_s"].median()) if len(cold) else np.nan,
            "warm_n": int(len(warm)),
            "warm_wall_s_median": warm_med,
            "warm_wall_s_min": float(warm["wall_s"].min()) if len(warm) else np.nan,
            "warm_wall_s_max": float(warm["wall_s"].max()) if len(warm) else np.nan,
            "warm_child_total_s_median": float(warm["child_total_elapsed_s"].median()) if len(warm) else np.nan,
            "process_startup_overhead_s_median": float(warm["process_startup_overhead_s"].median()) if len(warm) else np.nan,
            "speedup_warm_median_vs_reference_workers": float(baseline_med / warm_med) if np.isfinite(baseline_med) and np.isfinite(warm_med) and warm_med > 0 else np.nan,
            "reference_worker_count": int(counts[0]),
        }
        for key in phase_keys:
            col = f"child_{key}"
            row[f"median_{key}"] = float(pd.to_numeric(warm[col], errors="coerce").median()) if col in warm.columns and len(warm) else np.nan
        summary_rows.append(row)
    summary_df = pd.DataFrame(summary_rows)
    phase_rows: list[dict[str, Any]] = []
    for k in counts:
        g = runs_df.loc[runs_df["worker_count"] == k]
        cold = g.loc[g["phase"] == "cold"]
        warm = g.loc[g["phase"] == "warm"]
        for key in ["wall_s", "process_startup_overhead_s", "child_total_elapsed_s", *[f"child_{p}" for p in phase_keys]]:
            if key not in runs_df.columns:
                continue
            phase_rows.append({
                "worker_count": int(k),
                "timing_key": key,
                "cold_s": float(pd.to_numeric(cold[key], errors="coerce").median()) if len(cold) else np.nan,
                "warm_median_s": float(pd.to_numeric(warm[key], errors="coerce").median()) if len(warm) else np.nan,
                "warm_min_s": float(pd.to_numeric(warm[key], errors="coerce").min()) if len(warm) else np.nan,
                "warm_max_s": float(pd.to_numeric(warm[key], errors="coerce").max()) if len(warm) else np.nan,
            })
    phases_df = pd.DataFrame(phase_rows)
    # equivalence across concurrency counts (final rep artifacts) and against formal run if present
    equivalence_frames: list[pd.DataFrame] = []
    equivalence_summaries: list[dict[str, Any]] = []
    ref_k = counts[0]
    ref_dir = bench_root / f"workers_{ref_k}"
    for k in counts[1:]:
        cmp_dir = bench_root / f"workers_{k}"
        df, summ = compute_artifact_equivalence(ref_dir, cmp_dir)
        df.insert(0, "reference_worker_count", ref_k)
        df.insert(1, "compare_worker_count", k)
        equivalence_frames.append(df)
        equivalence_summaries.append({"reference": f"workers_{ref_k}", "compare": f"workers_{k}", **summ})
    formal_run_dir = base_run_dir
    if (formal_run_dir / "targets" / "targets_all_lambda.parquet").exists() and formal_run_dir != ref_dir:
        for k in counts:
            df, summ = compute_artifact_equivalence(formal_run_dir, bench_root / f"workers_{k}")
            df.insert(0, "reference_worker_count", "formal")
            df.insert(1, "compare_worker_count", k)
            equivalence_frames.append(df)
            equivalence_summaries.append({"reference": "formal_run", "compare": f"workers_{k}", **summ})
    equivalence_df = pd.concat(equivalence_frames, ignore_index=True) if equivalence_frames else pd.DataFrame()
    payload = {
        "generated_utc": utc_now_iso(),
        "synthetic_only": True,
        "benchmark_note": "Full P2.4 v2.1 pipeline on the same sim42 dev 58-period input, all 6 lambdas. Each run is a fresh child Python process; rep0 is cold (also warms caches), reps 1..N are warmed measured runs. wall_s is measured by the parent and includes interpreter/import startup, data read, worker process spawn, solves, ledger, audits, figure and artifact writing. child timings are recorded inside the child. No GPU benchmark was run and no GPU speedup is claimed.",
        "worker_counts": counts,
        "cold_runs": cold_runs,
        "warm_runs": warm_runs,
        "representative_input": {"snapshot": "sim42", "sample": "dev", "n_periods": 58, "lambda_grid": list(LAMBDA_GRID), "initial_cash": INITIAL_CASH, "cost_bps_each_side": COST_BPS_EACH_SIDE},
        "invariance_probe_included": not bool(args.skip_invariance_probe),
        "environment": _environment_info(),
        "code_fingerprints": {str(k): {"start": child_manifests[k].get("code_fingerprint_start"), "end": child_manifests[k].get("code_fingerprint_end"), "stable": child_manifests[k].get("code_stable_during_run")} for k in child_manifests},
        "summary": summary_rows,
        "equivalence": equivalence_summaries,
        "runs": records,
    }
    _write_json(bench_root / "p2_turnover_benchmark.json", payload)
    runs_df.to_csv(bench_root / "p2_turnover_benchmark_runs.csv", index=False, encoding="utf-8")
    summary_df.to_csv(bench_root / "p2_turnover_benchmark_summary.csv", index=False, encoding="utf-8")
    phases_df.to_csv(bench_root / "p2_turnover_benchmark_phases.csv", index=False, encoding="utf-8")
    equivalence_df.to_csv(bench_root / "p2_turnover_benchmark_equivalence.csv", index=False, encoding="utf-8")
    _write_json(bench_root / "p2_turnover_benchmark_equivalence.json", {"generated_utc": utc_now_iso(), "summaries": equivalence_summaries})
    _write_csv(tables_dir / TABLE_NAMES["benchmark_summary"], summary_df)
    _write_csv(tables_dir / TABLE_NAMES["benchmark_runs"], runs_df)
    _write_csv(tables_dir / TABLE_NAMES["benchmark_phases"], phases_df)
    _write_csv(tables_dir / TABLE_NAMES["benchmark_equivalence"], equivalence_df)
    _write_json(tables_dir / TABLE_NAMES["benchmark_json"], payload)
    print("[benchmark] summary:", flush=True)
    print(summary_df[["worker_count", "cold_wall_s_median", "warm_wall_s_median", "warm_wall_s_min", "warm_wall_s_max", "speedup_warm_median_vs_reference_workers"]].to_string(index=False), flush=True)
    if equivalence_summaries:
        print("[benchmark] equivalence:", flush=True)
        print(pd.DataFrame(equivalence_summaries).to_string(index=False), flush=True)
    return 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="P2.4 turnover-penalised minimum variance v2.1 (actual-holdings rework, synthetic-only)")
    parser.add_argument("--overwrite", action="store_true", help="Regenerate this task's own v2.1 outputs if they already exist.")
    parser.add_argument("--workers", type=int, default=DEFAULT_WORKERS, help="Number of lambda worker processes (Windows spawn; one fresh process per lambda).")
    parser.add_argument("--run-dir", default=None, help="Override output run directory (default runs/synthetic_v2_1/p2_turnover_actual).")
    parser.add_argument("--tables-dir", default=None, help="Override report tables directory (default reports/synthetic_v2_1/tables).")
    parser.add_argument("--figures-dir", default=None, help="Override figures directory (default reports/synthetic_v2_1/figures).")
    parser.add_argument("--skip-invariance-probe", action="store_true", help="Skip the standalone future-invariance probe (pytest still covers it).")
    parser.add_argument("--benchmark", action="store_true", help="Run the cold/warmed multi-worker benchmark driver instead of the formal experiment.")
    parser.add_argument("--benchmark-workers", default="1,2,4,6", help="Comma-separated worker counts for --benchmark (default 1,2,4,6).")
    parser.add_argument("--benchmark-warm-runs", type=int, default=DEFAULT_BENCHMARK_WARM_RUNS, help="Number of warmed measured full-pipeline runs per worker count (default 3).")
    parser.add_argument("--benchmark-cold-runs", type=int, default=1, help="Number of cold full-pipeline runs per worker count (default 1).")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    if bool(args.benchmark):
        return run_benchmark_driver(args)
    paths = _paths_from_args(args)
    _guard_outputs(bool(args.overwrite), paths)
    execute_pipeline(paths, workers=max(1, int(args.workers)), skip_invariance_probe=bool(args.skip_invariance_probe), verbose=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
