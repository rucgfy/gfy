"""End-to-end orchestration for the synthetic demonstration and real stages.

This is the integration layer: data -> features -> scores -> labels -> purged
models -> decisions -> raw-price ledger -> evaluation artifacts.  It does not
contain research formulas; those live in the dedicated modules.
"""

from __future__ import annotations

import copy
import json
import logging
import shutil
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Iterable, Mapping, Optional

import numpy as np
import pandas as pd

from .artifacts import (
    PROJECT_ROOT,
    code_fingerprint,
    configure_logging,
    environment_info,
    git_info,
    hash_files,
    read_json,
    sha256_file,
    utc_now_iso,
    write_json,
)
from .config import config_for_manifest, load_config
from .data.calendar import build_schedule, universe_at
from .data.ingest import load_snapshot
from .errors import InputError, QuantLabError, RunConflictError, VerificationError
from .models import make_folds, run_model_cv, select_top_k
from .portfolio.weights import make_weights
from .research.diagnostics import evaluate_signals
from .research.factors import score_cross_section
from .research.features import make_daily_features
from .research.labels import build_labels
from .reporting.performance import (
    annualized_return_from_monthly,
    daily_returns_from_nav,
    summarise_strategy,
    total_return_from_monthly,
)
from .reporting.tables import (
    MODEL_STRATEGY,
    STRATEGY_LABELS,
    annual_table,
    compute_top30_metrics,
    paired_difference_stats,
)

DEV_YEARS = [2020, 2021, 2022, 2023, 2024]
HOLDOUT_YEARS = [2025]
STRATEGY_IDS = ["A_equal_weight", "B_equal_score", "C_ridge", "D_lightgbm", "E1_inverse_vol", "E2_min_variance"]
MODEL_IDS = ["equal_score", "ridge", "lightgbm"]

# Map strategy ids to the model id that defines their ranking.  A and E1/E2
# are not ranking models.
STRATEGY_MODEL = {
    "B_equal_score": "equal_score",
    "C_ridge": "ridge",
    "D_lightgbm": "lightgbm",
}


def _log(msg: str) -> None:
    logging.getLogger("quantlab").info(msg)


def _safe_concat(frames: Iterable[pd.DataFrame], *, sample: Optional[str] = None) -> pd.DataFrame:
    frames = [f.copy() for f in frames if f is not None and len(f) > 0]
    if not frames:
        return pd.DataFrame()
    # align union of columns; pandas keeps NaN for missing columns
    out = pd.concat(frames, ignore_index=True, sort=False)
    if sample is not None and "sample" not in out.columns:
        out.insert(0, "sample", sample)
    return out


def _with_sample(df: pd.DataFrame, sample: str) -> pd.DataFrame:
    out = df.copy()
    if "sample" not in out.columns:
        out.insert(0, "sample", sample)
    return out


def _add_meta(df: pd.DataFrame, sample: str, scenario_id: str = "base") -> pd.DataFrame:
    out = _with_sample(df, sample)
    if "scenario_id" not in out.columns:
        out["scenario_id"] = scenario_id
    return out


def _require_schedule(schedule: pd.DataFrame) -> pd.DataFrame:
    if schedule.empty:
        raise InputError("empty schedule: no complete monthly signal")
    return schedule.copy()


def _compute_scores_for_schedule(tables: Mapping[str, pd.DataFrame], schedule: pd.DataFrame, cfg: dict):
    """Compute full features once, then score every signal in the schedule."""

    features = make_daily_features(tables["bars"], tables["calendar"], factors=cfg["factors"])
    feature_signals = features.loc[features["date"].isin(set(schedule["signal_date"]))].copy()
    score_frames: list[pd.DataFrame] = []
    target_frames: list[pd.DataFrame] = []
    coverage_rows: list[dict] = []
    for signal_date in schedule["signal_date"].tolist():
        scores, targets, coverage = score_cross_section(feature_signals, tables["members"], signal_date, cfg)
        score_frames.append(scores)
        target_frames.append(targets)
        coverage_rows.append(coverage)
    scores = _safe_concat(score_frames)
    if not scores.empty:
        scores = scores.sort_values(["signal_date", "symbol"]).reset_index(drop=True)
    targets = _safe_concat(target_frames, sample=None)
    if targets.empty and "signal_date" not in targets.columns:
        targets = pd.DataFrame(columns=["signal_date", "symbol", "rank", "score", "target_weight", "model_id"])
    coverage = pd.DataFrame(coverage_rows)
    return feature_signals, scores, targets, coverage


def _score_panel(scores: pd.DataFrame, cfg: Mapping[str, Any]) -> pd.DataFrame:
    pct_cols = [f"{f}_pct" for f in cfg["factors"]]
    missing = [c for c in pct_cols if c not in scores.columns]
    if missing:
        raise InputError(f"scores missing pct columns: {missing}")
    out = scores[["signal_date", "symbol", *pct_cols, "score"]].copy()
    return out.dropna(subset=[*pct_cols, "score"]).reset_index(drop=True)


def _eval_signal_dates(schedule: pd.DataFrame, years: Iterable[int]) -> list[pd.Timestamp]:
    years = set(int(y) for y in years)
    return list(pd.to_datetime(schedule["signal_date"]).dt.year.isin(years).pipe(lambda s: schedule.loc[s, "signal_date"]))


def _targets_from_predictions(preds: pd.DataFrame, cfg: dict, *, min_names: int | None = None) -> pd.DataFrame:
    """Top-k equal weights per (model_id, signal_date) with insufficient-universe guard."""

    if preds.empty:
        return pd.DataFrame(columns=["signal_date", "model_id", "symbol", "rank", "score", "target_weight"])
    min_names = int(cfg["min_names"] if min_names is None else min_names)
    k = int(cfg["top_k"])
    frames = []
    for (model_id, signal_date), g in preds.groupby(["model_id", "signal_date"], sort=True):
        n = len(g) if "model_id" in preds.columns else len(g)
        # predictions frame can contain one or several models; all rows are eligible names
        if len(g) < min_names:
            continue
        top = select_top_k(g, k)
        top["target_weight"] = 1.0 / len(top) if len(top) else np.nan
        frames.append(top)
    if not frames:
        return pd.DataFrame(columns=["signal_date", "model_id", "symbol", "rank", "score", "target_weight"])
    return pd.concat(frames, ignore_index=True)


