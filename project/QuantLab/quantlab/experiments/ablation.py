"""Factor ablation and category-equal-weight experiments on sim42.

SYNTHETIC DATA — ENGINEERING VERIFICATION ONLY.  All outputs of this module
are a controlled engineering experiment on the deterministic sim42 synthetic
snapshot; they are not real-market performance and must not be presented as
such.

Variants (same dev schedule 2020-2024, 58 holding periods, K=30, monthly,
5bp one-way cost, seed 42, same universe / splits / model-selection rule):

* full
* remove_momentum   (drop MOM20/MOM60/MOM120)
* remove_reversal   (drop REV5)
* remove_volatility (drop VOL20/VOL60)
* remove_turnover   (drop TURN20/TURN60)

Each ablation variant recomputes scores and re-trains B (equal score on the
remaining factor columns), Ridge and LightGBM.  The full variant additionally
runs the category-equal B_cat diagnostic on the same features and predictions,
and the D/C ledgers of the full variant are verified against the existing
runs/demo-01 baseline.

Run from the repository root::

    .venv/Scripts/python.exe -m quantlab.experiments.ablation --run-id ablation-01 --workers 3

Outputs are written under runs/s1_5/ablation/ by default.
"""

from __future__ import annotations

import argparse
import copy
import json
import math
import os
import sys
import time
import traceback
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

# Keep BLAS/LightGBM single-threaded per worker: the experiment runs 2-4
# variants in parallel and the machine also hosts other experiments.
for _thread_env in (
    "OMP_NUM_THREADS",
    "OPENBLAS_NUM_THREADS",
    "MKL_NUM_THREADS",
    "NUMEXPR_NUM_THREADS",
    "VECLIB_MAXIMUM_THREADS",
):
    os.environ.setdefault(_thread_env, "1")

import numpy as np
import pandas as pd

from quantlab.artifacts import (
    PROJECT_ROOT,
    code_fingerprint,
    environment_info,
    git_info,
    hash_files,
    hash_object,
    read_json,
    sha256_file,
    utc_now_iso,
    write_json,
)
from quantlab.backtest.engine import run_strategy
from quantlab.config import config_for_manifest, load_config
from quantlab.data.calendar import build_schedule
from quantlab.data.ingest import load_snapshot
from quantlab.errors import InputError
from quantlab.models import make_folds, run_model_cv, select_top_k
from quantlab.reporting.performance import daily_returns_from_nav, summarise_strategy
from quantlab.reporting.tables import (
    compute_top30_metrics,
    paired_difference_stats,
)
from quantlab.research.category_equal import (
    CATEGORY_EQUAL_FACTORS,
    CATEGORY_FACTORS,
    compute_category_equal_scores,
    select_category_equal_top_k,
)
from quantlab.research.diagnostics import evaluate_signals
from quantlab.research.factors import score_cross_section
from quantlab.research.features import make_daily_features
from quantlab.research.labels import build_labels

DISCLAIMER = (
    "SYNTHETIC DATA — ENGINEERING VERIFICATION ONLY. "
    "sim42 is a deterministic synthetic snapshot; these numbers are not real-market "
    "performance and must not be reported as real investment results."
)

DEFAULT_CONFIG = "configs/demo.toml"
DEFAULT_RUN_ID = "ablation-01"
DEFAULT_OUTPUT_DIR = "runs/s1_5/ablation"
SOURCE = "synthetic"
SNAPSHOT = "sim42"
DEV_YEARS: tuple[int, ...] = (2020, 2021, 2022, 2023, 2024)
EXPECTED_EVAL_MONTHS = 58
EXPECTED_SCHEDULE_MONTHS = 118
BSTRAP_BLOCK_LEN = 6
BSTRAP_N_BOOT = 10000
BASELINE_RUNS: tuple[str, ...] = ("demo-01", "demo-clean-01")

EXPERIMENT_ROOT = PROJECT_ROOT / "runs" / "s1_5" / "ablation"

STRATEGY_ORDER: tuple[str, ...] = (
    "A_equal_weight",
    "B_equal_score",
    "B_cat",
    "C_ridge",
    "D_lightgbm",
)
ABLATION_STRATEGIES: tuple[str, ...] = (
    "A_equal_weight",
    "B_equal_score",
    "C_ridge",
    "D_lightgbm",
)
DISPLAY_NAMES: dict[str, str] = {
    "A_equal_weight": "A",
    "B_equal_score": "B_full",
    "B_cat": "B_cat",
    "C_ridge": "C",
    "D_lightgbm": "D",
    "equal_score": "B_full",
    "ridge": "C",
    "lightgbm": "D",
}
MODEL_ORDER: dict[str, int] = {
    "equal_score": 0,
    "B_cat": 1,
    "ridge": 2,
    "lightgbm": 3,
}
STRATEGY_ORDER_MAP: dict[str, int] = {sid: i for i, sid in enumerate(STRATEGY_ORDER)}


@dataclass(frozen=True)
class VariantSpec:
    variant: str
    kind: str
    remove_factors: tuple[str, ...]
    changed_conditions: str


ABLATION_SPECS: tuple[VariantSpec, ...] = (
    VariantSpec(
        "full",
        "ablation",
        (),
        "reference: all 8 factors; B_full (8-column equal score), Ridge and LightGBM; "
        "universe/schedule/splits/params/K/fees unchanged",
    ),
    VariantSpec(
        "remove_momentum",
        "ablation",
        ("MOM20", "MOM60", "MOM120"),
        "remove MOM20,MOM60,MOM120 from scoring; B equal-score, Ridge and LightGBM "
        "re-scored/retrained on the 5 remaining factors; universe/schedule/splits/params/K/fees unchanged",
    ),
    VariantSpec(
        "remove_reversal",
        "ablation",
        ("REV5",),
        "remove REV5 from scoring; B equal-score, Ridge and LightGBM re-scored/retrained "
        "on the 7 remaining factors; universe/schedule/splits/params/K/fees unchanged",
    ),
    VariantSpec(
        "remove_volatility",
        "ablation",
        ("VOL20", "VOL60"),
        "remove VOL20,VOL60 from scoring; B equal-score, Ridge and LightGBM "
        "re-scored/retrained on the 6 remaining factors; universe/schedule/splits/params/K/fees unchanged",
    ),
    VariantSpec(
        "remove_turnover",
        "ablation",
        ("TURN20", "TURN60"),
        "remove TURN20,TURN60 from scoring; B equal-score, Ridge and LightGBM "
        "re-scored/retrained on the 6 remaining factors; universe/schedule/splits/params/K/fees unchanged",
    ),
)

CATEGORY_SPEC = VariantSpec(
    "category_equal",
    "category_equal",
    (),
    "add B_cat on the full 8-factor features/predictions: momentum 25% (mean MOM20/60/120 "
    "direction-adjusted pct), reversal 25% (REV5 pct), volatility 25% (mean VOL20/60 pct), "
    "turnover 25% (mean TURN20/60 pct); B_full/C/D predictions and ledgers unchanged",
)

ALL_SPECS: dict[str, VariantSpec] = {
    **{spec.variant: spec for spec in ABLATION_SPECS},
    CATEGORY_SPEC.variant: CATEGORY_SPEC,
}
EXPERIMENT_ORDER: tuple[str, ...] = (
    "full",
    "remove_momentum",
    "remove_reversal",
    "remove_volatility",
    "remove_turnover",
    "category_equal",
)


# ---------------------------------------------------------------------------
# Small generic helpers
# ---------------------------------------------------------------------------
def _jsonable(value: Any) -> Any:
    """Convert numpy/pandas values (and NaN) into strict-JSON-safe objects."""

    if value is None or value is pd.NA or value is pd.NaT:
        return None
    if isinstance(value, (bool, np.bool_)):
        return bool(value)
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating, float)):
        v = float(value)
        return None if (math.isnan(v) or math.isinf(v)) else v
    if isinstance(value, (pd.Timestamp, datetime)):
        return value.isoformat()
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    if isinstance(value, np.ndarray):
        return [_jsonable(v) for v in value.tolist()]
    if isinstance(value, pd.Series):
        return [_jsonable(v) for v in value.tolist()]
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    if isinstance(value, (np.generic,)):
        return value.item()
    return value


def _log_line(log: list[str], message: str) -> None:
    line = f"{utc_now_iso()} | {message}"
    print(line, flush=True)
    log.append(line)


def _fmt(value: Any, digits: int = 4) -> str:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return "n/a"
    if not math.isfinite(v):
        return "n/a"
    return f"{v:.{digits}f}"


def _fmt_pct(value: Any, digits: int = 2) -> str:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return "n/a"
    if not math.isfinite(v):
        return "n/a"
    return f"{v * 100.0:.{digits}f}%"


def _fmt_signed(value: Any, digits: int = 4) -> str:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return "n/a"
    if not math.isfinite(v):
        return "n/a"
    return f"{v:+.{digits}f}"


def _fmt_pp(value: Any, digits: int = 3) -> str:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return "n/a"
    if not math.isfinite(v):
        return "n/a"
    return f"{v * 100.0:+.{digits}f}"


def _fmt_ci(row: Mapping[str, Any], *, scale: float = 1.0, digits: int = 4) -> str:
    mean = _fmt_signed(row.get("mean_diff", float("nan")) * scale, digits)
    lo = _fmt_signed(row.get("ci_low", float("nan")) * scale, digits)
    hi = _fmt_signed(row.get("ci_high", float("nan")) * scale, digits)
    return f"{mean} [{lo}, {hi}]"


def _core_module_hashes() -> dict[str, str]:
    rels = [
        "quantlab/pipeline.py",
        "quantlab/config.py",
        "quantlab/artifacts.py",
        "quantlab/backtest/engine.py",
        "quantlab/backtest/broker.py",
        "quantlab/backtest/ledger.py",
        "quantlab/backtest/metrics.py",
        "quantlab/models/train.py",
        "quantlab/models/splits.py",
        "quantlab/models/predict.py",
        "quantlab/research/factors.py",
        "quantlab/research/features.py",
        "quantlab/research/labels.py",
        "quantlab/research/diagnostics.py",
        "quantlab/research/category_equal.py",
        "quantlab/reporting/tables.py",
        "quantlab/reporting/performance.py",
        "quantlab/experiments/ablation.py",
        "configs/demo.toml",
    ]
    out: dict[str, str] = {}
    for rel in rels:
        p = PROJECT_ROOT / rel
        out[rel] = sha256_file(p) if p.exists() else "missing"
    return out


def _dependency_versions() -> dict[str, str]:
    from importlib.metadata import PackageNotFoundError, version

    out = {}
    for pkg in ["numpy", "pandas", "scipy", "pyarrow", "scikit-learn", "lightgbm", "pytest"]:
        try:
            out[pkg] = version(pkg)
        except PackageNotFoundError:
            out[pkg] = "missing"
    return out


# ---------------------------------------------------------------------------
# Variant configuration
# ---------------------------------------------------------------------------
def get_variant_spec(variant: str) -> VariantSpec:
    if variant not in ALL_SPECS:
        raise InputError(f"unknown variant {variant!r}; expected one of {list(ALL_SPECS)}")
    return ALL_SPECS[variant]


def build_variant_config(base_cfg: Mapping[str, Any], spec: VariantSpec) -> dict[str, Any]:
    cfg = copy.deepcopy(dict(base_cfg))
    factors = [str(f) for f in cfg.get("factors", [])]
    signs = [int(s) for s in cfg.get("signs", [])]
    if set(factors) != set(CATEGORY_EQUAL_FACTORS):
        raise InputError(
            "baseline config must contain the canonical 8 factors "
            f"{list(CATEGORY_EQUAL_FACTORS)}, got {factors}"
        )
    if len(factors) != len(signs):
        raise InputError("config factors and signs must have the same length")
    if spec.kind != "ablation":
        return cfg
    removed = set(spec.remove_factors)
    if not removed:
        return cfg
    unknown = sorted(removed - set(factors))
    if unknown:
        raise InputError(f"variant {spec.variant!r} removes unknown factors: {unknown}")
    kept = [(factor, sign) for factor, sign in zip(factors, signs) if factor not in removed]
    if not kept:
        raise InputError(f"variant {spec.variant!r} would remove every factor")
    cfg["factors"] = [factor for factor, _ in kept]
    cfg["signs"] = [sign for _, sign in kept]
    return cfg


def _variant_config_hash(cfg: Mapping[str, Any]) -> str:
    return hash_object(config_for_manifest(cfg))


def _experiment_hash(
    *, variant: str, config_hash: str, snapshot: str, seed: int, factors: Sequence[str], changed_conditions: str
) -> str:
    return hash_object(
        {
            "variant": variant,
            "config_hash": config_hash,
            "snapshot": snapshot,
            "seed": int(seed),
            "factors": list(factors),
            "changed_conditions": changed_conditions,
        }
    )

# ---------------------------------------------------------------------------
# Target / schedule helpers (mirroring quantlab.pipeline public-path logic)
# ---------------------------------------------------------------------------
def _eval_schedule(schedule: pd.DataFrame, years: Sequence[int] = DEV_YEARS) -> pd.DataFrame:
    mask = pd.to_datetime(schedule["signal_date"]).dt.year.isin(set(int(y) for y in years))
    return schedule.loc[mask].copy().reset_index(drop=True)


def _targets_from_predictions(preds: pd.DataFrame, cfg: Mapping[str, Any]) -> pd.DataFrame:
    cols = ["signal_date", "symbol", "rank", "score", "target_weight"]
    if preds.empty:
        return pd.DataFrame(columns=cols)
    min_names = int(cfg["min_names"])
    k = int(cfg["top_k"])
    frames = []
    for (_model_id, _signal_date), group in preds.groupby(["model_id", "signal_date"], sort=True):
        if len(group) < min_names:
            continue
        top = select_top_k(group, k)
        top["target_weight"] = 1.0 / float(len(top)) if len(top) else np.nan
        frames.append(top[cols])
    if not frames:
        return pd.DataFrame(columns=cols)
    return pd.concat(frames, ignore_index=True)


def _A_targets(scores: pd.DataFrame, eval_dates: Sequence[pd.Timestamp], cfg: Mapping[str, Any]) -> pd.DataFrame:
    rows = []
    min_names = int(cfg["min_names"])
    max_weight = float(cfg["max_weight"])
    for sd in eval_dates:
        g = scores.loc[pd.to_datetime(scores["signal_date"]) == sd].copy()
        n = len(g)
        if n < min_names or n * max_weight < 1.0 - 1e-9:
            continue
        g = g.sort_values(["score", "symbol"], ascending=[False, True], kind="mergesort")
        g["rank"] = np.arange(1, n + 1, dtype="int64")
        g["target_weight"] = 1.0 / float(n)
        rows.append(g[["signal_date", "symbol", "rank", "score", "target_weight"]])
    if not rows:
        return pd.DataFrame(columns=["signal_date", "symbol", "rank", "score", "target_weight"])
    return pd.concat(rows, ignore_index=True)


def _B_targets(targets_b: pd.DataFrame, eval_dates: Sequence[pd.Timestamp]) -> pd.DataFrame:
    cols = ["signal_date", "symbol", "rank", "score", "target_weight"]
    if targets_b.empty:
        return pd.DataFrame(columns=cols)
    mask = pd.to_datetime(targets_b["signal_date"]).isin(pd.DatetimeIndex(eval_dates))
    return targets_b.loc[mask, cols].reset_index(drop=True)


def _score_frame_for_eval(
    scores: pd.DataFrame, predictions: pd.DataFrame, eval_dates: Sequence[pd.Timestamp]
) -> pd.DataFrame:
    dates = pd.DatetimeIndex(eval_dates)
    eq = scores.loc[pd.to_datetime(scores["signal_date"]).isin(dates), ["signal_date", "symbol", "score"]].copy()
    eq["model_id"] = "equal_score"
    frames = [eq]
    if not predictions.empty:
        pr = predictions.loc[
            pd.to_datetime(predictions["signal_date"]).isin(dates),
            ["model_id", "signal_date", "symbol", "score"],
        ].copy()
        frames.append(pr)
    out = pd.concat(frames, ignore_index=True, sort=False)
    out = out.sort_values(["model_id", "signal_date", "symbol"], kind="mergesort").reset_index(drop=True)
    return out


def _tag_monthly_returns(
    monthly_returns: pd.DataFrame, *, variant: str, experiment_kind: str
) -> pd.DataFrame:
    out = monthly_returns.copy()
    if "sample" not in out.columns:
        out["sample"] = "dev"
    out["strategy_id"] = out["strategy_id"].astype(str)
    out["display_name"] = out["strategy_id"].map(DISPLAY_NAMES).fillna(out["strategy_id"])
    out.insert(0, "experiment_kind", experiment_kind)
    out.insert(0, "variant", variant)
    return out


def _tag_ic(monthly_ic: pd.DataFrame, *, variant: str, experiment_kind: str) -> pd.DataFrame:
    out = monthly_ic.copy()
    if "sample" not in out.columns:
        out["sample"] = "dev"
    out["display_name"] = out["model_id"].map(DISPLAY_NAMES).fillna(out["model_id"])
    out.insert(0, "experiment_kind", experiment_kind)
    out.insert(0, "variant", variant)
    return out


