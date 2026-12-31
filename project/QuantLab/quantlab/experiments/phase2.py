"""Phase-2 multi-seed calibration, power and minimum-variance runner.

Run from the project root, e.g.:

    python -m quantlab.experiments.phase2 pilot --workers 6
    python -m quantlab.experiments.phase2 calibration --workers 8
    python -m quantlab.experiments.phase2 minvar --workers 8

The runner stores one compact JSON per (scenario, seed) so a long run can be
resumed without recomputing completed seeds.  It never overwrites the frozen
sim42 snapshot and always labels results as synthetic engineering evidence.
"""

from __future__ import annotations

import argparse
import copy
import json
import math
import os
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

import numpy as np
import pandas as pd

from ..artifacts import PROJECT_ROOT, canonical_json, code_fingerprint, configure_logging, sha256_file, utc_now_iso
from ..config import load_config
from ..data.calendar import build_schedule
from ..data.ingest import apply_cutoff
from ..models import make_folds, run_model_cv
from ..pipeline import (
    DEV_YEARS,
    _A_targets,
    _B_targets,
    _compute_scores_for_schedule,
    _load_history_returns,
    _make_E_targets,
    _require_schedule,
    _score_frame_for_eval,
    _score_panel,
    _targets_from_predictions,
)
from ..backtest.engine import run_strategy
from ..reporting.performance import summarise_strategy
from ..research.diagnostics import evaluate_signals
from ..research.labels import build_labels
from .phase2_dgp import build_market

PILOT_SEEDS: list[int] = [501, 502, 503]
CALIBRATION_SEEDS: list[int] = list(range(1001, 1101))
MINVAR_SEEDS: list[int] = list(range(2001, 2051))
MAIN_STRATEGIES: list[str] = ["A_equal_weight", "B_equal_score", "C_ridge", "D_lightgbm"]
MINVAR_STRATEGIES: list[str] = ["A_equal_weight", "D_lightgbm", "E1_inverse_vol", "E2_min_variance"]


