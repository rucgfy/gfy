#!/usr/bin/env python
"""Clean-environment reproduction and verification of the QuantLab synthetic baseline.

Scope: P0.1 of the synthetic research task book.  Synthetic data only; no real-data
access, no broker, no live trading.

The script builds / validates a clean directory outside the repository from the
preserved source snapshot (NOT a git clone), creates a fresh venv, installs the
locked requirements, generates the synthetic fixtures, runs smoke / demo and the
dev -> freeze -> final chain, runs the full pytest suite into JUnit, and reconciles
the clean runs against the preserved baseline runs in the main repository.

It only writes:
  * the clean directory (default: sibling of the repository)
  * reports/synthetic_v2/baseline/* in the main repository (new files)

It never edits business source, existing runs, freezes, protocol locks or reports.
Run it with the main repository's venv python, e.g.:

    .venv/Scripts/python.exe scripts/clean_env_verify_baseline.py all

Subcommands (each can be re-run independently; generated evidence is deterministic
in content except timestamps/paths):
    snapshot  capture current working tree into a source snapshot + manifest
    prepare   validate snapshot copy, create venv, pip install -r requirements.lock
    fixtures  generate sim42, sim300, events01 and restore sim42 DuckDB views
    runs      smoke, demo, verify, dev, verify, freeze, freeze-check, final, verify
    tests     full pytest + JUnit XML + skip-reason extraction
    compare   reconcile clean runs against baseline runs and manifests
    manifest  build clean_env_manifest.json
    all       prepare -> fixtures -> runs -> tests -> compare -> manifest

A second run in the SAME clean directory will refuse to overwrite existing run ids
or the freeze record (by design; historical evidence is never overwritten).  Use a
new --clean-dir for a fresh reproduction.

v2.1 rework note (2026-12-29): the v2 protocol lock binds the v2 code fingerprint
(6db2be67...) and the original v2 raw results only.  After the v2.1 business-code
changes the snapshot's code fingerprint and locked-file hashes no longer match that
historical lock; pass --allow-v2-lock-drift to `snapshot` so the mismatch is recorded
as expected historical drift instead of failing the capture.  The v1/v2 lock files
are never rewritten.  Do not run the `protocol` subcommand (which validates the old
v2 lock) against v2.1 code.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _find_workspace_root() -> Path:
    """Locate the directory holding QuantLab_snapshots.

    F:/量化/QuantLab is a junction to G:/量化/QuantLab, so resolving __file__
    yields G:/量化/QuantLab while QuantLab_snapshots and the clean directory live
    under F:/量化.  Pick the first candidate that contains the snapshot folder.
    """

    candidates = [PROJECT_ROOT.parent, Path("F:/量化"), Path("G:/量化")]
    for cand in candidates:
        try:
            if (cand / "QuantLab_snapshots").exists():
                return cand
        except OSError:
            continue
    return PROJECT_ROOT.parent


WORKSPACE_ROOT = _find_workspace_root()
DEFAULT_CLEAN_DIR = WORKSPACE_ROOT / "_clean_verify_quantlab_synthetic_v2_baseline_20261228"
DEFAULT_SNAPSHOT_DIR = WORKSPACE_ROOT / "QuantLab_snapshots" / "quantlab_src_baseline_20261228_final"
DEFAULT_EVIDENCE_DIR = PROJECT_ROOT / "reports" / "synthetic_v2" / "baseline"

FREEZE_ID = "baseline-20261228"
RUN_IDS = {
    "smoke": "clean-demo-smoke",
    "demo": "clean-demo-01",
    "dev": "clean-dev-01",
    "final": "clean-final-01",
}
SIGNAL_DATE = "2024-01-31"  # same single-signal smoke date as runs/demo-smoke
SNAPSHOT_SEED = 42
TOL = 1e-9
METADATA_BASENAMES = {"_manifest.json", "manifest.json", "quality.json"}
RUNTIME_TOP_DIRS = {".venv", "data", "runs", "freezes", "__pycache__", ".pytest_cache"}

# v2-final snapshot inclusion rules (source + the report artifacts tests actually read).
SNAPSHOT_TOP_FILES = [".gitattributes", ".gitignore", "README.md", "STATUS.md", "requirements.in", "requirements.lock"]
SNAPSHOT_FULL_DIRS = ["configs", "dashboard", "docs", "notebooks", "quantlab", "scripts", "tests"]
SNAPSHOT_SELECTED_REPORTS = [
    "reports/README.md",
    "reports/phase2_protocol_lock.json",
    "reports/synthetic_v2_protocol_lock.json",
    "reports/synthetic_v2/section4_supplementary.md",
    "reports/synthetic_v2/tables/p1_2_hand_example.csv",
    "reports/synthetic_v2/tables/p1_2_scope_diagnostic.csv",
    "reports/synthetic_v2/tables/p1_2_scope_symbol_example.csv",
    "reports/synthetic_v2/tables/p1_2_scope_diagnostic.json",
]
SNAPSHOT_EXCLUDE_PARTS = {"__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".ipynb_checkpoints"}
SNAPSHOT_EXCLUDE_SUFFIX = {".pyc", ".pyo"}


class StepError(RuntimeError):
    pass


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def read_json(path: Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")


def rel_posix(path: Path, base: Path) -> str:
    try:
        return path.resolve().relative_to(base.resolve()).as_posix()
    except Exception:
        return path.as_posix()


def _child_env() -> dict[str, str]:
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env["PIP_DISABLE_PIP_VERSION_CHECK"] = "1"
    env["MPLBACKEND"] = "Agg"
    return env


def _log_text(cmd: list[str], cwd: Path, started: str, duration: float, code: int, stdout: str, stderr: str) -> str:
    text = "\\n".join([
        "$ " + subprocess.list2cmdline([str(c) for c in cmd]),
        "# cwd: " + str(cwd),
        "# started_utc: " + started,
        "# duration_sec: " + f"{duration:.3f}",
        "# exit_code: " + str(code),
        "--- stdout ---",
        stdout.rstrip("\\n"),
        "--- stderr ---",
        stderr.rstrip("\\n"),
        "",
    ])
    return text


def run_cmd(cmd: list[str], cwd: Path, log_path: Path, timeout: int = 2400) -> dict[str, Any]:
    started = utc_now()
    t0 = time.perf_counter()
    try:
        proc = subprocess.run(
            [str(c) for c in cmd],
            cwd=str(cwd),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            env=_child_env(),
        )
        code, out, err = proc.returncode, proc.stdout or "", proc.stderr or ""
    except subprocess.TimeoutExpired as exc:
        code = -9
        out = exc.stdout.decode("utf-8", "replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        err = "TIMEOUT after " + str(timeout) + "s: " + (exc.stderr.decode("utf-8", "replace") if isinstance(exc.stderr, bytes) else (exc.stderr or ""))
    duration = time.perf_counter() - t0
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log_path.write_text(_log_text(cmd, cwd, started, duration, code, out, err), encoding="utf-8")
    return {
        "command": subprocess.list2cmdline([str(c) for c in cmd]),
        "cwd": str(cwd),
        "exit_code": int(code),
        "started_utc": started,
        "duration_sec": round(duration, 3),
        "log": log_path.as_posix(),
    }


def capture_cmd(cmd: list[str], cwd: Path, timeout: int = 600) -> tuple[int, str, str]:
    proc = subprocess.run(
        [str(c) for c in cmd],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        env=_child_env(),
    )
    return proc.returncode, proc.stdout or "", proc.stderr or ""


def parse_json_output(text: str) -> Any:
    try:
        return json.loads(text)
    except Exception:
        pass
    start = text.find("{")
    end = text.rfind("}")
    if start >= 0 and end > start:
        return json.loads(text[start:end + 1])
    raise ValueError("no JSON object found in command output")


def clean_python(clean_dir: Path) -> Path:
    return clean_dir / ".venv" / "Scripts" / "python.exe"


def paths_for(args: argparse.Namespace) -> tuple[Path, Path, Path, Path]:
    clean_dir = Path(args.clean_dir).resolve()
    snapshot_dir = Path(args.snapshot_dir).resolve()
    evidence_dir = Path(args.evidence_dir).resolve()
    log_dir = evidence_dir / "command_logs"
    return clean_dir, snapshot_dir, evidence_dir, log_dir


def add_common(p: argparse.ArgumentParser) -> None:
    p.add_argument("--clean-dir", default=str(DEFAULT_CLEAN_DIR), help="clean reproduction directory")
    p.add_argument("--snapshot-dir", default=str(DEFAULT_SNAPSHOT_DIR), help="preserved source snapshot")
    p.add_argument("--evidence-dir", default=str(DEFAULT_EVIDENCE_DIR), help="main-repo evidence directory")
    p.add_argument("--freeze-id", default=FREEZE_ID, help="freeze id to create/validate (default: baseline-20261228); use a NEW id after business-code changes")
    p.add_argument("--report-path", default="", help="report markdown to register in the manifest; default: sibling baseline_clean_env_report.md")
    p.add_argument("--baseline-junit", default=str(PROJECT_ROOT / "reports" / "tables" / "s1_5_tests.xml"), help="archived JUnit for count comparison; pass empty string to disable")


# ---------------------------------------------------------------------------
# Snapshot / environment
# ---------------------------------------------------------------------------


def verify_snapshot_tree(clean_dir: Path, snapshot_dir: Path, source_manifest: Path) -> dict[str, Any]:
    rows = list(csv.DictReader(source_manifest.read_text(encoding="utf-8").splitlines()))
    expected_paths = {r["path"]: r for r in rows}
    mismatches: list[dict[str, Any]] = []
    for rel, row in expected_paths.items():
        for label, base in (("snapshot", snapshot_dir), ("clean", clean_dir)):
            p = base / rel
            if not p.is_file():
                mismatches.append({"tree": label, "path": rel, "problem": "missing"})
            elif sha256_file(p) != row["sha256"] or p.stat().st_size != int(row["bytes"]):
                mismatches.append({"tree": label, "path": rel, "problem": "hash_or_size_mismatch"})
    extras: list[str] = []
    for p in clean_dir.rglob("*"):
        if not p.is_file():
            continue
        rel = p.relative_to(clean_dir)
        if rel.parts[0] in RUNTIME_TOP_DIRS or "__pycache__" in rel.parts:
            continue
        if rel.as_posix() in expected_paths:
            continue
        extras.append(rel.as_posix())
    extras.sort()
    info_path = clean_dir / "SNAPSHOT_INFO.json"
    snapshot_info = read_json(info_path) if info_path.exists() else None
    top_level = sorted(p.name for p in clean_dir.iterdir())
    return {
        "source_manifest": source_manifest.as_posix(),
        "n_manifest_files": len(rows),
        "n_manifest_bytes": sum(int(r["bytes"]) for r in rows),
        "snapshot_dir": snapshot_dir.as_posix(),
        "clean_dir": clean_dir.as_posix(),
        "mismatches": mismatches,
        "all_match": len(mismatches) == 0,
        "extras_in_clean_not_in_manifest": extras,
        "known_extras": ["SNAPSHOT_INFO.json"],
        "has_git_dir": (clean_dir / ".git").exists(),
        "is_git_clone": False,
        "snapshot_info": snapshot_info,
        "clean_top_level": top_level,
        "note": "Source snapshot of git commit " + str((snapshot_info or {}).get("git_commit", "unknown")) + " (git_dirty=" + str((snapshot_info or {}).get("git_dirty", "unknown")) + "), not a git clone; no .git is present, so run manifests record git.commit=unavailable.",
    }


def _snapshot_file_list(project_root: Path) -> list[str]:
    rels: dict[str, Path] = {}
    for name in SNAPSHOT_TOP_FILES:
        p = project_root / name
        if p.is_file():
            rels[name] = p
    for d in SNAPSHOT_FULL_DIRS:
        base = project_root / d
        if not base.is_dir():
            continue
        for p in sorted(base.rglob("*")):
            if not p.is_file():
                continue
            rel = p.relative_to(project_root)
            if any(part in SNAPSHOT_EXCLUDE_PARTS for part in rel.parts):
                continue
            if p.suffix.lower() in SNAPSHOT_EXCLUDE_SUFFIX:
                continue
            rels[rel.as_posix()] = p
    for rel in SNAPSHOT_SELECTED_REPORTS:
        p = project_root / rel
        if p.is_file():
            rels[rel] = p
    return sorted(rels)


def cmd_snapshot(args: argparse.Namespace) -> int:
    """Create a source snapshot of the current working tree and its manifest.

    This is NOT a git clone: it captures the current working tree (including
    untracked v2 source) into snapshot_dir and writes source_manifest.csv into
    the evidence directory so that cmd_prepare can verify the clean copy.
    """

    clean_dir, snapshot_dir, evidence_dir, log_dir = paths_for(args)
    allow_drift = bool(getattr(args, "allow_v2_lock_drift", False))
    evidence_dir.mkdir(parents=True, exist_ok=True)
    log_dir.mkdir(parents=True, exist_ok=True)
    if snapshot_dir.exists() and any(snapshot_dir.iterdir()):
        raise StepError("snapshot directory already exists and is non-empty (refusing to overwrite): " + str(snapshot_dir))
    if snapshot_dir.exists():
        snapshot_dir.rmdir()
    rels = _snapshot_file_list(PROJECT_ROOT)
    if not rels:
        raise StepError("no source files found under " + str(PROJECT_ROOT))
    snapshot_dir.mkdir(parents=True, exist_ok=False)
    for rel in rels:
        src = PROJECT_ROOT / rel
        dst = snapshot_dir / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)

    c_code, c_out, _c_err = capture_cmd(["git", "rev-parse", "HEAD"], PROJECT_ROOT)
    s_code, s_out, _s_err = capture_cmd(["git", "status", "--porcelain"], PROJECT_ROOT)
    commit = c_out.strip() if c_code == 0 and c_out.strip() else "unavailable"
    dirty_files = [ln for ln in s_out.splitlines() if ln.strip()] if s_code == 0 else []

    _fpc, fp_out, fp_err = capture_cmd([sys.executable, "-c", "from quantlab.artifacts import code_fingerprint; print(code_fingerprint())"], PROJECT_ROOT)
    code_fp = (fp_out + fp_err).strip()
    lock_path = PROJECT_ROOT / "reports" / "synthetic_v2_protocol_lock.json"
    protocol_checks: dict[str, Any] = {"lock_present": lock_path.exists(), "v2_lock_historical_only": allow_drift}
    info = {
        "captured_utc": utc_now(),
        "git_commit": commit,
        "git_dirty": bool(dirty_files),
        "git_dirty_files": dirty_files,
        "source_files": len(rels) + 1,
        "note": "Working-tree source snapshot for the QuantLab synthetic v2 final code, NOT a git clean clone. Includes v2 quantlab modules, tests, scripts, configs, docs and selected report artifacts (locks + report files required by tests). Excludes .git, .venv, data/, runs/, freezes/, caches and other generated reports.",
        "included_dirs": SNAPSHOT_FULL_DIRS,
        "included_top_files": SNAPSHOT_TOP_FILES,
        "included_reports": SNAPSHOT_SELECTED_REPORTS,
        "excluded": [".git", ".venv", "data/", "runs/", "freezes/", "__pycache__", ".pytest_cache", "other reports except included_reports"],
    }
    if lock_path.exists():
        try:
            lock = read_json(lock_path)
            proto_p = snapshot_dir / str(lock.get("protocol_path", "configs/synthetic_v2.json"))
            cfg_p = snapshot_dir / str(lock.get("config_path", "configs/demo.toml"))
            files = lock.get("file_sha256", {}) or {}
            missing = sorted(rel for rel in files if not (snapshot_dir / rel).exists())
            mismatch = sorted(rel for rel, exp in files.items() if (snapshot_dir / rel).exists() and sha256_file(snapshot_dir / rel) != exp)
            protocol_checks.update({
                "lock_file_sha256": sha256_file(snapshot_dir / "reports" / "synthetic_v2_protocol_lock.json"),
                "lock_code_fingerprint": lock.get("code_fingerprint"),
                "current_code_fingerprint": code_fp,
                "lock_protocol_sha256": lock.get("protocol_sha256"),
                "snapshot_protocol_sha256": sha256_file(proto_p) if proto_p.exists() else None,
                "lock_config_sha256": lock.get("config_sha256"),
                "snapshot_config_sha256": sha256_file(cfg_p) if cfg_p.exists() else None,
                "n_file_sha256": len(files),
                "missing_lock_files": missing,
                "mismatched_lock_files": mismatch,
                "all_lock_hashes_match_snapshot": not missing and not mismatch,
                "code_fingerprint_matches_lock": code_fp == lock.get("code_fingerprint"),
                "protocol_sha_matches_lock": bool(proto_p.exists() and sha256_file(proto_p) == lock.get("protocol_sha256")),
            })
        except Exception as exc:
            protocol_checks["error"] = type(exc).__name__ + ": " + str(exc)
    protocol_ok = bool(protocol_checks.get("all_lock_hashes_match_snapshot") and protocol_checks.get("code_fingerprint_matches_lock") and protocol_checks.get("protocol_sha_matches_lock"))
    protocol_checks["protocol_ok"] = protocol_ok
    if allow_drift:
        protocol_checks["drift_note"] = "v2.1 rework: the old v2 protocol lock binds the v2 code fingerprint/results only; a mismatch is recorded as expected historical drift and does not fail the capture."
    info["protocol_lock"] = protocol_checks
    info["release_context"] = {
        "code_fingerprint": code_fp,
        "v2_lock_code_fingerprint": protocol_checks.get("lock_code_fingerprint"),
        "v2_lock_matches_snapshot": protocol_checks.get("code_fingerprint_matches_lock"),
        "v2_lock_historical_only": allow_drift,
        "protocol_ok": protocol_ok,
    }
    write_json(snapshot_dir / "SNAPSHOT_INFO.json", info)

    rows = []
    for p in sorted(snapshot_dir.rglob("*")):
        if p.is_file():
            rel = p.relative_to(snapshot_dir).as_posix()
            rows.append({"path": rel, "bytes": p.stat().st_size, "sha256": sha256_file(p)})
    with (evidence_dir / "source_manifest.csv").open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["path", "bytes", "sha256"])
        w.writeheader()
        w.writerows(rows)
    counts: dict[str, int] = {}
    sizes: dict[str, int] = {}
    for r in rows:
        top = r["path"].split("/")[0] if "/" in r["path"] else "<top-level>"
        counts[top] = counts.get(top, 0) + 1
        sizes[top] = sizes.get(top, 0) + r["bytes"]
    manifest = {
        "phase": "snapshot",
        "generated_utc": utc_now(),
        "project_root": PROJECT_ROOT.as_posix(),
        "snapshot_dir": snapshot_dir.as_posix(),
        "is_git_clone": False,
        "git": {"commit": commit, "dirty": bool(dirty_files), "dirty_files": dirty_files},
        "code_fingerprint": code_fp,
        "n_files": len(rows),
        "total_bytes": sum(r["bytes"] for r in rows),
        "counts_by_top": counts,
        "sizes_by_top": sizes,
        "included_dirs": SNAPSHOT_FULL_DIRS,
        "included_top_files": SNAPSHOT_TOP_FILES,
        "included_reports": SNAPSHOT_SELECTED_REPORTS,
        "snapshot_info": info,
        "protocol_lock_at_capture": protocol_checks,
        "release_context": info["release_context"],
        "source_manifest_csv": (evidence_dir / "source_manifest.csv").as_posix(),
    }
    write_json(evidence_dir / "snapshot_manifest.json", manifest)
    ok = protocol_ok or allow_drift
    print(json.dumps({"snapshot_dir": snapshot_dir.as_posix(), "n_files": len(rows), "total_bytes": manifest["total_bytes"], "counts_by_top": counts, "code_fingerprint": code_fp, "git_commit": commit, "git_dirty": bool(dirty_files), "protocol_at_capture_ok": protocol_ok, "allow_v2_lock_drift": allow_drift, "snapshot_ok": ok, "n_lock_files": protocol_checks.get("n_file_sha256")}, ensure_ascii=False))
    return 0 if ok else 1


def parse_lock(lock_path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in lock_path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip().lstrip("\ufeff")
        if not line or line.startswith("#"):
            continue
        if "==" not in line:
            raise ValueError("unsupported lock line: " + line)
        name, version = line.split("==", 1)
        out[name] = version
    return out


def norm_pkg(name: str) -> str:
    return name.strip().lstrip("\ufeff").lower().replace("_", "-")


def parse_freeze_output(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if "==" in line:
            name, version = line.split("==", 1)
            out[norm_pkg(name)] = version.strip()
    return out


def cmd_prepare(args: argparse.Namespace) -> int:
    clean_dir, snapshot_dir, evidence_dir, log_dir = paths_for(args)
    log_dir.mkdir(parents=True, exist_ok=True)
    if not snapshot_dir.is_dir():
        raise StepError("snapshot directory missing: " + str(snapshot_dir))
    if not clean_dir.exists() or not any(clean_dir.iterdir()):
        if clean_dir.exists():
            clean_dir.rmdir()
        shutil.copytree(snapshot_dir, clean_dir)
    snapshot_check = verify_snapshot_tree(clean_dir, snapshot_dir, evidence_dir / "source_manifest.csv")
    write_json(evidence_dir / "clean_env_snapshot_check.json", snapshot_check)
    if not snapshot_check["all_match"]:
        raise StepError("snapshot copy does not match source_manifest.csv; see clean_env_snapshot_check.json")

    steps: list[dict[str, Any]] = []
    clean_py = clean_python(clean_dir)
    base_py = Path(sys.base_prefix) / "python.exe"
    if not base_py.exists():
        base_py = Path(sys.executable)
    if not clean_py.exists():
        rec = run_cmd([str(base_py), "-m", "venv", str(clean_dir / ".venv")], clean_dir, log_dir / "venv_create.log", timeout=300)
        steps.append(rec)
        if rec["exit_code"] != 0:
            raise StepError("venv creation failed; see " + rec["log"])
    if not clean_py.exists():
        raise StepError("clean venv python missing: " + str(clean_py))

    rec = run_cmd([str(clean_py), "-m", "pip", "install", "-r", "requirements.lock"], clean_dir, log_dir / "pip_install.log", timeout=1800)
    steps.append(rec)
    pip_install_ok = rec["exit_code"] == 0

    code, out, err = capture_cmd([str(clean_py), "-m", "pip", "freeze", "--all"], clean_dir)
    (log_dir / "pip_freeze.txt").write_text(out, encoding="utf-8")
    freeze_list = out.splitlines()
    code_chk, out_chk, err_chk = capture_cmd([str(clean_py), "-m", "pip", "check"], clean_dir)
    (log_dir / "pip_check.txt").write_text((out_chk + err_chk).rstrip() + "\n", encoding="utf-8")
    pip_check_ok = code_chk == 0 and "No broken requirements found" in (out_chk + err_chk)

    lock = parse_lock(clean_dir / "requirements.lock")
    installed = parse_freeze_output(out)
    lock_norm = {norm_pkg(k): (k, v) for k, v in lock.items()}
    missing = sorted(k for k in lock_norm if k not in installed)
    mismatch = sorted((lock_norm[k][0], lock_norm[k][1], installed[k]) for k in lock_norm if k in installed and installed[k] != lock_norm[k][1])
    extras = sorted(k for k in installed if k not in lock_norm)
    lock_check = {
        "lock_entries": len(lock),
        "installed_distributions": len(installed),
        "missing": missing,
        "mismatch": mismatch,
        "extra_distributions": extras,
        "all_lock_versions_installed": not missing and not mismatch,
    }
    write_json(log_dir / "lock_check.json", lock_check)

    code_py, out_py, err_py = capture_cmd([str(clean_py), "--version"], clean_dir)
    code_pip, out_pip, err_pip = capture_cmd([str(clean_py), "-m", "pip", "--version"], clean_dir)
    code_base, out_base, err_base = capture_cmd([str(base_py), "--version"], clean_dir)
    _code_fp, out_fp, err_fp = capture_cmd([str(clean_py), "-c", "from quantlab.artifacts import code_fingerprint; print(code_fingerprint())"], clean_dir)
    clean_code_fingerprint = (out_fp + err_fp).strip()

    rec_doctor = run_cmd([str(clean_py), "-m", "quantlab", "doctor"], clean_dir, log_dir / "doctor.log", timeout=300)
    steps.append(rec_doctor)
    doctor = parse_json_output(rec_doctor["log"] and (log_dir / "doctor.log").read_text(encoding="utf-8").split("--- stdout ---", 1)[-1].split("--- stderr ---", 1)[0]) if rec_doctor["exit_code"] == 0 else None
    doctor_ok = bool(doctor and doctor.get("all_required_dependencies_importable"))

    env_record = {
        "clean_dir": clean_dir.as_posix(),
        "venv_python": clean_py.as_posix(),
        "venv_python_version": (out_py + err_py).strip(),
        "base_python": base_py.as_posix(),
        "base_python_version": (out_base + err_base).strip(),
        "pip_version": (out_pip + err_pip).strip(),
        "platform": platform.platform(),
        "machine": platform.machine(),
        "python_implementation": platform.python_implementation(),
        "os": platform.system() + " " + platform.release(),
        "venv_has_system_site_packages": False,
        "requirements_lock_sha256": sha256_file(clean_dir / "requirements.lock"),
        "requirements_in_sha256": sha256_file(clean_dir / "requirements.in"),
        "source_snapshot": snapshot_dir.as_posix(),
        "has_git_dir": (clean_dir / ".git").exists(),
        "code_fingerprint": clean_code_fingerprint,
    }
    prepare_record = {
        "phase": "prepare",
        "generated_utc": utc_now(),
        "snapshot_check": snapshot_check,
        "environment": env_record,
        "pip": {
            "install_ok": pip_install_ok,
            "install_log": rel_posix(log_dir / "pip_install.log", evidence_dir),
            "freeze_file": rel_posix(log_dir / "pip_freeze.txt", evidence_dir),
            "check_ok": pip_check_ok,
            "check_output": (out_chk + err_chk).strip(),
            "check_exit_code": code_chk,
            "freeze_packages": freeze_list,
        },
        "lock_check": lock_check,
        "doctor": {"ok": doctor_ok, "all_required_dependencies_importable": doctor.get("all_required_dependencies_importable") if doctor else None, "git": doctor.get("git") if doctor else None, "data_sources": doctor.get("data_sources") if doctor else None},
        "steps": steps,
    }
    write_json(evidence_dir / "clean_env_prepare.json", prepare_record)
    ok = pip_install_ok and pip_check_ok and lock_check["all_lock_versions_installed"] and rec_doctor["exit_code"] == 0 and doctor_ok
    print(json.dumps({"prepare_ok": ok, "pip_install_ok": pip_install_ok, "pip_check_ok": pip_check_ok, "lock_ok": lock_check["all_lock_versions_installed"], "doctor_ok": doctor_ok, "venv_python": env_record["venv_python_version"], "pip_version": env_record["pip_version"]}, ensure_ascii=False))
    return 0 if ok else 1


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


def _fixture_dir_compare(clean_base: Path, main_base: Path) -> dict[str, Any]:
    clean_files = {p.relative_to(clean_base).as_posix(): p for p in clean_base.rglob("*") if p.is_file()} if clean_base.exists() else {}
    main_files = {p.relative_to(main_base).as_posix(): p for p in main_base.rglob("*") if p.is_file()} if main_base.exists() else {}
    rows: list[dict[str, Any]] = []
    for rel in sorted(set(clean_files) | set(main_files)):
        name = Path(rel).name
        metadata = name in METADATA_BASENAMES
        entry: dict[str, Any] = {"file": rel, "kind": "metadata_json" if metadata else "data_or_doc", "in_clean": rel in clean_files, "in_main": rel in main_files}
        if rel in clean_files and rel in main_files:
            hc, hm = sha256_file(clean_files[rel]), sha256_file(main_files[rel])
            entry.update({"clean_sha256": hc, "main_sha256": hm, "sha256_equal": hc == hm, "bytes_clean": clean_files[rel].stat().st_size, "bytes_main": main_files[rel].stat().st_size})
            if metadata and hc != hm:
                try:
                    entry["json_key_differences"] = json_diff_paths(read_json(main_files[rel]), read_json(clean_files[rel]))
                except Exception as exc:
                    entry["json_key_differences"] = ["<parse_error: " + str(exc) + ">"]
        elif rel in clean_files:
            entry["clean_sha256"] = sha256_file(clean_files[rel])
        else:
            entry["main_sha256"] = sha256_file(main_files[rel])
        rows.append(entry)
    data_rows = [r for r in rows if r["kind"] == "data_or_doc" and r.get("in_clean") and r.get("in_main")]
    meta_rows = [r for r in rows if r["kind"] == "metadata_json" and r.get("in_clean") and r.get("in_main")]
    return {
        "clean_dir": clean_base.as_posix(),
        "main_dir": main_base.as_posix(),
        "n_files_clean": len(clean_files),
        "n_files_main": len(main_files),
        "files": rows,
        "data_files_compared": len(data_rows),
        "data_files_identical": sum(1 for r in data_rows if r["sha256_equal"]),
        "data_files_all_identical": all(r["sha256_equal"] for r in data_rows) and len(data_rows) > 0,
        "metadata_files_compared": len(meta_rows),
        "metadata_files_identical": sum(1 for r in meta_rows if r["sha256_equal"]),
        "missing_in_clean": sorted(set(main_files) - set(clean_files)),
        "missing_in_main": sorted(set(clean_files) - set(main_files)),
    }


def json_diff_paths(a: Any, b: Any, prefix: str = "", depth: int = 0, max_depth: int = 3) -> list[str]:
    out: list[str] = []
    if type(a) is not type(b):
        return [prefix or "<root>"]
    if isinstance(a, dict):
        for k in sorted(set(a) | set(b)):
            p = (prefix + "." + str(k)) if prefix else str(k)
            if k not in a or k not in b:
                out.append(p)
            elif depth < max_depth:
                out.extend(json_diff_paths(a[k], b[k], p, depth + 1, max_depth))
            elif a[k] != b[k]:
                out.append(p)
    elif isinstance(a, list):
        if a != b:
            out.append(prefix or "<root>")
    else:
        if a != b:
            out.append(prefix or "<root>")
    return out


def cmd_fixtures(args: argparse.Namespace) -> int:
    clean_dir, _snapshot_dir, evidence_dir, log_dir = paths_for(args)
    clean_py = clean_python(clean_dir)
    if not clean_py.exists():
        raise StepError("run prepare first (missing " + str(clean_py) + ")")
    steps: list[dict[str, Any]] = []
    commands = [
        ("sim42", [str(clean_py), "-m", "quantlab", "fixture", "--config", "configs/demo.toml", "--snapshot", "sim42"]),
        ("sim300", [str(clean_py), "-m", "quantlab.experiments.topk_quarterly", "fixture", "--config", "configs/demo.toml"]),
        ("events01", [str(clean_py), "-m", "quantlab.data.event_fixture"]),
        ("restore_sim42_views", [str(clean_py), "scripts/restore_sim42_views.py"]),
    ]
    for label, cmd in commands:
        rec = run_cmd(cmd, clean_dir, log_dir / ("fixture_" + label + ".log"), timeout=1800)
        rec["label"] = label
        steps.append(rec)
        if rec["exit_code"] != 0:
            write_json(evidence_dir / "clean_env_fixtures.json", {"phase": "fixtures", "generated_utc": utc_now(), "steps": steps, "error": label + " failed"})
            raise StepError("fixture step failed: " + label + "; see " + rec["log"])

    comparisons: dict[str, Any] = {}
    for snap in ("sim42", "sim300", "events01"):
        comparisons[snap] = {
            "raw": _fixture_dir_compare(clean_dir / "data" / "raw" / "synthetic" / snap, PROJECT_ROOT / "data" / "raw" / "synthetic" / snap),
            "processed": _fixture_dir_compare(clean_dir / "data" / "processed" / "synthetic" / snap, PROJECT_ROOT / "data" / "processed" / "synthetic" / snap),
        }
    manifest_hashes: dict[str, Any] = {}
    for snap in ("sim42", "sim300", "events01"):
        raw_manifest = clean_dir / "data" / "raw" / "synthetic" / snap / "_manifest.json"
        proc_manifest = clean_dir / "data" / "processed" / "synthetic" / snap / "manifest.json"
        manifest_hashes[snap] = {
            "raw_manifest_sha256": sha256_file(raw_manifest) if raw_manifest.exists() else None,
            "processed_manifest_sha256": sha256_file(proc_manifest) if proc_manifest.exists() else None,
            "raw_manifest_sha256_main": sha256_file(PROJECT_ROOT / "data" / "raw" / "synthetic" / snap / "_manifest.json") if (PROJECT_ROOT / "data" / "raw" / "synthetic" / snap / "_manifest.json").exists() else None,
            "processed_manifest_sha256_main": sha256_file(PROJECT_ROOT / "data" / "processed" / "synthetic" / snap / "manifest.json") if (PROJECT_ROOT / "data" / "processed" / "synthetic" / snap / "manifest.json").exists() else None,
        }
    original_expected = {
        "note": "Values from reports/synthetic_v2/baseline/baseline_capture_summary.json and the v1 protocol lock; they bind the ORIGINAL artifacts only. Regenerated metadata manifests embed timestamps/absolute paths, so their byte hashes are expected to differ; data tables remain byte-identical.",
        "sim42_raw_manifest_expected": "98f4b5eee5d74485b9a7159d9d254af63f50c00f94dbe0a37d0307a492ee7076",
        "sim42_processed_manifest_expected": "f88fe2463999f666e3906ac9802463e90fd976c6ebaf0bf20e49d1cdabf0d00d",
    }
    events_evidence = None
    ev_manifest = clean_dir / "runs" / "s1_5" / "events" / "run_manifest.json"
    if ev_manifest.exists():
        ev = read_json(ev_manifest)
        events_evidence = {k: ev.get(k) for k in ("synthetic", "snapshot", "ingested", "hand_checks", "all_account_reconciliations_pass", "snapshot_validation", "code_fingerprint")}
        scen = clean_dir / "runs" / "s1_5" / "events" / "scenario_summary.csv"
        if scen.exists():
            events_evidence["scenarios"] = list(csv.DictReader(scen.read_text(encoding="utf-8").splitlines()))
    fixture_record = {
        "phase": "fixtures",
        "generated_utc": utc_now(),
        "commands": [
            {"snapshot": "sim42", "command": "python -m quantlab fixture --config configs/demo.toml --snapshot sim42"},
            {"snapshot": "sim300", "command": "python -m quantlab.experiments.topk_quarterly fixture --config configs/demo.toml"},
            {"snapshot": "events01", "command": "python -m quantlab.data.event_fixture"},
            {"snapshot": "sim42 (restore views)", "command": "python scripts/restore_sim42_views.py"},
        ],
        "steps": steps,
        "comparisons": comparisons,
        "manifest_hashes": manifest_hashes,
        "original_expected_manifest_hashes": original_expected,
        "events01_evidence": events_evidence,
    }
    write_json(evidence_dir / "clean_env_fixtures.json", fixture_record)
    ok = all(c["raw"]["data_files_all_identical"] and c["processed"]["data_files_all_identical"] for c in comparisons.values())
    print(json.dumps({"fixtures_ok": ok, "data_files_identical": {s: {"raw": c["raw"]["data_files_identical"], "processed": c["processed"]["data_files_identical"]} for s, c in comparisons.items()}, "sim42_raw_manifest_sha256": manifest_hashes["sim42"]["raw_manifest_sha256"], "sim42_processed_manifest_sha256": manifest_hashes["sim42"]["processed_manifest_sha256"], "events_hand_checks": (events_evidence or {}).get("hand_checks")}, ensure_ascii=False))
    return 0 if ok else 1


# ---------------------------------------------------------------------------
# Runs: smoke -> demo -> dev -> freeze -> freeze-check -> final
# ---------------------------------------------------------------------------


def _verify_summary(evidence_dir: Path, run_dir: Path, run_id: str, stdout_json: Any) -> dict[str, Any]:
    ver = read_json(run_dir / "verification.json") if (run_dir / "verification.json").exists() else {}
    checks = ver.get("checks", []) or []
    return {
        "run_id": run_id,
        "passed": bool(ver.get("passed")),
        "n_checks": int(ver.get("n_checks", len(checks))),
        "n_failed": int(ver.get("n_failed", 0)),
        "failed_checks": [c.get("name") for c in checks if not c.get("passed")],
        "stage": ver.get("stage"),
        "run_level": ver.get("run_level"),
        "synthetic": ver.get("synthetic"),
        "checks": [{"name": c.get("name"), "passed": bool(c.get("passed"))} for c in checks],
        "stdout_passed": stdout_json.get("passed") if isinstance(stdout_json, dict) else None,
    }


def cmd_runs(args: argparse.Namespace) -> int:
    clean_dir, _snapshot_dir, evidence_dir, log_dir = paths_for(args)
    clean_py = clean_python(clean_dir)
    if not clean_py.exists():
        raise StepError("run prepare first")
    steps: list[dict[str, Any]] = []
    run_records: dict[str, Any] = {}

    def do_run(stage: str, rid: str, extra: list[str], log_label: str) -> None:
        run_dir = clean_dir / "runs" / rid
        if run_dir.exists():
            raise StepError("run directory already exists (refusing to overwrite): " + str(run_dir))
        cmd = [str(clean_py), "-m", "quantlab", "run", "--stage", stage, "--config", "configs/demo.toml", "--source", "synthetic", "--snapshot", "sim42", "--run-id", rid] + extra
        rec = run_cmd(cmd, clean_dir, log_dir / (log_label + ".log"), timeout=2400)
        rec["label"] = log_label
        steps.append(rec)
        if rec["exit_code"] != 0:
            write_json(evidence_dir / "clean_env_runs.json", {"phase": "runs", "generated_utc": utc_now(), "steps": steps, "run_records": run_records, "error": log_label + " failed"})
            raise StepError("run failed: " + log_label + "; see " + rec["log"])
        manifest = read_json(run_dir / "manifest.json")
        run_records[rid] = {
            "run_id": rid,
            "stage": stage,
            "run_dir": run_dir.as_posix(),
            "manifest_summary": {
                "stage": manifest.get("stage"),
                "source_kind": manifest.get("source_kind"),
                "snapshot": manifest.get("snapshot"),
                "config_sha256": manifest.get("config_sha256"),
                "code_fingerprint": (manifest.get("code_version") or {}).get("fingerprint"),
                "git": (manifest.get("code_version") or {}).get("git"),
                "n_signals": manifest.get("n_signals"),
                "n_eval_months": manifest.get("n_eval_months"),
                "freeze_id": manifest.get("freeze_id"),
                "freeze_record_digest": manifest.get("freeze_record_digest"),
                "history_snapshot": manifest.get("history_snapshot"),
                "snapshot_matches_history": manifest.get("snapshot_matches_history"),
                "run_level": manifest.get("run_level"),
                "synthetic": manifest.get("synthetic"),
                "input_snapshot_files": (manifest.get("input_snapshot") or {}).get("files"),
                "environment_executable": (manifest.get("environment") or {}).get("executable"),
            },
            "run_step": rec,
        }

    def do_verify(rid: str) -> None:
        run_dir = clean_dir / "runs" / rid
        cmd = [str(clean_py), "-m", "quantlab", "verify", "--run-id", rid]
        rec = run_cmd(cmd, clean_dir, log_dir / ("verify_" + rid + ".log"), timeout=900)
        rec["label"] = "verify_" + rid
        steps.append(rec)
        stdout_json = None
        if rec["exit_code"] == 0:
            try:
                stdout_json = parse_json_output((log_dir / ("verify_" + rid + ".log")).read_text(encoding="utf-8").split("--- stdout ---", 1)[-1].split("--- stderr ---", 1)[0])
            except Exception:
                stdout_json = None
        if stdout_json is not None:
            write_json(evidence_dir / ("verify_" + rid + ".json"), stdout_json)
        summary = _verify_summary(evidence_dir, run_dir, rid, stdout_json)
        run_records[rid]["verify_step"] = rec
        run_records[rid]["verification"] = summary
        if rec["exit_code"] != 0 or not summary["passed"]:
            write_json(evidence_dir / "clean_env_runs.json", {"phase": "runs", "generated_utc": utc_now(), "steps": steps, "run_records": run_records, "error": "verify failed: " + rid})
            raise StepError("verify failed: " + rid + "; see " + rec["log"])

    do_run("smoke", RUN_IDS["smoke"], ["--signal", SIGNAL_DATE], "smoke")
    do_verify(RUN_IDS["smoke"])
    do_run("demo", RUN_IDS["demo"], [], "demo")
    do_verify(RUN_IDS["demo"])
    do_run("dev", RUN_IDS["dev"], [], "dev")
    do_verify(RUN_IDS["dev"])

    freeze_path = clean_dir / "freezes" / (FREEZE_ID + ".json")
    if freeze_path.exists():
        steps.append({"label": "freeze", "skipped_existing": True, "path": freeze_path.as_posix()})
    else:
        rec = run_cmd([str(clean_py), "-m", "quantlab", "freeze", "--run-id", RUN_IDS["dev"], "--freeze-id", FREEZE_ID], clean_dir, log_dir / "freeze.log", timeout=900)
        rec["label"] = "freeze"
        steps.append(rec)
        if rec["exit_code"] != 0:
            write_json(evidence_dir / "clean_env_runs.json", {"phase": "runs", "generated_utc": utc_now(), "steps": steps, "run_records": run_records, "error": "freeze failed"})
            raise StepError("freeze failed; see " + rec["log"])
    freeze_record = read_json(freeze_path)
    freeze_summary = {
        "freeze_id": freeze_record.get("freeze_id"),
        "run_id": freeze_record.get("run_id"),
        "created_utc": freeze_record.get("created_utc"),
        "record_digest": freeze_record.get("record_digest"),
        "code_fingerprint": freeze_record.get("code_fingerprint"),
        "config_sha256": freeze_record.get("config_sha256"),
        "config_canonical_sha256": freeze_record.get("config_canonical_sha256"),
        "snapshot": freeze_record.get("snapshot"),
        "source_kind": freeze_record.get("source_kind"),
        "outputs_digest": freeze_record.get("outputs_digest"),
        "path": freeze_path.as_posix(),
    }
    run_records["freeze"] = freeze_summary

    rec = run_cmd([str(clean_py), "-m", "quantlab", "freeze-check", "--freeze-id", FREEZE_ID, "--config", "configs/demo.toml", "--source", "synthetic", "--snapshot", "sim42", "--history", "sim42", "--require-history"], clean_dir, log_dir / "freeze_check.log", timeout=900)
    rec["label"] = "freeze_check"
    steps.append(rec)
    fc_json = None
    if rec["exit_code"] == 0:
        try:
            fc_json = parse_json_output((log_dir / "freeze_check.log").read_text(encoding="utf-8").split("--- stdout ---", 1)[-1].split("--- stderr ---", 1)[0])
        except Exception:
            fc_json = None
    if fc_json is not None:
        write_json(evidence_dir / ("freeze_check_" + FREEZE_ID + ".json"), fc_json)
    fc_checks = (fc_json or {}).get("checks", []) if isinstance(fc_json, dict) else []
    fc_passed = bool(fc_json.get("passed")) if isinstance(fc_json, dict) and "passed" in fc_json else (len(fc_checks) > 0 and all(c.get("passed") for c in fc_checks))
    freeze_check_summary = {"exit_code": rec["exit_code"], "passed": bool(fc_passed), "n_checks": len(fc_checks), "n_failed": sum(1 for c in fc_checks if not c.get("passed")), "checks": [{"name": c.get("name"), "passed": bool(c.get("passed"))} for c in fc_checks], "log": rec["log"]}
    run_records["freeze_check"] = freeze_check_summary
    if rec["exit_code"] != 0 or not fc_passed:
        write_json(evidence_dir / "clean_env_runs.json", {"phase": "runs", "generated_utc": utc_now(), "steps": steps, "run_records": run_records, "error": "freeze-check failed"})
        raise StepError("freeze-check failed; see " + rec["log"])

    do_run("final", RUN_IDS["final"], ["--history", "sim42", "--freeze-id", FREEZE_ID], "final")
    do_verify(RUN_IDS["final"])

    if not (clean_dir / "runs" / "s1_5" / "freeze_checks" / "report.json").exists():
        rec = run_cmd([str(clean_py), "scripts/freeze_checks.py", "--dev-run", RUN_IDS["dev"], "--freeze-id", FREEZE_ID], clean_dir, log_dir / "freeze_checks.log", timeout=900)
        rec["label"] = "freeze_checks"
        steps.append(rec)
    else:
        steps.append({"label": "freeze_checks", "skipped_existing": True})
    fcs_report_path = clean_dir / "runs" / "s1_5" / "freeze_checks" / "report.json"
    fcs_report = read_json(fcs_report_path) if fcs_report_path.exists() else {}
    if fcs_report:
        shutil.copy2(fcs_report_path, evidence_dir / "clean_env_freeze_checks.json")
    run_records["freeze_checks_script"] = {
        "n_cases": fcs_report.get("n_cases"),
        "n_passed": fcs_report.get("n_passed"),
        "all_passed": fcs_report.get("all_passed"),
        "report": fcs_report_path.as_posix(),
        "cases": [{"case": c.get("case"), "expected": c.get("expected"), "observed": c.get("observed"), "passed": c.get("passed")} for c in fcs_report.get("cases", [])],
    }

    runs_record = {"phase": "runs", "generated_utc": utc_now(), "freeze_id": FREEZE_ID, "run_ids": RUN_IDS, "steps": steps, "run_records": run_records}
    write_json(evidence_dir / "clean_env_runs.json", runs_record)
    ok = bool(freeze_check_summary["passed"] and run_records.get("freeze_checks_script", {}).get("all_passed"))
    print(json.dumps({"runs_ok": ok, "verifications": {rid: {"passed": run_records[rid].get("verification", {}).get("passed"), "n_checks": run_records[rid].get("verification", {}).get("n_checks")} for rid in RUN_IDS.values()}, "freeze_record_digest": freeze_summary["record_digest"], "freeze_check": {"passed": freeze_check_summary["passed"], "n_checks": freeze_check_summary["n_checks"]}, "freeze_checks_script": {"n_passed": run_records["freeze_checks_script"].get("n_passed"), "n_cases": run_records["freeze_checks_script"].get("n_cases")}}, ensure_ascii=False))
    return 0 if ok else 1


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


def parse_junit(path: Path) -> dict[str, Any]:
    root = ET.parse(path).getroot()
    suites = list(root.iter("testsuite"))
    cases: list[dict[str, Any]] = []
    for tc in root.iter("testcase"):
        name = tc.attrib.get("name", "")
        classname = tc.attrib.get("classname", "")
        status = "passed"
        detail = ""
        for child in tc:
            tag = child.tag.lower()
            if tag == "failure":
                status = "failed"
                detail = (child.attrib.get("message", "") or "") + " " + (child.text or "")
            elif tag == "error":
                status = "error"
                detail = (child.attrib.get("message", "") or "") + " " + (child.text or "")
            elif tag == "skipped":
                status = "skipped"
                detail = child.attrib.get("message", "") or (child.text or "")
        cases.append({"id": classname + "::" + name, "classname": classname, "name": name, "status": status, "time": float(tc.attrib.get("time", 0.0) or 0.0), "detail": detail.strip()})
    totals = {"tests": len(cases), "passed": sum(1 for c in cases if c["status"] == "passed"), "failed": sum(1 for c in cases if c["status"] == "failed"), "errors": sum(1 for c in cases if c["status"] == "error"), "skipped": sum(1 for c in cases if c["status"] == "skipped"), "time_sec": round(sum(c["time"] for c in cases), 3)}
    for suite in suites:
        totals.setdefault("suite_attributes", {k: suite.attrib.get(k) for k in ("name", "tests", "failures", "errors", "skipped", "time", "timestamp")})
    return {"totals": totals, "cases": cases}


def cmd_tests(args: argparse.Namespace) -> int:
    clean_dir, _snapshot_dir, evidence_dir, log_dir = paths_for(args)
    clean_py = clean_python(clean_dir)
    if not clean_py.exists():
        raise StepError("run prepare first")
    if not (clean_dir / "runs" / RUN_IDS["demo"]).exists():
        raise StepError("run runs first (demo run missing)")
    junit_path = evidence_dir / "clean_env_junit.xml"
    rec = run_cmd([str(clean_py), "-m", "pytest", "-q", "-ra", "tests", "--junitxml=" + str(junit_path)], clean_dir, log_dir / "pytest.log", timeout=2400)
    parsed = parse_junit(junit_path) if junit_path.exists() else {"totals": {}, "cases": []}
    baseline_arg = str(getattr(args, "baseline_junit", "") or "").strip()
    if baseline_arg.lower() in ("", "none", "off", "null", "false"):
        baseline_arg = ""
    baseline_junit = Path(baseline_arg) if baseline_arg else None
    if baseline_junit is not None and not baseline_junit.is_absolute():
        baseline_junit = PROJECT_ROOT / baseline_junit
    baseline = parse_junit(baseline_junit) if (baseline_junit is not None and baseline_junit.exists()) else {"totals": {}, "cases": []}
    skip_rows = [{"testcase": c["id"], "classname": c["classname"], "name": c["name"], "reason": c["detail"]} for c in parsed["cases"] if c["status"] == "skipped"]
    if skip_rows:
        with (evidence_dir / "clean_env_skip_reasons.csv").open("w", encoding="utf-8", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=["testcase", "classname", "name", "reason"])
            w.writeheader()
            w.writerows(skip_rows)
    else:
        (evidence_dir / "clean_env_skip_reasons.csv").write_text("testcase,classname,name,reason\n", encoding="utf-8")
    clean_ids = {c["id"] for c in parsed["cases"]}
    base_ids = {c["id"] for c in baseline["cases"]}
    baseline_record = None
    if baseline_junit is not None and baseline_junit.exists():
        baseline_record = {
            "junit": baseline_junit.as_posix(),
            "totals": baseline["totals"],
            "note": "Archived main-repository JUnit used only for test-count comparison; when its suite/version differs from the clean snapshot, compare totals with care.",
        }
    tests_record = {
        "phase": "tests",
        "generated_utc": utc_now(),
        "command": rec["command"],
        "exit_code": rec["exit_code"],
        "duration_sec": rec["duration_sec"],
        "log": rec["log"],
        "junit": junit_path.as_posix(),
        "totals": parsed["totals"],
        "skips": skip_rows,
        "baseline": baseline_record,
        "test_ids_present_in_baseline_missing_in_clean": sorted(base_ids - clean_ids) if baseline_record else None,
        "test_ids_new_in_clean_not_in_baseline": sorted(clean_ids - base_ids) if baseline_record else None,
    }
    write_json(evidence_dir / "clean_env_tests.json", tests_record)
    print(json.dumps({"pytest_exit": rec["exit_code"], "clean_totals": parsed["totals"], "baseline_totals": baseline["totals"], "skips": [s["testcase"] + " :: " + s["reason"] for s in skip_rows]}, ensure_ascii=False))
    return 0 if rec["exit_code"] == 0 else 1


# ---------------------------------------------------------------------------
# Compare
# ---------------------------------------------------------------------------


def normalize_report_lines(lines: list[str], replacements: list[tuple[str, str]]) -> list[str]:
    out: list[str] = []
    for line in lines:
        for old, new in replacements:
            if old:
                line = line.replace(old, new)
        if ("运行时间" in line) or ("生成时间" in line) or ("verified_utc" in line):
            line = "<TIMESTAMP_LINE>"
        out.append(line)
    return out


def compare_frames(a: Any, b: Any, tol: float = TOL):
    import numpy as np
    import pandas as pd

    out: dict[str, Any] = {
        "rows_baseline": int(len(a)),
        "rows_clean": int(len(b)),
        "cols_baseline": int(len(a.columns)),
        "cols_clean": int(len(b.columns)),
        "columns_equal": False,
        "added_columns": [],
        "removed_columns": [],
        "added_columns_all_zero": None,
        "added_columns_compatible": None,
        "added_columns_relation": "",
        "numeric_cols": 0,
        "nonnumeric_cols": 0,
        "max_abs_diff": None,
        "max_abs_diff_col": "",
        "differing_numeric_cells": 0,
        "differing_numeric_cells_1e6": 0,
        "differing_nonnumeric_cells": 0,
        "differing_rows": 0,
        "status": "shape_mismatch",
    }
    if len(a) != len(b):
        return out, []
    a = a.reset_index(drop=True)
    b = b.reset_index(drop=True)
    cols_a = [str(c) for c in a.columns]
    cols_b = [str(c) for c in b.columns]
    a.columns = cols_a
    b.columns = cols_b
    added = [c for c in cols_b if c not in cols_a]
    removed = [c for c in cols_a if c not in cols_b]
    out["added_columns"] = added
    out["removed_columns"] = removed
    out["columns_equal"] = cols_a == cols_b
    if removed:
        out["status"] = "missing_columns"
        return out, []
    common = [c for c in cols_a if c in cols_b]
    added_status: dict[str, str] = {}
    for c in added:
        s = b[c]
        relation = "nonzero"
        if pd.api.types.is_numeric_dtype(s):
            sv = pd.to_numeric(s, errors="coerce").fillna(0.0)
            if float(sv.abs().max()) <= 0.0:
                relation = "all_zero"
            else:
                for cand in common:
                    if pd.api.types.is_numeric_dtype(a[cand]) and len(a[cand]) == len(s):
                        av = pd.to_numeric(a[cand], errors="coerce").fillna(0.0)
                        if bool(np.allclose(sv.to_numpy(dtype="float64"), av.to_numpy(dtype="float64"), rtol=0.0, atol=1e-12)):
                            relation = "equals:" + cand
                            break
        else:
            relation = "all_zero" if bool(s.fillna("<NA>").astype(str).isin(["0", "0.0", "<NA>"]).all()) else "nonzero"
        added_status[c] = relation
    if added:
        out["added_columns_all_zero"] = all(v == "all_zero" for v in added_status.values())
        out["added_columns_compatible"] = all(v != "nonzero" for v in added_status.values())
        out["added_columns_relation"] = ";".join(c + "=" + added_status[c] for c in added)
    row_any = np.zeros(len(a), dtype=bool)
    col_rows: list[dict[str, Any]] = []
    max_abs = 0.0
    max_col = ""
    diff_num = 0
    diff_num6 = 0
    diff_txt = 0
    numeric_n = 0
    for c in common:
        is_num = pd.api.types.is_numeric_dtype(a[c]) and pd.api.types.is_numeric_dtype(b[c])
        if is_num:
            numeric_n += 1
            xv = pd.to_numeric(a[c], errors="coerce").astype("float64").to_numpy(dtype="float64", na_value=np.nan)
            yv = pd.to_numeric(b[c], errors="coerce").astype("float64").to_numpy(dtype="float64", na_value=np.nan)
            xnan = np.isnan(xv)
            ynan = np.isnan(yv)
            nan_mismatch = xnan != ynan
            d = np.abs(xv - yv)
            d[xnan & ynan] = 0.0
            both_inf = np.isinf(xv) & np.isinf(yv)
            same_inf = both_inf & (np.sign(xv) == np.sign(yv))
            d[same_inf] = 0.0
            if d.size == 0:
                col_max = 0.0
            elif np.isinf(d).any():
                col_max = float("inf")
            elif np.isnan(d).all():
                col_max = 0.0
            else:
                col_max = float(np.nanmax(d))
            if col_max > max_abs or (col_max == max_abs and col_max > 0 and max_col == ""):
                max_abs = col_max
                max_col = c
            dmask = (d > tol) | nan_mismatch
            dmask6 = (d > 1e-6) | nan_mismatch
            cells = int(np.sum(dmask))
            cells6 = int(np.sum(dmask6))
            diff_num += cells
            diff_num6 += cells6
            row_any |= dmask
            col_rows.append({"column": c, "kind": "numeric", "baseline_dtype": str(a[c].dtype), "clean_dtype": str(b[c].dtype), "rows": int(len(a)), "max_abs_diff": col_max, "differing_cells": cells, "differing_cells_1e6": cells6, "all_zero": None})
        else:
            xs = a[c].fillna("<NA>").astype(str).to_numpy()
            ys = b[c].fillna("<NA>").astype(str).to_numpy()
            mask = xs != ys
            cells = int(mask.sum())
            diff_txt += cells
            row_any |= mask
            col_rows.append({"column": c, "kind": "non_numeric", "baseline_dtype": str(a[c].dtype), "clean_dtype": str(b[c].dtype), "rows": int(len(a)), "max_abs_diff": None, "differing_cells": cells, "differing_cells_1e6": cells, "all_zero": None})
    for c in added:
        col_rows.append({"column": c, "kind": "added_column", "baseline_dtype": None, "clean_dtype": str(b[c].dtype), "rows": int(len(b)), "max_abs_diff": None, "differing_cells": None, "differing_cells_1e6": None, "all_zero": bool(added_status.get(c) == "all_zero"), "relation": added_status.get(c)})
    tol_equal = diff_num == 0 and diff_txt == 0
    tol6_equal = diff_num6 == 0 and diff_txt == 0
    if cols_a == cols_b:
        status = "identical" if tol_equal else "different"
    elif added and not removed:
        if out["added_columns_compatible"] and tol_equal:
            status = "identical_plus_derived_columns"
        elif out["added_columns_compatible"] and tol6_equal:
            status = "equivalent_within_1e-6_plus_derived_columns"
        else:
            status = "different_schema_and_values"
    elif set(cols_a) == set(cols_b) and tol_equal:
        status = "identical_columns_reordered"
    else:
        status = "different"
    out.update({
        "numeric_cols": numeric_n,
        "nonnumeric_cols": len(common) - numeric_n,
        "max_abs_diff": max_abs,
        "max_abs_diff_col": max_col,
        "differing_numeric_cells": diff_num,
        "differing_numeric_cells_1e6": diff_num6,
        "differing_nonnumeric_cells": diff_txt,
        "differing_rows": int(row_any.sum()),
        "status": status,
    })
    return out, col_rows


def cmd_compare(args: argparse.Namespace) -> int:
    import pandas as pd

    clean_dir, _snapshot_dir, evidence_dir, _log_dir = paths_for(args)
    pairs = [
        {"pair": "clean-demo-01__vs__runs_demo-clean-01", "clean_run": "clean-demo-01", "baseline_run": "demo-clean-01", "baseline_dir": PROJECT_ROOT / "runs" / "demo-clean-01", "note": "Preserved historical S1 clean-commit run (code fingerprint 66c950...); cross-version compatibility check of default demo outputs."},
        {"pair": "clean-dev-01__vs__runs_s1.5-dev-01", "clean_run": "clean-dev-01", "baseline_run": "s1.5-dev-01", "baseline_dir": PROJECT_ROOT / "runs" / "s1.5-dev-01", "note": "Preserved baseline s1.5 dev run (code fingerprint fbab4dde...); default dev-path reproduction check. Numeric equality is expected when a rework only changes non-default paths; compare code_fingerprint rows for release identity."},
        {"pair": "clean-final-01__vs__runs_s1.5-final-01", "clean_run": "clean-final-01", "baseline_run": "s1.5-final-01", "baseline_dir": PROJECT_ROOT / "runs" / "s1.5-final-01", "note": "Preserved baseline s1.5 final run (code fingerprint fbab4dde...); default final-path reproduction check. Numeric equality is expected when a rework only changes non-default paths; compare code_fingerprint rows for release identity."},
    ]
    include_suffix = {".csv", ".parquet", ".png", ".md", ".toml"}
    diff_rows: list[dict[str, Any]] = []
    col_rows: list[dict[str, Any]] = []
    pair_summaries: list[dict[str, Any]] = []
    for spec in pairs:
        clean_run_dir = clean_dir / "runs" / spec["clean_run"]
        base_dir = spec["baseline_dir"]
        if not clean_run_dir.exists() or not base_dir.exists():
            pair_summaries.append({"pair": spec["pair"], "error": "missing run directory", "clean_dir": clean_run_dir.as_posix(), "baseline_dir": base_dir.as_posix()})
            continue
        clean_files = {p.relative_to(clean_run_dir).as_posix(): p for p in clean_run_dir.rglob("*") if p.is_file()}
        base_files = {p.relative_to(base_dir).as_posix(): p for p in base_dir.rglob("*") if p.is_file()}
        artifacts = sorted(rel for rel in (set(clean_files) | set(base_files)) if Path(rel).suffix.lower() in include_suffix)
        pair_max = 0.0
        pair_max_art = ""
        n_identical = 0
        n_equivalent = 0
        n_different = 0
        n_missing = 0
        for rel in artifacts:
            row: dict[str, Any] = {
                "run_pair": spec["pair"],
                "baseline_run": spec["baseline_run"],
                "clean_run": spec["clean_run"],
                "artifact": rel,
                "kind": Path(rel).suffix.lower().lstrip("."),
                "rows_baseline": None,
                "rows_clean": None,
                "cols_baseline": None,
                "cols_clean": None,
                "columns_equal": None,
                "added_columns": "",
                "removed_columns": "",
                "added_columns_all_zero": None,
                "added_columns_compatible": None,
                "added_columns_relation": "",
                "numeric_cols": None,
                "nonnumeric_cols": None,
                "max_abs_diff": None,
                "max_abs_diff_col": "",
                "differing_numeric_cells": None,
                "differing_numeric_cells_1e6": None,
                "differing_nonnumeric_cells": None,
                "differing_rows": None,
                "sha256_equal": None,
                "normalized_equal": None,
                "status": "",
                "note": "",
            }
            if rel not in base_files or rel not in clean_files:
                row["status"] = "missing_in_baseline" if rel not in base_files else "missing_in_clean"
                row["note"] = "file present only on one side"
                diff_rows.append(row)
                n_missing += 1
                continue
            bp, cp = base_files[rel], clean_files[rel]
            row["sha256_equal"] = sha256_file(bp) == sha256_file(cp)
            suffix = Path(rel).suffix.lower()
            if suffix in (".csv", ".parquet"):
                raw_b = bp.read_bytes()
                raw_c = cp.read_bytes()
                if suffix == ".csv" and (raw_b.strip() == b"" or raw_c.strip() == b""):
                    same = raw_b.strip() == raw_c.strip()
                    row.update({"rows_baseline": 0, "rows_clean": 0, "cols_baseline": 0, "cols_clean": 0, "columns_equal": True, "status": "identical_empty" if same else "different_empty", "note": "empty CSV (headerless); compared as raw bytes"})
                    diff_rows.append(row)
                    if same:
                        n_identical += 1
                    else:
                        n_different += 1
                    continue
                try:
                    df_b = pd.read_csv(bp) if suffix == ".csv" else pd.read_parquet(bp)
                    df_c = pd.read_csv(cp) if suffix == ".csv" else pd.read_parquet(cp)
                    stats, cols = compare_frames(df_b, df_c)
                    stats["added_columns"] = ";".join(stats.get("added_columns") or [])
                    stats["removed_columns"] = ";".join(stats.get("removed_columns") or [])
                    row.update(stats)
                    for c in cols:
                        c.update({"run_pair": spec["pair"], "artifact": rel})
                        col_rows.append(c)
                    if stats["max_abs_diff"] is not None and stats["max_abs_diff"] > pair_max:
                        pair_max = stats["max_abs_diff"]
                        pair_max_art = rel
                    st = row["status"]
                    if st in ("identical", "identical_plus_derived_columns"):
                        n_identical += 1
                    elif st in ("equivalent_within_1e-6_plus_derived_columns", "identical_columns_reordered"):
                        n_equivalent += 1
                    else:
                        n_different += 1
                except Exception as exc:
                    row["status"] = "read_error"
                    row["note"] = str(exc)[:500]
                    n_different += 1
            elif suffix in (".md", ".toml"):
                tb = bp.read_text(encoding="utf-8", errors="replace").splitlines()
                tc = cp.read_text(encoding="utf-8", errors="replace").splitlines()
                row["rows_baseline"] = len(tb)
                row["rows_clean"] = len(tc)
                if tb == tc:
                    row["status"] = "identical"
                    row["normalized_equal"] = True
                    n_identical += 1
                else:
                    repl = [(spec["clean_run"], "<RUN_ID>"), (spec["baseline_run"], "<RUN_ID>"), (FREEZE_ID, "<FREEZE_ID>"), ("s1.5-baseline-v1", "<FREEZE_ID>")]
                    nb = normalize_report_lines(tb, repl)
                    nc = normalize_report_lines(tc, repl)
                    norm_equal = nb == nc
                    row["normalized_equal"] = norm_equal
                    first = ""
                    for i in range(max(len(nb), len(nc))):
                        lb = nb[i] if i < len(nb) else "<EOF>"
                        lc = nc[i] if i < len(nc) else "<EOF>"
                        if lb != lc:
                            first = "first_normalized_diff_line=" + str(i + 1)
                            break
                    if norm_equal:
                        row["status"] = "different_text_metadata_only"
                        row["note"] = "text differences limited to run_id / freeze_id / timestamp lines; content otherwise identical; not a numeric endpoint"
                        n_equivalent += 1
                    else:
                        row["status"] = "different_text"
                        row["note"] = "text artifact differs beyond run metadata; not a numeric endpoint; " + first
                        n_different += 1
            elif suffix == ".png":
                row["status"] = "identical_binary" if row["sha256_equal"] else "different_binary"
                row["note"] = "figure; binary hash comparison only, not a numeric endpoint"
                if row["sha256_equal"]:
                    n_identical += 1
                else:
                    n_different += 1
            diff_rows.append(row)

        cm = read_json(clean_run_dir / "manifest.json") if (clean_run_dir / "manifest.json").exists() else {}
        bm = read_json(base_dir / "manifest.json") if (base_dir / "manifest.json").exists() else {}
        out_c = cm.get("outputs") or {}
        out_b = bm.get("outputs") or {}
        out_diff = sorted(k for k in set(out_c) | set(out_b) if out_c.get(k) != out_b.get(k))
        inp_c = (cm.get("input_snapshot") or {}).get("files", {})
        inp_b = (bm.get("input_snapshot") or {}).get("files", {})
        inp_diff = sorted(k for k in set(inp_c) | set(inp_b) if inp_c.get(k) != inp_b.get(k))
        pair_summaries.append({
            "pair": spec["pair"],
            "clean_run": spec["clean_run"],
            "baseline_run": spec["baseline_run"],
            "baseline_dir": base_dir.as_posix(),
            "clean_dir": clean_run_dir.as_posix(),
            "note": spec["note"],
            "n_artifacts": len(artifacts),
            "n_identical": n_identical,
            "n_equivalent_documented": n_equivalent,
            "n_different": n_different,
            "n_missing": n_missing,
            "max_abs_diff_overall": pair_max,
            "max_abs_diff_artifact": pair_max_art,
            "manifest_outputs_differing_files": out_diff,
            "input_snapshot_files_differing": inp_diff,
        })

    diff_df = pd.DataFrame(diff_rows)
    diff_path = evidence_dir / "clean_env_diff.csv"
    diff_df.to_csv(diff_path, index=False)
    col_df = pd.DataFrame(col_rows)
    col_path = evidence_dir / "clean_env_diff_columns.csv"
    col_df.to_csv(col_path, index=False)

    key_metrics: dict[str, Any] = {}
    for spec in pairs:
        sub = diff_df[(diff_df["run_pair"] == spec["pair"]) & (diff_df["kind"].isin(["csv", "parquet"]))]
        key_metrics[spec["pair"]] = {}
        for rel in ("metrics/summary.csv", "metrics/monthly_returns.csv", "metrics/comparisons.csv", "metrics/top30_metrics.csv", "metrics/annual_returns.csv", "research/monthly_ic.csv", "research/quintile_returns.csv", "ledger/nav_daily.csv", "audit/strategy_targets.parquet", "ledger/cashflows.parquet", "ledger/trades.parquet"):
            m = sub[sub["artifact"] == rel]
            if len(m):
                r = m.iloc[0]
                key_metrics[spec["pair"]][rel] = {
                    "rows": int(r["rows_clean"]) if pd.notna(r["rows_clean"]) else None,
                    "max_abs_diff": float(r["max_abs_diff"]) if pd.notna(r["max_abs_diff"]) else None,
                    "max_abs_diff_col": r["max_abs_diff_col"],
                    "differing_numeric_cells": int(r["differing_numeric_cells"]) if pd.notna(r["differing_numeric_cells"]) else None,
                    "differing_numeric_cells_1e6": int(r["differing_numeric_cells_1e6"]) if pd.notna(r["differing_numeric_cells_1e6"]) else None,
                    "differing_rows": int(r["differing_rows"]) if pd.notna(r["differing_rows"]) else None,
                    "added_columns": r["added_columns"] if pd.notna(r["added_columns"]) else "",
                    "added_columns_all_zero": (bool(r["added_columns_all_zero"]) if pd.notna(r["added_columns_all_zero"]) else None),
                    "added_columns_relation": r["added_columns_relation"] if pd.notna(r["added_columns_relation"]) else "",
                    "sha256_equal": bool(r["sha256_equal"]),
                    "status": r["status"],
                }

    ver_compare: list[dict[str, Any]] = []
    manifest_rows: list[dict[str, Any]] = []
    field_notes = {
        "config_sha256": "equal by identical config",
        "config_json_equal": "run config.json content equality",
        "code_fingerprint": "compare actual values: historical demo-clean-01 used older code 66c950...; s1.5 baselines used fbab4dde...; a rework release (e.g. v2.1) changes the fingerprint by design",
        "git_commit": "expected different: clean snapshot has no .git, so git.commit=unavailable",
        "git_dirty": "expected different for dev/final: no .git makes git status fail, so git.dirty=false fallback (baseline true); demo both false",
        "freeze_id": "expected different: task book requires a new freeze id",
        "freeze_record_digest": "expected different: depends on freeze_id, run_id and outputs (report.md embeds run_id)",
        "history_snapshot": "expected equal (sim42)",
        "snapshot_matches_history": "expected equal (true)",
    }
    for spec in pairs:
        cdir = clean_dir / "runs" / spec["clean_run"]
        bdir = spec["baseline_dir"]
        cv = read_json(cdir / "verification.json") if (cdir / "verification.json").exists() else {}
        bv = read_json(bdir / "verification.json") if (bdir / "verification.json").exists() else {}
        cc = {c.get("name"): bool(c.get("passed")) for c in cv.get("checks", [])}
        bc = {c.get("name"): bool(c.get("passed")) for c in bv.get("checks", [])}
        common = sorted(set(cc) & set(bc))
        ver_compare.append({
            "run_pair": spec["pair"],
            "clean": {"passed": cv.get("passed"), "n_checks": cv.get("n_checks"), "n_failed": cv.get("n_failed"), "failed_checks": [k for k, v in cc.items() if not v]},
            "baseline": {"passed": bv.get("passed"), "n_checks": bv.get("n_checks"), "n_failed": bv.get("n_failed"), "failed_checks": [k for k, v in bc.items() if not v], "had_compare": bool(bv.get("compare"))},
            "check_names_equal": set(cc) == set(bc),
            "n_common_checks": len(common),
            "common_checks_all_passed": all(cc[k] and bc[k] for k in common),
            "only_in_clean": sorted(set(cc) - set(bc)),
            "only_in_baseline": sorted(set(bc) - set(cc)),
            "note": "demo-clean-01 baseline verification included 5 extra checks from an external --compare demo-01; clean verify without --compare has 34 checks. Common checks must all pass.",
        })
        cm = read_json(cdir / "manifest.json") if (cdir / "manifest.json").exists() else {}
        bm = read_json(bdir / "manifest.json") if (bdir / "manifest.json").exists() else {}
        inp_c = (cm.get("input_snapshot") or {}).get("files", {})
        inp_b = (bm.get("input_snapshot") or {}).get("files", {})
        cm_cfg = cm.get("config", {})
        bm_cfg = bm.get("config", {})
        fields = [
            ("stage", bm.get("stage"), cm.get("stage")),
            ("source_kind", bm.get("source_kind"), cm.get("source_kind")),
            ("snapshot", bm.get("snapshot"), cm.get("snapshot")),
            ("config_sha256", bm.get("config_sha256"), cm.get("config_sha256")),
            ("config_json_equal", bm_cfg == cm_cfg, bm_cfg == cm_cfg),
            ("code_fingerprint", (bm.get("code_version") or {}).get("fingerprint"), (cm.get("code_version") or {}).get("fingerprint")),
            ("git_commit", (bm.get("code_version") or {}).get("git", {}).get("commit"), (cm.get("code_version") or {}).get("git", {}).get("commit")),
            ("git_dirty", (bm.get("code_version") or {}).get("git", {}).get("dirty"), (cm.get("code_version") or {}).get("git", {}).get("dirty")),
            ("n_signals", bm.get("n_signals"), cm.get("n_signals")),
            ("n_eval_months", bm.get("n_eval_months"), cm.get("n_eval_months")),
        ]
        if spec["baseline_run"] == "s1.5-final-01":
            for fname in ("freeze_id", "freeze_record_digest", "history_snapshot", "snapshot_matches_history"):
                fields.append((fname, bm.get(fname), cm.get(fname)))
        for fname, bval, cval in fields:
            manifest_rows.append({"run_pair": spec["pair"], "field": fname, "baseline_value": bval, "clean_value": cval, "equal": bval == cval, "note": field_notes.get(fname, "")})
        for rel in sorted(set(inp_c) | set(inp_b)):
            manifest_rows.append({
                "run_pair": spec["pair"],
                "field": "input_snapshot::" + rel,
                "baseline_value": inp_b.get(rel),
                "clean_value": inp_c.get(rel),
                "equal": inp_b.get(rel) == inp_c.get(rel),
                "note": "metadata manifest embeds timestamps/paths (expected differ)" if rel in ("manifest.json", "quality.json") else "input data file; expected byte-identical",
            })
        pair_summaries_by_pair = {p["pair"]: p for p in pair_summaries}
        if spec["pair"] in pair_summaries_by_pair:
            pair_summaries_by_pair[spec["pair"]]["verification"] = ver_compare[-1]

    manifest_df = pd.DataFrame(manifest_rows)
    manifest_compare_path = evidence_dir / "clean_env_manifest_compare.csv"
    manifest_df.to_csv(manifest_compare_path, index=False)

    freeze_compare = None
    clean_freeze_path = clean_dir / "freezes" / (FREEZE_ID + ".json")
    main_freeze_path = PROJECT_ROOT / "freezes" / "s1.5-baseline-v1.json"
    if clean_freeze_path.exists() and main_freeze_path.exists():
        cf = read_json(clean_freeze_path)
        mf = read_json(main_freeze_path)
        fields = ["code_fingerprint", "config_sha256", "config_canonical_sha256", "snapshot", "source_kind", "input_snapshot", "manifest_outputs", "outputs_digest", "run_id", "freeze_id", "created_utc", "record_digest"]
        cmp_rows = []
        for f in fields:
            bv, cv = mf.get(f), cf.get(f)
            cmp_rows.append({"field": f, "baseline_s1.5": bv, "clean_baseline": cv, "equal": bv == cv})
        mo_b = mf.get("manifest_outputs") or {}
        mo_c = cf.get("manifest_outputs") or {}
        mo_diff = sorted(k for k in set(mo_b) | set(mo_c) if mo_b.get(k) != mo_c.get(k))
        fp_equal = next((bool(r["equal"]) for r in cmp_rows if r["field"] == "code_fingerprint"), False)
        if fp_equal:
            freeze_note = "Same-release baseline: code_fingerprint/config/snapshot match; run_id/freeze_id/record_digest/created_utc differ by design; outputs_digest differs only because report.md embeds the run id (see manifest_outputs_diff_files)."
        else:
            freeze_note = "Cross-release comparison (clean rework code vs preserved s1.5-baseline-v1): code_fingerprint differs by design; config/snapshot unchanged; outputs_digest/record_digest also differ because they bind the new fingerprint and the report.md run id (see manifest_outputs_diff_files)."
        freeze_compare = {
            "clean_freeze_id": FREEZE_ID,
            "baseline_freeze_id": "s1.5-baseline-v1",
            "fields": cmp_rows,
            "manifest_outputs_diff_files": mo_diff,
            "note": freeze_note,
        }

    compare_summary = {
        "phase": "compare",
        "generated_utc": utc_now(),
        "tolerance": TOL,
        "pairs": pair_summaries,
        "key_metrics": key_metrics,
        "verifications": ver_compare,
        "freeze_record_compare": freeze_compare,
        "diff_csv": diff_path.as_posix(),
        "diff_columns_csv": col_path.as_posix(),
        "manifest_compare_csv": manifest_compare_path.as_posix(),
        "n_diff_rows": int(len(diff_df)),
        "n_column_rows": int(len(col_df)),
    }
    write_json(evidence_dir / "clean_env_compare_summary.json", compare_summary)
    print(json.dumps({
        "pair_summaries": [{k: p.get(k) for k in ("pair", "n_artifacts", "n_identical", "n_equivalent_documented", "n_different", "n_missing", "max_abs_diff_overall", "max_abs_diff_artifact", "manifest_outputs_differing_files")} for p in pair_summaries],
        "status_counts": diff_df["status"].value_counts().to_dict(),
        "freeze_compare": [r for r in (freeze_compare or {}).get("fields", []) if r["field"] in ("code_fingerprint", "config_sha256", "outputs_digest", "record_digest")],
        "freeze_manifest_outputs_diff": (freeze_compare or {}).get("manifest_outputs_diff_files"),
    }, ensure_ascii=False, default=str))
    return 0


def cmd_protocol(args: argparse.Namespace) -> int:
    """Verify the v2 protocol lock inside the clean environment."""

    clean_dir, _snapshot_dir, evidence_dir, log_dir = paths_for(args)
    clean_py = clean_python(clean_dir)
    if not clean_py.exists():
        raise StepError("run prepare first (missing " + str(clean_py) + ")")
    inner = "\n".join([
        "import hashlib, json, sys",
        "from pathlib import Path",
        "sys.path.insert(0, '.')",
        "from quantlab.artifacts import code_fingerprint",
        "def h(p):",
        "    return hashlib.sha256(Path(p).read_bytes()).hexdigest()",
        "lock_p = Path('reports/synthetic_v2_protocol_lock.json')",
        "lock = json.loads(lock_p.read_text(encoding='utf-8'))",
        "proto_p = Path(lock['protocol_path'])",
        "cfg_p = Path(lock['config_path'])",
        "proto = json.loads(proto_p.read_text(encoding='utf-8'))",
        "fp = code_fingerprint()",
        "files = lock.get('file_sha256', {})",
        "missing = sorted(rel for rel in files if not Path(rel).exists())",
        "mismatch = sorted(rel for rel, exp in files.items() if Path(rel).exists() and h(rel) != exp)",
        "checks = {",
        "    'schema_version_1': lock.get('schema_version') == 1,",
        "    'protocol_version_lock_matches_body': lock.get('protocol_version') == proto.get('version'),",
        "    'protocol_sha256_lock_matches_file': lock.get('protocol_sha256') == h(proto_p),",
        "    'config_sha256_lock_matches_file': lock.get('config_sha256') == h(cfg_p),",
        "    'code_fingerprint_lock_matches_current': lock.get('code_fingerprint') == fp,",
        "    'protocol_body_code_fingerprint_matches_current': proto.get('code_fingerprint') == fp,",
        "    'protocol_status_locked': proto.get('status') == 'locked_before_formal_evaluation',",
        "    'file_sha256_all_present': not missing,",
        "    'file_sha256_all_match': not mismatch,",
        "    'n_file_sha256_is_73': len(files) == 73,",
        "    'formal_seed_count_100': len(lock.get('seeds', {}).get('formal', [])) == 100,",
        "    'formal_seed_3101_in_lock': 3101 in lock.get('seeds', {}).get('formal', []),",
        "    'reference_seed_4001_in_lock': 4001 in lock.get('seeds', {}).get('reference', []),",
        "}",
        "out = {'lock_path': str(lock_p), 'lock_file_sha256': h(lock_p), 'protocol_sha256_actual': h(proto_p), 'config_sha256_actual': h(cfg_p), 'code_fingerprint_actual': fp, 'n_file_sha256': len(files), 'missing_files': missing, 'mismatched_files': mismatch, 'checks': checks, 'all_passed': all(checks.values())}",
        "print(json.dumps(out, ensure_ascii=False))",
    ])
    rec = run_cmd([str(clean_py), "-c", inner], clean_dir, log_dir / "protocol_lock_check.log", timeout=300)
    if rec["exit_code"] != 0:
        write_json(evidence_dir / "protocol_lock_check.json", {"phase": "protocol", "generated_utc": utc_now(), "execution": rec, "error": "inner check failed"})
        raise StepError("protocol lock check failed; see " + rec["log"])
    log_text = (log_dir / "protocol_lock_check.log").read_text(encoding="utf-8")
    parsed = parse_json_output(log_text.split("--- stdout ---", 1)[-1].split("--- stderr ---", 1)[0])
    main_lock = PROJECT_ROOT / "reports" / "synthetic_v2_protocol_lock.json"
    clean_lock = clean_dir / "reports" / "synthetic_v2_protocol_lock.json"
    outer = {
        "phase": "protocol",
        "generated_utc": utc_now(),
        "clean_dir": clean_dir.as_posix(),
        "main_lock": main_lock.as_posix(),
        "clean_lock": clean_lock.as_posix(),
        "main_lock_sha256": sha256_file(main_lock) if main_lock.exists() else None,
        "clean_lock_sha256": sha256_file(clean_lock) if clean_lock.exists() else None,
        "lock_files_identical_to_main": bool(main_lock.exists() and clean_lock.exists() and sha256_file(main_lock) == sha256_file(clean_lock)),
        "clean_env_check": parsed,
        "execution": rec,
    }
    outer["all_passed"] = bool(outer["lock_files_identical_to_main"] and parsed.get("all_passed"))
    write_json(evidence_dir / "protocol_lock_check.json", outer)
    print(json.dumps({"protocol_lock_ok": outer["all_passed"], "lock_files_identical_to_main": outer["lock_files_identical_to_main"], "clean_lock_sha256": outer["clean_lock_sha256"], "code_fingerprint": parsed.get("code_fingerprint_actual"), "protocol_sha256": parsed.get("protocol_sha256_actual"), "n_file_sha256": parsed.get("n_file_sha256"), "failed_checks": [k for k, v in (parsed.get("checks") or {}).items() if not v]}, ensure_ascii=False))
    return 0 if outer["all_passed"] else 1


def _canon_sha(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def _compare_v2_section(rows_a: Any, rows_b: Any) -> dict[str, Any]:
    import pandas as pd

    da = pd.DataFrame(rows_a or [])
    db = pd.DataFrame(rows_b or [])
    stats, cols = compare_frames(da, db, tol=1e-12)
    return {
        "n_rows_main": int(len(da)),
        "n_rows_clean": int(len(db)),
        "columns": list(da.columns),
        "compare": stats,
        "column_details": cols,
        "canonical_sha256_equal": _canon_sha(rows_a) == _canon_sha(rows_b),
    }


def cmd_v2seed(args: argparse.Namespace) -> int:
    """Reproduce ONE formal v2 seed in the clean env and compare with the main raw."""

    clean_dir, _snapshot_dir, evidence_dir, log_dir = paths_for(args)
    clean_py = clean_python(clean_dir)
    if not clean_py.exists():
        raise StepError("run prepare first (missing " + str(clean_py) + ")")
    seed = int(args.seed)
    scenario = str(args.scenario).strip().lower()
    out_rel = str(args.v2_out_dir or ("runs/v2_clean_repro_" + str(seed)))
    out_dir = clean_dir / out_rel
    if out_dir.exists():
        raise StepError("clean v2 seed output directory already exists (refusing to overwrite): " + str(out_dir))
    if args.main_raw:
        main_raw = Path(args.main_raw)
        if not main_raw.is_absolute():
            main_raw = PROJECT_ROOT / main_raw
    else:
        main_raw = PROJECT_ROOT / "runs" / "synthetic_v2" / "formal_3101_3200_v1" / "raw" / (scenario + "_snone_" + str(seed) + ".json")
    if not main_raw.exists():
        raise StepError("main formal raw not ready yet: " + str(main_raw))
    try:
        main_obj = read_json(main_raw)
    except Exception as exc:
        raise StepError("main formal raw exists but is not readable/complete yet: " + str(main_raw) + " (" + str(exc) + ")")
    protocol_rel = args.protocol or "configs/synthetic_v2.json"
    cmd = [str(clean_py), "-m", "quantlab.experiments.synthetic_v2", "run", "--suite", "formal", "--protocol", protocol_rel, "--seeds", str(seed), "--scenarios", scenario, "--workers", "1", "--out", out_rel]
    rec = run_cmd(cmd, clean_dir, log_dir / "v2_seed_repro.log", timeout=2400)
    if rec["exit_code"] != 0:
        write_json(evidence_dir / "v2_seed_repro_compare.json", {"phase": "v2_seed_repro", "generated_utc": utc_now(), "seed": seed, "scenario": scenario, "execution": rec, "error": "clean formal seed run failed"})
        raise StepError("clean formal seed run failed; see " + rec["log"])
    clean_raw = out_dir / "raw" / main_raw.name
    if not clean_raw.exists():
        found = sorted((out_dir / "raw").glob("*_" + str(seed) + ".json")) if (out_dir / "raw").exists() else []
        if not found:
            raise StepError("clean raw not found under " + str(out_dir / "raw"))
        clean_raw = found[0]
    clean_obj = read_json(clean_raw)
    meta_m = main_obj.get("meta", {}) or {}
    meta_c = clean_obj.get("meta", {}) or {}
    id_m = meta_m.get("identity", {}) or {}
    id_c = meta_c.get("identity", {}) or {}
    id_sha_m = id_m.get("identity_sha256") or meta_m.get("identity_sha256")
    id_sha_c = id_c.get("identity_sha256") or meta_c.get("identity_sha256")
    meta_fields = ["schema_version", "code_fingerprint", "protocol_sha256", "protocol_version", "scenario", "seed", "strength", "n_signals_all", "n_months", "signal_start", "signal_end", "n_folds", "n_predictions", "market_digest", "score_panel_c2_digest", "inputs_digest", "status"]
    meta_checks = [{"field": f, "main": meta_m.get(f), "clean": meta_c.get(f), "equal": meta_m.get(f) == meta_c.get(f)} for f in meta_fields]
    section_names = [k for k in ("monthly_ic", "monthly_returns", "summary", "model_trials", "fold_audit", "weight_audit") if k in main_obj or k in clean_obj]
    sections: dict[str, Any] = {}
    for name in section_names:
        sections[name] = _compare_v2_section(main_obj.get(name), clean_obj.get(name))
    required = ["monthly_ic", "monthly_returns"]
    required_ok = all(
        (sections.get(name) or {}).get("compare", {}).get("status") == "identical" and (sections.get(name) or {}).get("canonical_sha256_equal")
        for name in required
    )
    identity_equal = bool(id_m == id_c and id_m)
    identity_diff = json_diff_paths(id_m, id_c) if not identity_equal else []
    all_required_equal = bool(identity_equal and id_sha_m and id_sha_m == id_sha_c and required_ok)
    all_sections_equal = all((sections.get(n) or {}).get("compare", {}).get("status") == "identical" and (sections.get(n) or {}).get("canonical_sha256_equal") for n in section_names)
    compare = {
        "phase": "v2_seed_repro",
        "generated_utc": utc_now(),
        "suite": "formal",
        "seed": seed,
        "scenario": scenario,
        "workers": 1,
        "command": rec["command"],
        "execution": rec,
        "main_raw": main_raw.as_posix(),
        "clean_raw": clean_raw.as_posix(),
        "clean_out_dir": out_dir.as_posix(),
        "main_raw_sha256": sha256_file(main_raw),
        "clean_raw_sha256": sha256_file(clean_raw),
        "raw_files_byte_identical": sha256_file(main_raw) == sha256_file(clean_raw),
        "identity_sha256_main": id_sha_m,
        "identity_sha256_clean": id_sha_c,
        "identity_sha256_equal": bool(id_sha_m == id_sha_c and id_sha_m),
        "identity_dict_equal": identity_equal,
        "identity_diff_paths": identity_diff[:30],
        "meta_field_checks": meta_checks,
        "meta_fields_all_equal_excluding_timing": all(m["equal"] for m in meta_checks),
        "sections": sections,
        "required_sections": required,
        "required_sections_identical": required_ok,
        "all_required_equal": all_required_equal,
        "all_sections_equal": all_sections_equal,
        "raw_sha_note": "Full raw file hashes may differ because meta.finished_utc and meta.took_s are wall-clock values; identity, monthly_ic and monthly_returns must match exactly.",
    }
    write_json(evidence_dir / "v2_seed_repro_compare.json", compare)
    print(json.dumps({"all_required_equal": all_required_equal, "all_sections_equal": all_sections_equal, "identity_sha256_equal": compare["identity_sha256_equal"], "identity_sha256": id_sha_c, "meta_fields_all_equal_excluding_timing": compare["meta_fields_all_equal_excluding_timing"], "sections": {k: {"n": v["n_rows_clean"], "status": v["compare"]["status"], "max_abs_diff": v["compare"]["max_abs_diff"], "canon_sha_equal": v["canonical_sha256_equal"]} for k, v in sections.items()}, "raw_files_byte_identical": compare["raw_files_byte_identical"]}, ensure_ascii=False, default=str))
    return 0 if (all_required_equal and rec["exit_code"] == 0) else 1


# ---------------------------------------------------------------------------
# Manifest
# ---------------------------------------------------------------------------


def cmd_manifest(args: argparse.Namespace) -> int:
    clean_dir, snapshot_dir, evidence_dir, _log_dir = paths_for(args)
    files = {
        "snapshot_manifest": evidence_dir / "snapshot_manifest.json",
        "snapshot_check": evidence_dir / "clean_env_snapshot_check.json",
        "prepare": evidence_dir / "clean_env_prepare.json",
        "fixtures": evidence_dir / "clean_env_fixtures.json",
        "runs": evidence_dir / "clean_env_runs.json",
        "tests": evidence_dir / "clean_env_tests.json",
        "compare": evidence_dir / "clean_env_compare_summary.json",
        "protocol": evidence_dir / "protocol_lock_check.json",
        "v2seed": evidence_dir / "v2_seed_repro_compare.json",
        "tests_supplemental": evidence_dir / "clean_env_tests_supplemental.json",
    }
    data = {k: (read_json(p) if p.exists() else None) for k, p in files.items()}
    prepare = data["prepare"] or {}
    runs = data["runs"] or {}
    tests = data["tests"] or {}
    compare = data["compare"] or {}
    fixtures = data["fixtures"] or {}
    snapshot_check = data["snapshot_check"] or {}
    snapshot_manifest = data["snapshot_manifest"] or {}
    protocol_at_capture = snapshot_manifest.get("protocol_lock_at_capture") or {}
    v2_lock_historical_only = bool(protocol_at_capture.get("v2_lock_historical_only") or (protocol_at_capture and not protocol_at_capture.get("code_fingerprint_matches_lock", True)))
    protocol_check = data["protocol"] or None
    v2seed = data["v2seed"] or None
    tests_supplemental = data["tests_supplemental"] or None

    import pandas as pd

    targets_clean = clean_dir / "runs" / RUN_IDS["demo"] / "audit" / "strategy_targets.parquet"
    targets_baseline = PROJECT_ROOT / "runs" / "demo-clean-01" / "audit" / "strategy_targets.parquet"
    strategy_targets: dict[str, Any] = {
        "dependency": "quantlab/experiments/account_lot_decomposition.py defaults base_run to runs/demo-clean-01 (CLI supports --base-run); tests/test_account_lot_decomposition.py fixture hardcodes runs/demo-clean-01/audit/strategy_targets.parquet; legacy cost_accounts.py also reads runs/demo-clean-01.",
        "clean_demo_run_id": RUN_IDS["demo"],
        "clean_targets_path": targets_clean.as_posix(),
        "clean_targets_exists": targets_clean.exists(),
        "clean_targets_sha256": sha256_file(targets_clean) if targets_clean.exists() else None,
        "clean_targets_rows": int(len(pd.read_parquet(targets_clean))) if targets_clean.exists() else None,
        "baseline_targets_sha256": sha256_file(targets_baseline) if targets_baseline.exists() else None,
        "baseline_targets_rows": int(len(pd.read_parquet(targets_baseline))) if targets_baseline.exists() else None,
        "hardcoded_baseline_run_dir_exists_in_clean_env": (clean_dir / "runs" / "demo-clean-01").exists(),
        "p13_rerun_in_clean_env": "not_run (P1.3 was executed in the main repository; artifact-gated integration test skips without runs/demo-clean-01)",
        "how_to_satisfy_in_clean_env": [
            "Option A (explicit parameter, already supported by P1.3): python -m quantlab.experiments.account_lot_decomposition --base-run runs/clean-demo-01 ...",
            "Option B (for tests that hardcode the id): regenerate a demo run with run-id demo-clean-01 (python -m quantlab run --stage demo ... --run-id demo-clean-01), which creates runs/demo-clean-01/audit/strategy_targets.parquet.",
            "Option C (reference only): copy the preserved baseline runs/demo-clean-01/audit/strategy_targets.parquet into the clean dir after confirming its sha256 matches the recorded baseline hash (the clean-demo-01 target file recorded above is byte-identical when hashes match).",
        ],
    }

    evidence_files: dict[str, dict[str, Any]] = {}
    for p in sorted(evidence_dir.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(evidence_dir).as_posix()
        if rel == "clean_env_manifest.json":
            continue
        evidence_files[rel] = {"bytes": p.stat().st_size, "sha256": sha256_file(p)}
    report_arg = str(getattr(args, "report_path", "") or "").strip()
    if report_arg:
        report_path = Path(report_arg)
        if not report_path.is_absolute():
            report_path = PROJECT_ROOT / report_path
    else:
        report_path = evidence_dir.parent / "baseline_clean_env_report.md"
    report_info = None
    if report_path.exists():
        report_info = {"path": report_path.as_posix(), "bytes": report_path.stat().st_size, "sha256": sha256_file(report_path)}
        evidence_files[rel_posix(report_path, evidence_dir)] = {"bytes": report_path.stat().st_size, "sha256": report_info["sha256"]}

    env = prepare.get("environment") or {}
    sinfo = snapshot_check.get("snapshot_info") or {}
    manifest = {
        "schema": "quantlab.clean_env_baseline.v2",
        "generated_utc": utc_now(),
        "task": "P0.1 clean-environment reproduction and verification of the QuantLab synthetic baseline / rework code (synthetic only)",
        "scope": {"synthetic_only": True, "real_data_accessed": False, "s2_s3": "not_run", "broker_live": "not_run", "main_repo_source_modified": False},
        "clean_dir": clean_dir.as_posix(),
        "source_snapshot": snapshot_dir.as_posix(),
        "is_git_clone": False,
        "snapshot_manifest": snapshot_manifest,
        "snapshot_check": snapshot_check,
        "environment": env,
        "pip": prepare.get("pip"),
        "lock_check": prepare.get("lock_check"),
        "doctor": prepare.get("doctor"),
        "fixtures": fixtures,
        "run_ids": RUN_IDS,
        "freeze_id": FREEZE_ID,
        "runs": runs,
        "tests": tests,
        "tests_supplemental": tests_supplemental,
        "comparison": compare,
        "protocol_lock_check": protocol_check,
        "protocol_lock_at_capture": protocol_at_capture,
        "release_context": {
            "code_fingerprint": env.get("code_fingerprint"),
            "v2_lock_code_fingerprint": protocol_at_capture.get("lock_code_fingerprint"),
            "v2_lock_matches_snapshot": protocol_at_capture.get("code_fingerprint_matches_lock"),
            "v2_lock_historical_only": v2_lock_historical_only,
            "note": "v1/v2 protocol locks bind earlier code and results only. They are preserved untouched; for a rework release the old v2 lock mismatch is recorded as expected historical drift and must not be used to validate the new code." if v2_lock_historical_only else "v1/v2 protocol locks are preserved untouched; snapshot capture matched the v2 lock.",
        },
        "v2_seed_repro": v2seed,
        "strategy_targets_dependency": strategy_targets,
        "not_run": [
            {"item": "Full 100-seed formal / reference v2 evaluation inside the clean environment", "status": "not_run", "reason": "clean env reproduces one formal null seed (3101) for identity/numeric equality; the full formal run lives in the main repository"},
            {"item": "Full ablation and topk_quarterly experiments", "status": "not_run", "reason": "heavy S1.5 experiments not required for clean-env verification; artifact-dependent tests are reported as skipped"},
            {"item": "Real-data S2/S3, broker integration, live trading", "status": "not_run", "reason": "prohibited this round"},
            {"item": "Historical Phase 2 100-seed calibration / 50-seed minvar re-trains", "status": "not_run", "reason": "historical raw results used only as preserved reference"},
            {"item": "run_event_scenarios full evidence", "status": "run", "reason": "executed as part of events01 fixture generation (see fixtures.events01_evidence)"},
        ],
        "notes": [
            "The clean directory was populated from a source snapshot at git commit " + str(sinfo.get("git_commit", "unknown")) + " (git_dirty=" + str(sinfo.get("git_dirty", "unknown")) + ", " + str(sinfo.get("source_files", "?")) + " files), NOT from a git clone. It has no .git. Consequently run manifests record git.commit=unavailable and git.dirty=false by code fallback; code_fingerprint is " + str(env.get("code_fingerprint")) + " (hashes quantlab/**/*.py and configs/*.toml only).",
            "Fixture metadata manifests embed timestamps/absolute paths and a derived hash chain, so their byte hashes differ from the main repo; all fixture data tables are compared byte-for-byte. Historical locks are never rewritten.",
            "The freeze id for this clean reproduction is " + FREEZE_ID + ". Baseline/historical runs and freezes in the main repository are preserved untouched; comparison.pairs documents exact vs documented-equivalent differences.",
            "All conclusions come from actual executions recorded in command_logs/ and the run directories inside the clean directory; no fabricated numbers. Unrun items are explicitly listed as not_run.",
            "Pip installed " + str((prepare.get("lock_check") or {}).get("lock_entries", "?")) + " locked distributions from requirements.lock without modification; pip check reports no broken requirements. requirements.lock begins with a UTF-8 BOM; parsers must handle it (the script reads utf-8-sig).",
            "v1/v2 protocol locks bind older code/results and are never rewritten. " + ("This clean run uses rework code whose fingerprint differs from the v2 lock (6db2be67...); the old lock mismatch at snapshot capture is recorded as expected historical drift, not as a validation of the new code." if v2_lock_historical_only else "Snapshot capture matched the v2 lock."),
        ],
        "report": report_info,
        "evidence_files": evidence_files,
    }
    write_json(evidence_dir / "clean_env_manifest.json", manifest)
    print(json.dumps({"manifest": (evidence_dir / "clean_env_manifest.json").as_posix(), "n_evidence_files": len(evidence_files), "tests_totals": (tests.get("totals") or {}), "compare_pairs": [p.get("pair") for p in compare.get("pairs", [])], "protocol_lock_all_passed": (protocol_check or {}).get("all_passed"), "v2_seed_all_required_equal": (v2seed or {}).get("all_required_equal")}, ensure_ascii=False))
    return 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Clean-environment baseline reproduction/verification for QuantLab (synthetic only).", formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)
    for name, func, help_text in (
        ("snapshot", cmd_snapshot, "capture current working tree into a source snapshot + manifest"),
        ("prepare", cmd_prepare, "validate snapshot copy, create venv, install requirements.lock"),
        ("fixtures", cmd_fixtures, "generate sim42, sim300, events01 fixtures; restore sim42 views"),
        ("runs", cmd_runs, "smoke, demo, dev -> freeze -> final and verifications"),
        ("tests", cmd_tests, "run full pytest and save JUnit + skip reasons"),
        ("compare", cmd_compare, "reconcile clean runs against preserved baseline runs"),
        ("protocol", cmd_protocol, "verify the v2 protocol lock inside the clean environment"),
        ("manifest", cmd_manifest, "build clean_env_manifest.json"),
    ):
        sp = sub.add_parser(name, help=help_text)
        add_common(sp)
        if name == "snapshot":
            sp.add_argument("--allow-v2-lock-drift", action="store_true", help="v2.1 rework: record mismatch against the historical v2 protocol lock as expected drift instead of failing the snapshot")
        sp.set_defaults(func=func)
    sp = sub.add_parser("all", help="prepare -> fixtures -> runs -> tests -> compare -> manifest")
    add_common(sp)
    sp.set_defaults(func=None)
    sp = sub.add_parser("v2seed", help="reproduce one formal v2 seed in the clean env and compare with main raw")
    add_common(sp)
    sp.add_argument("--seed", type=int, default=3101)
    sp.add_argument("--scenario", default="null")
    sp.add_argument("--protocol", default="configs/synthetic_v2.json")
    sp.add_argument("--v2-out-dir", default="")
    sp.add_argument("--main-raw", default="")
    sp.set_defaults(func=cmd_v2seed)
    return p


def main(argv: list[str] | None = None) -> int:
    global FREEZE_ID
    parser = build_parser()
    args = parser.parse_args(argv)
    FREEZE_ID = str(args.freeze_id)
    try:
        if args.command == "all":
            for func in (cmd_prepare, cmd_fixtures, cmd_runs, cmd_tests, cmd_compare, cmd_manifest):
                rc = int(func(args) or 0)
                if rc != 0:
                    print("stopping after failed step: " + func.__name__, file=sys.stderr)
                    return rc
            return 0
        return int(args.func(args) or 0)
    except StepError as exc:
        print("ERROR: " + str(exc), file=sys.stderr)
        return 2
    except Exception as exc:
        import traceback
        traceback.print_exc()
        print("ERROR: " + type(exc).__name__ + ": " + str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
