"""P2.1 price-precision and E1/E2 fallback audit for synthetic vol_regime markets.

Synthetic data only: this script never reads real market data and does not
modify the original phase2_minvar run records. It:

1. reads the existing 50 vol_regime raw JSON files and audits E1/E2 fallbacks;
2. rebuilds the 50 synthetic markets from the frozen synthetic DGP
   (phase2_dgp.build_market) and counts low-price cells, zero-volatility
   windows and rounded limit-rule artefacts;
3. replicates the vol-regime transform in this script with the same RNG
   stream but keeps un-rounded prices (and coherent un-rounded limit rules) as
   a counterfactual diagnostic, then re-runs the frozen model/portfolio/account
   pipeline for selected seeds (including 2009) and compares fallbacks,
   weights, fees, turnover and returns;
4. writes CSV/JSON evidence under runs/synthetic_v2/p2_price_precision/ and
   selected tables under reports/synthetic_v2/tables/p2_price_*.

Nothing in quantlab/ or configs/ is modified. The original
runs/phase2_minvar/raw records are read-only inputs.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import math
import os
import shutil
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Mapping, Sequence

# Keep BLAS/OpenMP from oversubscribing the <=4 worker processes.
for _thread_env in (
    "OMP_NUM_THREADS",
    "OPENBLAS_NUM_THREADS",
    "MKL_NUM_THREADS",
    "VECLIB_MAXIMUM_THREADS",
    "NUMEXPR_NUM_THREADS",
):
    os.environ.setdefault(_thread_env, "1")

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from quantlab.artifacts import code_fingerprint, sha256_file, utc_now_iso  # noqa: E402
from quantlab.backtest.engine import run_strategy  # noqa: E402
from quantlab.config import load_config  # noqa: E402
from quantlab.data.calendar import build_schedule  # noqa: E402
from quantlab.data.fixture import _build_tables  # noqa: E402
from quantlab.data.ingest import apply_cutoff  # noqa: E402
from quantlab.experiments.phase2 import MINVAR_STRATEGIES, _clean  # noqa: E402
from quantlab.experiments.phase2_dgp import build_market  # noqa: E402
from quantlab.models import make_folds, run_model_cv  # noqa: E402
from quantlab.pipeline import (  # noqa: E402
    DEV_YEARS,
    _A_targets,
    _compute_scores_for_schedule,
    _load_history_returns,
    _make_E_targets,
    _require_schedule,
    _score_panel,
    _targets_from_predictions,
)
from quantlab.reporting.performance import summarise_strategy  # noqa: E402
from quantlab.research.labels import build_labels  # noqa: E402

RAW_DIR = ROOT / "runs" / "phase2_minvar" / "raw"
OUT_DIR = ROOT / "runs" / "synthetic_v2" / "p2_price_precision"
TABLE_DIR = ROOT / "reports" / "synthetic_v2" / "tables"
FIG_DIR = ROOT / "reports" / "synthetic_v2" / "figures"
REPORT_PATH = ROOT / "reports" / "synthetic_v2" / "p2_price_precision_audit.md"
CONFIG_PATH = ROOT / "configs" / "demo.toml"

SEEDS = list(range(2001, 2051))
FOCUS_SEED = 2009
FOCUS_DATE = "2024-06-28"
PREV_SIGNAL_DATE = "2024-05-31"
FOCUS_SYMBOL = "SIM0049"
DEFAULT_HP_SEEDS = [2001, 2002, 2003, 2004, 2005, 2009, 2024, 2028]
STRATEGY_ORDER = ["A_equal_weight", "D_lightgbm", "E1_inverse_vol", "E2_min_variance"]
E1_HP_EQUAL_ID = "E1_HP_equal_at_event"
PRICE_VARIANTS = {
    "original": {"decimals": 2, "floor": 0.01, "rule_round": 2, "mcap_round": 2},
    "hp_unrounded": {"decimals": None, "floor": 0.01, "rule_round": None, "mcap_round": None},
    "hp_4dp": {"decimals": 4, "floor": 0.01, "rule_round": None, "mcap_round": None},
    "hp_6dp": {"decimals": 6, "floor": 0.01, "rule_round": None, "mcap_round": None},
}


# ---------------------------------------------------------------------------
# Generic I/O helpers
# ---------------------------------------------------------------------------

def _write_csv(df: pd.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path, index=False, encoding="utf-8")


def _write_json(obj: Any, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(_clean(obj), ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def _copy_to_tables(src: Path, report_name: str) -> None:
    dst = TABLE_DIR / report_name
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dst)


def _config_dates(cfg: Mapping[str, Any]) -> pd.DatetimeIndex:
    return pd.bdate_range(str(cfg["warmup_start"]), str(cfg["data_end"]))


# ---------------------------------------------------------------------------
# Raw audit (read-only)
# ---------------------------------------------------------------------------

def load_raw_records(raw_dir: Path = RAW_DIR, seeds: Sequence[int] = SEEDS) -> tuple[dict[int, dict], dict[str, str]]:
    records: dict[int, dict] = {}
    hashes: dict[str, str] = {}
    for seed in seeds:
        p = raw_dir / f"vol_regime_{int(seed)}.json"
        if not p.exists():
            raise FileNotFoundError(f"missing original raw record: {p}")
        hashes[p.name] = sha256_file(p)
        d = json.loads(p.read_text(encoding="utf-8"))
        meta = d.get("meta", {})
        if meta.get("status") != "ok" or int(meta.get("seed", -1)) != int(seed) or meta.get("scenario") != "vol_regime":
            raise ValueError(f"unexpected raw record header in {p}")
        if len(d.get("weight_audit", [])) == 0:
            raise ValueError(f"raw record has no weight_audit: {p}")
        records[int(seed)] = d
    return records, hashes


def audit_frame_from_raw(records: Mapping[int, dict]) -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    for seed, d in records.items():
        for r in d["weight_audit"]:
            rows.append({
                "seed": int(seed),
                "signal_date": str(r.get("signal_date")),
                "mode": str(r.get("mode")),
                "feasible": bool(r.get("feasible")),
                "fallback": bool(r.get("fallback")),
                "fallback_reason": r.get("fallback_reason"),
                "used_mode": r.get("used_mode"),
                "no_trade": bool(r.get("no_trade")),
                "n_names": int(r.get("n_names", 0)),
                "weight_sum": float(r.get("weight_sum")) if r.get("weight_sum") is not None else np.nan,
                "raw_window": r.get("raw_window"),
            })
    return pd.DataFrame(rows)


def summarize_fallbacks(audit: pd.DataFrame, seeds: Sequence[int] = SEEDS) -> tuple[pd.DataFrame, dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for seed in seeds:
        for mode in ("inverse_vol", "min_variance"):
            sub = audit.loc[(audit["seed"] == int(seed)) & (audit["mode"] == mode)]
            fb = sub.loc[sub["fallback"]]
            rows.append({
                "seed": int(seed),
                "mode": mode,
                "n_rebalances": int(len(sub)),
                "n_fallback": int(len(fb)),
                "fallback_rate": float(len(fb) / len(sub)) if len(sub) else np.nan,
                "fallback_dates": ";".join(str(x)[:10] for x in fb["signal_date"].tolist()),
                "fallback_reasons": ";".join(sorted({str(x) for x in fb["fallback_reason"].dropna().tolist()})),
                "fallback_symbols": ";".join(sorted({str(x).split(":")[-1].strip() for x in fb["fallback_reason"].dropna().tolist() if ":" in str(x)})),
            })
    by_seed = pd.DataFrame(rows)
    overall: dict[str, Any] = {"n_seeds": int(len(seeds)), "total_rebalances_per_mode": int(len(seeds) * 58)}
    for mode, label in (("inverse_vol", "E1_inverse_vol"), ("min_variance", "E2_min_variance")):
        sub = audit.loc[audit["mode"] == mode]
        fb = sub.loc[sub["fallback"]]
        overall[label] = {
            "n_rebalances": int(len(sub)),
            "n_fallback": int(len(fb)),
            "fallback_rate_per_rebalance": float(len(fb) / len(sub)) if len(sub) else None,
            "n_seeds_with_fallback": int(fb["seed"].nunique()),
            "seed_fallback_rate": float(fb["seed"].nunique() / len(seeds)),
            "fallback_reason_counts": {str(k): int(v) for k, v in fb["fallback_reason"].fillna("<none>").value_counts().items()},
            "used_mode_counts": {str(k): int(v) for k, v in fb["used_mode"].fillna("<none>").value_counts().items()},
            "fallback_events": [
                {
                    "seed": int(r.seed),
                    "signal_date": str(r.signal_date)[:10],
                    "fallback_reason": r.fallback_reason,
                    "used_mode": r.used_mode,
                    "no_trade": bool(r.no_trade),
                    "n_names": int(r.n_names),
                    "weight_sum": float(r.weight_sum),
                }
                for r in fb.itertuples()
            ],
        }
    return by_seed, overall


# ---------------------------------------------------------------------------
# Replication of the vol-regime price transform (same RNG stream)
# ---------------------------------------------------------------------------

def _ar1(rng: np.random.Generator, shape: tuple[int, ...], phi: float, sigma: float) -> np.ndarray:
    """Exact copy of the RNG draw order in phase2_dgp._ar1."""
    out = np.empty(shape, dtype=float)
    stat_sd = sigma / np.sqrt(max(1e-12, 1.0 - phi * phi))
    if len(shape) > 1:
        out[0] = rng.normal(0.0, stat_sd, size=shape[1:])
        for t in range(1, shape[0]):
            out[t] = phi * out[t - 1] + rng.normal(0.0, sigma, size=shape[1:])
    else:
        out[0] = rng.normal(0.0, stat_sd)
        for t in range(1, shape[0]):
            out[t] = phi * out[t - 1] + rng.normal(0.0, sigma)
    return out


def vol_regime_price_paths(
    base_tables: Mapping[str, pd.DataFrame],
    meta: Mapping[str, Any],
    seed: int,
    *,
    floor: float = 0.01,
) -> dict[str, Any]:
    """Replicate the unrounded vol_regime multiplier path for one seed.

    The RNG draw order is identical to phase2_dgp.apply_vol_regime. The only
    difference is that the caller can choose how (or whether) to round the
    resulting open/close prices afterwards.
    """
    dates = pd.DatetimeIndex(base_tables["calendar"]["date"])
    symbols = [str(s) for s in meta["symbols"]]
    b = base_tables["bars"]
    open_base = b.pivot(index="date", columns="symbol", values="open").reindex(index=dates, columns=symbols).to_numpy(dtype=float)
    close_base = b.pivot(index="date", columns="symbol", values="close").reindex(index=dates, columns=symbols).to_numpy(dtype=float)
    n, m = close_base.shape
    rng = np.random.default_rng([int(seed), 2026])
    r_over = np.zeros_like(close_base)
    r_intra = np.zeros_like(close_base)
    r_over[1:] = open_base[1:] / close_base[:-1] - 1.0
    r_intra[1:] = close_base[1:] / open_base[1:] - 1.0
    h_mkt = _ar1(rng, (n,), 0.98, 0.15)
    h_idio = _ar1(rng, (n, m), 0.96, 0.20)
    fixed = rng.normal(0.0, 0.35, size=m)
    fixed -= fixed.mean()
    mult = np.exp(0.5 * (h_mkt[:, None] + h_idio + fixed[None, :]))
    new_open = open_base.copy()
    new_close = close_base.copy()
    for t in range(1, n):
        new_open[t] = np.maximum(new_close[t - 1] * np.maximum(0.05, 1.0 + r_over[t] * mult[t]), floor)
        new_close[t] = np.maximum(new_open[t] * np.maximum(0.05, 1.0 + r_intra[t] * mult[t]), floor)
    return {"open": new_open, "close": new_close, "dates": dates, "symbols": symbols}


def apply_price_precision(
    open_px: np.ndarray,
    close_px: np.ndarray,
    *,
    decimals: int | None,
    floor: float = 0.01,
) -> tuple[np.ndarray, np.ndarray]:
    """Apply the original-style price tick or keep un-rounded prices."""
    if decimals is None:
        return np.maximum(np.asarray(open_px, dtype=float), floor), np.maximum(np.asarray(close_px, dtype=float), floor)
    dec = int(decimals)
    return (
        np.maximum(np.round(np.asarray(open_px, dtype=float), dec), floor),
        np.maximum(np.round(np.asarray(close_px, dtype=float), dec), floor),
    )


def rebuild_tables_with_prices(
    base_tables: Mapping[str, pd.DataFrame],
    meta: Mapping[str, Any],
    open_px: np.ndarray,
    close_px: np.ndarray,
    *,
    rule_round: int | None = 2,
    mcap_round: int | None = 2,
) -> dict[str, pd.DataFrame]:
    """Recompute bars, limit rules and market caps from final prices.

    Mirrors phase2_dgp._rebuild_from_prices. rule_round=None keeps un-rounded
    limit prices (used only by the high-precision diagnostic).
    """
    dates = pd.DatetimeIndex(base_tables["calendar"]["date"])
    symbols = [str(s) for s in meta["symbols"]]
    open_px = np.asarray(open_px, dtype=float)
    close_px = np.asarray(close_px, dtype=float)
    out = {name: df.copy() for name, df in base_tables.items()}
    bars = out["bars"]
    date_pos = {pd.Timestamp(d): i for i, d in enumerate(dates)}
    sym_pos = {s: j for j, s in enumerate(symbols)}
    ii = bars["date"].map(date_pos).to_numpy(dtype=int)
    jj = bars["symbol"].map(sym_pos).to_numpy(dtype=int)
    bars["open"] = open_px[ii, jj]
    bars["close"] = close_px[ii, jj]
    bars["adj_open"] = bars["open"]
    bars["adj_close"] = bars["close"]

    rules = out["security_rules"]
    prev_close = np.vstack([close_px[0:1], close_px[:-1]])
    limit_up = prev_close * 1.10
    limit_down = prev_close * 0.90
    if rule_round is not None:
        limit_up = np.round(limit_up, int(rule_round))
        limit_down = np.round(limit_down, int(rule_round))
    # Day 0 has no previous synthetic close; original code keeps this un-rounded.
    limit_up[0] = close_px[0] * 1.10
    limit_down[0] = close_px[0] * 0.90
    lu = limit_up[ii, jj]
    ld = limit_down[ii, jj]
    rules["limit_up"] = lu
    rules["limit_down"] = ld
    rules["has_limit"] = True
    rules["can_buy_open"] = open_px[ii, jj] < lu
    rules["can_sell_open"] = open_px[ii, jj] > ld

    shares = np.array([float(meta["total_shares"][s]) for s in symbols], dtype=float)
    mcap = close_px * shares[None, :]
    if mcap_round is not None:
        mcap = np.round(mcap, int(mcap_round))
    out["exposures"]["market_cap"] = mcap[ii, jj]
    return out


def build_variant_market(
    cfg: Mapping[str, Any],
    seed: int,
    variant: str,
) -> tuple[dict[str, pd.DataFrame], dict[str, Any], dict[str, np.ndarray]]:
    """Build a vol_regime market using a named price-precision variant."""
    if variant not in PRICE_VARIANTS:
        raise ValueError(f"unknown price variant: {variant}")
    spec = PRICE_VARIANTS[variant]
    dates = _config_dates(cfg)
    base, meta = _build_tables(dates, int(seed), pd.Timestamp(cfg["data_end"]))
    paths = vol_regime_price_paths(base, meta, int(seed), floor=float(spec["floor"]))
    open_px, close_px = apply_price_precision(paths["open"], paths["close"], decimals=spec["decimals"], floor=float(spec["floor"]))
    tables = rebuild_tables_with_prices(
        base, meta, open_px, close_px, rule_round=spec["rule_round"], mcap_round=spec["mcap_round"]
    )
    return tables, meta, {"open": open_px, "close": close_px}


def compare_market_tables(a: Mapping[str, pd.DataFrame], b: Mapping[str, pd.DataFrame]) -> dict[str, bool]:
    checks: dict[str, bool] = {}
    for col in ("open", "close", "adj_open", "adj_close", "volume", "turnover"):
        checks[f"bars_{col}_exact"] = bool(np.array_equal(a["bars"][col].to_numpy(), b["bars"][col].to_numpy()))
    for col in ("limit_up", "limit_down", "has_limit", "can_buy_open", "can_sell_open"):
        checks[f"rules_{col}_exact"] = bool(np.array_equal(a["security_rules"][col].to_numpy(), b["security_rules"][col].to_numpy()))
    checks["exposures_market_cap_exact"] = bool(
        np.array_equal(a["exposures"]["market_cap"].to_numpy(), b["exposures"]["market_cap"].to_numpy())
    )
    checks["dates_symbols_exact"] = bool(
        np.array_equal(a["bars"]["date"].to_numpy(), b["bars"]["date"].to_numpy())
        and np.array_equal(a["bars"]["symbol"].to_numpy(), b["bars"]["symbol"].to_numpy())
    )
    checks["all_ok"] = all(checks.values())
    return checks


# ---------------------------------------------------------------------------
# Zero-vol / low-price / limit-rule diagnostics
# ---------------------------------------------------------------------------

def zero_return_windows(close: np.ndarray, window: int) -> np.ndarray:
    """Boolean [n-window, m]: all window close-to-close returns are zero.

    Result row k covers closes k..k+window (so it ends at close index
    k+window). window=60 therefore needs 61 constant closes and window=61
    needs 62 constant closes.
    """
    a = np.asarray(close, dtype=float)
    if a.ndim != 2:
        raise ValueError("close must be a 2-D [date, symbol] array")
    if window < 1:
        raise ValueError("window must be >= 1")
    d = np.diff(a, axis=0)
    z = (d == 0).astype(np.int32)
    cs = np.cumsum(np.vstack([np.zeros((1, z.shape[1]), dtype=np.int32), z]), axis=0)
    return (cs[window:] - cs[:-window]) == window


def flat_runs(
    close: np.ndarray,
    dates: pd.DatetimeIndex,
    symbols: Sequence[str],
    *,
    min_len: int = 60,
) -> list[dict[str, Any]]:
    """Runs of consecutive equal closes with length >= min_len."""
    out: list[dict[str, Any]] = []
    for j, sym in enumerate(symbols):
        col = close[:, j]
        start = 0
        for i in range(1, len(col) + 1):
            if i == len(col) or col[i] != col[start]:
                length = i - start
                if length >= int(min_len):
                    out.append({
                        "symbol": str(sym),
                        "start_date": pd.Timestamp(dates[start]).strftime("%Y-%m-%d"),
                        "end_date": pd.Timestamp(dates[i - 1]).strftime("%Y-%m-%d"),
                        "n_closes": int(length),
                        "close": float(col[start]),
                        "start_idx": int(start),
                        "end_idx": int(i - 1),
                    })
                start = i
    return out


def run_lengths(values: Sequence[float]) -> list[tuple[int, int, int, float]]:
    """All (start_idx, end_idx, length, value) constant runs."""
    out: list[tuple[int, int, int, float]] = []
    if not values:
        return out
    start = 0
    for i in range(1, len(values) + 1):
        if i == len(values) or values[i] != values[start]:
            out.append((start, i - 1, i - start, float(values[start])))
            start = i
    return out


def low_price_stats(close: np.ndarray) -> dict[str, Any]:
    a = np.asarray(close, dtype=float)
    out: dict[str, Any] = {"n_cells": int(a.size), "close_min": float(a.min()), "close_max": float(a.max())}
    for t in (0.01, 0.05, 0.10, 0.20, 0.50, 1.00):
        n = int((a <= t + 1e-12).sum())
        out[f"close_le_{t:.2f}_n"] = n
        out[f"close_le_{t:.2f}_share"] = float(n / a.size)
    for v in (0.01, 0.03, 0.04, 0.05, 0.10):
        n = int((np.abs(a - v) <= 1e-12).sum())
        out[f"close_eq_{v:.2f}_n"] = n
        out[f"close_eq_{v:.2f}_share"] = float(n / a.size)
    return out


def daily_zero_return_stats(close: np.ndarray) -> dict[str, dict[str, int]]:
    prev = close[:-1]
    cur = close[1:]
    zero = cur == prev
    masks = {
        "all": np.ones_like(zero, dtype=bool),
        "prev_le_0_10": prev <= 0.10,
        "prev_gt_0_10_le_1": (prev > 0.10) & (prev <= 1.0),
        "prev_gt_1": prev > 1.0,
    }
    out: dict[str, dict[str, int]] = {}
    for name, mask in masks.items():
        out[name] = {"n": int(mask.sum()), "n_zero": int((zero & mask).sum())}
    return out


def limit_block_stats(bars: pd.DataFrame, rules: pd.DataFrame, close: np.ndarray) -> dict[str, Any]:
    same_order = bool(
        np.array_equal(bars["date"].to_numpy(), rules["date"].to_numpy())
        and np.array_equal(bars["symbol"].to_numpy(), rules["symbol"].to_numpy())
    )
    if same_order:
        can_buy = rules["can_buy_open"].to_numpy(dtype=bool)
        can_sell = rules["can_sell_open"].to_numpy(dtype=bool)
    else:
        merged = bars[["date", "symbol", "close"]].merge(
            rules[["date", "symbol", "can_buy_open", "can_sell_open"]], on=["date", "symbol"], how="left", validate="one_to_one"
        )
        can_buy = merged["can_buy_open"].to_numpy(dtype=bool)
        can_sell = merged["can_sell_open"].to_numpy(dtype=bool)
    flat_close = np.asarray(close, dtype=float).ravel()
    buy_bad = ~can_buy
    sell_bad = ~can_sell
    low = flat_close <= 0.10 + 1e-12
    very_low = flat_close <= 0.05 + 1e-12
    out: dict[str, Any] = {
        "n_rows": int(flat_close.size),
        "buy_blocked": int(buy_bad.sum()),
        "sell_blocked": int(sell_bad.sum()),
        "both_blocked": int((buy_bad & sell_bad).sum()),
        "buy_blocked_share": float(buy_bad.mean()),
        "sell_blocked_share": float(sell_bad.mean()),
        "low_rows": int(low.sum()),
        "low_buy_blocked": int((buy_bad & low).sum()),
        "low_sell_blocked": int((sell_bad & low).sum()),
        "low_both_blocked": int((buy_bad & sell_bad & low).sum()),
        "low_buy_blocked_share_of_low": float((buy_bad & low).sum() / low.sum()) if low.sum() else None,
        "low_sell_blocked_share_of_low": float((sell_bad & low).sum() / low.sum()) if low.sum() else None,
        "very_low_rows": int(very_low.sum()),
        "very_low_buy_blocked": int((buy_bad & very_low).sum()),
        "very_low_sell_blocked": int((sell_bad & very_low).sum()),
    }
    return out


def zero_vol_at_signal_dates(
    close: np.ndarray,
    dates: pd.DatetimeIndex,
    symbols: Sequence[str],
    members: pd.DataFrame,
    signal_dates: Sequence[pd.Timestamp],
) -> list[dict[str, Any]]:
    """Member names whose E1 trailing-60-return window is exactly zero.

    E1 uses history strictly before the signal date: 60 returns from 61 closes
    ending on the trading day before the signal. const62 additionally includes
    the signal-day close (62 constant closes).
    """
    posmap = {pd.Timestamp(d): i for i, d in enumerate(dates)}
    rows: list[dict[str, Any]] = []
    for sd in signal_dates:
        sd = pd.Timestamp(sd)
        pos = posmap.get(sd)
        if pos is None or pos < 61:
            continue
        active = members.loc[
            (members["in_date"] <= sd) & (members["out_date"].isna() | (sd < members["out_date"])),
            "symbol",
        ].astype(str).tolist()
        for sym in active:
            j = symbols.index(sym) if sym in symbols else None
            if j is None:
                continue
            w61 = close[pos - 61 : pos, j]  # 61 closes -> 60 returns before signal
            w62 = close[pos - 61 : pos + 1, j]  # 62 closes including signal day
            if np.all(w61 == w61[0]):
                rets = close[pos - 60 : pos, j] / close[pos - 61 : pos - 1, j] - 1.0
                rows.append({
                    "signal_date": sd.strftime("%Y-%m-%d"),
                    "symbol": sym,
                    "close_pre_signal": float(close[pos - 1, j]),
                    "close_signal_day": float(close[pos, j]),
                    "n_zero_returns_60": 60,
                    "window_std_60": float(np.std(rets, ddof=1)),
                    "const62_including_signal": bool(np.all(w62 == w62[0])),
                    "window_start_date": pd.Timestamp(dates[pos - 61]).strftime("%Y-%m-%d"),
                    "window_end_date": pd.Timestamp(dates[pos]).strftime("%Y-%m-%d"),
                })
    return rows


def _members_at(members: pd.DataFrame, symbol_list: Sequence[str], sd: pd.Timestamp) -> list[str]:
    active = set(
        members.loc[(members["in_date"] <= sd) & (members["out_date"].isna() | (sd < members["out_date"])), "symbol"]
        .astype(str)
        .tolist()
    )
    return [s for s in symbol_list if s in active]

# ---------------------------------------------------------------------------
# 50-seed market stats worker
# ---------------------------------------------------------------------------

def _stats_task(task: dict[str, Any]) -> dict[str, Any]:
    seed = int(task["seed"])
    cfg_path = str(task["cfg_path"])
    signal_dates = [pd.Timestamp(x) for x in task["signal_dates"]]
    cfg = load_config(cfg_path)
    dates = _config_dates(cfg)
    t0 = time.perf_counter()
    base, meta = _build_tables(dates, seed, pd.Timestamp(cfg["data_end"]))
    symbols = [str(s) for s in meta["symbols"]]
    paths = vol_regime_price_paths(base, meta, seed, floor=0.01)

    orig_open, orig_close = apply_price_precision(paths["open"], paths["close"], decimals=2, floor=0.01)
    hp_open, hp_close = apply_price_precision(paths["open"], paths["close"], decimals=None, floor=0.01)
    hp4_open, hp4_close = apply_price_precision(paths["open"], paths["close"], decimals=4, floor=0.01)
    hp6_open, hp6_close = apply_price_precision(paths["open"], paths["close"], decimals=6, floor=0.01)

    bm, _ = build_market(cfg, seed, "vol_regime")
    orig_rep = rebuild_tables_with_prices(base, meta, orig_open, orig_close, rule_round=2, mcap_round=2)
    validation = compare_market_tables(orig_rep, bm)
    orig_tables = bm
    hp_tables = rebuild_tables_with_prices(base, meta, hp_open, hp_close, rule_round=None, mcap_round=None)

    # ---- original-market stats
    close_o = orig_tables["bars"].pivot(index="date", columns="symbol", values="close").reindex(index=dates, columns=symbols).to_numpy(dtype=float)
    open_o = orig_tables["bars"].pivot(index="date", columns="symbol", values="open").reindex(index=dates, columns=symbols).to_numpy(dtype=float)
    close_h = hp_tables["bars"].pivot(index="date", columns="symbol", values="close").reindex(index=dates, columns=symbols).to_numpy(dtype=float)

    zero60_o = zero_return_windows(close_o, 60)
    zero61_o = zero_return_windows(close_o, 61)
    zero60_h = zero_return_windows(close_h, 60)
    zero61_h = zero_return_windows(close_h, 61)
    zero60_h4 = zero_return_windows(hp4_close, 60)
    zero61_h4 = zero_return_windows(hp4_close, 61)
    zero60_h6 = zero_return_windows(hp6_close, 60)
    zero61_h6 = zero_return_windows(hp6_close, 61)

    low_o = low_price_stats(close_o)
    low_h = low_price_stats(close_h)
    dzero_o = daily_zero_return_stats(close_o)
    dzero_h = daily_zero_return_stats(close_h)
    lim_o = limit_block_stats(orig_tables["bars"], orig_tables["security_rules"], close_o)
    lim_h = limit_block_stats(hp_tables["bars"], hp_tables["security_rules"], close_h)

    runs_o = flat_runs(close_o, dates, symbols, min_len=60)
    zero60_price_counts: dict[str, int] = {}
    for r in runs_o:
        if r["n_closes"] >= 61:
            key = f"{r['close']:.2f}"
            zero60_price_counts[key] = zero60_price_counts.get(key, 0) + (r["n_closes"] - 60)
    assert sum(zero60_price_counts.values()) == int(zero60_o.sum()), (
        f"zero60 run-accounting mismatch seed {seed}: {sum(zero60_price_counts.values())} vs {int(zero60_o.sum())}"
    )

    at_risk_o = zero_vol_at_signal_dates(close_o, dates, symbols, base["members"], signal_dates)
    at_risk_h = zero_vol_at_signal_dates(close_h, dates, symbols, base["members"], signal_dates)

    posmap = {pd.Timestamp(d): i for i, d in enumerate(dates)}
    sig_total = 0
    sig_le_010 = 0
    sig_eq_005 = 0
    sig_le_005 = 0
    for sd in signal_dates:
        pos = posmap.get(pd.Timestamp(sd))
        if pos is None:
            continue
        active = _members_at(base["members"], symbols, pd.Timestamp(sd))
        for sym in active:
            j = symbols.index(sym)
            px = close_o[pos, j]
            sig_total += 1
            sig_le_010 += int(px <= 0.10 + 1e-12)
            sig_eq_005 += int(abs(px - 0.05) <= 1e-12)
            sig_le_005 += int(px <= 0.05 + 1e-12)

    dev_mask = (dates >= pd.Timestamp("2020-01-31")) & (dates <= pd.Timestamp("2024-12-31"))
    dev_close = close_o[dev_mask]

    # low close distribution in cents (0.01..0.20) for the pooled table
    cents = np.rint(close_o.ravel() * 100.0).astype(np.int64)
    cents = cents[(cents >= 1) & (cents <= 20)]
    low_counts = {str(k): int(v) for k, v in zip(*np.unique(cents, return_counts=True))}

    longest = max(runs_o, key=lambda r: r["n_closes"]) if runs_o else None

    row: dict[str, Any] = {
        "seed": seed,
        "replication_exact": bool(validation["all_ok"]),
        "n_dates": int(len(dates)),
        "n_symbols": int(len(symbols)),
    }
    for key, val in low_o.items():
        row[f"orig_{key}"] = val
    for key, val in low_h.items():
        row[f"hp_{key}"] = val
    row.update({
        "orig_zero60_windows": int(zero60_o.sum()),
        "orig_zero61_windows": int(zero61_o.sum()),
        "orig_zero60_symbols": int((zero60_o.sum(axis=0) > 0).sum()),
        "orig_zero61_symbols": int((zero61_o.sum(axis=0) > 0).sum()),
        "orig_at_risk_signal_rows": int(len(at_risk_o)),
        "orig_at_risk_signal_dates": int(len({r["signal_date"] for r in at_risk_o})),
        "orig_at_risk_symbols": int(len({r["symbol"] for r in at_risk_o})),
        "orig_flat_runs_ge60": int(len(runs_o)),
        "orig_longest_flat_run": int(longest["n_closes"]) if longest else 0,
        "orig_longest_flat_symbol": longest["symbol"] if longest else "",
        "orig_longest_flat_price": longest["close"] if longest else np.nan,
        "orig_longest_flat_start": longest["start_date"] if longest else "",
        "orig_longest_flat_end": longest["end_date"] if longest else "",
        "orig_daily_zero_return_share": float(dzero_o["all"]["n_zero"] / dzero_o["all"]["n"]),
        "orig_daily_zero_return_share_prev_le_0_10": float(dzero_o["prev_le_0_10"]["n_zero"] / dzero_o["prev_le_0_10"]["n"]) if dzero_o["prev_le_0_10"]["n"] else np.nan,
        "orig_daily_zero_return_share_prev_gt_1": float(dzero_o["prev_gt_1"]["n_zero"] / dzero_o["prev_gt_1"]["n"]),
        "orig_daily_returns": int(dzero_o["all"]["n"]),
        "orig_daily_zero_returns": int(dzero_o["all"]["n_zero"]),
        "hp_zero60_windows": int(zero60_h.sum()),
        "hp_zero61_windows": int(zero61_h.sum()),
        "hp_zero60_symbols": int((zero60_h.sum(axis=0) > 0).sum()),
        "hp_zero61_symbols": int((zero61_h.sum(axis=0) > 0).sum()),
        "hp_at_risk_signal_rows": int(len(at_risk_h)),
        "hp_daily_zero_return_share": float(dzero_h["all"]["n_zero"] / dzero_h["all"]["n"]),
        "hp_daily_zero_return_share_prev_le_0_10": float(dzero_h["prev_le_0_10"]["n_zero"] / dzero_h["prev_le_0_10"]["n"]) if dzero_h["prev_le_0_10"]["n"] else np.nan,
        "hp_daily_zero_return_share_prev_gt_1": float(dzero_h["prev_gt_1"]["n_zero"] / dzero_h["prev_gt_1"]["n"]),
        "hp4_zero60_windows": int(zero60_h4.sum()),
        "hp4_zero61_windows": int(zero61_h4.sum()),
        "hp4_zero60_symbols": int((zero60_h4.sum(axis=0) > 0).sum()),
        "hp6_zero60_windows": int(zero60_h6.sum()),
        "hp6_zero61_windows": int(zero61_h6.sum()),
        "hp6_zero60_symbols": int((zero60_h6.sum(axis=0) > 0).sum()),
        "orig_dev_close_le_0_10_share": float((dev_close <= 0.10 + 1e-12).mean()),
        "orig_dev_close_eq_0_05_share": float((np.abs(dev_close - 0.05) <= 1e-12).mean()),
        "orig_signal_member_cells": int(sig_total),
        "orig_signal_member_close_le_0_10": int(sig_le_010),
        "orig_signal_member_close_eq_0_05": int(sig_eq_005),
        "orig_signal_member_close_le_0_05": int(sig_le_005),
        "orig_min_close_unrounded": float(paths["close"].min()),
        "orig_min_close_2dp": float(orig_close.min()),
        "orig_min_close_4dp": float(hp4_close.min()),
        "orig_min_close_6dp": float(hp6_close.min()),
        "orig_floor_hits_unrounded": int((paths["close"] <= 0.01 + 1e-12).sum()),
    })
    for key, val in lim_o.items():
        row[f"orig_limit_{key}"] = val
    for key, val in lim_h.items():
        row[f"hp_limit_{key}"] = val

    details: dict[str, Any] = {
        "seed": seed,
        "flat_runs": runs_o,
        "at_risk_original": at_risk_o,
        "at_risk_hp": at_risk_h,
        "low_close_counts": low_counts,
        "zero60_price_counts": zero60_price_counts,
        "validation": validation,
        "zero60_symbol_counts_orig": {str(s): int(v) for s, v in zip(symbols, zero60_o.sum(axis=0)) if v > 0},
        "daily_zero_original": dzero_o,
        "daily_zero_hp": dzero_h,
    }

    if seed == FOCUS_SEED:
        j = symbols.index(FOCUS_SYMBOL)
        pos = posmap[pd.Timestamp(FOCUS_DATE)]
        w62_dates = [pd.Timestamp(d).strftime("%Y-%m-%d") for d in dates[pos - 61 : pos + 1]]
        w62_o = close_o[pos - 61 : pos + 1, j]
        w62_h = close_h[pos - 61 : pos + 1, j]
        w62_open_o = open_o[pos - 61 : pos + 1, j]
        w62_open_h = hp_open[pos - 61 : pos + 1, j]
        rets_o = close_o[pos - 60 : pos, j] / close_o[pos - 61 : pos - 1, j] - 1.0
        rets_h = close_h[pos - 60 : pos, j] / close_h[pos - 61 : pos - 1, j] - 1.0
        rules_s = orig_tables["security_rules"]
        rules_hp = hp_tables["security_rules"]
        bars_s = orig_tables["bars"]
        mask_s = (bars_s["symbol"] == FOCUS_SYMBOL).to_numpy()
        b_sym = bars_s.loc[mask_s, ["date", "open", "close"]].reset_index(drop=True)
        r_sym = rules_s.loc[mask_s, ["date", "limit_up", "limit_down", "can_buy_open", "can_sell_open"]].reset_index(drop=True)
        r_hp_sym = rules_hp.loc[mask_s, ["date", "limit_up", "limit_down", "can_buy_open", "can_sell_open"]].reset_index(drop=True)
        sim_runs = run_lengths(close_o[:, j].tolist())
        flat_runs_sim = [
            {
                "start_date": pd.Timestamp(dates[a]).strftime("%Y-%m-%d"),
                "end_date": pd.Timestamp(dates[b]).strftime("%Y-%m-%d"),
                "n_closes": int(L),
                "close": float(v),
                "start_idx": int(a),
                "end_idx": int(b),
            }
            for a, b, L, v in sim_runs
            if L >= 2
        ]
        date_to_pos = {pd.Timestamp(d): i for i, d in enumerate(dates)}
        p_sig = date_to_pos[pd.Timestamp(FOCUS_DATE)]
        p_entry = date_to_pos[pd.Timestamp("2024-07-01")]
        runs005 = [r for r in flat_runs_sim if abs(r["close"] - 0.05) <= 1e-12]
        run005_at_signal = [r for r in runs005 if r["start_idx"] <= p_sig <= r["end_idx"]]
        close_sym = close_o[:, j]
        sell_block_005 = int(((np.abs(close_sym - 0.05) <= 1e-12) & (~r_sym["can_sell_open"].to_numpy(dtype=bool))).sum())
        buy_block_005 = int(((np.abs(close_sym - 0.05) <= 1e-12) & (~r_sym["can_buy_open"].to_numpy(dtype=bool))).sum())
        event_mask = (b_sym["date"] >= pd.Timestamp("2024-06-28")) & (b_sym["date"] <= pd.Timestamp("2024-07-31"))
        sell_block_event = int((~r_sym.loc[event_mask, "can_sell_open"].to_numpy(dtype=bool)).sum())
        details["sim0049"] = {
            "symbol": FOCUS_SYMBOL,
            "signal_date": FOCUS_DATE,
            "pos": int(pos),
            "dates_62": w62_dates,
            "close_62_rounded": [float(x) for x in w62_o],
            "close_62_unrounded": [float(x) for x in w62_h],
            "open_62_rounded": [float(x) for x in w62_open_o],
            "open_62_unrounded": [float(x) for x in w62_open_h],
            "n_unique_62_rounded": int(len(np.unique(w62_o))),
            "n_unique_62_unrounded": int(len(np.unique(w62_h))),
            "close_62_unrounded_min": float(w62_h.min()),
            "close_62_unrounded_max": float(w62_h.max()),
            "close_62_unrounded_std": float(np.std(w62_h, ddof=1)),
            "rets60_rounded_std": float(np.std(rets_o, ddof=1)),
            "rets60_unrounded_std": float(np.std(rets_h, ddof=1)),
            "rets60_rounded_nzero": int((rets_o == 0).sum()),
            "rets60_unrounded_nzero": int((rets_h == 0).sum()),
            "flat_runs_ge2": flat_runs_sim,
            "runs_005": runs005,
            "run_005_at_signal": run005_at_signal[0] if run005_at_signal else None,
            "sell_blocked_days_at_0_05": sell_block_005,
            "buy_blocked_days_at_0_05": buy_block_005,
            "sell_blocked_days_2024_06_28_to_07_31": sell_block_event,
            "entry_date_2024_07_01": {
                "open": float(b_sym.loc[p_entry, "open"]),
                "close": float(b_sym.loc[p_entry, "close"]),
                "limit_up": float(r_sym.loc[p_entry, "limit_up"]),
                "limit_down": float(r_sym.loc[p_entry, "limit_down"]),
                "can_buy_open": bool(r_sym.loc[p_entry, "can_buy_open"]),
                "can_sell_open": bool(r_sym.loc[p_entry, "can_sell_open"]),
            },
            "hp_entry_date_2024_07_01": {
                "open": float(hp_open[p_entry, j]),
                "close": float(close_h[p_entry, j]),
                "limit_down": float(r_hp_sym.loc[p_entry, "limit_down"]),
                "can_sell_open": bool(r_hp_sym.loc[p_entry, "can_sell_open"]),
            },
            "hp_sell_blocked_days_full": int((~r_hp_sym["can_sell_open"].to_numpy(dtype=bool)).sum()),
            "orig_sell_blocked_days_full": int((~r_sym["can_sell_open"].to_numpy(dtype=bool)).sum()),
            "price_path": None,
        }
        start = pd.Timestamp("2023-10-01")
        end = pd.Timestamp("2025-08-31")
        pm = (dates >= start) & (dates <= end)
        ret_o = np.r_[np.nan, close_o[1:, j] / close_o[:-1, j] - 1.0]
        ret_h = np.r_[np.nan, close_h[1:, j] / close_h[:-1, j] - 1.0]
        path_df = pd.DataFrame({
            "date": [pd.Timestamp(d).strftime("%Y-%m-%d") for d in dates[pm]],
            "open": open_o[pm, j],
            "close": close_o[pm, j],
            "unrounded_open": hp_open[pm, j],
            "unrounded_close": close_h[pm, j],
            "return_rounded": ret_o[pm],
            "return_unrounded": ret_h[pm],
            "limit_up": r_sym.loc[pm, "limit_up"].to_numpy(),
            "limit_down": r_sym.loc[pm, "limit_down"].to_numpy(),
            "can_buy_open": r_sym.loc[pm, "can_buy_open"].to_numpy(),
            "can_sell_open": r_sym.loc[pm, "can_sell_open"].to_numpy(),
            "hp_limit_up": r_hp_sym.loc[pm, "limit_up"].to_numpy(),
            "hp_limit_down": r_hp_sym.loc[pm, "limit_down"].to_numpy(),
            "hp_can_buy_open": r_hp_sym.loc[pm, "can_buy_open"].to_numpy(),
            "hp_can_sell_open": r_hp_sym.loc[pm, "can_sell_open"].to_numpy(),
            "in_62close_window": (dates[pm] >= pd.Timestamp(w62_dates[0])) & (dates[pm] <= pd.Timestamp(w62_dates[-1])),
            "in_005_run": (dates[pm] >= pd.Timestamp(run005_at_signal[0]["start_date"])) & (dates[pm] <= pd.Timestamp(run005_at_signal[0]["end_date"])) if run005_at_signal else False,
        })
        details["sim0049"]["price_path"] = path_df
        details["sim0049_flat_runs_ge60"] = [r for r in flat_runs_sim if r["n_closes"] >= 60]

    row["wall_s"] = float(time.perf_counter() - t0)
    return {"seed": seed, "row": row, "details": details}


# ---------------------------------------------------------------------------
# Stage: raw audit + market stats
# ---------------------------------------------------------------------------

def stage_raw_audit(out_dir: Path) -> dict[str, Any]:
    records, hashes = load_raw_records()
    audit = audit_frame_from_raw(records)
    by_seed, overall = summarize_fallbacks(audit)
    _write_csv(audit, out_dir / "raw_weight_audit_50seeds.csv")
    _write_csv(by_seed, out_dir / "raw_fallback_by_seed_mode.csv")
    _write_json(overall, out_dir / "raw_fallback_summary.json")
    _copy_to_tables(out_dir / "raw_fallback_by_seed_mode.csv", "p2_price_fallback_by_seed_mode.csv")
    rows = []
    for label, key in (("E1_inverse_vol", "E1_inverse_vol"), ("E2_min_variance", "E2_min_variance")):
        s = overall[key]
        rows.append({
            "strategy": label,
            "n_seeds": overall["n_seeds"],
            "n_rebalances": s["n_rebalances"],
            "n_fallback": s["n_fallback"],
            "fallback_rate_per_rebalance": s["fallback_rate_per_rebalance"],
            "n_seeds_with_fallback": s["n_seeds_with_fallback"],
            "seed_fallback_rate": s["seed_fallback_rate"],
            "fallback_reasons": "; ".join(f"{k} x{v}" for k, v in s["fallback_reason_counts"].items()),
            "used_modes": "; ".join(f"{k} x{v}" for k, v in s["used_mode_counts"].items()),
        })
    _write_csv(pd.DataFrame(rows), out_dir / "raw_fallback_summary.csv")
    _copy_to_tables(out_dir / "raw_fallback_summary.csv", "p2_price_fallback_summary.csv")
    sds = sorted({
        str(r["signal_date"])[:10]
        for d in records.values()
        for r in d["weight_audit"]
        if r.get("mode") == "inverse_vol"
    })
    return {
        "records": records,
        "hashes": hashes,
        "audit": audit,
        "fallback_by_seed": by_seed,
        "fallback_overall": overall,
        "signal_dates": sds,
        "raw_weight_audit_csv_note": "runs/phase2_minvar/weight_audit.csv contains only min_variance rows (2,900); raw JSON contains both E1 and E2 (5,800).",
    }


def stage_market_stats(ctx: dict[str, Any], workers: int = 4) -> dict[str, Any]:
    out_dir = OUT_DIR
    sds = ctx["signal_dates"]
    assert len(sds) == 58, f"expected 58 signal dates, got {len(sds)}"
    tasks = [{"seed": seed, "cfg_path": str(CONFIG_PATH), "signal_dates": sds} for seed in SEEDS]
    results: list[dict[str, Any]] = []
    t0 = time.perf_counter()
    if workers <= 1:
        for i, task in enumerate(tasks, 1):
            res = _stats_task(task)
            results.append(res)
            print(f"[stats] {i}/{len(tasks)} seed={res['seed']} wall={res['row']['wall_s']:.1f}s", flush=True)
    else:
        with ProcessPoolExecutor(max_workers=int(workers)) as ex:
            futs = [ex.submit(_stats_task, task) for task in tasks]
            for i, fut in enumerate(as_completed(futs), 1):
                res = fut.result()
                results.append(res)
                print(f"[stats] {i}/{len(tasks)} seed={res['seed']} wall={res['row']['wall_s']:.1f}s", flush=True)
    results.sort(key=lambda x: x["seed"])
    rows = [r["row"] for r in results]
    details = [r["details"] for r in results]
    df = pd.DataFrame(rows).sort_values("seed").reset_index(drop=True)
    _write_csv(df, out_dir / "seed_market_stats_50seeds.csv")

    total_cells = int(df["orig_n_cells"].sum())
    low_counts: dict[int, int] = {}
    for d in details:
        for k, v in d["low_close_counts"].items():
            low_counts[int(k)] = low_counts.get(int(k), 0) + int(v)
    low_rows = []
    for cent in range(1, 21):
        n = int(low_counts.get(cent, 0))
        low_rows.append({
            "close": cent / 100.0,
            "cells": n,
            "share_of_all_stock_days": n / total_cells if total_cells else None,
            "share_of_close_le_0_20_cells": n / sum(low_counts.values()) if sum(low_counts.values()) else None,
        })
    low_dist = pd.DataFrame(low_rows)
    _write_csv(low_dist, out_dir / "low_price_distribution_pooled.csv")
    _copy_to_tables(out_dir / "low_price_distribution_pooled.csv", "p2_price_low_price_distribution.csv")

    th_rows = []
    for t in (0.01, 0.05, 0.10, 0.20, 0.50, 1.00):
        shares = df[f"orig_close_le_{t:.2f}_share"]
        n = int(df[f"orig_close_le_{t:.2f}_n"].sum())
        th_rows.append({
            "rule": f"close <= {t:.2f}",
            "pooled_cells": n,
            "pooled_share": n / total_cells if total_cells else None,
            "mean_seed_share": float(shares.mean()),
            "median_seed_share": float(shares.median()),
            "min_seed_share": float(shares.min()),
            "max_seed_share": float(shares.max()),
            "seeds_nonzero": int((shares > 0).sum()),
        })
    for v in (0.01, 0.03, 0.04, 0.05, 0.10):
        shares = df[f"orig_close_eq_{v:.2f}_share"]
        n = int(df[f"orig_close_eq_{v:.2f}_n"].sum())
        th_rows.append({
            "rule": f"close == {v:.2f}",
            "pooled_cells": n,
            "pooled_share": n / total_cells if total_cells else None,
            "mean_seed_share": float(shares.mean()),
            "median_seed_share": float(shares.median()),
            "min_seed_share": float(shares.min()),
            "max_seed_share": float(shares.max()),
            "seeds_nonzero": int((shares > 0).sum()),
        })
    th_df = pd.DataFrame(th_rows)
    _write_csv(th_df, out_dir / "low_price_threshold_summary.csv")
    _copy_to_tables(out_dir / "low_price_threshold_summary.csv", "p2_price_low_price_thresholds.csv")

    zv_rows = []
    specs = [
        ("original_2dp", "60 zero returns / 61 constant closes", df["orig_zero60_windows"], df["orig_zero60_symbols"], df["orig_at_risk_signal_rows"]),
        ("original_2dp", "61 zero returns / 62 constant closes", df["orig_zero61_windows"], df["orig_zero61_symbols"], df["orig_at_risk_signal_rows"]),
        ("hp_unrounded", "60 zero returns / 61 constant closes", df["hp_zero60_windows"], df["hp_zero60_symbols"], df["hp_at_risk_signal_rows"]),
        ("hp_unrounded", "61 zero returns / 62 constant closes", df["hp_zero61_windows"], df["hp_zero61_symbols"], df["hp_at_risk_signal_rows"]),
        ("hp_4dp", "60 zero returns / 61 constant closes", df["hp4_zero60_windows"], df["hp4_zero60_symbols"], pd.Series(0, index=df.index)),
        ("hp_4dp", "61 zero returns / 62 constant closes", df["hp4_zero61_windows"], pd.Series(0, index=df.index), pd.Series(0, index=df.index)),
        ("hp_6dp", "60 zero returns / 61 constant closes", df["hp6_zero60_windows"], df["hp6_zero60_symbols"], pd.Series(0, index=df.index)),
        ("hp_6dp", "61 zero returns / 62 constant closes", df["hp6_zero61_windows"], pd.Series(0, index=df.index), pd.Series(0, index=df.index)),
    ]
    for variant, definition, counts, symbols, at_risk in specs:
        total = int(counts.sum())
        zv_rows.append({
            "variant": variant,
            "definition": definition,
            "total_windows": total,
            "seeds_with_any": int((counts > 0).sum()),
            "max_symbols_in_a_seed": int(symbols.max()) if len(symbols) else 0,
            "max_windows_in_a_seed": int(counts.max()) if len(counts) else 0,
            "seed_with_max_windows": int(df.loc[counts.idxmax(), "seed"]) if total > 0 else None,
            "at_risk_signal_rows": int(at_risk.sum()),
        })
    zv_df = pd.DataFrame(zv_rows)
    _write_csv(zv_df, out_dir / "zero_vol_window_summary.csv")
    _copy_to_tables(out_dir / "zero_vol_window_summary.csv", "p2_price_zero_vol_windows.csv")

    zprice: dict[str, int] = {}
    for d in details:
        for k, v in d["zero60_price_counts"].items():
            zprice[k] = zprice.get(k, 0) + int(v)
    zprice_df = pd.DataFrame([{"close": float(k), "zero60_windows": int(v)} for k, v in sorted(zprice.items(), key=lambda kv: float(kv[0]))])
    zprice_df["share_of_all_zero60_windows"] = zprice_df["zero60_windows"] / zprice_df["zero60_windows"].sum() if len(zprice_df) else None
    _write_csv(zprice_df, out_dir / "zero_vol_windows_by_price.csv")

    run_rows = []
    for d in details:
        for r in d["flat_runs"]:
            run_rows.append({"seed": d["seed"], **r})
    runs_df = pd.DataFrame(run_rows).sort_values(["n_closes", "seed"], ascending=[False, True]).reset_index(drop=True) if run_rows else pd.DataFrame(columns=["seed", "symbol", "start_date", "end_date", "n_closes", "close", "start_idx", "end_idx"])
    _write_csv(runs_df, out_dir / "zero_vol_flat_runs_ge60.csv")
    _copy_to_tables(out_dir / "zero_vol_flat_runs_ge60.csv", "p2_price_zero_vol_flat_runs.csv")

    at_risk_rows = []
    for d in details:
        for r in d["at_risk_original"]:
            at_risk_rows.append({"seed": d["seed"], "variant": "original_2dp", **r})
        for r in d["at_risk_hp"]:
            at_risk_rows.append({"seed": d["seed"], "variant": "hp_unrounded", **r})
    at_risk_df = pd.DataFrame(at_risk_rows)
    _write_csv(at_risk_df, out_dir / "zero_vol_at_risk_signal_rows.csv")
    _copy_to_tables(out_dir / "zero_vol_at_risk_signal_rows.csv", "p2_price_zero_vol_at_risk.csv")

    bucket_rows = []
    for variant, key in (("original_2dp", "daily_zero_original"), ("hp_unrounded", "daily_zero_hp")):
        for bucket in ("all", "prev_le_0_10", "prev_gt_0_10_le_1", "prev_gt_1"):
            n = sum(int(d[key][bucket]["n"]) for d in details)
            nz = sum(int(d[key][bucket]["n_zero"]) for d in details)
            bucket_rows.append({"variant": variant, "price_bucket": bucket, "n_returns": n, "n_zero_returns": nz, "zero_return_share": nz / n if n else None})
    bucket_df = pd.DataFrame(bucket_rows)
    _write_csv(bucket_df, out_dir / "daily_zero_return_by_price_bucket.csv")
    _copy_to_tables(out_dir / "daily_zero_return_by_price_bucket.csv", "p2_price_daily_zero_return_by_price.csv")

    lim_rows = []
    for variant, prefix in (("original_2dp", "orig_limit_"), ("hp_unrounded", "hp_limit_")):
        all_rows = int(df[f"{prefix}n_rows"].sum())
        low_rows_n = int(df[f"{prefix}low_rows"].sum())
        buy_b = int(df[f"{prefix}buy_blocked"].sum())
        sell_b = int(df[f"{prefix}sell_blocked"].sum())
        low_buy_b = int(df[f"{prefix}low_buy_blocked"].sum())
        low_sell_b = int(df[f"{prefix}low_sell_blocked"].sum())
        lim_rows.append({
            "variant": variant,
            "n_rows": all_rows,
            "buy_blocked": buy_b,
            "sell_blocked": sell_b,
            "buy_blocked_share": buy_b / all_rows if all_rows else None,
            "sell_blocked_share": sell_b / all_rows if all_rows else None,
            "low_rows": low_rows_n,
            "low_buy_blocked": low_buy_b,
            "low_sell_blocked": low_sell_b,
            "low_buy_blocked_share_of_low": low_buy_b / low_rows_n if low_rows_n else None,
            "low_sell_blocked_share_of_low": low_sell_b / low_rows_n if low_rows_n else None,
            "seeds_with_low_rows": int((df[f"{prefix}low_rows"] > 0).sum()),
            "seeds_with_low_buy_blocks": int((df[f"{prefix}low_buy_blocked"] > 0).sum()),
            "seeds_with_low_sell_blocks": int((df[f"{prefix}low_sell_blocked"] > 0).sum()),
        })
    lim_df = pd.DataFrame(lim_rows)
    _write_csv(lim_df, out_dir / "limit_block_summary_50seeds.csv")
    _copy_to_tables(out_dir / "limit_block_summary_50seeds.csv", "p2_price_limit_blocks.csv")

    focus = next(d for d in details if d["seed"] == FOCUS_SEED)
    sim = focus["sim0049"]
    window_df = pd.DataFrame({
        "date": sim["dates_62"],
        "open_rounded": sim["open_62_rounded"],
        "close_rounded": sim["close_62_rounded"],
        "open_unrounded": sim["open_62_unrounded"],
        "close_unrounded": sim["close_62_unrounded"],
    })
    window_df["close_rounded_is_0_05"] = np.abs(window_df["close_rounded"] - 0.05) <= 1e-12
    window_df["close_unrounded_rounds_to_0_05"] = np.abs(np.round(window_df["close_unrounded"], 2) - 0.05) <= 1e-12
    _write_csv(window_df, out_dir / "seed2009_sim0049_62close_window.csv")
    _copy_to_tables(out_dir / "seed2009_sim0049_62close_window.csv", "p2_price_seed2009_62closes.csv")

    path_df = sim["price_path"]
    _write_csv(path_df, out_dir / "seed2009_sim0049_price_path.csv")
    _copy_to_tables(out_dir / "seed2009_sim0049_price_path.csv", "p2_price_seed2009_sim0049_path.csv")

    runs_sim = pd.DataFrame(sim["flat_runs_ge2"])
    _write_csv(runs_sim, out_dir / "seed2009_sim0049_flat_runs.csv")

    detail_summary = {k: v for k, v in sim.items() if k not in ("price_path", "close_62_rounded", "close_62_unrounded", "open_62_rounded", "open_62_unrounded", "dates_62", "flat_runs_ge2")}
    _write_json({"sim0049": detail_summary, "zero_vol_windows_by_price": zprice, "flat_runs_ge60": runs_df.to_dict("records")}, out_dir / "seed2009_sim0049_detail.json")

    summary = {
        "n_seeds": len(SEEDS),
        "n_dates": int(df["n_dates"].iloc[0]),
        "n_symbols": int(df["n_symbols"].iloc[0]),
        "total_stock_days": total_cells,
        "all_replications_exact": bool(df["replication_exact"].all()),
        "zero60_total_original": int(df["orig_zero60_windows"].sum()),
        "zero61_total_original": int(df["orig_zero61_windows"].sum()),
        "zero60_seeds_original": int((df["orig_zero60_windows"] > 0).sum()),
        "zero61_seeds_original": int((df["orig_zero61_windows"] > 0).sum()),
        "zero60_total_hp_unrounded": int(df["hp_zero60_windows"].sum()),
        "zero60_total_hp_4dp": int(df["hp4_zero60_windows"].sum()),
        "zero60_total_hp_6dp": int(df["hp6_zero60_windows"].sum()),
        "zero60_price_counts": zprice,
        "low_price_thresholds": th_df.to_dict("records"),
        "low_price_distribution": low_dist.to_dict("records"),
        "limit_blocks": lim_df.to_dict("records"),
        "flat_runs_ge60": runs_df.to_dict("records"),
        "at_risk_signal_rows": at_risk_df.to_dict("records"),
        "seed2009_sim0049": detail_summary,
        "focus_price_path_sha256": sha256_file(out_dir / "seed2009_sim0049_price_path.csv"),
        "wall_s": float(time.perf_counter() - t0),
    }
    _write_json(summary, out_dir / "market_stats_summary.json")
    return {"df": df, "details": details, "summary": summary, "low_dist": low_dist, "thresholds": th_df, "zero_vol": zv_df, "limit": lim_df}

# ---------------------------------------------------------------------------
# Pipeline replay on original / high-precision markets
# ---------------------------------------------------------------------------

def _target_sets(df: pd.DataFrame | None) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    if df is None or df.empty:
        return out
    t = df.copy()
    t["_sd"] = pd.to_datetime(t["signal_date"])
    t["_tw"] = pd.to_numeric(t["target_weight"], errors="coerce").fillna(0.0)
    for sd, g in t.groupby("_sd", sort=True):
        out[pd.Timestamp(sd).strftime("%Y-%m-%d")] = sorted(g.loc[g["_tw"] > 0, "symbol"].astype(str).tolist())
    return out


def _event_target_rows(targets: Mapping[str, pd.DataFrame], dates: Sequence[str]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for sid, df in targets.items():
        if df is None or df.empty:
            continue
        t = df.copy()
        t["_sd"] = pd.to_datetime(t["signal_date"]).dt.strftime("%Y-%m-%d")
        for ev in dates:
            g = t.loc[t["_sd"] == ev]
            if g.empty:
                continue
            for r in g.to_dict("records"):
                rows.append({
                    "strategy_id": sid,
                    "signal_date": ev,
                    "symbol": str(r.get("symbol")),
                    "rank": int(r["rank"]) if pd.notna(r.get("rank", np.nan)) else None,
                    "score": float(r["score"]) if pd.notna(r.get("score", np.nan)) else None,
                    "target_weight": float(r["target_weight"]),
                })
    return rows


def run_pipeline_variant(
    tables: Mapping[str, pd.DataFrame],
    cfg: Mapping[str, Any],
    *,
    seed: int,
    scenario: str,
    equal_event_date: str | None = None,
    collect_details: bool = False,
) -> dict[str, Any]:
    """Mirror phase2.evaluate_market (minvar=True) with extra audit outputs."""
    t0 = time.perf_counter()
    cfg = copy.deepcopy(dict(cfg))
    cfg["seed"] = int(seed)
    tables_cut = apply_cutoff(tables, cfg["dev_end"])
    schedule = _require_schedule(
        build_schedule(tables_cut["calendar"], cfg["signal_start"], cfg["dev_end"], data_end=cfg["dev_end"])
    )
    features, scores, targets_b, coverage = _compute_scores_for_schedule(tables_cut, schedule, cfg)
    labels = build_labels(schedule, tables_cut["bars"], tables_cut["events"])
    score_panel = _score_panel(scores, cfg)
    folds = make_folds(labels, cfg, years=DEV_YEARS)
    predictions, model_trials, fold_audit = run_model_cv(score_panel, labels, folds, cfg)
    eval_schedule = schedule.loc[pd.to_datetime(schedule["signal_date"]).dt.year.isin(DEV_YEARS)].copy()
    eval_dates = list(pd.to_datetime(eval_schedule["signal_date"]))

    lgbm_pred = predictions.loc[predictions["model_id"] == "lightgbm"]
    ridge_pred = predictions.loc[predictions["model_id"] == "ridge"]
    _ = ridge_pred  # A/D/E1/E2 are the only minvar strategies; ridge not used here.
    targets: dict[str, pd.DataFrame] = {
        "A_equal_weight": _A_targets(scores, eval_dates, cfg),
        "D_lightgbm": _targets_from_predictions(lgbm_pred, cfg).drop(columns=["model_id"], errors="ignore"),
    }
    history = _load_history_returns(tables_cut["bars"], tables_cut["calendar"])
    e1, e1_audit = _make_E_targets(lgbm_pred, eval_dates, history, "inverse_vol", cfg)
    e2, e2_audit = _make_E_targets(lgbm_pred, eval_dates, history, "min_variance", cfg)
    targets["E1_inverse_vol"] = e1
    targets["E2_min_variance"] = e2
    audit: list[dict[str, Any]] = []
    for r in [dict(x, mode="inverse_vol") for x in e1_audit] + [dict(x, mode="min_variance") for x in e2_audit]:
        rr = dict(r)
        rr["signal_date"] = pd.Timestamp(rr["signal_date"]).isoformat()
        audit.append(rr)

    all_targets: dict[str, pd.DataFrame] = dict(targets)
    if equal_event_date is not None:
        eq = targets["E1_inverse_vol"].copy()
        mask = pd.to_datetime(eq["signal_date"]) == pd.Timestamp(equal_event_date)
        if mask.any():
            n_eq = int(mask.sum())
            eq.loc[mask, "target_weight"] = 1.0 / n_eq
        all_targets[E1_HP_EQUAL_ID] = eq

    market = {k: tables_cut[k] for k in ("bars", "security_rules", "events", "calendar") if k in tables_cut}
    monthly_rows: list[dict[str, Any]] = []
    summaries: list[dict[str, Any]] = []
    order_summary: dict[str, dict[str, Any]] = {}
    reject_rows: list[dict[str, Any]] = []
    run_order = list(STRATEGY_ORDER) + ([E1_HP_EQUAL_ID] if equal_event_date is not None else [])
    for sid in run_order:
        tg = all_targets.get(sid, pd.DataFrame())
        res = run_strategy(
            eval_schedule, tg, market, cfg, strategy_id=sid, initial_cash=float(cfg["initial_cash"])
        )
        mr = res["monthly_returns"]
        for row in mr.to_dict("records"):
            monthly_rows.append({
                "signal_date": pd.Timestamp(row["signal_date"]).strftime("%Y-%m-%d"),
                "start_date": pd.Timestamp(row["start_date"]).strftime("%Y-%m-%d"),
                "end_date": pd.Timestamp(row["end_date"]).strftime("%Y-%m-%d"),
                "strategy_id": sid,
                "return": float(row["return"]),
                "turnover": float(row["turnover"]),
                "fees": float(row["fees"]),
                "is_initial_build": bool(row["is_initial_build"]),
            })
        sm = summarise_strategy(
            sample="dev",
            strategy_id=sid,
            monthly_returns=mr,
            nav_daily=res["nav_daily"],
            benchmark_returns=None,
            annual_rf=float(cfg["annual_rf"]),
            trading_days=int(cfg["trading_days"]),
        )
        sm = dict(sm)
        nav = res["nav_daily"]
        if nav is not None and not nav.empty and "equity" in nav.columns:
            eq = pd.to_numeric(nav["equity"], errors="coerce")
            cash = pd.to_numeric(nav["cash"], errors="coerce")
            sm["avg_cash_weight"] = float((cash / eq).dropna().mean())
            sm["avg_invested_ratio"] = float(1.0 - sm["avg_cash_weight"])
        summaries.append(sm)

        orders = res.get("orders", pd.DataFrame())
        trades = res.get("trades", pd.DataFrame())
        status = orders["status"].astype(str) if len(orders) else pd.Series(dtype=str)
        not_filled = status != "filled"
        reasons = orders.loc[not_filled, "reason"].fillna("").astype(str).value_counts().to_dict() if len(orders) else {}
        order_summary[sid] = {
            "n_orders": int(len(orders)),
            "n_trades": int(len(trades)),
            "n_filled_orders": int((status == "filled").sum()) if len(orders) else 0,
            "n_partial_orders": int((status == "partial").sum()) if len(orders) else 0,
            "n_rejected_orders": int((status == "rejected").sum()) if len(orders) else 0,
            "n_not_filled_orders": int(not_filled.sum()) if len(orders) else 0,
            "reason_counts": {str(k): int(v) for k, v in reasons.items()},
            "n_rejects_table": int(len(res.get("rejects", pd.DataFrame()))),
            "final_equity": float(res.get("info", {}).get("final_equity", np.nan)),
        }
        if collect_details and len(orders) and not_filled.any():
            nf = orders.loc[not_filled, ["signal_date", "execution_date", "symbol", "side", "requested_qty", "filled_qty", "status", "reason", "price_ref"]].copy()
            nf["signal_date"] = pd.to_datetime(nf["signal_date"]).dt.strftime("%Y-%m-%d")
            nf["execution_date"] = pd.to_datetime(nf["execution_date"]).dt.strftime("%Y-%m-%d")
            for row in nf.to_dict("records"):
                reject_rows.append({"strategy_id": sid, **row})

    event_rows = _event_target_rows(all_targets, (PREV_SIGNAL_DATE, FOCUS_DATE))
    result: dict[str, Any] = {
        "meta": {
            "seed": int(seed),
            "scenario": scenario,
            "n_months": int(len(eval_schedule)),
            "n_predictions": int(len(predictions)),
            "took_s": float(time.perf_counter() - t0),
            "status": "ok",
            "code_fingerprint": code_fingerprint(),
            "equal_event_date": equal_event_date,
        },
        "weight_audit": audit,
        "monthly_returns": monthly_rows,
        "summary": summaries,
        "order_summary": order_summary,
        "reject_rows": reject_rows,
        "event_targets": event_rows,
        "target_sets": {
            "D_lightgbm": _target_sets(targets["D_lightgbm"]),
            "E1_inverse_vol": _target_sets(targets["E1_inverse_vol"]),
            "E2_min_variance": _target_sets(targets["E2_min_variance"]),
        },
    }
    return _clean(result)


def _pipeline_task(task: dict[str, Any]) -> dict[str, Any]:
    seed = int(task["seed"])
    kind = str(task["kind"])
    cfg_path = str(task["cfg_path"])
    collect = bool(task.get("collect_details", False))
    cfg = load_config(cfg_path)
    t0 = time.perf_counter()
    if kind == "original":
        tables, _ = build_market(cfg, seed, "vol_regime")
        scenario = "vol_regime"
    elif kind in ("hp_unrounded", "hp_4dp"):
        tables, _, _ = build_variant_market(cfg, seed, kind)
        scenario = f"vol_regime_{kind}"
    elif kind == "orig_prices_hp_rules":
        # Keep original 2dp prices (so features, labels, model predictions and
        # the E1 zero-vol fallback are unchanged) but remove the 2dp rounding of
        # limit_up/limit_down.  Isolates the low-price limit-rule artefact.
        dates = _config_dates(cfg)
        base, meta = _build_tables(dates, seed, pd.Timestamp(cfg["data_end"]))
        paths = vol_regime_price_paths(base, meta, seed, floor=0.01)
        o2, c2 = apply_price_precision(paths["open"], paths["close"], decimals=2, floor=0.01)
        tables = rebuild_tables_with_prices(base, meta, o2, c2, rule_round=None, mcap_round=2)
        scenario = "vol_regime_orig_prices_hp_rules"
    else:
        raise ValueError(f"unknown pipeline task kind: {kind}")
    res = run_pipeline_variant(
        tables,
        cfg,
        seed=seed,
        scenario=scenario,
        equal_event_date=(FOCUS_DATE if (seed == FOCUS_SEED and kind == "hp_unrounded") else None),
        collect_details=collect,
    )
    res["meta"]["kind"] = kind
    res["meta"]["wall_s"] = float(time.perf_counter() - t0)
    return res


def _compare_replay_to_raw(res: Mapping[str, Any], raw: Mapping[str, Any]) -> dict[str, Any]:
    audit_keys = ["signal_date", "mode", "feasible", "fallback", "fallback_reason", "used_mode", "no_trade", "n_names", "weight_sum", "raw_window"]
    def _norm_audit(rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
        out = []
        for r in rows:
            d = {k: r.get(k) for k in audit_keys}
            d["signal_date"] = pd.Timestamp(d["signal_date"]).isoformat() if d["signal_date"] else None
            d["fallback_reason"] = None if d["fallback_reason"] in (None, "") else d["fallback_reason"]
            out.append(d)
        return out
    a_new = _norm_audit(res["weight_audit"])
    a_old = _norm_audit(raw["weight_audit"])
    audit_equal = a_new == a_old
    # The only observed differences are last-bit SLSQP weight_sum values for
    # E2 min_variance (e.g. 1.0000000000000002 vs 0.9999999999999998), so
    # compare behaviour fields exactly and weight_sum with a 1e-9 tolerance.
    a_new_nw = [{k: v for k, v in x.items() if k != "weight_sum"} for x in a_new]
    a_old_nw = [{k: v for k, v in x.items() if k != "weight_sum"} for x in a_old]
    fields_equal = a_new_nw == a_old_nw
    ws_new = np.array([float(x["weight_sum"]) for x in a_new], dtype=float)
    ws_old = np.array([float(x["weight_sum"]) for x in a_old], dtype=float)
    ws_abs = np.abs(ws_new - ws_old)
    ws_max = float(ws_abs.max()) if len(ws_abs) else 0.0
    ws_n_gt = int((ws_abs > 1e-9).sum())
    audit_equivalent = bool(fields_equal and ws_n_gt == 0)
    audit_diff = []
    if not audit_equal:
        for i, (x, y) in enumerate(zip(a_new, a_old)):
            if x != y:
                audit_diff.append({"index": i, "new": x, "old": y})
    mr_new = pd.DataFrame(res["monthly_returns"])
    mr_old = pd.DataFrame(raw["monthly_returns"])
    m = mr_old.merge(mr_new, on=["signal_date", "start_date", "end_date", "strategy_id"], suffixes=("_old", "_new"))
    monthly_diff = {}
    for c in ("return", "turnover", "fees"):
        monthly_diff[c] = float((m[c + "_new"] - m[c + "_old"]).abs().max()) if len(m) else None
    monthly_equal = bool(
        len(m) == len(mr_old) == len(mr_new)
        and all(abs(v or 0.0) <= 1e-15 for v in monthly_diff.values())
        and bool((m["is_initial_build_old"] == m["is_initial_build_new"]).all())
    )
    so = pd.DataFrame(raw["summary"])
    sn = pd.DataFrame(res["summary"])
    sm = so.merge(sn, on="strategy_id", suffixes=("_old", "_new"))
    summary_diffs: dict[str, float | None] = {}
    for c in so.columns:
        if c in ("sample", "strategy_id") or c not in sn.columns:
            continue
        old_v = pd.to_numeric(sm[c + "_old"], errors="coerce")
        new_v = pd.to_numeric(sm[c + "_new"], errors="coerce")
        both_na = bool(old_v.isna().all() and new_v.isna().all())
        if both_na:
            summary_diffs[c] = 0.0
        else:
            diff = (new_v - old_v).abs()
            summary_diffs[c] = float(diff.max()) if diff.notna().any() else None
    summary_equal = bool(
        len(sm) == len(so) == len(sn)
        and all((v is not None and v <= 1e-12) for v in summary_diffs.values())
    )
    return {
        "audit_rows_new": len(a_new),
        "audit_rows_old": len(a_old),
        "weight_audit_rows_differing": int(sum(1 for x, y in zip(a_new, a_old) if x != y)),
        "weight_audit_exact_equal": bool(audit_equal),
        "weight_audit_fields_equal_excluding_weight_sum": bool(fields_equal),
        "weight_audit_weight_sum_max_abs_diff": ws_max,
        "weight_audit_weight_sum_rows_diff_gt_1e-9": ws_n_gt,
        "weight_audit_equivalent_within_1e-9": bool(audit_equivalent),
        "weight_audit_diffs": audit_diff[:5],
        "monthly_rows_new": int(len(mr_new)),
        "monthly_rows_old": int(len(mr_old)),
        "monthly_merged_rows": int(len(m)),
        "monthly_max_abs_diff": monthly_diff,
        "monthly_exact_equal": bool(monthly_equal),
        "summary_rows_new": int(len(sn)),
        "summary_rows_old": int(len(so)),
        "summary_max_abs_diff": summary_diffs,
        "summary_exact_equal": bool(summary_equal),
        "all_exact_equal": bool(audit_equal and monthly_equal and summary_equal),
        "all_replay_equivalent": bool(audit_equivalent and monthly_equal and summary_equal),
    }


def _summary_metric(rows: Sequence[Mapping[str, Any]], strategy_id: str, metric: str) -> float:
    for r in rows:
        if str(r.get("strategy_id")) == strategy_id:
            v = r.get(metric)
            return float(v) if v is not None and not (isinstance(v, float) and math.isnan(v)) else float("nan")
    return float("nan")


def _monthly_lookup(rows: Sequence[Mapping[str, Any]], strategy_id: str, signal_date: str) -> dict[str, Any]:
    for r in rows:
        if str(r.get("strategy_id")) == strategy_id and str(r.get("signal_date"))[:10] == signal_date:
            return dict(r)
    return {}


def _make_figures(event_targets: pd.DataFrame, stats_df: pd.DataFrame, out_dir: Path) -> None:
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except Exception as exc:  # pragma: no cover - matplotlib is in the env
        print(f"[figures] skipped: {exc}", flush=True)
        return

    # Figure 1: SIM0049 price path and trailing 60-return volatility (seed 2009)
    path_p = out_dir / "seed2009_sim0049_price_path.csv"
    if path_p.exists():
        p = pd.read_csv(path_p, parse_dates=["date"]).sort_values("date").reset_index(drop=True)
        for col in ("return_rounded", "return_unrounded"):
            p[col + "_std60"] = p[col].rolling(60, min_periods=60).std(ddof=1)
        fig, axes = plt.subplots(2, 1, figsize=(11, 7), sharex=True, gridspec_kw={"height_ratios": [2, 1]})
        ax = axes[0]
        ax.plot(p["date"], p["unrounded_close"], color="#1f77b4", lw=1.2, label="unrounded (HP diagnostic)")
        ax.step(p["date"], p["close"], where="post", color="#d62728", lw=1.4, label="original 2dp close")
        ax.axvspan(pd.Timestamp("2024-04-04"), pd.Timestamp("2024-06-28"), color="#ffd27f", alpha=0.35, label="62-close window (all 0.05)")
        ax.axvline(pd.Timestamp("2024-06-28"), color="black", ls="--", lw=0.9)
        ax.set_ylabel("price (CNY, synthetic)")
        ax.set_title("vol_regime seed 2009 SIM0049: 2dp rounding creates a 0.05 plateau (synthetic data)")
        ax.legend(loc="upper left", fontsize=8)
        ax.grid(alpha=0.25)
        ax2 = axes[1]
        ax2.plot(p["date"], p["return_unrounded_std60"] * 100.0, color="#1f77b4", lw=1.2, label="unrounded trailing 60-return std")
        ax2.plot(p["date"], p["return_rounded_std60"] * 100.0, color="#d62728", lw=1.4, label="original trailing 60-return std")
        ax2.axvline(pd.Timestamp("2024-06-28"), color="black", ls="--", lw=0.9)
        ax2.set_ylabel("daily std (%)")
        ax2.set_xlabel("date")
        ax2.legend(loc="upper left", fontsize=8)
        ax2.grid(alpha=0.25)
        fig.tight_layout()
        fig.savefig(FIG_DIR / "p2_price_2009_sim0049_path.png", dpi=150)
        plt.close(fig)

    # Figure 2: across 50 seeds, zero-vol windows and low-price share concentrate in a few seeds
    if stats_df is not None and len(stats_df):
        s = stats_df.sort_values("seed").reset_index(drop=True)
        fig, axes = plt.subplots(2, 1, figsize=(11, 6.5), sharex=True)
        colors = ["#d62728" if int(x) in (2009, 2028) else "#7f7f7f" for x in s["seed"]]
        axes[0].bar(s["seed"].astype(str), s["orig_zero60_windows"], color=colors)
        axes[0].set_ylabel("zero-60-return windows")
        axes[0].set_title("Original 2dp vol_regime markets: zero-vol windows (top) and close<=0.10 share (bottom), 50 seeds")
        for seed in (2009, 2028):
            row = s.loc[s["seed"] == seed]
            if len(row):
                axes[0].text(str(seed), float(row["orig_zero60_windows"].iloc[0]) + 2, str(int(row["orig_zero60_windows"].iloc[0])), ha="center", fontsize=8)
        axes[0].grid(axis="y", alpha=0.25)
        x = np.arange(len(s))
        highprice_col = "orig_close_le_0.10_share"
        axes[1].bar(x, s[highprice_col] * 100.0, color=colors)
        axes[1].set_ylabel("stock-days with close<=0.10 (%)")
        axes[1].set_xlabel("vol_regime seed")
        axes[1].set_xticks(x[::5])
        axes[1].set_xticklabels(s["seed"].astype(str).tolist()[::5], rotation=0, fontsize=8)
        axes[1].grid(axis="y", alpha=0.25)
        fig.tight_layout()
        fig.savefig(FIG_DIR / "p2_price_low_price_zero_vol_50seeds.png", dpi=150)
        plt.close(fig)

    # Figure 3: 2009 event weights (2024-06-28)
    if event_targets is not None and len(event_targets):
        ev = event_targets.loc[event_targets["signal_date"] == FOCUS_DATE].copy()
        labels = []
        vals = []
        for variant, sid in [
            ("original_2dp", "A_equal_weight"),
            ("original_2dp", "D_lightgbm"),
            ("original_2dp", "E1_inverse_vol"),
            ("hp_unrounded", "E1_inverse_vol"),
            ("hp_e1_equal_at_event", E1_HP_EQUAL_ID),
            ("original_2dp", "E2_min_variance"),
            ("hp_unrounded", "E2_min_variance"),
        ]:
            g = ev.loc[(ev["variant"] == variant) & (ev["strategy_id"] == sid) & (ev["symbol"] == FOCUS_SYMBOL)]
            labels.append(f"{variant}\n{sid}")
            vals.append(float(g["target_weight"].iloc[0]) if len(g) else 0.0)
        fig, ax = plt.subplots(figsize=(11, 4.5))
        bars = ax.bar(range(len(vals)), np.array(vals) * 100.0, color="#1f77b4")
        for b, v in zip(bars, vals):
            ax.text(b.get_x() + b.get_width() / 2, b.get_height() + 0.08, f"{v*100:.2f}%", ha="center", fontsize=8)
        ax.set_xticks(range(len(vals)))
        ax.set_xticklabels(labels, rotation=20, ha="right", fontsize=7)
        ax.set_ylabel("SIM0049 target weight (%)")
        ax.set_title("seed 2009, 2024-06-28: SIM0049 target weight by strategy and price variant (synthetic)")
        ax.grid(axis="y", alpha=0.25)
        fig.tight_layout()
        fig.savefig(FIG_DIR / "p2_price_2009_event_weights.png", dpi=150)
        plt.close(fig)


def stage_pipeline(
    ctx: dict[str, Any],
    stats_ctx: dict[str, Any] | None = None,
    workers: int = 4,
    hp_seeds: Sequence[int] = DEFAULT_HP_SEEDS,
) -> dict[str, Any]:
    out_dir = OUT_DIR
    hp_seeds = [int(s) for s in hp_seeds]
    if FOCUS_SEED not in hp_seeds:
        hp_seeds = [FOCUS_SEED] + hp_seeds
    tasks: list[dict[str, Any]] = [
        {"seed": FOCUS_SEED, "kind": "original", "cfg_path": str(CONFIG_PATH), "collect_details": True},
        {"seed": FOCUS_SEED, "kind": "orig_prices_hp_rules", "cfg_path": str(CONFIG_PATH), "collect_details": True},
    ]
    for seed in hp_seeds:
        tasks.append({
            "seed": int(seed),
            "kind": "hp_unrounded",
            "cfg_path": str(CONFIG_PATH),
            "collect_details": bool(seed == FOCUS_SEED),
        })
    results: list[dict[str, Any]] = []
    t0 = time.perf_counter()
    if workers <= 1:
        for i, task in enumerate(tasks, 1):
            res = _pipeline_task(task)
            results.append(res)
            print(f"[pipeline] {i}/{len(tasks)} kind={res['meta']['kind']} seed={res['meta']['seed']} wall={res['meta']['wall_s']:.1f}s", flush=True)
    else:
        with ProcessPoolExecutor(max_workers=int(workers)) as ex:
            futs = [ex.submit(_pipeline_task, task) for task in tasks]
            for i, fut in enumerate(as_completed(futs), 1):
                res = fut.result()
                results.append(res)
                print(f"[pipeline] {i}/{len(tasks)} kind={res['meta']['kind']} seed={res['meta']['seed']} wall={res['meta']['wall_s']:.1f}s", flush=True)
    by_key = {(r["meta"]["kind"], int(r["meta"]["seed"])): r for r in results}
    orig_res = by_key[("original", FOCUS_SEED)]
    lr_res = by_key[("orig_prices_hp_rules", FOCUS_SEED)]
    hp_res = by_key[("hp_unrounded", FOCUS_SEED)]
    raw_focus = ctx["records"][FOCUS_SEED]

    # ---- (1) replay check against raw 2009
    replay_check = _compare_replay_to_raw(orig_res, raw_focus)
    replay_check.update({
        "seed": FOCUS_SEED,
        "raw_meta_code_fingerprint": raw_focus["meta"].get("code_fingerprint"),
        "current_code_fingerprint": code_fingerprint(),
        "raw_meta_config_sha256": raw_focus["meta"].get("config_sha256"),
        "current_config_sha256": sha256_file(CONFIG_PATH),
        "raw_file_sha256": ctx["hashes"][f"vol_regime_{FOCUS_SEED}.json"],
        "note": "Replay uses current quantlab code on the original 2dp market built by build_market; raw records were not modified.",
    })
    _write_json(replay_check, out_dir / "seed2009_reproduction_check.json")
    _copy_to_tables(out_dir / "seed2009_reproduction_check.json", "p2_price_seed2009_reproduction_check.json")

    # ---- (2) event targets table
    ev_orig = pd.DataFrame(orig_res["event_targets"])
    ev_orig["variant"] = "original_2dp"
    ev_hp = pd.DataFrame(hp_res["event_targets"])
    ev_hp = ev_hp.loc[ev_hp["strategy_id"] != E1_HP_EQUAL_ID].copy()
    ev_hp["variant"] = "hp_unrounded"
    ev_frames = [ev_orig, ev_hp]
    hp_e1_focus = ev_hp.loc[(ev_hp["strategy_id"] == "E1_inverse_vol") & (ev_hp["signal_date"] == FOCUS_DATE)].copy()
    if len(hp_e1_focus):
        hp_e1_focus["strategy_id"] = E1_HP_EQUAL_ID
        hp_e1_focus["variant"] = "hp_e1_equal_at_event"
        hp_e1_focus["target_weight"] = 1.0 / len(hp_e1_focus)
        ev_frames.append(hp_e1_focus)
    ev_all = pd.concat(ev_frames, ignore_index=True)
    ev_all = ev_all.sort_values(["signal_date", "strategy_id", "variant", "rank", "symbol"], kind="mergesort").reset_index(drop=True)
    _write_csv(ev_all, out_dir / "seed2009_event_targets.csv")
    ev_focus = ev_all.loc[ev_all["signal_date"] == FOCUS_DATE].copy()
    _write_csv(ev_focus, out_dir / "seed2009_event_targets_2024_06_28.csv")
    _copy_to_tables(out_dir / "seed2009_event_targets_2024_06_28.csv", "p2_price_seed2009_weights_2024_06_28.csv")

    def _event_row(variant: str, sid: str, date: str = FOCUS_DATE) -> dict[str, Any] | None:
        g = ev_all.loc[(ev_all["variant"] == variant) & (ev_all["strategy_id"] == sid) & (ev_all["signal_date"] == date)]
        if g.empty:
            return None
        return g.iloc[0].to_dict()

    def _sym_row(variant: str, sid: str, symbol: str, date: str = FOCUS_DATE) -> dict[str, Any] | None:
        g = ev_all.loc[(ev_all["variant"] == variant) & (ev_all["strategy_id"] == sid) & (ev_all["signal_date"] == date) & (ev_all["symbol"] == symbol)]
        if g.empty:
            return None
        return g.iloc[0].to_dict()

    # ---- (3) monthly table with all variants for seed 2009
    monthly_frames = []
    for variant, rows in (("original_2dp", orig_res["monthly_returns"]), ("orig_prices_hp_rules", lr_res["monthly_returns"]), ("hp_unrounded", hp_res["monthly_returns"])):
        mf = pd.DataFrame(rows)
        mf["variant"] = variant
        monthly_frames.append(mf)
    monthly_all = pd.concat(monthly_frames, ignore_index=True)
    monthly_all = monthly_all.sort_values(["variant", "strategy_id", "signal_date"], kind="mergesort").reset_index(drop=True)
    _write_csv(monthly_all, out_dir / "seed2009_monthly_returns_all_variants.csv")
    event_month_dates = ["2024-05-31", "2024-06-28", "2024-07-31"]
    _write_csv(monthly_all.loc[monthly_all["signal_date"].isin(event_month_dates)], out_dir / "seed2009_monthly_event_window.csv")
    _copy_to_tables(out_dir / "seed2009_monthly_event_window.csv", "p2_price_seed2009_monthly_event.csv")

    # ---- (4) summary comparison for seed 2009
    sum_frames = []
    for variant, rows in (("original_2dp", orig_res["summary"]), ("orig_prices_hp_rules", lr_res["summary"]), ("hp_unrounded", hp_res["summary"])):
        sf = pd.DataFrame(rows)
        sf["variant"] = variant
        sum_frames.append(sf)
    sum_all = pd.concat(sum_frames, ignore_index=True)
    sum_all = sum_all.sort_values(["variant", "strategy_id"], kind="mergesort").reset_index(drop=True)
    _write_csv(sum_all, out_dir / "seed2009_summary_comparison.csv")
    _copy_to_tables(out_dir / "seed2009_summary_comparison.csv", "p2_price_seed2009_summary.csv")

    # ---- (5) selection overlap (D, E1, E2) original vs HP
    def _compare_sets(name: str, a: Mapping[str, list[str]], b: Mapping[str, list[str]]) -> dict[str, Any]:
        dates = sorted(set(a) | set(b))
        rows = []
        for d in dates:
            sa, sb = set(a.get(d, [])), set(b.get(d, []))
            inter = sa & sb
            union = sa | sb
            rows.append({
                "strategy_id": name,
                "signal_date": d,
                "n_original": len(sa),
                "n_hp": len(sb),
                "overlap": len(inter),
                "jaccard": len(inter) / len(union) if union else 1.0,
                "identical": sa == sb,
                "only_original": ";".join(sorted(sa - sb)),
                "only_hp": ";".join(sorted(sb - sa)),
            })
        df = pd.DataFrame(rows)
        return {
            "strategy_id": name,
            "n_dates": int(len(df)),
            "mean_overlap": float(df["overlap"].mean()) if len(df) else None,
            "mean_jaccard": float(df["jaccard"].mean()) if len(df) else None,
            "min_jaccard": float(df["jaccard"].min()) if len(df) else None,
            "n_identical_dates": int(df["identical"].sum()) if len(df) else 0,
            "event_2024_06_28_overlap": int(df.loc[df["signal_date"] == FOCUS_DATE, "overlap"].iloc[0]) if (df["signal_date"] == FOCUS_DATE).any() else None,
            "event_2024_06_28_identical": bool(df.loc[df["signal_date"] == FOCUS_DATE, "identical"].iloc[0]) if (df["signal_date"] == FOCUS_DATE).any() else None,
            "event_2024_06_28_only_original": str(df.loc[df["signal_date"] == FOCUS_DATE, "only_original"].iloc[0]) if (df["signal_date"] == FOCUS_DATE).any() else "",
            "event_2024_06_28_only_hp": str(df.loc[df["signal_date"] == FOCUS_DATE, "only_hp"].iloc[0]) if (df["signal_date"] == FOCUS_DATE).any() else "",
            "rows": df,
        }
    overlap_frames = []
    overlap_summary: dict[str, Any] = {}
    for sid in ("D_lightgbm", "E1_inverse_vol", "E2_min_variance"):
        o = _compare_sets(sid, orig_res["target_sets"][sid], hp_res["target_sets"][sid])
        overlap_frames.append(o.pop("rows"))
        overlap_summary[sid] = o
    overlap_df = pd.concat(overlap_frames, ignore_index=True)
    overlap_df["seed"] = FOCUS_SEED
    _write_csv(overlap_df, out_dir / "seed2009_selection_overlap.csv")
    overlap_display_cols = ["seed", "strategy_id", "signal_date", "n_original", "n_hp", "overlap", "jaccard", "identical", "only_original", "only_hp"]
    _copy_to_tables(out_dir / "seed2009_selection_overlap.csv", "p2_price_seed2009_selection_overlap.csv")

    # D / E1 membership of SIM0049 around the event
    selection_focus = {}
    for variant, sets in (("original_2dp", orig_res["target_sets"]), ("hp_unrounded", hp_res["target_sets"])):
        for sid in ("D_lightgbm", "E1_inverse_vol", "E2_min_variance"):
            for date in (PREV_SIGNAL_DATE, FOCUS_DATE):
                members = sets.get(sid, {}).get(date, [])
                selection_focus.setdefault(f"{variant}|{sid}|{date}", {"in_selected": FOCUS_SYMBOL in members, "n_names": len(members)})
    hp_e1_event_members = hp_res["target_sets"]["E1_inverse_vol"].get(FOCUS_DATE, [])
    selection_focus[f"hp_e1_equal_at_event|{E1_HP_EQUAL_ID}|{FOCUS_DATE}"] = {"in_selected": FOCUS_SYMBOL in hp_e1_event_members, "n_names": len(hp_e1_event_members)}

    # ---- (6) orders / rejects for seed 2009
    order_rows = []
    for variant, res in (("original_2dp", orig_res), ("orig_prices_hp_rules", lr_res), ("hp_unrounded", hp_res)):
        for sid, s in res["order_summary"].items():
            order_rows.append({"variant": variant, "strategy_id": sid, **{k: v for k, v in s.items() if k != "reason_counts"}, "reason_counts": ";".join(f"{k} x{v}" for k, v in s["reason_counts"].items())})
    order_df = pd.DataFrame(order_rows)
    _write_csv(order_df, out_dir / "seed2009_order_summary.csv")
    _copy_to_tables(out_dir / "seed2009_order_summary.csv", "p2_price_seed2009_orders_summary.csv")
    rej_frames = []
    for variant, res in (("original_2dp", orig_res), ("orig_prices_hp_rules", lr_res), ("hp_unrounded", hp_res)):
        if res.get("reject_rows"):
            rf = pd.DataFrame(res["reject_rows"])
            rf["variant"] = variant
            rej_frames.append(rf)
    rej_df = pd.concat(rej_frames, ignore_index=True) if rej_frames else pd.DataFrame()
    _write_csv(rej_df, out_dir / "seed2009_rejected_orders.csv")

    # ---- (7) high-precision fallback comparison across seeds
    stats_df = stats_ctx["df"] if stats_ctx is not None else None
    if stats_df is None:
        sp = out_dir / "seed_market_stats_50seeds.csv"
        stats_df = pd.read_csv(sp) if sp.exists() else None
    stats_by_seed = {int(r["seed"]): r for r in stats_df.to_dict("records")} if stats_df is not None else {}
    fb_rows = []
    for seed in hp_seeds:
        hp_seed_res = by_key[("hp_unrounded", seed)]
        raw_seed = ctx["records"][seed]
        orig_audit = [r for r in raw_seed["weight_audit"]]
        hp_audit = hp_seed_res["weight_audit"]
        def _count(rows: Sequence[Mapping[str, Any]], mode: str) -> tuple[int, int, list[str]]:
            sub = [r for r in rows if r.get("mode") == mode]
            fb = [r for r in sub if r.get("fallback")]
            return len(sub), len(fb), [f"{str(r.get('signal_date'))[:10]}:{r.get('fallback_reason')}" for r in fb]
        o_e1_n, o_e1_fb, o_e1_dates = _count(orig_audit, "inverse_vol")
        o_e2_n, o_e2_fb, o_e2_dates = _count(orig_audit, "min_variance")
        h_e1_n, h_e1_fb, h_e1_dates = _count(hp_audit, "inverse_vol")
        h_e2_n, h_e2_fb, h_e2_dates = _count(hp_audit, "min_variance")
        sr = stats_by_seed.get(int(seed), {})
        fb_rows.append({
            "seed": int(seed),
            "original_e1_n": o_e1_n,
            "original_e1_fallbacks": o_e1_fb,
            "original_e1_fallback_dates_reasons": ";".join(o_e1_dates),
            "original_e2_n": o_e2_n,
            "original_e2_fallbacks": o_e2_fb,
            "original_e2_fallback_dates_reasons": ";".join(o_e2_dates),
            "hp_e1_n": h_e1_n,
            "hp_e1_fallbacks": h_e1_fb,
            "hp_e1_fallback_dates_reasons": ";".join(h_e1_dates),
            "hp_e2_n": h_e2_n,
            "hp_e2_fallbacks": h_e2_fb,
            "hp_e2_fallback_dates_reasons": ";".join(h_e2_dates),
            "original_at_risk_signal_rows": sr.get("orig_at_risk_signal_rows", np.nan),
            "hp_at_risk_signal_rows": sr.get("hp_at_risk_signal_rows", np.nan),
            "original_zero60_windows": sr.get("orig_zero60_windows", np.nan),
            "hp_zero60_windows": sr.get("hp_zero60_windows", np.nan),
            "original_low_rows_le_0_10": sr.get("orig_limit_low_rows", np.nan),
            "original_low_sell_blocked": sr.get("orig_limit_low_sell_blocked", np.nan),
            "hp_low_sell_blocked": sr.get("hp_limit_low_sell_blocked", np.nan),
        })
    fb_df = pd.DataFrame(fb_rows)
    _write_csv(fb_df, out_dir / "highprec_fallback_comparison.csv")
    _copy_to_tables(out_dir / "highprec_fallback_comparison.csv", "p2_price_highprec_fallback_comparison.csv")

    # ---- (8) high-precision seed metrics (all hp seeds)
    metrics = ["annualized_return", "annualized_volatility", "sharpe_ratio", "max_drawdown", "mean_turnover_one_way", "total_fees", "avg_cash_weight", "total_return", "mean_monthly_return"]
    metric_rows = []
    monthly_hp_frames = []
    for seed in hp_seeds:
        hp_seed_res = by_key[("hp_unrounded", seed)]
        raw_seed = ctx["records"][seed]
        orig_summary = raw_seed["summary"]
        hp_summary = hp_seed_res["summary"]
        for sid in STRATEGY_ORDER:
            for metric in metrics:
                ov = _summary_metric(orig_summary, sid, metric)
                hv = _summary_metric(hp_summary, sid, metric)
                metric_rows.append({"seed": int(seed), "strategy_id": sid, "metric": metric, "original_2dp": ov, "hp_unrounded": hv, "diff_hp_minus_original": hv - ov})
        m_orig = pd.DataFrame(raw_seed["monthly_returns"]); m_orig["variant"] = "original_2dp"; m_orig["seed"] = int(seed)
        m_hp = pd.DataFrame(hp_seed_res["monthly_returns"]); m_hp["variant"] = "hp_unrounded"; m_hp["seed"] = int(seed)
        monthly_hp_frames.extend([m_orig, m_hp])
    metrics_df = pd.DataFrame(metric_rows)
    _write_csv(metrics_df, out_dir / "highprec_seed_metrics.csv")
    _copy_to_tables(out_dir / "highprec_seed_metrics.csv", "p2_price_highprec_seed_metrics.csv")
    monthly_hp_df = pd.concat(monthly_hp_frames, ignore_index=True).sort_values(["seed", "variant", "strategy_id", "signal_date"], kind="mergesort").reset_index(drop=True)
    _write_csv(monthly_hp_df, out_dir / "highprec_monthly_returns.csv")
    # compact event-month table for all HP seeds? keep full in runs; report focuses on 2009.
    _copy_to_tables(out_dir / "highprec_fallback_comparison.csv", "p2_price_highprec_fallback_comparison.csv")

    # ---- (9) decomposition for seed 2009
    orig_e1 = {m: _summary_metric(orig_res["summary"], "E1_inverse_vol", m) for m in metrics}
    lr_e1 = {m: _summary_metric(lr_res["summary"], "E1_inverse_vol", m) for m in metrics}
    hp_e1 = {m: _summary_metric(hp_res["summary"], "E1_inverse_vol", m) for m in metrics}
    hp_eq_e1 = {m: _summary_metric(hp_res["summary"], E1_HP_EQUAL_ID, m) for m in metrics}
    decomp_metrics: dict[str, Any] = {}
    three_part: dict[str, Any] = {}
    for m in metrics:
        total = orig_e1[m] - hp_e1[m]
        fallback_sub = hp_eq_e1[m] - hp_e1[m]
        residual = orig_e1[m] - hp_eq_e1[m]
        decomp_metrics[m] = {
            "original_E1": orig_e1[m],
            "hp_E1": hp_e1[m],
            "hp_E1_equal_at_event": hp_eq_e1[m],
            "total_original_minus_hp": total,
            "pure_fallback_substitution_hp_equal_minus_hp": fallback_sub,
            "residual_original_minus_hp_equal": residual,
            "identity_gap": total - (fallback_sub + residual),
        }
        limit_rule = orig_e1[m] - lr_e1[m]
        residual3 = lr_e1[m] - hp_eq_e1[m]
        fallback3 = hp_eq_e1[m] - hp_e1[m]
        three_part[m] = {
            "original_E1": orig_e1[m],
            "L_orig_prices_hp_rules_E1": lr_e1[m],
            "hp_E1": hp_e1[m],
            "hp_E1_equal_at_event": hp_eq_e1[m],
            "total_original_minus_hp": total,
            "limit_rule_only_original_minus_L": limit_rule,
            "price_precision_and_selection_L_minus_hp_equal": residual3,
            "pure_fallback_substitution_hp_equal_minus_hp": fallback3,
            "identity_gap": total - (limit_rule + residual3 + fallback3),
        }
    event_months = {}
    for sid, variant in (("E1_inverse_vol", "original_2dp"), ("E1_inverse_vol", "hp_unrounded"), (E1_HP_EQUAL_ID, "hp_unrounded")):
        event_months[f"{variant}|{sid}"] = {
            "2024-06-28": _monthly_lookup(monthly_all.loc[monthly_all["variant"] == variant].to_dict("records"), sid, "2024-06-28"),
            "2024-05-31": _monthly_lookup(monthly_all.loc[monthly_all["variant"] == variant].to_dict("records"), sid, "2024-05-31"),
        }
    def _monthly_from(df: pd.DataFrame, sid: str, date: str) -> dict[str, Any]:
        g = df.loc[(df["strategy_id"] == sid) & (df["signal_date"] == date)]
        return g.iloc[0].to_dict() if len(g) else {}
    orig_e1_m = _monthly_from(pd.DataFrame(orig_res["monthly_returns"]), "E1_inverse_vol", FOCUS_DATE)
    lr_e1_m = _monthly_from(pd.DataFrame(lr_res["monthly_returns"]), "E1_inverse_vol", FOCUS_DATE)
    hp_e1_m = _monthly_from(pd.DataFrame(hp_res["monthly_returns"]), "E1_inverse_vol", FOCUS_DATE)
    hp_eq_m = _monthly_from(pd.DataFrame(hp_res["monthly_returns"]), E1_HP_EQUAL_ID, FOCUS_DATE)
    orig_e1_prev = _monthly_from(pd.DataFrame(orig_res["monthly_returns"]), "E1_inverse_vol", PREV_SIGNAL_DATE)
    hp_e1_prev = _monthly_from(pd.DataFrame(hp_res["monthly_returns"]), "E1_inverse_vol", PREV_SIGNAL_DATE)
    event_decomp = {
        "note": "signal_date 2024-06-28 monthly row covers entry 2024-07-01 to next entry 2024-08-01; E1 original fallback equal weights vs HP inverse-vol; HP equal-at-event is a counterfactual that uses HP prices and HP D selection but forces equal weights only at 2024-06-28.",
        "event_signal_date": FOCUS_DATE,
        "orig_E1_event_month": {k: orig_e1_m.get(k) for k in ("return", "turnover", "fees")},
        "lr_E1_event_month": {k: lr_e1_m.get(k) for k in ("return", "turnover", "fees")},
        "hp_E1_event_month": {k: hp_e1_m.get(k) for k in ("return", "turnover", "fees")},
        "hp_E1_equal_event_month": {k: hp_eq_m.get(k) for k in ("return", "turnover", "fees")},
        "event_return_limit_rule_only_orig_minus_L": (orig_e1_m.get("return", np.nan) - lr_e1_m.get("return", np.nan)),
        "event_return_price_precision_selection_L_minus_hp_equal": (lr_e1_m.get("return", np.nan) - hp_eq_m.get("return", np.nan)),
        "event_turnover_limit_rule_only_orig_minus_L": (orig_e1_m.get("turnover", np.nan) - lr_e1_m.get("turnover", np.nan)),
        "event_turnover_price_precision_selection_L_minus_hp_equal": (lr_e1_m.get("turnover", np.nan) - hp_eq_m.get("turnover", np.nan)),
        "event_fees_limit_rule_only_orig_minus_L": (orig_e1_m.get("fees", np.nan) - lr_e1_m.get("fees", np.nan)),
        "event_fees_price_precision_selection_L_minus_hp_equal": (lr_e1_m.get("fees", np.nan) - hp_eq_m.get("fees", np.nan)),
        "event_return_diff_orig_minus_hp": (orig_e1_m.get("return", np.nan) - hp_e1_m.get("return", np.nan)),
        "event_return_pure_fallback_hp_equal_minus_hp": (hp_eq_m.get("return", np.nan) - hp_e1_m.get("return", np.nan)),
        "event_return_residual_orig_minus_hp_equal": (orig_e1_m.get("return", np.nan) - hp_eq_m.get("return", np.nan)),
        "event_turnover_diff_orig_minus_hp": (orig_e1_m.get("turnover", np.nan) - hp_e1_m.get("turnover", np.nan)),
        "event_turnover_pure_fallback_hp_equal_minus_hp": (hp_eq_m.get("turnover", np.nan) - hp_e1_m.get("turnover", np.nan)),
        "event_fees_diff_orig_minus_hp": (orig_e1_m.get("fees", np.nan) - hp_e1_m.get("fees", np.nan)),
        "event_fees_pure_fallback_hp_equal_minus_hp": (hp_eq_m.get("fees", np.nan) - hp_e1_m.get("fees", np.nan)),
        "prev_signal_2024_05_31": {"orig_E1": {k: orig_e1_prev.get(k) for k in ("return", "turnover", "fees")}, "hp_E1": {k: hp_e1_prev.get(k) for k in ("return", "turnover", "fees")}},
    }
    # E2 and D context
    def _metric_block(sid: str) -> dict[str, Any]:
        om = {m: _summary_metric(orig_res["summary"], sid, m) for m in metrics}
        hm = {m: _summary_metric(hp_res["summary"], sid, m) for m in metrics}
        return {"original": om, "hp": hm, "diff_hp_minus_original": {m: hm[m] - om[m] for m in metrics}}
    sim_weights = {}
    for label, variant, sid in [
        ("orig_A", "original_2dp", "A_equal_weight"),
        ("orig_D", "original_2dp", "D_lightgbm"),
        ("orig_E1", "original_2dp", "E1_inverse_vol"),
        ("orig_E2", "original_2dp", "E2_min_variance"),
        ("hp_A", "hp_unrounded", "A_equal_weight"),
        ("hp_D", "hp_unrounded", "D_lightgbm"),
        ("hp_E1", "hp_unrounded", "E1_inverse_vol"),
        ("hp_E2", "hp_unrounded", "E2_min_variance"),
        ("hp_E1_equal", "hp_e1_equal_at_event", E1_HP_EQUAL_ID),
    ]:
        r = _sym_row(variant, sid, FOCUS_SYMBOL)
        sim_weights[label] = {"in_selected": bool(r is not None), "target_weight": float(r["target_weight"]) if r is not None else 0.0, "date": FOCUS_DATE}
    e2_event_orig = _monthly_from(pd.DataFrame(orig_res["monthly_returns"]), "E2_min_variance", FOCUS_DATE)
    e2_event_hp = _monthly_from(pd.DataFrame(hp_res["monthly_returns"]), "E2_min_variance", FOCUS_DATE)
    d_event_orig = _monthly_from(pd.DataFrame(orig_res["monthly_returns"]), "D_lightgbm", FOCUS_DATE)
    d_event_hp = _monthly_from(pd.DataFrame(hp_res["monthly_returns"]), "D_lightgbm", FOCUS_DATE)
    # Limit-rule-only context (original 2dp prices, unrounded limit rules)
    def _metric_block_custom(sid: str) -> dict[str, Any]:
        om = {m: _summary_metric(orig_res["summary"], sid, m) for m in metrics}
        lm = {m: _summary_metric(lr_res["summary"], sid, m) for m in metrics}
        hm = {m: _summary_metric(hp_res["summary"], sid, m) for m in metrics}
        return {
            "original": om,
            "L_orig_prices_hp_rules": lm,
            "hp": hm,
            "diff_L_minus_original": {m: lm[m] - om[m] for m in metrics},
            "diff_hp_minus_L": {m: hm[m] - lm[m] for m in metrics},
        }
    def _event_month_triptych(sid: str) -> dict[str, Any]:
        o = _monthly_from(pd.DataFrame(orig_res["monthly_returns"]), sid, FOCUS_DATE)
        l = _monthly_from(pd.DataFrame(lr_res["monthly_returns"]), sid, FOCUS_DATE)
        h = _monthly_from(pd.DataFrame(hp_res["monthly_returns"]), sid, FOCUS_DATE)
        return {
            "original": {k: o.get(k) for k in ("return", "turnover", "fees")},
            "L_orig_prices_hp_rules": {k: l.get(k) for k in ("return", "turnover", "fees")},
            "hp": {k: h.get(k) for k in ("return", "turnover", "fees")},
            "diff_L_minus_original": {k: (l.get(k, np.nan) - o.get(k, np.nan)) for k in ("return", "turnover", "fees")},
            "diff_hp_minus_L": {k: (h.get(k, np.nan) - l.get(k, np.nan)) for k in ("return", "turnover", "fees")},
        }
    def _limit_reject_counts(res: Mapping[str, Any]) -> dict[str, int]:
        counts: dict[str, int] = {}
        for row in res.get("reject_rows", []):
            reason = str(row.get("reason", ""))
            if reason.startswith("cannot_"):
                counts[reason] = counts.get(reason, 0) + 1
        return counts
    lr_selection_equal = {
        sid: (lr_res["target_sets"][sid] == orig_res["target_sets"][sid])
        for sid in ("D_lightgbm", "E1_inverse_vol", "E2_min_variance")
    }
    lr_context = {
        "definition": "orig_prices_hp_rules: original 2dp prices (so features, model predictions, D selection and the E1 zero-vol fallback at 2024-06-28 are unchanged) but limit_up/limit_down = prev_close*1.10/0.90 without 2dp rounding; market cap still rounded to 2dp (not used by the engine).",
        "selection_sets_equal_original": lr_selection_equal,
        "metrics_by_strategy": {sid: _metric_block_custom(sid) for sid in STRATEGY_ORDER},
        "event_month_2024_06_28": {sid: _event_month_triptych(sid) for sid in STRATEGY_ORDER},
        "limit_rejects_by_variant": {
            "original_2dp": _limit_reject_counts(orig_res),
            "orig_prices_hp_rules": _limit_reject_counts(lr_res),
            "hp_unrounded": _limit_reject_counts(hp_res),
        },
        "orders": {
            "orig_prices_hp_rules": {sid: {k: v for k, v in s.items() if k != "reason_counts"} | {"reason_counts": s["reason_counts"]} for sid, s in lr_res["order_summary"].items()},
        },
    }

    decomp = {
        "seed": FOCUS_SEED,
        "signal_date": FOCUS_DATE,
        "price_variant": "hp_unrounded: same RNG multipliers as original vol_regime, but no round-to-0.01 and limit_up/down = prev_close*1.10/0.90 without 2dp rounding; floor remains 0.01 (never binds).",
        "claim_boundary": "Counterfactual diagnostic only. The synthetic DGP price precision is an engineering setting; results do not estimate real A-share tick-size effects and do not replace the original run.",
        "replay_vs_raw": {k: replay_check.get(k) for k in ("all_replay_equivalent", "all_exact_equal", "weight_audit_fields_equal_excluding_weight_sum", "weight_audit_exact_equal", "weight_audit_weight_sum_max_abs_diff", "monthly_exact_equal", "summary_exact_equal")},
        "E1_additive_decomposition": decomp_metrics,
        "E1_three_part_decomposition": three_part,
        "E1_event_month_decomposition": event_decomp,
        "limit_rule_only_variant": lr_context,
        "E2_context": _metric_block("E2_min_variance"),
        "D_context": _metric_block("D_lightgbm"),
        "A_context": _metric_block("A_equal_weight"),
        "event_month": {
            "orig_E2": {k: e2_event_orig.get(k) for k in ("return", "turnover", "fees")},
            "hp_E2": {k: e2_event_hp.get(k) for k in ("return", "turnover", "fees")},
            "orig_D": {k: d_event_orig.get(k) for k in ("return", "turnover", "fees")},
            "hp_D": {k: d_event_hp.get(k) for k in ("return", "turnover", "fees")},
        },
        "SIM0049_event_target_weights": sim_weights,
        "target_weight_l1_distance_orig_vs_hp_E1_at_event": float(
            (ev_focus.loc[(ev_focus["variant"] == "original_2dp") & (ev_focus["strategy_id"] == "E1_inverse_vol")]
             .set_index("symbol")["target_weight"]
             .sub(ev_focus.loc[(ev_focus["variant"] == "hp_unrounded") & (ev_focus["strategy_id"] == "E1_inverse_vol")].set_index("symbol")["target_weight"], fill_value=0.0)
             .abs().sum())
        ) if len(ev_focus) else None,
        "sim0049_selection_membership": selection_focus,
        "selection_overlap": overlap_summary,
        "orders": {
            "original_2dp": {sid: {k: v for k, v in s.items() if k != "reason_counts"} | {"reason_counts": s["reason_counts"]} for sid, s in orig_res["order_summary"].items()},
            "orig_prices_hp_rules": {sid: {k: v for k, v in s.items() if k != "reason_counts"} | {"reason_counts": s["reason_counts"]} for sid, s in lr_res["order_summary"].items()},
            "hp_unrounded": {sid: {k: v for k, v in s.items() if k != "reason_counts"} | {"reason_counts": s["reason_counts"]} for sid, s in hp_res["order_summary"].items()},
        },
        "market_artefact_context": {
            "orig_low_rows_le_0_10_seed2009": int(stats_by_seed.get(FOCUS_SEED, {}).get("orig_limit_low_rows", np.nan)),
            "orig_low_sell_blocked_seed2009": int(stats_by_seed.get(FOCUS_SEED, {}).get("orig_limit_low_sell_blocked", np.nan)),
            "orig_low_buy_blocked_seed2009": int(stats_by_seed.get(FOCUS_SEED, {}).get("orig_limit_low_buy_blocked", np.nan)),
            "hp_low_sell_blocked_seed2009": int(stats_by_seed.get(FOCUS_SEED, {}).get("hp_limit_low_sell_blocked", np.nan)),
        },
    }
    _write_json(decomp, out_dir / "seed2009_decomposition.json")
    _copy_to_tables(out_dir / "seed2009_decomposition.json", "p2_price_seed2009_decomposition.json")

    # ---- (10) figures
    _make_figures(ev_all, stats_df, out_dir)

    # ---- (11) high-precision results summary JSON
    hp_summary = {
        "hp_seeds": hp_seeds,
        "n_hp_rebalances": int(sum(int(r["hp_e1_n"]) for r in fb_rows)),
        "hp_e1_fallbacks": int(sum(int(r["hp_e1_fallbacks"]) for r in fb_rows)),
        "hp_e2_fallbacks": int(sum(int(r["hp_e2_fallbacks"]) for r in fb_rows)),
        "original_e1_fallbacks_in_hp_seeds": int(sum(int(r["original_e1_fallbacks"]) for r in fb_rows)),
        "original_e2_fallbacks_in_hp_seeds": int(sum(int(r["original_e2_fallbacks"]) for r in fb_rows)),
        "seed2009_replay_equivalent": bool(replay_check.get("all_replay_equivalent")),
        "seed2009_replay_strict_exact": bool(replay_check.get("all_exact_equal")),
        "seed2009_replay_weight_sum_max_abs_diff": replay_check.get("weight_audit_weight_sum_max_abs_diff"),
        "hp_run_wall_s": float(time.perf_counter() - t0),
        "hp_seed_wall_s": {str(seed): float(by_key[("hp_unrounded", seed)]["meta"]["wall_s"]) for seed in hp_seeds},
        "figures": ["reports/synthetic_v2/figures/p2_price_2009_sim0049_path.png", "reports/synthetic_v2/figures/p2_price_low_price_zero_vol_50seeds.png", "reports/synthetic_v2/figures/p2_price_2009_event_weights.png"],
    }
    _write_json(hp_summary, out_dir / "highprec_summary.json")
    return {"results": by_key, "replay_check": replay_check, "decomposition": decomp, "hp_summary": hp_summary}


# ---------------------------------------------------------------------------
# Manifest and CLI
# ---------------------------------------------------------------------------

def _write_manifest(extra: dict[str, Any] | None = None) -> None:
    import platform
    files = []
    for p in sorted(OUT_DIR.glob("*")):
        if p.is_file():
            files.append({"path": p.relative_to(ROOT).as_posix(), "bytes": p.stat().st_size, "sha256": sha256_file(p)})
    table_files = []
    for p in sorted(TABLE_DIR.glob("p2_price_*")):
        if p.is_file():
            table_files.append({"path": p.relative_to(ROOT).as_posix(), "bytes": p.stat().st_size, "sha256": sha256_file(p)})
    fig_files = []
    for p in sorted(FIG_DIR.glob("p2_price_*")):
        if p.is_file():
            fig_files.append({"path": p.relative_to(ROOT).as_posix(), "bytes": p.stat().st_size, "sha256": sha256_file(p)})
    manifest = {
        "generated_utc": utc_now_iso(),
        "script": "scripts/p2_price_precision_audit.py",
        "scope": "synthetic vol_regime data only; methodology/engineering validation; not real-market evidence",
        "config_path": "configs/demo.toml",
        "config_sha256": sha256_file(CONFIG_PATH),
        "current_code_fingerprint": code_fingerprint(),
        "raw_dir": "runs/phase2_minvar/raw",
        "raw_files_sha256": {f"vol_regime_{s}.json": sha256_file(RAW_DIR / f"vol_regime_{s}.json") for s in SEEDS},
        "seeds": list(SEEDS),
        "hp_seeds": list(DEFAULT_HP_SEEDS),
        "price_variants": PRICE_VARIANTS,
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "output_files": files,
        "report_tables": table_files,
        "figures": fig_files,
        "report_markdown": {
            "path": REPORT_PATH.relative_to(ROOT).as_posix(),
            "exists": REPORT_PATH.exists(),
            "bytes": REPORT_PATH.stat().st_size if REPORT_PATH.exists() else None,
            "sha256": sha256_file(REPORT_PATH) if REPORT_PATH.exists() else None,
        },
    }
    if extra:
        manifest.update(extra)
    _write_json(manifest, OUT_DIR / "run_manifest.json")


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="P2.1 price-precision and E1/E2 fallback audit (synthetic only)")
    ap.add_argument("stage", choices=["raw-audit", "market-stats", "pipeline", "all", "manifest"], nargs="?", default="all")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--hp-seeds", default=",".join(str(s) for s in DEFAULT_HP_SEEDS))
    args = ap.parse_args(argv)
    workers = max(1, min(4, int(args.workers)))
    hp_seeds = [int(x) for x in str(args.hp_seeds).split(",") if x.strip()]
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    if args.stage in ("raw-audit", "market-stats", "pipeline", "all"):
        print("[raw-audit] loading 50 raw records ...", flush=True)
        ctx = stage_raw_audit(OUT_DIR)
        print(
            f"[raw-audit] E1 fallback {ctx['fallback_overall']['E1_inverse_vol']['n_fallback']}/{ctx['fallback_overall']['E1_inverse_vol']['n_rebalances']}, "
            f"E2 {ctx['fallback_overall']['E2_min_variance']['n_fallback']}/{ctx['fallback_overall']['E2_min_variance']['n_rebalances']}",
            flush=True,
        )
        stats_ctx = None
        if args.stage in ("market-stats", "pipeline", "all"):
            print(f"[market-stats] rebuilding 50 vol_regime markets with {workers} workers ...", flush=True)
            stats_ctx = stage_market_stats(ctx, workers=workers)
            print(
                f"[market-stats] done in {stats_ctx['summary']['wall_s']:.1f}s; zero60 orig={stats_ctx['summary']['zero60_total_original']} -> hp={stats_ctx['summary']['zero60_total_hp_unrounded']}",
                flush=True,
            )
        if args.stage in ("pipeline", "all"):
            print(f"[pipeline] running original 2009 + high-precision seeds {hp_seeds} with {workers} workers ...", flush=True)
            stage_pipeline(ctx, stats_ctx=stats_ctx, workers=workers, hp_seeds=hp_seeds)
            print("[pipeline] done", flush=True)
        _write_manifest()
    elif args.stage == "manifest":
        _write_manifest()
    print(f"[done] outputs under {OUT_DIR.relative_to(ROOT)} and reports/synthetic_v2/ ...", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
