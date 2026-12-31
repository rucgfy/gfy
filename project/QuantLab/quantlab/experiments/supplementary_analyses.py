"""Section-4 post-hoc supplementary analyses on historical synthetic detail.

These analyses are retrospective / exploratory.  They only READ existing synthetic
detail files under ``runs/``; they never retrain models, never modify historical
runs and never rewrite any pre-registered verdict.

Covered questions:
1. Was K=50 really better?  Same-model, same-month paired D50-D30 / D50-D100 /
   D50-A differences with a 6-month circular block bootstrap.
2. Did momentum contribute stably?  Monthly difference-of-differences
   (D-C)_full - (D-C)_remove_momentum for Rank IC and net returns.
3. Was minimum variance worth it?  Within-seed E2-D / E2-E1 / E2-A differences,
   then paired t tests across the 50 volatility-regime seeds.
4. How special was the original sim42 path?  Empirical frequencies of 100
   no-signal seeds at least as positive / at least as extreme in absolute value
   as the demo-clean-01 origin estimate.

Reference values from the task brief are stored in ``REFERENCE_CHECKS`` and used
ONLY for a reproduction cross-check.  They are never inputs to a calculation.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np
import pandas as pd
from scipy import stats

from ..artifacts import PROJECT_ROOT, code_fingerprint, sha256_file, utc_now_iso, write_json
from .phase2_analysis import bootstrap_indices, ci_from_idx, endpoint_series, wilson

BLOCK_LEN = 6
N_BOOT = 10000
BOOT_SEED = 42
ALPHA = 0.05

K_STRATEGIES = ("A_equal_weight", "B_equal_score", "C_ridge", "D_lightgbm")
K_REQUIRED = (30, 50, 100, 300)
MINVAR_STRATEGIES = ("A_equal_weight", "D_lightgbm", "E1_inverse_vol", "E2_min_variance")
MINVAR_PAIR_DEFS = (
    ("E2_minus_D", "E2_min_variance", "D_lightgbm"),
    ("E2_minus_E1", "E2_min_variance", "E1_inverse_vol"),
    ("E2_minus_A", "E2_min_variance", "A_equal_weight"),
)
MINVAR_SUMMARY_FIELDS = (
    "annualized_return",
    "annualized_volatility",
    "sharpe_ratio",
    "max_drawdown",
    "mean_turnover_one_way",
    "total_fees",
    "avg_cash_weight",
    "avg_invested_ratio",
)
MINVAR_METRIC_SPECS = (
    {"metric": "future_realized_vol_ann", "units": "pp_per_year", "source": "vol", "field": None, "scale": 100.0},
    {"metric": "annualized_return", "units": "pp_per_year", "source": "summary", "field": "annualized_return", "scale": 100.0},
    {"metric": "sharpe_ratio", "units": "ratio", "source": "summary", "field": "sharpe_ratio", "scale": 1.0},
    {"metric": "total_fees_cny", "units": "cny_total_58m", "source": "summary", "field": "total_fees", "scale": 1.0},
    {"metric": "mean_turnover_one_way", "units": "pp_per_period", "source": "summary", "field": "mean_turnover_one_way", "scale": 100.0},
    {"metric": "max_drawdown", "units": "pp", "source": "summary", "field": "max_drawdown", "scale": 100.0},
    {"metric": "annualized_volatility_ex_post", "units": "pp_per_year", "source": "summary", "field": "annualized_volatility", "scale": 100.0},
    {"metric": "avg_cash_weight", "units": "pp", "source": "summary", "field": "avg_cash_weight", "scale": 100.0},
)
NULL_ENDPOINTS = (
    "ic_D_minus_C", "ic_D_minus_B", "ic_C_minus_B", "ic_D", "ic_C", "ic_B",
    "ret_D_minus_C", "ret_D_minus_B", "ret_C_minus_B", "ret_D_minus_A", "ret_C_minus_A", "ret_B_minus_A",
)

# Reference values quoted in the task brief / S1.5 report.  They are rounded
# published values, used ONLY for the reproduction cross-check table.
REFERENCE_CHECKS: tuple[dict[str, Any], ...] = (
    {"check_id": "k50_D50_minus_D100_mean", "description": "K=50: D50-D100 paired monthly mean net return diff", "reference": 0.011, "tolerance": 0.001, "unit": "pp/month", "source": "任务书第4节"},
    {"check_id": "k50_D50_minus_D100_ci_low", "description": "K=50: D50-D100 95% block-bootstrap CI lower", "reference": -0.205, "tolerance": 0.001, "unit": "pp/month", "source": "任务书第4节"},
    {"check_id": "k50_D50_minus_D100_ci_high", "description": "K=50: D50-D100 95% block-bootstrap CI upper", "reference": 0.223, "tolerance": 0.001, "unit": "pp/month", "source": "任务书第4节"},
    {"check_id": "momentum_ic_contribution_mean", "description": "Momentum ablation: IC diff-of-diff mean", "reference": 0.02845, "tolerance": 0.0001, "unit": "rank_ic", "source": "任务书第4节"},
    {"check_id": "momentum_ic_contribution_ci_low", "description": "Momentum ablation: IC diff-of-diff 95% CI lower", "reference": -0.00018, "tolerance": 0.0001, "unit": "rank_ic", "source": "任务书第4节"},
    {"check_id": "momentum_ic_contribution_ci_high", "description": "Momentum ablation: IC diff-of-diff 95% CI upper", "reference": 0.05912, "tolerance": 0.0001, "unit": "rank_ic", "source": "任务书第4节"},
    {"check_id": "minvar_E2_minus_D_future_vol", "description": "Min-variance: E2-D future realized vol mean diff", "reference": -1.083, "tolerance": 0.001, "unit": "pp/year", "source": "任务书第4节"},
    {"check_id": "minvar_E2_minus_A_future_vol", "description": "Min-variance: E2-A future realized vol mean diff", "reference": -0.195, "tolerance": 0.001, "unit": "pp/year", "source": "任务书第4节"},
    {"check_id": "minvar_E2_minus_A_annualized_return", "description": "Min-variance: E2-A annualized return mean diff", "reference": -1.373, "tolerance": 0.001, "unit": "pp/year", "source": "任务书第4节"},
    {"check_id": "sim42_ic_ge_origin_count", "description": "Null seeds with D-C mean Rank IC >= sim42 origin", "reference": 4, "tolerance": 0, "unit": "seeds/100", "source": "任务书第4节"},
    {"check_id": "sim42_ic_abs_ge_origin_count", "description": "Null seeds with |D-C mean Rank IC| >= |sim42 origin|", "reference": 6, "tolerance": 0, "unit": "seeds/100", "source": "任务书第4节"},
    {"check_id": "demo_origin_D_minus_C_rank_ic", "description": "demo-clean-01 dev D-C mean Rank IC (origin estimate)", "reference": 0.0418, "tolerance": 0.0001, "unit": "rank_ic", "source": "任务书/S1.5报告 +0.0418"},
    {"check_id": "demo_origin_D_minus_C_net_return", "description": "demo-clean-01 dev D-C mean net return diff (origin estimate)", "reference": 0.1704, "tolerance": 0.001, "unit": "pp/month", "source": "S1.5报告 +0.1704pp"},
)


# ---------------------------------------------------------------------------
# Generic helpers
# ---------------------------------------------------------------------------

def _json_safe(value: Any) -> Any:
    """Convert numpy/pandas scalar values to plain JSON-safe Python values."""

    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    if isinstance(value, (np.bool_, bool)):
        return bool(value)
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating, float)):
        v = float(value)
        return None if not math.isfinite(v) else v
    if isinstance(value, pd.Timestamp):
        return value.isoformat()
    if value is None or value is pd.NA or value is pd.NaT:
        return None
    return value


def _float_array(values: Sequence[float] | pd.Series) -> np.ndarray:
    if isinstance(values, pd.Series):
        s = pd.to_numeric(values, errors="coerce").dropna().astype(float)
    else:
        s = pd.to_numeric(pd.Series(list(values)), errors="coerce").dropna().astype(float)
    return s.to_numpy(dtype=float)


def _require(path: Path, hint: str) -> Path:
    if not path.exists():
        raise FileNotFoundError(f"missing {hint}: {path}")
    return path


def _relative_to_root(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def _k_from_variant(value: Any) -> int | None:
    text = str(value).strip()
    if not text:
        return None
    digits = text.lstrip("Kk").lstrip("0")
    if not digits:
        return 0
    try:
        return int(digits)
    except ValueError:
        return None


def paired_summary(values: Sequence[float] | pd.Series, *, alpha: float = ALPHA) -> dict[str, Any]:
    """Paired monthly / seed-level difference statistics (mean, t CI, p, signs)."""

    arr = _float_array(values)
    n = int(arr.size)
    out: dict[str, Any] = {
        "n": n,
        "alpha": float(alpha),
        "mean": None,
        "sd": None,
        "se": None,
        "t_stat": None,
        "t_ci_low": None,
        "t_ci_high": None,
        "p_two_sided": None,
        "p_one_sided_less": None,
        "p_one_sided_greater": None,
        "p_one_sided_reduction": None,
        "negative_count": 0,
        "positive_count": 0,
        "zero_count": 0,
        "negative_fraction": None,
        "positive_fraction": None,
        "win_rate": None,
    }
    if n == 0:
        return out
    mean = float(arr.mean())
    neg = int((arr < 0).sum())
    pos = int((arr > 0).sum())
    zero = int((arr == 0).sum())
    out.update({
        "mean": mean,
        "negative_count": neg,
        "positive_count": pos,
        "zero_count": zero,
        "negative_fraction": neg / n,
        "positive_fraction": pos / n,
        "win_rate": pos / n,
    })
    if n == 1:
        return out
    sd = float(arr.std(ddof=1))
    se = sd / math.sqrt(n)
    out["sd"] = sd
    out["se"] = se
    if se == 0 or not math.isfinite(se):
        out["t_ci_low"] = mean
        out["t_ci_high"] = mean
        out["p_two_sided"] = 0.0 if mean != 0 else 1.0
        out["p_one_sided_less"] = 0.0 if mean < 0 else (0.5 if mean == 0 else 1.0)
        out["p_one_sided_greater"] = 0.0 if mean > 0 else (0.5 if mean == 0 else 1.0)
        out["p_one_sided_reduction"] = out["p_two_sided"] / 2.0 if mean < 0 else None
        return out
    tstat = mean / se
    tcrit = float(stats.t.ppf(1.0 - alpha / 2.0, df=n - 1))
    out.update({
        "t_stat": float(tstat),
        "t_ci_low": float(mean - tcrit * se),
        "t_ci_high": float(mean + tcrit * se),
        "p_two_sided": float(2.0 * stats.t.sf(abs(tstat), df=n - 1)),
        "p_one_sided_less": float(stats.t.cdf(tstat, df=n - 1)),
        "p_one_sided_greater": float(stats.t.sf(tstat, df=n - 1)),
    })
    out["p_one_sided_reduction"] = out["p_two_sided"] / 2.0 if mean < 0 else None
    return out


def block_bootstrap_summary(
    values: Sequence[float] | pd.Series,
    *,
    block_len: int = BLOCK_LEN,
    n_boot: int = N_BOOT,
    seed: int = BOOT_SEED,
    alpha: float = ALPHA,
) -> dict[str, Any]:
    """Circular block bootstrap 95% CI plus paired t-test diagnostics."""

    arr = _float_array(values)
    if arr.size == 0:
        raise ValueError("block bootstrap requires at least one observation")
    base = paired_summary(arr, alpha=alpha)
    rng = np.random.default_rng(int(seed))
    idx = bootstrap_indices(arr.size, int(block_len), int(n_boot), rng)
    lo, hi = ci_from_idx(arr, idx, alpha)
    boot_means = arr[idx].mean(axis=1)
    out = dict(base)
    out.update({
        "ci_low": float(lo),
        "ci_high": float(hi),
        "ci_method": "circular_block_bootstrap",
        "block_len": int(max(1, min(int(block_len), int(arr.size)))),
        "block_len_requested": int(block_len),
        "n_boot": int(n_boot),
        "boot_seed": int(seed),
        "boot_mean": float(boot_means.mean()),
        "boot_sd": float(boot_means.std(ddof=1)) if int(n_boot) > 1 else None,
    })
    return out


def block_sensitivity_table(
    series_by_comparison: Mapping[str, Sequence[float] | pd.Series],
    *,
    block_lengths: Sequence[int] = (1, 3, 6, 12),
    n_boot: int = N_BOOT,
    seed: int = BOOT_SEED,
) -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    for comparison, values in series_by_comparison.items():
        for block in block_lengths:
            bs = block_bootstrap_summary(values, block_len=int(block), n_boot=n_boot, seed=seed)
            rows.append({
                "comparison": comparison,
                "block_len": int(block),
                "n": int(bs["n"]),
                "mean_diff": bs["mean"],
                "ci_low": bs["ci_low"],
                "ci_high": bs["ci_high"],
                "win_rate": bs["win_rate"],
                "t_stat": bs["t_stat"],
                "p_two_sided": bs["p_two_sided"],
                "n_boot": int(n_boot),
                "boot_seed": int(seed),
                "ci_method": "circular_block_bootstrap",
            })
    return pd.DataFrame(rows)


def empirical_frequency(values: Sequence[float] | pd.Series, origin: float) -> dict[str, Any]:
    """Empirical tail frequencies of ``values`` relative to a fixed ``origin``.

    count_ge_origin  : number of values >= origin
    count_le_origin  : number of values <= origin
    count_abs_ge_origin: number of |values| >= |origin|
    count_same_tail  : ge when origin > 0, le when origin < 0 (abs when origin == 0)
    These are empirical frequencies, NOT p-values.
    """

    arr = _float_array(values)
    n = int(arr.size)
    if n == 0:
        raise ValueError("empirical_frequency requires at least one value")
    origin = float(origin)
    ge = int((arr >= origin).sum())
    le = int((arr <= origin).sum())
    abs_ge = int((np.abs(arr) >= abs(origin)).sum())
    if origin > 0:
        same_tail = ge
    elif origin < 0:
        same_tail = le
    else:
        same_tail = abs_ge
    p_same = same_tail / n
    p_abs = abs_ge / n
    w_same = wilson(same_tail, n)
    w_abs = wilson(abs_ge, n)
    out: dict[str, Any] = {
        "n": n,
        "origin": origin,
        "count_ge_origin": ge,
        "count_le_origin": le,
        "count_abs_ge_origin": abs_ge,
        "count_same_tail": same_tail,
        "fraction_ge_origin": ge / n,
        "fraction_le_origin": le / n,
        "fraction_abs_ge_origin": p_abs,
        "fraction_same_tail": p_same,
        "wilson_same_tail_low": float(w_same[0]),
        "wilson_same_tail_high": float(w_same[1]),
        "wilson_abs_ge_low": float(w_abs[0]),
        "wilson_abs_ge_high": float(w_abs[1]),
        "percentile_rank": float((arr < origin).mean()),
        "mc_se_same_tail": math.sqrt(p_same * (1.0 - p_same) / n),
        "mc_se_abs_ge": math.sqrt(p_abs * (1.0 - p_abs) / n),
        "mean": float(arr.mean()),
        "sd": float(arr.std(ddof=1)) if n > 1 else None,
        "min": float(arr.min()),
        "max": float(arr.max()),
        "q025": float(np.quantile(arr, 0.025)),
        "q05": float(np.quantile(arr, 0.05)),
        "q50": float(np.quantile(arr, 0.50)),
        "q95": float(np.quantile(arr, 0.95)),
        "q975": float(np.quantile(arr, 0.975)),
    }
    return out


# ---------------------------------------------------------------------------
# 1. K=50: same-model, same-month paired differences
# ---------------------------------------------------------------------------

def _k_monthly_series(ks: pd.DataFrame) -> dict[tuple[int, str], pd.Series]:
    out: dict[tuple[int, str], pd.Series] = {}
    for k in K_REQUIRED:
        for strat in K_STRATEGIES:
            sub = ks.loc[(ks["k"] == k) & (ks["strategy_id"] == strat), ["signal_date", "return"]]
            sub = sub.dropna().sort_values("signal_date")
            if not sub.empty:
                out[(k, strat)] = sub.set_index("signal_date")["return"].astype(float)
    return out


def analyze_k50(
    topk_dir: str | Path,
    *,
    block_len: int = BLOCK_LEN,
    n_boot: int = N_BOOT,
    seed: int = BOOT_SEED,
    block_lengths: Sequence[int] = (1, 3, 6, 12),
) -> dict[str, Any]:
    """Same-model same-month paired K comparisons on the sim300 single path."""

    topk = Path(topk_dir)
    returns_path = _require(topk / "monthly_returns.csv", "topk_quarterly monthly_returns.csv")
    inputs: list[Path] = [returns_path]
    df = pd.read_csv(returns_path)
    for col in ("experiment", "variant", "strategy_id", "signal_date", "return"):
        if col not in df.columns:
            raise ValueError(f"topk monthly_returns.csv missing column {col!r}")
    ks = df.loc[df["experiment"] == "K_sweep"].copy()
    if ks.empty:
        raise ValueError("no K_sweep rows in topk monthly_returns.csv")
    ks["signal_date"] = pd.to_datetime(ks["signal_date"])
    ks["k"] = ks["variant"].map(_k_from_variant)
    ks = ks.loc[ks["k"].notna()].copy()
    ks["k"] = ks["k"].astype(int)
    missing_k = [k for k in (30, 50, 100) if k not in set(ks["k"])]
    if missing_k:
        raise ValueError(f"K_sweep missing required K variants: {missing_k}")
    series = _k_monthly_series(ks)
    for k in (30, 50, 100):
        for strat in ("A_equal_weight", "B_equal_score", "C_ridge", "D_lightgbm"):
            if (k, strat) not in series:
                raise ValueError(f"K_sweep missing series K={k} {strat}")
    base_index = series[(50, "D_lightgbm")].index
    monthly = pd.DataFrame(index=base_index)
    monthly.index.name = "signal_date"
    for k in (30, 50, 100):
        monthly[f"B{k}"] = series[(k, "B_equal_score")].reindex(base_index)
        monthly[f"C{k}"] = series[(k, "C_ridge")].reindex(base_index)
        monthly[f"D{k}"] = series[(k, "D_lightgbm")].reindex(base_index)
        if (k, "A_equal_weight") in series:
            monthly[f"A_used_from_K{k}"] = series[(k, "A_equal_weight")].reindex(base_index)
    if (300, "D_lightgbm") in series:
        monthly["D300"] = series[(300, "D_lightgbm")].reindex(base_index)
    a_series = {k: series.get((k, "A_equal_weight")) for k in K_REQUIRED}
    a_frames = [s.reindex(base_index) for s in a_series.values() if s is not None]
    if len(a_frames) == len(K_REQUIRED):
        a_stack = np.vstack([f.to_numpy(dtype=float) for f in a_frames])
        a_maxdiff = float(np.nanmax(np.abs(a_stack - a_stack[0])))
        a_identical = bool(np.allclose(a_stack, a_stack[0], equal_nan=False, rtol=0.0, atol=1e-15))
    else:
        a_maxdiff = None
        a_identical = None
    monthly["A"] = series[(30, "A_equal_weight")].reindex(base_index)
    d300_a_maxdiff = None
    if "D300" in monthly.columns:
        d300_a_maxdiff = float(np.nanmax(np.abs(monthly["D300"].to_numpy(dtype=float) - monthly["A"].to_numpy(dtype=float))))

    comparison_specs = (
        ("D50_minus_D30", "D50", "D30", "required"),
        ("D50_minus_D100", "D50", "D100", "required"),
        ("D50_minus_A", "D50", "A", "required"),
        ("D30_minus_D100", "D30", "D100", "context"),
        ("D30_minus_A", "D30", "A", "context"),
        ("D100_minus_A", "D100", "A", "context"),
        ("D50_minus_C50", "D50", "C50", "context"),
        ("D30_minus_C30", "D30", "C30", "context"),
        ("D100_minus_C100", "D100", "C100", "context"),
        ("B50_minus_B30", "B50", "B30", "context"),
        ("B50_minus_B100", "B50", "B100", "context"),
        ("B50_minus_A", "B50", "A", "context"),
        ("C50_minus_C30", "C50", "C30", "context"),
        ("C50_minus_C100", "C50", "C100", "context"),
        ("C50_minus_A", "C50", "A", "context"),
    )
    diff_series: dict[str, pd.Series] = {}
    pair_rows: list[dict[str, Any]] = []
    for comparison, left, right, role in comparison_specs:
        d = (monthly[left] - monthly[right]).dropna() * 100.0  # percentage points per month
        diff_series[comparison] = d
        bs = block_bootstrap_summary(d, block_len=block_len, n_boot=n_boot, seed=seed)
        pair_rows.append({
            "comparison": comparison,
            "role": role,
            "left": left,
            "right": right,
            "units": "pp_per_month",
            "n_months": int(bs["n"]),
            "mean_diff": bs["mean"],
            "ci_low": bs["ci_low"],
            "ci_high": bs["ci_high"],
            "t_ci_low": bs["t_ci_low"],
            "t_ci_high": bs["t_ci_high"],
            "std_diff": bs["sd"],
            "t_stat": bs["t_stat"],
            "p_two_sided": bs["p_two_sided"],
            "win_rate": bs["win_rate"],
            "positive_count": bs["positive_count"],
            "negative_count": bs["negative_count"],
            "zero_count": bs["zero_count"],
            "block_len": int(bs["block_len"]),
            "n_boot": int(n_boot),
            "boot_seed": int(seed),
            "ci_method": "circular_block_bootstrap",
        })
    pairs = pd.DataFrame(pair_rows)
    monthly_out = monthly.reset_index()
    for comparison in diff_series:
        monthly_out[comparison] = diff_series[comparison].reindex(base_index).to_numpy()

    mean_rows: list[dict[str, Any]] = []
    for k in (30, 50, 100):
        for strat in K_STRATEGIES:
            s = series[(k, strat)]
            mean_rows.append({
                "k": k,
                "strategy_id": strat,
                "n_months": int(s.size),
                "mean_monthly_return": float(s.mean()),
                "mean_monthly_return_pp": float(s.mean() * 100.0),
            })
    for k in (300,):
        for strat in K_STRATEGIES:
            s = series.get((k, strat))
            if s is not None:
                mean_rows.append({
                    "k": k,
                    "strategy_id": strat,
                    "n_months": int(s.size),
                    "mean_monthly_return": float(s.mean()),
                    "mean_monthly_return_pp": float(s.mean() * 100.0),
                })
    means = pd.DataFrame(mean_rows)
    summary_path = topk / "summary.csv"
    if summary_path.exists():
        inputs.append(summary_path)
        sm = pd.read_csv(summary_path)
        if {"experiment", "k_variant", "strategy_id"}.issubset(sm.columns):
            sm = sm.loc[sm["experiment"] == "K_sweep"].copy()
            sm["k"] = pd.to_numeric(sm["k_variant"], errors="coerce").astype("Int64")
            keep = ["k", "strategy_id", "annualized_return", "annualized_volatility", "sharpe_ratio", "max_drawdown", "mean_turnover_one_way", "total_fees", "n_selected_mean"]
            keep = [c for c in keep if c in sm.columns]
            sm = sm[keep].dropna(subset=["k"])
            sm["k"] = sm["k"].astype(int)
            means = means.merge(sm, on=["k", "strategy_id"], how="left")
    means = means.sort_values(["k", "strategy_id"]).reset_index(drop=True)

    ic_identity_rows: list[dict[str, Any]] = []
    ic_path = topk / "monthly_ic.csv"
    if ic_path.exists():
        inputs.append(ic_path)
        ic = pd.read_csv(ic_path)
        kic = ic.loc[ic["experiment"] == "K_sweep"].copy()
        if not kic.empty:
            for model_id, g in kic.groupby("model_id"):
                p = g.pivot_table(index="signal_date", columns="variant", values="rank_ic", aggfunc="mean")
                rng = (p.max(axis=1) - p.min(axis=1)).dropna()
                ic_identity_rows.append({
                    "model_id": str(model_id),
                    "n_months": int(p.shape[0]),
                    "n_variants": int(p.shape[1]),
                    "variants": "|".join(str(x) for x in p.columns),
                    "mean_rank_ic": float(g["rank_ic"].mean()),
                    "max_abs_range_across_k": float(rng.max()) if len(rng) else None,
                    "identical_across_k": bool((rng <= 1e-15).all()) if len(rng) else None,
                })
    ic_identity = pd.DataFrame(ic_identity_rows)
    ic_max_range = float(ic_identity["max_abs_range_across_k"].max()) if not ic_identity.empty else None

    sens = block_sensitivity_table(diff_series, block_lengths=block_lengths, n_boot=n_boot, seed=seed)
    sens.insert(2, "units", "pp_per_month")

    req_pairs = pairs.loc[pairs["role"] == "required"].set_index("comparison")
    checks = {
        "n_months": int(len(monthly)),
        "signal_start": str(base_index.min().date()) if len(base_index) else None,
        "signal_end": str(base_index.max().date()) if len(base_index) else None,
        "a_identical_across_k": a_identical,
        "a_across_k_max_abs_diff": a_maxdiff,
        "d300_equals_a_max_abs_diff": d300_a_maxdiff,
        "required_pairs_n": {k: int(v["n_months"]) for k, v in req_pairs.iterrows()},
        "required_pairs_complete": bool(all(int(v["n_months"]) == int(len(monthly)) for _, v in req_pairs.iterrows())),
        "ic_identity_max_abs_range_across_k": ic_max_range,
        "ic_identity_all_rows_identical": bool(ic_identity["identical_across_k"].all()) if not ic_identity.empty else None,
    }
    ref_row = req_pairs.loc["D50_minus_D100"] if "D50_minus_D100" in req_pairs.index else None
    summary = {
        "status": "ok",
        "exploratory_post_hoc": True,
        "source": _relative_to_root(returns_path, PROJECT_ROOT),
        "sample": {
            "snapshot": "sim300",
            "data_seed": 42,
            "seed_count": 1,
            "n_months": int(len(monthly)),
            "k_values": [30, 50, 100, 300],
            "universe": 300,
            "cost_bps_each_side": 5.0,
        },
        "method": {
            "pairing": "same signal month, same model",
            "interval": "circular block bootstrap, L=6, 10,000 draws, seed=42",
            "units": "percentage points per month (net of 5bp each side)",
        },
        "D50_minus_D100": {
            "mean_diff_pp": float(ref_row["mean_diff"]) if ref_row is not None else None,
            "ci_low_pp": float(ref_row["ci_low"]) if ref_row is not None else None,
            "ci_high_pp": float(ref_row["ci_high"]) if ref_row is not None else None,
            "n_months": int(ref_row["n_months"]) if ref_row is not None else None,
        } if ref_row is not None else None,
        "checks": checks,
        "notes": [
            "Single seed=42 synthetic sim300 path; 58 months; not a multi-seed robustness result.",
            "Rank IC is computed on the full 300-stock cross-section and is invariant to K; K only changes holdings and ledger.",
            "D50-A compares 50 selected stocks with 300 equal-weighted stocks: holdings count and selection both differ; no same-holdings random control exists.",
            "D50-D30 and D50-D100 hold the model fixed and change only K.",
            "Original S1.5 verdicts are not modified; this is a post-hoc exploratory re-analysis.",
        ],
    }
    return {
        "status": "ok",
        "inputs": inputs,
        "tables": {
            "section4_k50_pairs": pairs,
            "section4_k50_monthly_pairs": monthly_out,
            "section4_k50_strategy_means": means,
            "section4_k50_ic_identity": ic_identity,
            "section4_k50_block_sensitivity": sens,
        },
        "summary": summary,
    }


# ---------------------------------------------------------------------------
# 2. Momentum ablation: difference-of-differences
# ---------------------------------------------------------------------------

def _series_from_frame(frame: pd.DataFrame, *, mask: pd.Series, value_col: str) -> pd.Series:
    sub = frame.loc[mask, ["signal_date", value_col]].dropna()
    return sub.set_index("signal_date")[value_col].astype(float).sort_index()


def _demo_consistency(
    ablation_full_ic: pd.DataFrame,
    ablation_full_ret: pd.DataFrame,
    demo_dir: Path,
    full_dc_ic: Mapping[str, float],
    full_dc_ret: Mapping[str, float],
) -> dict[str, Any]:
    """Compare ablation full-variant detail against the demo-clean-01 baseline."""

    ic_path = demo_dir / "research" / "monthly_ic.csv"
    ret_path = demo_dir / "metrics" / "monthly_returns.csv"
    comp_path = demo_dir / "metrics" / "comparisons.csv"
    manifest_path = demo_dir / "manifest.json"
    if not ic_path.exists() or not ret_path.exists():
        return {"status": "not_run", "reason": f"demo baseline detail missing under {demo_dir}"}
    inputs = [ic_path, ret_path]
    demo_ic = pd.read_csv(ic_path)
    demo_ret = pd.read_csv(ret_path)
    if "sample" in demo_ic.columns:
        demo_ic = demo_ic.loc[demo_ic["sample"] == "dev"].copy()
    if "sample" in demo_ret.columns:
        demo_ret = demo_ret.loc[demo_ret["sample"] == "dev"].copy()
    demo_ic["signal_date"] = pd.to_datetime(demo_ic["signal_date"])
    demo_ret["signal_date"] = pd.to_datetime(demo_ret["signal_date"])
    rows: list[dict[str, Any]] = []
    tol = 1e-8
    # Monthly Rank IC / Pearson IC per model.
    ic_merge = ablation_full_ic.merge(
        demo_ic[["signal_date", "model_id", "rank_ic", "pearson_ic"]],
        on=["signal_date", "model_id"], suffixes=("_ablation", "_demo"), how="inner",
    )
    for model_id in sorted(ic_merge["model_id"].dropna().unique()):
        g = ic_merge.loc[ic_merge["model_id"] == model_id]
        for metric in ("rank_ic", "pearson_ic"):
            diff = np.abs(g[f"{metric}_ablation"].to_numpy(float) - g[f"{metric}_demo"].to_numpy(float))
            maxdiff = float(np.nanmax(diff)) if diff.size else None
            rows.append({
                "layer": "ranking", "metric": metric, "scope": str(model_id),
                "n": int(len(g)), "max_abs_diff": maxdiff,
                "ablation_mean": float(g[f"{metric}_ablation"].mean()) if len(g) else None,
                "demo_mean": float(g[f"{metric}_demo"].mean()) if len(g) else None,
                "tolerance": tol, "passed": bool(maxdiff is not None and maxdiff <= tol),
            })
    # Monthly returns / fees / turnover per strategy.
    ret_cols = [c for c in ("return", "gross_return", "fees", "turnover", "start_equity", "end_equity", "fee_drag") if c in ablation_full_ret.columns and c in demo_ret.columns]
    ret_merge = ablation_full_ret.merge(
        demo_ret[["signal_date", "strategy_id"] + ret_cols],
        on=["signal_date", "strategy_id"], suffixes=("_ablation", "_demo"), how="inner",
    )
    for strategy_id in sorted(ret_merge["strategy_id"].dropna().unique()):
        g = ret_merge.loc[ret_merge["strategy_id"] == strategy_id]
        for metric in ret_cols:
            a = g[f"{metric}_ablation"].to_numpy(float)
            b = g[f"{metric}_demo"].to_numpy(float)
            diff = np.abs(a - b)
            maxdiff = float(np.nanmax(diff)) if diff.size else None
            rows.append({
                "layer": "economic", "metric": metric, "scope": str(strategy_id),
                "n": int(len(g)), "max_abs_diff": maxdiff,
                "ablation_mean": float(np.nanmean(a)) if a.size else None,
                "demo_mean": float(np.nanmean(b)) if b.size else None,
                "tolerance": tol, "passed": bool(maxdiff is not None and maxdiff <= tol),
            })
    # Aggregate D-C means and CIs vs the published demo comparisons.csv.
    agg: dict[str, Any] = {"status": "ok"}
    if comp_path.exists():
        inputs.append(comp_path)
        comp = pd.read_csv(comp_path)
        if "sample" in comp.columns:
            comp = comp.loc[comp["sample"] == "dev"].copy()
        aggregate_specs = (
            ("ranking", "lightgbm_minus_ridge", (
                ("rank_ic_mean", "mean_diff"),
                ("rank_ic_ci_low", "ci_low"),
                ("rank_ic_ci_high", "ci_high"),
            )),
            ("economic", "lightgbm_minus_ridge", (
                ("net_return_mean_pp", "mean_diff"),
                ("net_return_ci_low_pp", "ci_low"),
                ("net_return_ci_high_pp", "ci_high"),
            )),
        )
        for layer, comparison, pairs in aggregate_specs:
            cr = comp.loc[(comp["layer"] == layer) & (comp["comparison"] == comparison)]
            if cr.empty:
                continue
            cr = cr.iloc[0]
            if layer == "ranking":
                computed = {"rank_ic_mean": full_dc_ic.get("mean"), "rank_ic_ci_low": full_dc_ic.get("ci_low"), "rank_ic_ci_high": full_dc_ic.get("ci_high")}
            else:
                computed = {"net_return_mean_pp": full_dc_ret.get("mean_pp"), "net_return_ci_low_pp": full_dc_ret.get("ci_low_pp"), "net_return_ci_high_pp": full_dc_ret.get("ci_high_pp")}
            for computed_key, demo_col in pairs:
                if demo_col not in cr.index:
                    continue
                ref_val = float(cr[demo_col])
                got_val = computed.get(computed_key)
                # demo comparisons.csv stores the return mean in decimal; convert to pp for comparison.
                if layer == "economic" and demo_col == "mean_diff":
                    ref_val = ref_val * 100.0
                elif layer == "economic" and demo_col in ("ci_low", "ci_high"):
                    ref_val = ref_val * 100.0
                diff = abs(float(got_val) - ref_val) if got_val is not None else None
                rows.append({
                    "layer": "aggregate", "metric": computed_key, "scope": "D_minus_C",
                    "n": int(cr["n_months"]) if "n_months" in cr.index else 58,
                    "max_abs_diff": diff, "ablation_mean": float(got_val) if got_val is not None else None,
                    "demo_mean": ref_val, "tolerance": tol,
                    "passed": bool(diff is not None and diff <= tol),
                })
        agg["comparisons_csv"] = _relative_to_root(comp_path, PROJECT_ROOT)
    else:
        agg["comparisons_csv"] = None
    if manifest_path.exists():
        inputs.append(manifest_path)
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            agg["demo_code_fingerprint"] = manifest.get("code_version", {}).get("fingerprint")
            agg["demo_created_utc"] = manifest.get("created_utc")
        except Exception:
            pass
    consistency = pd.DataFrame(rows)
    status = "ok" if (not consistency.empty and bool(consistency["passed"].all())) else "mismatch"
    agg.update({
        "status": status,
        "inputs": inputs,
        "rows": rows,
        "table": consistency,
        "n_rows": int(len(consistency)),
        "max_abs_diff": float(consistency["max_abs_diff"].max()) if not consistency.empty else None,
        "all_passed": bool(consistency["passed"].all()) if not consistency.empty else False,
        "tolerance": tol,
        "demo_D_minus_C": {
            "rank_ic_mean": full_dc_ic.get("mean"),
            "rank_ic_ci_low": full_dc_ic.get("ci_low"),
            "rank_ic_ci_high": full_dc_ic.get("ci_high"),
            "net_return_mean_pp": full_dc_ret.get("mean_pp"),
            "net_return_ci_low_pp": full_dc_ret.get("ci_low_pp"),
            "net_return_ci_high_pp": full_dc_ret.get("ci_high_pp"),
        },
    })
    return agg


def analyze_momentum(
    ablation_dir: str | Path,
    demo_dir: str | Path | None = None,
    *,
    block_len: int = BLOCK_LEN,
    n_boot: int = N_BOOT,
    seed: int = BOOT_SEED,
    block_lengths: Sequence[int] = (1, 3, 6, 12),
) -> dict[str, Any]:
    """Monthly (D-C)_full - (D-C)_remove_momentum for rank IC and returns."""

    ab = Path(ablation_dir)
    ic_path = _require(ab / "monthly_ic.csv", "ablation monthly_ic.csv")
    ret_path = _require(ab / "monthly_returns.csv", "ablation monthly_returns.csv")
    inputs: list[Path] = [ic_path, ret_path]
    ic = pd.read_csv(ic_path)
    ret = pd.read_csv(ret_path)
    for col in ("variant", "display_name", "signal_date", "rank_ic"):
        if col not in ic.columns:
            raise ValueError(f"ablation monthly_ic.csv missing column {col!r}")
    for col in ("variant", "display_name", "signal_date", "return", "gross_return", "fee_drag"):
        if col not in ret.columns:
            raise ValueError(f"ablation monthly_returns.csv missing column {col!r}")
    ic["signal_date"] = pd.to_datetime(ic["signal_date"])
    ret["signal_date"] = pd.to_datetime(ret["signal_date"])
    variants = ("full", "remove_momentum")
    ic_series: dict[tuple[str, str], pd.Series] = {}
    for variant in variants:
        for model in ("C", "D"):
            s = _series_from_frame(ic, mask=(ic["variant"] == variant) & (ic["display_name"] == model), value_col="rank_ic")
            if s.empty:
                raise ValueError(f"ablation IC missing variant={variant} model={model}")
            ic_series[(variant, model)] = s
    ret_series: dict[tuple[str, str, str], pd.Series] = {}
    for variant in variants:
        for model in ("C", "D"):
            for col in ("return", "gross_return", "fee_drag"):
                s = _series_from_frame(ret, mask=(ret["variant"] == variant) & (ret["display_name"] == model), value_col=col)
                if s.empty:
                    raise ValueError(f"ablation returns missing variant={variant} model={model} col={col}")
                ret_series[(variant, model, col)] = s
    idx = ic_series[("full", "D")].index
    for s in ic_series.values():
        idx = idx.intersection(s.index)
    for s in ret_series.values():
        idx = idx.intersection(s.index)
    idx = idx.sort_values()
    if len(idx) == 0:
        raise ValueError("no common months across ablation IC and return detail")
    monthly = pd.DataFrame(index=idx)
    monthly.index.name = "signal_date"
    for variant in variants:
        tag = "full" if variant == "full" else "remove_momentum"
        monthly[f"ic_D_{tag}"] = ic_series[(variant, "D")].reindex(idx)
        monthly[f"ic_C_{tag}"] = ic_series[(variant, "C")].reindex(idx)
        monthly[f"ic_D_minus_C_{tag}"] = monthly[f"ic_D_{tag}"] - monthly[f"ic_C_{tag}"]
        monthly[f"net_D_{tag}"] = ret_series[(variant, "D", "return")].reindex(idx)
        monthly[f"net_C_{tag}"] = ret_series[(variant, "C", "return")].reindex(idx)
        monthly[f"net_D_minus_C_{tag}"] = monthly[f"net_D_{tag}"] - monthly[f"net_C_{tag}"]
        monthly[f"gross_D_{tag}"] = ret_series[(variant, "D", "gross_return")].reindex(idx)
        monthly[f"gross_C_{tag}"] = ret_series[(variant, "C", "gross_return")].reindex(idx)
        monthly[f"gross_D_minus_C_{tag}"] = monthly[f"gross_D_{tag}"] - monthly[f"gross_C_{tag}"]
        monthly[f"fee_drag_D_{tag}"] = ret_series[(variant, "D", "fee_drag")].reindex(idx)
        monthly[f"fee_drag_C_{tag}"] = ret_series[(variant, "C", "fee_drag")].reindex(idx)
        monthly[f"fee_drag_D_minus_C_{tag}"] = monthly[f"fee_drag_D_{tag}"] - monthly[f"fee_drag_C_{tag}"]
    monthly["ic_momentum_contribution"] = monthly["ic_D_minus_C_full"] - monthly["ic_D_minus_C_remove_momentum"]
    monthly["net_momentum_contribution"] = monthly["net_D_minus_C_full"] - monthly["net_D_minus_C_remove_momentum"]
    monthly["gross_momentum_contribution"] = monthly["gross_D_minus_C_full"] - monthly["gross_D_minus_C_remove_momentum"]
    monthly["fee_drag_momentum_contribution"] = monthly["fee_drag_D_minus_C_full"] - monthly["fee_drag_D_minus_C_remove_momentum"]
    monthly["net_identity_residual"] = monthly["net_momentum_contribution"] - (monthly["gross_momentum_contribution"] - monthly["fee_drag_momentum_contribution"])
    identity_max = float(np.nanmax(np.abs(monthly["net_identity_residual"].to_numpy(float))))

    specs = (
        ("ranking", "D_minus_C_full", "rank_ic", "ic_D_minus_C_full", False),
        ("ranking", "D_minus_C_remove_momentum", "rank_ic", "ic_D_minus_C_remove_momentum", False),
        ("ranking", "momentum_contribution", "rank_ic", "ic_momentum_contribution", True),
        ("economic_net", "D_minus_C_full", "pp_per_month", "net_D_minus_C_full", False),
        ("economic_net", "D_minus_C_remove_momentum", "pp_per_month", "net_D_minus_C_remove_momentum", False),
        ("economic_net", "momentum_contribution", "pp_per_month", "net_momentum_contribution", True),
        ("economic_gross", "D_minus_C_full", "pp_per_month", "gross_D_minus_C_full", False),
        ("economic_gross", "D_minus_C_remove_momentum", "pp_per_month", "gross_D_minus_C_remove_momentum", False),
        ("economic_gross", "momentum_contribution", "pp_per_month", "gross_momentum_contribution", True),
        ("fee_drag", "D_minus_C_full", "pp_per_month", "fee_drag_D_minus_C_full", False),
        ("fee_drag", "D_minus_C_remove_momentum", "pp_per_month", "fee_drag_D_minus_C_remove_momentum", False),
        ("fee_drag", "momentum_contribution", "pp_per_month", "fee_drag_momentum_contribution", False),
    )
    comp_rows: list[dict[str, Any]] = []
    diff_series: dict[str, pd.Series] = {}
    for layer, comparison, units, col, is_ref in specs:
        d = monthly[col].dropna()
        if units == "pp_per_month":
            d = d * 100.0
        diff_series[f"{layer}__{comparison}"] = d
        bs = block_bootstrap_summary(d, block_len=block_len, n_boot=n_boot, seed=seed)
        comp_rows.append({
            "layer": layer,
            "comparison": comparison,
            "units": units,
            "is_reference": bool(is_ref),
            "n_months": int(bs["n"]),
            "mean_diff": bs["mean"],
            "ci_low": bs["ci_low"],
            "ci_high": bs["ci_high"],
            "t_ci_low": bs["t_ci_low"],
            "t_ci_high": bs["t_ci_high"],
            "std_diff": bs["sd"],
            "t_stat": bs["t_stat"],
            "p_two_sided": bs["p_two_sided"],
            "win_rate": bs["win_rate"],
            "positive_count": bs["positive_count"],
            "negative_count": bs["negative_count"],
            "zero_count": bs["zero_count"],
            "block_len": int(bs["block_len"]),
            "n_boot": int(n_boot),
            "boot_seed": int(seed),
            "ci_method": "circular_block_bootstrap",
        })
    comps = pd.DataFrame(comp_rows)
    sens = block_sensitivity_table(diff_series, block_lengths=block_lengths, n_boot=n_boot, seed=seed)

    # Full variant vs demo-clean-01 baseline.
    summary: dict[str, Any] = {
        "status": "ok",
        "exploratory_post_hoc": True,
        "source": _relative_to_root(ic_path, PROJECT_ROOT),
        "sample": {
            "snapshot": "sim42",
            "data_seed": 42,
            "seed_count": 1,
            "n_months": int(len(monthly)),
            "universe": 60,
            "k": 30,
            "cost_bps_each_side": 5.0,
        },
        "method": {
            "comparison": "(D-C)_full - (D-C)_remove_momentum, per signal month, then block bootstrap",
            "interval": "circular block bootstrap, L=6, 10,000 draws, seed=42",
            "return_decomposition": "net contribution = gross contribution - fee_drag contribution",
        },
        "checks": {
            "n_ic_months": int(ic_series[("full", "D")].size),
            "n_return_months": int(ret_series[("full", "D", "return")].size),
            "n_common_months": int(len(monthly)),
            "identity_net_equals_gross_minus_fee_drag_max_abs": identity_max,
            "full_return_equals_net_return_max_abs": None,
        },
        "notes": [
            "Single seed=42 synthetic sim42 path; 58 months; not a multi-seed robustness result.",
            "Each ablation variant re-selects hyperparameters and retrains Ridge/LightGBM on the reduced factor set; the difference bundles feature removal + re-selection + retraining.",
            "Original ablation verdicts are not modified; the difference-of-differences is the direct test reported here.",
        ],
    }
    if "net_return" in ret.columns:
        nr = ret.loc[ret["variant"] == "full"]
        common = nr[["signal_date", "display_name", "return", "net_return"]].dropna()
        if not common.empty:
            summary["checks"]["full_return_equals_net_return_max_abs"] = float(np.nanmax(np.abs(common["return"].to_numpy(float) - common["net_return"].to_numpy(float))))
    if demo_dir is not None:
        full_dc_ic = block_bootstrap_summary((daily_ic := monthly["ic_D_minus_C_full"].dropna()), block_len=block_len, n_boot=n_boot, seed=seed)
        full_dc_ret = block_bootstrap_summary(monthly["net_D_minus_C_full"].dropna() * 100.0, block_len=block_len, n_boot=n_boot, seed=seed)
        full_dc_ic_map = {"mean": full_dc_ic["mean"], "ci_low": full_dc_ic["ci_low"], "ci_high": full_dc_ic["ci_high"], "mean_pp": full_dc_ic["mean"]}
        full_dc_ret_map = {"mean_pp": full_dc_ret["mean"], "ci_low_pp": full_dc_ret["ci_low"], "ci_high_pp": full_dc_ret["ci_high"]}
        consistency = _demo_consistency(
            ic.loc[ic["variant"] == "full"],
            ret.loc[ret["variant"] == "full"],
            Path(demo_dir),
            full_dc_ic_map,
            full_dc_ret_map,
        )
        if consistency.get("status") in ("ok", "mismatch"):
            table = consistency.pop("table")
            inputs.extend(consistency.pop("inputs", []))
            inputs.extend([Path(demo_dir) / "research" / "monthly_ic.csv", Path(demo_dir) / "metrics" / "monthly_returns.csv"])
            summary["demo_consistency"] = consistency
            summary["demo_D_minus_C"] = {
                "rank_ic_mean": full_dc_ic_map["mean"],
                "rank_ic_ci_low": full_dc_ic_map["ci_low"],
                "rank_ic_ci_high": full_dc_ic_map["ci_high"],
                "net_return_mean_pp": full_dc_ret_map["mean_pp"],
                "net_return_ci_low_pp": full_dc_ret_map["ci_low_pp"],
                "net_return_ci_high_pp": full_dc_ret_map["ci_high_pp"],
            }
        else:
            summary["demo_consistency"] = consistency
            table = pd.DataFrame()
    else:
        summary["demo_consistency"] = {"status": "not_run", "reason": "demo_dir not supplied"}
        table = pd.DataFrame()
    summary["full_vs_remove_momentum"] = {
        "ic_D_minus_C_full": float(monthly["ic_D_minus_C_full"].mean()),
        "ic_D_minus_C_remove_momentum": float(monthly["ic_D_minus_C_remove_momentum"].mean()),
        "net_D_minus_C_full_pp": float(monthly["net_D_minus_C_full"].mean() * 100.0),
        "net_D_minus_C_remove_momentum_pp": float(monthly["net_D_minus_C_remove_momentum"].mean() * 100.0),
    }
    tables = {
        "section4_momentum_comparisons": comps,
        "section4_momentum_monthly": monthly.reset_index(),
        "section4_momentum_block_sensitivity": sens,
    }
    if not table.empty:
        tables["section4_momentum_demo_consistency"] = table
    return {"status": "ok", "inputs": inputs, "tables": tables, "summary": summary}


# ---------------------------------------------------------------------------
# 3. Minimum variance: within-seed differences, then paired t across 50 seeds
# ---------------------------------------------------------------------------

def compute_minvar_seed_metrics(records: Sequence[Mapping[str, Any]]) -> pd.DataFrame:
    """One row per seed: strategy means over the seed's months, before any differencing."""

    rows: list[dict[str, Any]] = []
    for rec in sorted(records, key=lambda r: int(r["meta"]["seed"])):
        meta = rec.get("meta", {})
        seed = int(meta["seed"])
        mv = pd.DataFrame(rec.get("monthly_vol", []))
        mr = pd.DataFrame(rec.get("monthly_returns", []))
        sm = pd.DataFrame(rec.get("summary", []))
        row: dict[str, Any] = {"seed": seed, "n_months": int(meta.get("n_months", 0) or 0)}
        for sid in MINVAR_STRATEGIES:
            if not mv.empty and {"strategy_id", "realized_vol_ann"}.issubset(mv.columns):
                series = pd.to_numeric(mv.loc[mv["strategy_id"] == sid, "realized_vol_ann"], errors="coerce")
                row[f"vol_{sid}"] = float(series.mean()) if len(series) else np.nan
            else:
                row[f"vol_{sid}"] = np.nan
            if not mr.empty and {"strategy_id", "return"}.issubset(mr.columns):
                series = pd.to_numeric(mr.loc[mr["strategy_id"] == sid, "return"], errors="coerce")
                row[f"ret_{sid}"] = float(series.mean()) if len(series) else np.nan
                turns = pd.to_numeric(mr.loc[mr["strategy_id"] == sid, "turnover"], errors="coerce") if "turnover" in mr.columns else pd.Series(dtype=float)
                row[f"turnmean_{sid}"] = float(turns.mean()) if len(turns) else np.nan
                fees = pd.to_numeric(mr.loc[mr["strategy_id"] == sid, "fees"], errors="coerce") if "fees" in mr.columns else pd.Series(dtype=float)
                row[f"feesum_{sid}"] = float(fees.sum()) if len(fees) else np.nan
            else:
                row[f"ret_{sid}"] = np.nan
                row[f"turnmean_{sid}"] = np.nan
                row[f"feesum_{sid}"] = np.nan
            if not sm.empty and "strategy_id" in sm.columns:
                srow = sm.loc[sm["strategy_id"] == sid]
                for field in MINVAR_SUMMARY_FIELDS:
                    if len(srow) and field in srow.columns:
                        val = pd.to_numeric(pd.Series([srow.iloc[0][field]]), errors="coerce").iloc[0]
                        row[f"{field}_{sid}"] = float(val) if pd.notna(val) else np.nan
                    else:
                        row[f"{field}_{sid}"] = np.nan
            else:
                for field in MINVAR_SUMMARY_FIELDS:
                    row[f"{field}_{sid}"] = np.nan
        rows.append(row)
    return pd.DataFrame(rows).sort_values("seed").reset_index(drop=True)


