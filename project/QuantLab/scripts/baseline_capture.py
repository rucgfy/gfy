"""Capture the pre-modification QuantLab baseline: source snapshot, manifests, hashes.

Run from repo root:
    python scripts/baseline_capture.py --snapshot-dir "F:/QuantLab_snapshots/quantlab_src_baseline_20261228"

This script never edits project source.  It writes evidence only under
reports/synthetic_v2/baseline/ and (optionally) a source copy outside the repo.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "reports" / "synthetic_v2" / "baseline"
INCLUDE_DIRS = ["quantlab", "scripts", "configs", "tests", "docs", "reports", "dashboard", "notebooks", "src"]
INCLUDE_FILES = ["README.md", "STATUS.md", "requirements.in", "requirements.lock", ".gitignore", ".gitattributes"]
EXCLUDE_PARTS = {"__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache"}
EXTERNAL_DIRS = ["runs", "data", "freezes"]


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def run(cmd: list[str]) -> dict:
    p = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace")
    return {"cmd": cmd, "returncode": p.returncode, "stdout": p.stdout.strip(), "stderr": p.stderr.strip()}


def include_file(rel: Path) -> bool:
    if any(part in EXCLUDE_PARTS for part in rel.parts):
        return False
    if rel.suffix in {".pyc", ".pyo"}:
        return False
    # The baseline evidence directory is produced by this script; it is not
    # part of the reproducible source baseline and must not be self-hashed.
    if rel.as_posix().startswith("reports/synthetic_v2/baseline/"):
        return False
    return True


def collect_source_files() -> list[Path]:
    out: list[Path] = []
    for name in INCLUDE_FILES:
        p = ROOT / name
        if p.exists() and include_file(Path(name)):
            out.append(Path(name))
    for d in INCLUDE_DIRS:
        base = ROOT / d
        if not base.exists():
            continue
        for p in sorted(base.rglob("*")):
            if p.is_file() and include_file(p.relative_to(ROOT)):
                out.append(p.relative_to(ROOT))
    return sorted(set(out), key=lambda x: x.as_posix())


def verify_protocol_lock() -> dict:
    lock_path = ROOT / "reports" / "phase2_protocol_lock.json"
    lock = json.loads(lock_path.read_text(encoding="utf-8"))
    file_checks = []
    for rel, expected in lock["file_sha256"].items():
        p = ROOT / rel
        actual = sha256_file(p) if p.exists() else None
        file_checks.append({"path": rel, "expected": expected, "actual": actual, "ok": actual == expected})
    sys.path.insert(0, str(ROOT))
    from quantlab.artifacts import code_fingerprint, git_info, environment_info
    fp = code_fingerprint()
    raw_manifest = ROOT / "data" / "raw" / "synthetic" / "sim42" / "_manifest.json"
    proc_manifest = ROOT / "data" / "processed" / "synthetic" / "sim42" / "manifest.json"
    extra = {
        "raw_sim42_manifest": {"expected": lock.get("raw_sim42_manifest_sha256"), "actual": sha256_file(raw_manifest) if raw_manifest.exists() else None},
        "processed_sim42_manifest": {"expected": lock.get("processed_sim42_manifest_sha256"), "actual": sha256_file(proc_manifest) if proc_manifest.exists() else None},
    }
    for k, v in extra.items():
        v["ok"] = v["expected"] == v["actual"]
    pilot_dir = ROOT / lock["pilot_evidence"]["dir"]
    pilot = {}
    for name, key in [("pilot_seed_results.csv", "seed_results_sha256"), ("pilot_summary_by_strength.csv", "summary_sha256")]:
        p = pilot_dir / name
        actual = sha256_file(p) if p.exists() else None
        pilot[name] = {"expected": lock["pilot_evidence"].get(key), "actual": actual, "ok": actual == lock["pilot_evidence"].get(key)}
    return {
        "lock_path": "reports/phase2_protocol_lock.json",
        "locked_utc": lock.get("locked_utc"),
        "protocol_version": lock.get("protocol_version"),
        "n_files": len(file_checks),
        "files_ok": all(c["ok"] for c in file_checks),
        "file_checks": file_checks,
        "code_fingerprint_expected": lock.get("code_fingerprint"),
        "code_fingerprint_actual": fp,
        "code_fingerprint_ok": fp == lock.get("code_fingerprint"),
        "sim42_manifests": extra,
        "pilot_evidence": pilot,
        "git": git_info(),
        "environment": environment_info(),
    }


def write_csv(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        path.write_text("", encoding="utf-8")
        return
    fields: list[str] = []
    for row in rows:
        for key in row:
            if key not in fields:
                fields.append(key)
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--snapshot-dir", default=None)
    ap.add_argument("--skip-historical-hashes", action="store_true")
    args = ap.parse_args()
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    lock_report = verify_protocol_lock()
    (EVIDENCE / "protocol_lock_verification.json").write_text(json.dumps(lock_report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    files = collect_source_files()
    rows = []
    for rel in files:
        p = ROOT / rel
        rows.append({"path": rel.as_posix(), "bytes": p.stat().st_size, "sha256": sha256_file(p)})
    write_csv(EVIDENCE / "source_manifest.csv", rows)
    # Pending-commit manifest: tracked changes + untracked source files.
    status = run(["git", "status", "--porcelain", "--untracked-files=all"])
    tracked = set(run(["git", "ls-files"])["stdout"].splitlines())
    pending = []
    for line in status["stdout"].splitlines():
        if not line.strip():
            continue
        code = line[:2]
        rel = line[3:].strip().strip('"')
        if " -> " in rel:
            rel = rel.split(" -> ", 1)[1]
        p = ROOT / rel
        if not p.exists():
            pending.append({"path": rel, "git_status": code, "tracked": rel in tracked, "bytes": None, "sha256": None, "note": "deleted/missing"})
            continue
        pending.append({
            "path": rel,
            "git_status": code,
            "tracked": rel in tracked,
            "bytes": p.stat().st_size,
            "sha256": sha256_file(p),
            "include_in_commit": rel.split("/")[0] in {"quantlab", "scripts", "configs", "tests", "docs", "reports", "dashboard", "notebooks"} or rel in INCLUDE_FILES,
        })
    write_csv(EVIDENCE / "pending_commit_manifest.csv", pending)
    # Optional source snapshot outside repo.
    snapshot_info = None
    if args.snapshot_dir:
        snap = Path(args.snapshot_dir)
        if snap.exists() and any(snap.iterdir()):
            raise SystemExit(f"snapshot dir must be new/empty: {snap}")
        for rel in files:
            dst = snap / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / rel, dst)
        mismatch = [r["path"] for r in rows if sha256_file(snap / r["path"]) != r["sha256"]]
        snapshot_info = {"path": str(snap), "n_files": len(files), "mismatch": mismatch, "verified": not mismatch}
        (snap / "SNAPSHOT_INFO.json").write_text(json.dumps({"captured_utc": stamp, "git_commit": lock_report["git"]["commit"], "git_dirty": lock_report["git"]["dirty"], "source_files": len(files), "note": "Working-tree source snapshot, NOT a git clean clone. Includes untracked S1.5/Phase2 source and reports. Excludes .git, .venv, data/, runs/, freezes/."}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    # Historical artifacts outside Git: hashes of every file.
    hist_rows = []
    if not args.skip_historical_hashes:
        for d in EXTERNAL_DIRS:
            base = ROOT / d
            if not base.exists():
                continue
            for p in sorted(base.rglob("*")):
                if p.is_file():
                    hist_rows.append({"path": p.relative_to(ROOT).as_posix(), "bytes": p.stat().st_size, "sha256": sha256_file(p)})
        write_csv(EVIDENCE / "historical_artifacts_manifest.csv", hist_rows)
    # Raw result census.
    census = {}
    for name in ["phase2_calibration", "phase2_minvar", "phase2_pilot_low", "phase2_pilot", "phase2_baseline_check"]:
        rd = ROOT / "runs" / name / "raw"
        if rd.exists():
            names = sorted(p.name for p in rd.glob("*.json"))
            census[name] = {"raw_files": len(names), "first": names[:3], "last": names[-3:]}
    summary = {
        "captured_utc": stamp,
        "project_root": str(ROOT),
        "snapshot": snapshot_info,
        "source_files": len(files),
        "source_files_bytes": sum(r["bytes"] for r in rows),
        "historical_files": len(hist_rows),
        "historical_bytes": sum(r["bytes"] for r in hist_rows),
        "protocol_lock": {k: lock_report[k] for k in ["n_files", "files_ok", "code_fingerprint_expected", "code_fingerprint_actual", "code_fingerprint_ok", "sim42_manifests", "pilot_evidence"]},
        "git": lock_report["git"],
        "raw_census": census,
        "pending_commit_rows": len([r for r in pending if r.get("include_in_commit")]),
    }
    (EVIDENCE / "baseline_capture_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
