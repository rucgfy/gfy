"""Build figures and copy key tables for the S1.5 / Phase 2 reports."""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
FIG = ROOT / "reports" / "figures"
TAB = ROOT / "reports" / "tables"
FIG.mkdir(parents=True, exist_ok=True)
TAB.mkdir(parents=True, exist_ok=True)


def watermark(fig) -> None:
    fig.text(0.5, 0.005, "SYNTHETIC DATA - ENGINEERING CALIBRATION ONLY", ha="center", va="bottom", fontsize=8, color="#b00020", alpha=0.85)


def save(fig, name: str, copies: list[Path] | None = None) -> None:
    watermark(fig)
    fig.tight_layout(rect=(0, 0.03, 1, 1))
    path = FIG / name
    fig.savefig(path, dpi=160, bbox_inches="tight")
    plt.close(fig)
    for c in copies or []:
        c.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, c)
    print("figure", path)


def copy_table(src: Path, dst: Path) -> None:
    if src.exists():
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)


def fig_null_calibration() -> None:
    p = ROOT / "runs" / "phase2_calibration" / "rejection_rates.csv"
    if not p.exists():
        print("skip null figure: missing", p)
        return
    df = pd.read_csv(p, keep_default_na=False)
    for c in ["block_len", "reject_rate", "coverage", "reject_rate_wilson_low", "reject_rate_wilson_high", "coverage_wilson_low", "coverage_wilson_high"]:
        if c in df.columns:
            df[c] = pd.to_numeric(df[c], errors="coerce")
    null = df.loc[df["scenario"] == "null"]
    specs = [("ic_D_minus_C", "Rank IC (D-C)", "#1f77b4"), ("ret_D_minus_C", "Net return (D-C)", "#d62728")]
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.2))
    for ep, label, color in specs:
        s = null.loc[null["endpoint"] == ep].sort_values("block_len")
        x = s["block_len"].to_numpy()
        y = s["reject_rate"].to_numpy()
        lo = s["reject_rate_wilson_low"].to_numpy()
        hi = s["reject_rate_wilson_high"].to_numpy()
        axes[0].errorbar(x, y, yerr=[y - lo, hi - y], marker="o", capsize=3, color=color, label=label)
        y2 = s["coverage"].to_numpy()
        lo2 = s["coverage_wilson_low"].to_numpy()
        hi2 = s["coverage_wilson_high"].to_numpy()
        axes[1].errorbar(x, y2, yerr=[y2 - lo2, hi2 - y2], marker="o", capsize=3, color=color, label=label)
    axes[0].axhline(0.05, color="black", linestyle="--", linewidth=1, label="nominal 5%")
    axes[0].set_title("Null FPR (100 seeds)")
    axes[0].set_xlabel("block length (months)")
    axes[0].set_ylabel("rejection rate (CI excludes 0)")
    axes[0].set_ylim(0, 0.25)
    axes[0].legend(fontsize=8)
    axes[0].grid(alpha=0.25)
    axes[1].axhline(0.95, color="black", linestyle="--", linewidth=1, label="nominal 95%")
    axes[1].set_title("Null coverage (100 seeds)")
    axes[1].set_xlabel("block length (months)")
    axes[1].set_ylabel("coverage (CI contains 0)")
    axes[1].set_ylim(0.75, 1.005)
    axes[1].legend(fontsize=8)
    axes[1].grid(alpha=0.25)
    save(fig, "phase2_null_calibration.png", [ROOT / "runs" / "phase2_calibration" / "figures" / "null_calibration.png"])