def _A_targets(scores: pd.DataFrame, eval_dates: list[pd.Timestamp], cfg: dict) -> pd.DataFrame:
    rows = []
    for sd in eval_dates:
        g = scores.loc[scores["signal_date"] == sd].copy()
        n = len(g)
        if n < int(cfg["min_names"]) or n * float(cfg["max_weight"]) < 1.0 - 1e-9:
            continue
        g = g.sort_values(["score", "symbol"], ascending=[False, True], kind="mergesort")
        g["rank"] = np.arange(1, n + 1)
        g["target_weight"] = 1.0 / n
        rows.append(g[["signal_date", "symbol", "rank", "score", "target_weight"]])
    if not rows:
        return pd.DataFrame(columns=["signal_date", "symbol", "rank", "score", "target_weight"])
    return pd.concat(rows, ignore_index=True)


def _B_targets(targets_b: pd.DataFrame, eval_dates: list[pd.Timestamp]) -> pd.DataFrame:
    if targets_b.empty:
        return pd.DataFrame(columns=["signal_date", "symbol", "rank", "score", "target_weight"])
    t = targets_b.loc[pd.to_datetime(targets_b["signal_date"]).isin(eval_dates)].copy()
    return t[["signal_date", "symbol", "rank", "score", "target_weight"]].reset_index(drop=True)


def _make_E_targets(
    d_preds: pd.DataFrame,
    eval_dates: list[pd.Timestamp],
    history: pd.DataFrame,
    mode: str,
    cfg: dict,
) -> tuple[pd.DataFrame, list[dict]]:
    """E1/E2 target weights on the D top-k list.  Returns targets and audit rows."""

    cols = ["signal_date", "symbol", "rank", "score", "target_weight"]
    if d_preds.empty:
        return pd.DataFrame(columns=cols), []
    k = int(cfg["top_k"])
    frames = []
    audits = []
    prev_weights: dict[str, float] = {}
    for sd in eval_dates:
        g = d_preds.loc[d_preds["signal_date"] == sd]
        if len(g) < int(cfg["min_names"]):
            audits.append({"signal_date": sd, "mode": mode, "feasible": False, "fallback": False,
                           "fallback_reason": "insufficient_universe", "used_mode": "none",
                           "no_trade": True, "n_names": int(len(g)), "weight_sum": 0.0})
            continue
        top = select_top_k(g, k)
        weights, info = make_weights(
            top[["signal_date", "symbol", "score"]], prev_weights, history, mode, cfg, as_of=sd
        )
        audit = {
            "signal_date": sd,
            "mode": mode,
            "feasible": bool(info.get("feasible", False)),
            "fallback": bool(info.get("fallback", False)),
            "fallback_reason": info.get("fallback_reason"),
            "used_mode": info.get("used_mode"),
            "no_trade": bool(info.get("no_trade", True)),
            "n_names": int(info.get("n_names", 0)),
            "weight_sum": float(info.get("weight_sum", 0.0)) if info.get("weight_sum") is not None else np.nan,
            "raw_window": info.get("window", info.get("raw_window", np.nan)),
        }
        audits.append(audit)
        if info.get("no_trade", True) or weights is None or weights.empty:
            continue
        wdf = weights.copy()
        wdf = wdf.loc[pd.to_numeric(wdf["target_weight"], errors="coerce").fillna(0.0) > 0].copy()
        if wdf.empty:
            continue
        symbol_scores = top.set_index("symbol")["score"].to_dict()
        wdf["score"] = wdf["symbol"].map(symbol_scores).astype(float)
        # old retained names (rare fallback) get a neutral priority; only existing
        # holdings can be retained, and they are not bought from scratch here.
        wdf["score"] = wdf["score"].fillna(-np.inf)
        wdf = wdf.sort_values(["score", "symbol"], ascending=[False, True], kind="mergesort")
        wdf["rank"] = np.arange(1, len(wdf) + 1)
        frames.append(wdf[cols])
        prev_weights = {str(r.symbol): float(r.target_weight) for r in wdf.itertuples()}
    if not frames:
        return pd.DataFrame(columns=cols), audits
    return pd.concat(frames, ignore_index=True), audits


def _load_history_returns(bars: pd.DataFrame, calendar: pd.DataFrame) -> pd.DataFrame:
    """Wide adjusted-close daily returns for E1/E2; index is trading date."""

    prices = bars.pivot(index="date", columns="symbol", values="adj_close").sort_index()
    return prices.pct_change(fill_method=None)


def _run_engines(
    *,
    sample: str,
    tables: Mapping[str, pd.DataFrame],
    schedule: pd.DataFrame,
    targets_by_strategy: Mapping[str, pd.DataFrame],
    cfg: dict,
) -> dict[str, dict]:
    from .backtest.engine import run_strategy

    market = {k: tables[k] for k in ("bars", "security_rules", "events", "calendar") if k in tables}
    results: dict[str, dict] = {}
    for sid in STRATEGY_IDS:
        tg = targets_by_strategy.get(sid, pd.DataFrame())
        if sid == "A_equal_weight" and tg.empty:
            continue
        _log(f"[{sample}] running ledger for {sid} ({len(tg)} target rows)")
        res = run_strategy(schedule, tg, market, cfg, strategy_id=sid, initial_cash=float(cfg["initial_cash"]))
        results[sid] = res
    return results


def _eval_diagnostics(scores_eval: pd.DataFrame, labels_eval: pd.DataFrame, cfg: dict) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    monthly_ic, quintile = evaluate_signals(scores_eval, labels_eval)
    top_metrics = compute_top30_metrics(
        scores_eval, labels_eval, top_k=int(cfg["top_k"]),
        model_ids=[m for m in MODEL_IDS if m in set(scores_eval["model_id"])],
    )
    return monthly_ic, quintile, top_metrics


def _score_frame_for_eval(scores: pd.DataFrame, predictions: pd.DataFrame, eval_dates: list[pd.Timestamp]) -> pd.DataFrame:
    eq = scores.loc[pd.to_datetime(scores["signal_date"]).isin(eval_dates), ["signal_date", "symbol", "score"]].copy()
    eq["model_id"] = "equal_score"
    pr = predictions.copy()
    if not pr.empty:
        pr = pr.loc[pd.to_datetime(pr["signal_date"]).isin(eval_dates), ["model_id", "signal_date", "symbol", "score"]].copy()
    out = _safe_concat([eq, pr])
    if out.empty:
        return pd.DataFrame(columns=["signal_date", "symbol", "score", "model_id"])
    return out.sort_values(["model_id", "signal_date", "symbol"]).reset_index(drop=True)


