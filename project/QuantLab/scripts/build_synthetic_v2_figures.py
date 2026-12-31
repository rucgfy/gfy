"""Build figures for the synthetic v2 report from analysis tables."""
from __future__ import annotations

from pathlib import Path
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
TAB = ROOT / "reports" / "synthetic_v2" / "tables"
FIG = ROOT / "reports" / "synthetic_v2" / "figures"
FIG.mkdir(parents=True, exist_ok=True)


def watermark(fig) -> None:
    fig.text(0.5, 0.003, "SYNTHETIC DATA - ENGINEERING / METHOD VALIDATION ONLY", ha="center", va="bottom", fontsize=8, color="#b00020", alpha=0.85)


def save(fig, name: str) -> None:
    watermark(fig)
    fig.tight_layout(rect=(0, 0.03, 1, 1))
    fig.savefig(FIG / name, dpi=160, bbox_inches="tight")
    plt.close(fig)
    print("figure", FIG / name)


def _num(df, cols):
    for c in cols:
        if c in df.columns:
            df[c] = pd.to_numeric(df[c], errors="coerce")
    return df


def fig_power() -> None:
    p = TAB / "v2_formal_power_summary.csv"
    if not p.exists():
        print("skip power: missing", p)
        return
    df = _num(pd.read_csv(p, keep_default_na=False), ["strength", "positive_reject_rate", "positive_reject_wilson_low", "positive_reject_wilson_high", "positive_reject_count", "n_seeds", "zero_value_reject_rate", "negative_reject_rate"])
    specs = {
        "linear": [
            ("ic_C", "C IC level (primary)", "#1f77b4", "-"),
            ("ret_C_minus_A", "C-A net return (primary)", "#2ca02c", "-"),
            ("ret_D_minus_C", "D-C net return", "#d62728", "--"),
            ("ret_D_minus_A", "D-A net return", "#ff7f0e", "--"),
            ("ic_D_minus_C", "D-C IC diff", "#9467bd", ":"),
        ],
        "nonlinear": [
            ("ic_D_minus_C", "D-C IC diff (primary)", "#9467bd", "-"),
            ("ret_D_minus_C", "D-C net return (primary)", "#d62728", "-"),
            ("ret_D_minus_A", "D-A net return (primary)", "#ff7f0e", "-"),
            ("ic_D", "D IC level", "#1f77b4", "--"),
            ("ret_C_minus_A", "C-A net return", "#2ca02c", "--"),
        ],
    }
    for scenario, eps in specs.items():
        sub = df.loc[df["scenario"] == scenario]
        if sub.empty:
            continue
        fig, axes = plt.subplots(1, 2, figsize=(12.5, 4.6))
        for ep, label, color, ls in eps:
            s = sub.loc[sub["endpoint"] == ep].sort_values("strength")
            if s.empty:
                continue
            x = s["strength"].to_numpy()
            y = s["positive_reject_rate"].to_numpy()
            lo = s["positive_reject_wilson_low"].to_numpy()
            hi = s["positive_reject_wilson_high"].to_numpy()
            axes[0].errorbar(x, y, yerr=[np.maximum(0, y - lo), np.maximum(0, hi - y)], marker="o", capsize=3, color=color, linestyle=ls, label=label)
            yt = s["zero_value_reject_rate"].to_numpy()
            axes[1].plot(x, yt, marker="s", color=color, linestyle=ls, label=label + " (two-sided)")
        axes[0].set_title(f"{scenario}: positive-rejection (power) by signal strength")
        axes[1].set_title(f"{scenario}: two-sided zero-value rejection")
        for ax in axes:
            ax.set_xlabel("injected alpha (monthly log-return drift)")
            ax.set_ylabel("share of 100 seeds with 95% CI excluding 0")
            ax.set_ylim(-0.03, 1.03)
            ax.grid(alpha=0.25)
            ax.axhline(0.05, color="black", linestyle=":", linewidth=0.8)
            ax.axhline(0.8, color="grey", linestyle=":", linewidth=0.8)
            ax.legend(fontsize=7)
        save(fig, f"v2_power_{scenario}.png")


def fig_calibration() -> None:
    paths = [TAB / "v2_pilot_condition_ic_means.csv", TAB / "v2_formal_condition_ic_means.csv"]
    frames = []
    for p in paths:
        if p.exists():
            d = _num(pd.read_csv(p, keep_default_na=False), ["strength", "ic_C", "ic_D", "ic_C2"])
            d["source"] = "pilot" if "pilot" in p.name else "formal"
            frames.append(d)
    if not frames:
        print("skip calibration: no tables")
        return
    df = pd.concat(frames, ignore_index=True)
    fig, axes = plt.subplots(1, 2, figsize=(11.5, 4.2))
    for ax, scenario, ruler, col in [(axes[0], "linear", "C (ridge)", "ic_C"), (axes[1], "nonlinear", "D (lightgbm)", "ic_D")]:
        for src, style in [("pilot", "--"), ("formal", "-")]:
            s = df.loc[(df["scenario"] == scenario) & (df["source"] == src)].sort_values("strength")
            if s.empty:
                continue
            ax.plot(s["strength"], s[col], marker="o", linestyle=style, label=f"{src} {col}")
        for t in [0.01, 0.02, 0.03, 0.05]:
            ax.axhline(t, color="grey", linestyle=":", linewidth=0.8)
        ax.set_title(f"{scenario}: actual mean {ruler} Rank IC")
        ax.set_xlabel("injected alpha")
        ax.set_ylabel("mean monthly Rank IC (across seeds)")
        ax.grid(alpha=0.25)
        ax.legend(fontsize=8)
    save(fig, "v2_ic_calibration.png")