def fig_power() -> None:
    p = ROOT / "runs" / "phase2_calibration" / "primary_block_summary.csv"
    if not p.exists():
        print("skip power figure: missing", p)
        return
    df = pd.read_csv(p, keep_default_na=False)
    for c in ["block_len", "reject_rate", "positive_reject_rate"]:
        if c in df.columns:
            df[c] = pd.to_numeric(df[c], errors="coerce")
    eps = ["ic_C", "ret_C_minus_A", "ic_D", "ret_D_minus_A", "ic_D_minus_C", "ret_D_minus_C"]
    labels = ["IC: Ridge", "Net: C-A", "IC: LightGBM", "Net: D-A", "IC: D-C", "Net: D-C"]
    fig, ax = plt.subplots(figsize=(11, 4.6))
    x = np.arange(len(eps))
    width = 0.36
    for j, (sc, color) in enumerate([("linear", "#2ca02c"), ("nonlinear", "#9467bd")]):
        vals = []
        for ep in eps:
            row = df.loc[(df["scenario"] == sc) & (df["endpoint"] == ep) & (df["block_len"] == 6)]
            vals.append(float(row["positive_reject_rate"].iloc[0]) if not row.empty and pd.notna(row["positive_reject_rate"].iloc[0]) else np.nan)
        bars = ax.bar(x + (j - 0.5) * width, vals, width, label=sc, color=color, alpha=0.85)
        for b, v in zip(bars, vals):
            if np.isfinite(v):
                ax.text(b.get_x() + b.get_width() / 2, v + 0.015, f"{v:.0%}", ha="center", va="bottom", fontsize=7)
    ax.axhline(0.05, color="black", linestyle="--", linewidth=1, label="nominal 5%")
    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=9)
    ax.set_ylim(0, 1.08)
    ax.set_ylabel("positive 95% CI rejection rate")
    ax.set_title("Power at L=6: positive-direction rejection across 100 seeds")
    ax.legend(fontsize=8, loc="upper right")
    ax.grid(axis="y", alpha=0.25)
    save(fig, "phase2_power.png", [ROOT / "runs" / "phase2_calibration" / "figures" / "power.png"])


def fig_block_sensitivity() -> None:
    p = ROOT / "runs" / "phase2_calibration" / "block_sensitivity.csv"
    if not p.exists():
        print("skip block figure: missing", p)
        return
    df = pd.read_csv(p, keep_default_na=False)
    for c in ["block_len", "reject_rate", "positive_reject_rate"]:
        if c in df.columns:
            df[c] = pd.to_numeric(df[c], errors="coerce")
    specs = {
        "linear": [("ic_C", "IC: Ridge", "#2ca02c"), ("ret_C_minus_A", "Net: C-A", "#98df8a"), ("ic_D_minus_C", "IC: D-C", "#1f77b4"), ("ret_D_minus_C", "Net: D-C", "#aec7e8")],
        "nonlinear": [("ic_D_minus_C", "IC: D-C", "#9467bd"), ("ret_D_minus_C", "Net: D-C", "#c5b0d5"), ("ret_D_minus_A", "Net: D-A", "#ff7f0e"), ("ic_D", "IC: LightGBM", "#8c564b")],
    }
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.2))
    for ax, sc in zip(axes, ["linear", "nonlinear"]):
        for ep, label, color in specs[sc]:
            s = df.loc[(df["scenario"] == sc) & (df["endpoint"] == ep)].sort_values("block_len")
            if s.empty:
                continue
            ax.plot(s["block_len"], s["reject_rate"], marker="o", color=color, label=label)
        ax.axhline(0.05, color="black", linestyle="--", linewidth=1)
        ax.set_title(f"{sc} signal")
        ax.set_xlabel("block length (months)")
        ax.set_ylabel("two-sided 95% CI rejection rate")
        ax.set_ylim(0, 1.05)
        ax.grid(alpha=0.25)
        ax.legend(fontsize=8)
    save(fig, "phase2_block_sensitivity.png", [ROOT / "runs" / "phase2_calibration" / "figures" / "block_sensitivity.png"])


def fig_minvar() -> None:
    p = ROOT / "runs" / "phase2_minvar" / "seed_metrics.csv"
    if not p.exists():
        print("skip minvar figure: missing", p)
        return
    df = pd.read_csv(p)
    specs = [
        ("vol_A_equal_weight", "A equal weight"),
        ("vol_D_lightgbm", "D LightGBM top30"),
        ("vol_E1_inverse_vol", "E1 inverse vol"),
        ("vol_E2_min_variance", "E2 min variance"),
    ]
    labels, means, lows, highs = [], [], [], []
    for col, label in specs:
        if col not in df.columns:
            continue
        x = pd.to_numeric(df[col], errors="coerce").dropna()
        mean = float(x.mean())
        se = float(x.std(ddof=1) / np.sqrt(len(x))) if len(x) > 1 else 0.0
        crit = 2.009 if len(x) >= 50 else 2.0
        labels.append(label)
        means.append(mean)
        lows.append(mean - crit * se)
        highs.append(mean + crit * se)
    fig, ax = plt.subplots(figsize=(9, 4.4))
    xpos = np.arange(len(labels))
    yerr = [np.array(means) - np.array(lows), np.array(highs) - np.array(means)]
    bars = ax.bar(xpos, means, yerr=yerr, capsize=5, color=["#7f7f7f", "#1f77b4", "#2ca02c", "#d62728"], alpha=0.85)
    for b, m in zip(bars, means):
        ax.text(b.get_x() + b.get_width() / 2, m + 0.004, f"{m:.2%}", ha="center", va="bottom", fontsize=9)
    ax.set_xticks(xpos)
    ax.set_xticklabels(labels, fontsize=9)
    ax.set_ylabel("mean realized next-period annualized volatility")
    ax.set_title("Minimum-variance experiment: future realized volatility across 50 seeds")
    ax.grid(axis="y", alpha=0.25)
    save(fig, "phase2_minvar_vol.png", [ROOT / "runs" / "phase2_minvar" / "figures" / "minvar_vol.png"])


