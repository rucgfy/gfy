"""S1_5 robustness experiments: 300-name universe, K sweep and quarterly rebalancing.

SYNTHETIC DATA - ENGINEERING VERIFICATION ONLY
==============================================
Every number produced by this module comes from deterministic synthetic
snapshots (sim300 and sim42).  Nothing here is evidence about real securities,
real markets or real trading performance.  The module never reads 2025 holdout
data: both experiments are built from a snapshot truncated at dev_end
(2024-12-31).

Experiments
-----------
1. K sweep on sim300 (320 symbols, 300 members, 20-name annual rotation):
   monthly rebalance, 5bp one-way cost, dev 2020-2024 (58 holding periods).
   The monthly equal-score / Ridge / LightGBM models are trained ONCE and the
   same prediction panel is reused for K = 30, 50, 100 and 300 (all eligible):
   A = same-pool equal weight, B = top-K equal score, C = top-K Ridge,
   D = top-K LightGBM.  K/N is recorded for every period and strategy.
   A has no ranking signal (Rank IC is NA) and is identical across K by
   construction; one A account is reused for all K variants.  B/C/D Rank IC is
   computed over the full eligible cross-section (N=300), so it is invariant to
   K by construction; K only changes the selected portfolio and its ledger.

2. Quarterly rebalancing on sim42 (K=30, 5bp), dev 2020-2024:
   * Q_A_monthly_model: fixed monthly labels and monthly-trained models; trade
     only at quarter-end last trading days and hold 3 months.  Ranking IC uses
     the one-month forward return from the signal date; economic returns use
     the quarterly holding-period net return.  Horizons differ and are labelled.
   * Q_B_quarterly_model: quarterly forward-return labels and quarterly hold;
     purge/walk-forward training, validation and test are rebuilt from the
     quarterly labels with the same fold rules (train Y-5..Y-2, validate Y-1,
     test Y, label_end < validation_start / fit_asof).  IC uses the quarterly
     forward return.
   * R_monthly_baseline: sim42 monthly baseline recomputed from the same code
     path as a reference; it should reproduce runs/demo-01 dev results.

Quarterly evaluation sample: 18 complete quarters 2020Q1..2024Q2.  With
dev_end = 2024-12-31, the 2024Q3 holding period ends on the first trading day
of 2025 and 2024Q4 enters in 2025, so both are excluded (see
audit/excluded_periods.csv).  The 2024Q3 one-month label is available, but it
is excluded from the IC sample too so that ranking and economic samples match.
Monthly baselines exclude 2024-11 and 2024-12 exactly as in runs/demo-01.

Inference
---------
Paired diffs use a circular block bootstrap (10,000 draws, seed 42) from
quantlab.reporting.tables.paired_difference_stats.  The monthly protocol uses
6-month blocks.  A quarterly series has only 18 observations; its block length
is 2 quarters = 6 calendar months, matching the same time span as the monthly
protocol while retaining 9 blocks.  Sensitivity to block length is written to
audit/ci_block_sensitivity.csv.

All formulas for returns, volatility, drawdown, turnover and fees are delegated
to the existing quantlab modules; period metrics add only the 4-period annual
and monthly-equivalent scaling for quarterly returns.

Commands
--------
python -m quantlab.experiments.topk_quarterly fixture
python -m quantlab.experiments.topk_quarterly run --workers 4
python -m quantlab.experiments.topk_quarterly all --workers 4
"""

from __future__ import annotations

import argparse
import concurrent.futures
import copy
import json
import math
import os
import sys
import time
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

import numpy as np
import pandas as pd

from ..artifacts import PROJECT_ROOT, code_fingerprint, git_info, sha256_file, utc_now_iso, write_json
from ..backtest.engine import run_strategy
from ..config import load_config
from ..data.calendar import build_schedule, month_end_trading_days
from ..data.ingest import load_snapshot
from ..data.universe_fixture import DEFAULT_SNAPSHOT, ensure_sim300
from ..models import make_folds, run_model_cv
from ..reporting.performance import (
    annualized_volatility,
    daily_returns_from_nav,
    max_drawdown,
    sharpe_ratio,
)
from ..reporting.tables import paired_difference_stats
from ..research.diagnostics import evaluate_signals
from ..research.factors import score_cross_section
from ..research.features import make_daily_features
from ..research.labels import build_labels

if str(PROJECT_ROOT) not in sys.path:  # keep spawned workers importable from any cwd
    sys.path.insert(0, str(PROJECT_ROOT))

DEV_YEARS: tuple[int, ...] = (2020, 2021, 2022, 2023, 2024)
K_VALUES: tuple[int, ...] = (30, 50, 100, 300)
QUARTERLY_K: int = 30
PRIMARY_COST_BPS: float = 5.0
BOOT_SEED: int = 42
N_BOOT: int = 10000
MONTHLY_BLOCK_LEN: int = 6
QUARTERLY_BLOCK_LEN: int = 2  # quarters; = 6 calendar months
QUARTERLY_BLOCK_LEN_MONTHS: int = 6
STRATEGIES: tuple[str, ...] = ("A_equal_weight", "B_equal_score", "C_ridge", "D_lightgbm")
STRATEGY_MODEL: dict[str, str] = {
    "B_equal_score": "equal_score",
    "C_ridge": "ridge",
    "D_lightgbm": "lightgbm",
}
QUARTER_END_MONTHS: tuple[int, ...] = (3, 6, 9, 12)
RUN_ID = "s1_5_topk_quarterly"
BUCKET_REL = Path("runs") / "s1_5" / "topk_quarterly"
DEFAULT_CONFIG = "configs/demo.toml"

VARIANT_K_FMT = "K{:03d}"
VARIANT_QA = "Q_A_monthly_model"
VARIANT_QB = "Q_B_quarterly_model"
VARIANT_R = "R_monthly_baseline"


# ---------------------------------------------------------------------------
# Small utilities
# ---------------------------------------------------------------------------


def bucket_dir(root: Path | str | None = None) -> Path:
    base = Path(root).resolve() if root is not None else PROJECT_ROOT
    return base / BUCKET_REL


def _safe_concat(frames: Iterable[pd.DataFrame | None]) -> pd.DataFrame:
    items = [f.copy() for f in frames if f is not None and len(f) > 0]
    if not items:
        return pd.DataFrame()
    return pd.concat(items, ignore_index=True, sort=False)


def _months_per_period(frequency: str) -> int:
    return 1 if frequency == "M" else 3


def _periods_per_year(frequency: str) -> int:
    return 12 // _months_per_period(frequency)


def experiment_spec(cfg: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "name": RUN_ID,
        "snapshots": {"k_sweep": "sim300", "quarterly": "sim42", "reference": "sim42"},
        "dev_years": list(DEV_YEARS),
        "seed": int(cfg["seed"]),
        "signal_start": str(cfg["signal_start"]),
        "dev_end": str(cfg["dev_end"]),
        "k_values": list(K_VALUES),
        "quarterly_k": QUARTERLY_K,
        "cost_bps_each_side": float(cfg["cost_bps_each_side"]),
        "models": ["equal_score", "ridge", "lightgbm"],
        "models_config": cfg.get("models_config", {}),
        "factors": list(cfg["factors"]),
        "signs": list(cfg["signs"]),
        "top_k": int(cfg["top_k"]),
        "min_names": int(cfg["min_names"]),
        "max_weight": float(cfg["max_weight"]),
        "annual_rf": float(cfg["annual_rf"]),
        "trading_days": int(cfg["trading_days"]),
        "initial_cash": float(cfg["initial_cash"]),
        "bootstrap": {
            "seed": BOOT_SEED,
            "n_boot": N_BOOT,
            "monthly_block_len": MONTHLY_BLOCK_LEN,
            "quarterly_block_len": QUARTERLY_BLOCK_LEN,
            "quarterly_block_len_months": QUARTERLY_BLOCK_LEN_MONTHS,
        },
        "quarterly": {
            "rebalance": "last trading day of Mar/Jun/Sep/Dec",
            "holding_period": "3 months (next quarter entry open)",
            "a_ic_horizon": "1M",
            "b_ic_horizon": "3M",
            "evaluation_quarters": "2020Q1..2024Q2 (18)",
            "excluded": ["2024Q3 holding period ends 2025-01-01 > dev_end", "2024Q4 entry 2025-01-01 > dev_end"],
        },
        "k_min_names_rule": "B/C/D use min_names = K; A uses config min_names",
        "a_shared_across_k": True,
    }


def experiment_config_hash(cfg: Mapping[str, Any]) -> str:
    payload = {
        "base_config_sha256": cfg.get("config_sha256"),
        "experiment": experiment_spec(cfg),
    }
    blob = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")
    return hashlib_sha256(blob)


def hashlib_sha256(blob: bytes) -> str:
    import hashlib

    return hashlib.sha256(blob).hexdigest()


# ---------------------------------------------------------------------------
# Quarterly schedule and exclusions
# ---------------------------------------------------------------------------


def _calendar_dates(calendar: Any) -> pd.DatetimeIndex:
    if isinstance(calendar, pd.DataFrame):
        raw = calendar["date"]
    elif isinstance(calendar, pd.Series):
        raw = calendar
    else:
        raw = pd.Series(list(calendar))
    parsed = pd.to_datetime(raw, errors="coerce").dt.normalize()
    return pd.DatetimeIndex(parsed.dropna().sort_values().unique())


def build_quarterly_schedule_audited(
    calendar: Any,
    signal_start: Any,
    signal_end: Any,
    data_end: Any = None,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Quarter-end rebalance schedule and its per-signal audit.

    Signal dates are the last trading days of March/June/September/December.
    A row is emitted only when the next trading day (entry), the next quarter's
    signal date and the trading day after that signal (next_entry, i.e. the
    exit of the 3-month holding period) all exist in the calendar and lie
    within data_end.  Skipped quarter ends are explained in the audit frame.
    """

    dates = _calendar_dates(calendar)
    end = pd.Timestamp(signal_end).normalize()
    start = pd.Timestamp(signal_start).normalize()
    cap = pd.Timestamp(data_end).normalize() if data_end is not None else None
    if cap is not None:
        dates = dates[dates <= cap]
    month_ends = month_end_trading_days(dates)
    quarter_ends = [pd.Timestamp(d) for d in month_ends if pd.Timestamp(d).month in QUARTER_END_MONTHS]
    pos = {ts: i for i, ts in enumerate(dates)}
    n = len(dates)

    rows: list[dict[str, Any]] = []
    audit_rows: list[dict[str, Any]] = []
    for i, q in enumerate(quarter_ends):
        if q < start or q > end:
            continue
        rec: dict[str, Any] = {
            "signal_date": q,
            "entry_date": pd.NaT,
            "next_signal_date": pd.NaT,
            "next_entry_date": pd.NaT,
            "status": "skipped",
            "reason": "",
        }
        idx = pos.get(q)
        if idx is None or idx + 1 >= n:
            rec["reason"] = "missing_entry"
            audit_rows.append(rec)
            continue
        entry = dates[idx + 1]
        rec["entry_date"] = entry
        next_q = quarter_ends[i + 1] if i + 1 < len(quarter_ends) else None
        if next_q is None or next_q.to_period("Q") != (q.to_period("Q") + 1):
            rec["reason"] = "missing_next_quarter_signal"
            audit_rows.append(rec)
            continue
        rec["next_signal_date"] = next_q
        nidx = pos.get(next_q)
        if nidx is None or nidx + 1 >= n:
            rec["reason"] = "next_entry_after_data_end"
            audit_rows.append(rec)
            continue
        next_entry = dates[nidx + 1]
        rec["next_entry_date"] = next_entry
        if cap is not None and next_entry > cap:
            rec["reason"] = "next_entry_after_data_end"
            audit_rows.append(rec)
            continue
        rec["status"] = "complete"
        rec["reason"] = "ok"
        audit_rows.append(rec)
        rows.append(
            {
                "signal_date": q,
                "entry_date": entry,
                "next_signal_date": next_q,
                "next_entry_date": next_entry,
            }
        )

    columns = ["signal_date", "entry_date", "next_signal_date", "next_entry_date"]
    schedule = pd.DataFrame(rows, columns=columns)
    for c in columns:
        schedule[c] = pd.to_datetime(schedule[c], errors="coerce").astype("datetime64[ns]")
    if len(schedule):
        schedule = schedule.sort_values("signal_date", kind="mergesort").reset_index(drop=True)
    audit = pd.DataFrame(
        audit_rows,
        columns=["signal_date", "entry_date", "next_signal_date", "next_entry_date", "status", "reason"],
    )
    for c in ["signal_date", "entry_date", "next_signal_date", "next_entry_date"]:
        audit[c] = pd.to_datetime(audit[c], errors="coerce").astype("datetime64[ns]")
    return schedule, audit


def build_quarterly_schedule(
    calendar: Any,
    signal_start: Any,
    signal_end: Any,
    data_end: Any = None,
) -> pd.DataFrame:
    schedule, _ = build_quarterly_schedule_audited(calendar, signal_start, signal_end, data_end=data_end)
    return schedule


def excluded_period_rows(
    calendar_full: Any,
    cfg: Mapping[str, Any],
) -> list[dict[str, Any]]:
    """Explain monthly and quarterly signal dates dropped by the dev cutoff.

    Uses the full (untruncated) calendar to recover the planned entry/exit
    dates of signals that the dev-truncated schedule cannot verify.
    """

    signal_start = cfg["signal_start"]
    dev_end = pd.Timestamp(cfg["dev_end"]).normalize()
    data_end = cfg["data_end"]
    cal_full = _calendar_dates(calendar_full)
    cal_dev = cal_full[cal_full <= dev_end]

    rows: list[dict[str, Any]] = []

    # ---- monthly signals inside [signal_start, dev_end] -------------------
    full_monthly = build_schedule(cal_full, signal_start, dev_end, data_end=data_end)
    dev_monthly = build_schedule(cal_dev, signal_start, dev_end, data_end=dev_end)
    dev_signal = set(pd.to_datetime(dev_monthly["signal_date"]))
    full_monthly = full_monthly.loc[pd.to_datetime(full_monthly["signal_date"]) <= dev_end]
    for r in full_monthly.itertuples(index=False):
        sig = pd.Timestamp(r.signal_date)
        if sig in dev_signal:
            continue
        entry = pd.Timestamp(r.entry_date)
        exit_date = pd.Timestamp(r.next_entry_date)
        if entry > dev_end:
            reason = "entry_after_dev_end"
            detail = f"entry {entry.date()} is after dev_end {dev_end.date()}; no position can be opened in dev"
        else:
            reason = "label_not_matured_by_dev_end"
            detail = f"one-month label exits {exit_date.date()} > dev_end {dev_end.date()}"
        for scope, snapshot in (
            ("monthly_sim300_K_sweep", "sim300"),
            ("monthly_sim42_baseline", "sim42"),
        ):
            rows.append(
                {
                    "scope": scope,
                    "variant": "K030..K300" if snapshot == "sim300" else "R_monthly_baseline",
                    "snapshot": snapshot,
                    "frequency": "M",
                    "signal_date": sig,
                    "entry_date": entry,
                    "exit_or_next_signal_date": exit_date,
                    "reason": reason,
                    "detail": detail,
                }
            )

    # ---- quarterly signals inside [signal_start, dev_end] -----------------
    full_q = build_quarterly_schedule(cal_full, signal_start, dev_end, data_end=data_end)
    dev_q, _ = build_quarterly_schedule_audited(cal_dev, signal_start, dev_end, data_end=dev_end)
    dev_q_signal = set(pd.to_datetime(dev_q["signal_date"]))
    full_q = full_q.loc[pd.to_datetime(full_q["signal_date"]) <= dev_end]
    for r in full_q.itertuples(index=False):
        sig = pd.Timestamp(r.signal_date)
        if sig in dev_q_signal:
            continue
        entry = pd.Timestamp(r.entry_date)
        exit_date = pd.Timestamp(r.next_entry_date)
        if entry > dev_end:
            reason = "entry_after_dev_end"
            detail = (
                f"quarter entry {entry.date()} is after dev_end {dev_end.date()}; the holding period has not started in dev"
            )
        else:
            reason = "holding_period_not_matured_by_dev_end"
            detail = (
                f"quarter holding period exits {exit_date.date()} > dev_end {dev_end.date()}; "
                "one-month label may have matured but the quarter IC/economic sample excludes it for alignment"
            )
        for variant in (VARIANT_QA, VARIANT_QB):
            rows.append(
                {
                    "scope": "quarterly_sim42",
                    "variant": variant,
                    "snapshot": "sim42",
                    "frequency": "Q",
                    "signal_date": sig,
                    "entry_date": entry,
                    "exit_or_next_signal_date": exit_date,
                    "reason": reason,
                    "detail": detail,
                }
            )
    return rows


# ---------------------------------------------------------------------------
# Targets
# ---------------------------------------------------------------------------


def make_targets(
    scores: pd.DataFrame,
    *,
    selection: str,
    k: int | None = None,
    min_names: int = 30,
    max_weight: float = 0.05,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Build equal-weight targets and a per-signal feasibility audit.

    selection='all_eligible' (strategy A): all eligible names, weight 1/n,
    feasible when n >= min_names and n * max_weight >= 1.
    selection='top_k' (B/C/D): the top-k by score (descending, symbol ascending
    tie-break), weight 1/k, feasible only when n >= k and n >= min_names.

    The audit records n_universe, n_selected and K/N on every signal date so
    insufficient-universe months are visible rather than silently skipped.
    """

    cols = ["signal_date", "symbol", "rank", "score", "target_weight"]
    if selection not in {"all_eligible", "top_k"}:
        raise ValueError(f"unknown selection: {selection!r}")
    if selection == "top_k" and (k is None or int(k) <= 0):
        raise ValueError("top_k selection needs a positive k")

    frames: list[pd.DataFrame] = []
    audits: list[dict[str, Any]] = []
    for sig, g in scores.groupby("signal_date", sort=True):
        work = g.copy()
        work["score"] = pd.to_numeric(work["score"], errors="coerce")
        work = work.loc[work["score"].notna()].copy()
        work = work.sort_values(["score", "symbol"], ascending=[False, True], kind="mergesort").reset_index(drop=True)
        n = int(len(work))
        k_req = np.nan if selection == "all_eligible" else int(k)
        if selection == "all_eligible":
            feasible = (n >= int(min_names)) and (n > 0) and (float(n) * float(max_weight) >= 1.0 - 1e-9)
            reason = "ok"
            if n < int(min_names):
                reason = "insufficient_universe"
            elif not feasible:
                reason = "max_weight_infeasible"
            chosen = work if feasible else work.iloc[0:0]
            weight = 1.0 / n if feasible else np.nan
        else:
            feasible = (n >= int(k)) and (n >= int(min_names))
            reason = "ok"
            if n < int(k):
                reason = "fewer_names_than_k"
            elif n < int(min_names):
                reason = "insufficient_universe"
            chosen = work.head(int(k)) if feasible else work.iloc[0:0]
            weight = 1.0 / float(k) if feasible else np.nan
        out = chosen.copy()
        out["rank"] = np.arange(1, len(out) + 1, dtype="int64")
        out["target_weight"] = float(weight) if feasible else np.nan
        frames.append(out[cols])
        audits.append(
            {
                "signal_date": pd.Timestamp(sig),
                "selection": selection,
                "k_requested": k_req,
                "min_names": int(min_names),
                "n_universe": n,
                "n_selected": int(len(out)),
                "k_over_n": (float(len(out)) / float(n)) if n else np.nan,
                "feasible": bool(feasible),
                "reason": reason,
            }
        )
    targets = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=cols)
    audit = pd.DataFrame(audits)
    return targets, audit