def _minvar_metric_value(seed_df: pd.DataFrame, spec: Mapping[str, Any], sid: str) -> pd.Series:
    if spec["source"] == "vol":
        return pd.to_numeric(seed_df[f"vol_{sid}"], errors="coerce")
    return pd.to_numeric(seed_df[f"{spec['field']}_{sid}"], errors="coerce")


def analyze_minvar(
    minvar_dir: str | Path,
    *,
    block_len: int = BLOCK_LEN,
    n_boot: int = N_BOOT,
    seed: int = BOOT_SEED,
) -> dict[str, Any]:
    """Per-seed differences E2-D / E2-E1 / E2-A, then paired t tests across seeds."""

    root = Path(minvar_dir)
    raw = root / "raw"
    paths = sorted(raw.glob("*.json")) if raw.exists() else []
    if not paths:
        raise FileNotFoundError(f"missing phase2_minvar raw JSON files: {raw}")
    records: list[dict[str, Any]] = []
    inputs: list[Path] = []
    for p in paths:
        rec = json.loads(p.read_text(encoding="utf-8"))
        if rec.get("meta", {}).get("status") != "ok":
            raise ValueError(f"raw record is not ok: {p}")
        records.append(rec)
        inputs.append(p)
    records.sort(key=lambda r: int(r["meta"]["seed"]))
    seeds = [int(r["meta"]["seed"]) for r in records]
    seed_df = compute_minvar_seed_metrics(records)
    if seed_df.empty:
        raise ValueError("no minvar seed metrics computed")
    # Test: within each seed first, then difference; equal weight per seed.
    pair_rows: list[dict[str, Any]] = []
    for pair, left, right in MINVAR_PAIR_DEFS:
        for spec in MINVAR_METRIC_SPECS:
            left_series = _minvar_metric_value(seed_df, spec, left)
            right_series = _minvar_metric_value(seed_df, spec, right)
            diff = (left_series - right_series).dropna() * float(spec["scale"])
            ps = paired_summary(diff)
            pair_rows.append({
                "pair": pair,
                "left": left,
                "right": right,
                "metric": spec["metric"],
                "units": spec["units"],
                "n_seeds": int(ps["n"]),
                "mean_left": float(left_series.mean()) * float(spec["scale"]),
                "mean_right": float(right_series.mean()) * float(spec["scale"]),
                "mean_diff": ps["mean"],
                "t_ci_low": ps["t_ci_low"],
                "t_ci_high": ps["t_ci_high"],
                "sd_diff": ps["sd"],
                "t_stat": ps["t_stat"],
                "p_two_sided": ps["p_two_sided"],
                "p_one_sided_less": ps["p_one_sided_less"],
                "p_one_sided_greater": ps["p_one_sided_greater"],
                "p_one_sided_reduction": ps["p_one_sided_reduction"],
                "negative_count": ps["negative_count"],
                "positive_count": ps["positive_count"],
                "zero_count": ps["zero_count"],
                "negative_fraction": ps["negative_fraction"],
                "win_rate": ps["win_rate"],
            })
    pairs = pd.DataFrame(pair_rows)

    mean_rows: list[dict[str, Any]] = []
    for spec in MINVAR_METRIC_SPECS:
        for sid in MINVAR_STRATEGIES:
            values = (_minvar_metric_value(seed_df, spec, sid).dropna() * float(spec["scale"]))
            ps = paired_summary(values)
            mean_rows.append({
                "metric": spec["metric"],
                "units": spec["units"],
                "strategy_id": sid,
                "n_seeds": int(ps["n"]),
                "mean": ps["mean"],
                "sd": ps["sd"],
                "t_ci_low": ps["t_ci_low"],
                "t_ci_high": ps["t_ci_high"],
                "min": float(values.min()) if len(values) else None,
                "median": float(values.median()) if len(values) else None,
                "max": float(values.max()) if len(values) else None,
            })
    means = pd.DataFrame(mean_rows)

    # Descriptive trade-off ratios (not causal, not a utility function).
    def _pv(pair: str, metric: str, field: str = "mean_diff") -> float | None:
        q = pairs.loc[(pairs["pair"] == pair) & (pairs["metric"] == metric)]
        return float(q.iloc[0][field]) if not q.empty and pd.notna(q.iloc[0][field]) else None
    trade_rows: list[dict[str, Any]] = []
    for pair, _, _ in MINVAR_PAIR_DEFS:
        vol = _pv(pair, "future_realized_vol_ann")
        ret = _pv(pair, "annualized_return")
        sharpe = _pv(pair, "sharpe_ratio")
        fees = _pv(pair, "total_fees_cny")
        turn = _pv(pair, "mean_turnover_one_way")
        mdd = _pv(pair, "max_drawdown")
        vol_red = -vol if vol is not None else None
        trade_rows.append({
            "pair": pair,
            "future_vol_diff_pp": vol,
            "vol_reduction_pp": vol_red,
            "annualized_return_diff_pp": ret,
            "sharpe_diff": sharpe,
            "fees_diff_cny": fees,
            "turnover_diff_pp": turn,
            "max_drawdown_diff_pp": mdd,
            "return_giveup_per_pp_vol": (None if (vol_red is None or ret is None or vol_red <= 0) else -ret / vol_red),
            "fee_increase_per_pp_vol_cny": (None if (vol_red is None or fees is None or vol_red <= 0) else fees / vol_red),
            "turnover_increase_pp_per_pp_vol": (None if (vol_red is None or turn is None or vol_red <= 0) else turn / vol_red),
        })
    tradeoff = pd.DataFrame(trade_rows)

    # Reviewable per-seed differences for the five headline metrics.
    seed_diff = seed_df[["seed", "n_months"]].copy()
    for pair, left, right in MINVAR_PAIR_DEFS:
        for label, source, field, scale in (
            ("future_vol_pp", "vol", None, 100.0),
            ("annualized_return_pp", "summary", "annualized_return", 100.0),
            ("sharpe_ratio", "summary", "sharpe_ratio", 1.0),
            ("total_fees_cny", "summary", "total_fees", 1.0),
            ("mean_turnover_pp", "summary", "mean_turnover_one_way", 100.0),
        ):
            if source == "vol":
                diff = (pd.to_numeric(seed_df[f"vol_{left}"], errors="coerce") - pd.to_numeric(seed_df[f"vol_{right}"], errors="coerce")) * scale
            else:
                diff = (pd.to_numeric(seed_df[f"{field}_{left}"], errors="coerce") - pd.to_numeric(seed_df[f"{field}_{right}"], errors="coerce")) * scale
            seed_diff[f"{pair}__{label}"] = diff.to_numpy()

    # Raw meta + weight audit.
    meta_fps = sorted({str(r["meta"].get("code_fingerprint")) for r in records if r["meta"].get("code_fingerprint")})
    meta_protocols = sorted({str(r["meta"].get("protocol_sha256")) for r in records if r["meta"].get("protocol_sha256")})
    audit_rows: list[dict[str, Any]] = []
    for rec in records:
        for a in rec.get("weight_audit", []):
            if str(a.get("mode")) == "min_variance":
                audit_rows.append(a)
    audit_n = len(audit_rows)
    audit_feasible = int(sum(1 for a in audit_rows if bool(a.get("feasible"))))
    audit_fallback = int(sum(1 for a in audit_rows if bool(a.get("fallback"))))
    audit_weights = [float(a["weight_sum"]) for a in audit_rows if a.get("weight_sum") is not None]
    audit_names = [float(a["n_names"]) for a in audit_rows if a.get("n_names") is not None]
    weight_audit = {
        "n_rows": audit_n,
        "feasible_count": audit_feasible,
        "fallback_count": audit_fallback,
        "all_feasible": bool(audit_n > 0 and audit_feasible == audit_n),
        "no_fallback": bool(audit_fallback == 0),
        "mean_weight_sum": float(np.mean(audit_weights)) if audit_weights else None,
        "mean_n_names": float(np.mean(audit_names)) if audit_names else None,
        "expected_rows_50seeds_x_58months": 50 * 58,
    }

    # Cross-check against the previously published minvar tables, when present.
    published: dict[str, Any] = {}
    pub_seed = root / "seed_metrics.csv"
    if pub_seed.exists():
        inputs.append(pub_seed)
        pub = pd.read_csv(pub_seed)
        cols = [c for c in pub.columns if c in seed_df.columns and c != "seed"]
        merged = pub[["seed"] + cols].merge(seed_df[["seed"] + cols], on="seed", suffixes=("_pub", "_new"))
        diffs = {c: float(np.nanmax(np.abs(merged[f"{c}_pub"].to_numpy(float) - merged[f"{c}_new"].to_numpy(float)))) for c in cols}
        published["seed_metrics"] = {"n_columns": len(cols), "max_abs_diff": max(diffs.values()) if diffs else None, "per_column_max_abs_diff": diffs, "passed": bool(all(v <= 1e-6 for v in diffs.values()))}
    pub_pairs = root / "vol_pairs.csv"
    if pub_pairs.exists():
        inputs.append(pub_pairs)
        pp = pd.read_csv(pub_pairs)
        m = pairs.loc[pairs["metric"] == "future_realized_vol_ann"].merge(
            pp[["pair", "mean_diff_ann_vol", "t_ci_low", "t_ci_high", "negative_count"]], on="pair", how="inner", suffixes=("", "_pub"))
        if not m.empty:
            d_mean = float(np.max(np.abs(m["mean_diff"] - m["mean_diff_ann_vol"] * 100.0)))
            d_lo = float(np.max(np.abs(m["t_ci_low"] - m["t_ci_low_pub"] * 100.0))) if "t_ci_low_pub" in m.columns else None
            d_hi = float(np.max(np.abs(m["t_ci_high"] - m["t_ci_high_pub"] * 100.0))) if "t_ci_high_pub" in m.columns else None
            d_neg = int(np.max(np.abs(m["negative_count"].astype(int) - m["negative_count_pub"].astype(int)))) if "negative_count_pub" in m.columns else 0
            ci_diffs = [v for v in (d_lo, d_hi) if v is not None]
            published["vol_pairs"] = {"mean_max_abs_diff_pp": d_mean, "ci_low_max_abs_diff_pp": d_lo, "ci_high_max_abs_diff_pp": d_hi, "negative_count_max_abs_diff": d_neg, "passed": bool(max([d_mean] + ci_diffs) <= 1e-6 and d_neg == 0)}
    pub_strategy = root / "strategy_metrics.csv"
    if pub_strategy.exists():
        inputs.append(pub_strategy)
        ps = pd.read_csv(pub_strategy)
        pub_metric_map = {
            "annualized_return": "annualized_return",
            "sharpe_ratio": "sharpe_ratio",
            "total_fees_cny": "total_fees",
            "mean_turnover_one_way": "mean_turnover_one_way",
            "max_drawdown": "max_drawdown",
            "annualized_volatility_ex_post": "annualized_volatility",
            "avg_cash_weight": "avg_cash_weight",
        }
        our_scale = {spec["metric"]: float(spec["scale"]) for spec in MINVAR_METRIC_SPECS}
        mm = means.copy()
        mm["published_metric"] = mm["metric"].map(pub_metric_map)
        mm = mm.dropna(subset=["published_metric"])
        mm["expected_pub_mean"] = mm["mean"] / mm["metric"].map(our_scale)
        m = mm.merge(ps[["metric", "strategy_id", "mean"]], left_on=["published_metric", "strategy_id"], right_on=["metric", "strategy_id"], how="inner", suffixes=("", "_pub"))
        if not m.empty:
            d = float(np.max(np.abs(m["expected_pub_mean"] - m["mean_pub"])))
            published["strategy_metrics"] = {"n_rows": int(len(m)), "mean_max_abs_diff": d, "passed": bool(d <= 1e-6)}
    published_all_passed = bool(published) and all(v.get("passed", False) for v in published.values())

    key_pairs = pairs.loc[pairs["metric"].isin(["future_realized_vol_ann", "annualized_return", "sharpe_ratio", "total_fees_cny", "mean_turnover_one_way"])]
    key_summary = key_pairs[["pair", "metric", "units", "n_seeds", "mean_left", "mean_right", "mean_diff", "t_ci_low", "t_ci_high", "p_two_sided", "p_one_sided_less", "negative_count", "positive_count"]].to_dict("records")
    summary = {
        "status": "ok",
        "exploratory_post_hoc": True,
        "source": _relative_to_root(raw, PROJECT_ROOT),
        "sample": {
            "scenario": "vol_regime",
            "seeds": seeds,
            "n_seeds": len(seeds),
            "seed_start": seeds[0] if seeds else None,
            "seed_end": seeds[-1] if seeds else None,
            "seeds_contiguous": bool(seeds == list(range(seeds[0], seeds[-1] + 1))) if seeds else False,
            "n_months_per_seed": sorted({int(x) for x in seed_df["n_months"].tolist()}),
        },
        "method": {
            "order": "per seed: strategy mean over its months, then E2 - comparator; then paired t across seeds (equal weight per seed)",
            "interval": "t 95% CI across seeds; two-sided p; one-sided reduction p = P(T <= t)",
            "seed_count": int(len(seed_df)),
            "primary_risk": "mean next-holding-period realized annualized volatility (monthly_vol.realized_vol_ann)",
        },
        "weight_audit": weight_audit,
        "checks": {
            "meta_code_fingerprints": meta_fps,
            "meta_protocol_sha256": meta_protocols,
            "seed_metric_columns": int(seed_df.shape[1]),
            "published_crosscheck": published,
            "published_all_passed": published_all_passed if published else None,
            "identity_fee_sum_vs_summary_max_abs": float(max(abs(float(seed_df[f"feesum_{s}"].sum() - seed_df[f"total_fees_{s}"].sum())) for s in MINVAR_STRATEGIES)) if all(f"feesum_{s}" in seed_df.columns for s in MINVAR_STRATEGIES) else None,
        },
        "key_pairs": key_summary,
        "tradeoff": tradeoff.to_dict("records"),
        "notes": [
            "Synthetic vol-regime DGP with no planted return-direction signal; 50 seeds (2001-2050), 58 months each.",
            "E1/E2 use the same D top-30 list; E2-D isolates re-weighting (same names). E2-A also differs in holdings count (30 vs 60), stock list and weights.",
            "Paired t treats the 50 independent data seeds as replicates; it does not model serial dependence within a seed because each seed is first collapsed to one number.",
            "Statistical significance of a volatility reduction is not the same as economic value: return, Sharpe, fees and turnover are reported alongside.",
            "Original phase-2 minvar verdicts are not modified; this is a post-hoc exploratory re-analysis.",
        ],
    }
    return {
        "status": "ok",
        "inputs": inputs,
        "tables": {
            "section4_minvar_pairs": pairs,
            "section4_minvar_strategy_means": means,
            "section4_minvar_tradeoff": tradeoff,
            "section4_minvar_seed_diffs": seed_diff,
        },
        "summary": summary,
    }


