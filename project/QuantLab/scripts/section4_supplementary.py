r"""Run Section-4 post-hoc supplementary analyses on historical synthetic detail.

Post-hoc / exploratory only.  Reads existing runs/ artefacts, does not retrain,
does not modify historical runs or pre-registered verdicts.  No real data, no
broker, no live trading.

Usage (from the repository root):
    .\.venv\Scripts\python.exe scripts\section4_supplementary.py
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from quantlab.experiments.supplementary_analyses import run_all  # noqa: E402


def _print_excerpt(summary: dict) -> None:
    print("Section 4 post-hoc supplementary analyses (synthetic data only)")
    print(f"overall_status = {summary.get('overall_status')}")
    print(f"all_reference_checks_passed = {summary.get('all_reference_checks_passed')}")
    print("analyses:", json.dumps(summary.get("analyses"), ensure_ascii=False))
    print()
    print("Reference reproduction checks:")
    for row in summary.get("reference_checks", []):
        rec = "not_run" if row.get("recomputed") is None else f"{row['recomputed']:.6g}"
        status = "PASS" if row.get("passed") is True else ("FAIL" if row.get("passed") is False else "not_run")
        print(f"  [{status}] {row['check_id']}: reference={row['reference']} recomputed={rec} diff={row.get('abs_diff')} ({row['unit']})")
    print()
    k50 = summary.get("summaries", {}).get("k50", {})
    if k50.get("status") == "ok":
        print("K=50 highlight:", json.dumps(k50.get("D50_minus_D100"), ensure_ascii=False))
    mom = summary.get("summaries", {}).get("momentum", {})
    if mom.get("status") == "ok":
        dc = mom.get("demo_D_minus_C", {})
        cons = mom.get("demo_consistency", {})
        print("full vs demo consistency:", json.dumps({"all_passed": cons.get("all_passed"), "max_abs_diff": cons.get("max_abs_diff"), "n_rows": cons.get("n_rows")}))
        print("demo D-C:", json.dumps({k: round(v, 8) if isinstance(v, (int, float)) else v for k, v in dc.items()}, ensure_ascii=False))
    minv = summary.get("summaries", {}).get("minvar", {})
    if minv.get("status") == "ok":
        print("minvar n_seeds:", minv.get("sample", {}).get("n_seeds"), "weight_audit:", json.dumps(minv.get("weight_audit")))
        for row in minv.get("tradeoff", []):
            print("  tradeoff", row["pair"], f"vol={row['future_vol_diff_pp']:+.4f}pp", f"ret={row['annualized_return_diff_pp']:+.4f}pp", f"sharpe={row['sharpe_diff']:+.4f}", f"fees={row['fees_diff_cny']:+.0f}CNY")
    sim = summary.get("summaries", {}).get("sim42", {})
    if sim.get("status") == "ok":
        pic = sim.get("primary_ic", {})
        pret = sim.get("primary_return", {})
        print("sim42 IC freq:", {k: pic.get(k) for k in ("origin_demo_mean", "null_mean", "null_sd", "count_ge_origin", "count_abs_ge_origin", "fraction_ge_origin", "fraction_abs_ge_origin", "wilson_same_tail_low", "wilson_same_tail_high", "wilson_abs_ge_low", "wilson_abs_ge_high")})
        print("sim42 RET freq:", {k: pret.get(k) for k in ("origin_demo_mean", "null_mean", "count_ge_origin", "count_abs_ge_origin", "fraction_ge_origin", "fraction_abs_ge_origin")})
        print("sim42 L6 context:", json.dumps(sim.get("l6_context")))
    print()
    print("Outputs:")
    for t in summary.get("tables", []):
        print(f"  {t['path']} ({t['rows']} rows)")
    for f in summary.get("figures", []):
        print(f"  {f['path']}")
    print(f"  {summary.get('summary_path')}")
    print(f"  {summary.get('inputs_manifest')} ({summary.get('inputs_manifest_rows')} input files)")
    if summary.get("figure_error"):
        print("figure_error:", summary["figure_error"])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Section 4 post-hoc supplementary analyses (synthetic only)")
    parser.add_argument("--root", default=str(ROOT), help="repository root (default: this checkout)")
    parser.add_argument("--run-dir", default=None, help="output run directory (default: runs/synthetic_v2/section4)")
    parser.add_argument("--tables-dir", default=None, help="CSV table directory (default: reports/synthetic_v2/tables)")
    parser.add_argument("--figures-dir", default=None, help="figure directory (default: reports/synthetic_v2/figures)")
    parser.add_argument("--block-len", type=int, default=6)
    parser.add_argument("--n-boot", type=int, default=10000)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--block-lengths", default="1,3,6,12")
    parser.add_argument("--no-figures", action="store_true", help="skip PNG figures")
    parser.add_argument("--no-null-rejections", action="store_true", help="skip recomputing L=6 null-seed rejections")
    args = parser.parse_args(argv)
    blocks = [int(x) for x in args.block_lengths.split(",") if x.strip()]
    summary = run_all(
        args.root,
        run_dir=args.run_dir,
        tables_dir=args.tables_dir,
        figures_dir=args.figures_dir,
        block_len=args.block_len,
        n_boot=args.n_boot,
        boot_seed=args.seed,
        block_lengths=blocks,
        recompute_null_rejections=not args.no_null_rejections,
        make_figures=not args.no_figures,
    )
    _print_excerpt(summary)
    if summary.get("overall_status") == "ok" and summary.get("all_reference_checks_passed") is True:
        return 0
    if summary.get("overall_status") == "not_run":
        return 0  # honest not_run: evidence written, nothing fabricated
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
