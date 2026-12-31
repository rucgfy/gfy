"""P0.2 net-return zero-null revision and directional rejection statistics (synthetic only).

This module is self-contained and read-only with respect to historical raw records.
It implements:

* recovery of monthly start equity from initial cash and prior net returns;
* fee add-back (gross) and fee-drag decomposition;
* directional rejection rates with Wilson 95% intervals and Monte Carlo SE;
* independent reference-seed mean sensitivity analysis;
* small hand-checkable helpers used by tests.

All inputs are synthetic Phase-2 / synthetic-v2 raw records. No real-market data.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

import numpy as np
import pandas as pd
from scipy import stats

INITIAL_CASH_DEFAULT = 10_000_000.0
COST_BPS_EACH_SIDE_DEFAULT = 5.0
N_BOOT_DEFAULT = 10_000
BLOCK_LENGTHS_DEFAULT = (1, 3, 6, 12)
PRIMARY_BLOCK_DEFAULT = 6
BOOTSTRAP_SEED_OFFSET_DEFAULT = 20_260_000
REFERENCE_PRECISION_RATIO_MAX = 0.25
REFERENCE_MIN_SEEDS = 30
Z_95 = 1.959963984540054

# IC endpoint definitions. Model ids follow v1 and synthetic-v2 raw records.
IC_LEVEL_DEFS = [
    ("ic_B", "equal_score"),
    ("ic_C", "ridge"),
    ("ic_D", "lightgbm"),
    ("ic_C2", "ridge_c2"),
]
IC_DIFF_DEFS = [
    ("ic_D_minus_C", "lightgbm", "ridge"),
    ("ic_D_minus_B", "lightgbm", "equal_score"),
    ("ic_C_minus_B", "ridge", "equal_score"),
    ("ic_C2_minus_C", "ridge_c2", "ridge"),
    ("ic_D_minus_C2", "lightgbm", "ridge_c2"),
    ("ic_C2_minus_B", "ridge_c2", "equal_score"),
]
# Net-return pair definitions. v1 sets the six non-C2 rows; v2 adds C2 rows.
RET_PAIR_DEFS = [
    ("ret_D_minus_C", "D_lightgbm", "C_ridge"),
    ("ret_D_minus_B", "D_lightgbm", "B_equal_score"),
    ("ret_C_minus_B", "C_ridge", "B_equal_score"),
    ("ret_D_minus_A", "D_lightgbm", "A_equal_weight"),
    ("ret_C_minus_A", "C_ridge", "A_equal_weight"),
    ("ret_B_minus_A", "B_equal_score", "A_equal_weight"),
    ("ret_C2_minus_C", "C2_ridge_interaction", "C_ridge"),
    ("ret_C2_minus_A", "C2_ridge_interaction", "A_equal_weight"),
    ("ret_D_minus_C2", "D_lightgbm", "C2_ridge_interaction"),
    ("ret_C2_minus_B", "C2_ridge_interaction", "B_equal_score"),
]
# Decomposition pair definitions: (pair key, display label, left, right).
PAIR_DEFS = [
    ("D_minus_C", "D-C", "D_lightgbm", "C_ridge"),
    ("D_minus_A", "D-A", "D_lightgbm", "A_equal_weight"),
    ("C_minus_A", "C-A", "C_ridge", "A_equal_weight"),
    ("B_minus_A", "B-A", "B_equal_score", "A_equal_weight"),
    ("D_minus_B", "D-B", "D_lightgbm", "B_equal_score"),
    ("C_minus_B", "C-B", "C_ridge", "B_equal_score"),
    ("C2_minus_C", "C2-C", "C2_ridge_interaction", "C_ridge"),
    ("C2_minus_A", "C2-A", "C2_ridge_interaction", "A_equal_weight"),
    ("D_minus_C2", "D-C2", "D_lightgbm", "C2_ridge_interaction"),
    ("C2_minus_B", "C2-B", "C2_ridge_interaction", "B_equal_score"),
]
MINVAR_PAIR_DEFS = [
    ("E2_minus_D", "E2-D", "E2_min_variance", "D_lightgbm"),
    ("E2_minus_A", "E2-A", "E2_min_variance", "A_equal_weight"),
    ("E2_minus_E1", "E2-E1", "E2_min_variance", "E1_inverse_vol"),
    ("E1_minus_D", "E1-D", "E1_inverse_vol", "D_lightgbm"),
    ("E1_minus_A", "E1-A", "E1_inverse_vol", "A_equal_weight"),
    ("D_minus_A", "D-A", "D_lightgbm", "A_equal_weight"),
]
HEADLINE_PAIRS = {"D_minus_C", "D_minus_A", "C_minus_A", "B_minus_A"}

DEFAULT_BASE_ORDER = [
    "ic_D_minus_C", "ic_D_minus_B", "ic_C_minus_B", "ic_C2_minus_C", "ic_D_minus_C2", "ic_C2_minus_B",
    "ic_D", "ic_C", "ic_B", "ic_C2",
    "ret_D_minus_C", "ret_D_minus_B", "ret_C_minus_B", "ret_D_minus_A", "ret_C_minus_A", "ret_B_minus_A",
    "ret_C2_minus_C", "ret_C2_minus_A", "ret_D_minus_C2", "ret_C2_minus_B",
]


def wilson_interval(k: int, n: int, z: float = Z_95) -> tuple[float, float]:
    """Wilson score interval for a binomial proportion."""
    if n <= 0:
        return float("nan"), float("nan")
    p = k / n
    den = 1.0 + z * z / n
    centre = (p + z * z / (2.0 * n)) / den
    half = z * math.sqrt(p * (1.0 - p) / n + z * z / (4.0 * n * n)) / den
    return max(0.0, centre - half), min(1.0, centre + half)


def proportion_mcse(p: float | None, n: int) -> float:
    """Monte Carlo SE of a proportion: sqrt(p*(1-p)/n)."""
    if n <= 0 or p is None or not np.isfinite(float(p)):
        return float("nan")
    p = float(p)
    return math.sqrt(max(0.0, p * (1.0 - p)) / float(n))


def t_interval(values: Sequence[float] | np.ndarray, alpha: float = 0.05) -> dict[str, Any]:
    """Mean, cross-seed SD, MC SE and two-sided t interval."""
    arr = pd.to_numeric(pd.Series(list(values)), errors="coerce").dropna().to_numpy(dtype=float)
    n = int(arr.size)
    if n == 0:
        return {"n": 0, "mean": None, "sd": None, "se": None, "mcse": None, "ci_low": None, "ci_high": None, "t_crit": None}
    mean = float(arr.mean())
    if n == 1:
        return {"n": 1, "mean": mean, "sd": None, "se": None, "mcse": None, "ci_low": None, "ci_high": None, "t_crit": None}
    sd = float(arr.std(ddof=1))
    se = sd / math.sqrt(n)
    tcrit = float(stats.t.ppf(1.0 - alpha / 2.0, df=n - 1))
    return {
        "n": n,
        "mean": mean,
        "sd": sd,
        "se": se,
        "mcse": se,
        "ci_low": mean - tcrit * se,
        "ci_high": mean + tcrit * se,
        "t_crit": tcrit,
    }


def bootstrap_indices(n: int, block_len: int, n_boot: int, rng: np.random.Generator) -> np.ndarray:
    """Circular block bootstrap index matrix with shape (n_boot, n)."""
    n = int(n)
    if n <= 0:
        return np.empty((0, 0), dtype=int)
    b = max(1, min(int(block_len), n))
    n_blocks = int(np.ceil(n / b))
    starts = rng.integers(0, n, size=(int(n_boot), n_blocks))
    idx = (starts[:, :, None] + np.arange(b)[None, None, :]) % n
    return idx.reshape(int(n_boot), -1)[:, :n]


def _bootstrap_means_from_indices(x: np.ndarray, idx: np.ndarray) -> np.ndarray:
    """Bootstrap means for columns of x using a shared index matrix."""
    n, _k = x.shape
    n_boot = idx.shape[0]
    counts = np.zeros((n_boot, n), dtype=np.float64)
    rows = np.repeat(np.arange(n_boot, dtype=np.int64), n)
    np.add.at(counts, (rows, idx.ravel()), 1.0)
    return (counts @ x) / float(n)


def bootstrap_endpoint_intervals(
    series: Mapping[str, Sequence[float] | pd.Series],
    *,
    block_len: int,
    n_boot: int,
    rng_seed: int,
    fallback_seed: int | None = None,
) -> pd.DataFrame:
    """Circular block bootstrap 95% intervals for monthly endpoint series.

    The RNG stream matches the v1 pre-registered scheme: one default_rng(seed_offset + data_seed)
    per seed/block; endpoints of the maximum length share the index matrix. Endpoints with a
    different number of valid months use default_rng(seed_offset + data_seed + 100000 * block_len),
    matching the v1 analysis fallback.
    """
    prepared: list[tuple[str, np.ndarray]] = []
    for name, values in series.items():
        arr = pd.to_numeric(pd.Series(values), errors="coerce").dropna().to_numpy(dtype=float)
        if arr.size:
            prepared.append((str(name), arr))
    cols = ["endpoint", "n", "mean", "ci_low", "ci_high", "ci_width", "covered_zero", "reject_zero", "positive_reject", "negative_reject", "block_len", "n_boot"]
    if not prepared:
        return pd.DataFrame(columns=cols)
    n_max = max(arr.size for _name, arr in prepared)
    rng = np.random.default_rng(int(rng_seed))
    idx_shared = bootstrap_indices(n_max, int(block_len), int(n_boot), rng)
    results: dict[str, tuple[float, float, float, int]] = {}
    same = [(name, arr) for name, arr in prepared if arr.size == n_max]
    if same:
        x = np.column_stack([arr for _name, arr in same])
        means = _bootstrap_means_from_indices(x, idx_shared)
        qs = np.quantile(means, [0.025, 0.975], axis=0)
        for j, (name, arr) in enumerate(same):
            results[name] = (float(qs[0, j]), float(qs[1, j]), float(arr.mean()), int(arr.size))
    others = [(name, arr) for name, arr in prepared if arr.size != n_max]
    if others:
        seed2 = int(fallback_seed) if fallback_seed is not None else int(rng_seed) + 100000 * int(block_len)
        for name, arr in others:
            rng2 = np.random.default_rng(seed2)
            idx2 = bootstrap_indices(int(arr.size), int(block_len), int(n_boot), rng2)
            means = arr[idx2].mean(axis=1)
            lo, hi = np.quantile(means, [0.025, 0.975])
            results[name] = (float(lo), float(hi), float(arr.mean()), int(arr.size))
    rows = []
    for name, _arr in prepared:
        lo, hi, mean, n = results[name]
        covered = bool(lo <= 0.0 <= hi)
        rows.append({
            "endpoint": name,
            "n": n,
            "mean": mean,
            "ci_low": lo,
            "ci_high": hi,
            "ci_width": float(hi - lo),
            "covered_zero": covered,
            "reject_zero": not covered,
            "positive_reject": bool(lo > 0.0),
            "negative_reject": bool(hi < 0.0),
            "block_len": int(block_len),
            "n_boot": int(n_boot),
        })
    return pd.DataFrame(rows, columns=cols)


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _manifest_hash(manifest: Sequence[Mapping[str, Any]]) -> str:
    h = hashlib.sha256()
    for m in sorted(manifest, key=lambda x: str(x.get("file", ""))):
        h.update(f"{m.get('file', '')}:{m.get('sha256', '')}\n".encode("utf-8"))
    return h.hexdigest()


def condition_sort_key(condition: str) -> tuple[int, float, str]:
    """Deterministic order: null, linear by strength, nonlinear by strength, others."""
    c = str(condition)
    if c == "null":
        return (0, 0.0, c)
    m = re.search(r"_s([0-9]*\.?[0-9]+)$", c)
    strength = float(m.group(1)) if m else 0.0
    if c.startswith("linear"):
        return (1, strength, c)
    if c.startswith("nonlinear"):
        return (2, strength, c)
    return (3, 0.0, c)


def _condition_from_meta(meta: Mapping[str, Any], path: Path, scenario: str) -> str:
    tag = meta.get("tag") or meta.get("condition")
    if tag:
        return str(tag)
    if scenario == "null":
        return "null"
    strength = meta.get("strength")
    if strength is not None:
        try:
            return f"{scenario}_s{float(strength):g}"
        except (TypeError, ValueError):
            pass
    m = re.match(r"^(?P<prefix>.+)_(?P<seed>\d+)$", path.stem)
    if m:
        prefix = m.group("prefix")
        if prefix.startswith(scenario) and not prefix.endswith("_snone"):
            return prefix
    return scenario


def _infer_scenario_seed(meta: Mapping[str, Any], path: Path) -> tuple[str | None, int | None]:
    scenario = meta.get("scenario")
    seed = meta.get("seed")
    m = re.match(r"^(?P<prefix>.+)_(?P<seed>\d+)$", path.stem)
    if seed is None and m:
        try:
            seed = int(m.group("seed"))
        except ValueError:
            seed = None
    if scenario is None and m:
        prefix = m.group("prefix")
        if prefix.startswith("nonlinear"):
            scenario = "nonlinear"
        elif prefix.startswith("linear"):
            scenario = "linear"
        elif prefix.startswith("null"):
            scenario = "null"
        else:
            scenario = prefix.split("_")[0]
    return (str(scenario) if scenario is not None else None, int(seed) if seed is not None else None)


def load_raw_records(directory: str | Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Load raw JSON records from <dir>/raw/*.json or <dir>/*.json (read-only)."""
    base = Path(directory)
    if not base.exists():
        raise FileNotFoundError(f"raw record directory not found: {base}")
    raw_dir = base / "raw"
    search_dir = raw_dir if raw_dir.is_dir() else base
    files = sorted(search_dir.glob("*.json"))
    records: list[dict[str, Any]] = []
    manifest: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    for p in files:
        try:
            raw_bytes = p.read_bytes()
            obj = json.loads(raw_bytes.decode("utf-8"))
        except Exception as exc:  # noqa: BLE001
            skipped.append({"file": p.name, "reason": f"json_error: {exc}"})
            continue
        if not isinstance(obj, dict) or not isinstance(obj.get("monthly_returns"), list) or not obj.get("monthly_returns"):
            skipped.append({"file": p.name, "reason": "not_a_raw_record"})
            continue
        meta = obj.get("meta") if isinstance(obj.get("meta"), Mapping) else {}
        status = meta.get("status")
        if status not in (None, "ok"):
            skipped.append({"file": p.name, "reason": f"status_{status}"})
            continue
        scenario, seed = _infer_scenario_seed(meta, p)
        if scenario is None or seed is None:
            skipped.append({"file": p.name, "reason": "missing_scenario_or_seed"})
            continue
        condition = _condition_from_meta(meta, p, scenario)
        records.append({
            "meta": dict(meta),
            "scenario": scenario,
            "condition": condition,
            "strength": meta.get("strength"),
            "seed": int(seed),
            "source_file": p.name,
            "source_path": str(p),
            "monthly_ic": obj.get("monthly_ic", []) or [],
            "monthly_returns": obj.get("monthly_returns", []) or [],
            "monthly_vol": obj.get("monthly_vol", []) or [],
            "summary": obj.get("summary", []) or [],
        })
        manifest.append({
            "file": p.name,
            "sha256": _sha256_bytes(raw_bytes),
            "bytes": len(raw_bytes),
            "scenario": scenario,
            "condition": condition,
            "seed": int(seed),
            "monthly_return_rows": len(obj.get("monthly_returns", [])),
        })
    records.sort(key=lambda r: (condition_sort_key(r["condition"]), r["seed"]))
    diag = {
        "directory": str(base),
        "search_dir": str(search_dir),
        "n_files_scanned": int(len(files)),
        "n_records_loaded": int(len(records)),
        "skipped": skipped,
        "total_bytes": int(sum(m["bytes"] for m in manifest)),
        "manifest_sha256": _manifest_hash(manifest),
        "manifest": manifest,
    }
    return records, diag