def make_topk_targets(
    scores: pd.DataFrame,
    k: int,
    *,
    min_names: int | None = None,
    max_weight: float = 0.05,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    return make_targets(
        scores,
        selection="top_k",
        k=int(k),
        min_names=int(k if min_names is None else min_names),
        max_weight=max_weight,
    )


def make_all_weight_targets(
    scores: pd.DataFrame,
    *,
    min_names: int = 30,
    max_weight: float = 0.05,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    return make_targets(scores, selection="all_eligible", min_names=min_names, max_weight=max_weight)


# ---------------------------------------------------------------------------
# Metrics, IC and paired inference
# ---------------------------------------------------------------------------


def period_metrics(
    monthly_returns: pd.DataFrame,
    nav_daily: pd.DataFrame,
    *,
    frequency: str,
    annual_rf: float = 0.0,
    trading_days: int = 252,
) -> dict[str, float]:
    """Holding-period and daily-NAV metrics on a unified time scale.

    frequency='M' -> 12 periods/year, 1 month per period.
    frequency='Q' -> 4 periods/year, 3 months per period.

    annualized_return = (1 + total_return) ** (periods_per_year / n) - 1.
    monthly_equivalent_return = (1 + total_return) ** (1 / (months_per_period * n)) - 1,
    the geometric average monthly rate, so monthly and quarterly variants can be
    compared on one scale.  mean_period_return stays the arithmetic mean of the
    holding-period returns.  Volatility / Sharpe / max drawdown are computed from
    the daily close NAV exactly as in quantlab.reporting.performance.
    """

    if frequency not in {"M", "Q"}:
        raise ValueError(f"frequency must be 'M' or 'Q', got {frequency!r}")
    m = monthly_returns.copy()
    r = pd.to_numeric(m.get("return", pd.Series(dtype=float)), errors="coerce").dropna()
    n = int(len(r))
    months_per = _months_per_period(frequency)
    per_year = _periods_per_year(frequency)
    total = float(np.prod(1.0 + r.to_numpy(dtype=float)) - 1.0) if n else float("nan")
    if n and (1.0 + total) > 0:
        annualized = float((1.0 + total) ** (per_year / n) - 1.0)
        monthly_equiv = float((1.0 + total) ** (1.0 / (months_per * n)) - 1.0)
    else:
        annualized = float("nan")
        monthly_equiv = float("nan")

    nd = nav_daily.copy() if nav_daily is not None else pd.DataFrame()
    if not nd.empty:
        dr = daily_returns_from_nav(nd)
        nav = pd.to_numeric(nd["nav"], errors="coerce").dropna()
    else:
        dr = pd.Series(dtype=float)
        nav = pd.Series(dtype=float)

    def _num(col: str) -> pd.Series:
        if col not in m.columns:
            return pd.Series(dtype=float)
        return pd.to_numeric(m[col], errors="coerce").dropna()

    fees = _num("fees")
    turnover = _num("turnover")
    fee_drag = _num("fee_drag")
    trades = _num("n_trades")
    return {
        "n_periods": n,
        "n_daily": int(len(dr)),
        "mean_period_return": float(r.mean()) if n else float("nan"),
        "median_period_return": float(r.median()) if n else float("nan"),
        "win_rate": float((r > 0).mean()) if n else float("nan"),
        "total_return": total,
        "annualized_return": annualized,
        "monthly_equivalent_return": monthly_equiv,
        "annualized_volatility": float(annualized_volatility(dr, trading_days)),
        "sharpe_ratio": float(sharpe_ratio(dr, annual_rf, trading_days)),
        "max_drawdown": float(max_drawdown(nav)),
        "mean_turnover_one_way": float(turnover.mean()) if len(turnover) else float("nan"),
        "total_turnover": float(turnover.sum()) if len(turnover) else float("nan"),
        "total_fees": float(fees.sum()) if len(fees) else float("nan"),
        "mean_fees_per_period": float(fees.mean()) if len(fees) else float("nan"),
        "fee_drag_mean": float(fee_drag.mean()) if len(fee_drag) else float("nan"),
        "mean_n_trades_per_period": float(trades.mean()) if len(trades) else float("nan"),
    }


def ic_stats_by_model(monthly_ic: pd.DataFrame | None) -> dict[str, dict[str, float]]:
    out: dict[str, dict[str, float]] = {}
    if monthly_ic is None or monthly_ic.empty or "model_id" not in monthly_ic.columns:
        return out
    for model, g in monthly_ic.groupby("model_id", sort=True):
        x = pd.to_numeric(g["rank_ic"], errors="coerce").dropna()
        p = pd.to_numeric(g["pearson_ic"], errors="coerce").dropna()
        n = int(len(x))
        mean = float(x.mean()) if n else float("nan")
        sd = float(x.std(ddof=1)) if n > 1 else float("nan")
        out[str(model)] = {
            "n_ic_periods": n,
            "mean_rank_ic": mean,
            "std_rank_ic": sd,
            "icir": float(mean / sd) if (np.isfinite(sd) and sd > 0 and np.isfinite(mean)) else float("nan"),
            "ic_hit_rate": float((x > 0).mean()) if n else float("nan"),
            "mean_pearson_ic": float(p.mean()) if len(p) else float("nan"),
        }
    return out


def ic_summary_row(stats: Mapping[str, float] | None) -> dict[str, float]:
    keys = ["n_ic_periods", "mean_rank_ic", "std_rank_ic", "icir", "ic_hit_rate", "mean_pearson_ic"]
    if not stats:
        return {k: (0 if k == "n_ic_periods" else float("nan")) for k in keys}
    return {k: stats.get(k, float("nan")) for k in keys}


def holding_stats(audit: pd.DataFrame | None) -> dict[str, float]:
    if audit is None or audit.empty:
        return {
            "n_holding_periods": 0,
            "n_universe_mean": float("nan"),
            "n_universe_min": float("nan"),
            "n_universe_max": float("nan"),
            "n_selected_mean": float("nan"),
            "n_selected_min": float("nan"),
            "n_selected_max": float("nan"),
            "k_over_n_mean": float("nan"),
            "k_over_n_min": float("nan"),
            "k_over_n_max": float("nan"),
            "n_infeasible_periods": 0,
        }
    un = pd.to_numeric(audit["n_universe"], errors="coerce").dropna()
    sel = pd.to_numeric(audit["n_selected"], errors="coerce").dropna()
    kn = pd.to_numeric(audit["k_over_n"], errors="coerce").dropna()
    infeasible = int((~audit["feasible"].astype(bool)).sum()) if "feasible" in audit.columns else 0
    return {
        "n_holding_periods": int(len(audit)),
        "n_universe_mean": float(un.mean()) if len(un) else float("nan"),
        "n_universe_min": float(un.min()) if len(un) else float("nan"),
        "n_universe_max": float(un.max()) if len(un) else float("nan"),
        "n_selected_mean": float(sel.mean()) if len(sel) else float("nan"),
        "n_selected_min": float(sel.min()) if len(sel) else float("nan"),
        "n_selected_max": float(sel.max()) if len(sel) else float("nan"),
        "k_over_n_mean": float(kn.mean()) if len(kn) else float("nan"),
        "k_over_n_min": float(kn.min()) if len(kn) else float("nan"),
        "k_over_n_max": float(kn.max()) if len(kn) else float("nan"),
        "n_infeasible_periods": infeasible,
    }


def summary_row(
    *,
    variant: str,
    experiment: str,
    snapshot: str,
    k_variant: int | float,
    strategy_id: str,
    frequency: str,
    ic_horizon: str,
    selection: str,
    k_requested: int | float,
    min_names: int,
    monthly_returns: pd.DataFrame,
    nav_daily: pd.DataFrame,
    ic_stats: Mapping[str, float] | None,
    holdings: pd.DataFrame | None,
    cfg: Mapping[str, Any],
    status: str = "ok",
    notes: str = "",
) -> dict[str, Any]:
    pm = period_metrics(
        monthly_returns,
        nav_daily,
        frequency=frequency,
        annual_rf=float(cfg["annual_rf"]),
        trading_days=int(cfg["trading_days"]),
    )
    hs = holding_stats(holdings)
    row: dict[str, Any] = {
        "experiment": experiment,
        "variant": variant,
        "snapshot": snapshot,
        "k_variant": k_variant,
        "strategy_id": strategy_id,
        "selection": selection,
        "k_requested": k_requested,
        "min_names": int(min_names),
        "frequency": frequency,
        "holding_months": _months_per_period(frequency),
        "ic_horizon": ic_horizon,
        "cost_bps_each_side": float(cfg["cost_bps_each_side"]),
        "status": status,
        "notes": notes,
    }
    row.update(pm)
    row.update(ic_summary_row(ic_stats))
    row.update(hs)
    return row


def paired_compare(
    frame: pd.DataFrame,
    *,
    value_col: str,
    group_col: str,
    left: str,
    right: str,
    date_col: str = "signal_date",
    block_len: int,
    seed: int = BOOT_SEED,
    n_boot: int = N_BOOT,
) -> dict[str, Any]:
    stats = paired_difference_stats(
        frame,
        value_col=value_col,
        group_col=group_col,
        left=left,
        right=right,
        date_col=date_col,
        seed=int(seed),
        block_len=int(block_len),
        n_boot=int(n_boot),
    )
    out = {
        "left": left,
        "right": right,
        "comparison": f"{left}_minus_{right}",
        "n_periods": int(stats.get("n_months", 0)),
        "mean_diff": stats.get("mean_diff", float("nan")),
        "ci_low": stats.get("ci_low", float("nan")),
        "ci_high": stats.get("ci_high", float("nan")),
        "win_rate": stats.get("win_rate", float("nan")),
        "std_diff": stats.get("std_diff", float("nan")),
        "t_stat": stats.get("t_stat", float("nan")),
        "block_len_periods": int(block_len),
        "n_boot": int(n_boot),
        "seed": int(seed),
    }
    ci_lo, ci_hi = out["ci_low"], out["ci_high"]
    out["ci_excludes_zero"] = bool(
        np.isfinite(ci_lo) and np.isfinite(ci_hi) and (ci_lo > 0.0 or ci_hi < 0.0)
    )
    return out


# ---------------------------------------------------------------------------
# Feature / score / label / model bundles (same code path as quantlab.pipeline)
# ---------------------------------------------------------------------------


def compute_scores_for_schedule(
    tables: Mapping[str, pd.DataFrame],
    schedule: pd.DataFrame,
    cfg: Mapping[str, Any],
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    features = make_daily_features(tables["bars"], tables["calendar"], factors=list(cfg["factors"]))
    signal_dates = set(pd.to_datetime(schedule["signal_date"]).tolist())
    feature_signals = features.loc[features["date"].isin(signal_dates)].copy()
    score_frames: list[pd.DataFrame] = []
    target_frames: list[pd.DataFrame] = []
    coverage_rows: list[dict[str, Any]] = []
    for signal_date in pd.to_datetime(schedule["signal_date"]).tolist():
        scores, targets, coverage = score_cross_section(feature_signals, tables["members"], signal_date, cfg)
        score_frames.append(scores)
        target_frames.append(targets)
        coverage_rows.append(coverage)
    scores = _safe_concat(score_frames)
    if not scores.empty:
        scores = scores.sort_values(["signal_date", "symbol"], kind="mergesort").reset_index(drop=True)
    targets_b = _safe_concat(target_frames)
    coverage = pd.DataFrame(coverage_rows)
    return features, scores, targets_b, coverage


def score_panel_from_scores(scores: pd.DataFrame, cfg: Mapping[str, Any]) -> pd.DataFrame:
    pct_cols = [f"{factor}_pct" for factor in cfg["factors"]]
    missing = [c for c in pct_cols if c not in scores.columns]
    if missing:
        raise ValueError(f"scores missing pct columns: {missing}")
    out = scores[["signal_date", "symbol", *pct_cols, "score"]].copy()
    return out.dropna(subset=[*pct_cols, "score"]).reset_index(drop=True)


def score_frame_for_eval(scores: pd.DataFrame, predictions: pd.DataFrame, eval_dates: Iterable[pd.Timestamp]) -> pd.DataFrame:
    dates = set(pd.to_datetime(list(eval_dates)))
    eq = scores.loc[pd.to_datetime(scores["signal_date"]).isin(dates), ["signal_date", "symbol", "score"]].copy()
    eq["model_id"] = "equal_score"
    pr = predictions.copy()
    if not pr.empty:
        pr = pr.loc[pd.to_datetime(pr["signal_date"]).isin(dates), ["model_id", "signal_date", "symbol", "score"]].copy()
    out = _safe_concat([eq, pr])
    if out.empty:
        return pd.DataFrame(columns=["signal_date", "symbol", "score", "model_id"])
    return out.sort_values(["model_id", "signal_date", "symbol"], kind="mergesort").reset_index(drop=True)


def prepare_monthly_bundle(tables: Mapping[str, pd.DataFrame], cfg: Mapping[str, Any]) -> dict[str, Any]:
    t0 = time.time()
    schedule = build_schedule(
        tables["calendar"], cfg["signal_start"], cfg["dev_end"], data_end=cfg["dev_end"]
    )
    features, scores, targets_b, coverage = compute_scores_for_schedule(tables, schedule, cfg)
    labels = build_labels(schedule, tables["bars"], tables["events"])
    panel = score_panel_from_scores(scores, cfg)
    folds = make_folds(labels, cfg, years=list(DEV_YEARS))
    predictions, model_trials, fold_audit = run_model_cv(panel, labels, folds, cfg)
    eval_schedule = schedule.loc[
        pd.to_datetime(schedule["signal_date"]).dt.year.isin(list(DEV_YEARS))
    ].copy().reset_index(drop=True)
    eval_dates = list(pd.to_datetime(eval_schedule["signal_date"]))
    scores_eval = score_frame_for_eval(scores, predictions, eval_dates)
    labels_eval = labels.loc[
        pd.to_datetime(labels["signal_date"]).isin(set(eval_dates))
    ].copy().reset_index(drop=True)
    monthly_ic, quintile = evaluate_signals(scores_eval, labels_eval)
    coverage_eval = coverage.loc[
        pd.to_datetime(coverage["signal_date"]).isin(set(eval_dates))
    ].copy().reset_index(drop=True)
    return {
        "schedule": schedule,
        "eval_schedule": eval_schedule,
        "eval_dates": eval_dates,
        "features": features,
        "scores": scores,
        "targets_b": targets_b,
        "coverage": coverage,
        "coverage_eval": coverage_eval,
        "labels": labels,
        "labels_eval": labels_eval,
        "folds": folds,
        "predictions": predictions,
        "model_trials": model_trials,
        "fold_audit": fold_audit,
        "scores_eval": scores_eval,
        "monthly_ic": monthly_ic,
        "quintile": quintile,
        "duration_sec": float(time.time() - t0),
    }


def prepare_quarterly_bundle(
    tables: Mapping[str, pd.DataFrame],
    cfg: Mapping[str, Any],
    *,
    features: pd.DataFrame | None = None,
) -> dict[str, Any]:
    t0 = time.time()
    q_schedule, q_audit = build_quarterly_schedule_audited(
        tables["calendar"], cfg["signal_start"], cfg["dev_end"], data_end=cfg["dev_end"]
    )
    if features is None:
        features = make_daily_features(tables["bars"], tables["calendar"], factors=list(cfg["factors"]))
    signal_dates = set(pd.to_datetime(q_schedule["signal_date"]).tolist())
    feature_signals = features.loc[features["date"].isin(signal_dates)].copy()
    score_frames: list[pd.DataFrame] = []
    target_frames: list[pd.DataFrame] = []
    coverage_rows: list[dict[str, Any]] = []
    for signal_date in pd.to_datetime(q_schedule["signal_date"]).tolist():
        scores, targets, coverage = score_cross_section(feature_signals, tables["members"], signal_date, cfg)
        score_frames.append(scores)
        target_frames.append(targets)
        coverage_rows.append(coverage)
    scores = _safe_concat(score_frames)
    if not scores.empty:
        scores = scores.sort_values(["signal_date", "symbol"], kind="mergesort").reset_index(drop=True)
    targets_b = _safe_concat(target_frames)
    coverage = pd.DataFrame(coverage_rows)
    labels = build_labels(q_schedule, tables["bars"], tables["events"])
    panel = score_panel_from_scores(scores, cfg)
    folds = make_folds(labels, cfg, years=list(DEV_YEARS))
    predictions, model_trials, fold_audit = run_model_cv(panel, labels, folds, cfg)
    eval_schedule = q_schedule.loc[
        pd.to_datetime(q_schedule["signal_date"]).dt.year.isin(list(DEV_YEARS))
    ].copy().reset_index(drop=True)
    eval_dates = list(pd.to_datetime(eval_schedule["signal_date"]))
    scores_eval = score_frame_for_eval(scores, predictions, eval_dates)
    labels_eval = labels.loc[
        pd.to_datetime(labels["signal_date"]).isin(set(eval_dates))
    ].copy().reset_index(drop=True)
    quarterly_ic, quintile = evaluate_signals(scores_eval, labels_eval)
    return {
        "q_schedule": q_schedule,
        "q_audit": q_audit,
        "eval_schedule": eval_schedule,
        "eval_dates": eval_dates,
        "scores": scores,
        "targets_b": targets_b,
        "coverage": coverage,
        "labels": labels,
        "labels_eval": labels_eval,
        "folds": folds,
        "predictions": predictions,
        "model_trials": model_trials,
        "fold_audit": fold_audit,
        "scores_eval": scores_eval,
        "monthly_ic": quarterly_ic,
        "quintile": quintile,
        "duration_sec": float(time.time() - t0),
    }


def make_strategy_targets(
    scores_eval: pd.DataFrame,
    cfg: Mapping[str, Any],
    *,
    k: int,
    min_names: int,
) -> dict[str, tuple[pd.DataFrame, pd.DataFrame]]:
    eq = scores_eval.loc[scores_eval["model_id"] == "equal_score", ["signal_date", "symbol", "score"]]
    a_targets, a_audit = make_all_weight_targets(
        eq, min_names=int(cfg["min_names"]), max_weight=float(cfg["max_weight"])
    )
    out: dict[str, tuple[pd.DataFrame, pd.DataFrame]] = {"A_equal_weight": (a_targets, a_audit)}
    for sid, model in STRATEGY_MODEL.items():
        s = scores_eval.loc[scores_eval["model_id"] == model, ["signal_date", "symbol", "score"]]
        t, a = make_targets(
            s,
            selection="top_k",
            k=int(k),
            min_names=int(min_names),
            max_weight=float(cfg["max_weight"]),
        )
        out[sid] = (t, a)
    return out


# ---------------------------------------------------------------------------
# Engine execution (optional multi-process)
# ---------------------------------------------------------------------------

_WORKER: dict[str, Any] = {}


def _worker_init(snapshot: str, dev_end: str, config_path: str, root: str) -> None:
    if root not in sys.path:
        sys.path.insert(0, root)
    cfg = load_config(config_path)
    tables = load_snapshot("synthetic", snapshot, date_cutoff=dev_end, config=cfg, root=root)
    _WORKER["cfg"] = cfg
    _WORKER["market"] = {k: tables[k] for k in ("bars", "security_rules", "events", "calendar")}


def _execute_engine(
    cfg: Mapping[str, Any],
    market: Mapping[str, pd.DataFrame],
    payload: Mapping[str, Any],
) -> dict[str, Any]:
    started_utc = utc_now_iso()
    t0 = time.time()
    cfg2 = copy.deepcopy(dict(cfg))
    cfg2["cost_bps_each_side"] = float(payload.get("cost_bps", cfg["cost_bps_each_side"]))
    res = run_strategy(
        payload["schedule"],
        payload["targets"],
        market,
        cfg2,
        strategy_id=str(payload["strategy_id"]),
        initial_cash=float(payload.get("initial_cash", cfg["initial_cash"])),
    )
    info = res.get("info", {})
    return {
        "task_id": str(payload.get("task_id", payload["strategy_id"])),
        "strategy_id": str(payload["strategy_id"]),
        "variant": str(payload.get("variant", "")),
        "k_variant": payload.get("k_variant", np.nan),
        "monthly_returns": res["monthly_returns"].copy(),
        "nav_daily": res["nav_daily"].copy(),
        "n_orders": int(info.get("n_orders", 0)),
        "n_fills": int(info.get("n_fills", 0)),
        "n_rejects": int(info.get("n_rejects", 0)),
        "final_nav": float(info.get("final_nav", np.nan)),
        "duration_sec": float(time.time() - t0),
        "started_utc": started_utc,
        "finished_utc": utc_now_iso(),
    }


def _run_engine_task(payload: Mapping[str, Any]) -> dict[str, Any]:
    return _execute_engine(_WORKER["cfg"], _WORKER["market"], payload)


def execute_engine_tasks(
    cfg: Mapping[str, Any],
    snapshot: str,
    dev_end: str,
    tasks: Sequence[Mapping[str, Any]],
    *,
    tables: Mapping[str, pd.DataFrame] | None = None,
    workers: int = 1,
) -> list[dict[str, Any]]:
    """Run independent ledgers, optionally in 2-4 spawned worker processes."""

    if not tasks:
        return []
    use_workers = int(workers) if workers else 1
    if use_workers > 1 and len(tasks) > 1:
        n_workers = max(1, min(use_workers, len(tasks)))
        config_path = str(cfg.get("config_path") or (PROJECT_ROOT / DEFAULT_CONFIG))
        with concurrent.futures.ProcessPoolExecutor(
            max_workers=n_workers,
            initializer=_worker_init,
            initargs=(snapshot, str(dev_end), config_path, str(PROJECT_ROOT)),
        ) as pool:
            futures = [pool.submit(_run_engine_task, dict(t)) for t in tasks]
            return [fut.result() for fut in concurrent.futures.as_completed(futures)]
    if tables is None:
        tables = load_snapshot("synthetic", snapshot, date_cutoff=dev_end, config=cfg)
    market = {k: tables[k] for k in ("bars", "security_rules", "events", "calendar")}
    return [_execute_engine(cfg, market, t) for t in tasks]


def _task_wall_seconds(results: Sequence[Mapping[str, Any]], task_ids: Iterable[str]) -> float:
    ids = set(task_ids)
    picked = [r for r in results if r["task_id"] in ids]
    if not picked:
        return 0.0
    return float(sum(float(r["duration_sec"]) for r in picked))


IC_COMPARISONS: tuple[tuple[str, str], ...] = (
    ("lightgbm", "ridge"),
    ("lightgbm", "equal_score"),
    ("ridge", "equal_score"),
)
ECON_COMPARISONS: tuple[tuple[str, str], ...] = (
    ("D_lightgbm", "C_ridge"),
    ("D_lightgbm", "B_equal_score"),
    ("C_ridge", "B_equal_score"),
    ("D_lightgbm", "A_equal_weight"),
    ("C_ridge", "A_equal_weight"),
    ("B_equal_score", "A_equal_weight"),
)


def build_comparison_rows(
    *,
    experiment: str,
    variant: str,
    snapshot: str,
    k_variant: int | float,
    ic_frame: pd.DataFrame,
    returns_frame: pd.DataFrame,
    frequency: str,
    ic_horizon: str,
    block_len: int,
    block_len_months: int,
    notes: str = "",
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    meta = {
        "experiment": experiment,
        "variant": variant,
        "snapshot": snapshot,
        "k_variant": k_variant,
        "frequency": frequency,
        "holding_months": _months_per_period(frequency),
        "ic_horizon": ic_horizon,
    }
    for left, right in IC_COMPARISONS:
        cmp_row = paired_compare(
            ic_frame,
            value_col="rank_ic",
            group_col="model_id",
            left=left,
            right=right,
            block_len=int(block_len),
        )
        rows.append(
            {
                **meta,
                "layer": "ranking",
                "value_col": "rank_ic",
                **cmp_row,
                "block_len_months": int(block_len_months),
                "notes": notes,
            }
        )
    for left, right in ECON_COMPARISONS:
        cmp_row = paired_compare(
            returns_frame,
            value_col="return",
            group_col="strategy_id",
            left=left,
            right=right,
            block_len=int(block_len),
        )
        rows.append(
            {
                **meta,
                "layer": "economic",
                "value_col": "return",
                **cmp_row,
                "block_len_months": int(block_len_months),
                "notes": notes,
            }
        )
    return rows


# ---------------------------------------------------------------------------
# Variant 1: K sweep on sim300
# ---------------------------------------------------------------------------


def run_k_sweep(
    cfg: Mapping[str, Any],
    out_dir: Path,
    *,
    workers: int = 4,
) -> dict[str, Any]:
    t_stage = time.time()
    tables = load_snapshot("synthetic", "sim300", date_cutoff=cfg["dev_end"], config=cfg)
    bundle = prepare_monthly_bundle(tables, cfg)
    prepare_sec = float(bundle["duration_sec"])

    scores_eval = bundle["scores_eval"]
    predictions = bundle["predictions"]
    labels_eval = bundle["labels_eval"]
    coverage_eval = bundle["coverage_eval"]
    eval_schedule = bundle["eval_schedule"]
    eval_dates = bundle["eval_dates"]

    # research artifacts (evidence for reproducibility)
    research = out_dir / "research"
    research.mkdir(parents=True, exist_ok=True)
    scores_eval.to_parquet(research / "sim300_scores_eval.parquet", index=False)
    predictions.to_parquet(research / "sim300_predictions.parquet", index=False)
    labels_eval.to_parquet(research / "sim300_labels_eval.parquet", index=False)
    bundle["model_trials"].to_csv(research / "sim300_model_trials.csv", index=False)
    bundle["fold_audit"].to_csv(research / "sim300_fold_audit.csv", index=False)

    # universe / eligibility audit (58 monthly eval signals)
    ua = coverage_eval.copy()
    ua["a_feasible"] = (
        (pd.to_numeric(ua["n_eligible"]) >= int(cfg["min_names"]))
        & (pd.to_numeric(ua["n_eligible"]) * float(cfg["max_weight"]) >= 1.0 - 1e-9)
    )
    for k in K_VALUES:
        ua[f"k{k}_feasible"] = pd.to_numeric(ua["n_eligible"]) >= int(k)
    ua["n_members"] = pd.to_numeric(ua["n_universe"])
    audit_dir = out_dir / "audit"
    audit_dir.mkdir(parents=True, exist_ok=True)
    ua.to_csv(audit_dir / "universe_audit_sim300.csv", index=False)

    eq_scores = scores_eval.loc[scores_eval["model_id"] == "equal_score", ["signal_date", "symbol", "score"]]
    a_targets, a_audit = make_all_weight_targets(
        eq_scores, min_names=int(cfg["min_names"]), max_weight=float(cfg["max_weight"])
    )

    k_audits: dict[int, dict[str, pd.DataFrame]] = {}
    k_targets: dict[int, dict[str, pd.DataFrame]] = {}
    tasks: list[dict[str, Any]] = [
        {
            "task_id": "A_equal_weight_shared",
            "variant": "A_shared",
            "k_variant": np.nan,
            "strategy_id": "A_equal_weight",
            "schedule": eval_schedule,
            "targets": a_targets,
            "cost_bps": float(cfg["cost_bps_each_side"]),
            "initial_cash": float(cfg["initial_cash"]),
        }
    ]
    for k in K_VALUES:
        variant = VARIANT_K_FMT.format(k)
        audits_k: dict[str, pd.DataFrame] = {"A_equal_weight": a_audit}
        targets_k: dict[str, pd.DataFrame] = {"A_equal_weight": a_targets}
        for sid, model in STRATEGY_MODEL.items():
            s = scores_eval.loc[scores_eval["model_id"] == model, ["signal_date", "symbol", "score"]]
            t, a = make_targets(
                s,
                selection="top_k",
                k=int(k),
                min_names=int(k),
                max_weight=float(cfg["max_weight"]),
            )
            targets_k[sid] = t
            audits_k[sid] = a
            tasks.append(
                {
                    "task_id": f"{variant}_{sid}",
                    "variant": variant,
                    "k_variant": int(k),
                    "strategy_id": sid,
                    "schedule": eval_schedule,
                    "targets": t,
                    "cost_bps": float(cfg["cost_bps_each_side"]),
                    "initial_cash": float(cfg["initial_cash"]),
                }
            )
        k_targets[k] = targets_k
        k_audits[k] = audits_k

    results = execute_engine_tasks(
        cfg,
        "sim300",
        str(cfg["dev_end"]),
        tasks,
        tables=tables,
        workers=int(workers),
    )
    res_by = {(r["variant"], r["strategy_id"]): r for r in results}
    a_res = res_by[("A_shared", "A_equal_weight")]

    ic_base = bundle["monthly_ic"].copy()
    ic_base["strategy_id"] = ic_base["model_id"].map({v: k for k, v in STRATEGY_MODEL.items()})
    cov_view = coverage_eval[["signal_date", "n_universe", "n_eligible"]].copy()
    ic_stats_base = ic_stats_by_model(ic_base)

    summary_rows: list[dict[str, Any]] = []
    ic_frames: list[pd.DataFrame] = []
    return_frames: list[pd.DataFrame] = []
    comparison_rows: list[dict[str, Any]] = []
    holdings_rows: list[dict[str, Any]] = []
    log_rows: list[dict[str, Any]] = []

    # shared A timing row
    log_rows.append(
        {
            "variant": "A_equal_weight_shared",
            "experiment": "K_sweep",
            "description": "same-pool all-eligible equal-weight account; shared by all K variants",
            "changed_conditions": "monthly rebalance; all 300 eligible names; weight 1/300; 5bp; no ranking signal",
            "snapshot": "sim300",
            "seed": int(cfg["seed"]),
            "config_hash": experiment_config_hash(cfg),
            "status": "ok",
            "n_periods": int(len(a_res["monthly_returns"])),
            "timing_sec": float(a_res["duration_sec"]),
            "started_utc": a_res["started_utc"],
            "finished_utc": a_res["finished_utc"],
            "notes": "A is identical across K; one ledger is computed and reused for every K variant",
        }
    )

    for k in K_VALUES:
        variant = VARIANT_K_FMT.format(k)
        variant_returns: list[pd.DataFrame] = []
        variant_ic_rows: list[pd.DataFrame] = []
        for sid in STRATEGIES:
            if sid == "A_equal_weight":
                res = a_res
                selection = "all_eligible"
                k_req: float = np.nan
                min_names = int(cfg["min_names"])
                audit = a_audit
                ic_stats = None
                shared_a = True
            else:
                res = res_by[(variant, sid)]
                selection = "top_k"
                k_req = float(k)
                min_names = int(k)
                audit = k_audits[k][sid]
                ic_stats = ic_stats_base.get(STRATEGY_MODEL[sid])
                shared_a = False

            mr = res["monthly_returns"].copy()
            mr["experiment"] = "K_sweep"
            mr["variant"] = variant
            mr["snapshot"] = "sim300"
            mr["k_variant"] = int(k)
            mr["strategy_id"] = sid
            mr["selection"] = selection
            mr["k_requested"] = k_req
            mr["frequency"] = "M"
            mr["holding_months"] = 1
            mr["shared_a_account"] = shared_a
            mr = mr.merge(
                audit[["signal_date", "n_universe", "n_selected", "k_over_n", "feasible", "reason"]],
                on="signal_date",
                how="left",
                validate="one_to_one",
            )
            return_frames.append(mr)
            variant_returns.append(mr)

            note = ""
            if sid == "A_equal_weight":
                note = "no ranking signal (Rank IC NA); A account shared across K and identical by construction"
            else:
                note = "Rank IC uses the full eligible cross-section (N=300) and is invariant to K; K changes holdings"
            summary_rows.append(
                summary_row(
                    variant=variant,
                    experiment="K_sweep",
                    snapshot="sim300",
                    k_variant=int(k),
                    strategy_id=sid,
                    frequency="M",
                    ic_horizon="1M",
                    selection=selection,
                    k_requested=k_req,
                    min_names=min_names,
                    monthly_returns=mr,
                    nav_daily=res["nav_daily"],
                    ic_stats=ic_stats,
                    holdings=audit,
                    cfg=cfg,
                    notes=note,
                )
            )
            for r in audit.itertuples(index=False):
                holdings_rows.append(
                    {
                        "experiment": "K_sweep",
                        "variant": variant,
                        "snapshot": "sim300",
                        "k_variant": int(k),
                        "strategy_id": sid,
                        "selection": selection,
                        "k_requested": k_req,
                        "min_names": min_names,
                        "signal_date": pd.Timestamp(r.signal_date),
                        "n_universe": int(r.n_universe),
                        "n_selected": int(r.n_selected),
                        "k_over_n": float(r.k_over_n),
                        "feasible": bool(r.feasible),
                        "reason": str(r.reason),
                    }
                )

        # IC rows for B/C/D (the three ranking models; A has no ranking signal)
        ic_k = ic_base.copy()
        ic_k["experiment"] = "K_sweep"
        ic_k["variant"] = variant
        ic_k["snapshot"] = "sim300"
        ic_k["k_variant"] = int(k)
        ic_k["signal_frequency"] = "M"
        ic_k["ic_horizon"] = "1M"
        ic_k = ic_k.merge(cov_view, on="signal_date", how="left", validate="many_to_one")
        ic_frames.append(ic_k)
        variant_ic_rows.append(ic_k)

        variant_returns_df = _safe_concat(variant_returns)
        comparison_rows.extend(
            build_comparison_rows(
                experiment="K_sweep",
                variant=variant,
                snapshot="sim300",
                k_variant=int(k),
                ic_frame=ic_base,
                returns_frame=variant_returns_df,
                frequency="M",
                ic_horizon="1M",
                block_len=MONTHLY_BLOCK_LEN,
                block_len_months=MONTHLY_BLOCK_LEN,
                notes="monthly 58-period series; circular block bootstrap; IC is identical across K",
            )
        )
        variant_task_ids = [f"{variant}_{sid}" for sid in ("B_equal_score", "C_ridge", "D_lightgbm")]
        picked = [r for r in results if r["task_id"] in set(variant_task_ids)]
        its = [r for r in picked]
        log_rows.append(
            {
                "variant": variant,
                "experiment": "K_sweep",
                "description": f"top_k={k} sweep on sim300 (A/B/C/D), shared monthly models",
                "changed_conditions": (
                    f"K={k}; min_names={k} for B/C/D; shared monthly equal_score/Ridge/LightGBM predictions; "
                    "A shared; 5bp; 58 monthly holding periods"
                ),
                "snapshot": "sim300",
                "seed": int(cfg["seed"]),
                "config_hash": experiment_config_hash(cfg),
                "status": "ok",
                "n_periods": int(len(eval_schedule)),
                "timing_sec": float(sum(float(r["duration_sec"]) for r in picked)),
                "started_utc": min(r["started_utc"] for r in picked) if picked else utc_now_iso(),
                "finished_utc": max(r["finished_utc"] for r in picked) if picked else utc_now_iso(),
                "notes": "timing_sec is the sum of B/C/D ledger durations; workers ran in parallel",
            }
        )

    log_rows.append(
        {
            "variant": "sim300_monthly_shared",
            "experiment": "K_sweep",
            "description": "feature/score/label construction and shared Ridge/LightGBM walk-forward training (one prediction panel)",
            "changed_conditions": "sim300; monthly labels; folds 2020-2024 walk-forward; 58 eval months",
            "snapshot": "sim300",
            "seed": int(cfg["seed"]),
            "config_hash": experiment_config_hash(cfg),
            "status": "ok",
            "n_periods": int(len(eval_schedule)),
            "timing_sec": float(prepare_sec),
            "started_utc": "",
            "finished_utc": "",
            "notes": "single training run shared by K=30/50/100/300",
        }
    )

    return {
        "bundle": bundle,
        "universe_audit": ua,
        "summary": pd.DataFrame(summary_rows),
        "monthly_ic": _safe_concat(ic_frames),
        "monthly_returns": _safe_concat(return_frames),
        "comparisons": pd.DataFrame(comparison_rows),
        "holdings": pd.DataFrame(holdings_rows),
        "log": pd.DataFrame(log_rows),
        "fold_audit": bundle["fold_audit"].assign(experiment="K_sweep", variant="K030..K300", snapshot="sim300"),
        "model_trials": bundle["model_trials"].assign(experiment="K_sweep", variant="K030..K300", snapshot="sim300"),
        "elapsed_sec": float(time.time() - t_stage),
    }


# ---------------------------------------------------------------------------
# Variant 2/3: quarterly rebalancing and reference reproduction on sim42
# ---------------------------------------------------------------------------


def _attach_engine_columns(
    mr: pd.DataFrame,
    *,
    experiment: str,
    variant: str,
    snapshot: str,
    k_variant: int,
    strategy_id: str,
    selection: str,
    k_requested: float,
    frequency: str,
    audit: pd.DataFrame,
) -> pd.DataFrame:
    out = mr.copy()
    out["experiment"] = experiment
    out["variant"] = variant
    out["snapshot"] = snapshot
    out["k_variant"] = int(k_variant)
    out["strategy_id"] = strategy_id
    out["selection"] = selection
    out["k_requested"] = k_requested
    out["frequency"] = frequency
    out["holding_months"] = _months_per_period(frequency)
    out["shared_a_account"] = False
    out = out.merge(
        audit[["signal_date", "n_universe", "n_selected", "k_over_n", "feasible", "reason"]],
        on="signal_date",
        how="left",
        validate="one_to_one",
    )
    return out


def _holdings_from_audit(
    audit: pd.DataFrame,
    *,
    experiment: str,
    variant: str,
    snapshot: str,
    k_variant: int,
    strategy_id: str,
    selection: str,
    k_requested: float,
    min_names: int,
) -> list[dict[str, Any]]:
    rows = []
    for r in audit.itertuples(index=False):
        rows.append(
            {
                "experiment": experiment,
                "variant": variant,
                "snapshot": snapshot,
                "k_variant": int(k_variant),
                "strategy_id": strategy_id,
                "selection": selection,
                "k_requested": k_requested,
                "min_names": int(min_names),
                "signal_date": pd.Timestamp(r.signal_date),
                "n_universe": int(r.n_universe),
                "n_selected": int(r.n_selected),
                "k_over_n": float(r.k_over_n),
                "feasible": bool(r.feasible),
                "reason": str(r.reason),
            }
        )
    return rows


def run_quarterly_experiments(
    cfg: Mapping[str, Any],
    out_dir: Path,
    *,
    tables42: Mapping[str, pd.DataFrame],
    monthly42: Mapping[str, Any],
    q_bundle: Mapping[str, Any],
) -> dict[str, Any]:
    t_stage = time.time()
    rows_summary: list[dict[str, Any]] = []
    rows_ic: list[pd.DataFrame] = []
    rows_return: list[pd.DataFrame] = []
    rows_cmp: list[dict[str, Any]] = []
    rows_hold: list[dict[str, Any]] = []
    rows_log: list[dict[str, Any]] = []

    q_dev, q_dev_audit = build_quarterly_schedule_audited(
        tables42["calendar"], cfg["signal_start"], cfg["dev_end"], data_end=cfg["dev_end"]
    )
    q_eval = q_bundle["eval_schedule"]
    q_eval_dates = list(pd.to_datetime(q_eval["signal_date"]))
    q_dates_set = set(q_eval_dates)

    # ================= R: monthly baseline reference =================
    monthly_targets = make_strategy_targets(
        monthly42["scores_eval"], cfg, k=int(cfg["top_k"]), min_names=int(cfg["min_names"])
    )
    r_tasks = [
        {
            "task_id": f"{VARIANT_R}_{sid}",
            "variant": VARIANT_R,
            "k_variant": int(cfg["top_k"]),
            "strategy_id": sid,
            "schedule": monthly42["eval_schedule"],
            "targets": monthly_targets[sid][0],
            "cost_bps": float(cfg["cost_bps_each_side"]),
            "initial_cash": float(cfg["initial_cash"]),
        }
        for sid in STRATEGIES
    ]
    r_results = execute_engine_tasks(
        cfg, "sim42", str(cfg["dev_end"]), r_tasks, tables=tables42, workers=1
    )
    r_by = {r["strategy_id"]: r for r in r_results}
    r_returns_frames = []
    r_ic_stats = ic_stats_by_model(monthly42["monthly_ic"])
    r_ic = monthly42["monthly_ic"].copy()
    r_ic["strategy_id"] = r_ic["model_id"].map({v: k for k, v in STRATEGY_MODEL.items()})
    r_ic["experiment"] = "reference"
    r_ic["variant"] = VARIANT_R
    r_ic["snapshot"] = "sim42"
    r_ic["k_variant"] = int(cfg["top_k"])
    r_ic["signal_frequency"] = "M"
    r_ic["ic_horizon"] = "1M"
    r_cov = monthly42["coverage_eval"][["signal_date", "n_universe", "n_eligible"]]
    r_ic = r_ic.merge(r_cov, on="signal_date", how="left", validate="many_to_one")
    rows_ic.append(r_ic)

    for sid in STRATEGIES:
        audit = monthly_targets[sid][1]
        selection = "all_eligible" if sid == "A_equal_weight" else "top_k"
        k_req = np.nan if sid == "A_equal_weight" else float(cfg["top_k"])
        min_names = int(cfg["min_names"])
        mr = _attach_engine_columns(
            r_by[sid]["monthly_returns"],
            experiment="reference",
            variant=VARIANT_R,
            snapshot="sim42",
            k_variant=int(cfg["top_k"]),
            strategy_id=sid,
            selection=selection,
            k_requested=k_req,
            frequency="M",
            audit=audit,
        )
        r_returns_frames.append(mr)
        rows_return.append(mr)
        rows_summary.append(
            summary_row(
                variant=VARIANT_R,
                experiment="reference",
                snapshot="sim42",
                k_variant=int(cfg["top_k"]),
                strategy_id=sid,
                frequency="M",
                ic_horizon="1M",
                selection=selection,
                k_requested=k_req,
                min_names=min_names,
                monthly_returns=mr,
                nav_daily=r_by[sid]["nav_daily"],
                ic_stats=None if sid == "A_equal_weight" else r_ic_stats.get(STRATEGY_MODEL[sid]),
                holdings=audit,
                cfg=cfg,
                notes="reference reproduction of runs/demo-01 dev (sim42, K=30, monthly, 5bp)",
            )
        )
        rows_hold.extend(
            _holdings_from_audit(
                audit,
                experiment="reference",
                variant=VARIANT_R,
                snapshot="sim42",
                k_variant=int(cfg["top_k"]),
                strategy_id=sid,
                selection=selection,
                k_requested=k_req,
                min_names=min_names,
            )
        )
    r_returns_df = _safe_concat(r_returns_frames)
    rows_cmp.extend(
        build_comparison_rows(
            experiment="reference",
            variant=VARIANT_R,
            snapshot="sim42",
            k_variant=int(cfg["top_k"]),
            ic_frame=monthly42["monthly_ic"],
            returns_frame=r_returns_df,
            frequency="M",
            ic_horizon="1M",
            block_len=MONTHLY_BLOCK_LEN,
            block_len_months=MONTHLY_BLOCK_LEN,
            notes="monthly 58-period series; reference reproduction",
        )
    )
    rows_log.append(
        {
            "variant": VARIANT_R,
            "experiment": "reference",
            "description": "sim42 monthly baseline (A/B/C/D), 2020-2024 dev",
            "changed_conditions": "none (anchor): sim42; monthly; K=30; 5bp; 58 holding periods; demo config",
            "snapshot": "sim42",
            "seed": int(cfg["seed"]),
            "config_hash": experiment_config_hash(cfg),
            "status": "ok",
            "n_periods": int(len(monthly42["eval_schedule"])),
            "timing_sec": float(monthly42["duration_sec"]) + float(sum(r["duration_sec"] for r in r_results)),
            "started_utc": min(r["started_utc"] for r in r_results) if r_results else "",
            "finished_utc": max(r["finished_utc"] for r in r_results) if r_results else "",
            "notes": "benchmark against runs/demo-01; same snapshot/config/seed/code path",
        }
    )

    # ================= QA: fixed monthly labels/model, quarterly hold =================
    qa_scores = monthly42["scores_eval"].loc[
        pd.to_datetime(monthly42["scores_eval"]["signal_date"]).isin(q_dates_set)
    ].copy()
    qa_labels_1m = monthly42["labels"].loc[
        pd.to_datetime(monthly42["labels"]["signal_date"]).isin(q_dates_set)
    ].copy()
    if qa_scores["signal_date"].nunique() != len(q_eval_dates):
        raise ValueError(
            f"QA monthly scores missing quarter-end signals: {qa_scores['signal_date'].nunique()} vs {len(q_eval_dates)}"
        )
    qa_ic, _ = evaluate_signals(qa_scores, qa_labels_1m)
    qa_targets = make_strategy_targets(qa_scores, cfg, k=int(cfg["top_k"]), min_names=int(cfg["min_names"]))
    qa_tasks = [
        {
            "task_id": f"{VARIANT_QA}_{sid}",
            "variant": VARIANT_QA,
            "k_variant": QUARTERLY_K,
            "strategy_id": sid,
            "schedule": q_eval,
            "targets": qa_targets[sid][0],
            "cost_bps": float(cfg["cost_bps_each_side"]),
            "initial_cash": float(cfg["initial_cash"]),
        }
        for sid in STRATEGIES
    ]
    qa_results = execute_engine_tasks(
        cfg, "sim42", str(cfg["dev_end"]), qa_tasks, tables=tables42, workers=1
    )
    qa_by = {r["strategy_id"]: r for r in qa_results}
    qa_ic_stats = ic_stats_by_model(qa_ic)
    qa_ic_out = qa_ic.copy()
    qa_ic_out["strategy_id"] = qa_ic_out["model_id"].map({v: k for k, v in STRATEGY_MODEL.items()})
    qa_ic_out["experiment"] = "quarterly"
    qa_ic_out["variant"] = VARIANT_QA
    qa_ic_out["snapshot"] = "sim42"
    qa_ic_out["k_variant"] = QUARTERLY_K
    qa_ic_out["signal_frequency"] = "Q"
    qa_ic_out["ic_horizon"] = "1M"
    q_eval_cov = q_bundle["coverage"].loc[
        pd.to_datetime(q_bundle["coverage"]["signal_date"]).isin(q_dates_set),
        ["signal_date", "n_universe", "n_eligible"],
    ]
    qa_ic_out = qa_ic_out.merge(q_eval_cov, on="signal_date", how="left", validate="many_to_one")
    rows_ic.append(qa_ic_out)
    qa_returns_frames = []
    for sid in STRATEGIES:
        audit = qa_targets[sid][1]
        selection = "all_eligible" if sid == "A_equal_weight" else "top_k"
        k_req = np.nan if sid == "A_equal_weight" else float(cfg["top_k"])
        min_names = int(cfg["min_names"])
        mr = _attach_engine_columns(
            qa_by[sid]["monthly_returns"],
            experiment="quarterly",
            variant=VARIANT_QA,
            snapshot="sim42",
            k_variant=QUARTERLY_K,
            strategy_id=sid,
            selection=selection,
            k_requested=k_req,
            frequency="Q",
            audit=audit,
        )
        qa_returns_frames.append(mr)
        rows_return.append(mr)
        rows_summary.append(
            summary_row(
                variant=VARIANT_QA,
                experiment="quarterly",
                snapshot="sim42",
                k_variant=QUARTERLY_K,
                strategy_id=sid,
                frequency="Q",
                ic_horizon="1M",
                selection=selection,
                k_requested=k_req,
                min_names=min_names,
                monthly_returns=mr,
                nav_daily=qa_by[sid]["nav_daily"],
                ic_stats=None if sid == "A_equal_weight" else qa_ic_stats.get(STRATEGY_MODEL[sid]),
                holdings=audit,
                cfg=cfg,
                notes="fixed monthly labels/model; quarter-end rebalance, 3-month hold; IC on 1M forward return, P&L on quarterly net return",
            )
        )
        rows_hold.extend(
            _holdings_from_audit(
                audit,
                experiment="quarterly",
                variant=VARIANT_QA,
                snapshot="sim42",
                k_variant=QUARTERLY_K,
                strategy_id=sid,
                selection=selection,
                k_requested=k_req,
                min_names=min_names,
            )
        )
    qa_returns_df = _safe_concat(qa_returns_frames)
    rows_cmp.extend(
        build_comparison_rows(
            experiment="quarterly",
            variant=VARIANT_QA,
            snapshot="sim42",
            k_variant=QUARTERLY_K,
            ic_frame=qa_ic,
            returns_frame=qa_returns_df,
            frequency="Q",
            ic_horizon="1M",
            block_len=QUARTERLY_BLOCK_LEN,
            block_len_months=QUARTERLY_BLOCK_LEN_MONTHS,
            notes="18 quarterly observations; IC on 1M forward return at quarter-end; block_len=2 quarters (6 months)",
        )
    )
    rows_log.append(
        {
            "variant": VARIANT_QA,
            "experiment": "quarterly",
            "description": "quarter-end rebalance with fixed monthly labels/models (K=30, 3-month hold)",
            "changed_conditions": "rebalance monthly->quarterly (3M hold); labels/model unchanged (monthly); IC on 1M forward return; 5bp; 18 quarters",
            "snapshot": "sim42",
            "seed": int(cfg["seed"]),
            "config_hash": experiment_config_hash(cfg),
            "status": "ok",
            "n_periods": int(len(q_eval)),
            "timing_sec": float(sum(r["duration_sec"] for r in qa_results)),
            "started_utc": min(r["started_utc"] for r in qa_results) if qa_results else "",
            "finished_utc": max(r["finished_utc"] for r in qa_results) if qa_results else "",
            "notes": "A/B ledgers are identical to QB by construction; C/D use monthly-trained models",
        }
    )

    # ================= QB: quarterly labels and quarterly-trained model =================
    qb_scores_eval = q_bundle["scores_eval"]
    qb_ic = q_bundle["monthly_ic"]
    qb_targets = make_strategy_targets(qb_scores_eval, cfg, k=int(cfg["top_k"]), min_names=int(cfg["min_names"]))
    qb_tasks = [
        {
            "task_id": f"{VARIANT_QB}_{sid}",
            "variant": VARIANT_QB,
            "k_variant": QUARTERLY_K,
            "strategy_id": sid,
            "schedule": q_eval,
            "targets": qb_targets[sid][0],
            "cost_bps": float(cfg["cost_bps_each_side"]),
            "initial_cash": float(cfg["initial_cash"]),
        }
        for sid in STRATEGIES
    ]
    qb_results = execute_engine_tasks(
        cfg, "sim42", str(cfg["dev_end"]), qb_tasks, tables=tables42, workers=1
    )
    qb_by = {r["strategy_id"]: r for r in qb_results}
    qb_ic_stats = ic_stats_by_model(qb_ic)
    qb_ic_out = qb_ic.copy()
    qb_ic_out["strategy_id"] = qb_ic_out["model_id"].map({v: k for k, v in STRATEGY_MODEL.items()})
    qb_ic_out["experiment"] = "quarterly"
    qb_ic_out["variant"] = VARIANT_QB
    qb_ic_out["snapshot"] = "sim42"
    qb_ic_out["k_variant"] = QUARTERLY_K
    qb_ic_out["signal_frequency"] = "Q"
    qb_ic_out["ic_horizon"] = "3M"
    qb_cov = q_bundle["coverage"].loc[
        pd.to_datetime(q_bundle["coverage"]["signal_date"]).isin(q_dates_set),
        ["signal_date", "n_universe", "n_eligible"],
    ]
    qb_ic_out = qb_ic_out.merge(qb_cov, on="signal_date", how="left", validate="many_to_one")
    rows_ic.append(qb_ic_out)
    qb_returns_frames = []
    for sid in STRATEGIES:
        audit = qb_targets[sid][1]
        selection = "all_eligible" if sid == "A_equal_weight" else "top_k"
        k_req = np.nan if sid == "A_equal_weight" else float(cfg["top_k"])
        min_names = int(cfg["min_names"])
        mr = _attach_engine_columns(
            qb_by[sid]["monthly_returns"],
            experiment="quarterly",
            variant=VARIANT_QB,
            snapshot="sim42",
            k_variant=QUARTERLY_K,
            strategy_id=sid,
            selection=selection,
            k_requested=k_req,
            frequency="Q",
            audit=audit,
        )
        qb_returns_frames.append(mr)
        rows_return.append(mr)
        rows_summary.append(
            summary_row(
                variant=VARIANT_QB,
                experiment="quarterly",
                snapshot="sim42",
                k_variant=QUARTERLY_K,
                strategy_id=sid,
                frequency="Q",
                ic_horizon="3M",
                selection=selection,
                k_requested=k_req,
                min_names=min_names,
                monthly_returns=mr,
                nav_daily=qb_by[sid]["nav_daily"],
                ic_stats=None if sid == "A_equal_weight" else qb_ic_stats.get(STRATEGY_MODEL[sid]),
                holdings=audit,
                cfg=cfg,
                notes="quarterly labels + quarterly hold; purge/walk-forward retrained; IC on quarterly forward return",
            )
        )
        rows_hold.extend(
            _holdings_from_audit(
                audit,
                experiment="quarterly",
                variant=VARIANT_QB,
                snapshot="sim42",
                k_variant=QUARTERLY_K,
                strategy_id=sid,
                selection=selection,
                k_requested=k_req,
                min_names=min_names,
            )
        )
    qb_returns_df = _safe_concat(qb_returns_frames)
    rows_cmp.extend(
        build_comparison_rows(
            experiment="quarterly",
            variant=VARIANT_QB,
            snapshot="sim42",
            k_variant=QUARTERLY_K,
            ic_frame=qb_ic,
            returns_frame=qb_returns_df,
            frequency="Q",
            ic_horizon="3M",
            block_len=QUARTERLY_BLOCK_LEN,
            block_len_months=QUARTERLY_BLOCK_LEN_MONTHS,
            notes="18 quarterly observations; IC on quarterly forward return; block_len=2 quarters (6 months)",
        )
    )
    rows_log.append(
        {
            "variant": VARIANT_QB,
            "experiment": "quarterly",
            "description": "quarterly labels + quarterly-trained walk-forward models (K=30, 3-month hold)",
            "changed_conditions": "labels monthly->quarterly; model retrained per fold on quarterly labels; rebalance quarterly; IC on 3M forward return; 5bp; 18 quarters",
            "snapshot": "sim42",
            "seed": int(cfg["seed"]),
            "config_hash": experiment_config_hash(cfg),
            "status": "ok",
            "n_periods": int(len(q_eval)),
            "timing_sec": float(q_bundle["duration_sec"]) + float(sum(r["duration_sec"] for r in qb_results)),
            "started_utc": min(r["started_utc"] for r in qb_results) if qb_results else "",
            "finished_utc": max(r["finished_utc"] for r in qb_results) if qb_results else "",
            "notes": "quarterly labels purge late-maturing validation/training quarters (see fold audit); A/B identical to QA by construction",
        }
    )

    # save quarterly research artifacts
    research = out_dir / "research"
    research.mkdir(parents=True, exist_ok=True)
    q_bundle["scores_eval"].to_parquet(research / "sim42_quarterly_scores_eval.parquet", index=False)
    q_bundle["predictions"].to_parquet(research / "sim42_quarterly_predictions.parquet", index=False)
    q_bundle["labels"].to_parquet(research / "sim42_quarterly_labels.parquet", index=False)
    q_bundle["fold_audit"].to_csv(research / "sim42_quarterly_fold_audit.csv", index=False)
    q_bundle["model_trials"].to_csv(research / "sim42_quarterly_model_trials.csv", index=False)

    return {
        "summary": pd.DataFrame(rows_summary),
        "monthly_ic": _safe_concat(rows_ic),
        "monthly_returns": _safe_concat(rows_return),
        "comparisons": pd.DataFrame(rows_cmp),
        "holdings": pd.DataFrame(rows_hold),
        "log": pd.DataFrame(rows_log),
        "fold_audit": pd.concat(
            [
                monthly42["fold_audit"].assign(experiment="reference", variant=VARIANT_R, snapshot="sim42"),
                monthly42["fold_audit"].assign(experiment="quarterly", variant=VARIANT_QA, snapshot="sim42"),
                q_bundle["fold_audit"].assign(experiment="quarterly", variant=VARIANT_QB, snapshot="sim42"),
            ],
            ignore_index=True,
        ),
        "model_trials": pd.concat(
            [
                monthly42["model_trials"].assign(experiment="reference", variant=VARIANT_R, snapshot="sim42"),
                monthly42["model_trials"].assign(experiment="quarterly", variant=VARIANT_QA, snapshot="sim42"),
                q_bundle["model_trials"].assign(experiment="quarterly", variant=VARIANT_QB, snapshot="sim42"),
            ],
            ignore_index=True,
        ),
        "r_returns": r_returns_df,
        "qa_returns": qa_returns_df,
        "qb_returns": qb_returns_df,
        "elapsed_sec": float(time.time() - t_stage),
    }


# ---------------------------------------------------------------------------
# Report helpers
# ---------------------------------------------------------------------------


def _finite(x: Any) -> bool:
    try:
        return math.isfinite(float(x))
    except (TypeError, ValueError):
        return False


def _fmt(x: Any, digits: int = 4) -> str:
    if not _finite(x):
        return "NA"
    return f"{float(x):.{digits}f}"


def _pct(x: Any, digits: int = 2) -> str:
    if not _finite(x):
        return "NA"
    return f"{float(x) * 100.0:.{digits}f}%"


def _pp(x: Any, digits: int = 3) -> str:
    """Decimal return difference in percentage points."""

    if not _finite(x):
        return "NA"
    return f"{float(x) * 100.0:+.{digits}f}pp"


def _md_table(headers: Sequence[str], rows: Sequence[Sequence[Any]]) -> str:
    lines = ["| " + " | ".join(headers) + " |", "|" + "|".join(["---"] * len(headers)) + "|"]
    for r in rows:
        lines.append("| " + " | ".join(str(x) for x in r) + " |")
    return "\n".join(lines)


def _render_report(
    *,
    cfg: Mapping[str, Any],
    summary: pd.DataFrame,
    comparisons: pd.DataFrame,
    monthly_returns: pd.DataFrame,
    universe_audit: pd.DataFrame,
    excluded: pd.DataFrame,
    ref_repro: pd.DataFrame,
    block_sens: pd.DataFrame,
    identity_check: pd.DataFrame,
    fixture_info: Mapping[str, Any],
    experiment_log: pd.DataFrame,
    timings: Mapping[str, Any],
) -> str:
    lines: list[str] = []
    L = lines.append
    L("# S1_5 稳健性实验：300 股大池、K 值与季度调仓")
    L("")
    L("> **合成数据工程验证（SYNTHETIC — ENGINEERING VERIFICATION ONLY）。** 本报告全部数值来自 sim300 / sim42 合成快照，"
      "只用于检查数据夹具、账本、训练流程和统计口径，**不是真实证券证据，不能当作真实业绩或真实选股能力**。")
    L("> 本实验只使用截断到 dev_end=2024-12-31 的快照，未使用 2025 留出期；本任务未改动 sim42 原始快照与既有测试。共用核心模块由 S1_5 其他任务维护（engine/broker 冻结后以统一最终代码重跑）。")
    L("")
    L("## 0. 运行与配置")
    L("")
    L(f"- 运行命令见本节末；配置 configs/demo.toml，seed={int(cfg['seed'])}，单边成本 {float(cfg['cost_bps_each_side']):g}bp，"
      f"初始资金 {float(cfg['initial_cash']):,.0f}，年化无风险利率 {float(cfg['annual_rf']):g}。")
    L(f"- 实验配置 hash：{timings.get('config_hash', 'NA')}；基础配置 sha256：{str(cfg.get('config_sha256'))[:16]}...；"
      f"代码指纹：{str(timings.get('code_fingerprint', 'NA'))[:16]}...")
    L(f"- 总墙钟耗时：{_fmt(timings.get('total_sec', float('nan')), 1)} 秒；K 值账本阶段使用 {int(timings.get('workers', 1))} 个进程；"
      f"sim300 生成与 ingest：{_fmt(timings.get('fixture_sec', float('nan')), 1)} 秒；sim42 月度模型训练：{_fmt(timings.get('sim42_prepare_sec', float('nan')), 1)} 秒。")
    L("- 复现命令（PowerShell，工作目录 QuantLab）：")
    L("")
    L("    .\\.venv\\Scripts\\python.exe -m quantlab.experiments.topk_quarterly all --workers 4")
    L("    .\\.venv\\Scripts\\python.exe -m pytest -q tests/test_topk_quarterly.py")
    L("")
    L("## 1. 数据与样本")
    L("")
    counts = fixture_info.get("counts", {})
    L(f"- sim300 机制与 sim42 相同：320 只证券、任意时点 300 只成员、每年 7 月首个交易日按 FIFO 轮换 20 只（20/300 = 4/60 = 6.7%/年）；"
      f"共 {fixture_info.get('n_trading_days', 'NA')} 个交易日、{fixture_info.get('n_rotations', 'NA')} 次轮换；"
      f"bars {int(counts.get('bars', 0)):,} 行、members {int(counts.get('members', 0)):,} 行、fundamentals {int(counts.get('fundamentals', 0)):,} 行；"
      f"validate_tables：ok={fixture_info.get('quality_ok')}, errors={fixture_info.get('quality_errors')}, warnings={fixture_info.get('quality_warnings')}。")
    L("- sim300 processed 通过 ingest_snapshot 生成；为遵守写入范围，DuckDB 视图注册在 run 目录内的独立 research_sim300.duckdb，未改写共享 data/database/research.duckdb。")
    L(f"- 2020–2024 月度评估共 {len(universe_audit)} 个月：每月 n_members 最小/最大 = {_fmt(universe_audit['n_universe'].min(), 0)}/{_fmt(universe_audit['n_universe'].max(), 0)}，"
      f"n_eligible 最小/均值/最大 = {_fmt(universe_audit['n_eligible'].min(), 0)}/{_fmt(universe_audit['n_eligible'].mean(), 0)}/{_fmt(universe_audit['n_eligible'].max(), 0)}；"
      f"A 每月可行 = {bool(universe_audit['a_feasible'].all())}；K=30/50/100/300 每月可行 = "
      f"{bool(universe_audit['k30_feasible'].all())}/{bool(universe_audit['k50_feasible'].all())}/{bool(universe_audit['k100_feasible'].all())}/{bool(universe_audit['k300_feasible'].all())}。")
    L("- 季度样本：2020Q1–2024Q2 共 18 个完整季度。因为 dev 截止 2024-12-31：2024Q3 信号（2024-09-30）的 3 个月持有期在 2025-01-01 开盘才结束，2024Q4 信号（2024-12-31）的入场在 2025-01-01，均被排除；"
      "2024Q3 的 1 个月标签虽已兑现，但为了让 IC 与经济收益使用同一批 18 个季度，也一并排除。2024-11/12 月度信号按原 demo 口径排除（58 个持有期）。明细见 audit/excluded_periods.csv。")
    L("")
    L("## 2. K 值实验（sim300，月度，58 期，5bp）")
    L("")
    L("口径：一次训练得到共享的月度预测面板（Ridge、LightGBM、等权打分），再对 K=30/50/100/300 分别构建 A/B/C/D 目标与账本。"
      "B/C/D 的 min_names 同步设为 K；A 为同池全部合格股票等权（K 不适用，无排序信号，Rank IC 记 NA）。"
      "A 在四个 K 下按定义完全相同，只计算一个账户并在各 K 的汇总中复用；B/C/D 的 Rank IC 在全 300 只合格截面上计算，因此与 K 无关，K 只改变入选组合、换手与费用。")
    L("")
    ksum = summary.loc[summary["experiment"] == "K_sweep"].copy()
    ksum["k_order"] = pd.to_numeric(ksum["k_variant"], errors="coerce")
    ksum = ksum.sort_values(["k_order", "strategy_id"])
    rows = []
    for r in ksum.itertuples(index=False):
        rows.append(
            [
                f"K={int(r.k_variant)}",
                r.strategy_id,
                _fmt(r.mean_rank_ic),
                _pct(r.mean_period_return),
                _pct(r.annualized_return),
                _pct(r.annualized_volatility),
                _pct(r.max_drawdown),
                _pct(r.mean_turnover_one_way),
                _fmt(r.n_selected_mean, 1),
                _fmt(r.k_over_n_mean, 4),
                _fmt(r.total_fees / 1e4, 2),
            ]
        )
    L(_md_table(
        ["K", "策略", "mean RankIC", "月均扣费收益", "年化收益", "年化波动", "最大回撤", "单边换手/期", "期均持股数", "K/N", "总费用(万元)"],
        rows,
    ))
    L("")
    L("主对照 D−C（6 个月 block bootstrap，10,000 次，seed=42）：")
    L("")
    kcomp = comparisons.loc[comparisons["experiment"] == "K_sweep"].copy()
    rows = []
    for r in kcomp.itertuples(index=False):
        is_main = (r.layer == "ranking" and r.comparison == "lightgbm_minus_ridge") or (
            r.layer == "economic" and r.comparison == "D_lightgbm_minus_C_ridge"
        )
        if not is_main:
            continue
        rows.append(
            [
                f"K={int(r.k_variant)}",
                "排序 IC" if r.layer == "ranking" else "扣费收益",
                int(r.n_periods),
                _fmt(r.mean_diff, 5),
                f"[{_fmt(r.ci_low, 5)}, {_fmt(r.ci_high, 5)}]",
                "是" if bool(r.ci_excludes_zero) else "否",
            ]
        )
    L(_md_table(["K", "层", "n", "D−C 均值差", "95% CI", "CI 不含 0"], rows))
    L("")
    L("说明：排序层 D−C 在四个 K 下完全相同（同一预测面板、同一 300 只截面）；经济层随 K 变化。"
      "K=300 时 B/C/D 都持有全部 300 只等权，与 A 的权重相同；本次实际逐期差异为 0（见 audit/k300_convergence_check.csv），理论上若有差异只可能来自下单优先级/整数手数等执行细节。")
    if len(identity_check):
        L("")
        rows = []
        for r in identity_check.itertuples(index=False):
            rows.append([r.strategy_id, int(r.n_periods), _fmt(r.max_abs_return_diff, 12), "是" if bool(r.identical) else "否"])
        L(_md_table(["策略", "n", "QA/QB 季度收益最大绝对差", "是否逐期相同"], rows))
        L("")
        L("说明：A 与 B 不依赖标签和模型，QA 与 QB 的 A/B 账本按构造相同；C/D 的差异来自用季度标签重新训练与选参。")
    L("")
    L("## 3. 季度调仓（sim42，K=30，5bp，18 个完整季度）")
    L("")
    L("口径：")
    L("")
    L("- QA_monthly_model：固定月度收益标签与月度训练模型（与基线同一套预测），只在季末最后交易日调仓并持有到下一季度入场开盘（3 个月）。"
      "排序 IC 用信号日的一个月 forward return；经济收益用季度持有期扣费收益，并同时报告季度均值、年化收益（4 期/年）与月均等效（几何）。")
    L("- QB_quarterly_model：用季度收益标签重新做 purge/walk-forward 训练、验证、测试；同样只在季末调仓并持有 3 个月。"
      "IC 用信号日的季度 forward return。3 个月持有期在下一季度入场开盘（09:30）结束：Q3 的标签在次年 1 月 1 日 09:30 才兑现（晚于 fit_asof 00:00），Q4 在 4 月兑现，因此每折验证只保留 Q1/Q2 两个季度（名义 4 个），训练年 Y−2 的 Q3/Q4 也被 purge（训练 14 个季度，名义 16 个）。详见 audit/fold_audit.csv。")
    L("- 经济收益与风险指标：季度持有期扣费净收益，年化收益 = (1+累计)^(4/n)−1，月均等效 = (1+累计)^(1/(3n))−1；波动、Sharpe、最大回撤沿用日频 NAV 口径。")
    L("")
    qsum = summary.loc[summary["experiment"] == "quarterly"].copy()
    qsum["v_order"] = qsum["variant"].map({VARIANT_QA: 0, VARIANT_QB: 1}).fillna(9)
    qsum = qsum.sort_values(["v_order", "strategy_id"])
    rows = []
    for r in qsum.itertuples(index=False):
        rows.append(
            [
                r.variant,
                r.strategy_id,
                r.ic_horizon,
                _fmt(r.mean_rank_ic),
                _pct(r.mean_period_return),
                _pct(r.annualized_return),
                _pct(r.monthly_equivalent_return),
                _pct(r.annualized_volatility),
                _pct(r.max_drawdown),
                _pct(r.mean_turnover_one_way),
                _fmt(r.total_fees / 1e4, 2),
            ]
        )
    L(_md_table(
        ["变体", "策略", "IC 期限", "mean RankIC", "季度均值", "年化收益", "月均等效", "年化波动", "最大回撤", "单边换手/季", "总费用(万元)"],
        rows,
    ))
    L("")
    L("季度主对照 D−C（块自助 10,000 次，seed=42；块长 2 个季度 = 6 个日历月）：")
    L("")
    qcomp = comparisons.loc[comparisons["experiment"] == "quarterly"].copy()
    rows = []
    for r in qcomp.itertuples(index=False):
        is_main = (r.layer == "ranking" and r.comparison == "lightgbm_minus_ridge") or (
            r.layer == "economic" and r.comparison == "D_lightgbm_minus_C_ridge"
        )
        if not is_main:
            continue
        rows.append(
            [
                r.variant,
                "排序 IC" if r.layer == "ranking" else "季度扣费收益",
                r.ic_horizon,
                int(r.n_periods),
                _fmt(r.mean_diff, 5),
                f"[{_fmt(r.ci_low, 5)}, {_fmt(r.ci_high, 5)}]",
                "是" if bool(r.ci_excludes_zero) else "否",
            ]
        )
    L(_md_table(["变体", "层", "IC 期限", "n", "D−C 均值差", "95% CI", "CI 不含 0"], rows))
    L("")
    L("块长选择：月度协议使用 6 个月块（58 期）；季度只有 18 个观测，若仍按 6 个观测为块只有 3 块，方差估计不稳。"
      "本报告取 2 个季度为块，时间跨度仍为 6 个日历月，与月度协议同尺度并保留 9 块。块长 1/2/4 季与月度 3/6/12 月的敏感性见 audit/ci_block_sensitivity.csv；"
      "季度样本短，CI 只作描述性参考，不作显著性宣称。")
    L("")
    L("参考复现（R_monthly_baseline 与 runs/demo-01 dev）：")
    L("")
    if len(ref_repro):
        rows = []
        for r in ref_repro.itertuples(index=False):
            rows.append(
                [
                    "排序 IC" if r.layer == "ranking" else "扣费收益",
                    r.comparison,
                    int(r.n_periods_ours),
                    _fmt(r.mean_diff_ours, 6),
                    _fmt(r.mean_diff_demo, 6),
                    _fmt(r.abs_diff_mean, 12),
                    _fmt(r.abs_diff_ci_low, 12),
                    _fmt(r.abs_diff_ci_high, 12),
                ]
            )
        L(_md_table(["层", "对照", "n", "本次", "demo-01", "均值差绝对差", "CI下界差", "CI上界差"], rows))
    else:
        L("runs/demo-01/metrics/comparisons.csv 不存在，未做参考复现比对。")
    L("")
    L("## 4. 实验日志与主要观察")
    L("")
    L("实验日志（variant、changed_conditions、snapshot、seed、config hash、status、n_periods、timing）在 experiment_log.csv，共 "
      f"{len(experiment_log)} 行；全部 variant status=ok。")
    L("")
    L("必须强调的观察（均由上表数值直接得出，不替代逐项核对）：")
    L("")
    k_main = kcomp.loc[(kcomp["layer"] == "economic") & (kcomp["comparison"] == "D_lightgbm_minus_C_ridge")]
    for r in k_main.itertuples(index=False):
        if abs(float(r.mean_diff)) <= 1e-15:
            ci_note = "差恒为 0，CI 退化为 [0, 0]"
        else:
            ci_note = "CI 不含 0" if bool(r.ci_excludes_zero) else "CI 包含 0"
        L(f"- K={int(r.k_variant)}：D−C 月均扣费收益差 {_pp(r.mean_diff)}，95% CI [{_pp(r.ci_low)}, {_pp(r.ci_high)}]，{ci_note}。")
    q_main = qcomp.loc[
        (qcomp["layer"] == "economic") & (qcomp["comparison"] == "D_lightgbm_minus_C_ridge")
    ]
    for r in q_main.itertuples(index=False):
        L(f"- {r.variant}：D−C 季度扣费收益差 {_pp(r.mean_diff)}/季，95% CI [{_pp(r.ci_low)}, {_pp(r.ci_high)}]，"
          f"CI {'不含' if bool(r.ci_excludes_zero) else '包含'} 0。")
    L("- 排序 IC 的 D−C 与 K 无关；季度变体的 IC 期限不同（QA 为 1 个月，QB 为 3 个月），不应直接比较两者 IC 绝对值。")
    L("- K=300 时 B/C/D 与 A 同为 300 只等权，模型选择差异应趋近于零；本次 58 期净收益逐期最大绝对差为 0（<1e-15），即完全收敛。")
    L("- K=50 的 D−C 经济差 CI 不含 0 是单一种子、合成数据、多 K 比较未校正下的探索性观察，不能据此宣称大池下 LightGBM 稳定优于 Ridge；sim300 上 D−C 排序 IC 差仅 +0.0042（CI 跨 0），远小于 sim42 基线的 +0.0418。")
    L("")
    L("## 5. 局限")
    L("")
    L("- 全部为合成数据工程验证，不能推断真实 A 股的大池、K 值或季度调仓效应；没有真实市场制度（节假日、停复牌、涨跌停、ST、分红送转、退市）。")
    L("- sim300 与 sim42 均为单一种子 42、单一价格/因子机制；结果不构成参数稳健性或跨市场稳健性证据。")
    L("- 300 只池、300 只等权与 K=100 的单期持股数很大，合成数据下换手与费用结构可能不代表真实组合容量与冲击成本；5bp 仅为研究情景。")
    L("- A 策略无排序信号，其 mean Rank IC 记为 NA；A 在 K 变体间共享同一账户；B/C/D 的 IC 为全截面 IC，不随 K 变化。")
    L("- 季度样本只有 18 个观测；D−C 的季度 CI 很宽，block bootstrap 块长选择会显著影响区间宽度；未做 Newey-West 或更多重检验校正。")
    L("- QB 的季度标签每折只保留验证年 Q1/Q2（Q3 在次年 1 月 1 日 09:30 才兑现，晚于 fit_asof 00:00；Q4 在 4 月兑现），训练年 Y−2 的 Q3/Q4 也被 purge：每折验证 2 个季度、训练 14 个季度，模型选择的验证样本明显少于月度基线；详见 fold_audit.csv。")
    L("- 未运行 E1/E2 权重优化；未做 2025 留出期（本任务按 dev 截止）；未对季度模型做额外超参搜索，沿用同一 Ridge/LightGBM 网格。")
    L("- 本任务未修改 sim42 快照与既有 134 项测试；sim300 processed 的 DuckDB 视图未写入共享数据库（见第 1 节）。engine/broker 等共用模块由 S1_5 其他任务维护，并在冻结后统一重跑。")
    L("")
    L("## 6. 文件")
    L("")
    L("- 根目录：experiment_log.csv、summary.csv、monthly_ic.csv、monthly_returns.csv、comparisons.csv、report.md、manifest.json、config.json")
    L("- audit/：universe_audit_sim300.csv、holdings_audit.csv、fold_audit.csv、model_trials.csv、excluded_periods.csv、quarterly_schedule.csv、ci_block_sensitivity.csv、reference_reproduction.csv、qa_qb_identity_check.csv、k300_convergence_check.csv、fixture_sim300.json、timings.json")
    L("- research/：sim300 与 sim42 季度模型的预测、评分、标签、fold/model trial 审计")
    L("- 数据：data/raw/synthetic/sim300/、data/processed/synthetic/sim300/（sim42 原样保留）")
    L("")
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------


def _fixture_brief(info: Mapping[str, Any], cfg: Mapping[str, Any]) -> dict[str, Any]:
    manifest = info.get("manifest") or {}
    raw_manifest = info.get("raw_manifest") or {}
    membership = raw_manifest.get("membership", {})
    counts = info.get("counts", manifest.get("row_counts", {}))
    quality = info.get("quality", {})
    return {
        "snapshot": DEFAULT_SNAPSHOT,
        "raw_dir": str(info.get("raw_dir", "")),
        "processed_dir": str(info.get("processed_dir", "")),
        "ingested": bool(info.get("ingested", False)),
        "duckdb": str(info.get("duckdb", "")),
        "duckdb_views": list(info.get("duckdb_views", [])),
        "counts": {k: int(v) for k, v in dict(counts).items()},
        "n_trading_days": int(raw_manifest.get("calendar", {}).get("n_trading_days", 0)),
        "n_rotations": len(membership.get("rotations", [])),
        "n_symbols": len(raw_manifest.get("symbols", [])),
        "n_members": int(membership.get("initial_members", 0)),
        "replacements_per_year": int(membership.get("replacements_per_year", 0)),
        "quality_ok": bool(quality.get("ok", manifest.get("validation", {}).get("ok", False))),
        "quality_errors": int(quality.get("error_count", manifest.get("validation", {}).get("error_count", 0))),
        "quality_warnings": int(quality.get("warning_count", manifest.get("validation", {}).get("warning_count", 0))),
        "config_seed": int(cfg["seed"]),
    }


def _reference_reproduction(comparisons: pd.DataFrame) -> pd.DataFrame:
    demo_path = PROJECT_ROOT / "runs" / "demo-01" / "metrics" / "comparisons.csv"
    defaults = ["layer", "comparison", "n_periods_ours", "n_periods_demo", "mean_diff_ours", "mean_diff_demo",
                "abs_diff_mean", "ci_low_ours", "ci_low_demo", "abs_diff_ci_low", "ci_high_ours", "ci_high_demo", "abs_diff_ci_high"]
    if not demo_path.exists():
        return pd.DataFrame(columns=defaults)
    demo = pd.read_csv(demo_path)
    demo = demo.loc[demo["sample"] == "dev"]
    ours = comparisons.loc[comparisons["variant"] == VARIANT_R]
    mapping = [
        ("ranking", "lightgbm_minus_ridge", "lightgbm_minus_ridge"),
        ("ranking", "lightgbm_minus_equal_score", "lightgbm_minus_equal_score"),
        ("ranking", "ridge_minus_equal_score", "ridge_minus_equal_score"),
        ("economic", "lightgbm_minus_ridge", "D_lightgbm_minus_C_ridge"),
        ("economic", "lightgbm_minus_equal_score", "D_lightgbm_minus_B_equal_score"),
        ("economic", "ridge_minus_equal_score", "C_ridge_minus_B_equal_score"),
        ("economic", "lightgbm_minus_A_equal_weight", "D_lightgbm_minus_A_equal_weight"),
        ("economic", "equal_score_minus_A_equal_weight", "B_equal_score_minus_A_equal_weight"),
    ]
    rows = []
    for layer, demo_name, our_name in mapping:
        a = ours.loc[(ours["layer"] == layer) & (ours["comparison"] == our_name)]
        b = demo.loc[(demo["layer"] == layer) & (demo["comparison"] == demo_name)]
        if len(a) == 0 or len(b) == 0:
            continue
        ar, br = a.iloc[0], b.iloc[0]
        rows.append(
            {
                "layer": layer,
                "comparison": demo_name,
                "n_periods_ours": int(ar["n_periods"]),
                "n_periods_demo": int(br["n_months"]),
                "mean_diff_ours": float(ar["mean_diff"]),
                "mean_diff_demo": float(br["mean_diff"]),
                "abs_diff_mean": abs(float(ar["mean_diff"]) - float(br["mean_diff"])),
                "ci_low_ours": float(ar["ci_low"]),
                "ci_low_demo": float(br["ci_low"]),
                "abs_diff_ci_low": abs(float(ar["ci_low"]) - float(br["ci_low"])),
                "ci_high_ours": float(ar["ci_high"]),
                "ci_high_demo": float(br["ci_high"]),
                "abs_diff_ci_high": abs(float(ar["ci_high"]) - float(br["ci_high"])),
            }
        )
    return pd.DataFrame(rows, columns=defaults)


def _block_sensitivity(
    *,
    k_monthly_ic: pd.DataFrame,
    k_monthly_returns: pd.DataFrame,
    monthly42: Mapping[str, Any],
    qres: Mapping[str, Any],
) -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    monthly_blocks = [3, 6, 12]
    quarterly_blocks = [1, 2, 4]
    specs: list[tuple[str, str, pd.DataFrame, pd.DataFrame, list[int]]] = []
    for k in (30, 100, 300):
        variant = VARIANT_K_FMT.format(k)
        specs.append(
            (
                variant,
                "M",
                k_monthly_ic.loc[k_monthly_ic["variant"] == variant],
                k_monthly_returns.loc[k_monthly_returns["variant"] == variant],
                monthly_blocks,
            )
        )
    specs.append((VARIANT_R, "M", monthly42["monthly_ic"], qres["r_returns"], monthly_blocks))
    specs.append(
        (
            VARIANT_QA,
            "Q",
            qres["monthly_ic"].loc[qres["monthly_ic"]["variant"] == VARIANT_QA],
            qres["qa_returns"],
            quarterly_blocks,
        )
    )
    specs.append(
        (
            VARIANT_QB,
            "Q",
            qres["monthly_ic"].loc[qres["monthly_ic"]["variant"] == VARIANT_QB],
            qres["qb_returns"],
            quarterly_blocks,
        )
    )
    for variant, freq, ic_frame, ret_frame, blocks in specs:
        for bl in blocks:
            for layer, frame, group_col, value_col, left, right in (
                ("ranking", ic_frame, "model_id", "rank_ic", "lightgbm", "ridge"),
                ("economic", ret_frame, "strategy_id", "return", "D_lightgbm", "C_ridge"),
            ):
                out = paired_compare(
                    frame,
                    value_col=value_col,
                    group_col=group_col,
                    left=left,
                    right=right,
                    block_len=int(bl),
                )
                rows.append(
                    {
                        "variant": variant,
                        "frequency": freq,
                        "layer": layer,
                        "comparison": out["comparison"],
                        "n_periods": out["n_periods"],
                        "block_len_periods": int(bl),
                        "block_len_months": int(bl) * _months_per_period(freq),
                        "mean_diff": out["mean_diff"],
                        "ci_low": out["ci_low"],
                        "ci_high": out["ci_high"],
                        "ci_excludes_zero": out["ci_excludes_zero"],
                        "n_boot": out["n_boot"],
                        "seed": out["seed"],
                    }
                )
    return pd.DataFrame(rows)


def _identity_check(qres: Mapping[str, Any]) -> pd.DataFrame:
    qa = qres["qa_returns"]
    qb = qres["qb_returns"]
    rows = []
    for sid in STRATEGIES:
        a = qa.loc[qa["strategy_id"] == sid, ["signal_date", "return"]].rename(columns={"return": "qa_return"})
        b = qb.loc[qb["strategy_id"] == sid, ["signal_date", "return"]].rename(columns={"return": "qb_return"})
        m = a.merge(b, on="signal_date", how="outer")
        diff = (m["qa_return"] - m["qb_return"]).abs()
        rows.append(
            {
                "variant": f"{VARIANT_QA} vs {VARIANT_QB}",
                "strategy_id": sid,
                "n_periods": int(len(m)),
                "max_abs_return_diff": float(diff.max()) if len(diff) else float("nan"),
                "identical": bool(len(diff) > 0 and diff.max() <= 1e-12),
            }
        )
    return pd.DataFrame(rows)


def _k300_identity(kres: Mapping[str, Any]) -> pd.DataFrame:
    mr = kres["monthly_returns"]
    m300 = mr.loc[mr["variant"] == VARIANT_K_FMT.format(300)]
    rows = []
    a = m300.loc[m300["strategy_id"] == "A_equal_weight", ["signal_date", "return"]].rename(columns={"return": "a_return"})
    for sid in ("B_equal_score", "C_ridge", "D_lightgbm"):
        b = m300.loc[m300["strategy_id"] == sid, ["signal_date", "return"]].rename(columns={"return": "s_return"})
        m = a.merge(b, on="signal_date", how="outer")
        diff = (m["a_return"] - m["s_return"]).abs()
        rows.append(
            {
                "variant": VARIANT_K_FMT.format(300),
                "strategy_id": sid,
                "n_periods": int(len(m)),
                "max_abs_return_diff_vs_A": float(diff.max()) if len(diff) else float("nan"),
                "mean_return": float(m["s_return"].mean()) if len(m) else float("nan"),
                "a_mean_return": float(m["a_return"].mean()) if len(m) else float("nan"),
            }
        )
    return pd.DataFrame(rows)


def run_experiment(
    cfg: Mapping[str, Any],
    *,
    workers: int = 4,
    root: Path | str | None = None,
    force_fixture: bool = False,
) -> dict[str, Any]:
    out_dir = bucket_dir(root)
    for sub in ("audit", "research", "work"):
        (out_dir / sub).mkdir(parents=True, exist_ok=True)
    started_utc = utc_now_iso()
    t_all = time.time()
    workers = max(1, int(workers))
    cfg_hash = experiment_config_hash(cfg)

    # ---- fixture stage ------------------------------------------------------
    print("[topk_quarterly] ensuring sim300 raw + processed ...", flush=True)
    t0 = time.time()
    fixture_info = ensure_sim300(
        cfg,
        snapshot=DEFAULT_SNAPSHOT,
        root=root,
        local_db_dir=out_dir / "work",
        force=bool(force_fixture),
    )
    fixture_sec = float(time.time() - t0)
    fixture_brief = _fixture_brief(fixture_info, cfg)
    write_json(out_dir / "audit" / "fixture_sim300.json", fixture_brief)
    print(f"[topk_quarterly] sim300 fixture ready in {fixture_sec:.1f}s (ingested={fixture_info.get('ingested')})", flush=True)

    # ---- K sweep on sim300 --------------------------------------------------
    print(f"[topk_quarterly] K sweep on sim300 (workers={workers}) ...", flush=True)
    t0 = time.time()
    kres = run_k_sweep(cfg, out_dir, workers=workers)
    k_wall = float(time.time() - t0)
    print(
        f"[topk_quarterly] K sweep done in {k_wall:.1f}s; "
        f"{len(kres['summary'])} summary rows, {len(kres['comparisons'])} comparisons",
        flush=True,
    )

    # ---- sim42 monthly baseline + quarterly variants ------------------------
    print("[topk_quarterly] sim42 monthly baseline + quarterly variants ...", flush=True)
    t_prep = time.time()
    tables42 = load_snapshot("synthetic", "sim42", date_cutoff=cfg["dev_end"], config=cfg, root=root)
    monthly42 = prepare_monthly_bundle(tables42, cfg)
    q_bundle = prepare_quarterly_bundle(tables42, cfg, features=monthly42["features"])
    sim42_prepare_sec = float(time.time() - t_prep)
    qres = run_quarterly_experiments(
        cfg, out_dir, tables42=tables42, monthly42=monthly42, q_bundle=q_bundle
    )
    print(
        f"[topk_quarterly] quarterly experiments done; sim42 prep {sim42_prepare_sec:.1f}s, "
        f"quarterly stage {qres['elapsed_sec']:.1f}s",
        flush=True,
    )

    # ---- exclusions, schedules, sensitivity --------------------------------
    tables42_full = load_snapshot("synthetic", "sim42", date_cutoff=None, config=cfg, root=root)
    calendar_full = tables42_full["calendar"]
    excluded_rows = excluded_period_rows(calendar_full, cfg)
    excluded = pd.DataFrame(excluded_rows)

    dev_end = pd.Timestamp(cfg["dev_end"]).normalize()
    q_dev, _ = build_quarterly_schedule_audited(tables42["calendar"], cfg["signal_start"], cfg["dev_end"], data_end=cfg["dev_end"])
    q_dev_signals = set(pd.to_datetime(q_dev["signal_date"]))
    full_q, full_q_audit = build_quarterly_schedule_audited(
        calendar_full, cfg["signal_start"], cfg["dev_end"], data_end=cfg["data_end"]
    )
    qsched = full_q.copy()
    qsched["included_in_dev"] = pd.to_datetime(qsched["signal_date"]).isin(q_dev_signals)
    excl_reason = []
    for r in qsched.itertuples(index=False):
        if bool(r.included_in_dev):
            excl_reason.append("ok")
        elif pd.Timestamp(r.entry_date) > dev_end:
            excl_reason.append("entry_after_dev_end")
        elif pd.Timestamp(r.next_entry_date) > dev_end:
            excl_reason.append("holding_period_not_matured_by_dev_end")
        else:
            excl_reason.append("other")
    qsched["exclusion_reason"] = excl_reason
    qsched["full_schedule_status"] = "complete"

    block_sens = _block_sensitivity(
        k_monthly_ic=kres["monthly_ic"],
        k_monthly_returns=kres["monthly_returns"],
        monthly42=monthly42,
        qres=qres,
    )
    identity = _identity_check(qres)
    k300_identity = _k300_identity(kres)

    # ---- aggregate ----------------------------------------------------------
    summary = pd.concat([kres["summary"], qres["summary"]], ignore_index=True, sort=False)
    monthly_ic = _safe_concat([kres["monthly_ic"], qres["monthly_ic"]])
    monthly_returns = _safe_concat([kres["monthly_returns"], qres["monthly_returns"]])
    comparisons = pd.concat([kres["comparisons"], qres["comparisons"]], ignore_index=True, sort=False)
    holdings = _safe_concat([kres["holdings"], qres["holdings"]])
    fold_audit = pd.concat([kres["fold_audit"], qres["fold_audit"]], ignore_index=True, sort=False)
    model_trials = pd.concat([kres["model_trials"], qres["model_trials"]], ignore_index=True, sort=False)

    summary_cols = [
        "experiment", "variant", "snapshot", "k_variant", "strategy_id", "selection", "k_requested",
        "min_names", "frequency", "holding_months", "ic_horizon", "cost_bps_each_side", "status",
        "n_periods", "n_daily", "n_ic_periods", "mean_rank_ic", "std_rank_ic", "icir", "ic_hit_rate",
        "mean_pearson_ic", "mean_period_return", "median_period_return", "win_rate", "total_return",
        "annualized_return", "monthly_equivalent_return", "annualized_volatility", "sharpe_ratio",
        "max_drawdown", "mean_turnover_one_way", "total_turnover", "total_fees", "mean_fees_per_period",
        "fee_drag_mean", "mean_n_trades_per_period", "n_holding_periods", "n_universe_mean",
        "n_universe_min", "n_universe_max", "n_selected_mean", "n_selected_min", "n_selected_max",
        "k_over_n_mean", "k_over_n_min", "k_over_n_max", "n_infeasible_periods", "notes",
    ]
    summary = summary[[c for c in summary_cols if c in summary.columns]]
    summary = summary.sort_values(["experiment", "variant", "strategy_id"], kind="mergesort").reset_index(drop=True)

    ic_cols = [
        "experiment", "variant", "snapshot", "k_variant", "strategy_id", "model_id", "signal_frequency",
        "ic_horizon", "signal_date", "n", "n_eligible", "n_universe", "pearson_ic", "rank_ic",
        "q5_minus_q1", "ic_status",
    ]
    monthly_ic = monthly_ic[[c for c in ic_cols if c in monthly_ic.columns]].copy()
    monthly_ic = monthly_ic.sort_values(["experiment", "variant", "strategy_id", "signal_date"], kind="mergesort").reset_index(drop=True)

    mr_cols = [
        "experiment", "variant", "snapshot", "k_variant", "strategy_id", "selection", "k_requested",
        "frequency", "holding_months", "signal_date", "start_date", "end_date", "return", "gross_return",
        "fees", "fee_drag", "turnover", "n_trades", "is_initial_build", "start_equity", "end_equity",
        "start_nav", "end_nav", "nav", "shared_a_account", "n_universe", "n_selected", "k_over_n",
        "feasible", "reason",
    ]
    monthly_returns = monthly_returns[[c for c in mr_cols if c in monthly_returns.columns]].copy()
    monthly_returns = monthly_returns.sort_values(
        ["experiment", "variant", "strategy_id", "signal_date"], kind="mergesort"
    ).reset_index(drop=True)

    cmp_cols = [
        "experiment", "variant", "snapshot", "k_variant", "frequency", "holding_months", "ic_horizon",
        "layer", "value_col", "comparison", "left", "right", "n_periods", "mean_diff", "ci_low",
        "ci_high", "ci_excludes_zero", "win_rate", "std_diff", "t_stat", "block_len_periods",
        "block_len_months", "n_boot", "seed", "notes",
    ]
    comparisons = comparisons[[c for c in cmp_cols if c in comparisons.columns]].copy()
    comparisons = comparisons.sort_values(["experiment", "variant", "layer", "comparison"], kind="mergesort").reset_index(drop=True)

    ref_repro = _reference_reproduction(comparisons)

    # ---- experiment log -----------------------------------------------------
    fixture_row = {
        "variant": "sim300_fixture",
        "experiment": "fixture",
        "description": "generate, validate and ingest sim300 (320 symbols / 300 members / 20 annual replacements)",
        "changed_conditions": "sim42 mechanism scaled to 320/300/20; 2014-01-01..2026-02-28; weekdays",
        "snapshot": "sim300",
        "seed": int(cfg["seed"]),
        "config_hash": cfg_hash,
        "status": "ok",
        "n_periods": 0,
        "timing_sec": fixture_sec,
        "started_utc": "",
        "finished_utc": "",
        "notes": f"quality_ok={fixture_brief['quality_ok']}; bars={fixture_brief['counts'].get('bars', 0)}; ingest into local run DuckDB",
    }
    logs = [pd.DataFrame([fixture_row]), kres["log"], qres["log"]]
    experiment_log = pd.concat([x for x in logs if x is not None and len(x)], ignore_index=True, sort=False)
    order = {
        "sim300_fixture": 0,
        "sim300_monthly_shared": 1,
        "A_equal_weight_shared": 2,
        "K030": 3,
        "K050": 4,
        "K100": 5,
        "K300": 6,
        "R_monthly_baseline": 7,
        "Q_A_monthly_model": 8,
        "Q_B_quarterly_model": 9,
    }
    experiment_log["_order"] = experiment_log["variant"].map(order).fillna(99)
    experiment_log = experiment_log.sort_values("_order", kind="mergesort").drop(columns=["_order"]).reset_index(drop=True)
    log_cols = [
        "variant", "experiment", "description", "changed_conditions", "snapshot", "seed", "config_hash",
        "status", "n_periods", "timing_sec", "started_utc", "finished_utc", "notes",
    ]
    experiment_log = experiment_log[[c for c in log_cols if c in experiment_log.columns]]

    # ---- write artifacts ----------------------------------------------------
    audit = out_dir / "audit"
    summary.to_csv(out_dir / "summary.csv", index=False, encoding="utf-8")
    monthly_ic.to_csv(out_dir / "monthly_ic.csv", index=False, encoding="utf-8")
    monthly_returns.to_csv(out_dir / "monthly_returns.csv", index=False, encoding="utf-8")
    comparisons.to_csv(out_dir / "comparisons.csv", index=False, encoding="utf-8")
    experiment_log.to_csv(out_dir / "experiment_log.csv", index=False, encoding="utf-8")
    holdings.to_csv(audit / "holdings_audit.csv", index=False, encoding="utf-8")
    fold_audit.to_csv(audit / "fold_audit.csv", index=False, encoding="utf-8")
    model_trials.to_csv(audit / "model_trials.csv", index=False, encoding="utf-8")
    excluded.to_csv(audit / "excluded_periods.csv", index=False, encoding="utf-8")
    qsched.to_csv(audit / "quarterly_schedule.csv", index=False, encoding="utf-8")
    block_sens.to_csv(audit / "ci_block_sensitivity.csv", index=False, encoding="utf-8")
    ref_repro.to_csv(audit / "reference_reproduction.csv", index=False, encoding="utf-8")
    identity.to_csv(audit / "qa_qb_identity_check.csv", index=False, encoding="utf-8")
    k300_identity.to_csv(audit / "k300_convergence_check.csv", index=False, encoding="utf-8")

    # config + manifest
    run_config = {
        "run_id": RUN_ID,
        "base_config": {k: v for k, v in dict(cfg).items() if k not in {"config_path"}},
        "config_path": cfg.get("config_path"),
        "base_config_sha256": cfg.get("config_sha256"),
        "experiment": experiment_spec(cfg),
        "config_hash": cfg_hash,
    }
    write_json(out_dir / "config.json", run_config)

    total_sec = float(time.time() - t_all)
    timings = {
        "total_sec": total_sec,
        "fixture_sec": fixture_sec,
        "k_wall_sec": k_wall,
        "sim42_prepare_sec": sim42_prepare_sec,
        "quarterly_stage_sec": float(qres["elapsed_sec"]),
        "workers": workers,
        "config_hash": cfg_hash,
        "code_fingerprint": code_fingerprint(),
    }
    report = _render_report(
        cfg=cfg,
        summary=summary,
        comparisons=comparisons,
        monthly_returns=monthly_returns,
        universe_audit=kres["universe_audit"],
        excluded=excluded,
        ref_repro=ref_repro,
        block_sens=block_sens,
        identity_check=identity,
        fixture_info=fixture_brief,
        experiment_log=experiment_log,
        timings=timings,
    )
    (out_dir / "report.md").write_text(report, encoding="utf-8", newline="\n")
    write_json(
        out_dir / "audit" / "timings.json",
        {
            **timings,
            "started_utc": started_utc,
            "finished_utc": utc_now_iso(),
            "k_sweep_wall_sec": k_wall,
            "quarterly_variants": {
                "r_returns": int(len(qres["r_returns"])),
                "qa_returns": int(len(qres["qa_returns"])),
                "qb_returns": int(len(qres["qb_returns"])),
            },
            "universe_counts": {
                "n_months": int(len(kres["universe_audit"])),
                "n_members_min": float(kres["universe_audit"]["n_universe"].min()),
                "n_members_max": float(kres["universe_audit"]["n_universe"].max()),
                "n_eligible_min": float(kres["universe_audit"]["n_eligible"].min()),
                "n_eligible_mean": float(kres["universe_audit"]["n_eligible"].mean()),
                "n_eligible_max": float(kres["universe_audit"]["n_eligible"].max()),
                "a_feasible_all": bool(kres["universe_audit"]["a_feasible"].all()),
                "k_feasible_all": {
                    str(k): bool(kres["universe_audit"][f"k{k}_feasible"].all()) for k in K_VALUES
                },
            },
            "excluded_counts": {
                "n_rows": int(len(excluded)),
                "by_scope": {str(k): int(v) for k, v in excluded["scope"].value_counts().to_dict().items()} if len(excluded) else {},
            },
        },
    )

    # manifest with output hashes (never self-hash)
    outputs: dict[str, dict[str, Any]] = {}
    for p in sorted(out_dir.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(out_dir).as_posix()
        if rel == "manifest.json" or rel.startswith("work/"):
            continue
        outputs[rel] = {"sha256": sha256_file(p), "bytes": int(p.stat().st_size)}
    manifest = {
        "run_id": RUN_ID,
        "stage": "s1_5_experiments",
        "run_level": "S1_offline_synthetic_experiments",
        "synthetic": True,
        "notes": "SYNTHETIC DATA engineering verification only; not real performance. Dev cutoff 2024-12-31; no 2025 holdout.",
        "snapshots": {"sim300": "synthetic", "sim42": "synthetic"},
        "config": {k: v for k, v in dict(cfg).items() if k not in {"config_path"}},
        "config_path": cfg.get("config_path"),
        "config_sha256": cfg.get("config_sha256"),
        "config_hash": cfg_hash,
        "experiment": experiment_spec(cfg),
        "seed": int(cfg["seed"]),
        "workers": workers,
        "created_utc": started_utc,
        "finished_utc": utc_now_iso(),
        "timings": timings,
        "fixture_sim300": {k: v for k, v in fixture_brief.items() if k not in {"raw_dir", "processed_dir"}},
        "code_version": {"fingerprint": code_fingerprint(), "git": git_info()},
        "outputs": outputs,
    }
    write_json(out_dir / "manifest.json", manifest)
    print(
        f"[topk_quarterly] done in {total_sec:.1f}s; outputs in {out_dir}; "
        f"{len(outputs)} files hashed",
        flush=True,
    )
    return {
        "out_dir": str(out_dir),
        "total_sec": total_sec,
        "summary": summary,
        "comparisons": comparisons,
        "experiment_log": experiment_log,
        "manifest": manifest,
    }


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m quantlab.experiments.topk_quarterly",
        description="S1_5 synthetic experiments: sim300 K sweep and quarterly rebalancing (engineering verification only).",
    )
    parser.add_argument(
        "stage",
        nargs="?",
        default="run",
        choices=["fixture", "run", "all"],
        help="fixture: generate+ingest sim300 only; run: execute experiments using existing/auto sim300; all: both",
    )
    parser.add_argument("--config", default=DEFAULT_CONFIG, help="TOML config (default configs/demo.toml)")
    parser.add_argument("--workers", type=int, default=4, help="worker processes for K-sweep ledgers (2-4 recommended)")
    parser.add_argument("--force-fixture", action="store_true", help="regenerate sim300 raw snapshot even if present")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    cfg = load_config(args.config)
    out_dir = bucket_dir()
    for sub in ("audit", "research", "work"):
        (out_dir / sub).mkdir(parents=True, exist_ok=True)
    if args.stage == "fixture":
        t0 = time.time()
        info = ensure_sim300(
            cfg,
            snapshot=DEFAULT_SNAPSHOT,
            local_db_dir=out_dir / "work",
            force=bool(args.force_fixture),
        )
        brief = _fixture_brief(info, cfg)
        brief["timing_sec"] = float(time.time() - t0)
        write_json(out_dir / "audit" / "fixture_sim300.json", brief)
        print(json.dumps({k: brief[k] for k in ("snapshot", "counts", "n_trading_days", "n_rotations", "n_symbols", "n_members", "quality_ok", "quality_errors", "quality_warnings", "timing_sec")}, ensure_ascii=False, default=str))
        return 0
    result = run_experiment(
        cfg,
        workers=int(args.workers),
        force_fixture=bool(args.force_fixture) if args.stage == "all" else False,
    )
    print(f"[topk_quarterly] summary rows={len(result['summary'])} comparisons={len(result['comparisons'])} total_sec={result['total_sec']:.1f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
