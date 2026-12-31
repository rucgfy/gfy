"""End-to-end negative/positive checks for the freeze guard on a real dev run.

v2.1.1 evidence-isolation change: every invocation creates a unique, retained
working directory under ``<out_dir>/work/`` (UTC timestamp + pid + random suffix).
Every per-case directory is retained on disk; nothing is deleted or recursively
cleaned.  The ``missing_dev_run`` case points at a runs root that is never created
instead of copying a run and removing it.
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import secrets
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from typing import Any

import pandas as pd

from quantlab.artifacts import PROJECT_ROOT, read_json, utc_now_iso, write_json
from quantlab.config import load_config
from quantlab.errors import QuantLabError
from quantlab.freeze_guard import validate_freeze

DEFAULT_SOURCE = "synthetic"
DEFAULT_SNAPSHOT = "sim42"
DEFAULT_HISTORY = "sim42"

# (label, options, expected observed code).  "pass" means validation succeeds.
CASES: tuple[tuple[str, dict[str, Any], str], ...] = (
    ("valid", {}, "pass"),
    ("missing_freeze_file", {"_freeze_id": "missing-freeze-v1"}, "FREEZE_NOT_FOUND"),
    ("tampered_freeze_record", {"_tamper": "record"}, "FREEZE_RECORD_DIGEST_MISMATCH"),
    ("tampered_dev_artifact", {"_tamper": "artifact"}, "FREEZE_VERIFY_FAILED"),
    # Never copy-then-delete a run: this case simply references a runs_root that
    # does not exist, so the guard must report FREEZE_RUN_NOT_FOUND.
    ("missing_dev_run", {"_missing_runs_root": True}, "FREEZE_RUN_NOT_FOUND"),
    ("config_mismatch", {"_config_change": True}, "FREEZE_CONFIG_MISMATCH"),
    ("history_mismatch", {"_history": "sim42-other"}, "FREEZE_HISTORY_MISMATCH"),
    ("snapshot_mismatch", {"_snapshot": "other"}, "FREEZE_SNAPSHOT_MISMATCH"),
    ("run_id_mismatch", {"_run_id": "other-run"}, "FREEZE_RUN_ID_MISMATCH"),
    ("source_mismatch", {"_source": "real"}, "FREEZE_SOURCE_MISMATCH"),
)


def _unique_work_root(out_dir: Path) -> Path:
    """Create and return a brand-new retained work directory under out_dir/work."""

    work_base = out_dir / "work"
    work_base.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    for _attempt in range(100):
        candidate = work_base / f"{stamp}_pid{os.getpid()}_{secrets.token_hex(4)}"
        try:
            candidate.mkdir(parents=False, exist_ok=False)
        except FileExistsError:
            continue
        return candidate
    raise RuntimeError(f"could not create a unique work directory under {work_base}")


def run_checks(dev_run: str, freeze_id: str, config_path: str, out_dir: Path) -> dict[str, Any]:
    cfg = load_config(config_path)
    src_run = PROJECT_ROOT / "runs" / dev_run
    src_freeze = PROJECT_ROOT / "freezes" / f"{freeze_id}.json"
    if not src_run.exists() or not src_freeze.exists():
        raise FileNotFoundError(f"missing dev run or freeze: {src_run}, {src_freeze}")

    out_dir = Path(out_dir)
    work_root = _unique_work_root(out_dir)
    rows: list[dict[str, Any]] = []
    case_dirs: dict[str, str] = {}
    for label, opts, expected in CASES:
        case = work_root / label
        case.mkdir(parents=False, exist_ok=False)
        runs_root = case / "runs"
        freezes_root = case / "freezes"
        missing_runs_root = bool(opts.get("_missing_runs_root"))
        if missing_runs_root:
            # Do not create runs_root and do not copy a run: the case must fail
            # with FREEZE_RUN_NOT_FOUND because the run directory is absent.
            freezes_root.mkdir(parents=True)
        else:
            runs_root.mkdir(parents=True)
            freezes_root.mkdir(parents=True)
            shutil.copytree(src_run, runs_root / dev_run)
        fid = opts.get("_freeze_id", freeze_id)
        shutil.copy2(src_freeze, freezes_root / f"{freeze_id}.json")
        kwargs: dict[str, Any] = {
            "config": cfg, "source": DEFAULT_SOURCE, "snapshot": DEFAULT_SNAPSHOT,
            "history": DEFAULT_HISTORY, "require_history": True,
            "runs_root": runs_root, "freezes_root": freezes_root,
        }
        if opts.get("_tamper") == "record":
            rec_path = freezes_root / f"{freeze_id}.json"
            rec = read_json(rec_path)
            rec["config_sha256"] = "0" * 64
            rec_path.write_text(json.dumps(rec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        elif opts.get("_tamper") == "artifact":
            p = runs_root / dev_run / "metrics" / "summary.csv"
            df = pd.read_csv(p)
            col = "mean_monthly_return" if "mean_monthly_return" in df.columns else df.columns[-1]
            df.loc[0, col] = float(df.loc[0, col]) + 1.0
            df.to_csv(p, index=False)
        if opts.get("_config_change"):
            bad = copy.deepcopy(cfg)
            bad["top_k"] = int(bad["top_k"]) + 1
            kwargs["config"] = bad
        if "_history" in opts:
            kwargs["history"] = opts["_history"]
        if "_snapshot" in opts:
            kwargs["snapshot"] = opts["_snapshot"]
            kwargs["history"] = None
            kwargs["require_history"] = False
        if "_run_id" in opts:
            kwargs["run_id"] = opts["_run_id"]
        if "_source" in opts:
            kwargs["source"] = opts["_source"]
        try:
            rec = validate_freeze(fid, **kwargs)
            passed = expected == "pass"
            code = "PASS" if passed else "UNEXPECTED_PASS"
            detail = f"checks={len(rec.get('checks', []))}"
        except QuantLabError as exc:
            code = getattr(exc, "code", None) or str(exc).split(":", 1)[0]
            passed = (expected != "pass" and code == expected)
            detail = str(exc)[:300]
        rows.append({
            "case": label,
            "expected": expected,
            "observed": code,
            "passed": bool(passed),
            "detail": detail,
            "case_dir": str(case),
            "runs_root": str(runs_root),
            "freezes_root": str(freezes_root),
        })
        case_dirs[label] = str(case)

    df = pd.DataFrame(rows)
    out_dir.mkdir(parents=True, exist_ok=True)
    df.to_csv(out_dir / "checks.csv", index=False)
    report = {
        "generated_utc": utc_now_iso(),
        "dev_run": dev_run,
        "freeze_id": freeze_id,
        "n_cases": int(len(df)),
        "n_passed": int(df["passed"].sum()),
        "all_passed": bool(df["passed"].all()),
        "cases": rows,
        "work_root": str(work_root),
        "case_dirs": case_dirs,
        "notes": [
            "End-to-end checks against a copied real dev run/freeze; synthetic engineering validation only.",
            "v2.1.1 evidence isolation: every invocation creates and retains a unique work directory under <out_dir>/work, and every case directory is retained. No recursive deletion or temporary-directory cleanup is performed.",
            "The missing_dev_run case uses a runs_root that is never created; no run directory is copied and removed.",
        ],
    }
    write_json(out_dir / "report.json", report)
    return report


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python scripts/freeze_checks.py")
    p.add_argument("--dev-run", required=True)
    p.add_argument("--freeze-id", required=True)
    p.add_argument("--config", default="configs/demo.toml")
    p.add_argument("--out", default="runs/s1_5/freeze_checks")
    args = p.parse_args(argv)
    out = Path(args.out)
    if not out.is_absolute():
        out = PROJECT_ROOT / out
    cfg = args.config
    if not Path(cfg).is_absolute():
        cfg = str(PROJECT_ROOT / cfg)
    report = run_checks(args.dev_run, args.freeze_id, cfg, out)
    print(pd.DataFrame(report["cases"]).to_string(index=False))
    print(f"passed {report['n_passed']}/{report['n_cases']}")
    return 0 if report["all_passed"] else 4


if __name__ == "__main__":
    raise SystemExit(main())
