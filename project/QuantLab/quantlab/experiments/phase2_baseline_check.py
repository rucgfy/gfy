"""Compare the lightweight seed-42 harness run with the frozen S1 demo result."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from ..artifacts import PROJECT_ROOT, utc_now_iso, write_json
from .phase2_analysis import bootstrap_indices, ci_from_idx, endpoint_series, load_records


def baseline_check(phase2_seed42_dir: str | Path, demo_run_dir: str | Path) -> dict[str, Any]:
    out = Path(phase2_seed42_dir)
    recs = load_records(out)
    if not recs:
        raise FileNotFoundError(f"no raw record under {out}")
    rec = recs[0]
    series = endpoint_series(rec)
    # Reproduction check only: reuse the original demo bootstrap seed (42), not
    # the multi-seed protocol stream, so the CI can be compared exactly.
    rng = np.random.default_rng(42)
    n = len(series["ic_D_minus_C"])
    idx = bootstrap_indices(n, 6, 10000, rng)
    ic_lo, ic_hi = ci_from_idx(series["ic_D_minus_C"].to_numpy(dtype=float), idx)
    ret_lo, ret_hi = ci_from_idx(series["ret_D_minus_C"].to_numpy(dtype=float), idx)
    comp_path = Path(demo_run_dir) / "metrics" / "comparisons.csv"
    comp = pd.read_csv(comp_path) if comp_path.exists() else pd.DataFrame()
    def row(layer: str, comparison: str) -> dict[str, Any] | None:
        if comp.empty:
            return None
        m = comp.loc[(comp["sample"] == "dev") & (comp["layer"] == layer) & (comp["comparison"] == comparison)]
        if m.empty:
            return None
        r = m.iloc[0]
        return {k: (None if pd.isna(r.get(k)) else float(r.get(k))) for k in ("n_months", "mean_diff", "ci_low", "ci_high")}
    base_ic = row("ranking", "lightgbm_minus_ridge")
    base_ret = row("economic", "lightgbm_minus_ridge")
    res = {
        "generated_utc": utc_now_iso(),
        "n_months": int(n),
        "phase2_seed42": {
            "ic_D_minus_C": {"mean": float(series["ic_D_minus_C"].mean()), "ci_low": ic_lo, "ci_high": ic_hi},
            "ret_D_minus_C": {"mean": float(series["ret_D_minus_C"].mean()), "ci_low": ret_lo, "ci_high": ret_hi},
        },
        "demo_run": {"ic_D_minus_C": base_ic, "ret_D_minus_C": base_ret},
        "tolerance": 1e-8,
        "note": "Synthetic engineering check; seed 42 is not part of the 100 evaluation seeds.",
    }
    checks = []
    for name, p2_key, base in [("ic", "ic_D_minus_C", base_ic), ("ret", "ret_D_minus_C", base_ret)]:
        if base is None:
            checks.append({"endpoint": p2_key, "passed": False, "reason": "missing baseline row"})
            continue
        p2 = res["phase2_seed42"][p2_key]
        ok = all(abs(p2[k] - base[b]) <= 1e-8 for k, b in [("mean", "mean_diff"), ("ci_low", "ci_low"), ("ci_high", "ci_high")])
        checks.append({"endpoint": p2_key, "passed": bool(ok), "phase2": p2, "baseline": base})
    res["checks"] = checks
    res["passed"] = all(c["passed"] for c in checks)
    write_json(out / "baseline_check.json", res)
    return res


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m quantlab.experiments.phase2_baseline_check")
    p.add_argument("--out", required=True)
    p.add_argument("--demo-run", default="runs/demo-clean-01")
    args = p.parse_args(argv)
    demo = Path(args.demo_run)
    if not demo.is_absolute():
        demo = PROJECT_ROOT / demo
    res = baseline_check(args.out, demo)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res.get("passed") else 4


if __name__ == "__main__":
    raise SystemExit(main())