# ---------------------------------------------------------------------------
# 4. How special was sim42?  Origin estimate vs 100 null seeds
# ---------------------------------------------------------------------------

def _demo_origin_series(demo_dir: str | Path) -> dict[str, Any]:
    demo = Path(demo_dir)
    ic_path = _require(demo / "research" / "monthly_ic.csv", "demo research/monthly_ic.csv")
    ret_path = _require(demo / "metrics" / "monthly_returns.csv", "demo metrics/monthly_returns.csv")
    inputs: list[Path] = [ic_path, ret_path]
    ic = pd.read_csv(ic_path)
    ret = pd.read_csv(ret_path)
    if "sample" in ic.columns:
        ic = ic.loc[ic["sample"] == "dev"].copy()
    if "sample" in ret.columns:
        ret = ret.loc[ret["sample"] == "dev"].copy()
    rec = {
        "meta": {"scenario": "demo", "seed": 42, "status": "ok"},
        "monthly_ic": ic[["signal_date", "model_id", "rank_ic", "n"]].to_dict("records"),
        "monthly_returns": ret[["signal_date", "strategy_id", "return"]].to_dict("records"),
    }
    series = endpoint_series(rec)
    means = {k: float(v.mean()) for k, v in series.items()}
    out: dict[str, Any] = {"means": means, "inputs": inputs, "n_months_ic": int(ic["signal_date"].nunique()), "n_months_returns": int(ret["signal_date"].nunique())}
    comp_path = demo / "metrics" / "comparisons.csv"
    if comp_path.exists():
        inputs.append(comp_path)
        comp = pd.read_csv(comp_path)
        if "sample" in comp.columns:
            comp = comp.loc[comp["sample"] == "dev"].copy()
        checks: dict[str, Any] = {}
        for layer, key in (("ranking", "ic_D_minus_C"), ("economic", "ret_D_minus_C")):
            row = comp.loc[(comp["layer"] == layer) & (comp["comparison"] == "lightgbm_minus_ridge")]
            if not row.empty:
                r = row.iloc[0]
                if layer == "ranking":
                    got = means.get("ic_D_minus_C")
                else:
                    got = means.get("ret_D_minus_C")
                checks[key] = {
                    "mean_diff": float(r["mean_diff"]),
                    "ci_low": float(r["ci_low"]),
                    "ci_high": float(r["ci_high"]),
                    "n_months": int(r["n_months"]),
                    "max_abs_diff_mean": abs(float(got) - float(r["mean_diff"])) if got is not None else None,
                    "t_stat": float(r["t_stat"]) if "t_stat" in r.index and pd.notna(r["t_stat"]) else None,
                }
        out["comparisons"] = checks
    manifest_path = demo / "manifest.json"
    if manifest_path.exists():
        inputs.append(manifest_path)
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            out["demo_code_fingerprint"] = manifest.get("code_version", {}).get("fingerprint")
            out["demo_created_utc"] = manifest.get("created_utc")
        except Exception:
            pass
    out["inputs"] = inputs
    return out