def base_endpoint_order(requested: Sequence[str] | None = None) -> list[str]:
    if requested is not None:
        return [str(e) for e in requested]
    return list(DEFAULT_BASE_ORDER)


def endpoint_series_from_record(record: Mapping[str, Any], requested_endpoints: Sequence[str] | None = None) -> dict[str, pd.Series]:
    """Build base IC and net-return endpoint series for one raw record."""
    out: dict[str, pd.Series] = {}
    ic_rows = record.get("monthly_ic") or []
    if ic_rows:
        ic = pd.DataFrame(ic_rows)
        if {"signal_date", "model_id", "rank_ic"} <= set(ic.columns):
            ic = ic.copy()
            ic["signal_date"] = pd.to_datetime(ic["signal_date"], errors="coerce")
            ic["rank_ic"] = pd.to_numeric(ic["rank_ic"], errors="coerce")
            ic["model_id"] = ic["model_id"].astype(str)
            ic = ic.dropna(subset=["signal_date", "rank_ic", "model_id"])
            wic = ic.pivot_table(index="signal_date", columns="model_id", values="rank_ic", aggfunc="mean").sort_index()
            for name, model in IC_LEVEL_DEFS:
                if model in wic.columns:
                    out[name] = wic[model].dropna().astype(float)
            for name, left, right in IC_DIFF_DEFS:
                if left in wic.columns and right in wic.columns:
                    out[name] = (wic[left] - wic[right]).dropna().astype(float)
    ret_rows = record.get("monthly_returns") or []
    if ret_rows:
        ret = pd.DataFrame(ret_rows)
        net_col = "return" if "return" in ret.columns else ("net_return" if "net_return" in ret.columns else None)
        if net_col is not None and {"signal_date", "strategy_id"} <= set(ret.columns):
            ret = ret.copy()
            ret["signal_date"] = pd.to_datetime(ret["signal_date"], errors="coerce")
            ret[net_col] = pd.to_numeric(ret[net_col], errors="coerce")
            ret["strategy_id"] = ret["strategy_id"].astype(str)
            ret = ret.dropna(subset=["signal_date", net_col, "strategy_id"])
            wrt = ret.pivot_table(index="signal_date", columns="strategy_id", values=net_col, aggfunc="mean").sort_index()
            for name, left, right in RET_PAIR_DEFS:
                if left in wrt.columns and right in wrt.columns:
                    out[name] = (wrt[left] - wrt[right]).dropna().astype(float)
    order = base_endpoint_order(requested_endpoints)
    if requested_endpoints is None:
        order = [e for e in DEFAULT_BASE_ORDER if e in out]
    return {e: out[e].sort_index() for e in order if e in out}