def fig_ablation() -> None:
    p = ROOT / "runs" / "s1_5" / "ablation" / "comparisons.csv"
    if not p.exists():
        print("skip ablation figure: missing", p)
        return
    df = pd.read_csv(p)
    variants = ["full", "remove_momentum", "remove_reversal", "remove_volatility", "remove_turnover"]
    labels = ["full", "-momentum", "-reversal", "-volatility", "-turnover"]
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.2))
    for ax, layer, title, ylabel in [
        (axes[0], "ranking", "D-C Rank IC (95% CI)", "mean Rank IC difference"),
        (axes[1], "economic", "D-C net return (95% CI, pp/month)", "mean difference (pp)"),
    ]:
        xs, ys, lo, hi = [], [], [], []
        for v in variants:
            row = df.loc[(df["variant"] == v) & (df["layer"] == layer) & (df["comparison"] == "D_minus_C")]
            if row.empty:
                continue
            r = row.iloc[0]
            xs.append(v)
            if layer == "economic":
                ys.append(float(r["mean_diff"]) * 100.0)
                lo.append(float(r["ci_low"]) * 100.0)
                hi.append(float(r["ci_high"]) * 100.0)
            else:
                ys.append(float(r["mean_diff"]))
                lo.append(float(r["ci_low"]))
                hi.append(float(r["ci_high"]))
        xpos = np.arange(len(xs))
        yerr = [np.array(ys) - np.array(lo), np.array(hi) - np.array(ys)]
        ax.errorbar(xpos, ys, yerr=yerr, fmt="o", capsize=4, color="#1f77b4")
        ax.axhline(0, color="black", linestyle="--", linewidth=1)
        ax.set_xticks(xpos)
        ax.set_xticklabels([labels[variants.index(v)] for v in xs], fontsize=8, rotation=15)
        ax.set_title(title)
        ax.set_ylabel(ylabel)
        ax.grid(alpha=0.25)
    save(fig, "s1_5_ablation.png", [ROOT / "runs" / "s1_5" / "ablation" / "figures" / "ablation_dc.png"])


def fig_k_sweep() -> None:
    p = ROOT / "runs" / "s1_5" / "topk_quarterly" / "comparisons.csv"
    if not p.exists():
        print("skip K figure: missing", p)
        return
    df = pd.read_csv(p)
    kdf = df.loc[(df["experiment"] == "K_sweep") & (df["layer"] == "economic") & (df["comparison"] == "D_lightgbm_minus_C_ridge")].copy()
    if kdf.empty:
        print("skip K figure: no rows")
        return
    kdf["k"] = kdf["k_variant"].astype(str).str.replace("K", "", regex=False).astype(int)
    kdf = kdf.sort_values("k")
    fig, ax = plt.subplots(figsize=(8, 4.2))
    x = np.arange(len(kdf))
    y = kdf["mean_diff"].to_numpy() * 100.0
    lo = kdf["ci_low"].to_numpy() * 100.0
    hi = kdf["ci_high"].to_numpy() * 100.0
    ax.errorbar(x, y, yerr=[y - lo, hi - y], fmt="o", capsize=5, color="#d62728")
    ax.axhline(0, color="black", linestyle="--", linewidth=1)
    ax.set_xticks(x)
    ax.set_xticklabels([f"K={k}\n(K/N={k/300:.2f})" for k in kdf["k"]], fontsize=9)
    ax.set_ylabel("D-C mean monthly net return difference (pp)")
    ax.set_title("sim300 K sweep: D-C net return difference with 95% block bootstrap CI")
    ax.grid(alpha=0.25)
    save(fig, "s1_5_k_sweep.png", [ROOT / "runs" / "s1_5" / "topk_quarterly" / "figures" / "k_sweep_dc.png"])