def _null_l6_rejections(
    records: Sequence[Mapping[str, Any]],
    *,
    endpoints: Sequence[str] = ("ic_D_minus_C", "ret_D_minus_C"),
    block_len: int = BLOCK_LEN,
    n_boot: int = N_BOOT,
    seed_offset: int = 20260000,
) -> dict[tuple[int, str], dict[str, Any]]:
    """Recompute per-seed L=6 CI exclusion flags exactly like phase2_analysis."""

    out: dict[tuple[int, str], dict[str, Any]] = {}
    for rec in records:
        seed = int(rec["meta"]["seed"])
        series = endpoint_series(rec)
        arrays = {ep: series[ep].to_numpy(dtype=float) for ep in endpoints if ep in series}
        if not arrays:
            continue
        n = max(len(a) for a in arrays.values())
        rng = np.random.default_rng(int(seed_offset) + seed)
        idx = bootstrap_indices(n, int(block_len), int(n_boot), rng)
        for ep, arr in arrays.items():
            if arr.size != n:
                rng_e = np.random.default_rng(int(seed_offset) + seed + 100000 * int(block_len))
                idx_e = bootstrap_indices(arr.size, int(block_len), int(n_boot), rng_e)
            else:
                idx_e = idx
            lo, hi = ci_from_idx(arr, idx_e)
            out[(seed, ep)] = {
                "ci_low": float(lo),
                "ci_high": float(hi),
                "positive_reject": bool(lo > 0.0),
                "negative_reject": bool(hi < 0.0),
                "reject_zero": bool(lo > 0.0 or hi < 0.0),
            }
    return out