@dataclass
class SampleBundle:
    sample: str
    tables: dict[str, pd.DataFrame]
    schedule: pd.DataFrame
    eval_schedule: pd.DataFrame
    features: pd.DataFrame
    scores: pd.DataFrame
    targets_b: pd.DataFrame
    coverage: pd.DataFrame
    labels: pd.DataFrame
    folds: list[dict]
    predictions: pd.DataFrame
    predictions_all: pd.DataFrame
    model_trials: pd.DataFrame
    fold_audit: pd.DataFrame
    monthly_ic: pd.DataFrame
    quintile_returns: pd.DataFrame
    top30_metrics: pd.DataFrame
    targets_by_strategy: dict[str, pd.DataFrame] = field(default_factory=dict)
    weight_audit: pd.DataFrame = field(default_factory=pd.DataFrame)
    engine_results: dict[str, dict] = field(default_factory=dict)
    summary: pd.DataFrame = field(default_factory=pd.DataFrame)


def _prepare_dev(cfg: dict, source: str, snapshot: str) -> SampleBundle:
    cutoff = cfg["dev_end"]
    tables = load_snapshot(source, snapshot, date_cutoff=cutoff, config=cfg)
    schedule = _require_schedule(build_schedule(tables["calendar"], cfg["signal_start"], cfg["dev_end"], data_end=cfg["dev_end"]))
    _log(f"dev schedule: {len(schedule)} signals {schedule.signal_date.min().date()}..{schedule.signal_date.max().date()}")
    features, scores, targets_b, coverage = _compute_scores_for_schedule(tables, schedule, cfg)
    labels = build_labels(schedule, tables["bars"], tables["events"])
    score_panel = _score_panel(scores, cfg)
    folds = make_folds(labels, cfg, years=DEV_YEARS)
    predictions, model_trials, fold_audit = run_model_cv(score_panel, labels, folds, cfg)

    eval_schedule = schedule.loc[pd.to_datetime(schedule["signal_date"]).dt.year.isin(DEV_YEARS)].copy()
    eval_dates = list(pd.to_datetime(eval_schedule["signal_date"]))
    scores_eval = _score_frame_for_eval(scores, predictions, eval_dates)
    labels_eval = labels.loc[pd.to_datetime(labels["signal_date"]).isin(eval_dates)].copy()
    monthly_ic, quintile, top30 = _eval_diagnostics(scores_eval, labels_eval, cfg)

    # Targets for the six strategies on the eval months.
    a_tg = _A_targets(scores, eval_dates, cfg)
    b_tg = _B_targets(targets_b, eval_dates)
    pred_all = scores_eval.copy()
    pred_all.insert(0, "sample", "dev")
    c_pred = pred_all.loc[pred_all["model_id"] == "ridge"]
    d_pred = pred_all.loc[pred_all["model_id"] == "lightgbm"]
    c_tg = _targets_from_predictions(c_pred, cfg)
    d_tg = _targets_from_predictions(d_pred, cfg)
    history = _load_history_returns(tables["bars"], tables["calendar"])
    e1_tg, e1_audit = _make_E_targets(d_pred, eval_dates, history, "inverse_vol", cfg)
    e2_tg, e2_audit = _make_E_targets(d_pred, eval_dates, history, "min_variance", cfg)
    # _targets_from_predictions keeps model_id; strip for engine and keep mapping.
    c_tg = c_tg.drop(columns=["model_id"], errors="ignore")
    d_tg = d_tg.drop(columns=["model_id"], errors="ignore")
    targets_by_strategy = {
        "A_equal_weight": a_tg,
        "B_equal_score": b_tg,
        "C_ridge": c_tg,
        "D_lightgbm": d_tg,
        "E1_inverse_vol": e1_tg,
        "E2_min_variance": e2_tg,
    }
    weight_audit = pd.concat(
        [pd.DataFrame(e1_audit).assign(mode="inverse_vol"), pd.DataFrame(e2_audit).assign(mode="min_variance")],
        ignore_index=True,
    ) if (e1_audit or e2_audit) else pd.DataFrame()

    engine_results = _run_engines(sample="dev", tables=tables, schedule=eval_schedule,
                                  targets_by_strategy=targets_by_strategy, cfg=cfg)
    # Add sample labels/audit columns.
    model_trials = _with_sample(model_trials, "dev")
    fold_audit = _with_sample(fold_audit, "dev")
    for df_name in ["monthly_ic", "quintile_returns", "top30_metrics"]:
        pass
    monthly_ic = _with_sample(monthly_ic, "dev")
    quintile = _with_sample(quintile, "dev")
    top30 = _with_sample(top30, "dev")

    return SampleBundle(
        sample="dev", tables=tables, schedule=schedule, eval_schedule=eval_schedule,
        features=features, scores=scores, targets_b=targets_b, coverage=coverage, labels=labels,
        folds=folds, predictions=predictions, predictions_all=pred_all,
        model_trials=model_trials, fold_audit=fold_audit, monthly_ic=monthly_ic,
        quintile_returns=quintile, top30_metrics=top30,
        targets_by_strategy=targets_by_strategy, weight_audit=weight_audit,
        engine_results=engine_results,
    )


