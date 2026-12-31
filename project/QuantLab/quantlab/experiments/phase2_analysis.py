"""Phase-2 calibration and power analysis (synthetic only)."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np
import pandas as pd
from scipy import stats

from ..artifacts import PROJECT_ROOT, code_fingerprint, utc_now_iso, write_json

ENDPOINTS: dict[str, tuple[str, str]] = {
    'ic_D_minus_C': ('ic', 'lightgbm_minus_ridge'),
    'ic_D_minus_B': ('ic', 'lightgbm_minus_equal_score'),
    'ic_C_minus_B': ('ic', 'ridge_minus_equal_score'),
    'ic_D': ('ic', 'level_lightgbm'),
    'ic_C': ('ic', 'level_ridge'),
    'ic_B': ('ic', 'level_equal_score'),
    'ret_D_minus_C': ('ret', 'D_minus_C'),
    'ret_D_minus_B': ('ret', 'D_minus_B'),
    'ret_C_minus_B': ('ret', 'C_minus_B'),
    'ret_D_minus_A': ('ret', 'D_minus_A'),
    'ret_C_minus_A': ('ret', 'C_minus_A'),
    'ret_B_minus_A': ('ret', 'B_minus_A'),
}

PRIMARY_ENDPOINTS: dict[str, list[str]] = {
    'null': ['ic_D_minus_C', 'ret_D_minus_C'],
    'linear': ['ic_C', 'ret_C_minus_A'],
    'nonlinear': ['ic_D_minus_C', 'ret_D_minus_C', 'ret_D_minus_A'],
}

SPECIFICITY_ENDPOINTS: dict[str, list[str]] = {
    'linear': ['ic_D_minus_C', 'ret_D_minus_C'],
}


def _read_raw(path: Path) -> dict[str, Any] | None:
    try:
        obj = json.loads(path.read_text(encoding='utf-8'))
    except Exception:
        return None
    return obj if isinstance(obj, dict) and obj.get('meta', {}).get('status') == 'ok' else None


def load_records(out_dir: str | Path) -> list[dict[str, Any]]:
    raw = Path(out_dir) / 'raw'
    out: list[dict[str, Any]] = []
    if raw.exists():
        for p in sorted(raw.glob('*.json')):
            rec = _read_raw(p)
            if rec is not None:
                out.append(rec)
    return out


def endpoint_series(rec: Mapping[str, Any]) -> dict[str, pd.Series]:
    ic = pd.DataFrame(rec['monthly_ic']).copy()
    ic['signal_date'] = pd.to_datetime(ic['signal_date'])
    ic['rank_ic'] = pd.to_numeric(ic['rank_ic'], errors='coerce')
    wic = ic.pivot_table(index='signal_date', columns='model_id', values='rank_ic', aggfunc='mean')
    ret = pd.DataFrame(rec['monthly_returns']).copy()
    ret['signal_date'] = pd.to_datetime(ret['signal_date'])
    ret['return'] = pd.to_numeric(ret['return'], errors='coerce')
    wrt = ret.pivot_table(index='signal_date', columns='strategy_id', values='return', aggfunc='mean')
    out: dict[str, pd.Series] = {}
    cols = set(wic.columns)
    if {'lightgbm', 'ridge'} <= cols:
        out['ic_D_minus_C'] = (wic['lightgbm'] - wic['ridge']).dropna()
    if {'lightgbm', 'equal_score'} <= cols:
        out['ic_D_minus_B'] = (wic['lightgbm'] - wic['equal_score']).dropna()
    if {'ridge', 'equal_score'} <= cols:
        out['ic_C_minus_B'] = (wic['ridge'] - wic['equal_score']).dropna()
    for mid, key in [('lightgbm', 'ic_D'), ('ridge', 'ic_C'), ('equal_score', 'ic_B')]:
        if mid in wic.columns:
            out[key] = wic[mid].dropna()
    pairs = [
        ('D_lightgbm', 'C_ridge', 'ret_D_minus_C'),
        ('D_lightgbm', 'B_equal_score', 'ret_D_minus_B'),
        ('C_ridge', 'B_equal_score', 'ret_C_minus_B'),
        ('D_lightgbm', 'A_equal_weight', 'ret_D_minus_A'),
        ('C_ridge', 'A_equal_weight', 'ret_C_minus_A'),
        ('B_equal_score', 'A_equal_weight', 'ret_B_minus_A'),
    ]
    rcols = set(wrt.columns)
    for left, right, key in pairs:
        if {left, right} <= rcols:
            out[key] = (wrt[left] - wrt[right]).dropna()
    return {k: v.sort_index().astype(float) for k, v in out.items()}


def bootstrap_indices(n: int, block_len: int, n_boot: int, rng: np.random.Generator) -> np.ndarray:
    n = int(n)
    if n <= 0:
        return np.empty((0, 0), dtype=int)
    b = max(1, min(int(block_len), n))
    n_blocks = int(np.ceil(n / b))
    starts = rng.integers(0, n, size=(int(n_boot), n_blocks))
    idx = (starts[:, :, None] + np.arange(b)[None, None, :]) % n
    return idx.reshape(int(n_boot), -1)[:, :n]


def ci_from_idx(x: np.ndarray, idx: np.ndarray, alpha: float = 0.05) -> tuple[float, float]:
    means = np.asarray(x, dtype=float)[idx].mean(axis=1)
    lo, hi = np.quantile(means, [alpha / 2.0, 1.0 - alpha / 2.0])
    return float(lo), float(hi)


def wilson(k: int, n: int, z: float = 1.959963984540054) -> tuple[float, float]:
    if n <= 0:
        return float('nan'), float('nan')
    p = k / n
    den = 1.0 + z * z / n
    centre = (p + z * z / (2.0 * n)) / den
    half = z * math.sqrt(p * (1.0 - p) / n + z * z / (4.0 * n * n)) / den
    return max(0.0, centre - half), min(1.0, centre + half)


def t_ci(x: Sequence[float], alpha: float = 0.05) -> dict[str, Any]:
    arr = np.asarray(pd.Series(x, dtype=float).dropna(), dtype=float)
    n = int(arr.size)
    if n == 0:
        return {'n': 0, 'mean': None, 'sd': None, 'ci_low': None, 'ci_high': None, 'p_two_sided': None}
    mean = float(arr.mean())
    if n == 1:
        return {'n': 1, 'mean': mean, 'sd': None, 'ci_low': None, 'ci_high': None, 'p_two_sided': None}
    sd = float(arr.std(ddof=1))
    se = sd / math.sqrt(n)
    if se == 0 or not np.isfinite(se):
        return {'n': n, 'mean': mean, 'sd': sd, 'ci_low': mean, 'ci_high': mean, 'p_two_sided': 0.0 if mean != 0 else 1.0}
    tcrit = float(stats.t.ppf(1.0 - alpha / 2.0, df=n - 1))
    tval = mean / se
    p = float(2.0 * stats.t.sf(abs(tval), df=n - 1))
    return {'n': n, 'mean': mean, 'sd': sd, 'ci_low': mean - tcrit * se, 'ci_high': mean + tcrit * se, 'p_two_sided': p}


def analyze_calibration(
    out_dir: str | Path,
    *,
    n_boot: int = 10000,
    block_lengths: Sequence[int] = (1, 3, 6, 12),
    primary_block: int = 6,
    seed_offset: int = 20260000,
) -> dict[str, Any]:
    out = Path(out_dir)
    recs = load_records(out)
    if not recs:
        raise FileNotFoundError(f'no phase-2 raw records under {out}')
    by_scenario: dict[str, list[dict[str, Any]]] = {}
    for rec in recs:
        by_scenario.setdefault(str(rec['meta']['scenario']), []).append(rec)
    for v in by_scenario.values():
        v.sort(key=lambda r: int(r['meta']['seed']))
    estimate_rows: list[dict[str, Any]] = []
    reject_rows: list[dict[str, Any]] = []
    for scenario, group in sorted(by_scenario.items()):
        for rec in group:
            seed = int(rec['meta']['seed'])
            series = endpoint_series(rec)
            for endpoint, x in series.items():
                arr = x.to_numpy(dtype=float)
                estimate_rows.append({
                    'scenario': scenario,
                    'seed': seed,
                    'endpoint': endpoint,
                    'n': int(arr.size),
                    'mean': float(np.mean(arr)),
                    'sd': float(np.std(arr, ddof=1)) if arr.size > 1 else None,
                    'min': float(np.min(arr)),
                    'max': float(np.max(arr)),
                })
            n = max((len(s) for s in series.values()), default=0)
            for block in block_lengths:
                rng = np.random.default_rng(seed_offset + seed)
                idx = bootstrap_indices(n, int(block), n_boot, rng)
                for endpoint, x in series.items():
                    arr = x.to_numpy(dtype=float)
                    if arr.size != n:
                        rng2 = np.random.default_rng(seed_offset + seed + 100000 * int(block))
                        idx_e = bootstrap_indices(arr.size, int(block), n_boot, rng2)
                    else:
                        idx_e = idx
                    if arr.size == 0:
                        continue
                    lo, hi = ci_from_idx(arr, idx_e)
                    reject = bool(lo > 0.0 or hi < 0.0)
                    covered = bool(lo <= 0.0 <= hi)
                    reject_rows.append({
                        'scenario': scenario,
                        'seed': seed,
                        'endpoint': endpoint,
                        'block_len': int(block),
                        'n': int(arr.size),
                        'mean': float(arr.mean()),
                        'ci_low': float(lo),
                        'ci_high': float(hi),
                        'covered_zero': covered,
                        'reject_zero': reject,
                        'positive_reject': bool(lo > 0.0),
                        'negative_reject': bool(hi < 0.0),
                    })
    est = pd.DataFrame(estimate_rows)
    rej = pd.DataFrame(reject_rows)
    est.to_csv(out / 'seed_endpoint_estimates.csv', index=False)
    rej.to_csv(out / 'seed_rejections.csv', index=False)
    agg_rows: list[dict[str, Any]] = []
    for (scenario, endpoint, block), g in rej.groupby(['scenario', 'endpoint', 'block_len'], sort=True):
        n_seed = int(len(g))
        n_rej = int(g['reject_zero'].sum())
        n_cov = int(g['covered_zero'].sum())
        n_pos = int(g['positive_reject'].sum())
        n_neg = int(g['negative_reject'].sum())
        rl, rh = wilson(n_rej, n_seed)
        cl, ch = wilson(n_cov, n_seed)
        agg_rows.append({
            'scenario': scenario,
            'endpoint': endpoint,
            'block_len': int(block),
            'n_seeds': n_seed,
            'reject_count': n_rej,
            'reject_rate': n_rej / n_seed if n_seed else None,
            'reject_rate_wilson_low': rl,
            'reject_rate_wilson_high': rh,
            'coverage_count': n_cov,
            'coverage': n_cov / n_seed if n_seed else None,
            'coverage_wilson_low': cl,
            'coverage_wilson_high': ch,
            'positive_reject_count': n_pos,
            'positive_reject_rate': n_pos / n_seed if n_seed else None,
            'negative_reject_count': n_neg,
            'negative_reject_rate': n_neg / n_seed if n_seed else None,
            'mean_estimate_across_seeds': float(g['mean'].mean()),
            'sd_estimate_across_seeds': float(g['mean'].std(ddof=1)) if n_seed > 1 else None,
            'median_estimate_across_seeds': float(g['mean'].median()),
            'mean_ci_width': float((g['ci_high'] - g['ci_low']).mean()),
        })
    agg = pd.DataFrame(agg_rows)
    agg.to_csv(out / 'rejection_rates.csv', index=False)
    prim = agg.loc[agg['block_len'] == int(primary_block)].copy()
    prim.to_csv(out / 'primary_block_summary.csv', index=False)
    key_eps = []
    for vals in PRIMARY_ENDPOINTS.values():
        key_eps.extend(vals)
    key_eps.extend(['ic_D', 'ic_C', 'ret_D_minus_A', 'ret_C_minus_A', 'ret_D_minus_B', 'ret_C_minus_B', 'ic_D_minus_B', 'ic_C_minus_B', 'ic_B', 'ret_B_minus_A'])
    block_sens = agg.loc[agg['endpoint'].isin(sorted(set(key_eps)))].copy()
    block_sens.to_csv(out / 'block_sensitivity.csv', index=False)

    verdict: dict[str, Any] = {"primary_block_len": int(primary_block), "endpoints": {}}
    null_prim = prim.loc[(prim['scenario'] == 'null') & (prim['endpoint'].isin(PRIMARY_ENDPOINTS['null']))]
    for row in null_prim.itertuples(index=False):
        fpr = float(row.reject_rate)
        cov = float(row.coverage)
        calibrated = bool(row.reject_rate_wilson_low <= 0.05 <= row.reject_rate_wilson_high and row.coverage_wilson_low <= 0.95 <= row.coverage_wilson_high)
        material = bool(fpr > 0.10 or cov < 0.90)
        verdict["endpoints"][row.endpoint] = {
            "fpr": fpr,
            "fpr_wilson_95": [float(row.reject_rate_wilson_low), float(row.reject_rate_wilson_high)],
            "coverage": cov,
            "coverage_wilson_95": [float(row.coverage_wilson_low), float(row.coverage_wilson_high)],
            "calibrated": calibrated,
            "material_miscalibration": material,
            "classification": "material_miscalibration" if material else ("calibrated" if calibrated else "borderline"),
        }
    if verdict["endpoints"]:
        if any(v["material_miscalibration"] for v in verdict["endpoints"].values()):
            verdict["overall"] = "material_miscalibration"
        elif all(v["calibrated"] for v in verdict["endpoints"].values()):
            verdict["overall"] = "calibrated"
        else:
            verdict["overall"] = "borderline"
    else:
        verdict["overall"] = "not_evaluable"

    power: dict[str, Any] = {}
    for scenario in ("linear", "nonlinear"):
        sub = prim.loc[prim['scenario'] == scenario]
        if sub.empty:
            continue
        power[scenario] = {
            "primary_endpoints": PRIMARY_ENDPOINTS.get(scenario, []),
            "specificity_endpoints": SPECIFICITY_ENDPOINTS.get(scenario, []),
            "block_len": int(primary_block),
            "results": {
                row.endpoint: {
                    "reject_rate": float(row.reject_rate),
                    "reject_wilson_95": [float(row.reject_rate_wilson_low), float(row.reject_rate_wilson_high)],
                    "positive_reject_rate": float(row.positive_reject_rate),
                    "mean_estimate_across_seeds": float(row.mean_estimate_across_seeds),
                    "median_estimate_across_seeds": float(row.median_estimate_across_seeds),
                    "mean_ci_width": float(row.mean_ci_width),
                }
                for row in sub.itertuples(index=False)
            },
        }
    counts = {sc: int(len(g)) for sc, g in by_scenario.items()}
    summary = {
        "generated_utc": utc_now_iso(),
        "code_fingerprint": code_fingerprint(),
        "n_boot": int(n_boot),
        "block_lengths": [int(x) for x in block_lengths],
        "primary_block_len": int(primary_block),
        "seed_offset": int(seed_offset),
        "scenario_seed_counts": counts,
        "calibration_verdict": verdict,
        "power": power,
        "notes": [
            "Synthetic data only; not real A-share evidence.",
            "FPR=CI excludes zero under null; coverage=CI contains zero under null.",
            "Power is the fraction of seeds whose two-sided 95% block-bootstrap CI excludes zero; positive_reject_rate requires CI above zero.",
        ],
    }
    write_json(out / "summary.json", summary)
    log_rows = []
    for scenario, group in sorted(by_scenario.items()):
        for rec in group:
            meta = rec["meta"]
            log_rows.append({
                "experiment_id": f"phase2_{scenario}",
                "suite": "phase2",
                "scenario": scenario,
                "seed": meta["seed"],
                "snapshot": "sim42-dgp",
                "config_sha256": meta.get("config_sha256"),
                "protocol_sha256": meta.get("protocol_sha256"),
                "status": meta.get("status", "ok"),
                "n_months": meta.get("n_months"),
                "took_s": meta.get("took_s"),
                "finished_utc": meta.get("finished_utc"),
                "exploratory": False,
                "notes": "synthetic calibration/power; fixed model RNG 42, varying data seed",
            })
    pd.DataFrame(log_rows).to_csv(out / "experiment_log.csv", index=False)
    return summary


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m quantlab.experiments.phase2_analysis")
    p.add_argument("--out", required=True)
    p.add_argument("--n-boot", type=int, default=10000)
    p.add_argument("--blocks", default="1,3,6,12")
    p.add_argument("--primary-block", type=int, default=6)
    args = p.parse_args(argv)
    blocks = [int(x) for x in args.blocks.split(",") if x.strip()]
    summary = analyze_calibration(
        args.out, n_boot=args.n_boot, block_lengths=blocks, primary_block=args.primary_block
    )
    print(json.dumps({
        "calibration_verdict": summary["calibration_verdict"],
        "scenario_seed_counts": summary["scenario_seed_counts"],
        "power": summary["power"],
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