def fig_c2() -> None:
    p = TAB / "v2_formal_seed_level_tests.csv"
    if not p.exists():
        print("skip c2: missing", p)
        return
    df = _num(pd.read_csv(p, keep_default_na=False), ["strength", "seed_mean", "t_ci_low", "t_ci_high"])
    eps = ["ic_C2_minus_C", "ret_C2_minus_C", "ic_D_minus_C2", "ret_D_minus_C2", "ic_D_minus_C", "ret_D_minus_C"]
    labels = {
        "ic_C2_minus_C": "IC C2-C", "ret_C2_minus_C": "Ret C2-C",
        "ic_D_minus_C2": "IC D-C2", "ret_D_minus_C2": "Ret D-C2",
        "ic_D_minus_C": "IC D-C", "ret_D_minus_C": "Ret D-C",
    }
    fig, axes = plt.subplots(2, 2, figsize=(13, 8.2))
    scenarios = ["null", "linear", "nonlinear"]
    for col, (kind, unit) in enumerate([("ic", "Rank IC diff"), ("ret", "monthly net return diff")]):
        for row, scenario in enumerate(["null", "signals"]):
            ax = axes[row, col]
            scenes = ["null"] if scenario == "null" else ["linear", "nonlinear"]
            xpos = []
            for si, sc in enumerate(scenes):
                s = df.loc[df["scenario"] == sc]
                for ep in eps:
                    if not ep.startswith(kind):
                        continue
                    e = s.loc[s["endpoint"] == ep].sort_values("strength")
                    if e.empty:
                        continue
                    x = np.arange(len(e)) + (si * 6) + (["ic_C2_minus_C", "ret_C2_minus_C", "ic_D_minus_C2", "ret_D_minus_C2", "ic_D_minus_C", "ret_D_minus_C"].index(ep) * 0.13)
                    ax.errorbar(x, e["seed_mean"], yerr=[e["seed_mean"] - e["t_ci_low"], e["t_ci_high"] - e["seed_mean"]], marker="o", capsize=2, label=f"{sc} {labels[ep]}" if row == 1 else labels[ep])
                    xpos.extend(x.tolist())
            ax.axhline(0, color="black", linewidth=0.8)
            ax.set_title(f"{scenario}: {unit} (seed-level mean, 95% t CI)")
            ax.set_ylabel(unit)
            ax.grid(alpha=0.25)
            ax.legend(fontsize=6, ncol=2)
    save(fig, "v2_c2_contrasts.png")


def fig_null_reference() -> None:
    p = TAB / "v2_formal_seed_ci.csv"
    rp = TAB / "v2_formal_reference_sensitivity.csv"
    if not (p.exists() and rp.exists()):
        print("skip null reference: missing tables")
        return
    ci = _num(pd.read_csv(p, keep_default_na=False), ["ci_low", "ci_high", "mean"])
    ref = _num(pd.read_csv(rp, keep_default_na=False), ["reference_mean", "reference_t_ci_low", "reference_t_ci_high", "block_len"])
    specs = [("ic_D_minus_C", "Rank IC diff D-C"), ("ret_D_minus_C", "net return diff D-C")]
    fig, axes = plt.subplots(1, 2, figsize=(12.5, 4.6))
    for ax, (ep, label) in zip(axes, specs):
        s = ci.loc[(ci["scenario"] == "null") & (ci["endpoint"] == ep) & (ci["block_len"] == 6)].sort_values("mean").reset_index(drop=True)
        r = ref.loc[(ref["endpoint"] == ep) & (ref["block_len"] == 6)]
        x = np.arange(len(s))
        ax.errorbar(x, s["mean"], yerr=[s["mean"] - s["ci_low"], s["ci_high"] - s["mean"]], fmt=".", color="#1f77b4", alpha=0.7, capsize=0)
        if not r.empty:
            row = r.iloc[0]
            ax.axhline(row["reference_mean"], color="red", linewidth=1.2, label=f"reference mean ({row['n_ref']} seeds)")
            ax.axhspan(row["reference_t_ci_low"], row["reference_t_ci_high"], color="red", alpha=0.12, label="reference 95% t CI")
        ax.axhline(0, color="black", linewidth=0.8)
        ax.set_title(f"Null: per-seed 95% block-bootstrap CI, {label} (L=6)")
        ax.set_xlabel("seeds sorted by point estimate")
        ax.set_ylabel("estimate")
        ax.legend(fontsize=8)
        ax.grid(alpha=0.25)
    save(fig, "v2_null_reference.png")


def main() -> int:
    fig_power()
    fig_calibration()
    fig_c2()
    fig_null_reference()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