def _prepare_holdout(cfg: dict, source: str, snapshot: str, dev: SampleBundle) -> SampleBundle:
    tables = load_snapshot(source, snapshot, date_cutoff=cfg["data_end"], config=cfg)
    schedule = _require_schedule(build_schedule(tables["calendar"], cfg["holdout_start"], cfg["holdout_end"], data_end=cfg["data_end"]))
    _log(f"holdout schedule: {len(schedule)} signals {schedule.signal_date.min().date()}..{schedule.signal_date.max().date()}")
    features, scores, targets_b, coverage = _compute_scores_for_schedule(tables, schedule, cfg)
    labels = build_labels(schedule, tables["bars"], tables["events"])
    # Combine only the dev history needed for training with the independent 2025 rows.
    train_scores = dev.scores
    train_labels = dev.labels
    score_panel = _safe_concat([_score_panel(train_scores, cfg), _score_panel(scores, cfg)])
    label_combined = _safe_concat([train_labels, labels])
    folds = make_folds(label_combined, cfg, years=HOLDOUT_YEARS)
    predictions, model_trials, fold_audit = run_model_cv(score_panel, label_combined, folds, cfg)
    eval_schedule = schedule.copy()
    eval_dates = list(pd.to_datetime(eval_schedule["signal_date"]))
    scores_eval = _score_frame_for_eval(scores, predictions, eval_dates)
    monthly_ic, quintile, top30 = _eval_diagnostics(scores_eval, labels, cfg)
    labels_eval = labels.copy()

    pred_all = scores_eval.copy()
    pred_all.insert(0, "sample", "holdout")
    c_pred = pred_all.loc[pred_all["model_id"] == "ridge"]
    d_pred = pred_all.loc[pred_all["model_id"] == "lightgbm"]
    a_tg = _A_targets(scores, eval_dates, cfg)
    b_tg = _B_targets(targets_b, eval_dates)
    c_tg = _targets_from_predictions(c_pred, cfg).drop(columns=["model_id"], errors="ignore")
    d_tg = _targets_from_predictions(d_pred, cfg).drop(columns=["model_id"], errors="ignore")
    history = _load_history_returns(tables["bars"], tables["calendar"])
    e1_tg, e1_audit = _make_E_targets(d_pred, eval_dates, history, "inverse_vol", cfg)
    e2_tg, e2_audit = _make_E_targets(d_pred, eval_dates, history, "min_variance", cfg)
    targets_by_strategy = {"A_equal_weight": a_tg, "B_equal_score": b_tg,
                           "C_ridge": c_tg, "D_lightgbm": d_tg,
                           "E1_inverse_vol": e1_tg, "E2_min_variance": e2_tg}
    weight_audit = pd.concat([pd.DataFrame(e1_audit).assign(mode="inverse_vol"), pd.DataFrame(e2_audit).assign(mode="min_variance")], ignore_index=True) if (e1_audit or e2_audit) else pd.DataFrame()
    engine_results = _run_engines(sample="holdout", tables=tables, schedule=eval_schedule,
                                  targets_by_strategy=targets_by_strategy, cfg=cfg)
    model_trials = _with_sample(model_trials, "holdout")
    fold_audit = _with_sample(fold_audit, "holdout")
    monthly_ic = _with_sample(monthly_ic, "holdout")
    quintile = _with_sample(quintile, "holdout")
    top30 = _with_sample(top30, "holdout")
    return SampleBundle(
        sample="holdout", tables=tables, schedule=schedule, eval_schedule=eval_schedule,
        features=features, scores=scores, targets_b=targets_b, coverage=coverage, labels=labels,
        folds=folds, predictions=predictions, predictions_all=pred_all,
        model_trials=model_trials, fold_audit=fold_audit, monthly_ic=monthly_ic,
        quintile_returns=quintile, top30_metrics=top30,
        targets_by_strategy=targets_by_strategy, weight_audit=weight_audit,
        engine_results=engine_results,
    )


def _attach_sample_to_engine(res: dict, sample: str, strategy_id: str) -> dict:
    out = {}
    for k, v in res.items():
        if isinstance(v, pd.DataFrame):
            d = v.copy()
            if "sample" not in d.columns:
                d.insert(0, "sample", sample)
            if "strategy_id" not in d.columns:
                d["strategy_id"] = strategy_id
            if "scenario_id" not in d.columns:
                d["scenario_id"] = "base"
            out[k] = d
        else:
            out[k] = v
    return out


def _summarise_bundles(bundles: list[SampleBundle], cfg: dict) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    summaries = []
    monthly_all = []
    nav_all = []
    for b in bundles:
        sample = b.sample
        eng = {sid: _attach_sample_to_engine(r, sample, sid) for sid, r in b.engine_results.items()}
        b.engine_results = eng
        a_nav = eng.get("A_equal_weight", {}).get("nav_daily")
        a_ret = daily_returns_from_nav(a_nav) if a_nav is not None and not a_nav.empty else None
        for sid in STRATEGY_IDS:
            if sid not in eng:
                continue
            mr = eng[sid].get("monthly_returns", pd.DataFrame())
            nd = eng[sid].get("nav_daily", pd.DataFrame())
            if mr is None or mr.empty:
                continue
            monthly_all.append(mr)
            nav_all.append(nd)
            summaries.append(
                summarise_strategy(
                    sample=sample, strategy_id=sid, monthly_returns=mr,
                    nav_daily=nd, benchmark_returns=a_ret if sid != "A_equal_weight" else None,
                    annual_rf=float(cfg["annual_rf"]), trading_days=int(cfg["trading_days"]),
                )
            )
    summary = pd.DataFrame(summaries)
    monthly = _safe_concat(monthly_all)
    nav = _safe_concat(nav_all)
    return summary, monthly, nav


def _attach_ledger_metrics_to_top30(top30: pd.DataFrame, monthly: pd.DataFrame) -> pd.DataFrame:
    """Add realized net top30 returns and net excess-vs-A to signal diagnostics."""

    if top30.empty or monthly.empty:
        return top30
    out = top30.copy()
    m = monthly.copy()
    target = m.pivot_table(index=["sample", "signal_date"], columns="strategy_id", values="return", aggfunc="mean")
    for model_id, sid in MODEL_STRATEGY.items():
        if sid not in target.columns:
            continue
        mask = out["model_id"] == model_id
        if not mask.any():
            continue
        idx = pd.MultiIndex.from_arrays([out.loc[mask, "sample"], out.loc[mask, "signal_date"]])
        out.loc[mask, "top30_net_return"] = target[sid].reindex(idx).to_numpy()
        if "A_equal_weight" in target.columns:
            a = target["A_equal_weight"].reindex(idx).to_numpy()
            out.loc[mask, "top30_net_excess_vs_A"] = out.loc[mask, "top30_net_return"].to_numpy() - a
    return out