def endpoint_null_basis(endpoint: str, condition: str) -> str:
    """Classify whether a zero-mean null is justified for the endpoint."""
    if str(condition) != "null":
        return "alternative_signal_dgp_not_a_null"
    if endpoint.startswith("ic_"):
        return "zero_mean_justified_under_no_signal_dgp"
    if endpoint.startswith("gross_"):
        return "zero_mean_not_established_fee_addback_keeps_execution_path"
    if endpoint.startswith("drag_"):
        return "zero_mean_not_established_fee_drag_differs"
    return "zero_mean_not_established_net_return"


def _canonical_returns_frame(monthly_returns: Iterable[Mapping[str, Any]] | pd.DataFrame) -> tuple[pd.DataFrame, int]:
    df = monthly_returns.copy() if isinstance(monthly_returns, pd.DataFrame) else pd.DataFrame(list(monthly_returns))
    if df.empty:
        return df, 0
    df = df.copy()
    if "net_return" not in df.columns and "return" in df.columns:
        df = df.rename(columns={"return": "net_return"})
    missing = [c for c in ("signal_date", "strategy_id", "net_return", "fees", "turnover") if c not in df.columns]
    if missing:
        raise ValueError(f"monthly_returns missing required columns: {missing}")
    df["signal_date"] = pd.to_datetime(df["signal_date"], errors="coerce")
    df["strategy_id"] = df["strategy_id"].astype(str)
    for c in ("net_return", "fees", "turnover", "start_equity", "end_equity", "gross_return", "fee_drag"):
        if c in df.columns:
            df[c] = pd.to_numeric(df[c], errors="coerce")
    before = len(df)
    df = df.dropna(subset=["signal_date", "strategy_id", "net_return", "fees", "turnover"])
    return df.reset_index(drop=True), int(before - len(df))