def analyze_sim42(
    calibration_dir: str | Path,
    demo_dir: str | Path,
    *,
    published_tables_dir: str | Path | None = None,
    block_len: int = BLOCK_LEN,
    n_boot: int = N_BOOT,
    seed_offset: int = 20260000,
    recompute_rejections: bool = True,
) -> dict[str, Any]:
    """Compare the demo-clean-01 origin estimate with 100 no-signal seeds."""

    raw = Path(calibration_dir) / "raw"
    paths = sorted(raw.glob("null_*.json")) if raw.exists() else []
    if not paths:
        raise FileNotFoundError(f"missing phase2 calibration null raw JSON files: {raw}")
    records: list[dict[str, Any]] = []
    inputs: list[Path] = []
    for p in paths:
        rec = json.loads(p.read_text(encoding="utf-8"))
        if rec.get("meta", {}).get("status") != "ok":
            raise ValueError(f"null raw record is not ok: {p}")
        if str(rec.get("meta", {}).get("scenario")) != "null":
            raise ValueError(f"unexpected scenario in null raw file: {p}")
        records.append(rec)
        inputs.append(p)
    records.sort(key=lambda r: int(r["meta"]["seed"]))
    seeds = [int(r["meta"]["seed"]) for r in records]
    null_rows: list[dict[str, Any]] = []
    for rec in records:
        seed = int(rec["meta"]["seed"])
        series = endpoint_series(rec)
        row: dict[str, Any] = {"seed": seed, "n_months": int(rec["meta"].get("n_months", 0) or 0)}
        for ep in NULL_ENDPOINTS:
            row[ep] = float(series[ep].mean()) if ep in series else np.nan
        null_rows.append(row)
    null_df = pd.DataFrame(null_rows).sort_values("seed").reset_index(drop=True)
    l6: dict[tuple[int, str], dict[str, Any]] = {}
    if recompute_rejections:
        l6 = _null_l6_rejections(records, block_len=block_len, n_boot=n_boot, seed_offset=seed_offset)
        for ep in ("ic_D_minus_C", "ret_D_minus_C"):
            null_df[f"{ep}_L6_ci_low"] = [l6.get((int(s), ep), {}).get("ci_low", np.nan) for s in null_df["seed"]]
            null_df[f"{ep}_L6_ci_high"] = [l6.get((int(s), ep), {}).get("ci_high", np.nan) for s in null_df["seed"]]
            null_df[f"{ep}_L6_positive_reject"] = [l6.get((int(s), ep), {}).get("positive_reject", np.nan) for s in null_df["seed"]]
            null_df[f"{ep}_L6_negative_reject"] = [l6.get((int(s), ep), {}).get("negative_reject", np.nan) for s in null_df["seed"]]

    origin = _demo_origin_series(demo_dir)
    inputs.extend(origin["inputs"])
    freq_rows: list[dict[str, Any]] = []
    for ep in NULL_ENDPOINTS:
        if ep not in origin["means"]:
            continue
        f = empirical_frequency(null_df[ep].to_numpy(dtype=float), origin["means"][ep])
        role = "reference_IC" if ep == "ic_D_minus_C" else ("reference_return" if ep == "ret_D_minus_C" else "secondary")
        freq_rows.append({
            "endpoint": ep,
            "role": role,
            "origin_demo_mean": origin["means"][ep],
            "null_n": f["n"],
            "null_mean": f["mean"],
            "null_sd": f["sd"],
            "null_min": f["min"],
            "null_max": f["max"],
            "null_q025": f["q025"],
            "null_q05": f["q05"],
            "null_q50": f["q50"],
            "null_q95": f["q95"],
            "null_q975": f["q975"],
            "count_ge_origin": f["count_ge_origin"],
            "fraction_ge_origin": f["fraction_ge_origin"],
            "count_le_origin": f["count_le_origin"],
            "fraction_le_origin": f["fraction_le_origin"],
            "count_abs_ge_origin": f["count_abs_ge_origin"],
            "fraction_abs_ge_origin": f["fraction_abs_ge_origin"],
            "count_same_tail": f["count_same_tail"],
            "fraction_same_tail": f["fraction_same_tail"],
            "wilson_same_tail_low": f["wilson_same_tail_low"],
            "wilson_same_tail_high": f["wilson_same_tail_high"],
            "wilson_abs_ge_low": f["wilson_abs_ge_low"],
            "wilson_abs_ge_high": f["wilson_abs_ge_high"],
            "percentile_rank": f["percentile_rank"],
            "mc_se_same_tail": f["mc_se_same_tail"],
            "mc_se_abs_ge": f["mc_se_abs_ge"],
        })
    freqs = pd.DataFrame(freq_rows)

    # Cross-check against previously published phase-2 tables when available.
    published: dict[str, Any] = {}
    pub_dir = Path(published_tables_dir) if published_tables_dir is not None else None
    if pub_dir is not None:
        pub_seed = pub_dir / "phase2_seed_endpoint_estimates.csv"
        if pub_seed.exists():
            inputs.append(pub_seed)
            pub = pd.read_csv(pub_seed, keep_default_na=False)
            pub = pub.loc[pub["scenario"] == "null"]
            diffs: dict[str, float] = {}
            for ep in NULL_ENDPOINTS:
                g = pub.loc[pub["endpoint"] == ep].set_index("seed")["mean"].astype(float)
                if g.empty:
                    continue
                h = null_df.set_index("seed")[ep].astype(float)
                common = g.index.intersection(h.index)
                if len(common):
                    diffs[ep] = float(np.max(np.abs(g.loc[common].to_numpy(float) - h.loc[common].to_numpy(float))))
            published["seed_endpoint_estimates"] = {"n_endpoints": len(diffs), "max_abs_diff": max(diffs.values()) if diffs else None, "passed": bool(diffs and max(diffs.values()) <= 1e-9)}
        pub_rej = pub_dir / "phase2_rejection_rates.csv"
        if pub_rej.exists():
            inputs.append(pub_rej)
            pr = pd.read_csv(pub_rej, keep_default_na=False)
            pr = pr.loc[(pr["scenario"] == "null") & (pr["block_len"].astype(int) == int(block_len))]
            if recompute_rejections:
                counts: dict[str, Any] = {}
                ok = True
                for ep in ("ic_D_minus_C", "ret_D_minus_C"):
                    row = pr.loc[pr["endpoint"] == ep]
                    if row.empty:
                        continue
                    r = row.iloc[0]
                    seed_flags = [l6[(int(s), ep)] for s in seeds if (int(s), ep) in l6]
                    rec_count = int(sum(1 for f in seed_flags if f["reject_zero"]))
                    rec_pos = int(sum(1 for f in seed_flags if f["positive_reject"]))
                    rec_neg = int(sum(1 for f in seed_flags if f["negative_reject"]))
                    counts[ep] = {"recomputed": {"reject": rec_count, "positive": rec_pos, "negative": rec_neg}, "published": {"reject": int(r["reject_count"]), "positive": int(r["positive_reject_count"]), "negative": int(r["negative_reject_count"])}}
                    ok = ok and rec_count == int(r["reject_count"]) and rec_pos == int(r["positive_reject_count"]) and rec_neg == int(r["negative_reject_count"])
                published["rejection_rates"] = {"block_len": int(block_len), "counts": counts, "passed": bool(ok)}
    published_all_passed = bool(published) and all(v.get("passed", False) for v in published.values())

    summary_l6: dict[str, Any] = {}
    for ep in ("ic_D_minus_C", "ret_D_minus_C"):
        if not l6:
            break
        flags = [l6[(int(s), ep)] for s in seeds if (int(s), ep) in l6]
        summary_l6[ep] = {
            "n_seeds": len(flags),
            "reject_zero_count": int(sum(1 for f in flags if f["reject_zero"])),
            "positive_reject_count": int(sum(1 for f in flags if f["positive_reject"])),
            "negative_reject_count": int(sum(1 for f in flags if f["negative_reject"])),
            "block_len": int(block_len),
            "n_boot": int(n_boot),
            "seed_offset": int(seed_offset),
            "ci_method": "circular_block_bootstrap",
        }
    primary_ic = freqs.loc[freqs["endpoint"] == "ic_D_minus_C"].iloc[0] if (freqs["endpoint"] == "ic_D_minus_C").any() else None
    primary_ret = freqs.loc[freqs["endpoint"] == "ret_D_minus_C"].iloc[0] if (freqs["endpoint"] == "ret_D_minus_C").any() else None
    freq_by_ep = freqs.set_index("endpoint") if not freqs.empty else freqs
    summary = {
        "status": "ok",
        "exploratory_post_hoc": True,
        "source": _relative_to_root(raw, PROJECT_ROOT),
        "sample": {
            "null_seeds": seeds,
            "n_null_seeds": len(seeds),
            "seed_start": seeds[0] if seeds else None,
            "seed_end": seeds[-1] if seeds else None,
            "null_scenario": "null (frozen sim42 generator, data seed only changed)",
            "n_months_per_seed": sorted({int(x) for x in null_df["n_months"].tolist()}),
            "origin_run": "demo-clean-01 (sim42, seed=42, dev 2020-2024, 58 months, single path)",
        },
        "method": {
            "statistic": "per-seed mean over 58 months of each paired endpoint; compare demo origin mean against the 100 null seed means",
            "empirical_frequency": "count_ge_origin = #(null mean >= origin); count_abs_ge_origin = #(|null mean| >= |origin|); NOT a p-value",
            "l6_context": "recomputed L=6 circular block bootstrap 95% CI per null seed, matching phase2_analysis convention (n_boot=10000, seed_offset=20260000+seed)",
        },
        "origin_demo": {
            "D_minus_C_rank_ic_mean": origin["means"].get("ic_D_minus_C"),
            "D_minus_C_net_return_mean_pp": (origin["means"].get("ret_D_minus_C") * 100.0) if origin["means"].get("ret_D_minus_C") is not None else None,
            "n_months_ic": origin["n_months_ic"],
            "n_months_returns": origin["n_months_returns"],
            "demo_code_fingerprint": origin.get("demo_code_fingerprint"),
            "demo_created_utc": origin.get("demo_created_utc"),
            "comparisons_csv": origin.get("comparisons"),
        },
        "primary_ic": _json_safe(primary_ic.to_dict()) if primary_ic is not None else None,
        "primary_return": _json_safe(primary_ret.to_dict()) if primary_ret is not None else None,
        "l6_context": summary_l6,
        "checks": {
            "null_meta_code_fingerprints": sorted({str(r["meta"].get("code_fingerprint")) for r in records if r["meta"].get("code_fingerprint")}),
            "null_meta_protocol_sha256": sorted({str(r["meta"].get("protocol_sha256")) for r in records if r["meta"].get("protocol_sha256")}),
            "origin_demo_comparisons_max_abs_diff": {k: v.get("max_abs_diff_mean") for k, v in (origin.get("comparisons") or {}).items()},
            "published_crosscheck": published,
            "published_all_passed": published_all_passed if published else None,
        },
        "notes": [
            "4/100 etc. are empirical frequencies under a finite Monte Carlo sample of 100 no-signal paths, NOT p-values and not adjusted for multiple endpoints or for having inspected the baseline path during development.",
            "sim42 is one fixed path already used for design/selection in S1/S1.5 (in-sample in the sense of repeated inspection), whereas null seeds 1001-1100 are fresh paths; the comparison therefore describes how unusual that one path is, not a confirmatory test.",
            "The demo-clean-01 run predates the phase-2 run (code-fingerprint 66c9505d... vs fbab4dde...) and used a different entry point; phase2_baseline_check reproduces its seed-42 D-C endpoints to 1e-8, and the ablation full variant matches the demo monthly detail exactly (see momentum section).",
            "Only the demo dev 58 months are used; 2025 holdout is not used.",
            "Original verdicts are not modified; this is a post-hoc exploratory re-analysis.",
        ],
    }
    return {
        "status": "ok",
        "inputs": inputs,
        "tables": {
            "section4_sim42_null_frequencies": freqs,
            "section4_sim42_null_seed_endpoints": null_df,
        },
        "summary": summary,
    }