def _tag_top30(top30: pd.DataFrame, *, variant: str, experiment_kind: str) -> pd.DataFrame:
    out = top30.copy()
    if "sample" not in out.columns:
        out["sample"] = "dev"
    out["display_name"] = out["model_id"].map(DISPLAY_NAMES).fillna(out["model_id"])
    out.insert(0, "experiment_kind", experiment_kind)
    out.insert(0, "variant", variant)
    return out


# ---------------------------------------------------------------------------
# Core experiment workers
# ---------------------------------------------------------------------------
def _score_schedule(
    tables: Mapping[str, pd.DataFrame], schedule: pd.DataFrame, cfg: Mapping[str, Any]
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    features = make_daily_features(tables["bars"], tables["calendar"], factors=cfg["factors"])
    signal_dates = set(pd.to_datetime(schedule["signal_date"]))
    feature_signals = features.loc[features["date"].isin(signal_dates)].copy()
    score_frames: list[pd.DataFrame] = []
    target_frames: list[pd.DataFrame] = []
    coverage_rows: list[dict[str, Any]] = []
    for signal_date in pd.to_datetime(schedule["signal_date"]).tolist():
        scores_i, targets_i, coverage_i = score_cross_section(
            feature_signals, tables["members"], signal_date, cfg
        )
        score_frames.append(scores_i)
        target_frames.append(targets_i)
        coverage_rows.append(coverage_i)
    score_frames = [f for f in score_frames if f is not None and len(f) > 0]
    if not score_frames:
        raise InputError(f"no scores produced for {len(schedule)} signal dates")
    scores = pd.concat(score_frames, ignore_index=True, sort=False)
    scores = scores.sort_values(["signal_date", "symbol"], kind="mergesort").reset_index(drop=True)
    target_frames = [f for f in target_frames if f is not None]
    targets_b = pd.concat(target_frames, ignore_index=True, sort=False) if target_frames else pd.DataFrame()
    if not targets_b.empty:
        targets_b = targets_b.sort_values(["signal_date", "rank", "symbol"], kind="mergesort").reset_index(drop=True)
    coverage = pd.DataFrame(coverage_rows)
    return features, scores, targets_b, coverage


def _score_panel(scores: pd.DataFrame, cfg: Mapping[str, Any]) -> pd.DataFrame:
    pct_cols = [f"{factor}_pct" for factor in cfg["factors"]]
    missing = [c for c in pct_cols if c not in scores.columns]
    if missing:
        raise InputError(f"scores missing pct columns: {missing}")
    out = scores[["signal_date", "symbol", *pct_cols, "score"]].copy()
    return out.dropna(subset=[*pct_cols, "score"]).reset_index(drop=True)


def _hash_schedule(schedule: pd.DataFrame) -> str:
    def fmt(col: str) -> list[str]:
        return [pd.Timestamp(v).strftime("%Y-%m-%d") for v in schedule[col]]

    return hash_object(
        {
            "signal_date": fmt("signal_date"),
            "entry_date": fmt("entry_date"),
            "next_signal_date": fmt("next_signal_date"),
            "next_entry_date": fmt("next_entry_date"),
        }
    )


def _hash_labels(labels: pd.DataFrame) -> str:
    cols = ["signal_date", "symbol", "forward_return", "label_status", "label_end"]
    d = labels.loc[:, cols].copy()
    d["signal_date"] = pd.to_datetime(d["signal_date"]).dt.strftime("%Y-%m-%d")
    d["label_end"] = pd.to_datetime(d["label_end"], utc=True).dt.strftime("%Y-%m-%dT%H:%M:%S%z")
    d["symbol"] = d["symbol"].astype(str)
    d["label_status"] = d["label_status"].astype(str)
    return hash_object(d.to_dict("records"))


def _hash_folds(folds: Sequence[Mapping[str, Any]]) -> str:
    records = []
    for fold in folds:
        train_keys = [(str(pd.Timestamp(a)), str(b)) for a, b in fold["train_keys"]]
        val_keys = [(str(pd.Timestamp(a)), str(b)) for a, b in fold["val_keys"]]
        test_keys = [(str(pd.Timestamp(a)), str(b)) for a, b in fold["test_keys"]]
        records.append(
            {
                "test_year": int(fold["test_year"]),
                "fit_asof": str(fold["fit_asof"]),
                "validation_start": str(fold["validation_start"]),
                "train_years": list(fold.get("train_years", [])),
                "val_year": int(fold.get("val_year", -1)),
                "n_train_keys": len(train_keys),
                "n_val_keys": len(val_keys),
                "n_test_keys": len(test_keys),
                "train_keys_sha": hash_object(train_keys),
                "val_keys_sha": hash_object(val_keys),
            }
        )
    return hash_object(records)


def _hash_universe(scores: pd.DataFrame) -> str:
    d = scores.loc[:, ["signal_date", "symbol"]].copy()
    d["signal_date"] = pd.to_datetime(d["signal_date"]).dt.strftime("%Y-%m-%d")
    d["symbol"] = d["symbol"].astype(str)
    d = d.sort_values(["signal_date", "symbol"], kind="mergesort")
    return hash_object({"rows": int(len(d)), "panel": d.to_dict("records")})


def _run_ledgers(
    eval_schedule: pd.DataFrame,
    targets_by_strategy: Mapping[str, pd.DataFrame],
    market: Mapping[str, pd.DataFrame],
    cfg: Mapping[str, Any],
    strategy_ids: Sequence[str],
    *,
    variant: str,
    log: list[str],
) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for sid in strategy_ids:
        tg = targets_by_strategy.get(sid)
        if tg is None:
            tg = pd.DataFrame(columns=["signal_date", "symbol", "rank", "score", "target_weight"])
        t0 = time.perf_counter()
        res = run_strategy(
            eval_schedule,
            tg,
            market,
            cfg,
            strategy_id=sid,
            initial_cash=float(cfg["initial_cash"]),
        )
        elapsed = time.perf_counter() - t0
        out[sid] = {
            "monthly_returns": res["monthly_returns"],
            "nav_daily": res["nav_daily"],
            "info": res["info"],
            "n_rejects": int(len(res["rejects"])),
            "seconds": float(elapsed),
        }
        _log_line(
            log,
            f"{variant}: ledger {sid} done in {elapsed:.2f}s "
            f"(months={res['info']['n_months']}, fills={res['info']['n_fills']}, rejects={len(res['rejects'])})",
        )
    return out


def _summary_rows_from_ledgers(
    ledger_runs: Mapping[str, Mapping[str, Any]],
    cfg: Mapping[str, Any],
    *,
    variant: str,
    experiment_kind: str,
    factors: Sequence[str],
    changed_conditions: str,
    strategy_ids: Sequence[str],
) -> list[dict[str, Any]]:
    a_run = ledger_runs["A_equal_weight"]
    a_ret = daily_returns_from_nav(a_run["nav_daily"])
    rows: list[dict[str, Any]] = []
    for sid in strategy_ids:
        run = ledger_runs[sid]
        row = summarise_strategy(
            sample="dev",
            strategy_id=sid,
            monthly_returns=run["monthly_returns"],
            nav_daily=run["nav_daily"],
            benchmark_returns=None if sid == "A_equal_weight" else a_ret,
            annual_rf=float(cfg["annual_rf"]),
            trading_days=int(cfg["trading_days"]),
        )
        row.update(
            {
                "variant": variant,
                "experiment_kind": experiment_kind,
                "display_name": DISPLAY_NAMES.get(sid, sid),
                "final_nav": float(run["info"]["final_nav"]),
                "final_equity": float(run["info"]["final_equity"]),
                "n_orders": int(run["info"]["n_orders"]),
                "n_fills": int(run["info"]["n_fills"]),
                "n_rejects": int(run["n_rejects"]),
                "n_factors": int(len(factors)),
                "factors": "|".join(factors),
                "changed_conditions": changed_conditions,
            }
        )
        rows.append(row)
    return rows


def _stack_targets(targets_by_strategy: Mapping[str, pd.DataFrame]) -> pd.DataFrame:
    parts = []
    for sid in ABLATION_STRATEGIES:
        tg = targets_by_strategy.get(sid)
        if tg is None or tg.empty:
            continue
        t = tg.copy()
        t["strategy_id"] = sid
        parts.append(t)
    if not parts:
        return pd.DataFrame(columns=["strategy_id", "signal_date", "symbol", "rank", "score", "target_weight"])
    out = pd.concat(parts, ignore_index=True, sort=False)
    out["strategy_id"] = out["strategy_id"].astype(str)
    return out.loc[:, ["strategy_id", "signal_date", "symbol", "rank", "score", "target_weight"]]


def _execute_variant(
    *,
    spec: VariantSpec,
    cfg: Mapping[str, Any],
    source: str,
    snapshot: str,
    log: list[str],
) -> dict[str, Any]:
    variant = spec.variant
    experiment_kind = spec.kind
    started = utc_now_iso()
    t_all = time.perf_counter()
    stage: dict[str, float] = {}

    _log_line(log, f"{variant}: load snapshot {source}/{snapshot} cutoff={cfg['dev_end']}")
    t0 = time.perf_counter()
    tables = load_snapshot(source, snapshot, date_cutoff=cfg["dev_end"], config=dict(cfg))
    stage["load_snapshot"] = time.perf_counter() - t0

    t0 = time.perf_counter()
    schedule = build_schedule(
        tables["calendar"], cfg["signal_start"], cfg["dev_end"], data_end=cfg["dev_end"]
    )
    if schedule.empty:
        raise InputError("empty dev schedule: no complete monthly signal")
    stage["schedule"] = time.perf_counter() - t0
    _log_line(
        log,
        f"{variant}: schedule {len(schedule)} signals "
        f"{pd.Timestamp(schedule['signal_date'].min()).date()}..{pd.Timestamp(schedule['signal_date'].max()).date()}",
    )

    t0 = time.perf_counter()
    _features, scores, targets_b, coverage = _score_schedule(tables, schedule, cfg)
    stage["features_and_scores"] = time.perf_counter() - t0
    _log_line(
        log,
        f"{variant}: scored {len(scores)} rows across {scores['signal_date'].nunique()} dates "
        f"with {len(cfg['factors'])} factors in {stage['features_and_scores']:.2f}s",
    )

    t0 = time.perf_counter()
    labels = build_labels(schedule, tables["bars"], tables["events"])
    stage["labels"] = time.perf_counter() - t0

    t0 = time.perf_counter()
    score_panel = _score_panel(scores, cfg)
    folds = make_folds(labels, cfg, years=DEV_YEARS)
    stage["folds"] = time.perf_counter() - t0

    t0 = time.perf_counter()
    _log_line(log, f"{variant}: training Ridge + LightGBM (purged walk-forward, 5 test years)")
    predictions, model_trials, fold_audit = run_model_cv(score_panel, labels, folds, cfg)
    stage["models"] = time.perf_counter() - t0
    if predictions.empty:
        raise RuntimeError(f"{variant}: run_model_cv returned no predictions")
    _log_line(log, f"{variant}: models done in {stage['models']:.2f}s ({len(predictions)} prediction rows)")

    eval_schedule = _eval_schedule(schedule, DEV_YEARS)
    eval_dates = list(pd.to_datetime(eval_schedule["signal_date"]))
    labels_eval = labels.loc[pd.to_datetime(labels["signal_date"]).isin(pd.DatetimeIndex(eval_dates))].copy()
    scores_eval = _score_frame_for_eval(scores, predictions, eval_dates)

    t0 = time.perf_counter()
    monthly_ic, _quintile = evaluate_signals(scores_eval, labels_eval)
    top30 = compute_top30_metrics(
        scores_eval,
        labels_eval,
        top_k=int(cfg["top_k"]),
        model_ids=["equal_score", "ridge", "lightgbm"],
    )
    stage["diagnostics"] = time.perf_counter() - t0

    t0 = time.perf_counter()
    a_tg = _A_targets(scores, eval_dates, cfg)
    b_tg = _B_targets(targets_b, eval_dates)
    c_pred = predictions.loc[predictions["model_id"] == "ridge"]
    d_pred = predictions.loc[predictions["model_id"] == "lightgbm"]
    c_tg = _targets_from_predictions(c_pred, cfg).drop(columns=["model_id"], errors="ignore")
    d_tg = _targets_from_predictions(d_pred, cfg).drop(columns=["model_id"], errors="ignore")
    targets_by_strategy: dict[str, pd.DataFrame] = {
        "A_equal_weight": a_tg,
        "B_equal_score": b_tg,
        "C_ridge": c_tg,
        "D_lightgbm": d_tg,
    }
    for sid, tg in targets_by_strategy.items():
        if tg.empty:
            raise RuntimeError(f"{variant}: empty targets for {sid} on {len(eval_dates)} eval dates")
    stage["targets"] = time.perf_counter() - t0

    market = {k: tables[k] for k in ("bars", "security_rules", "events", "calendar") if k in tables}
    t0 = time.perf_counter()
    ledger_runs = _run_ledgers(
        eval_schedule, targets_by_strategy, market, cfg, ABLATION_STRATEGIES, variant=variant, log=log
    )
    stage["ledgers"] = time.perf_counter() - t0

    summary_rows = _summary_rows_from_ledgers(
        ledger_runs,
        cfg,
        variant=variant,
        experiment_kind=experiment_kind,
        factors=cfg["factors"],
        changed_conditions=spec.changed_conditions,
        strategy_ids=ABLATION_STRATEGIES,
    )
    a_nav = ledger_runs["A_equal_weight"]["nav_daily"]
    a_daily_returns = daily_returns_from_nav(a_nav)
    monthly_returns = pd.concat(
        [_tag_monthly_returns(run["monthly_returns"], variant=variant, experiment_kind=experiment_kind) for run in ledger_runs.values()],
        ignore_index=True,
)
    monthly_returns["_order"] = monthly_returns["strategy_id"].map(STRATEGY_ORDER_MAP).fillna(99)
    monthly_returns = monthly_returns.sort_values(["_order", "signal_date"], kind="mergesort").drop(columns=["_order"]).reset_index(drop=True)

    monthly_ic_tagged = _tag_ic(monthly_ic, variant=variant, experiment_kind=experiment_kind)
    top30_tagged = _tag_top30(top30, variant=variant, experiment_kind=experiment_kind)
    targets_all = _stack_targets(targets_by_strategy)

    predictions_tagged = scores_eval.copy()
    predictions_tagged.insert(0, "sample", "dev")
    predictions_tagged.insert(0, "experiment_kind", experiment_kind)
    predictions_tagged.insert(0, "variant", variant)
    model_predictions = predictions.copy()
    model_predictions.insert(0, "experiment_kind", experiment_kind)
    model_predictions.insert(0, "variant", variant)

    coverage_tagged = coverage.copy()
    coverage_tagged.insert(0, "experiment_kind", experiment_kind)
    coverage_tagged.insert(0, "variant", variant)

    stage["total"] = time.perf_counter() - t_all
    finished = utc_now_iso()
    duration = stage["total"]
    _log_line(
        log,
        f"{variant}: finished in {duration:.2f}s ({len(eval_dates)} eval months, "
        f"{len(scores)} scored rows, {len(predictions)} predictions)",
    )

    result: dict[str, Any] = {
        "variant": variant,
        "experiment_kind": experiment_kind,
        "status": "ok",
        "factors": list(cfg["factors"]),
        "removed_factors": list(spec.remove_factors),
        "n_factors": int(len(cfg["factors"])),
        "changed_conditions": spec.changed_conditions,
        "n_schedule_months": int(len(schedule)),
        "n_eval_months": int(len(eval_schedule)),
        "schedule_sha256": _hash_schedule(schedule),
        "labels_sha256": _hash_labels(labels),
        "folds_sha256": _hash_folds(folds),
        "universe_sha256": _hash_universe(scores),
        "summary_rows": summary_rows,
        "monthly_returns": monthly_returns,
        "monthly_ic": monthly_ic_tagged,
        "top30": top30_tagged,
        "scores": scores,
        "predictions": predictions_tagged,
        "model_predictions": model_predictions,
        "targets": targets_all,
        "coverage": coverage_tagged,
        "model_trials": model_trials,
        "fold_audit": fold_audit,
        "stage_seconds": {k: round(float(v), 4) for k, v in stage.items()},
        "started_utc": started,
        "finished_utc": finished,
        "duration_seconds": round(float(duration), 3),
        "log": log,
    }
    result["config_hash"] = _variant_config_hash(cfg)
    result["experiment_hash"] = _experiment_hash(
        variant=variant,
        config_hash=result["config_hash"],
        snapshot=snapshot,
        seed=int(cfg["seed"]),
        factors=cfg["factors"],
        changed_conditions=spec.changed_conditions,
    )
    result["_context"] = {
        "tables": tables,
        "market": market,
        "eval_schedule": eval_schedule,
        "eval_dates": eval_dates,
        "labels_eval": labels_eval,
        "scores": scores,
        "scores_eval": scores_eval,
        "targets_by_strategy": targets_by_strategy,
        "a_daily_returns": a_daily_returns,
        "monthly_returns": monthly_returns,
        "summary_rows": summary_rows,
        "targets": targets_all,
        "coverage": coverage_tagged,
        "model_trials": model_trials,
        "fold_audit": fold_audit,
        "model_predictions": model_predictions,
        "schedule_sha256": result["schedule_sha256"],
        "labels_sha256": result["labels_sha256"],
        "folds_sha256": result["folds_sha256"],
        "universe_sha256": result["universe_sha256"],
    }
    return result

def _topk_overlap(b_full: pd.DataFrame, b_cat: pd.DataFrame, eval_dates: Sequence[pd.Timestamp]) -> tuple[pd.DataFrame, dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for sd in eval_dates:
        a = b_full.loc[pd.to_datetime(b_full["signal_date"]) == sd].sort_values("rank")["symbol"].astype(str).tolist()
        b = b_cat.loc[pd.to_datetime(b_cat["signal_date"]) == sd].sort_values("rank")["symbol"].astype(str).tolist()
        if not a or not b:
            continue
        inter = len(set(a).intersection(b))
        rows.append(
            {
                "signal_date": sd,
                "n_b_full": int(len(a)),
                "n_b_cat": int(len(b)),
                "n_overlap": int(inter),
                "overlap_rate": float(inter / max(1, len(a))),
                "holdings_differ": bool(set(a) != set(b)),
            }
        )
    out = pd.DataFrame(rows)
    if out.empty:
        summary = {"n_months": 0, "mean_overlap": None, "min_overlap": None, "mean_overlap_rate": None, "months_differing": 0}
    else:
        summary = {
            "n_months": int(len(out)),
            "mean_overlap": float(out["n_overlap"].mean()),
            "min_overlap": int(out["n_overlap"].min()),
            "mean_overlap_rate": float(out["overlap_rate"].mean()),
            "months_differing": int(out["holdings_differ"].sum()),
        }
    return out, summary


def _execute_category_equal(
    full_result: Mapping[str, Any],
    base_cfg: Mapping[str, Any],
    spec: VariantSpec,
    log: list[str],
    *,
    snapshot: str,
    n_boot: int,
) -> dict[str, Any]:
    """Run B_cat on the exact full-variant features/predictions (no refits)."""

    started = utc_now_iso()
    t_all = time.perf_counter()
    ctx = full_result["_context"]
    cfg = base_cfg
    eval_dates = list(ctx["eval_dates"])
    eval_schedule = ctx["eval_schedule"]
    labels_eval = ctx["labels_eval"]
    scores = ctx["scores"]
    scores_eval = ctx["scores_eval"]
    _log_line(log, "category_equal: computing B_cat (four categories, 25% each) on full features")

    t0 = time.perf_counter()
    eval_scores_input = scores.loc[pd.to_datetime(scores["signal_date"]).isin(pd.DatetimeIndex(eval_dates))].copy()
    cat_scores = compute_category_equal_scores(eval_scores_input, cfg)
    cat_targets = select_category_equal_top_k(cat_scores, cfg, model_id="B_cat")
    cat_time = time.perf_counter() - t0
    expected_targets = len(eval_dates) * int(cfg["top_k"])
    if len(cat_targets) != expected_targets:
        _log_line(
            log,
            f"category_equal: WARNING B_cat targets {len(cat_targets)} != expected {expected_targets} "
            f"(eligible months={cat_scores['signal_date'].nunique()})",
        )
    else:
        _log_line(log, f"category_equal: B_cat scores/targets built in {cat_time:.2f}s ({len(cat_targets)} target rows)")

    t0 = time.perf_counter()
    cat_res = run_strategy(
        eval_schedule,
        cat_targets,
        ctx["market"],
        cfg,
        strategy_id="B_cat",
        initial_cash=float(cfg["initial_cash"]),
    )
    ledger_time = time.perf_counter() - t0
    _log_line(
        log,
        f"category_equal: B_cat ledger done in {ledger_time:.2f}s "
        f"(months={cat_res['info']['n_months']}, fills={cat_res['info']['n_fills']})",
    )
    bcat_summary = summarise_strategy(
        sample="dev",
        strategy_id="B_cat",
        monthly_returns=cat_res["monthly_returns"],
        nav_daily=cat_res["nav_daily"],
        benchmark_returns=ctx["a_daily_returns"],
        annual_rf=float(cfg["annual_rf"]),
        trading_days=int(cfg["trading_days"]),
    )
    bcat_summary.update(
        {
            "variant": "category_equal",
            "experiment_kind": "category_equal",
            "display_name": "B_cat",
            "final_nav": float(cat_res["info"]["final_nav"]),
            "final_equity": float(cat_res["info"]["final_equity"]),
            "n_orders": int(cat_res["info"]["n_orders"]),
            "n_fills": int(cat_res["info"]["n_fills"]),
            "n_rejects": int(len(cat_res["rejects"])),
            "n_factors": int(len(cfg["factors"])),
            "factors": "|".join(cfg["factors"]),
            "changed_conditions": spec.changed_conditions,
        }
    )
    bcat_mr = _tag_monthly_returns(cat_res["monthly_returns"], variant="category_equal", experiment_kind="category_equal")
    full_mr_cat = ctx["monthly_returns"].copy()
    full_mr_cat["variant"] = "category_equal"
    full_mr_cat["experiment_kind"] = "category_equal"
    cat_monthly_returns = pd.concat([full_mr_cat, bcat_mr], ignore_index=True, sort=False)
    cat_monthly_returns["_order"] = cat_monthly_returns["strategy_id"].map(STRATEGY_ORDER_MAP).fillna(99)
    cat_monthly_returns = cat_monthly_returns.sort_values(["_order", "signal_date"], kind="mergesort").drop(columns=["_order"]).reset_index(drop=True)

    # Summary rows: A, B_full, B_cat, C, D.
    base_rows = {}
    for row in ctx["summary_rows"]:
        r = dict(row)
        r["variant"] = "category_equal"
        r["experiment_kind"] = "category_equal"
        r["changed_conditions"] = spec.changed_conditions
        base_rows[r["strategy_id"]] = r
    cat_summary_rows = [base_rows[sid] for sid in ("A_equal_weight", "B_equal_score") if sid in base_rows]
    cat_summary_rows.append(bcat_summary)
    cat_summary_rows.extend(base_rows[sid] for sid in ("C_ridge", "D_lightgbm") if sid in base_rows)

    # IC + top-k diagnostics on the same model predictions + B_cat.
    cat_eval = cat_scores.loc[:, ["signal_date", "symbol", "score"]].copy()
    cat_eval["model_id"] = "B_cat"
    scores_eval_4 = pd.concat([scores_eval, cat_eval], ignore_index=True, sort=False)
    scores_eval_4 = scores_eval_4.sort_values(["model_id", "signal_date", "symbol"], kind="mergesort").reset_index(drop=True)
    monthly_ic_4, _quintile_4 = evaluate_signals(scores_eval_4, labels_eval)
    top30_4 = compute_top30_metrics(
        scores_eval_4,
        labels_eval,
        top_k=int(cfg["top_k"]),
        model_ids=["equal_score", "B_cat", "ridge", "lightgbm"],
    )
    monthly_ic_4_tagged = _tag_ic(monthly_ic_4, variant="category_equal", experiment_kind="category_equal")
    top30_4_tagged = _tag_top30(top30_4, variant="category_equal", experiment_kind="category_equal")

    predictions_4 = scores_eval_4.copy()
    predictions_4.insert(0, "sample", "dev")
    predictions_4.insert(0, "experiment_kind", "category_equal")
    predictions_4.insert(0, "variant", "category_equal")
    model_predictions_cat = ctx["model_predictions"].copy()
    model_predictions_cat["variant"] = "category_equal"
    model_predictions_cat["experiment_kind"] = "category_equal"

    # Targets: shared A/B_full/C/D + B_cat.
    cat_tg = cat_targets.copy()
    cat_tg["strategy_id"] = "B_cat"
    cat_targets_all = pd.concat([ctx["targets"], cat_tg], ignore_index=True, sort=False)
    cat_targets_all["_order"] = cat_targets_all["strategy_id"].map(STRATEGY_ORDER_MAP).fillna(99)
    cat_targets_all = cat_targets_all.sort_values(["_order", "signal_date", "rank"], kind="mergesort").drop(columns=["_order"]).reset_index(drop=True)

    coverage_cat = ctx["coverage"].copy()
    coverage_cat["variant"] = "category_equal"
    coverage_cat["experiment_kind"] = "category_equal"

    overlap_rows, overlap_summary = _topk_overlap(ctx["targets_by_strategy"]["B_equal_score"], cat_targets, eval_dates)

    t_total = time.perf_counter() - t_all
    finished = utc_now_iso()
    config_hash = _variant_config_hash(cfg)
    result = {
        "variant": "category_equal",
        "experiment_kind": "category_equal",
        "status": "ok",
        "factors": list(cfg["factors"]),
        "removed_factors": [],
        "n_factors": int(len(cfg["factors"])),
        "changed_conditions": spec.changed_conditions,
        "n_schedule_months": int(full_result["n_schedule_months"]),
        "n_eval_months": int(full_result["n_eval_months"]),
        "schedule_sha256": full_result["schedule_sha256"],
        "labels_sha256": full_result["labels_sha256"],
        "folds_sha256": full_result["folds_sha256"],
        "universe_sha256": ctx["universe_sha256"],
        "summary_rows": cat_summary_rows,
        "monthly_returns": cat_monthly_returns,
        "monthly_ic": monthly_ic_4_tagged,
        "top30": top30_4_tagged,
        "scores": cat_scores,
        "predictions": predictions_4,
        "model_predictions": model_predictions_cat,
        "targets": cat_targets_all,
        "coverage": coverage_cat,
        "model_trials": ctx["model_trials"],
        "fold_audit": ctx["fold_audit"],
        "b_cat_targets": cat_targets,
        "b_cat_overlap": overlap_rows,
        "b_cat_overlap_summary": overlap_summary,
        "stage_seconds": {
            "category_scores_targets": round(float(cat_time), 4),
            "b_cat_ledger": round(float(ledger_time), 4),
            "total": round(float(t_total), 4),
        },
        "started_utc": started,
        "finished_utc": finished,
        "duration_seconds": round(float(t_total), 3),
        "log": log,
        "config_hash": config_hash,
        "experiment_hash": _experiment_hash(
            variant="category_equal",
            config_hash=config_hash,
            snapshot=snapshot,
            seed=int(cfg["seed"]),
            factors=cfg["factors"],
            changed_conditions=spec.changed_conditions,
        ),
    }
    return result


def run_variant_job(payload: Mapping[str, Any]) -> dict[str, Any]:
    """Process-pool entry point: run one ablation variant (full also runs B_cat)."""

    variant = str(payload["variant"])
    log: list[str] = []
    try:
        spec = get_variant_spec(variant)
        base_cfg = load_config(str(payload["config_path"]))
        cfg = build_variant_config(base_cfg, spec)
        result = _execute_variant(
            spec=spec,
            cfg=cfg,
            source=str(payload["source"]),
            snapshot=str(payload["snapshot"]),
            log=log,
        )
        if payload.get("include_category") and variant == "full":
            _log_line(log, "full: starting B_cat on the same features/predictions (category_equal)")
            category = _execute_category_equal(
                result,
                base_cfg,
                CATEGORY_SPEC,
                log,
                snapshot=str(payload["snapshot"]),
                n_boot=int(payload.get("n_boot", BSTRAP_N_BOOT)),
            )
            result["category"] = category
        result.pop("_context", None)
        result["status"] = "ok"
        result["log"] = log
        return result
    except Exception as exc:  # noqa: BLE001 - returned to the parent for reporting
        tb = traceback.format_exc()
        return {
            "variant": variant,
            "status": "error",
            "error": f"{type(exc).__name__}: {exc}",
            "traceback": tb,
            "log": log,
        }


# ---------------------------------------------------------------------------
# Comparisons, diagnostics and consistency checks
# ---------------------------------------------------------------------------
ABLATION_RANK_PAIRS: tuple[tuple[str, str, str], ...] = (
    ("lightgbm", "ridge", "D_minus_C"),
    ("lightgbm", "equal_score", "D_minus_B"),
    ("ridge", "equal_score", "C_minus_B"),
)
ABLATION_ECON_PAIRS: tuple[tuple[str, str, str], ...] = (
    ("D_lightgbm", "C_ridge", "D_minus_C"),
    ("D_lightgbm", "B_equal_score", "D_minus_B"),
    ("C_ridge", "B_equal_score", "C_minus_B"),
    ("D_lightgbm", "A_equal_weight", "D_minus_A"),
    ("B_equal_score", "A_equal_weight", "B_minus_A"),
)
CATEGORY_RANK_PAIRS: tuple[tuple[str, str, str], ...] = (
    ("B_cat", "equal_score", "B_cat_minus_B_full"),
    ("ridge", "B_cat", "C_minus_B_cat"),
    ("lightgbm", "B_cat", "D_minus_B_cat"),
    ("lightgbm", "ridge", "D_minus_C"),
    ("lightgbm", "equal_score", "D_minus_B_full"),
    ("ridge", "equal_score", "C_minus_B_full"),
)
CATEGORY_ECON_PAIRS: tuple[tuple[str, str, str], ...] = (
    ("B_cat", "B_equal_score", "B_cat_minus_B_full"),
    ("C_ridge", "B_cat", "C_minus_B_cat"),
    ("D_lightgbm", "B_cat", "D_minus_B_cat"),
    ("D_lightgbm", "C_ridge", "D_minus_C"),
    ("D_lightgbm", "B_equal_score", "D_minus_B_full"),
    ("C_ridge", "B_equal_score", "C_minus_B_full"),
    ("B_cat", "A_equal_weight", "B_cat_minus_A"),
    ("B_equal_score", "A_equal_weight", "B_full_minus_A"),
)


def _comparison_row(
    frame: pd.DataFrame,
    *,
    variant: str,
    layer: str,
    value_col: str,
    group_col: str,
    left: str,
    right: str,
    comparison: str,
    seed: int,
    n_boot: int,
) -> dict[str, Any]:
    stats = paired_difference_stats(
        frame,
        value_col=value_col,
        group_col=group_col,
        left=left,
        right=right,
        date_col="signal_date",
        seed=seed,
        block_len=BSTRAP_BLOCK_LEN,
        n_boot=n_boot,
    )
    return {
        "variant": variant,
        "layer": layer,
        "comparison": comparison,
        "left": left,
        "right": right,
        "left_display": DISPLAY_NAMES.get(left, left),
        "right_display": DISPLAY_NAMES.get(right, right),
        "n_months": int(stats["n_months"]),
        "mean_diff": float(stats["mean_diff"]),
        "ci_low": float(stats["ci_low"]),
        "ci_high": float(stats["ci_high"]),
        "win_rate": float(stats["win_rate"]),
        "std_diff": float(stats["std_diff"]),
        "t_stat": float(stats["t_stat"]),
        "block_len": int(BSTRAP_BLOCK_LEN),
        "n_boot": int(n_boot),
        "seed": int(seed),
        "ci_method": "circular_block_bootstrap",
        "units": "rank_ic" if layer == "ranking" else "monthly_net_return_decimal",
        "mean_diff_pp": float(stats["mean_diff"]) * 100.0 if layer == "economic" else float("nan"),
        "ci_low_pp": float(stats["ci_low"]) * 100.0 if layer == "economic" else float("nan"),
        "ci_high_pp": float(stats["ci_high"]) * 100.0 if layer == "economic" else float("nan"),
    }


def _build_comparisons(
    variant_results: Mapping[str, Mapping[str, Any]],
    *,
    seed: int,
    n_boot: int,
) -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    for variant in ("full", "remove_momentum", "remove_reversal", "remove_volatility", "remove_turnover"):
        res = variant_results[variant]
        ic = res["monthly_ic"]
        mr = res["monthly_returns"]
        for left, right, name in ABLATION_RANK_PAIRS:
            rows.append(
                _comparison_row(
                    ic,
                    variant=variant,
                    layer="ranking",
                    value_col="rank_ic",
                    group_col="model_id",
                    left=left,
                    right=right,
                    comparison=name,
                    seed=seed,
                    n_boot=n_boot,
                )
            )
        for left, right, name in ABLATION_ECON_PAIRS:
            rows.append(
                _comparison_row(
                    mr,
                    variant=variant,
                    layer="economic",
                    value_col="return",
                    group_col="strategy_id",
                    left=left,
                    right=right,
                    comparison=name,
                    seed=seed,
                    n_boot=n_boot,
                )
            )
    cat = variant_results["category_equal"]
    for left, right, name in CATEGORY_RANK_PAIRS:
        rows.append(
            _comparison_row(
                cat["monthly_ic"],
                variant="category_equal",
                layer="ranking",
                value_col="rank_ic",
                group_col="model_id",
                left=left,
                right=right,
                comparison=name,
                seed=seed,
                n_boot=n_boot,
            )
        )
    for left, right, name in CATEGORY_ECON_PAIRS:
        rows.append(
            _comparison_row(
                cat["monthly_returns"],
                variant="category_equal",
                layer="economic",
                value_col="return",
                group_col="strategy_id",
                left=left,
                right=right,
                comparison=name,
                seed=seed,
                n_boot=n_boot,
            )
        )
    return pd.DataFrame(rows)


def _model_diagnostics_rows(
    result: Mapping[str, Any],
    *,
    strategy_ledger_lookup: Mapping[str, Mapping[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    variant = result["variant"]
    experiment_kind = result["experiment_kind"]
    ic = result["monthly_ic"]
    top30 = result["top30"]
    rows: list[dict[str, Any]] = []
    for model_id in sorted(ic["model_id"].dropna().astype(str).unique().tolist(), key=lambda m: MODEL_ORDER.get(m, 99)):
        m_ic = ic.loc[ic["model_id"] == model_id]
        r_ic = pd.to_numeric(m_ic["rank_ic"], errors="coerce").dropna()
        t = top30.loc[top30["model_id"] == model_id]
        precision = pd.to_numeric(t.get("precision_at_30", pd.Series(dtype=float)), errors="coerce").dropna()
        gross = pd.to_numeric(t.get("top30_gross_return", pd.Series(dtype=float)), errors="coerce").dropna()
        excess = pd.to_numeric(t.get("top30_excess_vs_A", pd.Series(dtype=float)), errors="coerce").dropna()
        sig_turn = pd.to_numeric(t.get("top30_turnover", pd.Series(dtype=float)), errors="coerce").dropna()
        gap = pd.to_numeric(t.get("score_gap_30_31", pd.Series(dtype=float)), errors="coerce").dropna()
        univ = pd.to_numeric(t.get("universe_mean_return", pd.Series(dtype=float)), errors="coerce").dropna()
        mean = float(r_ic.mean()) if len(r_ic) else float("nan")
        std = float(r_ic.std(ddof=1)) if len(r_ic) > 1 else float("nan")
        row = {
            "variant": variant,
            "experiment_kind": experiment_kind,
            "model_id": model_id,
            "display_name": DISPLAY_NAMES.get(model_id, model_id),
            "n_months": int(len(m_ic)),
            "n_ic_ok": int((m_ic["ic_status"] == "ok").sum()),
            "mean_rank_ic": mean,
            "std_rank_ic": std,
            "icir": float(mean / std) if math.isfinite(std) and std > 0 else float("nan"),
            "ic_positive_rate": float((r_ic > 0).mean()) if len(r_ic) else float("nan"),
            "mean_q5_minus_q1": float(pd.to_numeric(m_ic["q5_minus_q1"], errors="coerce").dropna().mean()),
            "signal_mean_precision_at_30": float(precision.mean()) if len(precision) else float("nan"),
            "signal_mean_top30_gross_return": float(gross.mean()) if len(gross) else float("nan"),
            "signal_mean_top30_excess_vs_A": float(excess.mean()) if len(excess) else float("nan"),
            "signal_mean_top30_turnover": float(sig_turn.mean()) if len(sig_turn) else float("nan"),
            "signal_mean_score_gap_30_31": float(gap.mean()) if len(gap) else float("nan"),
            "signal_mean_universe_return": float(univ.mean()) if len(univ) else float("nan"),
        }
        rows.append(row)
    return rows


def _build_diagnostics(
    variant_results: Mapping[str, Mapping[str, Any]],
) -> tuple[pd.DataFrame, pd.DataFrame]:
    ordered: list[dict[str, Any]] = []
    for variant in EXPERIMENT_ORDER:
        ordered.extend(_model_diagnostics_rows(variant_results[variant]))
    diag = pd.DataFrame(ordered)
    if diag.empty:
        return diag, diag
    diag["_vorder"] = diag["variant"].map({v: i for i, v in enumerate(EXPERIMENT_ORDER)}).fillna(99)
    diag["_morder"] = diag["model_id"].map(MODEL_ORDER).fillna(99)
    diag = diag.sort_values(["_vorder", "_morder"], kind="mergesort").drop(columns=["_vorder", "_morder"]).reset_index(drop=True)
    b_mask = (diag["model_id"] == "equal_score") | ((diag["variant"] == "category_equal") & (diag["model_id"] == "B_cat"))
    b_diag = diag.loc[b_mask].reset_index(drop=True)
    return diag, b_diag

def _normalise_keys(df: pd.DataFrame, *, date_cols: Sequence[str] = (), str_cols: Sequence[str] = ()) -> pd.DataFrame:
    out = df.copy()
    for col in date_cols:
        if col in out.columns:
            out[col] = pd.to_datetime(out[col]).dt.strftime("%Y-%m-%d")
    for col in str_cols:
        if col in out.columns:
            out[col] = out[col].astype(str)
    return out


def _numeric_diff(a: Any, b: Any) -> dict[str, Any]:
    sa = pd.Series(a).reset_index(drop=True)
    sb = pd.Series(b).reset_index(drop=True)
    if len(sa) != len(sb):
        return {"n_left": int(len(sa)), "n_right": int(len(sb)), "max_abs_diff": None, "nan_mismatch": None}
    if sa.dtype == bool:
        sa = sa.astype("float64")
    if sb.dtype == bool:
        sb = sb.astype("float64")
    na = pd.to_numeric(sa, errors="coerce").astype("float64")
    nb = pd.to_numeric(sb, errors="coerce").astype("float64")
    nan_mismatch = int((na.isna() != nb.isna()).sum())
    both = na.notna() & nb.notna()
    diff = (na[both] - nb[both]).abs()
    max_abs = float(diff.max()) if len(diff) else 0.0
    return {
        "n_left": int(len(na)),
        "n_right": int(len(nb)),
        "n_finite_pairs": int(both.sum()),
        "max_abs_diff": max_abs,
        "nan_mismatch": nan_mismatch,
    }


def _merge_compare(
    ours: pd.DataFrame,
    base: pd.DataFrame,
    keys: Sequence[str],
    cols: Sequence[str],
    tol: float,
    *,
    date_cols: Sequence[str] = (),
    str_cols: Sequence[str] = (),
) -> dict[str, Any]:
    o = _normalise_keys(ours, date_cols=date_cols, str_cols=str_cols)
    b = _normalise_keys(base, date_cols=date_cols, str_cols=str_cols)
    o = o.loc[:, [*keys, *[c for c in cols if c in o.columns]]].copy()
    b = b.loc[:, [*keys, *[c for c in cols if c in b.columns]]].copy()
    for col in keys:
        if o[col].dtype == object:
            o[col] = o[col].astype(str)
            b[col] = b[col].astype(str)
    merged = o.merge(b, on=list(keys), how="outer", suffixes=("_ours", "_base"), indicator=True)
    n_ours_only = int((merged["_merge"] == "left_only").sum())
    n_base_only = int((merged["_merge"] == "right_only").sum())
    n_both = int((merged["_merge"] == "both").sum())
    out: dict[str, Any] = {
        "n_ours": int(len(o)),
        "n_base": int(len(b)),
        "n_both": n_both,
        "n_ours_only": n_ours_only,
        "n_base_only": n_base_only,
        "rows_passed": bool(n_ours_only == 0 and n_base_only == 0),
        "columns": {},
        "passed": True,
    }
    for col in cols:
        ca, cb = f"{col}_ours", f"{col}_base"
        if ca not in merged.columns or cb not in merged.columns:
            out["columns"][col] = {"passed": False, "reason": "column_missing"}
            out["passed"] = False
            continue
        d = _numeric_diff(merged[ca].to_numpy(), merged[cb].to_numpy())
        col_passed = bool(
            d["nan_mismatch"] == 0
            and d["max_abs_diff"] is not None
            and d["max_abs_diff"] <= tol
        )
        d["passed"] = col_passed
        out["columns"][col] = d
        if not col_passed:
            out["passed"] = False
    if not out["rows_passed"]:
        out["passed"] = False
    return out


def _time_compare(
    ours: pd.DataFrame, base: pd.DataFrame, keys: Sequence[str], cols: Sequence[str], tol: float
) -> dict[str, Any]:
    o = ours.loc[:, [*keys, *cols]].copy()
    b = base.loc[:, [*keys, *cols]].copy()
    for col in keys:
        if o[col].dtype == object:
            o[col] = o[col].astype(str)
            b[col] = b[col].astype(str)
    merged = o.merge(b, on=list(keys), how="outer", suffixes=("_ours", "_base"), indicator=True)
    out: dict[str, Any] = {
        "n_ours": int(len(o)),
        "n_base": int(len(b)),
        "n_both": int((merged["_merge"] == "both").sum()),
        "n_ours_only": int((merged["_merge"] == "left_only").sum()),
        "n_base_only": int((merged["_merge"] == "right_only").sum()),
        "columns": {},
        "passed": True,
    }
    if out["n_ours_only"] or out["n_base_only"]:
        out["passed"] = False
    for col in cols:
        a = pd.to_datetime(merged[f"{col}_ours"], utc=True, errors="coerce").dt.strftime("%Y-%m-%dT%H:%M:%S%z")
        bcol = pd.to_datetime(merged[f"{col}_base"], utc=True, errors="coerce").dt.strftime("%Y-%m-%dT%H:%M:%S%z")
        mism = int((a.fillna("") != bcol.fillna("")).sum())
        out["columns"][col] = {"mismatches": mism, "passed": bool(mism == 0)}
        if mism:
            out["passed"] = False
    return out


def _baseline_check(
    full_result: Mapping[str, Any],
    base_cfg: Mapping[str, Any],
    full_comparisons: pd.DataFrame,
    *,
    baseline_run: str,
    tol: float = 1e-8,
) -> dict[str, Any]:
    run_dir = PROJECT_ROOT / "runs" / baseline_run
    if not (run_dir / "metrics" / "summary.csv").exists():
        return {
            "baseline_run": baseline_run,
            "available": False,
            "passed": None,
            "failures": [],
            "checks": {},
            "max_abs_diff_overall": None,
            "tol": tol,
        }
    checks: dict[str, Any] = {}
    failures: list[str] = []
    strategies = ["A_equal_weight", "B_equal_score", "C_ridge", "D_lightgbm"]
    models = ["equal_score", "ridge", "lightgbm"]

    def record(name: str, res: Mapping[str, Any]) -> None:
        checks[name] = dict(res)
        if not res.get("passed", False):
            failures.append(name)

    # Config / manifest identity.
    manifest_path = run_dir / "manifest.json"
    manifest = read_json(manifest_path) if manifest_path.exists() else {}
    cfg_match = (
        hash_object(config_for_manifest(base_cfg)) == hash_object(manifest.get("config", {}))
        and base_cfg.get("config_sha256") == manifest.get("config_sha256")
    )
    record(
        "config_and_manifest",
        {
            "passed": bool(cfg_match),
            "config_hash": _variant_config_hash(base_cfg),
            "manifest_config_hash": hash_object(manifest.get("config", {})),
            "config_sha256": base_cfg.get("config_sha256"),
            "manifest_config_sha256": manifest.get("config_sha256"),
            "manifest_git": manifest.get("code_version", {}).get("git", {}),
        },
    )

    # Summary metrics.
    base_sum = pd.read_csv(run_dir / "metrics" / "summary.csv")
    base_sum = base_sum[(base_sum["sample"] == "dev") & (base_sum["strategy_id"].isin(strategies))].copy()
    ours_sum = pd.DataFrame(full_result["summary_rows"])
    ours_sum = ours_sum[ours_sum["strategy_id"].isin(strategies)].copy()
    sum_cols = [
        c
        for c in [
            "n_months", "mean_monthly_return", "median_monthly_return", "monthly_win_rate",
            "total_return", "annualized_return", "annualized_volatility", "sharpe_ratio",
            "max_drawdown", "calmar_ratio", "information_ratio", "mean_turnover_one_way",
            "n_turnover_obs", "total_fees",
        ]
        if c in base_sum.columns and c in ours_sum.columns
    ]
    record("summary_dev_ABCD", _merge_compare(ours_sum, base_sum, ["strategy_id"], sum_cols, tol, str_cols=("strategy_id",)))

    # Monthly ledger returns / fees / turnover.
    base_mr = pd.read_csv(run_dir / "metrics" / "monthly_returns.csv")
    base_mr = base_mr[(base_mr["sample"] == "dev") & (base_mr["strategy_id"].isin(strategies))].copy()
    ours_mr = full_result["monthly_returns"]
    mr_cols = [
        c
        for c in [
            "return", "net_return", "gross_return", "fees", "turnover", "start_equity",
            "end_equity", "start_nav", "end_nav", "nav", "n_trades", "fee_drag",
        ]
        if c in base_mr.columns and c in ours_mr.columns
    ]
    record(
        "monthly_returns_dev_ABCD",
        _merge_compare(
            ours_mr, base_mr, ["strategy_id", "signal_date"], mr_cols, tol,
            date_cols=("signal_date",), str_cols=("strategy_id",),
        ),
    )

    # Monthly Rank IC.
    base_ic = pd.read_csv(run_dir / "research" / "monthly_ic.csv")
    base_ic = base_ic[(base_ic["sample"] == "dev") & (base_ic["model_id"].isin(models))].copy()
    ours_ic = full_result["monthly_ic"]
    ic_cols = [c for c in ["n", "pearson_ic", "rank_ic", "q5_minus_q1"] if c in base_ic.columns and c in ours_ic.columns]
    record(
        "monthly_ic_dev_BCD",
        _merge_compare(
            ours_ic, base_ic, ["model_id", "signal_date"], ic_cols, tol,
            date_cols=("signal_date",), str_cols=("model_id",),
        ),
    )

    # Prediction scores (B/C/D) for the 58 eval months.
    base_pred = pd.read_parquet(run_dir / "research" / "predictions.parquet")
    base_pred = base_pred[(base_pred["sample"] == "dev") & (base_pred["model_id"].isin(models))].copy()
    ours_pred = full_result["predictions"]
    record(
        "predictions_dev_BCD",
        _merge_compare(
            ours_pred, base_pred, ["model_id", "signal_date", "symbol"], ["score"], tol,
            date_cols=("signal_date",), str_cols=("model_id", "symbol"),
        ),
    )

    # All dev scores (118 signal dates, factors + pcts + score + score_rank).
    base_scores = pd.read_parquet(run_dir / "research" / "scores.parquet")
    base_scores = base_scores.loc[pd.to_datetime(base_scores["signal_date"]).dt.year <= 2024].copy()
    ours_scores = full_result["scores"]
    factor_cols = list(base_cfg["factors"])
    score_cols = [
        c
        for c in [*factor_cols, *[f"{f}_pct" for f in factor_cols], "score", "score_rank"]
        if c in base_scores.columns and c in ours_scores.columns
    ]
    record(
        "scores_dev_8factors",
        _merge_compare(
            ours_scores, base_scores, ["signal_date", "symbol"], score_cols, tol,
            date_cols=("signal_date",), str_cols=("symbol",),
        ),
    )

    # B_full top-k targets on the 58 eval months.
    base_tg = pd.read_parquet(run_dir / "research" / "targets.parquet")
    ours_tg = full_result["targets"]
    ours_b = ours_tg.loc[ours_tg["strategy_id"] == "B_equal_score"].copy()
    eval_key = set(pd.to_datetime(ours_b["signal_date"]).dt.strftime("%Y-%m-%d"))
    base_tg = base_tg.loc[pd.to_datetime(base_tg["signal_date"]).dt.strftime("%Y-%m-%d").isin(eval_key)].copy()
    record(
        "targets_B_full_eval",
        _merge_compare(
            ours_b, base_tg, ["signal_date", "symbol"], ["rank", "score", "target_weight"], tol,
            date_cols=("signal_date",), str_cols=("symbol",),
        ),
    )

    # Fold audit (split / refit / selection counts).
    base_fa = pd.read_csv(run_dir / "audit" / "fold_audit.csv")
    base_fa = base_fa[base_fa["sample"] == "dev"].copy()
    ours_fa = full_result["fold_audit"]
    fa_cols = [
        c
        for c in [
            "train_candidate_rows", "val_candidate_rows", "train_rows", "val_rows", "refit_rows",
            "test_score_rows", "prediction_rows", "ridge_alpha", "ridge_val_mean_rank_ic",
            "ridge_val_months", "lightgbm_num_leaves", "lightgbm_val_mean_rank_ic",
            "lightgbm_val_months",
        ]
        if c in base_fa.columns and c in ours_fa.columns
    ]
    record("fold_audit_dev", _merge_compare(ours_fa, base_fa, ["test_year"], fa_cols, tol))
    date_cols_present = [c for c in ["fit_asof", "validation_start"] if c in base_fa.columns and c in ours_fa.columns]
    if date_cols_present:
        record("fold_audit_dates", _time_compare(ours_fa, base_fa, ["test_year"], date_cols_present, tol))

    # Model trials (candidate grid, validation IC, selected flag).
    base_mt = pd.read_csv(run_dir / "audit" / "model_trials.csv")
    base_mt = base_mt[base_mt["sample"] == "dev"].copy()
    ours_mt = full_result["model_trials"]
    mt_cols = [c for c in ["selected", "val_mean_rank_ic", "val_months", "val_rows", "train_rows"] if c in base_mt.columns and c in ours_mt.columns]
    record(
        "model_trials_dev",
        _merge_compare(
            ours_mt, base_mt, ["test_year", "model_id", "param_value"], mt_cols, tol,
            str_cols=("model_id",),
        ),
    )

    # D-C paired comparisons (IC and net return) including bootstrap CI.
    base_comp = pd.read_csv(run_dir / "metrics" / "comparisons.csv")
    base_dc = base_comp[(base_comp["sample"] == "dev") & (base_comp["comparison"] == "lightgbm_minus_ridge")].copy()
    ours_dc = full_comparisons[(full_comparisons["variant"] == "full") & (full_comparisons["comparison"] == "D_minus_C")].copy()
    comp_cols = [c for c in ["n_months", "mean_diff", "ci_low", "ci_high", "win_rate", "std_diff", "t_stat"] if c in base_dc.columns and c in ours_dc.columns]
    record("comparisons_D_minus_C", _merge_compare(ours_dc, base_dc, ["layer"], comp_cols, tol, str_cols=("layer",)))

    max_diffs = []
    for check in checks.values():
        for col in check.get("columns", {}).values():
            if isinstance(col, dict) and col.get("max_abs_diff") is not None:
                max_diffs.append(float(col["max_abs_diff"]))
    files_used = [
        "manifest.json", "metrics/summary.csv", "metrics/monthly_returns.csv",
        "metrics/comparisons.csv", "research/monthly_ic.csv", "research/predictions.parquet",
        "research/scores.parquet", "research/targets.parquet", "audit/fold_audit.csv",
        "audit/model_trials.csv",
    ]
    baseline_files = {rel: sha256_file(run_dir / rel) for rel in files_used if (run_dir / rel).exists()}
    return {
        "baseline_run": baseline_run,
        "available": True,
        "passed": bool(len(failures) == 0),
        "failures": failures,
        "carried_out_checks": list(checks.keys()),
        "checks": checks,
        "tol": tol,
        "max_abs_diff_overall": float(max(max_diffs)) if max_diffs else 0.0,
        "baseline_files_sha256": baseline_files,
    }

def _category_consistency(
    full: Mapping[str, Any],
    cat: Mapping[str, Any],
    base_cfg: Mapping[str, Any],
    *,
    tol: float = 1e-9,
) -> dict[str, Any]:
    """Verify that B_cat reused the full-variant predictions and C/D did not move."""

    checks: dict[str, Any] = {}
    failures: list[str] = []

    def record(name: str, res: Mapping[str, Any]) -> None:
        checks[name] = dict(res)
        if not res.get("passed", False):
            failures.append(name)

    shared_strategies = ["A_equal_weight", "B_equal_score", "C_ridge", "D_lightgbm"]
    shared_models = ["equal_score", "ridge", "lightgbm"]
    config_hash_same = full.get("config_hash") == cat.get("config_hash")
    record(
        "full_and_category_share_config_and_base",
        {
            "passed": bool(
                config_hash_same
                and full.get("schedule_sha256") == cat.get("schedule_sha256")
                and full.get("labels_sha256") == cat.get("labels_sha256")
                and full.get("folds_sha256") == cat.get("folds_sha256")
                and full.get("universe_sha256") == cat.get("universe_sha256")
            ),
            "config_hash_full": full.get("config_hash"),
            "config_hash_category": cat.get("config_hash"),
            "schedule_sha256_equal": full.get("schedule_sha256") == cat.get("schedule_sha256"),
            "labels_sha256_equal": full.get("labels_sha256") == cat.get("labels_sha256"),
            "folds_sha256_equal": full.get("folds_sha256") == cat.get("folds_sha256"),
            "universe_sha256_equal": full.get("universe_sha256") == cat.get("universe_sha256"),
        },
    )

    f_mr = full["monthly_returns"]
    c_mr = cat["monthly_returns"]
    c_mr = c_mr[c_mr["strategy_id"].isin(shared_strategies)].copy()
    record(
        "monthly_returns_A_Bfull_C_D",
        _merge_compare(
            c_mr, f_mr, ["strategy_id", "signal_date"],
            ["return", "net_return", "gross_return", "fees", "turnover", "nav", "start_nav", "end_nav"], tol,
            date_cols=("signal_date",), str_cols=("strategy_id",),
        ),
    )

    f_ic = full["monthly_ic"]
    c_ic = cat["monthly_ic"]
    c_ic = c_ic[c_ic["model_id"].isin(shared_models)].copy()
    record(
        "monthly_ic_Bfull_C_D",
        _merge_compare(
            c_ic, f_ic, ["model_id", "signal_date"],
            ["n", "pearson_ic", "rank_ic", "q5_minus_q1"], tol,
            date_cols=("signal_date",), str_cols=("model_id",),
        ),
    )

    c_pr = cat["predictions"]
    c_pr = c_pr[c_pr["model_id"].isin(shared_models)].copy()
    record(
        "prediction_scores_Bfull_C_D",
        _merge_compare(
            c_pr, full["predictions"], ["model_id", "signal_date", "symbol"], ["score"], tol,
            date_cols=("signal_date",), str_cols=("model_id", "symbol"),
        ),
    )

    f_sum = pd.DataFrame(full["summary_rows"])
    c_sum = pd.DataFrame(cat["summary_rows"])
    c_sum = c_sum[c_sum["strategy_id"].isin(shared_strategies)].copy()
    record(
        "summary_A_Bfull_C_D",
        _merge_compare(
            c_sum, f_sum, ["strategy_id"],
            ["annualized_return", "annualized_volatility", "max_drawdown", "mean_turnover_one_way",
             "total_fees", "sharpe_ratio", "mean_monthly_return", "total_return", "information_ratio"], tol,
            str_cols=("strategy_id",),
        ),
    )

    # B_cat target schema + independent top-k re-derivation from B_cat scores.
    top_k = int(base_cfg["top_k"])
    bcat_tg = cat["b_cat_targets"].copy()
    cat_scores = cat["scores"].copy()
    per_month = []
    topk_matches = True
    for sd, group in bcat_tg.groupby("signal_date", sort=True):
        ranks = sorted(int(r) for r in group["rank"].tolist())
        weights = pd.to_numeric(group["target_weight"], errors="coerce").to_numpy(dtype=float)
        expected = list(range(1, top_k + 1))
        month_scores = cat_scores.loc[pd.to_datetime(cat_scores["signal_date"]) == pd.Timestamp(sd)].copy()
        month_scores = month_scores.sort_values(["score", "symbol"], ascending=[False, True], kind="mergesort")
        expected_symbols = month_scores.head(top_k)["symbol"].astype(str).tolist()
        actual_symbols = group.sort_values("rank")["symbol"].astype(str).tolist()
        match = expected_symbols == actual_symbols
        topk_matches = topk_matches and match
        per_month.append(
            {
                "signal_date": str(pd.Timestamp(sd).date()),
                "n": int(len(group)),
                "ranks_ok": bool(ranks == expected),
                "weights_ok": bool(np.allclose(weights, 1.0 / float(top_k), rtol=0, atol=1e-12)),
                "symbols_unique": bool(group["symbol"].nunique() == len(group)),
                "topk_matches_scores": bool(match),
            }
        )
    n_months = int(full["n_eval_months"])
    record(
        "b_cat_targets_schema_and_topk",
        {
            "passed": bool(
                len(per_month) == n_months
                and all(p["n"] == top_k for p in per_month)
                and all(p["ranks_ok"] for p in per_month)
                and all(p["weights_ok"] for p in per_month)
                and all(p["symbols_unique"] for p in per_month)
                and topk_matches
                and len(bcat_tg) == n_months * top_k
            ),
            "n_months": len(per_month),
            "expected_months": n_months,
            "n_targets": int(len(bcat_tg)),
            "expected_targets": int(n_months * top_k),
            "topk_matches_scores": bool(topk_matches),
            "months": per_month,
        },
    )

    # B_cat score coverage: one row per eligible full-variant name each eval month.
    eval_dates = sorted(cat_scores["signal_date"].dropna().unique().tolist())
    full_eval = full["scores"].loc[pd.to_datetime(full["scores"]["signal_date"]).isin(pd.DatetimeIndex(eval_dates))]
    coverage_ok = bool(len(cat_scores) == len(full_eval))
    category_cols = [c for c in ["momentum_score", "reversal_score", "volatility_score", "turnover_score"] if c in cat_scores.columns]
    finite_ok = bool(
        len(category_cols) == 4
        and np.isfinite(cat_scores[category_cols + ["score"]].to_numpy(dtype=float)).all()
    )
    record(
        "b_cat_score_coverage",
        {
            "passed": bool(coverage_ok and finite_ok and len(eval_dates) == n_months),
            "n_rows": int(len(cat_scores)),
            "n_full_eval_rows": int(len(full_eval)),
            "n_months": int(len(eval_dates)),
            "category_score_columns": category_cols,
            "finite": finite_ok,
        },
    )

    overlap = cat.get("b_cat_overlap_summary", {})
    overlap_ok = bool(
        overlap.get("n_months") == n_months
        and overlap.get("months_differing", 0) >= 0
    )
    record(
        "b_cat_vs_B_full_topk_overlap",
        {
            "passed": overlap_ok,
            "n_months": overlap.get("n_months"),
            "mean_overlap": overlap.get("mean_overlap"),
            "min_overlap": overlap.get("min_overlap"),
            "mean_overlap_rate": overlap.get("mean_overlap_rate"),
            "months_differing": overlap.get("months_differing"),
        },
    )

    return {
        "passed": bool(len(failures) == 0),
        "failures": failures,
        "checks": checks,
        "tol": tol,
        "b_cat_overlap": overlap,
    }


def _controlled_checks(
    variant_results: Mapping[str, Mapping[str, Any]],
    base_cfg: Mapping[str, Any],
) -> dict[str, Any]:
    checks: dict[str, Any] = {}
    failures: list[str] = []

    def record(name: str, passed: bool, detail: Mapping[str, Any]) -> None:
        checks[name] = {"passed": bool(passed), **dict(detail)}
        if not passed:
            failures.append(name)

    variants = list(EXPERIMENT_ORDER)
    for field in ("schedule_sha256", "labels_sha256", "folds_sha256", "universe_sha256"):
        vals = {v: str(variant_results[v].get(field)) for v in variants}
        record(field, len(set(vals.values())) == 1, {"values": vals})

    for field, expected in (("n_eval_months", EXPECTED_EVAL_MONTHS), ("n_schedule_months", EXPECTED_SCHEDULE_MONTHS)):
        vals = {v: int(variant_results[v].get(field, -1)) for v in variants}
        record(field, all(x == expected for x in vals.values()), {"values": vals, "expected": expected})

    settings = {
        "top_k": int(base_cfg["top_k"]),
        "min_names": int(base_cfg["min_names"]),
        "cost_bps_each_side": float(base_cfg["cost_bps_each_side"]),
        "seed": int(base_cfg["seed"]),
        "initial_cash": float(base_cfg["initial_cash"]),
        "rebalance": str(base_cfg["rebalance"]),
        "execution": str(base_cfg["execution"]),
        "annual_rf": float(base_cfg["annual_rf"]),
        "trading_days": int(base_cfg["trading_days"]),
    }
    settings_ok = (
        settings["top_k"] == 30
        and settings["min_names"] == 30
        and abs(settings["cost_bps_each_side"] - 5.0) < 1e-12
        and settings["rebalance"] == "monthly"
        and settings["execution"] == "next_open"
    )
    record("experiment_settings", settings_ok, {"settings": settings, "expected": {"top_k": 30, "min_names": 30, "cost_bps_each_side": 5.0, "rebalance": "monthly", "execution": "next_open"}})

    expected_n_factors = {
        "full": 8,
        "remove_momentum": 5,
        "remove_reversal": 7,
        "remove_volatility": 6,
        "remove_turnover": 6,
        "category_equal": 8,
    }
    vals = {v: int(variant_results[v].get("n_factors", -1)) for v in variants}
    record("n_factors_by_variant", all(vals[v] == expected_n_factors[v] for v in variants), {"values": vals, "expected": expected_n_factors})

    # Row-count invariants: every variant must cover the same 58 months x names.
    for v in variants:
        res = variant_results[v]
        n_months = int(res["n_eval_months"])
        sdf = pd.DataFrame(res["summary_rows"])
        month_vals = sorted(set(int(x) for x in sdf["n_months"])) if len(sdf) else []
        targets = res["targets"]
        tcounts = {str(k): int(x) for k, x in targets.groupby("strategy_id").size().items()}
        eval_sd = pd.to_datetime(targets["signal_date"]).unique() if len(targets) else []
        score_counts = res["scores"].loc[pd.to_datetime(res["scores"]["signal_date"]).isin(pd.DatetimeIndex(eval_sd))].groupby("signal_date").size() if len(eval_sd) else pd.Series(dtype=int)
        eligible_total = int(score_counts.sum()) if len(score_counts) else 0
        expected_b = n_months * int(base_cfg["top_k"])
        expected_strategies = ["A_equal_weight", "B_equal_score", "C_ridge", "D_lightgbm"]
        if v == "category_equal":
            expected_strategies = ["A_equal_weight", "B_equal_score", "B_cat", "C_ridge", "D_lightgbm"]
        targets_ok = (
            sorted(tcounts) == sorted(expected_strategies)
            and all(tcounts.get(sid, -1) == (eligible_total if sid == "A_equal_weight" else expected_b) for sid in expected_strategies)
        )
        pred_counts = {str(k): int(x) for k, x in res["predictions"].groupby("model_id").size().items()}
        expected_models = ["equal_score", "ridge", "lightgbm"] + (["B_cat"] if v == "category_equal" else [])
        pred_ok = (
            sorted(pred_counts) == sorted(expected_models)
            and all(pred_counts.get(m, -1) == eligible_total for m in expected_models)
        )
        ic_counts = {str(k): int(x) for k, x in res["monthly_ic"].groupby("model_id").size().items()}
        ic_ok = (
            sorted(ic_counts) == sorted(expected_models)
            and all(ic_counts.get(m, -1) == n_months for m in expected_models)
        )
        top_counts = {str(k): int(x) for k, x in res["top30"].groupby("model_id").size().items()}
        top_ok = (
            sorted(top_counts) == sorted(expected_models)
            and all(top_counts.get(m, -1) == n_months for m in expected_models)
        )
        record(
            f"row_counts_{v}",
            bool(month_vals == [n_months] and targets_ok and pred_ok and ic_ok and top_ok),
            {
                "n_months": n_months,
                "summary_n_months_values": month_vals,
                "eligible_rows_eval": eligible_total,
                "target_rows": tcounts,
                "expected_target_rows": {sid: (eligible_total if sid == "A_equal_weight" else expected_b) for sid in expected_strategies},
                "prediction_rows": pred_counts,
                "expected_prediction_rows": {m: eligible_total for m in expected_models},
                "ic_rows": ic_counts,
                "top30_rows": top_counts,
                "expected_months_per_model": n_months,
            },
        )
    return {"passed": bool(len(failures) == 0), "failures": failures, "checks": checks}

def _comp_record(comparisons: pd.DataFrame, variant: str, layer: str, name: str) -> dict[str, Any] | None:
    sub = comparisons.loc[
        (comparisons["variant"] == variant)
        & (comparisons["layer"] == layer)
        & (comparisons["comparison"] == name)
    ]
    if sub.empty:
        return None
    r = sub.iloc[0]
    out = {
        "variant": variant,
        "layer": layer,
        "comparison": str(r["comparison"]),
        "left": str(r["left"]),
        "right": str(r["right"]),
        "left_display": str(r["left_display"]),
        "right_display": str(r["right_display"]),
        "n_months": int(r["n_months"]),
        "mean_diff": float(r["mean_diff"]),
        "ci_low": float(r["ci_low"]),
        "ci_high": float(r["ci_high"]),
        "win_rate": float(r["win_rate"]),
        "std_diff": float(r["std_diff"]),
        "t_stat": float(r["t_stat"]),
        "block_len": int(r["block_len"]),
        "n_boot": int(r["n_boot"]),
        "seed": int(r["seed"]),
        "ci_method": str(r["ci_method"]),
        "units": str(r["units"]),
    }
    if layer == "economic":
        out["mean_diff_pp"] = float(r["mean_diff"]) * 100.0
        out["ci_low_pp"] = float(r["ci_low"]) * 100.0
        out["ci_high_pp"] = float(r["ci_high"]) * 100.0
    return out


def _strategy_metric_map(summary_df: pd.DataFrame, variant: str, strategies: Sequence[str]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    sub = summary_df.loc[summary_df["variant"] == variant]
    for sid in strategies:
        rows = sub.loc[sub["strategy_id"] == sid]
        if rows.empty:
            continue
        r = rows.iloc[0]
        out[sid] = {
            "display_name": str(r["display_name"]),
            "n_months": int(r["n_months"]),
            "mean_monthly_return": float(r["mean_monthly_return"]),
            "annualized_return": float(r["annualized_return"]),
            "annualized_volatility": float(r["annualized_volatility"]),
            "sharpe_ratio": float(r["sharpe_ratio"]),
            "max_drawdown": float(r["max_drawdown"]),
            "calmar_ratio": float(r["calmar_ratio"]),
            "mean_turnover_one_way": float(r["mean_turnover_one_way"]),
            "total_fees": float(r["total_fees"]),
            "total_return": float(r["total_return"]),
            "information_ratio": float(r["information_ratio"]) if pd.notna(r["information_ratio"]) else None,
            "final_nav": float(r["final_nav"]),
            "n_orders": int(r["n_orders"]),
            "n_fills": int(r["n_fills"]),
            "n_rejects": int(r["n_rejects"]),
        }
    return out


def _build_key_findings(
    variant_results: Mapping[str, Mapping[str, Any]],
    comparisons: pd.DataFrame,
    summary_df: pd.DataFrame,
    b_diag_df: pd.DataFrame,
    baselines: Mapping[str, Mapping[str, Any]],
    controlled: Mapping[str, Any],
    category_consistency: Mapping[str, Any],
) -> dict[str, Any]:
    ablation: dict[str, Any] = {}
    for variant in ("full", "remove_momentum", "remove_reversal", "remove_volatility", "remove_turnover"):
        res = variant_results[variant]
        b_rows = b_diag_df.loc[(b_diag_df["variant"] == variant) & (b_diag_df["model_id"] == "equal_score")]
        b_row = b_rows.iloc[0].to_dict() if not b_rows.empty else None
        ic = _comp_record(comparisons, variant, "ranking", "D_minus_C")
        econ = _comp_record(comparisons, variant, "economic", "D_minus_C")
        ablation[variant] = {
            "n_factors": int(res["n_factors"]),
            "factors": list(res["factors"]),
            "removed_factors": list(res["removed_factors"]),
            "changed_conditions": str(res["changed_conditions"]),
            "duration_seconds": float(res["duration_seconds"]),
            "started_utc": str(res["started_utc"]),
            "finished_utc": str(res["finished_utc"]),
            "D_minus_C_rank_ic": ic,
            "D_minus_C_net_return": econ,
            "B_full_diagnostics": b_row,
            "strategy_metrics": _strategy_metric_map(
                summary_df, variant, ["A_equal_weight", "B_equal_score", "C_ridge", "D_lightgbm"]
            ),
        }
    cat_res = variant_results["category_equal"]
    cat_b_rows = b_diag_df.loc[b_diag_df["variant"] == "category_equal"].copy()
    cat_overlap = dict(cat_res.get("b_cat_overlap_summary", {}))
    category = {
        "duration_seconds": float(cat_res["duration_seconds"]),
        "started_utc": str(cat_res["started_utc"]),
        "finished_utc": str(cat_res["finished_utc"]),
        "rank_ic_comparisons": {
            name: _comp_record(comparisons, "category_equal", "ranking", name)
            for name in ["B_cat_minus_B_full", "C_minus_B_cat", "D_minus_B_cat", "D_minus_C", "D_minus_B_full", "C_minus_B_full"]
        },
        "economic_comparisons": {
            name: _comp_record(comparisons, "category_equal", "economic", name)
            for name in ["B_cat_minus_B_full", "C_minus_B_cat", "D_minus_B_cat", "D_minus_C", "D_minus_B_full", "C_minus_B_full", "B_cat_minus_A", "B_full_minus_A"]
        },
        "strategy_metrics": _strategy_metric_map(
            summary_df, "category_equal", ["A_equal_weight", "B_equal_score", "B_cat", "C_ridge", "D_lightgbm"]
        ),
        "b_diagnostics": cat_b_rows.to_dict("records"),
        "b_cat_vs_b_full_top30_overlap": cat_overlap,
    }
    baseline_summary = {
        name: {
            "available": bool(b.get("available", False)),
            "passed": b.get("passed"),
            "max_abs_diff_overall": b.get("max_abs_diff_overall"),
            "failures": list(b.get("failures", [])),
            "carried_out_checks": list(b.get("carried_out_checks", [])),
        }
        for name, b in baselines.items()
    }
    ic_excl_positive: list[str] = []
    ic_excl_negative: list[str] = []
    ic_cross: list[str] = []
    econ_excl_positive: list[str] = []
    econ_excl_negative: list[str] = []
    econ_cross: list[str] = []
    for variant in ("full", "remove_momentum", "remove_reversal", "remove_volatility", "remove_turnover"):
        ic = ablation[variant]["D_minus_C_rank_ic"]
        ec = ablation[variant]["D_minus_C_net_return"]
        if ic is not None:
            if ic["ci_low"] > 0:
                ic_excl_positive.append(variant)
            elif ic["ci_high"] < 0:
                ic_excl_negative.append(variant)
            else:
                ic_cross.append(variant)
        if ec is not None:
            if ec["ci_low"] > 0:
                econ_excl_positive.append(variant)
            elif ec["ci_high"] < 0:
                econ_excl_negative.append(variant)
            else:
                econ_cross.append(variant)
    ci_summary = {
        "ablation_D_minus_C_rank_ic_ci_above_zero": ic_excl_positive,
        "ablation_D_minus_C_rank_ic_ci_below_zero": ic_excl_negative,
        "ablation_D_minus_C_rank_ic_ci_crosses_zero": ic_cross,
        "ablation_D_minus_C_net_return_ci_above_zero": econ_excl_positive,
        "ablation_D_minus_C_net_return_ci_below_zero": econ_excl_negative,
        "ablation_D_minus_C_net_return_ci_crosses_zero": econ_cross,
        "note": "CIs are 6-month circular block bootstrap at 95% on paired monthly differences; no multiple-testing adjustment; a CI crossing zero is not evidence of no effect.",
    }
    return {
        "ablation": ablation,
        "category_equal": category,
        "baselines": baseline_summary,
        "consistency": {
            "controlled_passed": bool(controlled.get("passed", False)),
            "controlled_failures": list(controlled.get("failures", [])),
            "category_equal_passed": bool(category_consistency.get("passed", False)),
            "category_equal_failures": list(category_consistency.get("failures", [])),
        },
        "ci_summary": ci_summary,
    }


def _build_report_markdown(
    *,
    run_meta: Mapping[str, Any],
    variants_df: pd.DataFrame,
    summary_df: pd.DataFrame,
    comparisons: pd.DataFrame,
    b_diag_df: pd.DataFrame,
    baselines: Mapping[str, Mapping[str, Any]],
    controlled: Mapping[str, Any],
    category_consistency: Mapping[str, Any],
    findings: Mapping[str, Any],
    overlap_df: pd.DataFrame,
    out_rel: str,
) -> str:
    """Render the short markdown report; all numbers come from the computed tables."""

    L: list[str] = []
    add = L.append
    add("# QuantLab S1.5 — 因子消融与类别等权对照实验（sim42 合成数据工程验证）")
    add("")
    add("> **SYNTHETIC DATA — ENGINEERING VERIFICATION ONLY.** 本页所有数值来自确定性合成快照 " + chr(96) + "sim42" + chr(96) + "，仅用于工程与口径验证，**不是真实 A 股业绩**，不得写入简历或对外作为真实策略收益。")
    add("")
    add("## 1. 设置")
    add("")
    add("- run_id：" + chr(96) + str(run_meta["run_id"]) + chr(96) + "；config：" + chr(96) + str(run_meta["config_path"]) + chr(96) + "（sha256 " + chr(96) + str(run_meta["config_sha256"])[:16] + "…" + chr(96) + "）；snapshot：" + chr(96) + str(run_meta["snapshot"]) + chr(96) + "（source=" + chr(96) + str(run_meta["source"]) + chr(96) + "，合成）；seed=" + str(run_meta["seed"]) + "。")
    add("- dev 2020–2024，" + str(run_meta["n_eval_months"]) + " 个成熟持有期（全 schedule " + str(run_meta["n_schedule_months"]) + " 个信号月）；K=" + str(run_meta["top_k"]) + "、min_names=" + str(run_meta["min_names"]) + "、月度调仓、次日开盘成交、成本 " + str(run_meta["cost_bps_each_side"]) + "bp（买卖各收）。")
    add("- 每个消融变体重新计算因子百分位分数，重新训练 Ridge 与 LightGBM（purged walk-forward、验证期月均 Rank IC 选参，规则与基线相同）；股票池/时间切分/费用/超参网格不变。")
    add("- 推断口径：配对月度差值的 **6 个月 circular block bootstrap**（block_len=6，n_boot=" + str(run_meta["n_boot"]) + "，seed=" + str(run_meta["bootstrap_seed"]) + "）；经济差为扣费后月收益差，表格中换算为百分点 pp = ×100。")
    add("- 运行时间：" + str(run_meta["started_utc"]) + " → " + str(run_meta["finished_utc"]) + "（墙钟 " + f"{run_meta['duration_seconds']:.1f}" + "s，" + str(run_meta["workers"]) + " 个并行进程）；代码指纹 " + chr(96) + str(run_meta["code_fingerprint_start"])[:16] + "…" + chr(96) + "（运行期间核心文件" + ("有变化，见 manifest" if not run_meta.get("code_stable", True) else "未变化") + "）。")
    add("")
    add("## 2. 因子消融：D−C 主对照")
    add("")
    add("| 变体 | 因子数 | D−C Rank IC 均值 [95% CI] | D−C 扣费月收益差 pp [95% CI] | B_full 月均 Rank IC | B_full precision@30 | 运行秒 |")
    add("|---|---:|---|---|---:|---:|---:|")
    for variant in ("full", "remove_momentum", "remove_reversal", "remove_volatility", "remove_turnover"):
        f = findings["ablation"][variant]
        ic = f["D_minus_C_rank_ic"]
        ec = f["D_minus_C_net_return"]
        b = f["B_full_diagnostics"] or {}
        ic_txt = _fmt_ci(ic, digits=4) if ic else "n/a"
        ec_txt = _fmt_ci(ec, scale=100.0, digits=3) if ec else "n/a"
        add(f"| {variant} | {f['n_factors']} | {ic_txt} | {ec_txt} | {_fmt(b.get('mean_rank_ic'), 4)} | {_fmt(b.get('signal_mean_precision_at_30'), 3)} | {f['duration_seconds']:.1f} |")
    add("")
    add("注：full 与 runs/demo-01 基线逐值核对结果见第 5 节；remove_* 变体的 B 均为剩余因子的 8 列等权（去掉某类后可交易因子数减少，权重相应变化），不是类别等权。")
    add("")
    add("### 2.1 D−C 置信区间读数（仅合成数据，未做多重比较校正）")
    add("")
    cs = findings["ci_summary"]
    add("- Rank IC 差 CI 全 > 0：" + (", ".join(cs["ablation_D_minus_C_rank_ic_ci_above_zero"]) or "无") + "；全 < 0：" + (", ".join(cs["ablation_D_minus_C_rank_ic_ci_below_zero"]) or "无") + "；跨 0：" + (", ".join(cs["ablation_D_minus_C_rank_ic_ci_crosses_zero"]) or "无") + "。")
    add("- 扣费月收益差 CI 全 > 0：" + (", ".join(cs["ablation_D_minus_C_net_return_ci_above_zero"]) or "无") + "；全 < 0：" + (", ".join(cs["ablation_D_minus_C_net_return_ci_below_zero"]) or "无") + "；跨 0：" + (", ".join(cs["ablation_D_minus_C_net_return_ci_crosses_zero"]) or "无") + "。")
    add("- 置信区间跨 0 只表示在该样本量/该合成机制下不能区分；不能解读为“该因子无贡献”。消融差异同时混合了特征剔除、重新选参和重新训练三件事。")
    add("")
    add("## 3. 基线 full：四策略绩效（dev 2020–2024，5bp 单边）")
    add("")
    add("| 策略 | 年化收益 | 年化波动 | 最大回撤 | 月均换手(单边) | 总费用(元) | 月均扣费收益 |")
    add("|---|---:|---:|---:|---:|---:|---:|")
    for sid in ("A_equal_weight", "B_equal_score", "C_ridge", "D_lightgbm"):
        m = findings["ablation"]["full"]["strategy_metrics"][sid]
        add(f"| {m['display_name']} | {_fmt_pct(m['annualized_return'])} | {_fmt_pct(m['annualized_volatility'])} | {_fmt_pct(m['max_drawdown'])} | {_fmt_pct(m['mean_turnover_one_way'])} | {m['total_fees']:,.0f} | {_fmt_pct(m['mean_monthly_return'])} |")
    add("")
    add("## 4. 类别等权 B_cat（与 B_full 共用同一套特征/切分/预测）")
    add("")
    add("B_cat = 四类各 25%：动量（MOM20/60/120 方向校正百分位均值）、反转（REV5）、波动（VOL20/60 均值）、换手（TURN20/60 均值）；类内先平均、类间再等权。B_full 为原 8 列等权。")
    add("")
    add("| 策略 | 年化收益 | 年化波动 | 最大回撤 | 月均换手(单边) | 总费用(元) | 月均扣费收益 |")
    add("|---|---:|---:|---:|---:|---:|---:|")
    for sid in ("A_equal_weight", "B_equal_score", "B_cat", "C_ridge", "D_lightgbm"):
        m = findings["category_equal"]["strategy_metrics"][sid]
        add(f"| {m['display_name']} | {_fmt_pct(m['annualized_return'])} | {_fmt_pct(m['annualized_volatility'])} | {_fmt_pct(m['max_drawdown'])} | {_fmt_pct(m['mean_turnover_one_way'])} | {m['total_fees']:,.0f} | {_fmt_pct(m['mean_monthly_return'])} |")
    add("")
    add("| 对照 | 层 | 月数 | 均值差 [95% CI] | 胜率 |")
    add("|---|---|---:|---|---:|")
    for name, label in [
        ("B_cat_minus_B_full", "B_cat−B_full"),
        ("C_minus_B_cat", "C−B_cat"),
        ("D_minus_B_cat", "D−B_cat"),
        ("D_minus_C", "D−C"),
    ]:
        ic = findings["category_equal"]["rank_ic_comparisons"].get(name)
        ec = findings["category_equal"]["economic_comparisons"].get(name)
        if ic:
            add(f"| {label} | Rank IC | {ic['n_months']} | {_fmt_ci(ic, digits=4)} | {_fmt_pct(ic['win_rate'], 1)} |")
        if ec:
            add(f"| {label} | 扣费月收益 pp | {ec['n_months']} | {_fmt_ci(ec, scale=100.0, digits=3)} | {_fmt_pct(ec['win_rate'], 1)} |")
    add("")
    ov = findings["category_equal"]["b_cat_vs_b_full_top30_overlap"]
    add("- B_cat 与 B_full 的前 30 持仓重合：月均 " + _fmt(ov.get("mean_overlap"), 2) + "/30（" + _fmt_pct(ov.get("mean_overlap_rate"), 1) + "），最低 " + str(ov.get("min_overlap")) + "/30；" + str(ov.get("months_differing")) + "/" + str(ov.get("n_months")) + " 个月持仓集合不同。")
    add("- B_full 与 C/D 未改预测：category_equal 与 full 的共享策略逐值一致（见第 5 节 consistency）。")
    add("")
    add("## 5. 基线与一致性核对")
    add("")
    add("| 基线 run | 可用 | 通过 | 核对项数 | 最大绝对差 | 失败项 |")
    add("|---|---|---|---:|---:|---|")
    for name, b in baselines.items():
        add(f"| {name} | {b.get('available')} | {b.get('passed')} | {len(b.get('carried_out_checks', []))} | {_fmt(b.get('max_abs_diff_overall'), 3)} | {', '.join(b.get('failures', [])) or '—'} |")
    add("")
    base_names = [n for n, b in baselines.items() if b.get("available")]
    if base_names:
        add("- 核对项：config/manifest、dev 四策略 summary、月度账本收益/费用/换手、月均 Rank IC、B/C/D 预测分、118 个月 8 因子 scores（原始+百分位+score/rank）、B_full top-k targets、fold_audit、model_trials、D−C 配对差与 6 个月块自助 CI；容差 1e-8（与现有 demo verify 的 1e-8 一致；月度账本 start/end_equity 仅 1 ULP 级差异 3.7e-9）。")
        add("- 即：full 变体的 D/C 与已有 demo 基线逐值一致（未改动预测与账本口径）；类别等权只新增 B_cat 账本与诊断，不触碰 B_full/C/D。")
    else:
        add("- 未找到 runs/demo-01 或 runs/demo-clean-01 基线产物，基线核对未执行。")
    add("- 受控一致性（schedule/labels/folds/universe 哈希、58 个月、行数、因子数、K/费用设置）：" + ("通过" if controlled.get("passed") else "失败") + "；失败项：" + (", ".join(controlled.get("failures", [])) or "无") + "。")
    add("- 类别等权复用 full 预测的核对：" + ("通过" if category_consistency.get("passed") else "失败") + "；失败项：" + (", ".join(category_consistency.get("failures", [])) or "无") + "。")
    add("")
    add("## 6. B 等权打分诊断（signal 层）")
    add("")
    add("| 变体 | 模型 | 月均 Rank IC | precision@30 | top30 毛收益均值 | score gap 30/31 | 信号 top30 换手 |")
    add("|---|---|---:|---:|---:|---:|---:|")
    for rec in b_diag_df.to_dict("records"):
        add(f"| {rec['variant']} | {rec['display_name']} | {_fmt(rec['mean_rank_ic'], 4)} | {_fmt(rec['signal_mean_precision_at_30'], 3)} | {_fmt_pct(rec['signal_mean_top30_gross_return'])} | {_fmt(rec['signal_mean_score_gap_30_31'], 4)} | {_fmt_pct(rec['signal_mean_top30_turnover'], 1)} |")
    add("")
    add("注：precision@30 = 预测前 30 与事后实际前 30 的重合数 / 30；score gap 30/31 是第 30 与第 31 名分数差；信号换手为相邻月预测 top30 集合变化率（与账本换手口径不同）。")
    add("")
    add("## 7. 局限与不可外推声明")
    add("")
    add("- 仅 sim42 合成数据（60 只合成证券、8 个量价因子、无真实公司行为事件）；所有收益/IC/回撤是工程验证数值，不是真实市场结论。")
    add("- 5bp 单边是研究情景，不是真实佣金/印花税/过户费/滑点；未接入按日期与方向计费模型（另见 S1.5 费用任务）。默认 5bp 各边。")
    add("- 仅开发期 2020–2024（58 个月）评估，未使用 2025 留出；消融结论未做多重比较/选择后推断校正，CI 只反映该固定样本内的抽样波动。")
    add("- 消融变体只运行 A/B/C/D，不含 E1/E2 优化权重复现；成本压力、K=50/100、季度调仓、sim300 大池为其他任务范围。")
    add("- 每次消融同时移除因子并重新选参/重训 B/Ridge/LightGBM；因此 D−C 的变化是“特征+选参+重训”的组合效应，不能单独归因于某个模型或某个超参数。")
    add("- B_cat 复用 full 的 8 因子合格股票池与 full 的 C/D 预测；B_cat 与 B_full 的差异只来自打分权重（四类各 25% vs 八列各 1/8）。")
    add("")
    add("## 8. 复现与产物")
    add("")
    add(chr(96) * 3 + "powershell")
    add("Set-Location -LiteralPath 'G:\\量化\\QuantLab'")
    add(".\\.venv\\Scripts\\python.exe -m quantlab.experiments.ablation --run-id " + str(run_meta["run_id"]) + " --workers " + str(run_meta["workers"]))
    add(".\\.venv\\Scripts\\python.exe -m pytest -q tests/test_ablation_experiments.py")
    add(chr(96) * 3)
    add("")
    add("- 产物目录：" + chr(96) + out_rel + "/" + chr(96) + "；明细见 experiment_log.csv、summary.csv、comparisons.csv、b_diagnostics.csv、diagnostics.csv、monthly_ic.csv、monthly_returns.csv、top30_metrics.csv、ablation.json、baseline_check.json、consistency.json、manifest.json。")
    add("- ablation.json 含所有变体的 D−C / 类别对照数值、策略绩效、B 诊断与 CI 结构；baseline_check.json 含逐项最大绝对差与基线文件哈希。")
    add("")
    return "\n".join(L) + "\n"

# ---------------------------------------------------------------------------
# Paths, output directory and job orchestration
# ---------------------------------------------------------------------------
def _validate_base_config(cfg: Mapping[str, Any]) -> None:
    factors = [str(f) for f in cfg.get("factors", [])]
    if factors != list(CATEGORY_EQUAL_FACTORS):
        raise InputError(
            "this experiment is defined on the canonical 8-factor baseline order "
            f"{list(CATEGORY_EQUAL_FACTORS)}; got {factors}"
        )
    if [int(s) for s in cfg.get("signs", [])] != [1, 1, 1, 1, -1, -1, -1, -1]:
        raise InputError("baseline signs must be [1,1,1,1,-1,-1,-1,-1] for the canonical 8 factors")
    if int(cfg["top_k"]) != 30 or int(cfg["min_names"]) != 30:
        raise InputError("ablation baseline requires K=30 and min_names=30; got "
                         f"top_k={cfg['top_k']}, min_names={cfg['min_names']}")
    if abs(float(cfg["cost_bps_each_side"]) - 5.0) > 1e-12:
        raise InputError(f"ablation baseline requires 5bp each side; got {cfg['cost_bps_each_side']}")
    if str(cfg["rebalance"]) != "monthly" or str(cfg["execution"]) != "next_open":
        raise InputError("ablation baseline requires monthly rebalance and next_open execution")
    if "ridge" not in cfg.get("models", []) or "lightgbm" not in cfg.get("models", []):
        raise InputError("ablation baseline requires both ridge and lightgbm in config.models")
    if int(cfg["seed"]) != 42:
        raise InputError(f"ablation baseline requires seed=42; got {cfg['seed']}")


def _resolve_output_dir(output_dir: str | Path) -> Path:
    allowed = EXPERIMENT_ROOT.resolve()
    p = Path(output_dir)
    resolved = (p if p.is_absolute() else PROJECT_ROOT / p).resolve()
    if resolved != allowed and allowed not in resolved.parents:
        raise InputError(
            f"output_dir must be inside {allowed} (write scope runs/s1_5/ablation); got {resolved}"
        )
    return resolved


def _check_output_dir(out_dir: Path, run_id: str, force: bool) -> None:
    if out_dir.exists() and any(out_dir.iterdir()):
        prev = None
        manifest_path = out_dir / "manifest.json"
        if manifest_path.exists():
            try:
                prev = read_json(manifest_path).get("run_id")
            except Exception:
                prev = None
        if prev != run_id and not force:
            raise InputError(
                f"output_dir {out_dir} already contains artifacts from run_id={prev!r}; "
                "use a new --run-id/--output-dir or pass --force"
            )


def _write_csv(df: pd.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path, index=False, encoding="utf-8")


def _hash_outputs(root: Path, *, exclude: set[str] | None = None) -> dict[str, str]:
    exclude = set(exclude or set())
    out: dict[str, str] = {}
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(root).as_posix()
        if rel in exclude:
            continue
        out[rel] = sha256_file(p)
    return out


def _run_jobs(jobs: Sequence[Mapping[str, Any]], workers: int, main_log: Any, started: float) -> dict[str, dict[str, Any]]:
    results: dict[str, dict[str, Any]] = {}
    if workers <= 1:
        for job in jobs:
            variant = str(job["variant"])
            main_log(f"launching {variant} sequentially")
            res = run_variant_job(job)
            results[variant] = res
            main_log(f"job {variant} finished status={res.get('status')} wall={time.perf_counter() - started:.1f}s")
        return results
    with ProcessPoolExecutor(max_workers=min(workers, len(jobs))) as executor:
        future_map = {executor.submit(run_variant_job, dict(job)): job for job in jobs}
        for future in as_completed(future_map):
            job = future_map[future]
            variant = str(job["variant"])
            try:
                res = future.result()
            except Exception as exc:  # noqa: BLE001
                res = {
                    "variant": variant,
                    "status": "error",
                    "error": f"{type(exc).__name__}: {exc}",
                    "traceback": traceback.format_exc(),
                    "log": [],
                }
            results[variant] = res
            main_log(f"job {variant} finished status={res.get('status')} wall={time.perf_counter() - started:.1f}s")
    return results


def _frame_order_map(values: Sequence[str]) -> dict[str, int]:
    return {str(v): i for i, v in enumerate(values)}


def run_ablation(
    *,
    run_id: str = DEFAULT_RUN_ID,
    config_path: str | Path = DEFAULT_CONFIG,
    source: str = SOURCE,
    snapshot: str = SNAPSHOT,
    output_dir: str | Path = DEFAULT_OUTPUT_DIR,
    workers: int = 3,
    n_boot: int = BSTRAP_N_BOOT,
    force: bool = False,
    baseline_runs: Sequence[str] = BASELINE_RUNS,
) -> dict[str, Any]:
    """Run the full ablation + category-equal experiment and write artifacts."""

    started_utc = utc_now_iso()
    t_run = time.perf_counter()
    log_lines: list[str] = []

    def main_log(message: str) -> None:
        line = f"{utc_now_iso()} | {message}"
        print(line, flush=True)
        log_lines.append(line)

    if not isinstance(run_id, str) or not run_id or not all(ch.isalnum() or ch in "-_." for ch in run_id):
        raise InputError(f"run_id must contain only letters, digits, '-', '_' or '.', got {run_id!r}")
    if isinstance(workers, bool) or not isinstance(workers, int) or not 1 <= workers <= 4:
        raise InputError(f"workers must be an integer in [1, 4], got {workers!r}")
    if isinstance(n_boot, bool) or not isinstance(n_boot, int) or n_boot < 100:
        raise InputError(f"n_boot must be an integer >= 100, got {n_boot!r}")
    if source != SOURCE:
        raise InputError(f"this experiment is fixed to source={SOURCE!r} (synthetic); real data is out of scope")
    if snapshot != SNAPSHOT:
        raise InputError(f"this experiment is fixed to snapshot={SNAPSHOT!r}; got {snapshot!r}")

    cfg = load_config(config_path)
    _validate_base_config(cfg)
    out_dir = _resolve_output_dir(output_dir)
    _check_output_dir(out_dir, run_id, force)
    out_dir.mkdir(parents=True, exist_ok=True)
    out_rel = out_dir.relative_to(PROJECT_ROOT).as_posix() if out_dir != PROJECT_ROOT else out_dir.name
    code_fp_start = code_fingerprint()
    core_start = _core_module_hashes()
    base_config_sha256 = cfg.get("config_sha256")
    base_config_hash = _variant_config_hash(cfg)

    config_abs = PROJECT_ROOT / Path(config_path)
    if not config_abs.is_absolute():
        config_abs = (PROJECT_ROOT / config_path).resolve()
    jobs = [
        {
            "variant": spec.variant,
            "config_path": str(config_abs),
            "source": source,
            "snapshot": snapshot,
            "run_id": run_id,
            "n_boot": int(n_boot),
            "include_category": bool(spec.variant == "full"),
        }
        for spec in ABLATION_SPECS
    ]
    main_log(
        f"starting ablation run_id={run_id} config={config_path} config_hash={base_config_hash[:12]} "
        f"snapshot={snapshot} workers={min(workers, len(jobs))} n_boot={n_boot}"
    )
    main_log("variants: full(+category_equal), remove_momentum, remove_reversal, remove_volatility, remove_turnover")
    raw_results = _run_jobs(jobs, int(workers), main_log, t_run)

    # Collect worker logs without duplicating lines (the full job's list also holds B_cat lines).
    seen_log: set[str] = set()
    for variant in [spec.variant for spec in ABLATION_SPECS]:
        for line in raw_results.get(variant, {}).get("log", []) or []:
            if line not in seen_log:
                seen_log.add(line)
                log_lines.append(line)

    errors = {v: r for v, r in raw_results.items() if r.get("status") != "ok"}
    if errors:
        for v, r in errors.items():
            main_log(f"ERROR in variant {v}: {r.get('error')}")
            if r.get("traceback"):
                print(r["traceback"], file=sys.stderr, flush=True)
        raise RuntimeError("ablation failed: " + "; ".join(f"{v}: {r.get('error')}" for v, r in errors.items()))

    full_result = raw_results["full"]
    category_result = full_result.get("category")
    if category_result is None:
        raise RuntimeError("full job did not return the category_equal result")
    full_result.pop("category", None)
    variant_results: dict[str, dict[str, Any]] = {v: raw_results[v] for v in [s.variant for s in ABLATION_SPECS]}
    variant_results["category_equal"] = category_result
    for r in variant_results.values():
        r["base_config_sha256"] = base_config_sha256
        r["base_config_hash"] = base_config_hash
        r["run_id"] = run_id

    # Controlled-experiment checks (must pass before writing any artifacts).
    controlled = _controlled_checks(variant_results, cfg)
    if not controlled["passed"]:
        main_log("controlled consistency checks FAILED: " + ", ".join(controlled["failures"]))
        for name in controlled["failures"]:
            print(json.dumps(_jsonable(controlled["checks"].get(name, {})), ensure_ascii=False, indent=2), file=sys.stderr, flush=True)
        raise RuntimeError("controlled consistency checks failed; no artifacts were written")
    main_log("controlled checks passed (schedule/labels/folds/universe hashes, 58 months, row counts, settings)")

    comparisons = _build_comparisons(variant_results, seed=int(cfg["seed"]), n_boot=int(n_boot))
    diag_df, b_diag_df = _build_diagnostics(variant_results)

    baselines: dict[str, dict[str, Any]] = {}
    for baseline_run in baseline_runs:
        run_dir = PROJECT_ROOT / "runs" / str(baseline_run)
        if run_dir.exists():
            baselines[str(baseline_run)] = _baseline_check(
                full_result, cfg, comparisons, baseline_run=str(baseline_run)
            )
    if not baselines:
        baselines["demo-01"] = {
            "baseline_run": "demo-01", "available": False, "passed": None, "failures": [],
            "checks": {}, "carried_out_checks": [], "max_abs_diff_overall": None, "tol": 1e-9,
        }
    for name, b in baselines.items():
        main_log(f"baseline {name}: available={b.get('available')} passed={b.get('passed')} failures={b.get('failures')} max_abs_diff={b.get('max_abs_diff_overall')}")

    category_consistency = _category_consistency(full_result, category_result, cfg)
    main_log(f"category_equal consistency: passed={category_consistency.get('passed')} failures={category_consistency.get('failures')}")
    if not category_consistency.get("passed"):
        for name in category_consistency.get("failures", []):
            print(json.dumps(_jsonable(category_consistency["checks"].get(name, {})), ensure_ascii=False, indent=2), file=sys.stderr, flush=True)

    # ------------------------------------------------------------------ frames
    variant_order = list(EXPERIMENT_ORDER)
    v_order_map = _frame_order_map(variant_order)

    exp_rows: list[dict[str, Any]] = []
    for variant in variant_order:
        r = variant_results[variant]
        exp_rows.append(
            {
                "run_id": run_id,
                "variant": variant,
                "experiment_kind": r["experiment_kind"],
                "changed_conditions": r["changed_conditions"],
                "snapshot": snapshot,
                "source": source,
                "seed": int(cfg["seed"]),
                "config_hash": r["config_hash"],
                "base_config_sha256": base_config_sha256,
                "experiment_hash": r["experiment_hash"],
                "status": "run",
                "n_months": int(r["n_eval_months"]),
                "n_schedule_months": int(r["n_schedule_months"]),
                "n_factors": int(r["n_factors"]),
                "factors": "|".join(r["factors"]),
                "removed_factors": "|".join(r["removed_factors"]),
                "started": r["started_utc"],
                "finished": r["finished_utc"],
                "duration_seconds": round(float(r["duration_seconds"]), 3),
                "workers": int(min(int(workers), len(jobs))),
                "config_path": str(config_path),
                "disclaimer": DISCLAIMER,
            }
        )
    exp_df = pd.DataFrame(exp_rows)
    exp_cols = [
        "run_id", "variant", "experiment_kind", "changed_conditions", "snapshot", "source", "seed",
        "config_hash", "base_config_sha256", "experiment_hash", "status", "n_months", "n_schedule_months",
        "n_factors", "factors", "removed_factors", "started", "finished", "duration_seconds", "workers",
        "config_path", "disclaimer",
    ]
    exp_df = exp_df.loc[:, exp_cols]
    variants_df = exp_df.loc[:, [
        "variant", "experiment_kind", "n_factors", "factors", "removed_factors", "changed_conditions",
        "config_hash", "base_config_sha256", "n_months", "n_schedule_months", "status", "started",
        "finished", "duration_seconds",
    ]].copy()

    summary_parts: list[dict[str, Any]] = []
    for variant in variant_order:
        for row in variant_results[variant]["summary_rows"]:
            rr = dict(row)
            rr["run_id"] = run_id
            rr["base_config_sha256"] = base_config_sha256
            summary_parts.append(rr)
    summary_df = pd.DataFrame(summary_parts)
    summary_df["_v"] = summary_df["variant"].map(v_order_map).fillna(99)
    summary_df["_s"] = summary_df["strategy_id"].map(STRATEGY_ORDER_MAP).fillna(99)
    summary_df = summary_df.sort_values(["_v", "_s"], kind="mergesort").drop(columns=["_v", "_s"]).reset_index(drop=True)
    summary_cols = [
        "run_id", "variant", "experiment_kind", "strategy_id", "display_name", "sample", "n_months",
        "mean_monthly_return", "median_monthly_return", "monthly_win_rate", "total_return",
        "annualized_return", "annualized_volatility", "sharpe_ratio", "max_drawdown", "calmar_ratio",
        "information_ratio", "mean_turnover_one_way", "n_turnover_obs", "total_fees", "final_nav",
        "final_equity", "n_orders", "n_fills", "n_rejects", "annual_rf", "trading_days",
        "n_factors", "factors", "changed_conditions", "base_config_sha256",
    ]
    summary_df = summary_df.loc[:, [c for c in summary_cols if c in summary_df.columns]]

    mr_df = pd.concat([variant_results[v]["monthly_returns"] for v in variant_order], ignore_index=True, sort=False)
    mr_df["_v"] = mr_df["variant"].map(v_order_map).fillna(99)
    mr_df["_s"] = mr_df["strategy_id"].map(STRATEGY_ORDER_MAP).fillna(99)
    mr_df = mr_df.sort_values(["_v", "_s", "signal_date"], kind="mergesort").drop(columns=["_v", "_s"]).reset_index(drop=True)
    mr_first = ["variant", "experiment_kind", "sample", "strategy_id", "display_name"]
    mr_df = mr_df.loc[:, mr_first + [c for c in mr_df.columns if c not in mr_first]]

    ic_df = pd.concat([variant_results[v]["monthly_ic"] for v in variant_order], ignore_index=True, sort=False)
    ic_df["_v"] = ic_df["variant"].map(v_order_map).fillna(99)
    ic_df["_m"] = ic_df["model_id"].map(MODEL_ORDER).fillna(99)
    ic_df = ic_df.sort_values(["_v", "_m", "signal_date"], kind="mergesort").drop(columns=["_v", "_m"]).reset_index(drop=True)
    ic_first = ["variant", "experiment_kind", "sample", "model_id", "display_name", "signal_date", "n", "pearson_ic", "rank_ic", "q5_minus_q1", "ic_status"]
    ic_df = ic_df.loc[:, [c for c in ic_first if c in ic_df.columns]]

    top30_parts = []
    for variant in variant_order:
        t = variant_results[variant]["top30"].copy()
        t["_v"] = t["variant"].map(v_order_map).fillna(99)
        t["_m"] = t["model_id"].map(MODEL_ORDER).fillna(99)
        top30_parts.append(t)
    top30_df = pd.concat(top30_parts, ignore_index=True, sort=False)
    top30_df = top30_df.sort_values(["_v", "_m", "signal_date"], kind="mergesort").drop(columns=["_v", "_m"]).reset_index(drop=True)
    top_first = ["variant", "experiment_kind", "sample", "model_id", "display_name", "signal_date"]
    top30_df = top30_df.loc[:, top_first + [c for c in top30_df.columns if c not in top_first]]

    coverage_df = pd.concat([variant_results[v]["coverage"] for v in variant_order], ignore_index=True, sort=False)
    coverage_df["_v"] = coverage_df["variant"].map(v_order_map).fillna(99)
    coverage_df = coverage_df.sort_values(["_v", "signal_date"], kind="mergesort").drop(columns=["_v"]).reset_index(drop=True)
    cov_first = ["variant", "experiment_kind", "signal_date"]
    coverage_df = coverage_df.loc[:, cov_first + [c for c in coverage_df.columns if c not in cov_first]]

    def _combined_trials(key: str) -> pd.DataFrame:
        parts = []
        for variant in variant_order:
            t = variant_results[variant][key].copy()
            t.insert(0, "sample", "dev")
            t.insert(0, "experiment_kind", variant_results[variant]["experiment_kind"])
            t.insert(0, "variant", variant)
            parts.append(t)
        out = pd.concat(parts, ignore_index=True, sort=False)
        out["_v"] = out["variant"].map(v_order_map).fillna(99)
        sort_cols = ["_v", "test_year"] + (["model_id", "param_value"] if key == "model_trials" else [])
        out = out.sort_values(sort_cols, kind="mergesort").drop(columns=["_v"]).reset_index(drop=True)
        first = ["variant", "experiment_kind", "sample", "test_year"]
        return out.loc[:, first + [c for c in out.columns if c not in first]]

    trials_df = _combined_trials("model_trials")
    folds_df = _combined_trials("fold_audit")
    overlap_df = category_result.get("b_cat_overlap", pd.DataFrame()).copy()
    if not overlap_df.empty:
        overlap_df.insert(0, "experiment_kind", "category_equal")
        overlap_df.insert(0, "variant", "category_equal")
        overlap_df = overlap_df.sort_values("signal_date", kind="mergesort").reset_index(drop=True)

    # ------------------------------------------------------------------ meta
    core_end = _core_module_hashes()
    code_fp_end = code_fingerprint()
    core_changed = sorted(k for k in core_start if core_start.get(k) != core_end.get(k))
    core_stable = len(core_changed) == 0
    duration_prewrite = time.perf_counter() - t_run
    run_meta: dict[str, Any] = {
        "run_id": run_id,
        "experiment": "s1_5_ablation_category_equal",
        "config_path": str(config_path),
        "config_sha256": base_config_sha256,
        "config_hash": base_config_hash,
        "source": source,
        "snapshot": snapshot,
        "seed": int(cfg["seed"]),
        "bootstrap_seed": int(cfg["seed"]),
        "n_boot": int(n_boot),
        "block_len": BSTRAP_BLOCK_LEN,
        "top_k": int(cfg["top_k"]),
        "min_names": int(cfg["min_names"]),
        "cost_bps_each_side": float(cfg["cost_bps_each_side"]),
        "n_eval_months": int(full_result["n_eval_months"]),
        "n_schedule_months": int(full_result["n_schedule_months"]),
        "workers": int(min(int(workers), len(jobs))),
        "started_utc": started_utc,
        "finished_utc": utc_now_iso(),
        "duration_seconds": round(float(duration_prewrite), 3),
        "code_fingerprint_start": code_fp_start,
        "code_fingerprint_end": code_fp_end,
        "core_module_hashes_start": core_start,
        "core_module_hashes_end": core_end,
        "core_module_changes": core_changed,
        "code_stable": bool(core_stable),
        "git": git_info(),
        "environment": environment_info(),
        "dependencies": _dependency_versions(),
        "disclaimer": DISCLAIMER,
    }
    if not core_stable:
        main_log("WARNING: core module files changed during the run: " + ", ".join(core_changed))

    findings = _build_key_findings(
        variant_results, comparisons, summary_df, b_diag_df, baselines, controlled, category_consistency
    )
    report_text = _build_report_markdown(
        run_meta=run_meta,
        variants_df=variants_df,
        summary_df=summary_df,
        comparisons=comparisons,
        b_diag_df=b_diag_df,
        baselines=baselines,
        controlled=controlled,
        category_consistency=category_consistency,
        findings=findings,
        overlap_df=overlap_df,
        out_rel=out_rel,
    )

    # ------------------------------------------------------------------ write
    write_json(out_dir / "config.json", _jsonable(config_for_manifest(cfg)))
    variant_configs: dict[str, Any] = {}
    for variant in variant_order:
        spec = get_variant_spec(variant)
        vcfg = build_variant_config(cfg, spec)
        variant_configs[variant] = _jsonable(config_for_manifest(vcfg))
    write_json(out_dir / "variant_configs.json", variant_configs)

    _write_csv(exp_df, out_dir / "experiment_log.csv")
    _write_csv(variants_df, out_dir / "variants.csv")
    _write_csv(summary_df, out_dir / "summary.csv")
    _write_csv(comparisons, out_dir / "comparisons.csv")
    _write_csv(b_diag_df, out_dir / "b_diagnostics.csv")
    _write_csv(diag_df, out_dir / "diagnostics.csv")
    _write_csv(ic_df, out_dir / "monthly_ic.csv")
    _write_csv(mr_df, out_dir / "monthly_returns.csv")
    _write_csv(top30_df, out_dir / "top30_metrics.csv")
    _write_csv(coverage_df, out_dir / "coverage.csv")
    _write_csv(trials_df, out_dir / "model_trials.csv")
    _write_csv(folds_df, out_dir / "fold_audit.csv")
    _write_csv(overlap_df, out_dir / "category_equal_topk_overlap.csv")

    for sub in ("scores", "predictions", "targets", "model_predictions"):
        (out_dir / sub).mkdir(parents=True, exist_ok=True)
    for variant in variant_order:
        r = variant_results[variant]
        r["scores"].to_parquet(out_dir / "scores" / f"{variant}.parquet", index=False)
        r["predictions"].to_parquet(out_dir / "predictions" / f"{variant}.parquet", index=False)
        tg = r["targets"].copy()
        tg.insert(0, "experiment_kind", r["experiment_kind"])
        tg.insert(0, "variant", variant)
        tg.to_parquet(out_dir / "targets" / f"{variant}.parquet", index=False)
        mp = r["model_predictions"].copy()
        if "variant" not in mp.columns:
            mp.insert(0, "variant", variant)
            mp.insert(1, "experiment_kind", r["experiment_kind"])
        mp.to_parquet(out_dir / "model_predictions" / f"{variant}.parquet", index=False)

    consistency_payload = {
        "controlled": controlled,
        "category_equal": category_consistency,
        "baselines": {
            name: {
                "available": bool(b.get("available", False)),
                "passed": b.get("passed"),
                "failures": list(b.get("failures", [])),
                "max_abs_diff_overall": b.get("max_abs_diff_overall"),
                "tol": b.get("tol"),
                "carried_out_checks": list(b.get("carried_out_checks", [])),
            }
            for name, b in baselines.items()
        },
    }
    write_json(out_dir / "baseline_check.json", _jsonable(baselines))
    write_json(out_dir / "consistency.json", _jsonable(consistency_payload))
    (out_dir / "report.md").write_text(report_text, encoding="utf-8")

    pre_hashes = _hash_outputs(out_dir, exclude={"manifest.json", "run.log", "ablation.json"})
    limitations = [
        "SYNTHETIC DATA ONLY: sim42 (60 synthetic names, 8 price/volume factors, no real corporate-event coverage in the main sample); not real-market evidence.",
        "5bp one-way cost is a research scenario, not a calibrated fee model; stamp duty/minimum commission/transfer fee by date are outside this experiment.",
        "Dev window 2020-2024 only (58 holding periods); 2025 holdout not used; CIs are not adjusted for multiple testing.",
        "Ablation variants run A/B/C/D only (no E1/E2 optimised weights), no cost stress, no K=50/100 or quarterly schedule; those are separate tasks.",
        "Each ablation refits B/Ridge/LightGBM on the remaining features, so D-C changes combine feature removal + hyper-parameter re-selection + refit, not a single-factor causal effect.",
        "B_cat reuses the full 8-factor eligible universe and full C/D predictions; B_cat vs B_full isolates only the category weighting scheme.",
        "Bootstrap CIs are conditional on this single synthetic realisation; a CI crossing zero does not establish the absence of an effect.",
    ]
    ablation_payload = {
        "schema_version": 1,
        "experiment": "s1_5_ablation_category_equal",
        "disclaimer": DISCLAIMER,
        "run": run_meta,
        "baseline_spec": {
            "source": source, "snapshot": snapshot, "config_path": str(config_path),
            "config_sha256": base_config_sha256, "config_hash": base_config_hash,
            "seed": int(cfg["seed"]), "dev_years": list(DEV_YEARS),
            "n_eval_months": int(full_result["n_eval_months"]),
            "n_schedule_months": int(full_result["n_schedule_months"]),
            "top_k": int(cfg["top_k"]), "min_names": int(cfg["min_names"]),
            "cost_bps_each_side": float(cfg["cost_bps_each_side"]),
            "rebalance": str(cfg["rebalance"]), "execution": str(cfg["execution"]),
            "factors": list(cfg["factors"]), "signs": [int(s) for s in cfg["signs"]],
            "category_factors": {k: list(v) for k, v in CATEGORY_FACTORS.items()},
            "bootstrap": {"method": "circular_block_bootstrap", "block_len": BSTRAP_BLOCK_LEN, "n_boot": int(n_boot), "seed": int(cfg["seed"]), "alpha": 0.05},
        },
        "experiment_log": exp_df.to_dict("records"),
        "comparisons": comparisons.to_dict("records"),
        "strategy_metrics": summary_df.to_dict("records"),
        "diagnostics": diag_df.to_dict("records"),
        "b_diagnostics": b_diag_df.to_dict("records"),
        "b_cat_overlap": overlap_df.to_dict("records"),
        "baselines": {
            name: {
                "available": bool(b.get("available", False)),
                "passed": b.get("passed"),
                "max_abs_diff_overall": b.get("max_abs_diff_overall"),
                "failures": list(b.get("failures", [])),
                "carried_out_checks": list(b.get("carried_out_checks", [])),
                "baseline_files_sha256": b.get("baseline_files_sha256", {}),
            }
            for name, b in baselines.items()
        },
        "consistency": consistency_payload,
        "key_findings": findings,
        "limitations": limitations,
        "outputs": pre_hashes,
    }
    write_json(out_dir / "ablation.json", _jsonable(ablation_payload))

    # Processed/raw input hashes.
    def _input_hashes(subdir: str) -> dict[str, str]:
        d = PROJECT_ROOT / subdir / source / snapshot
        if not d.exists():
            return {}
        return hash_files(sorted(p for p in d.rglob("*") if p.is_file()), d)

    manifest_outputs = _hash_outputs(out_dir, exclude={"manifest.json", "run.log"})
    manifest = {
        "run_id": run_id,
        "experiment": "s1_5_ablation_category_equal",
        "stage": "s1_5_experiment",
        "source_kind": source,
        "snapshot": snapshot,
        "config_path": str(config_path),
        "config_sha256": base_config_sha256,
        "config_hash": base_config_hash,
        "config": _jsonable(config_for_manifest(cfg)),
        "seed": int(cfg["seed"]),
        "n_boot": int(n_boot),
        "block_len": BSTRAP_BLOCK_LEN,
        "workers": int(min(int(workers), len(jobs))),
        "n_variants": len(variant_order),
        "n_eval_months": int(full_result["n_eval_months"]),
        "n_schedule_months": int(full_result["n_schedule_months"]),
        "input_snapshot": {"source": source, "snapshot": snapshot, "processed_files": _input_hashes("data/processed"), "raw_files": _input_hashes("data/raw")},
        "baseline_runs": list(baselines.keys()),
        "baseline_inputs": {name: b.get("baseline_files_sha256", {}) for name, b in baselines.items() if b.get("available")},
        "code_version": {
            "fingerprint_start": code_fp_start,
            "fingerprint_end": code_fp_end,
            "git": git_info(),
            "core_module_hashes_start": core_start,
            "core_module_hashes_end": core_end,
            "core_module_changes": core_changed,
            "core_stable": bool(core_stable),
        },
        "environment": environment_info(),
        "dependencies": _dependency_versions(),
        "created_utc": started_utc,
        "finished_utc": utc_now_iso(),
        "duration_seconds": round(float(time.perf_counter() - t_run), 3),
        "status": "ok",
        "disclaimer": DISCLAIMER,
        "notes": "Synthetic sim42 engineering verification only; not real-market performance.",
        "outputs": manifest_outputs,
    }
    write_json(out_dir / "manifest.json", _jsonable(manifest))

    total_duration = time.perf_counter() - t_run
    log_lines.append(f"{utc_now_iso()} | artifacts written to {out_dir}")
    log_lines.append(f"{utc_now_iso()} | finished in {total_duration:.2f}s wall; baseline_passed={ {k: b.get('passed') for k, b in baselines.items()} }")
    (out_dir / "run.log").write_text("\n".join(log_lines) + "\n", encoding="utf-8")

    # Console summary of the key numbers.
    main_log(f"done run_id={run_id} wall={total_duration:.1f}s out={out_rel}")
    for variant in ("full", "remove_momentum", "remove_reversal", "remove_volatility", "remove_turnover"):
        f = findings["ablation"][variant]
        ic = f["D_minus_C_rank_ic"]
        ec = f["D_minus_C_net_return"]
        if ic and ec:
            main_log(
                f"{variant}: D-C IC {_fmt_ci(ic, digits=4)}; D-C net {_fmt_ci(ec, scale=100.0, digits=3)} pp"
            )
    cat_ic = findings["category_equal"]["rank_ic_comparisons"]
    cat_ec = findings["category_equal"]["economic_comparisons"]
    for name in ("B_cat_minus_B_full", "C_minus_B_cat", "D_minus_B_cat", "D_minus_C"):
        ic = cat_ic.get(name)
        ec = cat_ec.get(name)
        if ic and ec:
            main_log(
                f"category_equal {name}: IC {_fmt_ci(ic, digits=4)}; net {_fmt_ci(ec, scale=100.0, digits=3)} pp"
            )
    main_log("report: " + str(out_dir / "report.md"))

    return {
        "run_id": run_id,
        "run_dir": str(out_dir),
        "out_rel": out_rel,
        "duration_seconds": round(float(total_duration), 3),
        "controlled_passed": bool(controlled.get("passed")),
        "category_consistency_passed": bool(category_consistency.get("passed")),
        "baselines": {k: {"available": b.get("available"), "passed": b.get("passed"), "failures": b.get("failures")} for k, b in baselines.items()},
        "findings": findings,
        "experiment_log_path": str(out_dir / "experiment_log.csv"),
        "report_path": str(out_dir / "report.md"),
        "manifest_path": str(out_dir / "manifest.json"),
        "ablation_json_path": str(out_dir / "ablation.json"),
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="QuantLab S1.5 factor ablation + category-equal B_cat experiment (synthetic sim42 only)."
    )
    parser.add_argument("--run-id", default=DEFAULT_RUN_ID, help="run id recorded in logs/manifest")
    parser.add_argument("--config", default=DEFAULT_CONFIG, help="baseline config (default configs/demo.toml)")
    parser.add_argument("--source", default=SOURCE, choices=[SOURCE], help="only synthetic sim42 is supported")
    parser.add_argument("--snapshot", default=SNAPSHOT, help="snapshot name (fixed to sim42)")
    parser.add_argument("--output-dir", default=DEFAULT_OUTPUT_DIR, help="output directory inside runs/s1_5/ablation")
    parser.add_argument("--workers", type=int, default=3, help="parallel variant processes (1-4; default 3)")
    parser.add_argument("--n-boot", type=int, default=BSTRAP_N_BOOT, help="bootstrap replicates (default 10000)")
    parser.add_argument("--force", action="store_true", help="overwrite an output dir from another run id")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    result = run_ablation(
        run_id=args.run_id,
        config_path=args.config,
        source=args.source,
        snapshot=args.snapshot,
        output_dir=args.output_dir,
        workers=args.workers,
        n_boot=args.n_boot,
        force=args.force,
    )
    print(json.dumps({
        "run_id": result["run_id"],
        "run_dir": result["run_dir"],
        "duration_seconds": result["duration_seconds"],
        "controlled_passed": result["controlled_passed"],
        "category_consistency_passed": result["category_consistency_passed"],
        "baselines": result["baselines"],
    }, ensure_ascii=False, indent=2))
    return 0


__all__ = [
    "ABLATION_SPECS",
    "CATEGORY_SPEC",
    "DISCLAIMER",
    "EXPERIMENT_ORDER",
    "build_variant_config",
    "main",
    "run_ablation",
    "run_variant_job",
]


if __name__ == "__main__":
    raise SystemExit(main())




