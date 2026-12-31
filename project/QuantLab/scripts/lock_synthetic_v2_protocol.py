"""Lock the synthetic v2 formal protocol (and configs/code fingerprints).

The lock is written before any formal (3101-3200) or reference (4001-4200)
seed is run.  Existing lock files are never overwritten with different content.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from quantlab.artifacts import code_fingerprint, sha256_file, utc_now_iso, write_json  # noqa: E402
from quantlab.experiments.synthetic_v2 import load_protocol, protocol_conditions, select_conditions  # noqa: E402

LOCK_SCHEMA = 1


def _lock_files() -> list[str]:
    files = sorted(p.relative_to(ROOT).as_posix() for p in (ROOT / "quantlab").rglob("*.py") if "__pycache__" not in p.parts)
    files += sorted(p.relative_to(ROOT).as_posix() for p in (ROOT / "configs").glob("*.toml"))
    files += [
        "configs/synthetic_v2.json",
        "configs/synthetic_v2_pilot.json",
        "docs/SYNTHETIC_V2_PROTOCOL.md",
        "requirements.lock",
        "requirements.in",
    ]
    for name in [
        "tests/test_synthetic_v2_cache.py",
        "tests/test_interaction_feature.py",
        "tests/test_c2_ridge.py",
        "tests/test_net_return_stats.py",
        "tests/test_account_lot_decomposition.py",
        "tests/test_supplementary_analyses.py",
        "scripts/build_synthetic_v2_protocol.py",
        "scripts/lock_synthetic_v2_protocol.py",
    ]:
        files.append(name)
    out = []
    for rel in sorted(set(files)):
        if (ROOT / rel).exists():
            out.append(rel)
    return out


def build_lock(protocol_path: Path, config_path: Path, pilot_dir: str | None, pilot_summary: str | None) -> dict:
    protocol, protocol_sha, proto_p = load_protocol(protocol_path)
    if protocol.get("status") != "locked_before_formal_evaluation":
        raise SystemExit("protocol status must be locked_before_formal_evaluation")
    fp = code_fingerprint()
    if protocol.get("code_fingerprint") != fp:
        raise SystemExit(f"protocol.code_fingerprint {protocol.get('code_fingerprint')!r} != current {fp!r}")
    cfg_p = Path(config_path) if Path(config_path).is_absolute() else ROOT / config_path
    lock = {
        "schema_version": LOCK_SCHEMA,
        "locked_utc": utc_now_iso(),
        "protocol_version": protocol.get("version"),
        "protocol_path": str(proto_p.relative_to(ROOT).as_posix()) if str(proto_p).startswith(str(ROOT)) else str(proto_p),
        "protocol_sha256": protocol_sha,
        "config_path": "configs/demo.toml",
        "config_sha256": sha256_file(cfg_p),
        "code_fingerprint": fp,
        "seeds": protocol.get("seeds"),
        "conditions": protocol_conditions(protocol),
        "reference_condition": protocol.get("reference_condition"),
        "strength_grid": protocol.get("strength_grid"),
        "file_sha256": {rel: sha256_file(ROOT / rel) for rel in _lock_files()},
        "notes": [
            "Locked before any formal seed 3101-3200 or independent reference seed 4001-4200 is run.",
            "If any DGP, strength, endpoint, block length or code changes, create a new protocol version and fresh seeds.",
            "Legacy v1 lock reports/phase2_protocol_lock.json is kept untouched and remains the authority for v1 runs.",
        ],
    }
    if pilot_dir:
        pd = Path(pilot_dir) if Path(pilot_dir).is_absolute() else ROOT / pilot_dir
        mp = pd / "run_manifest.json"
        if mp.exists():
            lock["pilot_evidence"] = {"run_dir": str(pd.relative_to(ROOT).as_posix()) if str(pd).startswith(str(ROOT)) else str(pd), "run_manifest_sha256": sha256_file(mp)}
    if pilot_summary:
        ps = Path(pilot_summary) if Path(pilot_summary).is_absolute() else ROOT / pilot_summary
        if ps.exists():
            lock.setdefault("pilot_evidence", {})["summary_file"] = str(ps.relative_to(ROOT).as_posix()) if str(ps).startswith(str(ROOT)) else str(ps)
            lock["pilot_evidence"]["summary_sha256"] = sha256_file(ps)
    return lock


def _write_once(path: Path, lock: dict) -> str:
    if path.exists():
        old = json.loads(path.read_text(encoding="utf-8"))
        same = old.get("protocol_sha256") == lock["protocol_sha256"] and old.get("code_fingerprint") == lock["code_fingerprint"] and old.get("file_sha256") == lock["file_sha256"]
        if not same:
            raise SystemExit(f"existing lock differs; refusing to overwrite: {path}")
        return "exists_same"
    path.parent.mkdir(parents=True, exist_ok=True)
    write_json(path, lock)
    return "written"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--protocol", default="configs/synthetic_v2.json")
    ap.add_argument("--config", default="configs/demo.toml")
    ap.add_argument("--out", default="reports/synthetic_v2_protocol_lock.json")
    ap.add_argument("--freeze-copy", default="freezes/synthetic_v2-protocol.json")
    ap.add_argument("--pilot-dir", default=None)
    ap.add_argument("--pilot-summary", default=None)
    args = ap.parse_args()
    lock = build_lock(Path(args.protocol), Path(args.config), args.pilot_dir, args.pilot_summary)
    statuses = {}
    for out in (args.out, args.freeze_copy):
        if out:
            statuses[out] = _write_once(ROOT / out, lock)
    print(json.dumps({"statuses": statuses, "protocol_sha256": lock["protocol_sha256"], "code_fingerprint": lock["code_fingerprint"], "n_files": len(lock["file_sha256"])}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