# ---------------------------------------------------------------------------
# Reference reproduction table
# ---------------------------------------------------------------------------

def _find_row(df: pd.DataFrame, **conds: Any) -> pd.Series | None:
    if df is None or df.empty:
        return None
    mask = pd.Series(True, index=df.index)
    for key, value in conds.items():
        if key not in df.columns:
            return None
        mask &= df[key] == value
    sub = df.loc[mask]
    return sub.iloc[0] if not sub.empty else None


def _recomputed_reference_values(results: Mapping[str, Any]) -> dict[str, Any]:
    vals: dict[str, Any] = {}
    k50 = results.get("k50") or {}
    if k50.get("status") == "ok":
        row = _find_row(k50["tables"].get("section4_k50_pairs"), comparison="D50_minus_D100")
        if row is not None:
            vals["k50_D50_minus_D100_mean"] = float(row["mean_diff"])
            vals["k50_D50_minus_D100_ci_low"] = float(row["ci_low"])
            vals["k50_D50_minus_D100_ci_high"] = float(row["ci_high"])
    mom = results.get("momentum") or {}
    if mom.get("status") == "ok":
        row = _find_row(mom["tables"].get("section4_momentum_comparisons"), layer="ranking", comparison="momentum_contribution")
        if row is not None:
            vals["momentum_ic_contribution_mean"] = float(row["mean_diff"])
            vals["momentum_ic_contribution_ci_low"] = float(row["ci_low"])
            vals["momentum_ic_contribution_ci_high"] = float(row["ci_high"])
        demo_dc = mom["summary"].get("demo_D_minus_C") or {}
        if demo_dc.get("rank_ic_mean") is not None:
            vals.setdefault("demo_origin_D_minus_C_rank_ic", float(demo_dc["rank_ic_mean"]))
            vals.setdefault("demo_origin_D_minus_C_net_return", float(demo_dc["net_return_mean_pp"]))
    minv = results.get("minvar") or {}
    if minv.get("status") == "ok":
        pairs = minv["tables"].get("section4_minvar_pairs")
        for check_id, pair, metric in (
            ("minvar_E2_minus_D_future_vol", "E2_minus_D", "future_realized_vol_ann"),
            ("minvar_E2_minus_A_future_vol", "E2_minus_A", "future_realized_vol_ann"),
            ("minvar_E2_minus_A_annualized_return", "E2_minus_A", "annualized_return"),
        ):
            row = _find_row(pairs, pair=pair, metric=metric)
            if row is not None:
                vals[check_id] = float(row["mean_diff"])
    sim = results.get("sim42") or {}
    if sim.get("status") == "ok":
        row = _find_row(sim["tables"].get("section4_sim42_null_frequencies"), endpoint="ic_D_minus_C")
        if row is not None:
            vals["sim42_ic_ge_origin_count"] = int(row["count_ge_origin"])
            vals["sim42_ic_abs_ge_origin_count"] = int(row["count_abs_ge_origin"])
        origin = sim["summary"].get("origin_demo") or {}
        if origin.get("D_minus_C_rank_ic_mean") is not None:
            vals["demo_origin_D_minus_C_rank_ic"] = float(origin["D_minus_C_rank_ic_mean"])
        if origin.get("D_minus_C_net_return_mean_pp") is not None:
            vals["demo_origin_D_minus_C_net_return"] = float(origin["D_minus_C_net_return_mean_pp"])
    return vals