def _build_comparisons(bundles: list[SampleBundle], monthly_all: pd.DataFrame, cfg: dict) -> pd.DataFrame:
    rows = []
    for b in bundles:
        sample = b.sample
        ic = b.monthly_ic
        if not ic.empty and "model_id" in ic.columns:
            for left, right, name in [
                ("lightgbm", "ridge", "lightgbm_minus_ridge"),
                ("lightgbm", "equal_score", "lightgbm_minus_equal_score"),
                ("ridge", "equal_score", "ridge_minus_equal_score"),
            ]:
                s = paired_difference_stats(ic, value_col="rank_ic", group_col="model_id", left=left, right=right,
                                            date_col="signal_date", seed=int(cfg["seed"]), n_boot=10000)
                rows.append({"sample": sample, "layer": "ranking", "comparison": name, **{k: s[k] for k in
                            ["n_months", "mean_diff", "ci_low", "ci_high", "win_rate", "std_diff", "t_stat"]}})
        mm = monthly_all.loc[monthly_all["sample"] == sample] if not monthly_all.empty and "sample" in monthly_all.columns else pd.DataFrame()
        if not mm.empty:
            for left, right, name in [
                ("D_lightgbm", "C_ridge", "lightgbm_minus_ridge"),
                ("D_lightgbm", "B_equal_score", "lightgbm_minus_equal_score"),
                ("C_ridge", "B_equal_score", "ridge_minus_equal_score"),
                ("D_lightgbm", "A_equal_weight", "lightgbm_minus_A_equal_weight"),
                ("B_equal_score", "A_equal_weight", "equal_score_minus_A_equal_weight"),
            ]:
                s = paired_difference_stats(mm, value_col="return", group_col="strategy_id", left=left, right=right,
                                            date_col="signal_date", seed=int(cfg["seed"]), n_boot=10000)
                rows.append({"sample": sample, "layer": "economic", "comparison": name, **{k: s[k] for k in
                            ["n_months", "mean_diff", "ci_low", "ci_high", "win_rate", "std_diff", "t_stat"]}})
    return pd.DataFrame(rows)


def _build_excluded_periods(bundles: list[SampleBundle], cfg: dict) -> pd.DataFrame:
    rows = []
    for b in bundles:
        if b.sample != "dev":
            continue
        # Last two 2024 months were not part of the cutoff schedule: labels matured after dev_end.
        # Derive by comparing signals present in the full calendar if available; otherwise use known rule.
        try:
            full = load_snapshot("synthetic" if cfg.get("universe") == "SIMULATED" else "real", "sim42", date_cutoff=None, config=cfg)
        except Exception:
            full = None
        if full is not None:
            try:
                full_sched = build_schedule(full["calendar"], cfg["signal_start"], cfg["dev_end"], data_end=cfg["data_end"])
                present = set(pd.to_datetime(b.schedule["signal_date"]))
                for r in full_sched.itertuples():
                    if pd.Timestamp(r.signal_date) not in present:
                        rows.append({"sample": "dev", "signal_date": pd.Timestamp(r.signal_date),
                                     "reason": "label_not_matured_by_dev_end",
                                     "label_end_date": pd.Timestamp(r.next_entry_date)})
            except Exception:
                pass
    if not rows:
        return pd.DataFrame(columns=["sample", "signal_date", "reason", "label_end_date"])
    return pd.DataFrame(rows)


def _cost_stress(bundles: list[SampleBundle], cfg: dict) -> pd.DataFrame:
    """Re-run the ledger for the primary comparison strategies under cost scenarios.

    B/C/D are re-simulated because rebalancing cash and fees depend on the cost
    assumption; we do not approximate the stress by subtracting a fee from base
    returns.  Only the primary model comparison set is re-run to keep runtime
    bounded; A/E rows remain in the base summary.
    """

    from .backtest.engine import run_strategy

    base_bps = float(cfg["cost_bps_each_side"])
    rows: list[dict] = []
    for b in bundles:
        if b.sample != "dev":
            continue
        market = {k: b.tables[k] for k in ("bars", "security_rules", "events", "calendar") if k in b.tables}
        for bps in cfg["stress_bps"]:
            bps = float(bps)
            cfg2 = copy.deepcopy(cfg)
            cfg2["cost_bps_each_side"] = bps
            for sid in ["B_equal_score", "C_ridge", "D_lightgbm"]:
                if abs(bps - base_bps) < 1e-12 and sid in b.engine_results:
                    res = b.engine_results[sid]
                else:
                    res = run_strategy(
                        b.eval_schedule, b.targets_by_strategy[sid], market, cfg2,
                        strategy_id=sid, initial_cash=float(cfg["initial_cash"]),
                    )
                sm = summarise_strategy(
                    sample=b.sample, strategy_id=sid, monthly_returns=res["monthly_returns"],
                    nav_daily=res["nav_daily"], benchmark_returns=None,
                    annual_rf=float(cfg["annual_rf"]), trading_days=int(cfg["trading_days"]),
                )
                rows.append({
                    "sample": b.sample,
                    "strategy_id": sid,
                    "bps": bps,
                    "mean_monthly_return": sm.get("mean_monthly_return", np.nan),
                    "annualized_return": sm.get("annualized_return", np.nan),
                    "annualized_volatility": sm.get("annualized_volatility", np.nan),
                    "sharpe_ratio": sm.get("sharpe_ratio", np.nan),
                    "max_drawdown": sm.get("max_drawdown", np.nan),
                    "mean_turnover_one_way": sm.get("mean_turnover_one_way", np.nan),
                    "total_fees": sm.get("total_fees", np.nan),
                    "status": "ok",
                })
    return pd.DataFrame(rows)


