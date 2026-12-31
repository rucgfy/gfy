"""Phase-2 minimum-variance experiment analysis (synthetic only)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from ..artifacts import code_fingerprint, utc_now_iso, write_json
from .phase2_analysis import bootstrap_indices, ci_from_idx, load_records, t_ci

STRATEGIES = ["A_equal_weight", "D_lightgbm", "E1_inverse_vol", "E2_min_variance"]


def analyze_minvar(
    out_dir: str | Path,
    *,
    n_boot: int = 10000,
    block_len: int = 6,
    seed_offset: int = 20262000,
) -> dict[str, Any]:
    out = Path(out_dir)
    recs = load_records(out)
    if not recs:
        raise FileNotFoundError(f"no minvar records under {out}")
    recs.sort(key=lambda r: int(r["meta"]["seed"]))
    seed_rows: list[dict[str, Any]] = []
    vol_by_seed: dict[int, pd.DataFrame] = {}
    ret_by_seed: dict[int, pd.DataFrame] = {}
    audit_rows: list[dict[str, Any]] = []
    for rec in recs:
        seed = int(rec["meta"]["seed"])
        mv = pd.DataFrame(rec.get("monthly_vol", []))
        if mv.empty:
            mv = pd.DataFrame(columns=["strategy_id", "signal_date", "realized_vol_ann"])
        mv["signal_date"] = pd.to_datetime(mv["signal_date"])
        mv["realized_vol_ann"] = pd.to_numeric(mv["realized_vol_ann"], errors="coerce")
        wv = mv.pivot_table(index="signal_date", columns="strategy_id", values="realized_vol_ann", aggfunc="mean")
        vol_by_seed[seed] = wv
        mr = pd.DataFrame(rec.get("monthly_returns", []))
        mr["signal_date"] = pd.to_datetime(mr["signal_date"])
        mr["return"] = pd.to_numeric(mr["return"], errors="coerce")
        wrt = mr.pivot_table(index="signal_date", columns="strategy_id", values="return", aggfunc="mean")
        ret_by_seed[seed] = wrt
        sm = pd.DataFrame(rec.get("summary", []))
        sm["seed"] = seed
        row: dict[str, Any] = {"seed": seed, "n_months": int(rec["meta"].get("n_months", 0))}
        for col in wv.columns:
            row[f"vol_{col}"] = float(wv[col].mean())
        for col in wrt.columns:
            row[f"ret_{col}"] = float(wrt[col].mean())
        for srow in sm.to_dict("records"):
            sid = str(srow.get("strategy_id"))
            for key in ["annualized_return", "annualized_volatility", "sharpe_ratio", "max_drawdown", "mean_turnover_one_way", "total_fees", "avg_cash_weight", "avg_invested_ratio"]:
                val = srow.get(key)
                if val is not None and isinstance(val, (int, float, np.floating)):
                    row[f"{key}_{sid}"] = float(val)
        seed_rows.append(row)
        for a in rec.get("weight_audit", []):
            if str(a.get("mode")) == "min_variance":
                audit_rows.append({"seed": seed, **{k: a.get(k) for k in ("signal_date", "feasible", "fallback", "fallback_reason", "used_mode", "no_trade", "n_names", "weight_sum")}})
    seeds_df = pd.DataFrame(seed_rows).sort_values("seed").reset_index(drop=True)
    seeds_df.to_csv(out / "seed_metrics.csv", index=False)
    present = [s for s in STRATEGIES if f"vol_{s}" in seeds_df.columns]
    pair_defs = [
        ("E2_minus_D", "E2_min_variance", "D_lightgbm"),
        ("E2_minus_A", "E2_min_variance", "A_equal_weight"),
        ("E1_minus_D", "E1_inverse_vol", "D_lightgbm"),
        ("E1_minus_A", "E1_inverse_vol", "A_equal_weight"),
        ("E2_minus_E1", "E2_min_variance", "E1_inverse_vol"),
    ]
    pair_rows: list[dict[str, Any]] = []
    for name, left, right in pair_defs:
        lcol, rcol = f"vol_{left}", f"vol_{right}"
        if lcol not in seeds_df.columns or rcol not in seeds_df.columns:
            continue
        diff = seeds_df[lcol] - seeds_df[rcol]
        ci = t_ci(diff)
        monthly = []
        for seed in seeds_df["seed"].astype(int):
            wv = vol_by_seed.get(seed)
            if wv is not None and {left, right} <= set(wv.columns):
                d = (wv[left] - wv[right]).dropna()
                d.name = seed
                monthly.append(d)
        pooled = pd.concat(monthly, axis=1).mean(axis=1).dropna() if monthly else pd.Series(dtype=float)
        if len(pooled) > 0:
            rng = np.random.default_rng(seed_offset)
            idx = bootstrap_indices(len(pooled), block_len, n_boot, rng)
            plo, phi = ci_from_idx(pooled.to_numpy(dtype=float), idx)
            pooled_mean = float(pooled.mean())
        else:
            plo = phi = pooled_mean = None
        p_two = ci["p_two_sided"]
        p_one = float(p_two / 2.0) if (p_two is not None and ci["mean"] is not None and ci["mean"] < 0) else None
        pair_rows.append({
            "pair": name,
            "left": left,
            "right": right,
            "n_seeds": ci["n"],
            "mean_diff_ann_vol": ci["mean"],
            "sd_across_seeds": ci["sd"],
            "t_ci_low": ci["ci_low"],
            "t_ci_high": ci["ci_high"],
            "p_two_sided": p_two,
            "p_one_sided_reduction": p_one,
            "negative_count": int((diff < 0).sum()),
            "negative_fraction": float((diff < 0).mean()),
            "pooled_monthly_mean_diff": pooled_mean,
            "pooled_block_bootstrap_low": plo,
            "pooled_block_bootstrap_high": phi,
            "pooled_block_len": int(block_len),
        })
    pairs_df = pd.DataFrame(pair_rows)
    pairs_df.to_csv(out / "vol_pairs.csv", index=False)
    metric_rows: list[dict[str, Any]] = []
    for key in ["annualized_return", "annualized_volatility", "sharpe_ratio", "max_drawdown", "mean_turnover_one_way", "total_fees", "avg_cash_weight", "avg_invested_ratio"]:
        for sid in present:
            col = f"{key}_{sid}"
            if col in seeds_df.columns:
                ci = t_ci(seeds_df[col])
                metric_rows.append({"metric": key, "strategy_id": sid, "n_seeds": ci["n"], "mean": ci["mean"], "sd": ci["sd"], "t_ci_low": ci["ci_low"], "t_ci_high": ci["ci_high"]})
    pd.DataFrame(metric_rows).to_csv(out / "strategy_metrics.csv", index=False)
    secondary: list[dict[str, Any]] = []
    for key in ["annualized_return", "sharpe_ratio", "max_drawdown", "mean_turnover_one_way", "total_fees", "avg_cash_weight"]:
        for name, left, right in [("E2_minus_D", "E2_min_variance", "D_lightgbm"), ("E2_minus_A", "E2_min_variance", "A_equal_weight")]:
            lcol, rcol = f"{key}_{left}", f"{key}_{right}"
            if lcol in seeds_df.columns and rcol in seeds_df.columns:
                ci = t_ci(seeds_df[lcol] - seeds_df[rcol])
                secondary.append({"metric": key, "pair": name, **ci})
    pd.DataFrame(secondary).to_csv(out / "secondary_pairs.csv", index=False)
    audit_df = pd.DataFrame(audit_rows)
    audit_df.to_csv(out / "weight_audit.csv", index=False)
    audit_summary: dict[str, Any] = {}
    if not audit_df.empty:
        audit_summary = {
            "n_audit_rows": int(len(audit_df)),
            "feasible_count": int(audit_df["feasible"].fillna(False).astype(bool).sum()),
            "fallback_count": int(audit_df["fallback"].fillna(False).astype(bool).sum()),
            "used_mode_counts": {str(k): int(v) for k, v in audit_df["used_mode"].astype(str).value_counts().to_dict().items()},
            "fallback_reasons": {str(k): int(v) for k, v in audit_df["fallback_reason"].dropna().astype(str).value_counts().to_dict().items()},
            "mean_n_names": float(pd.to_numeric(audit_df["n_names"], errors="coerce").mean()),
            "mean_weight_sum": float(pd.to_numeric(audit_df["weight_sum"], errors="coerce").mean()),
        }
    acfs = []
    vol_levels = []
    for seed, wv in vol_by_seed.items():
        if "A_equal_weight" not in wv.columns:
            continue
        s = pd.to_numeric(wv["A_equal_weight"], errors="coerce").dropna()
        if len(s) > 5:
            lv = np.log(s.clip(lower=1e-12))
            acfs.append(float(lv.autocorr(lag=1)))
            vol_levels.append(float(s.mean()))
    acf_ci = t_ci(acfs)
    summary = {
        "generated_utc": utc_now_iso(),
        "code_fingerprint": code_fingerprint(),
        "n_seeds": len(recs),
        "scenario": recs[0]["meta"].get("scenario"),
        "block_len": int(block_len),
        "n_boot": int(n_boot),
        "primary_vol_pairs": pair_rows,
        "weight_audit": audit_summary,
        "dgp_diagnostics": {
            "A_realized_vol_level_mean": float(np.mean(vol_levels)) if vol_levels else None,
            "A_log_vol_lag1_autocorr_mean": acf_ci["mean"],
            "A_log_vol_lag1_autocorr_t_ci_low": acf_ci["ci_low"],
            "A_log_vol_lag1_autocorr_t_ci_high": acf_ci["ci_high"],
        },
        "notes": [
            "Synthetic vol-regime DGP; no planted return-direction signal.",
            "Primary endpoint is next-holding-period realized annualized volatility from daily NAV returns.",
            "Seed-level paired t interval treats 50 independent data seeds as replicates; pooled block bootstrap is secondary.",
        ],
    }
    write_json(out / "summary.json", summary)
    logs = []
    for rec in recs:
        meta = rec["meta"]
        logs.append({
            "experiment_id": "phase2_minvar_vol_regime",
            "suite": "phase2",
            "scenario": meta.get("scenario"),
            "seed": meta.get("seed"),
            "snapshot": "vol_regime-dgp",
            "config_sha256": meta.get("config_sha256"),
            "protocol_sha256": meta.get("protocol_sha256"),
            "status": meta.get("status", "ok"),
            "n_months": meta.get("n_months"),
            "took_s": meta.get("took_s"),
            "finished_utc": meta.get("finished_utc"),
            "exploratory": False,
            "notes": "synthetic minimum-variance experiment; persistent volatility, no directional signal",
        })
    pd.DataFrame(logs).to_csv(out / "experiment_log.csv", index=False)
    return summary


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m quantlab.experiments.phase2_minvar_analysis")
    p.add_argument("--out", required=True)
    p.add_argument("--n-boot", type=int, default=10000)
    p.add_argument("--block-len", type=int, default=6)
    args = p.parse_args(argv)
    s = analyze_minvar(args.out, n_boot=args.n_boot, block_len=args.block_len)
    print(json.dumps({"n_seeds": s["n_seeds"], "weight_audit": s["weight_audit"], "dgp_diagnostics": s["dgp_diagnostics"], "primary": s["primary_vol_pairs"]}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