def build_reference_checks(results: Mapping[str, Any]) -> pd.DataFrame:
    """Compare recomputed values with the rounded reference values from the brief."""

    vals = _recomputed_reference_values(results)
    rows: list[dict[str, Any]] = []
    for spec in REFERENCE_CHECKS:
        cid = spec["check_id"]
        recomputed = vals.get(cid)
        ref = spec["reference"]
        tol = spec["tolerance"]
        if recomputed is None:
            status = "not_run"
            abs_diff = None
            passed = None
        else:
            status = "ok"
            abs_diff = abs(float(recomputed) - float(ref))
            passed = bool(abs_diff <= float(tol) + 1e-12)
        rows.append({
            "check_id": cid,
            "description": spec["description"],
            "reference": ref,
            "recomputed": recomputed,
            "abs_diff": abs_diff,
            "tolerance": tol,
            "unit": spec["unit"],
            "status": status,
            "passed": passed,
            "source": spec["source"],
        })
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# Figures (optional, matplotlib)
# ---------------------------------------------------------------------------

def build_figures(results: Mapping[str, Any], figures_dir: str | Path) -> list[Path]:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    out_dir = Path(figures_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []

    k50 = results.get("k50") or {}
    if k50.get("status") == "ok":
        pairs = k50["tables"]["section4_k50_pairs"]
        sel = ["D50_minus_D30", "D50_minus_D100", "D50_minus_A", "D100_minus_A", "D30_minus_A", "D30_minus_D100"]
        sub = pairs.loc[pairs["comparison"].isin(sel)].copy()
        sub["order"] = sub["comparison"].map({c: i for i, c in enumerate(sel)})
        sub = sub.sort_values("order")
        fig, ax = plt.subplots(figsize=(8.5, 4.6))
        y = np.arange(len(sub))
        err_lo = sub["mean_diff"].to_numpy(float) - sub["ci_low"].to_numpy(float)
        err_hi = sub["ci_high"].to_numpy(float) - sub["mean_diff"].to_numpy(float)
        colors = ["#1f4e79" if (lo > 0 or hi < 0) else "#7f7f7f" for lo, hi in zip(sub["ci_low"], sub["ci_high"])]
        ax.errorbar(sub["mean_diff"], y, xerr=[err_lo, err_hi], fmt="o", ecolor="#444444", capsize=4, color="#1f4e79", zorder=3)
        for yi, (_, r), c in zip(y, sub.iterrows(), colors):
            ax.plot([r["mean_diff"]], [yi], marker="o", color=c, markersize=7, zorder=4)
        ax.axvline(0.0, color="#aa3333", linewidth=1.0, linestyle="--")
        ax.set_yticks(y)
        ax.set_yticklabels(sub["comparison"].tolist())
        ax.set_xlabel("paired monthly net return difference (pp/month)")
        ax.set_title("sim300 K sweep: same-model paired diffs (L=6 block bootstrap 95% CI)\nSynthetic data, single seed=42, 58 months; exploratory")
        ax.grid(axis="x", alpha=0.25)
        fig.tight_layout()
        path = out_dir / "section4_k50_pairs.png"
        fig.savefig(path, dpi=140)
        plt.close(fig)
        written.append(path)

    mom = results.get("momentum") or {}
    if mom.get("status") == "ok":
        monthly = mom["tables"]["section4_momentum_monthly"].copy()
        monthly["signal_date"] = pd.to_datetime(monthly["signal_date"])
        fig, axes = plt.subplots(2, 1, figsize=(10.5, 6.4), sharex=True)
        ax = axes[0]
        vals = monthly["ic_momentum_contribution"].to_numpy(float)
        ax.bar(monthly["signal_date"], vals, width=22, color=["#1f4e79" if v >= 0 else "#aa3333" for v in vals])
        ax.axhline(0.0, color="black", linewidth=0.8)
        ax.axhline(float(np.nanmean(vals)), color="#d18f00", linewidth=1.4, linestyle="--", label=f"mean = {np.nanmean(vals):+.5f}")
        ax.set_ylabel("Rank IC diff-of-diff")
        ax.set_title("Momentum ablation: (D-C)_full - (D-C)_remove_momentum, monthly (synthetic sim42, single seed=42)")
        ax.legend(loc="upper right", fontsize=8)
        ax.grid(axis="y", alpha=0.25)
        ax2 = axes[1]
        vals2 = monthly["net_momentum_contribution"].to_numpy(float) * 100.0
        ax2.bar(monthly["signal_date"], vals2, width=22, color=["#1f4e79" if v >= 0 else "#aa3333" for v in vals2])
        ax2.axhline(0.0, color="black", linewidth=0.8)
        ax2.axhline(float(np.nanmean(vals2)), color="#d18f00", linewidth=1.4, linestyle="--", label=f"mean = {np.nanmean(vals2):+.4f} pp/month")
        ax2.set_ylabel("net return diff-of-diff (pp/month)")
        ax2.set_xlabel("signal month")
        ax2.legend(loc="upper right", fontsize=8)
        ax2.grid(axis="y", alpha=0.25)
        fig.tight_layout()
        path = out_dir / "section4_momentum_contributions.png"
        fig.savefig(path, dpi=140)
        plt.close(fig)
        written.append(path)

    minv = results.get("minvar") or {}
    if minv.get("status") == "ok":
        pairs = minv["tables"]["section4_minvar_pairs"]
        panels = [
            ("future_realized_vol_ann", "future realized vol (pp/year)"),
            ("annualized_return", "annualized return (pp/year)"),
            ("sharpe_ratio", "Sharpe ratio (ratio)"),
            ("total_fees_cny", "total fees (10k CNY over 58 months)"),
        ]
        fig, axes = plt.subplots(2, 2, figsize=(10.5, 7.0))
        for ax, (metric, label) in zip(axes.ravel(), panels):
            sub = pairs.loc[pairs["metric"] == metric].copy()
            sub["order"] = sub["pair"].map({"E2_minus_D": 0, "E2_minus_E1": 1, "E2_minus_A": 2})
            sub = sub.sort_values("order")
            y = np.arange(len(sub))
            scale = 1e4 if metric == "total_fees_cny" else 1.0
            mean = sub["mean_diff"].to_numpy(float) / scale
            lo = sub["t_ci_low"].to_numpy(float) / scale
            hi = sub["t_ci_high"].to_numpy(float) / scale
            ax.errorbar(mean, y, xerr=[mean - lo, hi - mean], fmt="o", capsize=4, color="#1f4e79", ecolor="#444444")
            ax.axvline(0.0, color="#aa3333", linestyle="--", linewidth=1.0)
            ax.set_yticks(y)
            ax.set_yticklabels(sub["pair"].tolist())
            ax.set_title(label)
            ax.grid(axis="x", alpha=0.25)
        fig.suptitle("Min-variance (E2) paired differences across 50 synthetic vol-regime seeds\nt 95% CI; within-seed difference first, then across-seed pairing", fontsize=11)
        fig.tight_layout(rect=[0, 0, 1, 0.94])
        path = out_dir / "section4_minvar_pairs.png"
        fig.savefig(path, dpi=140)
        plt.close(fig)
        written.append(path)

    sim = results.get("sim42") or {}
    if sim.get("status") == "ok":
        df = sim["tables"]["section4_sim42_null_seed_endpoints"]
        origin_ic = sim["summary"]["origin_demo"]["D_minus_C_rank_ic_mean"]
        vals = df["ic_D_minus_C"].to_numpy(float)
        fig, ax = plt.subplots(figsize=(8.5, 4.6))
        ax.hist(vals, bins=20, color="#9fb6cc", edgecolor="#1f4e79")
        ax.axvline(origin_ic, color="#aa3333", linewidth=1.8, label=f"sim42 origin = {origin_ic:+.5f}")
        ax.axvline(-origin_ic, color="#aa3333", linewidth=1.2, linestyle="--", label=f"-origin = {-origin_ic:+.5f}")
        frow = _find_row(sim["tables"]["section4_sim42_null_frequencies"], endpoint="ic_D_minus_C")
        if frow is not None:
            ax.text(0.02, 0.97, f"null seeds >= origin: {int(frow['count_ge_origin'])}/100\n|null| >= |origin|: {int(frow['count_abs_ge_origin'])}/100\n(empirical frequencies, not p-values)", transform=ax.transAxes, va="top", fontsize=9)
        ax.set_xlabel("D-C mean Rank IC difference over 58 months")
        ax.set_ylabel("number of null seeds")
        ax.set_title("How special is sim42? 100 no-signal seeds vs the demo-clean-01 origin (synthetic)")
        ax.legend(loc="lower left", fontsize=8)
        ax.grid(axis="y", alpha=0.25)
        fig.tight_layout()
        path = out_dir / "section4_sim42_null_hist.png"
        fig.savefig(path, dpi=140)
        plt.close(fig)
        written.append(path)
    return written


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------

def run_all(
    root: str | Path | None = None,
    *,
    run_dir: str | Path | None = None,
    tables_dir: str | Path | None = None,
    figures_dir: str | Path | None = None,
    block_len: int = BLOCK_LEN,
    n_boot: int = N_BOOT,
    boot_seed: int = BOOT_SEED,
    block_lengths: Sequence[int] = (1, 3, 6, 12),
    recompute_null_rejections: bool = True,
    make_figures: bool = True,
) -> dict[str, Any]:
    """Run the four post-hoc analyses, write tables/JSON/figures, return summary."""

    root_path = Path(root) if root is not None else PROJECT_ROOT
    run_path = Path(run_dir) if run_dir is not None else root_path / "runs" / "synthetic_v2" / "section4"
    tables_path = Path(tables_dir) if tables_dir is not None else root_path / "reports" / "synthetic_v2" / "tables"
    figures_path = Path(figures_dir) if figures_dir is not None else root_path / "reports" / "synthetic_v2" / "figures"
    run_path.mkdir(parents=True, exist_ok=True)
    tables_path.mkdir(parents=True, exist_ok=True)
    figures_path.mkdir(parents=True, exist_ok=True)

    results: dict[str, Any] = {}
    try:
        results["k50"] = analyze_k50(root_path / "runs" / "s1_5" / "topk_quarterly", block_len=block_len, n_boot=n_boot, seed=boot_seed, block_lengths=block_lengths)
    except FileNotFoundError as exc:
        results["k50"] = {"status": "not_run", "reason": str(exc)}
    try:
        results["momentum"] = analyze_momentum(root_path / "runs" / "s1_5" / "ablation", root_path / "runs" / "demo-clean-01", block_len=block_len, n_boot=n_boot, seed=boot_seed, block_lengths=block_lengths)
    except FileNotFoundError as exc:
        results["momentum"] = {"status": "not_run", "reason": str(exc)}
    try:
        results["minvar"] = analyze_minvar(root_path / "runs" / "phase2_minvar", block_len=block_len, n_boot=n_boot, seed=boot_seed)
    except FileNotFoundError as exc:
        results["minvar"] = {"status": "not_run", "reason": str(exc)}
    try:
        results["sim42"] = analyze_sim42(
            root_path / "runs" / "phase2_calibration",
            root_path / "runs" / "demo-clean-01",
            published_tables_dir=root_path / "reports" / "tables",
            block_len=block_len,
            n_boot=n_boot,
            recompute_rejections=recompute_null_rejections,
        )
    except FileNotFoundError as exc:
        results["sim42"] = {"status": "not_run", "reason": str(exc)}

    # Write tables.
    table_outputs: list[dict[str, Any]] = []
    written_tables: list[Path] = []
    all_inputs: list[Path] = []
    for key in ("k50", "momentum", "minvar", "sim42"):
        res = results[key]
        if res.get("status") != "ok":
            continue
        all_inputs.extend(res.get("inputs", []))
        for name, frame in res["tables"].items():
            path = tables_path / f"{name}.csv"
            frame.to_csv(path, index=False)
            written_tables.append(path)
            table_outputs.append({"path": _relative_to_root(path, root_path), "rows": int(len(frame)), "columns": int(frame.shape[1])})

    # Reference check table.
    ref_checks = build_reference_checks(results)
    ref_path = tables_path / "section4_reference_check.csv"
    ref_checks.to_csv(ref_path, index=False)
    written_tables.append(ref_path)
    table_outputs.append({"path": _relative_to_root(ref_path, root_path), "rows": int(len(ref_checks)), "columns": int(ref_checks.shape[1])})

    # Input manifest (deduplicated).
    unique_inputs = sorted({p.resolve() for p in all_inputs}, key=lambda p: str(p))
    manifest_rows = []
    for p in unique_inputs:
        manifest_rows.append({
            "path": _relative_to_root(p, root_path),
            "sha256": sha256_file(p),
            "bytes": int(p.stat().st_size),
        })
    manifest_df = pd.DataFrame(manifest_rows, columns=["path", "sha256", "bytes"])
    manifest_path = run_path / "input_manifest.csv"
    manifest_df.to_csv(manifest_path, index=False)

    # Figures.
    figure_paths: list[Path] = []
    figure_error: str | None = None
    if make_figures:
        try:
            figure_paths = build_figures(results, figures_path)
        except ImportError as exc:
            figure_error = f"matplotlib unavailable: {exc}"
        except Exception as exc:  # keep evidence even if a plot fails
            figure_error = f"{type(exc).__name__}: {exc}"

    # Output hashes.
    output_files = written_tables + [manifest_path] + figure_paths
    output_entries = [{"path": _relative_to_root(p, root_path), "sha256": sha256_file(p), "bytes": int(p.stat().st_size)} for p in output_files]

    analyses = {k: {"status": results[k].get("status"), **({"reason": results[k].get("reason")} if results[k].get("status") != "ok" else {})} for k in ("k50", "momentum", "minvar", "sim42")}
    all_ok = all(v["status"] == "ok" for v in analyses.values())
    passed_vals = [v for v in ref_checks["passed"].tolist() if v is not None]
    all_ref_passed = bool(passed_vals and all(bool(v) for v in passed_vals))
    summary = {
        "generated_utc": utc_now_iso(),
        "code_fingerprint": code_fingerprint(),
        "root": str(root_path),
        "exploratory_post_hoc": True,
        "does_not_modify_original_verdicts": True,
        "synthetic_only": True,
        "settings": {
            "block_len": int(block_len),
            "n_boot": int(n_boot),
            "boot_seed": int(boot_seed),
            "block_lengths_sensitivity": [int(x) for x in block_lengths],
            "alpha": ALPHA,
            "recompute_null_rejections": bool(recompute_null_rejections),
        },
        "analyses": analyses,
        "overall_status": "ok" if all_ok else ("partial" if any(v["status"] == "ok" for v in analyses.values()) else "not_run"),
        "reference_checks": _json_safe(ref_checks.to_dict("records")),
        "all_reference_checks_passed": all_ref_passed if passed_vals else None,
        "reference_check_note": "Reference values are rounded published values used only for reproduction cross-check; they never enter any calculation.",
        "summaries": {k: _json_safe(results[k].get("summary")) if results[k].get("status") == "ok" else {"status": results[k].get("status"), "reason": results[k].get("reason")} for k in ("k50", "momentum", "minvar", "sim42")},
        "inputs_manifest": _relative_to_root(manifest_path, root_path),
        "inputs_manifest_rows": int(len(manifest_df)),
        "tables": table_outputs,
        "figures": [{"path": _relative_to_root(p, root_path), "sha256": sha256_file(p), "bytes": int(p.stat().st_size)} for p in figure_paths],
        "figure_error": figure_error,
        "outputs": output_entries,
        "notes": [
            "Post-hoc exploration on synthetic data only; no real data, no broker, no live trading.",
            "Reads existing runs/ artefacts without modifying them or retraining any model.",
            "Adding this module changes the current repository code_fingerprint; historical inputs carry their original fingerprints in their own metadata and in the input manifest hashes.",
        ],
    }
    summary_path = run_path / "summary.json"
    write_json(summary_path, _json_safe(summary))
    summary["summary_path"] = _relative_to_root(summary_path, root_path)
    summary["summary_sha256"] = sha256_file(summary_path)
    return _json_safe(summary)


__all__ = [
    "BLOCK_LEN",
    "N_BOOT",
    "BOOT_SEED",
    "REFERENCE_CHECKS",
    "paired_summary",
    "block_bootstrap_summary",
    "block_sensitivity_table",
    "empirical_frequency",
    "analyze_k50",
    "analyze_momentum",
    "compute_minvar_seed_metrics",
    "analyze_minvar",
    "analyze_sim42",
    "build_reference_checks",
    "build_figures",
    "run_all",
]