def recover_ledger(
    monthly_returns: Iterable[Mapping[str, Any]] | pd.DataFrame,
    *,
    initial_cash: float,
    cost_bps_each_side: float = COST_BPS_EACH_SIDE_DEFAULT,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Recover start/end equity, fee drag and fee-added-back gross return from monthly rows.

    Engine definitions used: net_return = W_end / W_start - 1, gross_return = (W_end + fees) / W_start - 1,
    hence gross_return - net_return = fees / W_start = fee_drag. Start equity is initial_cash in the
    first period and the prior period end equity afterwards. Turnover is one-way:
    turnover = (buys + sells) / (2 * pre_trade_equity), so fees = 2 * rate * turnover * W_start.
    """
    df, n_dropped = _canonical_returns_frame(monthly_returns)
    diag: dict[str, Any] = {
        "n_observations": int(len(df)),
        "n_strategies": 0,
        "n_dropped_rows": int(n_dropped),
        "max_fee_abs_error": None,
        "max_fee_rel_error": None,
        "max_turnover_abs_error": None,
        "max_implied_rate_abs_error": None,
        "max_identity_residual": None,
        "max_explicit_start_equity_abs_error": None,
        "max_explicit_end_equity_abs_error": None,
        "max_explicit_gross_abs_error": None,
        "max_explicit_drag_abs_error": None,
    }
    if df.empty:
        return pd.DataFrame(), diag
    rate = float(cost_bps_each_side) / 10000.0
    frames: list[pd.DataFrame] = []
    maxes = {k: 0.0 for k in diag if k.startswith("max_")}
    seen_explicit: set[str] = set()
    for sid, g in df.groupby("strategy_id", sort=True):
        g = g.sort_values("signal_date", kind="mergesort").reset_index(drop=True)
        if g["signal_date"].duplicated().any():
            raise ValueError(f"duplicate signal_date for strategy {sid}")
        net = g["net_return"].to_numpy(dtype=float)
        fees = g["fees"].to_numpy(dtype=float)
        turnover = g["turnover"].to_numpy(dtype=float)
        growth = np.cumprod(1.0 + net)
        end_eq = float(initial_cash) * growth
        start_eq = np.empty(len(g), dtype=float)
        start_eq[0] = float(initial_cash)
        if len(g) > 1:
            start_eq[1:] = end_eq[:-1]
        fee_drag = fees / start_eq
        gross = net + fee_drag
        fee_expected = 2.0 * rate * turnover * start_eq
        fee_abs = np.abs(fee_expected - fees)
        fee_rel = fee_abs / np.maximum(1.0, np.abs(fees))
        with np.errstate(divide="ignore", invalid="ignore"):
            turnover_implied = np.where((2.0 * rate * start_eq) > 0, fees / (2.0 * rate * start_eq), np.nan)
            implied_rate = np.where((2.0 * turnover * start_eq) > 0, fees / (2.0 * turnover * start_eq), np.nan)
        turnover_abs = np.abs(turnover_implied - turnover)
        implied_rate_abs = np.abs(implied_rate - rate)
        identity = gross - net - fee_drag
        out = pd.DataFrame({
            "strategy_id": sid,
            "signal_date": g["signal_date"].to_numpy(),
            "net_return": net,
            "fees": fees,
            "turnover": turnover,
            "start_equity": start_eq,
            "end_equity": end_eq,
            "fee_drag": fee_drag,
            "gross_return": gross,
            "fee_expected": fee_expected,
            "fee_abs_error": fee_abs,
            "fee_rel_error": fee_rel,
            "turnover_implied": turnover_implied,
            "turnover_abs_error": turnover_abs,
            "implied_one_way_fee_rate": implied_rate,
            "implied_rate_abs_error": implied_rate_abs,
            "identity_residual": identity,
        })
        if "is_initial_build" in g.columns:
            out["is_initial_build"] = g["is_initial_build"].astype(bool).to_numpy()
        for target, raw_col in (
            ("max_explicit_start_equity_abs_error", "start_equity"),
            ("max_explicit_end_equity_abs_error", "end_equity"),
            ("max_explicit_gross_abs_error", "gross_return"),
            ("max_explicit_drag_abs_error", "fee_drag"),
        ):
            if raw_col in g.columns:
                seen_explicit.add(target)
                explicit = g[raw_col].to_numpy(dtype=float)
                recovered = {"start_equity": start_eq, "end_equity": end_eq, "gross_return": gross, "fee_drag": fee_drag}[raw_col]
                maxes[target] = max(maxes[target], float(np.nanmax(np.abs(explicit - recovered))) if np.isfinite(explicit).any() else 0.0)
        maxes["max_fee_abs_error"] = max(maxes["max_fee_abs_error"], float(fee_abs.max()))
        maxes["max_fee_rel_error"] = max(maxes["max_fee_rel_error"], float(fee_rel.max()))
        valid_t = np.isfinite(turnover_abs)
        if valid_t.any():
            maxes["max_turnover_abs_error"] = max(maxes["max_turnover_abs_error"], float(turnover_abs[valid_t].max()))
        valid_r = np.isfinite(implied_rate_abs)
        if valid_r.any():
            maxes["max_implied_rate_abs_error"] = max(maxes["max_implied_rate_abs_error"], float(implied_rate_abs[valid_r].max()))
        maxes["max_identity_residual"] = max(maxes["max_identity_residual"], float(np.abs(identity).max()))
        frames.append(out)
    diag["n_strategies"] = int(len(frames))
    for k, v in maxes.items():
        diag[k] = float(v) if (k in seen_explicit or k not in {
            "max_explicit_start_equity_abs_error",
            "max_explicit_end_equity_abs_error",
            "max_explicit_gross_abs_error",
            "max_explicit_drag_abs_error",
        }) else None
    ledger = pd.concat(frames, ignore_index=True)
    return ledger, diag


def pair_monthly_differences(
    ledger: pd.DataFrame,
    pairs: Sequence[tuple[str, str, str, str]],
    *,
    scenario: str = "",
    condition: str = "",
    seed: int | None = None,
) -> tuple[pd.DataFrame, list[dict[str, Any]], dict[str, pd.Series]]:
    """Compute monthly gross, fee-drag and net differences for each pair."""
    cols = ["scenario", "condition", "seed", "pair", "pair_label", "left", "right", "signal_date", "net_diff", "gross_diff", "drag_diff", "identity_residual"]
    if ledger.empty:
        return pd.DataFrame(columns=cols), [], {}
    net = ledger.pivot(index="signal_date", columns="strategy_id", values="net_return").sort_index()
    gross = ledger.pivot(index="signal_date", columns="strategy_id", values="gross_return").sort_index()
    drag = ledger.pivot(index="signal_date", columns="strategy_id", values="fee_drag").sort_index()
    monthly_rows: list[dict[str, Any]] = []
    seed_rows: list[dict[str, Any]] = []
    series: dict[str, pd.Series] = {}
    for pair, pair_label, left, right in pairs:
        if left not in net.columns or right not in net.columns:
            continue
        idx = net.index.intersection(gross.index).intersection(drag.index)
        if len(idx) == 0:
            continue
        idx = idx.sort_values()
        nd = (net.loc[idx, left] - net.loc[idx, right]).astype(float)
        gd = (gross.loc[idx, left] - gross.loc[idx, right]).astype(float)
        dd = (drag.loc[idx, left] - drag.loc[idx, right]).astype(float)
        resid = gd - dd - nd
        for dt in idx:
            monthly_rows.append({
                "scenario": scenario,
                "condition": condition,
                "seed": seed,
                "pair": pair,
                "pair_label": pair_label,
                "left": left,
                "right": right,
                "signal_date": dt,
                "net_diff": float(nd.loc[dt]),
                "gross_diff": float(gd.loc[dt]),
                "drag_diff": float(dd.loc[dt]),
                "identity_residual": float(resid.loc[dt]),
            })
        series[f"gross_{pair}"] = gd
        series[f"drag_{pair}"] = dd
        series[f"net_{pair}"] = nd
        seed_rows.append({
            "scenario": scenario,
            "condition": condition,
            "seed": seed,
            "pair": pair,
            "pair_label": pair_label,
            "n_months": int(len(idx)),
            "gross_diff": float(gd.mean()),
            "drag_diff": float(dd.mean()),
            "net_diff": float(nd.mean()),
            "identity_residual_max": float(resid.abs().max()),
        })
    return pd.DataFrame(monthly_rows, columns=cols), seed_rows, series


def decompose_record(
    record: Mapping[str, Any],
    *,
    pairs: Sequence[tuple[str, str, str, str]],
    initial_cash: float,
    cost_bps_each_side: float,
) -> dict[str, Any]:
    """Recover ledger and pair decomposition for one record."""
    ledger, diag = recover_ledger(record.get("monthly_returns", []), initial_cash=initial_cash, cost_bps_each_side=cost_bps_each_side)
    monthly, seed_rows, series = pair_monthly_differences(
        ledger, pairs, scenario=str(record.get("scenario", "")), condition=str(record.get("condition", "")), seed=int(record.get("seed", -1))
    )
    return {"ledger": ledger, "pair_monthly": monthly, "seed_rows": seed_rows, "series": series, "diagnostics": diag}


def summarize_seed_means(
    seed_df: pd.DataFrame,
    *,
    group_cols: Sequence[str],
    value_cols: Sequence[str],
) -> pd.DataFrame:
    """Equal-weight across seeds: mean, SD, MC SE and t interval of per-seed means."""
    if seed_df.empty:
        return pd.DataFrame()
    rows: list[dict[str, Any]] = []
    for key, g in seed_df.groupby(list(group_cols), sort=False, dropna=False):
        key_tuple = key if isinstance(key, tuple) else (key,)
        row: dict[str, Any] = {c: key_tuple[i] for i, c in enumerate(group_cols)}
        row["n_seeds"] = int(len(g))
        if "n_months" in g.columns:
            row["n_months_mean"] = float(pd.to_numeric(g["n_months"], errors="coerce").mean())
        for c in value_cols:
            ti = t_interval(g[c].to_numpy(dtype=float))
            row[f"{c}_mean"] = ti["mean"]
            row[f"{c}_sd_across_seeds"] = ti["sd"]
            row[f"{c}_mcse"] = ti["se"]
            row[f"{c}_t_ci_low"] = ti["ci_low"]
            row[f"{c}_t_ci_high"] = ti["ci_high"]
        rows.append(row)
    return pd.DataFrame(rows)


def summarize_directional(
    intervals: pd.DataFrame,
    *,
    group_cols: Sequence[str],
) -> pd.DataFrame:
    """Directional rejection rates, Wilson 95% intervals, MC SE and contains-zero share."""
    if intervals.empty:
        return pd.DataFrame()
    df = intervals.copy()
    df["ci_low"] = pd.to_numeric(df["ci_low"], errors="coerce")
    df["ci_high"] = pd.to_numeric(df["ci_high"], errors="coerce")
    df["mean"] = pd.to_numeric(df["mean"], errors="coerce")
    df = df.dropna(subset=["ci_low", "ci_high", "mean"]).copy()
    if df.empty:
        return pd.DataFrame()
    lo = df["ci_low"].to_numpy(dtype=float)
    hi = df["ci_high"].to_numpy(dtype=float)
    df["_positive"] = lo > 0.0
    df["_negative"] = hi < 0.0
    df["_two_sided"] = df["_positive"] | df["_negative"]
    df["_contains_zero"] = (lo <= 0.0) & (hi >= 0.0)
    if not np.array_equal(df["_two_sided"].to_numpy(), ~df["_contains_zero"].to_numpy()):
        raise AssertionError("two-sided rejection and contains-zero must be complements")
    rows: list[dict[str, Any]] = []
    for key, g in df.groupby(list(group_cols), sort=False, dropna=False):
        key_tuple = key if isinstance(key, tuple) else (key,)
        row: dict[str, Any] = {c: key_tuple[i] for i, c in enumerate(group_cols)}
        n = int(len(g))
        row["n_seeds"] = n
        for label, col in (
            ("positive_reject", "_positive"),
            ("negative_reject", "_negative"),
            ("two_sided_reject", "_two_sided"),
            ("contains_zero", "_contains_zero"),
        ):
            k = int(g[col].sum())
            p = k / n if n else None
            wl, wh = wilson_interval(k, n)
            row[f"{label}_count"] = k
            row[f"{label}_rate"] = float(p) if p is not None else None
            row[f"{label}_wilson_low"] = wl
            row[f"{label}_wilson_high"] = wh
            row[f"{label}_mcse"] = proportion_mcse(p, n)
        row["mean_estimate_across_seeds"] = float(g["mean"].mean())
        row["sd_estimate_across_seeds"] = float(g["mean"].std(ddof=1)) if n > 1 else None
        row["median_estimate_across_seeds"] = float(g["mean"].median())
        row["mean_ci_width"] = float((g["ci_high"] - g["ci_low"]).mean())
        row["mean_ci_halfwidth"] = float(0.5 * (g["ci_high"] - g["ci_low"]).mean())
        if "n" in g.columns:
            row["mean_n_months"] = float(pd.to_numeric(g["n"], errors="coerce").mean())
        rows.append(row)
    return pd.DataFrame(rows)


def _normal_two_sided_rejection(mu: float | None, sigma: float | None, halfwidth: float | None) -> float | None:
    if mu is None or sigma is None or halfwidth is None:
        return None
    if not (np.isfinite(mu) and np.isfinite(sigma) and np.isfinite(halfwidth)) or sigma <= 0:
        return None
    p_pos = float(stats.norm.sf((halfwidth - mu) / sigma))
    p_neg = float(stats.norm.cdf((-halfwidth - mu) / sigma))
    return float(p_pos + p_neg)


def build_zero_rate_diagnostics(
    directional_primary: pd.DataFrame,
    intervals_primary: pd.DataFrame,
    pair_aggregate_null: pd.DataFrame,
    *,
    block_len: int,
) -> pd.DataFrame:
    """Heuristic normal-approximation diagnostic for observed zero-value rejection rates.

    This is a descriptive consistency check, not exact power. It uses the across-seed SD of
    per-seed means and the average block-bootstrap CI half-width as a fixed threshold. For net
    return endpoints it also evaluates an implied mean equal to minus the fee-drag difference,
    which assumes the gross difference has zero expectation; cash/lot path effects can violate
    that assumption.
    """
    if directional_primary.empty or intervals_primary.empty:
        return pd.DataFrame()
    base = directional_primary.loc[~directional_primary["endpoint"].astype(str).str.startswith(("gross_", "drag_"))].copy()
    pair_map: dict[str, dict[str, Any]] = {}
    if not pair_aggregate_null.empty:
        for r in pair_aggregate_null.to_dict("records"):
            pair_map[str(r["pair"])] = r
    rows: list[dict[str, Any]] = []
    for r in base.to_dict("records"):
        ep = str(r["endpoint"])
        sub = intervals_primary.loc[intervals_primary["endpoint"].astype(str) == ep]
        if sub.empty:
            continue
        seed_means = pd.to_numeric(sub["mean"], errors="coerce").dropna().to_numpy(dtype=float)
        if seed_means.size < 2:
            continue
        sd = float(seed_means.std(ddof=1))
        mean = float(seed_means.mean())
        halfwidth = float(0.5 * (pd.to_numeric(sub["ci_high"]) - pd.to_numeric(sub["ci_low"])).mean())
        row: dict[str, Any] = {
            "endpoint": ep,
            "block_len": int(block_len),
            "observed_two_sided_reject_rate": r.get("two_sided_reject_rate"),
            "observed_positive_reject_rate": r.get("positive_reject_rate"),
            "observed_negative_reject_rate": r.get("negative_reject_rate"),
            "mean_across_seeds": mean,
            "sd_across_seeds": sd,
            "mean_ci_halfwidth": halfwidth,
            "expected_two_sided_if_mean_zero": _normal_two_sided_rejection(0.0, sd, halfwidth),
            "expected_two_sided_if_mean_observed": _normal_two_sided_rejection(mean, sd, halfwidth),
            "implied_mean_from_fee_drag": None,
            "expected_two_sided_if_mean_implied_by_drag": None,
            "basis": endpoint_null_basis(ep, "null"),
        }
        if ep.startswith("ret_"):
            pair_key = ep[len("ret_"):]
            pr = pair_map.get(pair_key)
            if pr is not None and pr.get("drag_diff_mean") is not None:
                implied = -float(pr["drag_diff_mean"])
                row["implied_mean_from_fee_drag"] = implied
                row["expected_two_sided_if_mean_implied_by_drag"] = _normal_two_sided_rejection(implied, sd, halfwidth)
        rows.append(row)
    return pd.DataFrame(rows)


def reference_endpoint_means(
    records: Sequence[Mapping[str, Any]],
    *,
    pairs: Sequence[tuple[str, str, str, str]],
    initial_cash: float,
    cost_bps_each_side: float,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Per-endpoint reference mean across independent reference seeds."""
    rows: list[dict[str, Any]] = []
    diag: dict[str, Any] = {"n_records": 0, "max_fee_rel_error": 0.0, "max_identity_residual": 0.0}
    for rec in records:
        base = endpoint_series_from_record(rec)
        dec = decompose_record(rec, pairs=pairs, initial_cash=initial_cash, cost_bps_each_side=cost_bps_each_side)
        series: dict[str, pd.Series] = dict(base)
        for pair, _label, _left, _right in pairs:
            for prefix in ("gross_", "drag_"):
                key = f"{prefix}{pair}"
                if key in dec["series"]:
                    series[key] = dec["series"][key]
        for ep, s in series.items():
            arr = pd.to_numeric(s, errors="coerce").dropna().to_numpy(dtype=float)
            if arr.size == 0:
                continue
            rows.append({
                "scenario": str(rec.get("scenario", "")),
                "condition": str(rec.get("condition", "")),
                "seed": int(rec.get("seed", -1)),
                "endpoint": ep,
                "n": int(arr.size),
                "mean": float(arr.mean()),
            })
        diag["n_records"] += 1
        for key in ("max_fee_rel_error", "max_identity_residual"):
            v = dec["diagnostics"].get(key)
            if v is not None and np.isfinite(v):
                diag[key] = max(diag[key], float(v))
    if not rows:
        return pd.DataFrame(), diag
    df = pd.DataFrame(rows)
    out: list[dict[str, Any]] = []
    for (scenario, condition, endpoint), g in df.groupby(["scenario", "condition", "endpoint"], sort=False, dropna=False):
        ti = t_interval(g["mean"].to_numpy(dtype=float))
        out.append({
            "scenario": scenario,
            "condition": condition,
            "endpoint": endpoint,
            "n_ref_seeds": ti["n"],
            "ref_mean": ti["mean"],
            "ref_sd_across_seeds": ti["sd"],
            "ref_mcse": ti["se"],
            "ref_ci_low": ti["ci_low"],
            "ref_ci_high": ti["ci_high"],
            "ref_ci_halfwidth": (0.5 * (ti["ci_high"] - ti["ci_low"])) if ti["ci_low"] is not None else None,
            "n_months_mean": float(g["n"].mean()),
        })
    return pd.DataFrame(out), diag


def _rate_block(flags: np.ndarray) -> dict[str, Any]:
    n = int(flags.size)
    k = int(flags.sum())
    p = (k / n) if n else None
    wl, wh = wilson_interval(k, n)
    return {"count": k, "rate": p, "wilson_low": wl, "wilson_high": wh, "mcse": proportion_mcse(p, n)}


def evaluate_reference_sensitivity(
    ref_stats: pd.DataFrame,
    eval_intervals: pd.DataFrame,
    *,
    eval_seeds: Sequence[int] | None = None,
    ref_seeds: Sequence[int] | None = None,
    independence_ok: bool = True,
    min_ref_seeds: int = REFERENCE_MIN_SEEDS,
    ratio_max: float = REFERENCE_PRECISION_RATIO_MAX,
    block_lengths: Sequence[int] | None = None,
) -> pd.DataFrame:
    """Sensitivity of evaluation intervals to an independent reference-mean estimate.

    Shares are sensitivity ranges, not exact coverage. Reference precision is declared adequate
    only when n_ref >= min_ref_seeds and the reference 95% t-CI half-width is at most ratio_max
    times the mean evaluation 95% CI half-width (the synthetic-v2 protocol threshold is 0.25).
    """
    if ref_stats.empty or eval_intervals.empty:
        return pd.DataFrame()
    ev = eval_intervals.copy()
    ev["block_len"] = pd.to_numeric(ev["block_len"], errors="coerce").astype(int)
    ev["ci_low"] = pd.to_numeric(ev["ci_low"], errors="coerce")
    ev["ci_high"] = pd.to_numeric(ev["ci_high"], errors="coerce")
    ev["mean"] = pd.to_numeric(ev["mean"], errors="coerce")
    blocks = [int(b) for b in block_lengths] if block_lengths is not None else sorted(ev["block_len"].unique().tolist())
    rows: list[dict[str, Any]] = []
    for ref in ref_stats.to_dict("records"):
        condition = str(ref["condition"])
        ep = str(ref["endpoint"])
        for block in blocks:
            sub = ev.loc[(ev["condition"].astype(str) == condition) & (ev["endpoint"].astype(str) == ep) & (ev["block_len"] == int(block))]
            if sub.empty:
                continue
            lo = sub["ci_low"].to_numpy(dtype=float)
            hi = sub["ci_high"].to_numpy(dtype=float)
            means = sub["mean"].to_numpy(dtype=float)
            n_eval = int(len(sub))
            ref_mean = ref.get("ref_mean")
            ref_lo = ref.get("ref_ci_low")
            ref_hi = ref.get("ref_ci_high")
            mean_half = float(0.5 * (hi - lo).mean())
            median_half = float(np.median(0.5 * (hi - lo)))
            ratio = (float(ref["ref_ci_halfwidth"]) / mean_half) if (mean_half > 0 and ref.get("ref_ci_halfwidth") is not None) else None
            adequate = bool(
                independence_ok
                and ref.get("n_ref_seeds") is not None
                and int(ref["n_ref_seeds"]) >= int(min_ref_seeds)
                and ratio is not None
                and np.isfinite(ratio)
                and ratio <= float(ratio_max)
            )
            contains_point = (lo <= float(ref_mean)) & (hi >= float(ref_mean)) if ref_mean is not None else np.zeros(n_eval, dtype=bool)
            covers_ci = ((lo <= float(ref_lo)) & (hi >= float(ref_hi))) if (ref_lo is not None and ref_hi is not None) else np.zeros(n_eval, dtype=bool)
            intersects_ci = ((hi >= float(ref_lo)) & (lo <= float(ref_hi))) if (ref_lo is not None and ref_hi is not None) else np.zeros(n_eval, dtype=bool)
            contains_zero = (lo <= 0.0) & (hi >= 0.0)
            row: dict[str, Any] = {
                "scenario": ref.get("scenario"),
                "condition": condition,
                "endpoint": ep,
                "block_len": int(block),
                "n_eval_seeds": n_eval,
                "n_ref_seeds": ref.get("n_ref_seeds"),
                "ref_mean": ref_mean,
                "ref_sd_across_seeds": ref.get("ref_sd_across_seeds"),
                "ref_mcse": ref.get("ref_mcse"),
                "ref_ci_low": ref_lo,
                "ref_ci_high": ref_hi,
                "ref_ci_halfwidth": ref.get("ref_ci_halfwidth"),
                "eval_mean_of_seed_means": float(means.mean()),
                "eval_mean_ci_halfwidth": mean_half,
                "median_eval_ci_halfwidth": median_half,
                "ref_precision_ratio": ratio,
                "reference_precision_adequate": adequate,
                "independence_ok": bool(independence_ok),
                "coverage_status": "参考精度达标（敏感性范围，非精确覆盖率）" if adequate else "覆盖率尚未确认",
                "sensitivity_note": "敏感性范围，不是精确覆盖率；参考均值由独立种子估计",
            }
            for label, flags in (
                ("eval_contains_ref_point", contains_point),
                ("eval_covers_ref_ci", covers_ci),
                ("eval_intersects_ref_ci", intersects_ci),
                ("eval_contains_zero", contains_zero),
            ):
                blk = _rate_block(np.asarray(flags, dtype=bool))
                row[f"{label}_count"] = blk["count"]
                row[f"{label}_rate"] = blk["rate"]
                row[f"{label}_wilson_low"] = blk["wilson_low"]
                row[f"{label}_wilson_high"] = blk["wilson_high"]
                row[f"{label}_mcse"] = blk["mcse"]
            rows.append(row)
    return pd.DataFrame(rows)


def resolve_run_parameters(
    records: Sequence[Mapping[str, Any]],
    *,
    initial_cash: float | None = None,
    cost_bps_each_side: float | None = None,
) -> dict[str, Any]:
    """Resolve initial cash and one-way cost rate from CLI, meta identity, or defaults."""
    ics: list[float] = []
    cbs: list[float] = []
    for rec in records:
        meta = rec.get("meta", {}) or {}
        ident = meta.get("identity", {}) if isinstance(meta.get("identity"), Mapping) else {}
        eff = ident.get("effective_config", {}) if isinstance(ident.get("effective_config"), Mapping) else {}
        ic = meta.get("initial_cash", eff.get("initial_cash"))
        cb = meta.get("cost_bps_each_side", eff.get("cost_bps_each_side"))
        if ic is not None:
            ics.append(float(ic))
        if cb is not None:
            cbs.append(float(cb))
    def _pick(values: list[float], explicit: float | None, default: float, name: str) -> tuple[float, str]:
        if explicit is not None:
            return float(explicit), "cli"
        uniq = sorted({float(v) for v in values if np.isfinite(v)})
        if len(uniq) == 1:
            return uniq[0], "meta"
        if len(uniq) > 1:
            raise ValueError(f"inconsistent {name} in raw metadata: {uniq}")
        return float(default), "default"
    cash, cash_src = _pick(ics, initial_cash, INITIAL_CASH_DEFAULT, "initial_cash")
    cost, cost_src = _pick(cbs, cost_bps_each_side, COST_BPS_EACH_SIDE_DEFAULT, "cost_bps_each_side")
    return {"initial_cash": cash, "initial_cash_source": cash_src, "cost_bps_each_side": cost, "cost_bps_each_side_source": cost_src}


def _update_max(acc: dict[str, Any], diag: Mapping[str, Any]) -> None:
    for k, v in diag.items():
        if v is None:
            continue
        if k.startswith("max_") and isinstance(v, (int, float)) and np.isfinite(float(v)):
            acc[k] = max(float(acc.get(k, 0.0)), float(v))
        elif k in ("n_observations", "n_dropped_rows"):
            acc[k] = int(acc.get(k, 0)) + int(v)


def analyse_records(
    records: Sequence[Mapping[str, Any]],
    *,
    initial_cash: float | None = None,
    cost_bps_each_side: float | None = None,
    n_boot: int = N_BOOT_DEFAULT,
    block_lengths: Sequence[int] = BLOCK_LENGTHS_DEFAULT,
    primary_block: int = PRIMARY_BLOCK_DEFAULT,
    bootstrap_seed_offset: int = BOOTSTRAP_SEED_OFFSET_DEFAULT,
    conditions: Sequence[str] | None = None,
    requested_endpoints: Sequence[str] | None = None,
    pairs: Sequence[tuple[str, str, str, str]] = PAIR_DEFS,
) -> dict[str, Any]:
    """Run full calibration-side analysis on loaded records."""
    if not records:
        raise ValueError("no calibration raw records supplied")
    params = resolve_run_parameters(records, initial_cash=initial_cash, cost_bps_each_side=cost_bps_each_side)
    cash = float(params["initial_cash"])
    cost = float(params["cost_bps_each_side"])
    all_conditions = sorted({r["condition"] for r in records}, key=condition_sort_key)
    if conditions is not None:
        wanted = {str(c) for c in conditions}
        unknown = sorted(wanted - set(all_conditions))
        if unknown:
            raise ValueError(f"requested conditions not found: {unknown}; available={all_conditions}")
        selected = [c for c in all_conditions if c in wanted]
    else:
        selected = all_conditions
    selected_records = [r for r in records if r["condition"] in set(selected)]
    selected_records.sort(key=lambda r: (condition_sort_key(r["condition"]), int(r["seed"])))
    blocks = [int(b) for b in block_lengths]
    intervals_rows: list[dict[str, Any]] = []
    seed_rows: list[dict[str, Any]] = []
    null_ledger_frames: list[pd.DataFrame] = []
    null_pair_frames: list[pd.DataFrame] = []
    diag_acc: dict[str, Any] = {"n_records": 0, "n_records_by_condition": {}, "n_bootstrap_seed_condition": 0, "n_bootstrap_interval_rows": 0}
    missing_requested: set[str] = set()
    computed_conditions: list[str] = []
    for cond in selected:
        cond_records = [r for r in selected_records if r["condition"] == cond]
        if not cond_records:
            continue
        computed_conditions.append(cond)
        diag_acc["n_records_by_condition"][cond] = len(cond_records)
        for rec in cond_records:
            seed = int(rec["seed"])
            series = endpoint_series_from_record(rec, requested_endpoints=requested_endpoints)
            if requested_endpoints is not None:
                missing_requested.update(set(str(e) for e in requested_endpoints) - set(series))
            if not series:
                continue
            dec = decompose_record(rec, pairs=pairs, initial_cash=cash, cost_bps_each_side=cost)
            diag_acc["n_records"] += 1
            _update_max(diag_acc, dec["diagnostics"])
            seed_rows.extend(dec["seed_rows"])
            if cond == "null":
                if not dec["ledger"].empty:
                    led = dec["ledger"].copy()
                    led.insert(0, "seed", seed)
                    led.insert(0, "condition", cond)
                    led.insert(0, "scenario", str(rec["scenario"]))
                    null_ledger_frames.append(led)
                if not dec["pair_monthly"].empty:
                    null_pair_frames.append(dec["pair_monthly"])
            boot_series: dict[str, pd.Series] = dict(series)
            if cond == "null":
                for pair, _label, _left, _right in pairs:
                    for prefix in ("gross_", "drag_"):
                        key = f"{prefix}{pair}"
                        if key in dec["series"]:
                            boot_series[key] = dec["series"][key]
            for block in blocks:
                rng_seed = int(bootstrap_seed_offset) + seed
                iv = bootstrap_endpoint_intervals(
                    boot_series,
                    block_len=int(block),
                    n_boot=int(n_boot),
                    rng_seed=rng_seed,
                    fallback_seed=rng_seed + 100000 * int(block),
                )
                if iv.empty:
                    continue
                iv = iv.copy()
                iv.insert(0, "seed", seed)
                iv.insert(0, "condition", cond)
                iv.insert(0, "scenario", str(rec["scenario"]))
                intervals_rows.extend(iv.to_dict("records"))
        diag_acc["n_bootstrap_seed_condition"] += len(cond_records)
    intervals_all = pd.DataFrame(intervals_rows)
    diag_acc["n_bootstrap_interval_rows"] = int(len(intervals_all))
    diag_acc["missing_requested_endpoints"] = sorted(missing_requested)
    if intervals_all.empty:
        raise ValueError("no intervals produced; check raw records and conditions")
    base_names = [e for e in (requested_endpoints if requested_endpoints is not None else DEFAULT_BASE_ORDER) if e in set(intervals_all["endpoint"])]
    base_mask = intervals_all["endpoint"].isin(base_names)
    directional_all = summarize_directional(intervals_all.loc[base_mask], group_cols=["scenario", "condition", "endpoint", "block_len"])
    null_mask = intervals_all["condition"].astype(str) == "null"
    null_intervals = intervals_all.loc[null_mask].copy()
    directional_null = summarize_directional(null_intervals.loc[null_intervals["endpoint"].isin(base_names)], group_cols=["scenario", "condition", "endpoint", "block_len"])
    for df in (directional_all, directional_null):
        if not df.empty:
            df["zero_null_basis"] = [endpoint_null_basis(str(e), str(c)) for e, c in zip(df["endpoint"], df["condition"])]
    # Decomposition endpoint table for the null condition.
    decomp_frames: list[pd.DataFrame] = []
    if not null_intervals.empty:
        pair_labels = {pair: label for pair, label, _l, _r in pairs}
        for pair, label, _left, _right in pairs:
            for measure, ep in (("gross", f"gross_{pair}"), ("fee_drag", f"drag_{pair}"), ("net", f"ret_{pair}")):
                sub = null_intervals.loc[null_intervals["endpoint"].astype(str) == ep].copy()
                if sub.empty:
                    continue
                sub["pair"] = pair
                sub["pair_label"] = label
                sub["measure"] = measure
                sub["endpoint_original"] = ep
                decomp_frames.append(sub)
    decomp_rows = pd.concat(decomp_frames, ignore_index=True) if decomp_frames else pd.DataFrame()
    decomposition_endpoints = summarize_directional(decomp_rows, group_cols=["scenario", "condition", "pair", "pair_label", "measure", "endpoint_original", "block_len"]) if not decomp_rows.empty else pd.DataFrame()
    if not decomposition_endpoints.empty:
        decomposition_endpoints = decomposition_endpoints.rename(columns={"endpoint_original": "endpoint"})
    pair_seed = pd.DataFrame(seed_rows)
    pair_aggregate = summarize_seed_means(pair_seed, group_cols=["scenario", "condition", "pair", "pair_label"], value_cols=["gross_diff", "drag_diff", "net_diff"]) if not pair_seed.empty else pd.DataFrame()
    if not pair_aggregate.empty:
        pair_aggregate["headline"] = pair_aggregate["pair"].isin(HEADLINE_PAIRS)
    null_ledger = pd.concat(null_ledger_frames, ignore_index=True) if null_ledger_frames else pd.DataFrame()
    null_pairs = pd.concat(null_pair_frames, ignore_index=True) if null_pair_frames else pd.DataFrame()
    # Zero-rate heuristic diagnostics at primary block, null base endpoints.
    zero_diag = pd.DataFrame()
    if not directional_null.empty and not null_intervals.empty:
        dir_primary = directional_null.loc[directional_null["block_len"].astype(int) == int(primary_block)]
        int_primary = null_intervals.loc[null_intervals["block_len"].astype(int) == int(primary_block)]
        pair_null = pair_aggregate.loc[pair_aggregate["condition"].astype(str) == "null"] if not pair_aggregate.empty else pd.DataFrame()
        zero_diag = build_zero_rate_diagnostics(dir_primary, int_primary, pair_null, block_len=int(primary_block))
    counts = {
        "n_loaded_records": int(len(records)),
        "n_selected_records": int(len(selected_records)),
        "conditions_all": all_conditions,
        "conditions_selected": selected,
        "conditions_computed": computed_conditions,
        "n_bootstrap_rows": int(len(intervals_all)),
        "n_null_records": int(sum(1 for r in selected_records if r["condition"] == "null")),
    }
    diag_acc["counts"] = counts
    return {
        "settings": {**params, "n_boot": int(n_boot), "block_lengths": blocks, "primary_block": int(primary_block), "bootstrap_seed_offset": int(bootstrap_seed_offset), "conditions": computed_conditions, "requested_endpoints": list(requested_endpoints) if requested_endpoints is not None else None},
        "counts": counts,
        "diagnostics": diag_acc,
        "intervals_all": intervals_all,
        "intervals_null": null_intervals,
        "directional_all": directional_all,
        "directional_null": directional_null,
        "decomposition_endpoints": decomposition_endpoints,
        "pair_seed": pair_seed,
        "pair_aggregate": pair_aggregate,
        "null_monthly_ledger": null_ledger,
        "null_monthly_pairs": null_pairs,
        "zero_rate_diagnostics": zero_diag,
        "base_endpoint_names": base_names,
    }


def analyse_minvar_decomposition(
    records: Sequence[Mapping[str, Any]],
    *,
    initial_cash: float | None = None,
    cost_bps_each_side: float | None = None,
    pairs: Sequence[tuple[str, str, str, str]] = MINVAR_PAIR_DEFS,
) -> dict[str, Any]:
    """Descriptive fee decomposition for the minimum-variance raw records (50 seeds, v1)."""
    if not records:
        return {"seed": pd.DataFrame(), "aggregate": pd.DataFrame(), "diagnostics": {"n_records": 0}}
    params = resolve_run_parameters(records, initial_cash=initial_cash, cost_bps_each_side=cost_bps_each_side)
    cash = float(params["initial_cash"])
    cost = float(params["cost_bps_each_side"])
    seed_rows: list[dict[str, Any]] = []
    diag_acc: dict[str, Any] = {"n_records": 0, "n_records_by_condition": {}}
    for rec in sorted(records, key=lambda r: int(r["seed"])):
        dec = decompose_record(rec, pairs=pairs, initial_cash=cash, cost_bps_each_side=cost)
        diag_acc["n_records"] += 1
        diag_acc["n_records_by_condition"][rec["condition"]] = diag_acc["n_records_by_condition"].get(rec["condition"], 0) + 1
        _update_max(diag_acc, dec["diagnostics"])
        seed_rows.extend(dec["seed_rows"])
    seed = pd.DataFrame(seed_rows)
    aggregate = summarize_seed_means(seed, group_cols=["scenario", "condition", "pair", "pair_label"], value_cols=["gross_diff", "drag_diff", "net_diff"]) if not seed.empty else pd.DataFrame()
    return {"settings": params, "seed": seed, "aggregate": aggregate, "diagnostics": diag_acc}
