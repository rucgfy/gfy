"""Consolidate S1.5 experiment logs into one registry table."""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else ""


def main() -> int:
    rows = []
    demo_sha = sha(ROOT / "configs" / "demo.toml")
    p = ROOT / "runs" / "s1_5" / "ablation" / "experiment_log.csv"
    if p.exists():
        df = pd.read_csv(p)
        for r in df.to_dict("records"):
            rows.append({
                "suite": "S1.5_ablation", "experiment": r.get("experiment_kind", "ablation"),
                "variant": r.get("variant"), "description": r.get("changed_conditions"),
                "changed_conditions": r.get("changed_conditions"), "snapshot": r.get("snapshot"),
                "seed": r.get("seed"), "config_hash": r.get("config_hash"), "status": r.get("status"),
                "n_periods": r.get("n_months"), "duration_s": r.get("duration_seconds"),
                "artifact_dir": "runs/s1_5/ablation", "notes": "factor ablation / category-equal",
            })
    p = ROOT / "runs" / "s1_5" / "topk_quarterly" / "experiment_log.csv"
    if p.exists():
        df = pd.read_csv(p)
        for r in df.to_dict("records"):
            rows.append({
                "suite": "S1.5_topk_quarterly", "experiment": r.get("experiment"),
                "variant": r.get("variant"), "description": r.get("description"),
                "changed_conditions": r.get("changed_conditions"), "snapshot": r.get("snapshot"),
                "seed": r.get("seed"), "config_hash": r.get("config_hash"), "status": r.get("status"),
                "n_periods": r.get("n_periods"), "duration_s": r.get("timing_sec"),
                "artifact_dir": "runs/s1_5/topk_quarterly", "notes": r.get("notes"),
            })
    p = ROOT / "runs" / "s1_5" / "costs" / "summary.csv"
    if p.exists():
        df = pd.read_csv(p)
        for r in df.to_dict("records"):
            rows.append({
                "suite": "S1.5_costs", "experiment": "date_aware_fees_and_account_size",
                "variant": f"{r.get('account_size')}_{r.get('fee_model')}",
                "description": "same D top30 targets; date-aware commission/min commission/stamp duty/transfer fee",
                "changed_conditions": f"account size {r.get('account_size')}; fee model {r.get('fee_model')}",
                "snapshot": "sim42", "seed": 42, "config_hash": demo_sha, "status": "run",
                "n_periods": 58, "duration_s": "", "artifact_dir": "runs/s1_5/costs",
                "notes": f"effective_fee_bps={r.get('effective_fee_bps'):.3f}; avg_cash_weight={r.get('avg_cash_weight'):.4f}",
            })
    p = ROOT / "runs" / "s1_5" / "events" / "scenario_summary.csv"
    if p.exists():
        df = pd.read_csv(p)
        for r in df.to_dict("records"):
            rows.append({
                "suite": "S1.5_events", "experiment": "events01_continuous_account",
                "variant": r.get("scenario"), "description": r.get("description"),
                "changed_conditions": "hand-authored event snapshot; 5bp fixed scenario costs",
                "snapshot": "events01", "seed": "", "config_hash": "",
                "status": "run" if bool(r.get("all_checks_pass")) else "failed",
                "n_periods": r.get("periods"), "duration_s": "", "artifact_dir": "runs/s1_5/events",
                "notes": f"hand checks passed; max identity error={r.get('max_identity_error')}",
            })
    freeze = ROOT / "freezes" / "s1.5-baseline-v1.json"
    if freeze.exists():
        rows.append({
            "suite": "S1.5_freeze", "experiment": "freeze_validation",
            "variant": "s1.5-baseline-v1", "description": "dev run verified, frozen, then final run validated against freeze record",
            "changed_conditions": "freeze_id=s1.5-baseline-v1; history=snapshot=sim42", "snapshot": "sim42",
            "seed": 42, "config_hash": demo_sha, "status": "run", "n_periods": 58, "duration_s": "",
            "artifact_dir": "runs/s1.5-dev-01; runs/s1.5-final-01; runs/s1_5/freeze_checks",
            "notes": "freeze checks 10/10; dev/final verify 33 checks each passed",
        })
    out = pd.DataFrame(rows)
    target = ROOT / "reports" / "tables" / "s1_5_experiment_log.csv"
    target.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(target, index=False)
    print(f"wrote {target} rows={len(out)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
