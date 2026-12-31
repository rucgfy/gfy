"""Build an inventory / hash manifest for synthetic v2 runs and evidence."""
from __future__ import annotations
import hashlib
import json
from pathlib import Path
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "reports" / "synthetic_v2" / "tables"


def sha(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def tree_hash(files: list[Path], base: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(files, key=lambda x: x.relative_to(base).as_posix()):
        rel = p.relative_to(base).as_posix()
        h.update(rel.encode("utf-8"))
        h.update(b"\0")
        h.update(sha(p).encode("ascii"))
        h.update(b"\n")
    return h.hexdigest()


def describe_dir(rel: str, kind: str, rows: list[dict]) -> None:
    d = ROOT / rel
    if not d.exists():
        rows.append({"kind": kind, "path": rel, "exists": False, "n_files": 0, "bytes": 0, "manifest_sha256": None, "run_manifest_sha256": None, "run_status_sha256": None, "raw_manifest_sha256": None, "raw_files": 0})
        return
    files = [p for p in d.rglob("*") if p.is_file()]
    raw_files = sorted((d / "raw").glob("*.json")) if (d / "raw").exists() else []
    raw_hash = None
    if raw_files:
        h = hashlib.sha256()
        for p in raw_files:
            h.update(p.name.encode("utf-8")); h.update(b"\0"); h.update(sha(p).encode("ascii")); h.update(b"\n")
        raw_hash = h.hexdigest()
    rows.append({
        "kind": kind,
        "path": rel,
        "exists": True,
        "n_files": len(files),
        "bytes": sum(p.stat().st_size for p in files),
        "manifest_sha256": tree_hash(files, d),
        "run_manifest_sha256": sha(d / "run_manifest.json") if (d / "run_manifest.json").exists() else None,
        "run_status_sha256": sha(d / "run_status.json") if (d / "run_status.json").exists() else None,
        "raw_manifest_sha256": raw_hash,
        "raw_files": len(raw_files),
    })


def main() -> int:
    rows: list[dict] = []
    runs = [
        "runs/demo-clean-01", "runs/s1.5-dev-01", "runs/s1.5-final-01",
        "runs/phase2_calibration/raw", "runs/phase2_minvar/raw",
        "runs/synthetic_v2/probe_alpha", "runs/synthetic_v2/v1_equiv_seed1001",
        "runs/synthetic_v2/smoke_v2", "runs/synthetic_v2/pilot_3001_3010_v1",
        "runs/synthetic_v2/cache_safety_demo", "runs/synthetic_v2/reference_null_4001_4200_v1",
        "runs/synthetic_v2/formal_3101_3200_v1", "runs/synthetic_v2/p1_3_accounts",
        "runs/synthetic_v2/section4", "runs/synthetic_v2/p2_price_precision",
        "runs/synthetic_v2/p2_event_fixture", "runs/synthetic_v2/p2_turnover",
    ]
    for rel in runs:
        kind = "v1_run" if "phase2" in rel or "s1.5" in rel or "demo-clean" in rel else "v2_run"
        describe_dir(rel, kind, rows)
    for rel, kind in [
        ("reports/synthetic_v2/tables", "report_tables"),
        ("reports/synthetic_v2/figures", "report_figures"),
        ("reports/synthetic_v2/baseline", "baseline_evidence"),
        ("reports/synthetic_v2/final_clean_env", "final_clean_env_evidence"),
    ]:
        describe_dir(rel, kind, rows)
    for rel, kind in [
        ("configs/synthetic_v2.json", "protocol"),
        ("configs/synthetic_v2_pilot.json", "protocol_pilot"),
        ("configs/demo.toml", "config"),
        ("docs/SYNTHETIC_V2_PROTOCOL.md", "protocol_doc"),
        ("reports/synthetic_v2_protocol_lock.json", "protocol_lock"),
        ("freezes/synthetic_v2-protocol.json", "protocol_lock_freeze_copy"),
        ("requirements.lock", "dependencies"),
    ]:
        p = ROOT / rel
        rows.append({"kind": kind, "path": rel, "exists": p.exists(), "n_files": 1 if p.exists() else 0, "bytes": p.stat().st_size if p.exists() else 0, "manifest_sha256": sha(p) if p.exists() else None, "run_manifest_sha256": None, "run_status_sha256": None, "raw_manifest_sha256": None, "raw_files": 0})
    df = pd.DataFrame(rows)
    OUT.mkdir(parents=True, exist_ok=True)
    dest = OUT / "synthetic_v2_inventory.csv"
    df.to_csv(dest, index=False)
    (OUT / "synthetic_v2_inventory.json").write_text(df.to_json(orient="records", indent=2, force_ascii=False) + "\n", encoding="utf-8")
    print(df[["kind", "path", "n_files", "bytes", "raw_files", "manifest_sha256"]].to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