def _clean(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {str(k): _clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean(v) for v in obj]
    if isinstance(obj, (pd.Timestamp,)):
        return pd.Timestamp(obj).isoformat()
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


def _monthly_vol_from_nav(nav: pd.DataFrame, periods: pd.DataFrame) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    if nav is None or nav.empty or periods is None or periods.empty:
        return out
    nd = nav.copy()
    nd["date"] = pd.to_datetime(nd["date"])
    nd = nd.sort_values("date")
    for row in periods.itertuples(index=False):
        start = pd.Timestamp(row.start_date)
        end = pd.Timestamp(row.end_date)
        g = nd.loc[(nd["date"] >= start) & (nd["date"] < end), "return"]
        r = pd.to_numeric(g, errors="coerce").dropna()
        vol = float(r.std(ddof=1) * np.sqrt(252.0)) if len(r) >= 2 else float("nan")
        out.append({
            "signal_date": pd.Timestamp(row.signal_date).strftime("%Y-%m-%d"),
            "start_date": start.strftime("%Y-%m-%d"),
            "end_date": end.strftime("%Y-%m-%d"),
            "realized_vol_ann": vol,
            "n_days": int(len(r)),
        })
    return out


def evaluate_market(
    tables: Mapping[str, pd.DataFrame],
    cfg: Mapping[str, Any],
    *,
    scenario: str,
    seed: int,
    minvar: bool = False,
    validate: bool = False,
) -> dict[str, Any]:
    """Run the frozen baseline protocol once for one synthetic market."""

    t0 = time.perf_counter()
    cfg = copy.deepcopy(dict(cfg))
    cfg["seed"] = int(seed)
    # Data seed varies; model stochastic seed stays at the frozen config value (42).
    tables_cut = apply_cutoff(tables, cfg["dev_end"])
    schedule = _require_schedule(build_schedule(
        tables_cut["calendar"], cfg["signal_start"], cfg["dev_end"], data_end=cfg["dev_end"]
    ))
    features, scores, targets_b, coverage = _compute_scores_for_schedule(tables_cut, schedule, cfg)
    labels = build_labels(schedule, tables_cut["bars"], tables_cut["events"])
    score_panel = _score_panel(scores, cfg)
    folds = make_folds(labels, cfg, years=DEV_YEARS)
    predictions, model_trials, fold_audit = run_model_cv(score_panel, labels, folds, cfg)
    eval_schedule = schedule.loc[pd.to_datetime(schedule["signal_date"]).dt.year.isin(DEV_YEARS)].copy()
    eval_dates = list(pd.to_datetime(eval_schedule["signal_date"]))
    scores_eval = _score_frame_for_eval(scores, predictions, eval_dates)
    labels_eval = labels.loc[pd.to_datetime(labels["signal_date"]).isin(eval_dates)].copy()
    monthly_ic, _ = evaluate_signals(scores_eval, labels_eval)

    ridge_pred = predictions.loc[predictions["model_id"] == "ridge"]
    lgbm_pred = predictions.loc[predictions["model_id"] == "lightgbm"]
    targets: dict[str, pd.DataFrame] = {}
    if minvar:
        strategies = list(MINVAR_STRATEGIES)
        targets["A_equal_weight"] = _A_targets(scores, eval_dates, cfg)
        targets["D_lightgbm"] = _targets_from_predictions(lgbm_pred, cfg).drop(columns=["model_id"], errors="ignore")
        history = _load_history_returns(tables_cut["bars"], tables_cut["calendar"])
        e1, e1_audit = _make_E_targets(lgbm_pred, eval_dates, history, "inverse_vol", cfg)
        e2, e2_audit = _make_E_targets(lgbm_pred, eval_dates, history, "min_variance", cfg)
        targets["E1_inverse_vol"] = e1
        targets["E2_min_variance"] = e2
        weight_audit = [dict(r, mode="inverse_vol") for r in e1_audit] + [dict(r, mode="min_variance") for r in e2_audit]
    else:
        strategies = list(MAIN_STRATEGIES)
        targets["A_equal_weight"] = _A_targets(scores, eval_dates, cfg)
        targets["B_equal_score"] = _B_targets(targets_b, eval_dates)
        targets["C_ridge"] = _targets_from_predictions(ridge_pred, cfg).drop(columns=["model_id"], errors="ignore")
        targets["D_lightgbm"] = _targets_from_predictions(lgbm_pred, cfg).drop(columns=["model_id"], errors="ignore")
        weight_audit = []

    market = {k: tables_cut[k] for k in ("bars", "security_rules", "events", "calendar") if k in tables_cut}
    monthly_ic_rows = [
        {
            "signal_date": pd.Timestamp(r.signal_date).strftime("%Y-%m-%d"),
            "model_id": str(r.model_id),
            "rank_ic": float(r.rank_ic) if pd.notna(r.rank_ic) else None,
            "n": int(r.n),
        }
        for r in monthly_ic.itertuples(index=False)
    ]
    monthly_return_rows: list[dict[str, Any]] = []
    monthly_vol_rows: list[dict[str, Any]] = []
    summaries: list[dict[str, Any]] = []
    for sid in strategies:
        tg = targets.get(sid, pd.DataFrame())
        res = run_strategy(
            eval_schedule, tg, market, cfg, strategy_id=sid, initial_cash=float(cfg["initial_cash"])
        )
        mr = res["monthly_returns"]
        for row in mr.to_dict("records"):
            monthly_return_rows.append({
                "signal_date": pd.Timestamp(row["signal_date"]).strftime("%Y-%m-%d"),
                "start_date": pd.Timestamp(row["start_date"]).strftime("%Y-%m-%d"),
                "end_date": pd.Timestamp(row["end_date"]).strftime("%Y-%m-%d"),
                "strategy_id": sid,
                "return": float(row["return"]),
                "turnover": float(row["turnover"]),
                "fees": float(row["fees"]),
                "is_initial_build": bool(row["is_initial_build"]),
            })
        for rec in _monthly_vol_from_nav(res["nav_daily"], mr):
            monthly_vol_rows.append({"strategy_id": sid, **rec})
        sm = summarise_strategy(
            sample="dev", strategy_id=sid, monthly_returns=mr, nav_daily=res["nav_daily"],
            benchmark_returns=None, annual_rf=float(cfg["annual_rf"]), trading_days=int(cfg["trading_days"]),
        )
        nav = res["nav_daily"]
        if nav is not None and not nav.empty and "equity" in nav.columns:
            eq = pd.to_numeric(nav["equity"], errors="coerce")
            cash = pd.to_numeric(nav["cash"], errors="coerce")
            sm["avg_cash_weight"] = float((cash / eq).dropna().mean())
            sm["avg_invested_ratio"] = float(1.0 - sm["avg_cash_weight"])
        summaries.append(sm)
    took = time.perf_counter() - t0
    return _clean({
        "meta": {
            "scenario": scenario,
            "seed": int(seed),
            "minvar": bool(minvar),
            "n_signals_all": int(len(schedule)),
            "n_months": int(len(eval_schedule)),
            "signal_start": str(eval_schedule["signal_date"].min().date()),
            "signal_end": str(eval_schedule["signal_date"].max().date()),
            "n_folds": int(len(folds)),
            "n_predictions": int(len(predictions)),
            "validate": bool(validate),
            "took_s": float(took),
            "finished_utc": utc_now_iso(),
            "status": "ok",
        },
        "monthly_ic": monthly_ic_rows,
        "monthly_returns": monthly_return_rows,
        "monthly_vol": monthly_vol_rows,
        "summary": summaries,
        "weight_audit": weight_audit,
    })


def _raw_path(out_dir: Path, scenario: str, seed: int) -> Path:
    return out_dir / "raw" / f"{scenario}_{int(seed)}.json"


def _read_raw(path: Path) -> dict[str, Any] | None:
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    if not isinstance(obj, dict) or obj.get("meta", {}).get("status") != "ok":
        return None
    return obj


def _run_task(task: dict[str, Any]) -> dict[str, Any]:
    out_path = Path(task["out_path"])
    t0 = time.perf_counter()
    if task.get("resume", True) and _read_raw(out_path) is not None:
        return {"scenario": task["scenario"], "seed": task["seed"], "status": "skipped", "out_path": str(out_path), "took_s": 0.0}
    try:
        cfg = load_config(task["config_path"])
        cfg["seed"] = int(task["seed"])
        tables, meta = build_market(
            cfg, int(task["seed"]), task["scenario"],
            strength=task.get("strength"), validate=bool(task.get("validate", False)),
        )
        rec = evaluate_market(
            tables, cfg, scenario=task["scenario"], seed=int(task["seed"]),
            minvar=bool(task.get("minvar", False)), validate=bool(task.get("validate", False)),
        )
        rec["meta"]["took_s"] = float(time.perf_counter() - t0)
        rec["meta"]["config_path"] = str(task["config_path"])
        rec["meta"]["config_sha256"] = sha256_file(task["config_path"])
        rec["meta"]["code_fingerprint"] = code_fingerprint()
        rec["meta"]["protocol_sha256"] = task.get("protocol_sha256")
        out_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = out_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(_clean(rec), ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
        os.replace(tmp, out_path)
        return {"scenario": task["scenario"], "seed": task["seed"], "status": "ok", "out_path": str(out_path), "took_s": float(time.perf_counter() - t0)}
    except Exception as exc:  # keep one failed seed from killing the whole batch
        return {"scenario": task["scenario"], "seed": task["seed"], "status": "error", "error": f"{type(exc).__name__}: {exc}", "out_path": str(out_path), "took_s": float(time.perf_counter() - t0)}


def run_tasks(tasks: Sequence[dict[str, Any]], *, workers: int = 8, label: str = "phase2") -> list[dict[str, Any]]:
    logger = configure_logging()
    results: list[dict[str, Any]] = []
    if workers <= 1:
        for i, task in enumerate(tasks, 1):
            res = _run_task(task)
            results.append(res)
            logger.info("[%s] %d/%d %s seed=%s status=%s took=%.1fs", label, i, len(tasks), res["scenario"], res["seed"], res["status"], res["took_s"])
        return results
    with ProcessPoolExecutor(max_workers=int(workers)) as ex:
        futs = [ex.submit(_run_task, t) for t in tasks]
        for i, fut in enumerate(as_completed(futs), 1):
            res = fut.result()
            results.append(res)
            logger.info("[%s] %d/%d %s seed=%s status=%s took=%.1fs", label, i, len(tasks), res["scenario"], res["seed"], res["status"], res["took_s"])
    return results


def _parse_seeds(text: str) -> list[int]:
    text = str(text).strip()
    if ":" in text:
        a, b = text.split(":", 1)
        return list(range(int(a), int(b) + 1))
    if "-" in text:
        a, b = text.split("-", 1)
        return list(range(int(a), int(b) + 1))
    return [int(x) for x in text.split(",") if x.strip()]


def _protocol_defaults() -> dict[str, Any]:
    return {
        "version": "1.0",
        "pilot_seeds": PILOT_SEEDS,
        "calibration_seeds": CALIBRATION_SEEDS,
        "minvar_seeds": MINVAR_SEEDS,
        "scenarios": ["null", "linear", "nonlinear"],
        "strengths": {"linear": 0.04, "nonlinear": 0.04},
        "block_lengths": [1, 3, 6, 12],
        "primary_block_length": 6,
        "n_boot": 10000,
        "bootstrap_seed_offset": 20260000,
        "minvar_scenario": "vol_regime",
    }


def _load_protocol(path: str | Path | None) -> dict[str, Any]:
    if path is None:
        return _protocol_defaults()
    p = Path(path)
    if not p.is_absolute():
        p = PROJECT_ROOT / p
    if not p.exists():
        raise FileNotFoundError(f"protocol not found: {p}")
    obj = _protocol_defaults()
    obj.update(json.loads(p.read_text(encoding="utf-8")))
    return obj


def _read_records(out_dir: Path, scenario: str | None = None) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    raw = out_dir / "raw"
    if not raw.exists():
        return out
    for p in sorted(raw.glob("*.json")):
        rec = _read_raw(p)
        if rec is None:
            continue
        if scenario is not None and rec["meta"].get("scenario") != scenario:
            continue
        out.append(rec)
    return out


def pilot_summary(out_dir: Path) -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    for rec in _read_records(out_dir):
        meta = rec["meta"]
        ic = pd.DataFrame(rec["monthly_ic"])
        ret = pd.DataFrame(rec["monthly_returns"])
        row: dict[str, Any] = {"scenario": meta["scenario"], "seed": meta["seed"], "took_s": meta.get("took_s")}
        if not ic.empty:
            for mid, g in ic.groupby("model_id"):
                row[f"ic_{mid}"] = float(pd.to_numeric(g["rank_ic"], errors="coerce").mean())
            d = ic.loc[ic["model_id"] == "lightgbm"].set_index("signal_date")["rank_ic"]
            c = ic.loc[ic["model_id"] == "ridge"].set_index("signal_date")["rank_ic"]
            row["ic_D_minus_C"] = float((d - c).dropna().mean())
        if not ret.empty:
            w = ret.pivot(index="signal_date", columns="strategy_id", values="return")
            for col in w.columns:
                row[f"ret_{col}"] = float(w[col].mean())
            if {"D_lightgbm", "C_ridge"} <= set(w.columns):
                row["ret_D_minus_C"] = float((w["D_lightgbm"] - w["C_ridge"]).dropna().mean())
            if {"C_ridge", "A_equal_weight"} <= set(w.columns):
                row["ret_C_minus_A"] = float((w["C_ridge"] - w["A_equal_weight"]).dropna().mean())
            if {"D_lightgbm", "A_equal_weight"} <= set(w.columns):
                row["ret_D_minus_A"] = float((w["D_lightgbm"] - w["A_equal_weight"]).dropna().mean())
        rows.append(row)
    return pd.DataFrame(rows)


def _cmd_pilot(args: argparse.Namespace) -> int:
    out = Path(args.out) if args.out else (PROJECT_ROOT / "runs" / "phase2_pilot")
    seeds = _parse_seeds(args.seeds) if args.seeds else PILOT_SEEDS
    scenarios = [s.strip() for s in args.scenarios.split(",") if s.strip()]
    strengths = [float(x) for x in args.strengths.split(",") if x.strip()]
    config_path = str(Path(args.config).resolve()) if Path(args.config).is_absolute() else str((PROJECT_ROOT / args.config).resolve())
    tasks: list[dict[str, Any]] = []
    for scenario in scenarios:
        for strength in strengths:
            for seed in seeds:
                tasks.append({
                    "scenario": scenario, "seed": seed, "strength": strength, "minvar": False,
                    "out_path": str(out / "raw" / f"{scenario}_s{strength:g}_{seed}.json"),
                    "config_path": config_path, "resume": not args.force, "validate": True,
                    "strength_label": strength,
                })
    res = run_tasks(tasks, workers=args.workers, label="pilot")
    df = pilot_summary(out)
    df["strength"] = df["scenario"].map(lambda s: s)
    # attach strength from filenames for a clean table
    rows = []
    for p in sorted((out / "raw").glob("*.json")):
        rec = _read_raw(p)
        if rec is None:
            continue
        stem = p.stem
        parts = stem.split("_")
        strength = float(parts[-2][1:]) if len(parts) >= 3 and parts[-2].startswith("s") else float("nan")
        meta = rec["meta"]
        ic = pd.DataFrame(rec["monthly_ic"])
        ret = pd.DataFrame(rec["monthly_returns"])
        row = {"scenario": meta["scenario"], "strength": strength, "seed": meta["seed"], "took_s": meta.get("took_s")}
        for mid, g in ic.groupby("model_id"):
            row[f"ic_{mid}"] = float(pd.to_numeric(g["rank_ic"], errors="coerce").mean())
        d = ic.loc[ic["model_id"] == "lightgbm"].set_index("signal_date")["rank_ic"]
        c = ic.loc[ic["model_id"] == "ridge"].set_index("signal_date")["rank_ic"]
        row["ic_D_minus_C"] = float((d - c).dropna().mean())
        w = ret.pivot(index="signal_date", columns="strategy_id", values="return")
        for col in w.columns:
            row[f"ret_{col}"] = float(w[col].mean())
        row["ret_D_minus_C"] = float((w["D_lightgbm"] - w["C_ridge"]).dropna().mean())
        row["ret_C_minus_A"] = float((w["C_ridge"] - w["A_equal_weight"]).dropna().mean())
        row["ret_D_minus_A"] = float((w["D_lightgbm"] - w["A_equal_weight"]).dropna().mean())
        rows.append(row)
    df = pd.DataFrame(rows).sort_values(["scenario", "strength", "seed"])
    summary = df.groupby(["scenario", "strength"], as_index=False).mean(numeric_only=True)
    summary.to_csv(out / "pilot_summary_by_strength.csv", index=False)
    df.to_csv(out / "pilot_seed_results.csv", index=False)
    print(summary.to_string(index=False))
    errs = [r for r in res if r["status"] == "error"]
    if errs:
        print("ERRORS:", json.dumps(errs, ensure_ascii=False, indent=2))
        return 4
    return 0


def _cmd_calibration(args: argparse.Namespace) -> int:
    protocol = _load_protocol(args.protocol)
    out = Path(args.out) if args.out else (PROJECT_ROOT / "runs" / "phase2_calibration")
    seeds = _parse_seeds(args.seeds) if args.seeds else list(protocol["calibration_seeds"])
    scenarios = [s.strip() for s in args.scenarios.split(",") if s.strip()] if args.scenarios else list(protocol["scenarios"])
    protocol_path = Path(args.protocol) if args.protocol else None
    if protocol_path is not None and not protocol_path.is_absolute():
        protocol_path = PROJECT_ROOT / protocol_path
    protocol_sha = sha256_file(protocol_path) if protocol_path and protocol_path.exists() else None
    config_path = str(Path(args.config).resolve()) if Path(args.config).is_absolute() else str((PROJECT_ROOT / args.config).resolve())
    out.mkdir(parents=True, exist_ok=True)
    tasks = []
    for scenario in scenarios:
        strength = None if scenario == "null" else float(protocol["strengths"][scenario])
        for seed in seeds:
            tasks.append({
                "scenario": scenario, "seed": int(seed), "strength": strength, "minvar": False,
                "out_path": str(_raw_path(out, scenario, int(seed))),
                "config_path": config_path, "resume": not args.force, "validate": False,
                "protocol_sha256": protocol_sha,
            })
    res = run_tasks(tasks, workers=args.workers, label="calibration")
    errs = [r for r in res if r["status"] == "error"]
    if errs:
        (out / "errors.json").write_text(json.dumps(errs, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print("ERRORS:", len(errs), "see", out / "errors.json")
        return 4
    return 0


def _cmd_minvar(args: argparse.Namespace) -> int:
    protocol = _load_protocol(args.protocol)
    out = Path(args.out) if args.out else (PROJECT_ROOT / "runs" / "phase2_minvar")
    seeds = _parse_seeds(args.seeds) if args.seeds else list(protocol["minvar_seeds"])
    scenario = args.scenarios or protocol.get("minvar_scenario", "vol_regime")
    protocol_path = Path(args.protocol) if args.protocol else None
    if protocol_path is not None and not protocol_path.is_absolute():
        protocol_path = PROJECT_ROOT / protocol_path
    protocol_sha = sha256_file(protocol_path) if protocol_path and protocol_path.exists() else None
    config_path = str(Path(args.config).resolve()) if Path(args.config).is_absolute() else str((PROJECT_ROOT / args.config).resolve())
    out.mkdir(parents=True, exist_ok=True)
    tasks = [
        {
            "scenario": scenario, "seed": int(seed), "strength": None, "minvar": True,
            "out_path": str(_raw_path(out, scenario, int(seed))),
            "config_path": config_path, "resume": not args.force, "validate": False,
            "protocol_sha256": protocol_sha,
        }
        for seed in seeds
    ]
    res = run_tasks(tasks, workers=args.workers, label="minvar")
    errs = [r for r in res if r["status"] == "error"]
    if errs:
        (out / "errors.json").write_text(json.dumps(errs, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print("ERRORS:", len(errs), "see", out / "errors.json")
        return 4
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m quantlab.experiments.phase2", description="Phase-2 multi-seed calibration runner")
    sub = p.add_subparsers(dest="command", required=True)
    for name, func in [("pilot", _cmd_pilot), ("calibration", _cmd_calibration), ("minvar", _cmd_minvar)]:
        sp = sub.add_parser(name)
        sp.add_argument("--config", default="configs/demo.toml")
        sp.add_argument("--protocol", default=None)
        sp.add_argument("--out", default=None)
        sp.add_argument("--workers", type=int, default=8)
        sp.add_argument("--force", action="store_true")
        if name == "pilot":
            sp.add_argument("--seeds", default=None)
            sp.add_argument("--scenarios", default="linear,nonlinear")
            sp.add_argument("--strengths", default="0.02,0.03,0.04,0.05")
        elif name == "calibration":
            sp.add_argument("--seeds", default=None)
            sp.add_argument("--scenarios", default=None)
        else:
            sp.add_argument("--seeds", default=None)
            sp.add_argument("--scenarios", default=None)
        sp.set_defaults(func=func)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return int(args.func(args) or 0)


if __name__ == "__main__":
    raise SystemExit(main())
