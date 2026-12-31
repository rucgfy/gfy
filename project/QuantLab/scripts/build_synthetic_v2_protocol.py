"""Build the frozen synthetic v2 formal protocol from pilot strength calibration.

Selection uses ONLY pilot seeds 3001-3010.  For each target mean Rank IC the
pilot grid point closest in IC is used; if two adjacent pilot points bracket the
target on a monotone stretch, piecewise-linear interpolation is used.  Selected
strengths are rounded to 3 significant digits and frozen in the protocol JSON.
"""
from __future__ import annotations

import argparse
import copy
import json
import math
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
TARGETS = [0.01, 0.02, 0.03, 0.05]


def _select_alpha(grid: list[tuple[float, float]], target: float) -> dict:
    grid = sorted(grid)
    xs = [g[0] for g in grid]
    ys = [g[1] for g in grid]
    nearest = min(grid, key=lambda g: (abs(g[1] - target), g[0]))
    result = {"method": "nearest", "alpha": nearest[0], "pilot_ic": nearest[1]}
    # find a monotone increasing segment that brackets the target
    for i in range(len(grid) - 1):
        (x0, y0), (x1, y1) = grid[i], grid[i + 1]
        if y1 > y0 + 1e-12 and y0 <= target <= y1:
            alpha = x0 + (target - y0) * (x1 - x0) / (y1 - y0)
            result = {"method": f"interpolate_between_{x0:g}_{x1:g}", "alpha": alpha, "pilot_ic": target}
            break
    alpha_rounded = float(f"{result['alpha']:.3g}")
    return {**result, "alpha_rounded": alpha_rounded, "nearest_alpha": nearest[0], "nearest_pilot_ic": nearest[1]}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pilot-summary", default="reports/synthetic_v2/tables/v2_pilot_condition_ic_means.csv")
    ap.add_argument("--protocol-out", default="configs/synthetic_v2.json")
    ap.add_argument("--pilot-protocol", default="configs/synthetic_v2_pilot.json")
    ap.add_argument("--pilot-run", default="runs/synthetic_v2/pilot_3001_3010_v1")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    summary_path = ROOT / args.pilot_summary
    df = pd.read_csv(summary_path, keep_default_na=False)
    for col in ("strength", "ic_C", "ic_D", "ic_C2", "n_seeds"):
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")
    lin = df.loc[(df["scenario"] == "linear") & df["ic_C"].notna()].sort_values("strength")
    nonlin = df.loc[(df["scenario"] == "nonlinear") & df["ic_D"].notna()].sort_values("strength")
    grid_lin = [(float(r.strength), float(r.ic_C)) for r in lin.itertuples(index=False)]
    grid_nonlin = [(float(r.strength), float(r.ic_D)) for r in nonlin.itertuples(index=False)]
    rows = []
    selected = {"linear": [], "nonlinear": []}
    for scenario, grid, ruler in [("linear", grid_lin, "ic_C"), ("nonlinear", grid_nonlin, "ic_D")]:
        used: set[float] = set()
        for t in TARGETS:
            res = _select_alpha(grid, t)
            alpha = res["alpha_rounded"]
            # keep four distinct strengths; if rounding collides, nudge to nearest unused grid point
            if alpha in used:
                candidates = [x for x, _ in grid if x not in used]
                alpha = min(candidates, key=lambda x: abs(x - alpha)) if candidates else alpha
            used.add(alpha)
            rows.append({
                "scenario": scenario,
                "ruler": ruler,
                "target_ic": t,
                "selected_alpha": alpha,
                "selection_method": res["method"],
                "pilot_ic_at_selected": res["pilot_ic"],
                "nearest_grid_alpha": res["nearest_alpha"],
                "nearest_grid_pilot_ic": res["nearest_pilot_ic"],
                "pilot_seeds": "3001-3010",
            })
            selected[scenario].append(alpha)
    calib = pd.DataFrame(rows)
    out_calib = ROOT / "reports" / "synthetic_v2" / "tables" / "v2_pilot_strength_calibration.csv"
    out_calib.parent.mkdir(parents=True, exist_ok=True)
    calib.to_csv(out_calib, index=False)
    print(calib.to_string(index=False))
    print("selected:", selected)
    if args.dry_run:
        return 0
    pilot_protocol = json.loads((ROOT / args.pilot_protocol).read_text(encoding="utf-8"))
    protocol = copy.deepcopy(pilot_protocol)
    import sys
    sys.path.insert(0, str(ROOT))
    from quantlab.artifacts import code_fingerprint, sha256_file
    from quantlab.experiments.synthetic_v2 import protocol_conditions
    protocol["version"] = "synthetic_v2_1.0"
    protocol["protocol_name"] = "QuantLab synthetic v2 formal weak-signal, C2 interaction and null reference protocol"
    protocol["status"] = "locked_before_formal_evaluation"
    protocol["created_utc"] = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    protocol["code_fingerprint"] = code_fingerprint()
    protocol["purpose"] = "Formal synthetic v2 evaluation: weak-signal power curves (linear/nonlinear, four strengths plus one common null baseline), C2 structural-prior interaction control on identical paths, and independent reference-mean null calibration. Synthetic data only."
    protocol["conditions"] = {
        "null": [{"scenario": "null", "strength": None, "tag": "null"}],
        "linear": [{"scenario": "linear", "strength": a, "tag": f"linear_s{a}"} for a in selected["linear"]],
        "nonlinear": [{"scenario": "nonlinear", "strength": a, "tag": f"nonlinear_s{a}"} for a in selected["nonlinear"]],
    }
    protocol["strength_grid"] = selected
    protocol["strength_calibration"]["selected_strengths"] = selected
    protocol["strength_calibration"]["selection_rule_used"] = "Pilot seeds 3001-3010; monotone piecewise-linear interpolation over pilot mean IC (linear ruler ic_C, nonlinear ruler ic_D) when bracketed, otherwise nearest grid point; rounded to 3 significant digits; four distinct strengths enforced."
    protocol["strength_calibration"]["pilot_ic_means"] = {
        f"{r.scenario}_{r.target_ic:g}": {"selected_alpha": r.selected_alpha, "pilot_ic_at_selected": r.pilot_ic_at_selected, "method": r.selection_method}
        for r in calib.itertuples(index=False)
    }
    protocol["seed_usage"] = {
        "note": "Historical seeds 42, 501-503, 1001-1100, 2001-2050 are reserved for historical v1 records. New seeds: pilot 3001-3010, formal 3101-3200, independent reference 4001-4200. Checked against repo artifacts before lock.",
        "pilot": protocol["seeds"]["pilot"],
        "formal": protocol["seeds"]["formal"],
        "reference": protocol["seeds"]["reference"],
    }
    protocol["pilot_evidence"] = {
        "run_dir": args.pilot_run,
        "run_manifest_sha256": sha256_file(ROOT / args.pilot_run / "run_manifest.json"),
        "pilot_condition_ic_means_sha256": sha256_file(summary_path),
        "strength_calibration_sha256": sha256_file(out_calib),
        "pilot_protocol": args.pilot_protocol,
        "pilot_protocol_sha256": sha256_file(ROOT / args.pilot_protocol),
    }
    protocol["notes"] = [
        "Synthetic data only; not evidence about real A-share performance.",
        "Formal seeds 3101-3200 and reference seeds 4001-4200 must not be read before this protocol is locked.",
        "Strength grid selected only on pilot seeds 3001-3010; no formal result was used.",
        "C2 is a structural-prior control with a pre-specified momentum x low-volatility feature; it cannot show automatic discovery of unknown interactions.",
        "If any DGP, strength, endpoint, block length or code changes, create a new protocol version and fresh seeds.",
    ]
    # validate that protocol_conditions returns the intended 9 conditions
    conds = protocol_conditions(protocol)
    assert len(conds) == 9, len(conds)
    out = ROOT / args.protocol_out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(protocol, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("wrote", out, "sha256", sha256_file(out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
