"""P0.2 net-return zero-null revision: tables, figures and validation evidence.

Synthetic data only. Reads v1 (or synthetic-v2) raw JSON records read-only and writes
new tables/figures under reports/synthetic_v2/{tables,figures}/ with a configurable prefix.
No historical raw, report, protocol lock or freeze is modified.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import platform
import sys
import time
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import scipy

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from quantlab.artifacts import code_fingerprint, utc_now_iso
from quantlab.experiments import net_return_stats as nrs

WATERMARK = "SYNTHETIC DATA - METHODOLOGY / ENGINEERING VALIDATION ONLY"
DISCLAIMER = "合成数据，仅用于方法与工程验证；不含真实数据，不构成投资结论。"


def _resolve(path: str | Path) -> Path:
    p = Path(path)
    return p if p.is_absolute() else (ROOT / p)


def _load_protocol(path: str | None) -> tuple[dict[str, Any] | None, Path | None, str | None]:
    if not path:
        return None, None, None
    p = _resolve(path)
    obj = json.loads(p.read_text(encoding="utf-8"))
    return obj, p, hashlib.sha256(p.read_bytes()).hexdigest()


def _resolve_settings(args: argparse.Namespace, protocol: Mapping[str, Any] | None) -> dict[str, Any]:
    analysis = protocol.get("analysis", {}) if protocol else {}
    blocks = args.blocks if args.blocks is not None else analysis.get("block_lengths", list(nrs.BLOCK_LENGTHS_DEFAULT))
    if isinstance(blocks, str):
        blocks = [int(x) for x in blocks.split(",") if x.strip()]
    blocks = [int(b) for b in blocks]
    n_boot = args.n_boot if args.n_boot is not None else int(analysis.get("n_boot", nrs.N_BOOT_DEFAULT))
    primary = args.primary_block if args.primary_block is not None else int(analysis.get("primary_block_length", nrs.PRIMARY_BLOCK_DEFAULT))
    offset = args.bootstrap_seed_offset if args.bootstrap_seed_offset is not None else int(analysis.get("bootstrap_seed_offset", nrs.BOOTSTRAP_SEED_OFFSET_DEFAULT))
    requested = None
    if protocol and analysis.get("endpoints") and not args.ignore_protocol_endpoints:
        requested = [str(e) for e in analysis["endpoints"]]
    conditions = None
    if args.conditions and args.conditions.lower() != "all":
        conditions = [c.strip() for c in args.conditions.split(",") if c.strip()]
    return {"n_boot": n_boot, "block_lengths": blocks, "primary_block": primary, "bootstrap_seed_offset": offset, "requested_endpoints": requested, "conditions": conditions}


def _short_endpoint(name: str) -> str:
    s = str(name)
    if s.startswith("ic_"):
        s = "IC " + s[3:]
    elif s.startswith("ret_"):
        s = "Ret " + s[4:]
    elif s.startswith("gross_"):
        s = "Gross " + s[6:]
    elif s.startswith("drag_"):
        s = "Drag " + s[5:]
    s = s.replace("_minus_", "-").replace("_", " ")
    return s.replace("-", "\u2212")


def _pair_display(label: str) -> str:
    return str(label).replace("-", "\u2212")


def _rate(x: Any) -> float | None:
    if x is None:
        return None
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def _pct_text(v: Any) -> str:
    x = _rate(v)
    return "" if x is None else f"{100.0 * x:.1f}%"


def _bp_text(v: Any, digits: int = 3) -> str:
    x = _rate(v)
    return "" if x is None else f"{x * 1e4:.{digits}f}"


def _save_fig(fig, path: Path, *, rect: tuple[float, float, float, float] = (0, 0.04, 1, 1)) -> None:
    fig.text(0.5, 0.006, WATERMARK, ha="center", va="bottom", fontsize=8, color="#b00020", alpha=0.9)
    fig.tight_layout(rect=rect)
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=160, bbox_inches="tight")
    plt.close(fig)


def _write_csv(df: pd.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    out = df.copy()
    for c in out.columns:
        if pd.api.types.is_datetime64_any_dtype(out[c]):
            out[c] = out[c].dt.strftime("%Y-%m-%d")
    out.to_csv(path, index=False, encoding="utf-8")


def _write_json(obj: Any, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")


def _with_bp(df: pd.DataFrame, mapping: Mapping[str, str]) -> pd.DataFrame:
    out = df.copy()
    for new_col, old_col in mapping.items():
        if old_col in out.columns:
            out[new_col] = pd.to_numeric(out[old_col], errors="coerce") * 1e4
    return out


def _summary_reconciliation(records: Sequence[Mapping[str, Any]], initial_cash: float) -> dict[str, Any]:
    max_eq = 0.0
    max_fee = 0.0
    n_eq = 0
    n_fee = 0
    for rec in records:
        rows = pd.DataFrame(rec.get("monthly_returns", []))
        if rows.empty:
            continue
        net_col = "return" if "return" in rows.columns else ("net_return" if "net_return" in rows.columns else None)
        if net_col is None:
            continue
        rows = rows.copy()
        rows["signal_date"] = pd.to_datetime(rows["signal_date"], errors="coerce")
        rows[net_col] = pd.to_numeric(rows[net_col], errors="coerce")
        rows["fees"] = pd.to_numeric(rows["fees"], errors="coerce")
        rows["strategy_id"] = rows["strategy_id"].astype(str)
        for srow in rec.get("summary", []) or []:
            sid = str(srow.get("strategy_id"))
            g = rows.loc[rows["strategy_id"] == sid].sort_values("signal_date")
            if g.empty:
                continue
            tr = srow.get("total_return")
            if tr is not None and np.isfinite(float(tr)):
                final_eq = float(initial_cash) * float(np.prod(1.0 + g[net_col].to_numpy(dtype=float)))
                ref_eq = float(initial_cash) * (1.0 + float(tr))
                max_eq = max(max_eq, abs(final_eq - ref_eq) / max(1.0, abs(ref_eq)))
                n_eq += 1
            tf = srow.get("total_fees")
            if tf is not None and np.isfinite(float(tf)):
                max_fee = max(max_fee, abs(float(g["fees"].sum()) - float(tf)) / max(1.0, abs(float(tf))))
                n_fee += 1
    return {"max_summary_terminal_equity_rel_error": max_eq, "max_summary_total_fees_rel_error": max_fee, "n_summary_equity_checks": n_eq, "n_summary_fee_checks": n_fee}


def _reconcile_v1(res: Mapping[str, Any], calibration_dir: Path, table_path: Path) -> tuple[pd.DataFrame | None, dict[str, Any]]:
    if calibration_dir.name != "phase2_calibration" or not table_path.exists():
        return None, {"status": "not_applicable", "reason": "calibration dir is not v1 phase2_calibration or table missing"}
    ex = pd.read_csv(table_path, keep_default_na=False)
    lookup = {(str(r["condition"]), str(r["endpoint"]), int(r["block_len"])): r for r in res["directional_all"].to_dict("records")}
    rows = []
    mismatches = 0
    missing = 0
    max_mean_diff = 0.0
    for er in ex.to_dict("records"):
        key = (str(er["scenario"]), str(er["endpoint"]), int(er["block_len"]))
        nr = lookup.get(key)
        if nr is None:
            missing += 1
            continue
        counts_match = (
            int(er["reject_count"]) == int(nr["two_sided_reject_count"])
            and int(er["positive_reject_count"]) == int(nr["positive_reject_count"])
            and int(er["negative_reject_count"]) == int(nr["negative_reject_count"])
        )
        if not counts_match:
            mismatches += 1
        mean_diff = abs(float(er["mean_estimate_across_seeds"]) - float(nr["mean_estimate_across_seeds"]))
        max_mean_diff = max(max_mean_diff, mean_diff)
        rows.append({
            "scenario": key[0],
            "endpoint": key[1],
            "block_len": key[2],
            "existing_reject_count": int(er["reject_count"]),
            "new_two_sided_reject_count": int(nr["two_sided_reject_count"]),
            "existing_positive_reject_count": int(er["positive_reject_count"]),
            "new_positive_reject_count": int(nr["positive_reject_count"]),
            "existing_negative_reject_count": int(er["negative_reject_count"]),
            "new_negative_reject_count": int(nr["negative_reject_count"]),
            "existing_mean": float(er["mean_estimate_across_seeds"]),
            "new_mean": float(nr["mean_estimate_across_seeds"]),
            "counts_match": bool(counts_match),
            "mean_abs_diff": mean_diff,
        })
    df = pd.DataFrame(rows)
    summary = {"status": "compared", "table": str(table_path), "rows_compared": int(len(df)), "rows_missing": int(missing), "count_mismatches": int(mismatches), "max_mean_abs_diff": float(max_mean_diff), "all_counts_match": bool(mismatches == 0 and missing == 0)}
    return df, summary


def _plot_fee_decomposition(pair_agg_null: pd.DataFrame, path: Path, primary_block: int) -> None:
    if pair_agg_null.empty:
        return
    wanted = [pair for pair, _l, _a, _b in nrs.PAIR_DEFS]
    headline_or_c2 = set(nrs.HEADLINE_PAIRS) | {"C2_minus_C", "D_minus_C2"}
    df = pair_agg_null.loc[pair_agg_null["pair"].isin(headline_or_c2)].copy()
    df["_order"] = df["pair"].map({p: i for i, p in enumerate(wanted)})
    df = df.sort_values("_order").reset_index(drop=True)
    if df.empty:
        return
    x = np.arange(len(df))
    width = 0.26
    specs = [
        ("gross_diff_mean", "gross_diff_t_ci_low", "gross_diff_t_ci_high", "Gross (fee added back)", "#1f77b4"),
        ("drag_diff_mean", "drag_diff_t_ci_low", "drag_diff_t_ci_high", "Fee drag", "#d62728"),
        ("net_diff_mean", "net_diff_t_ci_low", "net_diff_t_ci_high", "Net", "#2ca02c"),
    ]
    fig, ax = plt.subplots(figsize=(max(9.0, 2.1 * len(df)), 5.0))
    for k, (col, lo_col, hi_col, label, color) in enumerate(specs):
        vals = pd.to_numeric(df[col], errors="coerce").to_numpy(dtype=float) * 1e4
        lo = pd.to_numeric(df[lo_col], errors="coerce").to_numpy(dtype=float) * 1e4
        hi = pd.to_numeric(df[hi_col], errors="coerce").to_numpy(dtype=float) * 1e4
        err = np.vstack([np.maximum(0.0, vals - lo), np.maximum(0.0, hi - vals)])
        pos = x + (k - 1) * width
        ax.bar(pos, vals, width=width, label=label, color=color, alpha=0.88, yerr=err, capsize=2.5, error_kw={"elinewidth": 1.0, "ecolor": "#333333"})
        for xi, vi in zip(pos, vals):
            ax.annotate(f"{vi:.3f}", (xi, vi), xytext=(0, 3 if vi >= 0 else -11), textcoords="offset points", ha="center", va="bottom", fontsize=7, color="#222222")
    ax.axhline(0.0, color="#333333", linewidth=0.9)
    ax.set_xticks(x)
    ax.set_xticklabels([_pair_display(v) for v in df["pair_label"]])
    ax.set_ylabel("bp / month")
    ax.set_title(f"Null scenario: net-return difference = gross (fee added back) - fee drag (L={primary_block})", fontsize=11, pad=24)
    ax.grid(axis="y", alpha=0.25, linestyle=":")
    ax.legend(loc="upper right", fontsize=8, framealpha=0.9)
    ax.text(0.0, 1.005, "Mean of per-seed 58-month means, equal-weight across seeds; error bars = cross-seed 95% t CI", transform=ax.transAxes, fontsize=8, color="#555555")
    _save_fig(fig, path)


def _plot_null_directional(directional_null: pd.DataFrame, primary_block: int, path: Path) -> None:
    if directional_null.empty:
        return
    rows = directional_null.loc[directional_null["block_len"].astype(int) == int(primary_block)].copy()
    if rows.empty:
        return
    fig, axes = plt.subplots(1, 2, figsize=(13.0, 5.4))
    specs = [("ic_", "Prediction layer: Rank IC endpoints"), ("ret_", "Economic layer: net-return endpoints")]
    width = 0.26
    handles = None
    labels = None
    for ax, (prefix, title) in zip(axes, specs):
        eps = [e for e in nrs.DEFAULT_BASE_ORDER if e.startswith(prefix) and e in set(rows["endpoint"])]
        sub = rows.set_index("endpoint").loc[eps]
        x = np.arange(len(eps))
        for k, (label, rate_col, low_col, high_col, color) in enumerate((
            ("positive reject", "positive_reject_rate", "positive_reject_wilson_low", "positive_reject_wilson_high", "#2ca02c"),
            ("negative reject", "negative_reject_rate", "negative_reject_wilson_low", "negative_reject_wilson_high", "#d62728"),
            ("contains zero", "contains_zero_rate", "contains_zero_wilson_low", "contains_zero_wilson_high", "#8c8c8c"),
        )):
            vals = pd.to_numeric(sub[rate_col], errors="coerce").to_numpy(dtype=float) * 100.0
            lo = pd.to_numeric(sub[low_col], errors="coerce").to_numpy(dtype=float) * 100.0
            hi = pd.to_numeric(sub[high_col], errors="coerce").to_numpy(dtype=float) * 100.0
            err = np.vstack([np.maximum(0.0, vals - lo), np.maximum(0.0, hi - vals)])
            pos = x + (k - 1) * width
            ax.bar(pos, vals, width=width, label=label, color=color, alpha=0.86, yerr=err, capsize=2.0, error_kw={"elinewidth": 0.9, "ecolor": "#333333"})
        for i, ep in enumerate(eps):
            two = 100.0 * float(sub.loc[ep, "two_sided_reject_rate"])
            ax.annotate(f"two-sided {two:.0f}%", (x[i], 106.0), ha="center", va="bottom", fontsize=7.2, color="#222222")
        ax.set_xticks(x)
        ax.set_xticklabels([_short_endpoint(e) for e in eps], rotation=22, ha="right", fontsize=8)
        ax.set_ylim(0, 122)
        ax.set_ylabel("% of 100 seeds (Wilson 95% CI)" if prefix == "ic_" else "% of 100 seeds")
        ax.set_title(title, fontsize=10)
        ax.grid(axis="y", alpha=0.25, linestyle=":")
        if handles is None:
            handles, labels = ax.get_legend_handles_labels()
    fig.suptitle(f"Null scenario: directional zero-value rejection rates at L={primary_block}", fontsize=12, y=0.99)
    fig.legend(handles, labels, loc="upper center", ncol=3, bbox_to_anchor=(0.5, 0.93), frameon=False, fontsize=9)
    _save_fig(fig, path, rect=(0, 0.04, 1, 0.88))


def _plot_null_heatmap(directional_null: pd.DataFrame, primary_block: int, path: Path) -> None:
    if directional_null.empty:
        return
    eps = [e for e in nrs.DEFAULT_BASE_ORDER if e in set(directional_null["endpoint"])]
    blocks = sorted({int(b) for b in directional_null["block_len"]})
    rate = directional_null.pivot_table(index="endpoint", columns="block_len", values="two_sided_reject_rate", aggfunc="mean").reindex(index=eps, columns=blocks)
    pos = directional_null.pivot_table(index="endpoint", columns="block_len", values="positive_reject_count", aggfunc="mean").reindex(index=eps, columns=blocks)
    neg = directional_null.pivot_table(index="endpoint", columns="block_len", values="negative_reject_count", aggfunc="mean").reindex(index=eps, columns=blocks)
    mat = rate.to_numpy(dtype=float) * 100.0
    fig, ax = plt.subplots(figsize=(8.4, max(5.2, 0.48 * len(eps) + 1.6)))
    im = ax.imshow(mat, aspect="auto", cmap="YlOrRd", vmin=0.0, vmax=max(18.0, float(np.nanmax(mat)) + 2.0))
    ax.set_xticks(np.arange(len(blocks)))
    ax.set_xticklabels([f"L={b}" + (" (primary)" if b == int(primary_block) else "") for b in blocks])
    ax.set_yticks(np.arange(len(eps)))
    ax.set_yticklabels([_short_endpoint(e) for e in eps], fontsize=8)
    for i in range(len(eps)):
        for j in range(len(blocks)):
            v = mat[i, j]
            if not np.isfinite(v):
                continue
            ax.text(j, i, f"{v:.0f}%\n({int(round(pos.iloc[i, j]))}+/{int(round(neg.iloc[i, j]))}-)", ha="center", va="center", fontsize=7.2, color="black" if v < 12 else "white")
    ax.set_title("Null scenario: share of 95% block-bootstrap intervals excluding zero (counts positive/negative)", fontsize=10)
    cbar = fig.colorbar(im, ax=ax, fraction=0.035, pad=0.03)
    cbar.set_label("% intervals excluding zero")
    ax.set_xlabel("block length")
    _save_fig(fig, path, rect=(0, 0.04, 1, 1))


def _plot_decomposition_directional(decomp_endpoints: pd.DataFrame, primary_block: int, path: Path) -> None:
    if decomp_endpoints.empty:
        return
    rows = decomp_endpoints.loc[decomp_endpoints["block_len"].astype(int) == int(primary_block)].copy()
    if rows.empty:
        return
    wanted = [pair for pair, _l, _a, _b in nrs.PAIR_DEFS]
    pair_keys = list(dict.fromkeys(rows["pair"].tolist()))
    pair_keys = sorted(pair_keys, key=lambda p: wanted.index(p) if p in wanted else 999)
    keep = [p for p in pair_keys if p in nrs.HEADLINE_PAIRS]
    for extra in ("C2_minus_C", "D_minus_C2"):
        if extra in pair_keys and extra not in keep:
            keep.append(extra)
    rows = rows.loc[rows["pair"].isin(keep)]
    if rows.empty:
        return
    pair_labels = {p: str(rows.loc[rows["pair"] == p, "pair_label"].iloc[0]) for p in keep}
    measures = [("gross", "Gross", "#1f77b4"), ("fee_drag", "Fee drag", "#d62728"), ("net", "Net", "#2ca02c")]
    width = 0.26
    fig, axes = plt.subplots(1, 2, figsize=(13.0, 5.2), sharey=True)
    for ax, (direction, title) in zip(axes, (("positive_reject", "Positive rejection (CI lower bound > 0)"), ("negative_reject", "Negative rejection (CI upper bound < 0)"))):
        x = np.arange(len(keep))
        for j, (measure, label, color) in enumerate(measures):
            vals, los, his = [], [], []
            for p in keep:
                sub = rows.loc[(rows["pair"] == p) & (rows["measure"] == measure)]
                if sub.empty:
                    vals.append(np.nan); los.append(np.nan); his.append(np.nan)
                else:
                    r = sub.iloc[0]
                    vals.append(float(r[f"{direction}_rate"]) * 100.0)
                    los.append(float(r[f"{direction}_wilson_low"]) * 100.0)
                    his.append(float(r[f"{direction}_wilson_high"]) * 100.0)
            vals_a = np.asarray(vals, dtype=float)
            err = np.vstack([np.maximum(0.0, vals_a - np.asarray(los, dtype=float)), np.maximum(0.0, np.asarray(his, dtype=float) - vals_a)])
            pos = x + (j - 1) * width
            ax.bar(pos, np.nan_to_num(vals_a, nan=0.0), width=width, label=label, color=color, alpha=0.86, yerr=np.nan_to_num(err, nan=0.0), capsize=2.0, error_kw={"elinewidth": 0.9, "ecolor": "#333333"})
        ax.set_xticks(x)
        ax.set_xticklabels([_pair_display(pair_labels[p]) for p in keep])
        ax.set_ylim(0, 118)
        ax.set_title(title, fontsize=10)
        ax.grid(axis="y", alpha=0.25, linestyle=":")
        ax.set_ylabel("% of 100 seeds (Wilson 95% CI)")
    handles, labels = axes[0].get_legend_handles_labels()
    fig.suptitle(f"Null scenario: directional rejection of gross, fee-drag and net differences (L={primary_block})", fontsize=12, y=0.99)
    fig.legend(handles, labels, loc="upper center", ncol=3, bbox_to_anchor=(0.5, 0.925), frameon=False, fontsize=9)
    _save_fig(fig, path, rect=(0, 0.04, 1, 0.88))


def _plot_reference_sensitivity(ref_table: pd.DataFrame, primary_block: int, path: Path) -> None:
    if ref_table.empty:
        return
    rows = ref_table.loc[(ref_table["block_len"].astype(int) == int(primary_block)) & ref_table["endpoint"].astype(str).str.startswith(("ic_", "ret_"))].copy()
    if rows.empty:
        return
    eps = [e for e in nrs.DEFAULT_BASE_ORDER if e in set(rows["endpoint"])]
    if not eps:
        return
    sub = rows.set_index("endpoint").loc[eps]
    y = np.arange(len(eps))
    height = 0.26
    specs = [
        ("eval_covers_ref_ci", "CI fully contains reference 95% CI", "#1f77b4"),
        ("eval_intersects_ref_ci", "CI intersects reference 95% CI", "#ff7f0e"),
        ("eval_contains_ref_point", "CI contains reference mean", "#2ca02c"),
    ]
    fig, ax = plt.subplots(figsize=(9.6, max(5.0, 0.42 * len(eps) + 1.8)))
    for k, (prefix, label, color) in enumerate(specs):
        vals = pd.to_numeric(sub[f"{prefix}_rate"], errors="coerce").to_numpy(dtype=float) * 100.0
        lo = pd.to_numeric(sub[f"{prefix}_wilson_low"], errors="coerce").to_numpy(dtype=float) * 100.0
        hi = pd.to_numeric(sub[f"{prefix}_wilson_high"], errors="coerce").to_numpy(dtype=float) * 100.0
        xerr = np.vstack([np.maximum(0.0, vals - lo), np.maximum(0.0, hi - vals)])
        ax.barh(y + (k - 1) * height, vals, height=height, label=label, color=color, alpha=0.86, xerr=xerr, capsize=2.0, error_kw={"elinewidth": 0.9, "ecolor": "#333333"})
    ax.axvline(95.0, color="#333333", linestyle="--", linewidth=0.9)
    ax.set_yticks(y)
    ax.set_yticklabels([_short_endpoint(e) for e in eps], fontsize=8)
    ax.invert_yaxis()
    ax.set_xlim(0, 105)
    ax.set_xlabel("% of evaluation seeds (Wilson 95% CI)")
    ax.set_title(f"Independent reference-mean sensitivity at L={primary_block} (sensitivity range, not exact coverage)", fontsize=10)
    ax.grid(axis="x", alpha=0.25, linestyle=":")
    ax.legend(loc="lower right", fontsize=8, framealpha=0.9)
    _save_fig(fig, path)


def _build_reference_sensitivity(args: argparse.Namespace, res: Mapping[str, Any], ref_dir: Path | None) -> tuple[dict[str, Any], pd.DataFrame]:
    empty = pd.DataFrame()
    base = {"reference_dir": str(ref_dir) if ref_dir else None, "reference_condition": args.reference_condition, "reference_precision_ratio_max": float(args.reference_precision_ratio_max), "reference_min_seeds": int(args.reference_min_seeds)}
    if ref_dir is None:
        return {**base, "status": "not_run", "reason": "no --reference-dir supplied", "coverage_status": "覆盖率尚未确认", "note": "参考均值敏感性分析未运行；参考精度不足或未提供时覆盖率尚未确认。"}, empty
    if not ref_dir.exists():
        return {**base, "status": "not_run", "reason": f"reference directory not found: {ref_dir}", "coverage_status": "覆盖率尚未确认"}, empty
    ref_records, ref_diag = nrs.load_raw_records(ref_dir)
    if not ref_records:
        return {**base, "status": "not_run", "reason": "no raw records loaded from reference directory", "coverage_status": "覆盖率尚未确认", "reference_diagnostics": {k: v for k, v in ref_diag.items() if k != "manifest"}}, empty
    all_ref_conditions = sorted({r["condition"] for r in ref_records}, key=nrs.condition_sort_key)
    wanted = str(args.reference_condition)
    selected = [r for r in ref_records if r["condition"] == wanted or r["scenario"] == wanted]
    fallback = False
    if not selected and len(all_ref_conditions) == 1:
        selected = list(ref_records)
        fallback = True
    if not selected:
        return {**base, "status": "not_run", "reason": f"reference condition {wanted!r} not found; available={all_ref_conditions}", "coverage_status": "覆盖率尚未确认", "reference_diagnostics": {k: v for k, v in ref_diag.items() if k != "manifest"}}, empty
    null_intervals = res["intervals_null"]
    if null_intervals.empty:
        return {**base, "status": "not_run", "reason": "evaluation data contain no null-condition intervals to compare", "coverage_status": "覆盖率尚未确认"}, empty
    ref_params = nrs.resolve_run_parameters(selected, initial_cash=args.initial_cash, cost_bps_each_side=args.cost_bps_each_side)
    ref_stats, ref_mean_diag = nrs.reference_endpoint_means(selected, pairs=nrs.PAIR_DEFS, initial_cash=float(ref_params["initial_cash"]), cost_bps_each_side=float(ref_params["cost_bps_each_side"]))
    eval_null_records = [r for r in res.get("_records", []) if r["condition"] == "null"] if res.get("_records") is not None else []
    eval_seeds = sorted({int(r["seed"]) for r in eval_null_records})
    ref_seeds = sorted({int(r["seed"]) for r in selected})
    overlap = sorted(set(eval_seeds) & set(ref_seeds))
    independence_ok = len(overlap) == 0
    sensitivity = nrs.evaluate_reference_sensitivity(
        ref_stats,
        null_intervals,
        eval_seeds=eval_seeds,
        ref_seeds=ref_seeds,
        independence_ok=independence_ok,
        min_ref_seeds=int(args.reference_min_seeds),
        ratio_max=float(args.reference_precision_ratio_max),
        block_lengths=res["settings"]["block_lengths"],
    )
    if sensitivity.empty:
        return {**base, "status": "not_run", "reason": "no matching reference/evaluation endpoints", "coverage_status": "覆盖率尚未确认", "n_ref_seeds": len(ref_seeds)}, empty
    out_df = sensitivity.copy()
    out_df["unit"] = np.where(out_df["endpoint"].astype(str).str.startswith("ic_"), "rank_ic", "return_fraction")
    for c in ("ref_mean", "eval_mean_of_seed_means"):
        if c in out_df.columns:
            out_df[c + "_bp"] = np.where(out_df["unit"] == "return_fraction", pd.to_numeric(out_df[c], errors="coerce") * 1e4, np.nan)
    for c in ("ref_mcse", "ref_ci_low", "ref_ci_high", "ref_ci_halfwidth", "eval_mean_ci_halfwidth", "median_eval_ci_halfwidth"):
        if c in out_df.columns:
            out_df[c + "_bp"] = np.where(out_df["unit"] == "return_fraction", pd.to_numeric(out_df[c], errors="coerce") * 1e4, np.nan)
    primary = int(res["settings"]["primary_block"])
    prim = sensitivity.loc[sensitivity["block_len"].astype(int) == primary]
    base_prim = prim.loc[prim["endpoint"].astype(str).str.startswith(("ic_", "ret_"))]
    n_unconf = int((~prim["reference_precision_adequate"].astype(bool)).sum()) if not prim.empty else 0
    unconf_endpoints = sorted(prim.loc[~prim["reference_precision_adequate"].astype(bool), "endpoint"].astype(str).unique().tolist()) if not prim.empty else []
    coverage_status = "参考精度达标（敏感性范围，非精确覆盖率）" if (not prim.empty and n_unconf == 0) else "覆盖率尚未确认"
    summary = {
        **base,
        "status": "completed" if independence_ok else "completed_overlap_warning",
        "reference_dir_resolved": str(ref_dir),
        "reference_conditions_available": all_ref_conditions,
        "reference_condition_used": sorted({r["condition"] for r in selected}),
        "reference_condition_fallback": fallback,
        "n_ref_seeds": len(ref_seeds),
        "ref_seed_min": min(ref_seeds) if ref_seeds else None,
        "ref_seed_max": max(ref_seeds) if ref_seeds else None,
        "n_eval_seeds": len(eval_seeds),
        "eval_seed_min": min(eval_seeds) if eval_seeds else None,
        "eval_seed_max": max(eval_seeds) if eval_seeds else None,
        "overlap_seeds": overlap,
        "independence_ok": bool(independence_ok),
        "reference_params": ref_params,
        "reference_fee_checks": ref_mean_diag,
        "n_endpoint_block_rows": int(len(sensitivity)),
        "n_primary_rows": int(len(prim)),
        "n_primary_rows_unconfirmed": n_unconf,
        "endpoints_unconfirmed_at_primary": unconf_endpoints,
        "observed_ref_precision_ratio_min": float(pd.to_numeric(prim["ref_precision_ratio"], errors="coerce").min()) if not prim.empty else None,
        "observed_ref_precision_ratio_max": float(pd.to_numeric(prim["ref_precision_ratio"], errors="coerce").max()) if not prim.empty else None,
        "primary_mean_eval_covers_ref_ci_rate": float(base_prim["eval_covers_ref_ci_rate"].mean()) if not base_prim.empty else None,
        "primary_mean_eval_intersects_ref_ci_rate": float(base_prim["eval_intersects_ref_ci_rate"].mean()) if not base_prim.empty else None,
        "primary_mean_eval_contains_ref_point_rate": float(base_prim["eval_contains_ref_point_rate"].mean()) if not base_prim.empty else None,
        "coverage_status": coverage_status,
        "sensitivity_note": "完整包含参考均值 CI 的比例与相交比例是敏感性范围，不是精确覆盖率；参考精度不足时标注覆盖率尚未确认。",
        "reference_diagnostics": {k: v for k, v in ref_diag.items() if k != "manifest"},
    }
    return summary, out_df


def _build_outputs(args: argparse.Namespace, protocol: Mapping[str, Any] | None, protocol_path: Path | None, protocol_sha: str | None) -> None:
    t0 = time.perf_counter()
    out_root = _resolve(args.out_root)
    tables_dir = out_root / "tables"
    figures_dir = out_root / "figures"
    prefix = str(args.out_prefix)
    cal_dir = _resolve(args.calibration_dir)
    settings = _resolve_settings(args, protocol)
    records, cal_diag = nrs.load_raw_records(cal_dir)
    if not records:
        raise SystemExit(f"no calibration raw records under {cal_dir}")
    res = nrs.analyse_records(
        records,
        initial_cash=args.initial_cash,
        cost_bps_each_side=args.cost_bps_each_side,
        n_boot=settings["n_boot"],
        block_lengths=settings["block_lengths"],
        primary_block=settings["primary_block"],
        bootstrap_seed_offset=settings["bootstrap_seed_offset"],
        conditions=settings["conditions"],
        requested_endpoints=settings["requested_endpoints"],
    )
    cash = float(res["settings"]["initial_cash"])
    cost = float(res["settings"]["cost_bps_each_side"])
    blocks = list(res["settings"]["block_lengths"])
    primary = int(res["settings"]["primary_block"])
    # Validation: terminal equity / total fees against raw summary.
    summary_check = _summary_reconciliation(records, cash)
    # Minimum-variance appendix (descriptive only).
    minvar_info: dict[str, Any] = {"status": "not_run", "reason": "not requested or directory missing"}
    minvar_res: dict[str, Any] | None = None
    minvar_dir = _resolve(args.minvar_dir) if args.minvar_dir else None
    if not args.skip_minvar and minvar_dir is not None and minvar_dir.exists():
        mv_records, mv_diag = nrs.load_raw_records(minvar_dir)
        if mv_records:
            minvar_res = nrs.analyse_minvar_decomposition(mv_records, initial_cash=args.initial_cash, cost_bps_each_side=args.cost_bps_each_side)
            minvar_info = {"status": "completed", "n_records": len(mv_records), "n_files_scanned": mv_diag["n_files_scanned"], "manifest_sha256": mv_diag["manifest_sha256"], "diagnostics": minvar_res["diagnostics"]}
        else:
            minvar_info = {"status": "not_run", "reason": "no minvar raw records loaded"}
    elif minvar_dir is not None:
        minvar_info = {"status": "not_run", "reason": f"directory not found: {minvar_dir}"}
    # Reference sensitivity (explicit input only).
    ref_dir = _resolve(args.reference_dir) if args.reference_dir else None
    ref_summary, ref_sensitivity_df = _build_reference_sensitivity(args, {**res, "_records": records}, ref_dir)
    # Build pair tables.
    pair_agg_all = res["pair_aggregate"].copy()
    if not pair_agg_all.empty:
        order = {pair: i for i, (pair, _l, _a, _b) in enumerate(nrs.PAIR_DEFS)}
        pair_agg_all["_order"] = pair_agg_all["pair"].map(order).fillna(999)
        pair_agg_all = pair_agg_all.sort_values(["condition", "_order"]).drop(columns=["_order"])
        resid = res["pair_seed"].groupby(["scenario", "condition", "pair"], as_index=False)["identity_residual_max"].max().rename(columns={"identity_residual_max": "identity_residual_max"})
        pair_agg_all = pair_agg_all.merge(resid, on=["scenario", "condition", "pair"], how="left")
    bp_map = {
        "gross_diff_mean_bp": "gross_diff_mean", "drag_diff_mean_bp": "drag_diff_mean", "net_diff_mean_bp": "net_diff_mean",
        "gross_diff_sd_across_seeds_bp": "gross_diff_sd_across_seeds", "drag_diff_sd_across_seeds_bp": "drag_diff_sd_across_seeds", "net_diff_sd_across_seeds_bp": "net_diff_sd_across_seeds",
        "gross_diff_mcse_bp": "gross_diff_mcse", "drag_diff_mcse_bp": "drag_diff_mcse", "net_diff_mcse_bp": "net_diff_mcse",
        "gross_diff_t_ci_low_bp": "gross_diff_t_ci_low", "gross_diff_t_ci_high_bp": "gross_diff_t_ci_high",
        "drag_diff_t_ci_low_bp": "drag_diff_t_ci_low", "drag_diff_t_ci_high_bp": "drag_diff_t_ci_high",
        "net_diff_t_ci_low_bp": "net_diff_t_ci_low", "net_diff_t_ci_high_bp": "net_diff_t_ci_high",
    }
    pair_agg_all = _with_bp(pair_agg_all, bp_map)
    if not pair_agg_all.empty:
        pair_agg_all["gross_minus_drag_minus_net_bp"] = pair_agg_all["gross_diff_mean_bp"] - pair_agg_all["drag_diff_mean_bp"] - pair_agg_all["net_diff_mean_bp"]
        pair_agg_all["identity_residual_max_bp"] = pair_agg_all["identity_residual_max"] * 1e4
    pair_agg_null = pair_agg_all.loc[pair_agg_all["condition"].astype(str) == "null"].copy() if not pair_agg_all.empty else pd.DataFrame()
    # Attach primary-block directional rates for gross/drag/net to the null reference table.
    decomp_ep = res["decomposition_endpoints"].copy()
    if not pair_agg_null.empty and not decomp_ep.empty:
        dp = decomp_ep.loc[decomp_ep["block_len"].astype(int) == primary]
        for measure, pfx in (("gross", "gross"), ("fee_drag", "drag"), ("net", "net")):
            sub = dp.loc[dp["measure"] == measure].set_index("pair")
            for metric in ("positive_reject_rate", "negative_reject_rate", "two_sided_reject_rate", "positive_reject_count", "negative_reject_count", "two_sided_reject_count"):
                pair_agg_null[f"{pfx}_{metric}_L{primary}"] = pair_agg_null["pair"].map(sub[metric])
    if not pair_agg_null.empty:
        pair_agg_null["zero_null_basis"] = "net_return_zero_mean_not_established"
    # Pair seed tables.
    pair_seed_null = res["pair_seed"].loc[res["pair_seed"]["condition"].astype(str) == "null"].copy() if not res["pair_seed"].empty else pd.DataFrame()
    pair_seed_all = res["pair_seed"].copy()
    seed_bp = {"gross_diff_bp": "gross_diff", "drag_diff_bp": "drag_diff", "net_diff_bp": "net_diff", "identity_residual_max_bp": "identity_residual_max"}
    pair_seed_null = _with_bp(pair_seed_null, seed_bp)
    pair_seed_all = _with_bp(pair_seed_all, seed_bp)
    cs = ["scenario", "condition", "seed", "pair", "pair_label", "n_months", "gross_diff_bp", "drag_diff_bp", "net_diff_bp", "identity_residual_max_bp", "gross_diff", "drag_diff", "net_diff", "identity_residual_max"]
    pair_seed_null = pair_seed_null[[c for c in cs if c in pair_seed_null.columns]] if not pair_seed_null.empty else pair_seed_null
    pair_seed_all = pair_seed_all[[c for c in cs if c in pair_seed_all.columns]] if not pair_seed_all.empty else pair_seed_all
    # Monthly tables (null only, to keep detailed evidence bounded).
    null_ledger = res["null_monthly_ledger"].copy()
    if not null_ledger.empty:
        keep = ["scenario", "condition", "seed", "strategy_id", "signal_date", "net_return", "fees", "turnover", "start_equity", "end_equity", "fee_drag", "gross_return", "fee_expected", "fee_rel_error", "turnover_abs_error", "implied_one_way_fee_rate", "identity_residual", "is_initial_build"]
        null_ledger = null_ledger[[c for c in keep if c in null_ledger.columns]]
    null_pairs = _with_bp(res["null_monthly_pairs"].copy(), {"net_diff_bp": "net_diff", "gross_diff_bp": "gross_diff", "drag_diff_bp": "drag_diff", "identity_residual_bp": "identity_residual"})
    if not null_pairs.empty:
        keep = ["scenario", "condition", "seed", "pair", "pair_label", "signal_date", "net_diff_bp", "gross_diff_bp", "drag_diff_bp", "identity_residual_bp", "net_diff", "gross_diff", "drag_diff", "identity_residual"]
        null_pairs = null_pairs[[c for c in keep if c in null_pairs.columns]]
    # Directional tables.
    directional_all = res["directional_all"].copy()
    directional_null = res["directional_null"].copy()
    # Decomposition endpoint table with bp columns and percent helper columns.
    decomp_out = _with_bp(decomp_ep, {
        "mean_estimate_across_seeds_bp": "mean_estimate_across_seeds", "sd_estimate_across_seeds_bp": "sd_estimate_across_seeds",
        "median_estimate_across_seeds_bp": "median_estimate_across_seeds", "mean_ci_width_bp": "mean_ci_width", "mean_ci_halfwidth_bp": "mean_ci_halfwidth",
    })
    for col in ("positive_reject_rate", "negative_reject_rate", "two_sided_reject_rate", "contains_zero_rate"):
        if col in decomp_out.columns:
            decomp_out[col.replace("_rate", "_pct")] = pd.to_numeric(decomp_out[col], errors="coerce") * 100.0
    # Seed intervals with unit and bp helpers.
    seed_iv = res["intervals_null"].copy()
    if not seed_iv.empty:
        seed_iv["unit"] = np.where(seed_iv["endpoint"].astype(str).str.startswith("ic_"), "rank_ic", "return_fraction")
        for col in ("mean", "ci_low", "ci_high", "ci_width"):
            seed_iv[col + "_bp"] = np.where(seed_iv["unit"] == "return_fraction", pd.to_numeric(seed_iv[col], errors="coerce") * 1e4, np.nan)
        keep = ["scenario", "condition", "seed", "endpoint", "block_len", "n", "mean", "ci_low", "ci_high", "ci_width", "unit", "mean_bp", "ci_low_bp", "ci_high_bp", "ci_width_bp", "covered_zero", "reject_zero", "positive_reject", "negative_reject", "n_boot"]
        seed_iv = seed_iv[[c for c in keep if c in seed_iv.columns]]
    # Zero-rate heuristic diagnostics with units.
    zero_diag = res["zero_rate_diagnostics"].copy()
    if not zero_diag.empty:
        zero_diag["unit"] = np.where(zero_diag["endpoint"].astype(str).str.startswith("ic_"), "rank_ic", "return_fraction")
        for col in ("mean_across_seeds", "sd_across_seeds", "mean_ci_halfwidth"):
            zero_diag[col + "_bp"] = np.where(zero_diag["unit"] == "return_fraction", pd.to_numeric(zero_diag[col], errors="coerce") * 1e4, np.nan)
        for col in ("observed_two_sided_reject_rate", "observed_positive_reject_rate", "observed_negative_reject_rate", "expected_two_sided_if_mean_zero", "expected_two_sided_if_mean_observed", "expected_two_sided_if_mean_implied_by_drag"):
            if col in zero_diag.columns:
                zero_diag[col + "_pct"] = pd.to_numeric(zero_diag[col], errors="coerce") * 100.0
        if "implied_mean_from_fee_drag" in zero_diag.columns:
            zero_diag["implied_mean_from_fee_drag_bp"] = np.where(zero_diag["unit"] == "return_fraction", pd.to_numeric(zero_diag["implied_mean_from_fee_drag"], errors="coerce") * 1e4, np.nan)
    # Minvar tables.
    mv_seed = mv_agg = pd.DataFrame()
    if minvar_res is not None and not minvar_res["seed"].empty:
        mv_seed = _with_bp(minvar_res["seed"], {"gross_diff_bp": "gross_diff", "drag_diff_bp": "drag_diff", "net_diff_bp": "net_diff", "identity_residual_max_bp": "identity_residual_max"})
        mv_agg = _with_bp(minvar_res["aggregate"], bp_map)
        if not mv_agg.empty:
            mv_agg["gross_minus_drag_minus_net_bp"] = mv_agg["gross_diff_mean_bp"] - mv_agg["drag_diff_mean_bp"] - mv_agg["net_diff_mean_bp"]
    # V1 reconciliation.
    v1_table = ROOT / "reports" / "tables" / "phase2_rejection_rates.csv"
    v1_rec_df, v1_rec_summary = _reconcile_v1(res, cal_dir, v1_table)
    # Input manifest.
    manifest_rows = []
    for role, diag in (("calibration", cal_diag), ("minvar", None), ("reference", None)):
        if role == "minvar" and minvar_res is not None:
            mv_records, mv_diag = nrs.load_raw_records(minvar_dir)
            diag = mv_diag
        if role == "reference" and ref_dir is not None and ref_dir.exists():
            try:
                _, ref_diag = nrs.load_raw_records(ref_dir)
                diag = ref_diag
            except Exception:
                diag = None
        if diag is None:
            continue
        for m in diag.get("manifest", []):
            manifest_rows.append({"role": role, "directory": diag.get("directory"), **m})
    manifest_df = pd.DataFrame(manifest_rows)
    # Validation checks.
    checks: list[dict[str, Any]] = []
    def add_check(name: str, value: Any, note: str = "") -> None:
        checks.append({"check": name, "value": value, "note": note})
    add_check("calibration_files_scanned", cal_diag["n_files_scanned"], str(cal_dir))
    add_check("calibration_records_loaded", cal_diag["n_records_loaded"], "raw records read-only")
    add_check("calibration_manifest_sha256", cal_diag["manifest_sha256"], "sha256 over sorted file:sha256 lines")
    add_check("conditions_computed", ",".join(res["settings"]["conditions"]), "condition = scenario + strength for v2")
    add_check("n_boot", res["settings"]["n_boot"], "circular block bootstrap draws")
    add_check("block_lengths", ",".join(str(b) for b in blocks), "pre-registered block lengths")
    add_check("primary_block", primary, "pre-registered primary block")
    add_check("bootstrap_seed_offset", res["settings"]["bootstrap_seed_offset"], "rng = default_rng(offset + data_seed)")
    diag = res["diagnostics"]
    for key in ("max_fee_abs_error", "max_fee_rel_error", "max_turnover_abs_error", "max_implied_rate_abs_error", "max_identity_residual", "max_explicit_start_equity_abs_error", "max_explicit_end_equity_abs_error", "max_explicit_gross_abs_error", "max_explicit_drag_abs_error"):
        add_check(key, diag.get(key), "recovered ledger cross-check")
    add_check("n_observations", diag.get("n_observations"), "strategy-month rows in calibration analysis")
    add_check("n_records_analysed", diag.get("n_records"), "calibration records with endpoints")
    add_check("n_bootstrap_interval_rows", diag.get("n_bootstrap_interval_rows"), "all conditions and endpoints")
    for k, v in summary_check.items():
        add_check(k, v, "monthly net returns vs raw summary.total_return/total_fees")
    if v1_rec_summary.get("status") == "compared":
        add_check("v1_reconciliation_rows", v1_rec_summary["rows_compared"], "recomputed vs reports/tables/phase2_rejection_rates.csv")
        add_check("v1_reconciliation_count_mismatches", v1_rec_summary["count_mismatches"], "two-sided/positive/negative counts")
        add_check("v1_reconciliation_max_mean_abs_diff", v1_rec_summary["max_mean_abs_diff"], "mean estimate across seeds")
    add_check("reference_sensitivity_status", ref_summary.get("status"), ref_summary.get("reason", ""))
    add_check("reference_coverage_status", ref_summary.get("coverage_status"), ref_summary.get("sensitivity_note", ""))
    add_check("minvar_status", minvar_info.get("status"), minvar_info.get("reason", ""))
    if not pair_agg_null.empty:
        add_check("reference_table_identity_residual_max_abs_bp", float(pair_agg_null["gross_minus_drag_minus_net_bp"].abs().max()), "max |gross - drag - net| mean across headline pairs")
    if not directional_null.empty:
        chk = directional_null[["two_sided_reject_count", "contains_zero_count", "n_seeds"]].copy()
        ok = bool(((chk["two_sided_reject_count"] + chk["contains_zero_count"]) == chk["n_seeds"]).all())
        add_check("two_sided_plus_contains_equals_n_seeds", ok, "complements on the same seeds, not independent evidence")
    checks_df = pd.DataFrame(checks)
    # Table paths.
    paths: dict[str, Path] = {
        "null_fee_decomposition": tables_dir / f"{prefix}_null_fee_decomposition.csv",
        "all_conditions_fee_decomposition": tables_dir / f"{prefix}_all_conditions_fee_decomposition.csv",
        "null_pair_seed_means": tables_dir / f"{prefix}_null_pair_seed_means.csv",
        "all_conditions_pair_seed_means": tables_dir / f"{prefix}_all_conditions_pair_seed_means.csv",
        "null_monthly_ledger_recovered": tables_dir / f"{prefix}_null_monthly_ledger_recovered.csv",
        "null_monthly_pair_decomposition": tables_dir / f"{prefix}_null_monthly_pair_decomposition.csv",
        "null_directional_rejection": tables_dir / f"{prefix}_null_directional_rejection.csv",
        "all_conditions_directional_rejection": tables_dir / f"{prefix}_all_conditions_directional_rejection.csv",
        "null_decomposition_endpoints": tables_dir / f"{prefix}_null_decomposition_endpoints.csv",
        "null_seed_intervals": tables_dir / f"{prefix}_null_seed_intervals.csv",
        "null_zero_rate_diagnostics": tables_dir / f"{prefix}_null_zero_rate_diagnostics.csv",
        "input_manifest": tables_dir / f"{prefix}_input_manifest.csv",
        "validation_checks": tables_dir / f"{prefix}_validation_checks.csv",
        "summary": tables_dir / f"{prefix}_summary.json",
        "reference_summary": tables_dir / f"{prefix}_reference_sensitivity_summary.json",
    }
    if v1_rec_df is not None:
        paths["v1_reconciliation"] = tables_dir / f"{prefix}_v1_reconciliation.csv"
    if not mv_seed.empty:
        paths["minvar_pair_seed_means"] = tables_dir / f"{prefix}_minvar_pair_seed_means.csv"
        paths["minvar_fee_decomposition"] = tables_dir / f"{prefix}_minvar_fee_decomposition.csv"
    if not ref_sensitivity_df.empty:
        paths["reference_endpoint_sensitivity"] = tables_dir / f"{prefix}_reference_endpoint_sensitivity.csv"
    fig_paths: dict[str, Path] = {}
    if not args.skip_figures:
        fig_paths = {
            "fee_decomposition": figures_dir / f"{prefix}_fee_decomposition.png",
            "null_directional_rejection": figures_dir / f"{prefix}_null_directional_rejection.png",
            "null_rejection_heatmap": figures_dir / f"{prefix}_null_rejection_heatmap.png",
            "decomposition_directional": figures_dir / f"{prefix}_decomposition_directional.png",
        }
        if not ref_sensitivity_df.empty:
            fig_paths["reference_sensitivity"] = figures_dir / f"{prefix}_reference_sensitivity.png"
    planned = list(paths.values()) + list(fig_paths.values())
    existing = [p for p in planned if p.exists()]
    if existing and not args.overwrite:
        raise SystemExit("refusing to overwrite existing outputs without --overwrite: " + ", ".join(str(p) for p in existing[:6]) + (" ..." if len(existing) > 6 else ""))
    # Write tables.
    _write_csv(pair_agg_null, paths["null_fee_decomposition"])
    _write_csv(pair_agg_all, paths["all_conditions_fee_decomposition"])
    _write_csv(pair_seed_null, paths["null_pair_seed_means"])
    _write_csv(pair_seed_all, paths["all_conditions_pair_seed_means"])
    _write_csv(null_ledger, paths["null_monthly_ledger_recovered"])
    _write_csv(null_pairs, paths["null_monthly_pair_decomposition"])
    _write_csv(directional_all, paths["all_conditions_directional_rejection"])
    _write_csv(directional_null, paths["null_directional_rejection"])
    _write_csv(decomp_out, paths["null_decomposition_endpoints"])
    _write_csv(seed_iv, paths["null_seed_intervals"])
    _write_csv(zero_diag, paths["null_zero_rate_diagnostics"])
    _write_csv(manifest_df, paths["input_manifest"])
    _write_csv(checks_df, paths["validation_checks"])
    if v1_rec_df is not None and "v1_reconciliation" in paths:
        _write_csv(v1_rec_df, paths["v1_reconciliation"])
    if not mv_seed.empty:
        _write_csv(mv_seed, paths["minvar_pair_seed_means"])
        _write_csv(mv_agg, paths["minvar_fee_decomposition"])
    if not ref_sensitivity_df.empty:
        _write_csv(ref_sensitivity_df, paths["reference_endpoint_sensitivity"])
    # Figures.
    if not args.skip_figures:
        _plot_fee_decomposition(pair_agg_null, fig_paths["fee_decomposition"], primary)
        _plot_null_directional(directional_null, primary, fig_paths["null_directional_rejection"])
        _plot_null_heatmap(directional_null, primary, fig_paths["null_rejection_heatmap"])
        _plot_decomposition_directional(decomp_ep, primary, fig_paths["decomposition_directional"])
        if not ref_sensitivity_df.empty and "reference_sensitivity" in fig_paths:
            _plot_reference_sensitivity(ref_sensitivity_df, primary, fig_paths["reference_sensitivity"])
    # Headline summary values (all computed from tables).
    headline = []
    if not pair_agg_null.empty:
        for r in pair_agg_null.to_dict("records"):
            headline.append({
                "pair": r["pair"],
                "pair_label": r["pair_label"],
                "headline": bool(r.get("headline", False)),
                "n_seeds": int(r["n_seeds"]),
                "gross_diff_bp": float(r["gross_diff_mean_bp"]),
                "fee_drag_diff_bp": float(r["drag_diff_mean_bp"]),
                "net_diff_bp": float(r["net_diff_mean_bp"]),
                "gross_t_ci_95_bp": [float(r["gross_diff_t_ci_low_bp"]), float(r["gross_diff_t_ci_high_bp"])],
                "fee_drag_t_ci_95_bp": [float(r["drag_diff_t_ci_low_bp"]), float(r["drag_diff_t_ci_high_bp"])],
                "net_t_ci_95_bp": [float(r["net_diff_t_ci_low_bp"]), float(r["net_diff_t_ci_high_bp"])],
            })
    headline_dir = {}
    if not directional_null.empty:
        prim = directional_null.loc[directional_null["block_len"].astype(int) == primary]
        for ep in ("ic_D_minus_C", "ret_D_minus_C", "ret_D_minus_A", "ret_C_minus_A", "ret_B_minus_A", "ic_C2_minus_C", "ret_C2_minus_C", "ret_D_minus_C2"):
            sub = prim.loc[prim["endpoint"] == ep]
            if sub.empty:
                continue
            r = sub.iloc[0]
            headline_dir[ep] = {
                "positive_count": int(r["positive_reject_count"]),
                "negative_count": int(r["negative_reject_count"]),
                "two_sided_count": int(r["two_sided_reject_count"]),
                "contains_zero_count": int(r["contains_zero_count"]),
                "n_seeds": int(r["n_seeds"]),
                "positive_rate": float(r["positive_reject_rate"]),
                "negative_rate": float(r["negative_reject_rate"]),
                "two_sided_rate": float(r["two_sided_reject_rate"]),
                "two_sided_wilson_95": [float(r["two_sided_reject_wilson_low"]), float(r["two_sided_reject_wilson_high"])],
                "two_sided_mcse": float(r["two_sided_reject_mcse"]),
                "mean_estimate": float(r["mean_estimate_across_seeds"]),
            }
    outputs_list = [str(p.relative_to(ROOT)) if p.is_relative_to(ROOT) else str(p) for p in list(paths.values()) + list(fig_paths.values())]
    summary = {
        "task": "P0.2 net-return zero-null interpretation revision and directional rejection rates",
        "disclaimer": DISCLAIMER,
        "synthetic_only": True,
        "generated_utc": utc_now_iso(),
        "code_fingerprint": code_fingerprint(),
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "packages": {"numpy": np.__version__, "pandas": pd.__version__, "scipy": scipy.__version__, "matplotlib": matplotlib.__version__},
        "invocation": {"argv": sys.argv, "cwd": str(Path.cwd()), "out_prefix": prefix},
        "protocol": {"path": str(protocol_path) if protocol_path else None, "sha256": protocol_sha, "version": protocol.get("version") if protocol else None, "requested_endpoints": res["settings"]["requested_endpoints"]},
        "inputs": {"calibration_dir": str(cal_dir), "calibration_files_scanned": cal_diag["n_files_scanned"], "calibration_records_loaded": cal_diag["n_records_loaded"], "calibration_manifest_sha256": cal_diag["manifest_sha256"], "minvar_dir": str(minvar_dir) if minvar_dir else None, "reference_dir": str(ref_dir) if ref_dir else None},
        "settings": res["settings"],
        "counts": res["counts"],
        "method": {
            "fee_drag": "fees / recovered start_equity; start_equity_1 = initial_cash, start_equity_t = start_equity_{t-1} * (1 + net_return_{t-1})",
            "gross_return": "net_return + fee_drag (accounting add-back; keeps original executed path; not a zero-fee rerun)",
            "fee_identity": "fees = 2 * (cost_bps_each_side / 10000) * turnover * start_equity; turnover is one-way = (buys + sells)/(2 * pre_trade_equity)",
            "aggregation": "per-seed mean across mature months, then equal-weight mean across seeds; cross-seed MCSE = sd/sqrt(n), t 95% CI",
            "per_seed_inference": "circular block bootstrap, 10000 draws, pre-registered block lengths 1/3/6/12, primary 6; rng seed offset + data seed; Wilson 95% intervals and MCSE sqrt(p(1-p)/n) for all directional rates",
            "rates": "all rates in CSVs are proportions in [0,1]; multiply by 100 for percent",
        },
        "validation": {**{k: diag.get(k) for k in ("max_fee_abs_error", "max_fee_rel_error", "max_turnover_abs_error", "max_implied_rate_abs_error", "max_identity_residual", "max_explicit_start_equity_abs_error", "max_explicit_end_equity_abs_error", "max_explicit_gross_abs_error", "max_explicit_drag_abs_error", "n_observations", "n_records", "n_dropped_rows", "n_bootstrap_interval_rows")}, **summary_check},
        "v1_reconciliation": v1_rec_summary,
        "minvar": minvar_info,
        "reference_sensitivity": ref_summary,
        "headline_fee_decomposition": headline,
        "headline_directional_primary": headline_dir,
        "notes": [
            DISCLAIMER,
            "旧预注册规则、旧报告、旧协议锁、旧 raw 未修改；本文件为统计口径修订与新增证据。",
            "IC 端点在无信号 DGP 下零均值假设有对称性依据；净收益端点的零均值假设未证明，仅称零值拒绝率与区间含零比例，不称 FPR。",
            "含零比例 = 1 - 双侧拒绝比例（同一批种子），二者互补，不是两份独立证据。",
            "Wilson 区间包含名义值不等于精确校准；100 个种子的比例估计本身有 Monte Carlo 误差。",
            "按账本加回费用保留原成交路径，不能替代把费率设为零后重新跑账本。",
            "参考均值敏感性是敏感性范围，不是精确覆盖率；参考精度不足或未提供时标注覆盖率尚未确认。",
        ],
        "outputs": outputs_list,
    }
    _write_json(ref_summary, paths["reference_summary"])
    _write_json(summary, paths["summary"])
    elapsed = time.perf_counter() - t0
    print("P0.2 analysis complete in %.1fs; prefix=%s; n_records=%d; conditions=%s" % (elapsed, prefix, res["counts"]["n_loaded_records"], ",".join(res["settings"]["conditions"])))
    print("null headline decomposition (bp/month):")
    if not pair_agg_null.empty:
        for r in pair_agg_null.loc[pair_agg_null["headline"]].to_dict("records"):
            print("  %-4s gross=% .4f drag=% .4f net=% .4f" % (r["pair_label"], r["gross_diff_mean_bp"], r["drag_diff_mean_bp"], r["net_diff_mean_bp"]))
    print("v1 reconciliation:", v1_rec_summary.get("status"), "mismatches=", v1_rec_summary.get("count_mismatches"))
    print("reference sensitivity:", ref_summary.get("status"), "| coverage_confirmed=" + str(ref_summary.get("coverage_status") == "参考精度达标（敏感性范围，非精确覆盖率）"))
    print("summary:", paths["summary"])


def main(argv: Sequence[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python scripts/p0_2_net_return_analysis.py")
    p.add_argument("--calibration-dir", default="runs/phase2_calibration")
    p.add_argument("--minvar-dir", default="runs/phase2_minvar")
    p.add_argument("--skip-minvar", action="store_true")
    p.add_argument("--reference-dir", default=None, help="explicit independent reference raw directory (e.g. runs/synthetic_v2/reference_null_4001_4200/raw)")
    p.add_argument("--reference-condition", default="null")
    p.add_argument("--reference-min-seeds", type=int, default=nrs.REFERENCE_MIN_SEEDS)
    p.add_argument("--reference-precision-ratio-max", type=float, default=nrs.REFERENCE_PRECISION_RATIO_MAX)
    p.add_argument("--protocol", default=None, help="optional synthetic-v2 protocol JSON; reads analysis.n_boot/block_lengths/bootstrap_seed_offset/endpoints")
    p.add_argument("--ignore-protocol-endpoints", action="store_true")
    p.add_argument("--conditions", default=None, help="comma-separated condition names; default all")
    p.add_argument("--n-boot", type=int, default=None)
    p.add_argument("--blocks", default=None, help="comma-separated block lengths, e.g. 1,3,6,12")
    p.add_argument("--primary-block", type=int, default=None)
    p.add_argument("--bootstrap-seed-offset", type=int, default=None)
    p.add_argument("--initial-cash", type=float, default=None)
    p.add_argument("--cost-bps-each-side", type=float, default=None)
    p.add_argument("--out-root", default="reports/synthetic_v2")
    p.add_argument("--out-prefix", default="p0_2")
    p.add_argument("--overwrite", action="store_true", help="allow overwriting outputs with the same prefix")
    p.add_argument("--skip-figures", action="store_true")
    args = p.parse_args(list(argv) if argv is not None else None)
    protocol, protocol_path, protocol_sha = _load_protocol(args.protocol)
    _build_outputs(args, protocol, protocol_path, protocol_sha)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