def _write_run(run_id: str, stage: str, source: str, snapshot: str, cfg: dict,
               bundles: list[SampleBundle], *, extra_manifest: Optional[dict] = None) -> Path:
    from .reporting.report import write_report, write_figures
    from .reporting.verify import verify_run

    run_dir = PROJECT_ROOT / "runs" / run_id
    if run_dir.exists():
        raise RunConflictError(
            f"run id already exists: {run_id}; choose a new run_id (do not overwrite historical runs)"
        )
    for sub in ["audit", "research", "ledger", "metrics", "figures"]:
        (run_dir / sub).mkdir(parents=True, exist_ok=True)
    logger = configure_logging(run_dir / "run.log")
    started = utc_now_iso()
    logger.info("starting %s run %s from %s/%s", stage, run_id, source, snapshot)

    # Concatenate all artifacts across dev / holdout without resetting accounts.
    schedule = _safe_concat([b.schedule for b in bundles])
    features = _safe_concat([b.features for b in bundles])
    scores = _safe_concat([b.scores for b in bundles])
    targets_b = _safe_concat([b.targets_b for b in bundles])
    coverage = _safe_concat([b.coverage for b in bundles])
    labels = _safe_concat([b.labels for b in bundles])
    predictions = _safe_concat([b.predictions for b in bundles])
    predictions_all = _safe_concat([b.predictions_all for b in bundles])
    model_trials = _safe_concat([b.model_trials for b in bundles])
    fold_audit = _safe_concat([b.fold_audit for b in bundles])
    monthly_ic = _safe_concat([b.monthly_ic for b in bundles])
    quintile = _safe_concat([b.quintile_returns for b in bundles])
    top30 = _safe_concat([b.top30_metrics for b in bundles])
    weight_audit = _safe_concat([b.weight_audit for b in bundles])

    summary, monthly_returns, nav_daily = _summarise_bundles(bundles, cfg)
    top30 = _attach_ledger_metrics_to_top30(top30, monthly_returns)
    comparisons = _build_comparisons(bundles, monthly_returns, cfg)
    annual_returns = annual_table(monthly_returns)
    excluded = _build_excluded_periods(bundles, cfg)
    stress = _cost_stress(bundles, cfg)

    # Collect engine frames.
    order_frames, trade_frames, pos_frames, cf_frames = [], [], [], []
    terminal_frames, open_eq_frames, rejects_frames = [], [], []
    for b in bundles:
        for sid, res in b.engine_results.items():
            for key, bucket in [
                ("orders", order_frames), ("trades", trade_frames), ("positions", pos_frames),
                ("cashflows", cf_frames), ("terminal_open", terminal_frames),
                ("open_equity_marks", open_eq_frames), ("rejects", rejects_frames),
            ]:
                if key in res and isinstance(res[key], pd.DataFrame) and not res[key].empty:
                    bucket.append(res[key])
    orders = _safe_concat(order_frames)
    trades = _safe_concat(trade_frames)
    positions = _safe_concat(pos_frames)
    cashflows = _safe_concat(cf_frames)
    terminal_open = _safe_concat(terminal_frames)
    open_equity_marks = _safe_concat(open_eq_frames)
    rejects = _safe_concat(rejects_frames)

    # audit
    schedule.to_csv(run_dir / "audit" / "schedule.csv", index=False)
    coverage.to_csv(run_dir / "audit" / "coverage.csv", index=False)
    strategy_targets = _safe_concat(
        [b.targets_by_strategy[sid].assign(strategy_id=sid, sample=b.sample)
         for b in bundles for sid in b.targets_by_strategy
         if b.targets_by_strategy[sid] is not None and not b.targets_by_strategy[sid].empty]
    )
    strategy_targets.to_parquet(run_dir / "audit" / "strategy_targets.parquet", index=False)
    weight_audit.to_csv(run_dir / "audit" / "weight_audit.csv", index=False)
    fold_audit.to_csv(run_dir / "audit" / "fold_audit.csv", index=False)
    model_trials.to_csv(run_dir / "audit" / "model_trials.csv", index=False)

    # research
    features.to_parquet(run_dir / "research" / "features.parquet", index=False)
    scores.to_parquet(run_dir / "research" / "scores.parquet", index=False)
    targets_b.to_parquet(run_dir / "research" / "targets.parquet", index=False)
    labels.to_parquet(run_dir / "research" / "labels.parquet", index=False)
    predictions_all.to_parquet(run_dir / "research" / "predictions.parquet", index=False)
    predictions.to_parquet(run_dir / "research" / "model_predictions.parquet", index=False)
    monthly_ic.to_csv(run_dir / "research" / "monthly_ic.csv", index=False)
    quintile.to_csv(run_dir / "research" / "quintile_returns.csv", index=False)
    top30.to_csv(run_dir / "metrics" / "top30_metrics.csv", index=False)

    # ledger
    for name, obj, suffix in [
        ("orders", orders, "parquet"), ("trades", trades, "parquet"), ("positions", positions, "parquet"),
        ("cashflows", cashflows, "parquet"), ("terminal_open", terminal_open, "parquet"),
        ("open_equity_marks", open_equity_marks, "parquet"), ("rejects", rejects, "parquet"),
    ]:
        obj.to_parquet(run_dir / "ledger" / f"{name}.{suffix}", index=False)
    nav_daily.to_csv(run_dir / "ledger" / "nav_daily.csv", index=False)

    # metrics
    summary.to_csv(run_dir / "metrics" / "summary.csv", index=False)
    monthly_returns.to_csv(run_dir / "metrics" / "monthly_returns.csv", index=False)
    annual_returns.to_csv(run_dir / "metrics" / "annual_returns.csv", index=False)
    comparisons.to_csv(run_dir / "metrics" / "comparisons.csv", index=False)
    excluded.to_csv(run_dir / "metrics" / "excluded_periods.csv", index=False)
    stress.to_csv(run_dir / "metrics" / "stress.csv", index=False)

    # experiment log
    exp_rows = [
        {"experiment_id": "base", "description": "primary base-cost strategies", "scenario_id": "base",
         "status": "run", "exploratory": False},
        {"experiment_id": "cost_stress", "description": "0/5/10/20/30/50 bp one-way cost stress for B/C/D",
         "scenario_id": "cost", "status": "run", "exploratory": True},
        {"experiment_id": "top_k_stress", "description": "K=30/50/100", "scenario_id": "topk",
         "status": "not_run", "exploratory": True},
        {"experiment_id": "quarterly", "description": "quarterly rebalance", "scenario_id": "freq",
         "status": "not_run", "exploratory": True},
    ]
    pd.DataFrame(exp_rows).to_csv(run_dir / "audit" / "experiment_log.csv", index=False)

    # report + figures
    meta = {
        "run_id": run_id, "stage": stage, "source_kind": source, "snapshot": snapshot,
        "started_utc": started, "finished_utc": utc_now_iso(),
        "run_level": {"demo": "S1_offline", "smoke": "smoke", "dev": "dev", "final": "final"}.get(stage, stage),
        "synthetic": source == "synthetic", "data_end": cfg["data_end"],
        "n_signals": int(len(schedule)), "n_eval_months": int(sum(len(b.eval_schedule) for b in bundles)),
        "notes": "Synthetic snapshot is for engineering verification only; not real-market evidence." if source == "synthetic" else "Real-data branch must be graded separately.",
    }
    write_report(run_dir, cfg=cfg, meta=meta, summary=summary, monthly_ic=monthly_ic,
                 top30=top30, comparisons=comparisons, annual_returns=annual_returns,
                 excluded=excluded, bundles=bundles, monthly_returns=monthly_returns,
                 nav_daily=nav_daily, fold_audit=fold_audit)
    write_figures(run_dir, cfg=cfg, meta=meta, summary=summary, monthly_returns=monthly_returns,
                  monthly_ic=monthly_ic, quintile=quintile, top30=top30,
                  bundles=bundles, nav_daily=nav_daily)

    # manifest (never self-hash)
    outputs = {}
    skip = {"manifest.json", "run.log", "verification.json"}
    for p in sorted(run_dir.rglob("*")):
        if p.is_file() and p.name not in skip:
            outputs[p.relative_to(run_dir).as_posix()] = sha256_file(p)
    processed_dir = PROJECT_ROOT / "data" / "processed" / source / snapshot
    input_files = {}
    if processed_dir.exists():
        input_files = hash_files(sorted(p for p in processed_dir.glob("*") if p.is_file()), processed_dir)
    (run_dir / "config.json").write_text(
        json.dumps(config_for_manifest(cfg), ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8"
    )
    if cfg.get("config_path"):
        shutil.copy2(cfg["config_path"], run_dir / "config.toml")
    manifest = {
        "run_id": run_id, "stage": stage, "source_kind": source, "snapshot": snapshot,
        "input_snapshot": {"source": source, "snapshot": snapshot, "files": input_files},
        "config": config_for_manifest(cfg), "config_sha256": cfg.get("config_sha256"),
        "code_version": {"fingerprint": code_fingerprint(), "git": git_info()},
        "environment": environment_info(), "dependencies": _dependency_versions(),
        "created_utc": started, "finished_utc": utc_now_iso(), "seed": cfg["seed"],
        "timezone": cfg["timezone"], "run_level": meta["run_level"], "synthetic": source == "synthetic",
        "n_signals": meta.get("n_signals"), "n_eval_months": meta.get("n_eval_months"),
        "notes": meta["notes"], "outputs": outputs,
    }
    if extra_manifest:
        manifest.update(extra_manifest)
    write_json(run_dir / "manifest.json", manifest)
    # verification is produced after manifest so verify can refresh it
    write_json(run_dir / "verification.json", {"passed": None, "status": "not_yet_verified"})
    logger.info("artifacts written for %s", run_id)
    return run_dir


def _dependency_versions() -> dict[str, str]:
    from importlib.metadata import version, PackageNotFoundError

    out = {}
    for pkg in ["numpy", "pandas", "scipy", "pyarrow", "duckdb", "scikit-learn", "lightgbm", "matplotlib", "plotly", "streamlit", "pytest"]:
        try:
            out[pkg] = version(pkg)
        except PackageNotFoundError:
            out[pkg] = "missing"
    return out


def run(stage: str, config: dict, source: str, snapshot: str, run_id: str,
        signal: Optional[str] = None, history: Optional[str] = None,
        freeze_id: Optional[str] = None) -> dict:
    configure_logging()
    if stage == "smoke":
        if not signal:
            raise InputError("--signal is required for --stage smoke")
        return run_smoke(config, source, snapshot, run_id, signal)
    if stage == "dev":
        if source != "synthetic":
            raise InputError("real-data dev is blocked in this build; use synthetic demo or document the gap")
        bundles = [_prepare_dev(config, source, snapshot)]
        _write_run(run_id, stage, source, snapshot, config, bundles)
        return {"run_id": run_id, "stage": stage, "status": "ok", "run_dir": str(PROJECT_ROOT / "runs" / run_id)}
    if stage == "demo":
        if source != "synthetic":
            raise InputError("--stage demo only accepts --source synthetic")
        dev = _prepare_dev(config, source, snapshot)
        hold = _prepare_holdout(config, source, snapshot, dev)
        bundles = [dev, hold]
        _write_run(run_id, stage, source, snapshot, config, bundles)
        return {"run_id": run_id, "stage": stage, "status": "ok", "run_dir": str(PROJECT_ROOT / "runs" / run_id)}
    if stage == "final":
        if source != "synthetic":
            raise InputError("real-data final is blocked pending a verified snapshot and freeze; see STATUS.md")
        if not freeze_id:
            raise InputError("--freeze-id is required for --stage final")
        if not history:
            raise InputError("--history is required for --stage final and must match the frozen dev snapshot")
        if str(history) != str(snapshot):
            raise InputError(
                "the current synthetic final path trains from --snapshot; "
                "--history must equal --snapshot until a separate real-data snapshot loader is implemented"
            )
        from .freeze_guard import validate_freeze
        freeze_record = validate_freeze(
            freeze_id,
            config=config,
            source=source,
            snapshot=snapshot,
            history=history,
            require_history=True,
        )
        # Synthetic path: run only the holdout; require a prior dev freeze.
        dev = _prepare_dev(config, source, snapshot)
        hold = _prepare_holdout(config, source, snapshot, dev)
        _write_run(run_id, stage, source, snapshot, config, [hold],
                   extra_manifest={"freeze_id": freeze_id, "freeze_record_digest": freeze_record.get("record_digest"),
                                   "freeze_validated_utc": utc_now_iso(), "history_snapshot": history,
                                   "snapshot_matches_history": True})
        return {"run_id": run_id, "stage": stage, "status": "ok", "run_dir": str(PROJECT_ROOT / "runs" / run_id)}
    raise InputError(f"unknown stage: {stage}")


def run_smoke(config: dict, source: str, snapshot: str, run_id: str, signal: str) -> dict:
    """Single-signal audit → score → label → diagnostics → account → report."""

    from .reporting.report import write_report, write_figures
    from .reporting.performance import summarise_strategy

    sig = pd.Timestamp(signal)
    # Smoke reads through data_end so the exit leg is available; it does not train.
    tables = load_snapshot(source, snapshot, date_cutoff=config["data_end"], config=config)
    start = min(pd.Timestamp(config["signal_start"]), sig)
    sched_all = build_schedule(tables["calendar"], start, sig, data_end=config["data_end"])
    row = sched_all.loc[pd.to_datetime(sched_all["signal_date"]) == sig]
    if row.empty:
        raise InputError(f"signal {signal} is not a complete month-end signal in this snapshot")
    sched = row.reset_index(drop=True)
    features, scores, targets_b, coverage = _compute_scores_for_schedule(tables, sched, config)
    labels = build_labels(sched, tables["bars"], tables["events"])
    eval_dates = [sig]
    scores_eval = scores.assign(model_id="equal_score").copy()
    monthly_ic, quintile, top30 = _eval_diagnostics(scores_eval, labels, config)
    monthly_ic = _with_sample(monthly_ic, "smoke")
    quintile = _with_sample(quintile, "smoke")
    top30 = _with_sample(top30, "smoke")
    targets = _B_targets(targets_b, eval_dates)
    for c in ["signal_date"]:
        scores_eval[c] = pd.to_datetime(scores_eval[c])
    # Simple one-strategy engine, same as B.
    from .backtest.engine import run_strategy
    market = {k: tables[k] for k in ("bars", "security_rules", "events", "calendar")}
    result = run_strategy(sched, targets, market, config, strategy_id="B_equal_score", initial_cash=float(config["initial_cash"]))
    result = _attach_sample_to_engine(result, "smoke", "B_equal_score")
    monthly = result["monthly_returns"]
    summary = pd.DataFrame([summarise_strategy(sample="smoke", strategy_id="B_equal_score",
                                                monthly_returns=monthly, nav_daily=result["nav_daily"],
                                                benchmark_returns=None, annual_rf=float(config["annual_rf"]),
                                                trading_days=int(config["trading_days"]))])

    run_dir = PROJECT_ROOT / "runs" / run_id
    if run_dir.exists():
        raise RunConflictError(f"run id already exists: {run_id}; choose a new run_id")
    for sub in ["audit", "research", "ledger", "metrics", "figures"]:
        (run_dir / sub).mkdir(parents=True, exist_ok=True)
    logger = configure_logging(run_dir / "run.log")
    started = utc_now_iso()
    sched.to_csv(run_dir / "audit" / "schedule.csv", index=False)
    coverage.to_csv(run_dir / "audit" / "coverage.csv", index=False)
    scores.to_parquet(run_dir / "research" / "scores.parquet", index=False)
    targets_b.to_parquet(run_dir / "research" / "targets.parquet", index=False)
    labels.to_parquet(run_dir / "research" / "labels.parquet", index=False)
    monthly_ic.to_csv(run_dir / "research" / "monthly_ic.csv", index=False)
    quintile.to_csv(run_dir / "research" / "quintile_returns.csv", index=False)
    top30.to_csv(run_dir / "metrics" / "top30_metrics.csv", index=False)
    pd.DataFrame([
        {"experiment_id": "smoke", "description": "single-signal audit and B equal-score account", "scenario_id": "smoke", "status": "run", "exploratory": False}
    ]).to_csv(run_dir / "audit" / "experiment_log.csv", index=False)
    for name, obj in [("orders", result["orders"]), ("trades", result["trades"]), ("positions", result["positions"]),
                      ("cashflows", result["cashflows"]), ("terminal_open", result["terminal_open"]),
                      ("open_equity_marks", result["open_equity_marks"]), ("rejects", result["rejects"])]:
        obj.to_parquet(run_dir / "ledger" / f"{name}.parquet", index=False)
    result["nav_daily"].to_csv(run_dir / "ledger" / "nav_daily.csv", index=False)
    monthly.to_csv(run_dir / "metrics" / "monthly_returns.csv", index=False)
    summary.to_csv(run_dir / "metrics" / "summary.csv", index=False)
    annual_table(monthly).to_csv(run_dir / "metrics" / "annual_returns.csv", index=False)
    pd.DataFrame(columns=["sample", "layer", "comparison", "n_months", "mean_diff", "ci_low", "ci_high", "win_rate", "std_diff", "t_stat"]).to_csv(run_dir / "metrics" / "comparisons.csv", index=False)
    pd.DataFrame(columns=["sample", "strategy_id", "bps", "mean_monthly_return", "annualized_return", "annualized_volatility", "sharpe_ratio", "max_drawdown", "status"]).to_csv(run_dir / "metrics" / "stress.csv", index=False)
    pd.DataFrame(columns=["sample", "signal_date", "reason", "label_end_date"]).to_csv(run_dir / "metrics" / "excluded_periods.csv", index=False)
    meta = {"run_id": run_id, "stage": "smoke", "source_kind": source, "snapshot": snapshot,
            "started_utc": started, "finished_utc": utc_now_iso(),
            "run_level": "smoke", "synthetic": source == "synthetic",
            "data_end": config["data_end"], "n_signals": 1, "n_eval_months": 1,
            "notes": "Single-signal smoke; no walk-forward models."}
    write_report(run_dir, cfg=config, meta=meta, summary=summary, monthly_ic=monthly_ic, top30=top30,
                 comparisons=pd.DataFrame(), annual_returns=annual_table(monthly), excluded=pd.DataFrame(),
                 bundles=[], monthly_returns=monthly, nav_daily=result["nav_daily"], fold_audit=pd.DataFrame())
    write_figures(run_dir, cfg=config, meta=meta, summary=summary, monthly_returns=monthly,
                  monthly_ic=monthly_ic, quintile=quintile, top30=top30,
                  bundles=[], nav_daily=result["nav_daily"])
    processed_dir = PROJECT_ROOT / "data" / "processed" / source / snapshot
    input_files = hash_files(sorted(p for p in processed_dir.glob("*") if p.is_file()), processed_dir) if processed_dir.exists() else {}
    outputs = {}
    for p in sorted(run_dir.rglob("*")):
        if p.is_file() and p.name not in {"manifest.json", "run.log", "verification.json"}:
            outputs[p.relative_to(run_dir).as_posix()] = sha256_file(p)
    (run_dir / "config.json").write_text(
        json.dumps(config_for_manifest(config), ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8"
    )
    if config.get("config_path"):
        shutil.copy2(config["config_path"], run_dir / "config.toml")
    manifest = {"run_id": run_id, "stage": "smoke", "source_kind": source, "snapshot": snapshot,
                "input_snapshot": {"source": source, "snapshot": snapshot, "files": input_files},
                "config": config_for_manifest(config), "config_sha256": config.get("config_sha256"),
                "code_version": {"fingerprint": code_fingerprint(), "git": git_info()},
                "environment": environment_info(), "dependencies": _dependency_versions(),
                "created_utc": started, "finished_utc": utc_now_iso(), "seed": config["seed"],
                "timezone": config["timezone"], "run_level": "smoke", "synthetic": source == "synthetic",
                "n_signals": 1, "n_eval_months": 1,
                "notes": meta["notes"], "outputs": outputs}
    write_json(run_dir / "manifest.json", manifest)
    write_json(run_dir / "verification.json", {"passed": None, "status": "not_yet_verified"})
    return {"run_id": run_id, "stage": "smoke", "status": "ok", "run_dir": str(run_dir)}


def freeze(run_id: str, freeze_id: str) -> dict:
    """Create a locked record for a completed dev run; never modifies it."""

    from .freeze_guard import build_freeze_record

    rec = build_freeze_record(run_id, freeze_id)
    return {
        "freeze_id": freeze_id,
        "run_id": run_id,
        "path": rec.get("path"),
        "status": "frozen",
        "record_digest": rec.get("record_digest"),
        "outputs_digest": rec.get("outputs_digest"),
    }