def fig_account_size() -> None:
    p = ROOT / "runs" / "s1_5" / "costs" / "summary.csv"
    if not p.exists():
        print("skip cost figure: missing", p)
        return
    df = pd.read_csv(p)
    s = df.loc[df["fee_model"] == "structured_date_aware"].sort_values("initial_cash")
    fig, axes = plt.subplots(1, 3, figsize=(13, 4.0))
    x = np.arange(len(s))
    labels = [f"{v/1e6:g}m" if v >= 1e6 else f"{v/1e3:g}k" for v in s["initial_cash"]]
    axes[0].plot(x, s["annualized_return"] * 100, marker="o", color="#1f77b4")
    fixed = df.loc[df["fee_model"] == "legacy_5bp", "annualized_return"]
    if not fixed.empty:
        axes[0].axhline(float(fixed.iloc[0]) * 100, color="black", linestyle="--", linewidth=1, label="10m legacy 5bp")
        axes[0].legend(fontsize=8)
    axes[0].set_ylabel("annualized net return (%)")
    axes[0].set_title("Annualized return")
    axes[1].plot(x, s["effective_fee_bps"], marker="o", color="#d62728")
    axes[1].set_ylabel("realized fee / notional (bp)")
    axes[1].set_title("Effective fee rate")
    axes[2].plot(x, s["avg_cash_weight"] * 100, marker="o", color="#2ca02c")
    axes[2].set_ylabel("average cash weight (%)")
    axes[2].set_title("Cash drag from lot rounding")
    for ax in axes:
        ax.set_xticks(x)
        ax.set_xticklabels(labels)
        ax.set_xlabel("account size")
        ax.grid(alpha=0.25)
    save(fig, "s1_5_account_size.png", [ROOT / "runs" / "s1_5" / "costs" / "figures" / "account_size.png"])


def copy_tables() -> None:
    mapping = {
        "runs/phase2_calibration/primary_block_summary.csv": "phase2_primary_block_summary.csv",
        "runs/phase2_calibration/rejection_rates.csv": "phase2_rejection_rates.csv",
        "runs/phase2_calibration/block_sensitivity.csv": "phase2_block_sensitivity.csv",
        "runs/phase2_calibration/seed_endpoint_estimates.csv": "phase2_seed_endpoint_estimates.csv",
        "runs/phase2_calibration/experiment_log.csv": "phase2_calibration_experiment_log.csv",
        "runs/phase2_minvar/vol_pairs.csv": "phase2_minvar_vol_pairs.csv",
        "runs/phase2_minvar/strategy_metrics.csv": "phase2_minvar_strategy_metrics.csv",
        "runs/phase2_minvar/seed_metrics.csv": "phase2_minvar_seed_metrics.csv",
        "runs/phase2_minvar/experiment_log.csv": "phase2_minvar_experiment_log.csv",
        "runs/s1_5/ablation/summary.csv": "s1_5_ablation_summary.csv",
        "runs/s1_5/ablation/comparisons.csv": "s1_5_ablation_comparisons.csv",
        "runs/s1_5/ablation/experiment_log.csv": "s1_5_ablation_experiment_log.csv",
        "runs/s1_5/topk_quarterly/summary.csv": "s1_5_topk_quarterly_summary.csv",
        "runs/s1_5/topk_quarterly/comparisons.csv": "s1_5_topk_quarterly_comparisons.csv",
        "runs/s1_5/topk_quarterly/experiment_log.csv": "s1_5_topk_quarterly_experiment_log.csv",
        "runs/s1_5/costs/summary.csv": "s1_5_costs_summary.csv",
        "runs/s1_5/costs/fee_boundary_checks.csv": "s1_5_fee_boundary_checks.csv",
        "runs/s1_5/costs/min_commission_checks.csv": "s1_5_min_commission_checks.csv",
        "runs/s1_5/events/scenario_summary.csv": "s1_5_events_scenario_summary.csv",
        "runs/s1_5/events/hand_checks.csv": "s1_5_events_hand_checks.csv",
        "runs/s1_5/events/reconciliation.csv": "s1_5_events_reconciliation.csv",
        "runs/s1_5/events/account_reconciliation.csv": "s1_5_events_account_reconciliation.csv",
    }
    for src, dst in mapping.items():
        copy_table(ROOT / src, TAB / dst)
    print("copied", len(mapping), "tables")


def main() -> int:
    copy_tables()
    fig_null_calibration()
    fig_power()
    fig_block_sensitivity()
    fig_minvar()
    fig_ablation()
    fig_k_sweep()
    fig_account_size()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
