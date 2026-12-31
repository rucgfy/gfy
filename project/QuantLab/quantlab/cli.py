"""Command line entry point for QuantLab.

Exit codes follow the taskbook:
    0 success; 2 input/permission gap; 3 invalid data; 4 test/internal failure.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import sys
import traceback
from pathlib import Path

from .artifacts import PROJECT_ROOT, environment_info, git_info, utc_now_iso
from .config import load_config
from .errors import InputError, QuantLabError


def _repo() -> Path:
    return PROJECT_ROOT


def _dependency_status() -> dict[str, bool]:
    packages = [
        "numpy",
        "pandas",
        "scipy",
        "pyarrow",
        "duckdb",
        "sklearn",
        "lightgbm",
        "matplotlib",
        "plotly",
        "streamlit",
        "pytest",
    ]
    return {p: importlib.util.find_spec(p) is not None for p in packages}


def _writable(path: Path) -> bool:
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / ".write_probe"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        return True
    except Exception:
        return False


def _data_sources() -> dict:
    root = _repo()
    return {
        "raw_synthetic": sorted(p.name for p in (root / "data/raw/synthetic").glob("*") if p.is_dir())
        if (root / "data/raw/synthetic").exists()
        else [],
        "raw_local": sorted(p.name for p in (root / "data/raw/local").glob("*") if p.is_dir())
        if (root / "data/raw/local").exists()
        else [],
        "processed": sorted(
            f"{p.parent.name}/{p.name}"
            for p in (root / "data/processed").glob("*/*")
            if p.is_dir() and p.parent.name != "synthetic" or False
        )
        if (root / "data/processed").exists()
        else [],
        "baostock_installed": importlib.util.find_spec("baostock") is not None,
        "akshare_installed": importlib.util.find_spec("akshare") is not None,
        "tushare_token_present": bool(os.environ.get("TUSHARE_TOKEN")),
        "wind_env_present": any(k.upper().startswith("WIND") for k in os.environ),
    }


def cmd_doctor(args: argparse.Namespace) -> int:
    deps = _dependency_status()
    required = [k for k in deps if k != "streamlit"]  # streamlit checked separately as dashboard dep
    status = {
        "timestamp": utc_now_iso(),
        "environment": environment_info(),
        "git": git_info(),
        "dependencies": deps,
        "all_required_dependencies_importable": all(deps[k] for k in ["numpy", "pandas", "scipy", "pyarrow", "duckdb", "sklearn", "lightgbm", "matplotlib", "pytest"]),
        "directories": {
            name: {
                "path": str(_repo() / name),
                "exists": (_repo() / name).exists(),
                "writable": _writable(_repo() / name),
            }
            for name in ["quantlab", "configs", "tests", "data", "runs", "reports"]
        },
        "data_sources": _data_sources(),
        "configs": sorted(p.name for p in (_repo() / "configs").glob("*.toml")) if (_repo() / "configs").exists() else [],
    }
    print(json.dumps(status, ensure_ascii=False, indent=2, default=str))
    ok = status["all_required_dependencies_importable"] and all(v["writable"] for v in status["directories"].values())
    return 0 if ok else 4


def cmd_fixture(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    from .data.fixture import generate_fixture
    from .data.ingest import ingest_snapshot

    raw_dir = generate_fixture(cfg, args.snapshot)
    ingest_snapshot("synthetic", args.snapshot)
    print(f"fixture ready: {raw_dir}")
    return 0


def cmd_fetch(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    from .data.providers import fetch_snapshot

    out = fetch_snapshot(source=args.source, snapshot=args.snapshot, config=cfg, start=args.start, end=args.end)
    print(json.dumps(out, ensure_ascii=False, indent=2, default=str))
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    from . import pipeline

    result = pipeline.run(
        stage=args.stage,
        config=cfg,
        source=args.source,
        snapshot=args.snapshot,
        run_id=args.run_id,
        signal=args.signal,
        history=args.history,
        freeze_id=args.freeze_id,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    return 0


def cmd_freeze(args: argparse.Namespace) -> int:
    from . import pipeline

    result = pipeline.freeze(run_id=args.run_id, freeze_id=args.freeze_id)
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    from .reporting.verify import verify_run

    result = verify_run(args.run_id, compare_run_id=args.compare)
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    return 0 if result.get("passed") else 4


def cmd_freeze_check(args: argparse.Namespace) -> int:
    from .freeze_guard import validate_freeze

    cfg = load_config(args.config) if args.config else None
    result = validate_freeze(
        args.freeze_id,
        config=cfg,
        source=args.source,
        snapshot=args.snapshot,
        history=args.history,
        require_history=args.require_history,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="python -m quantlab",
        description="QuantLab: synthetic-first reproducible A-share factor research engineering.",
    )
    p.add_argument("--version", action="version", version="quantlab 0.1.0")
    sub = p.add_subparsers(dest="command", required=True)

    sp = sub.add_parser("doctor", help="inspect environment, dependencies, directories and data sources")
    sp.set_defaults(func=cmd_doctor)

    sp = sub.add_parser("fixture", help="generate a deterministic synthetic snapshot")
    sp.add_argument("--config", required=True)
    sp.add_argument("--snapshot", required=True)
    sp.set_defaults(func=cmd_fixture)

    sp = sub.add_parser("fetch", help="import or fetch a local/authorized real-data snapshot")
    sp.add_argument("--source", default="auto")
    sp.add_argument("--config", required=True)
    sp.add_argument("--start", default=None)
    sp.add_argument("--end", default=None)
    sp.add_argument("--snapshot", required=True)
    sp.set_defaults(func=cmd_fetch)

    sp = sub.add_parser("run", help="run smoke, dev, demo or final stage")
    sp.add_argument("--stage", required=True, choices=["smoke", "dev", "demo", "final"])
    sp.add_argument("--config", required=True)
    sp.add_argument("--source", required=True, choices=["synthetic", "real"])
    sp.add_argument("--snapshot", required=True)
    sp.add_argument("--run-id", required=True)
    sp.add_argument("--signal", default=None, help="YYYY-MM-DD, required for smoke")
    sp.add_argument("--history", default=None, help="development snapshot id for final stage")
    sp.add_argument("--freeze-id", default=None, help="required for final stage")
    sp.set_defaults(func=cmd_run)

    sp = sub.add_parser("freeze", help="freeze verified dev artifacts into a lock record")
    sp.add_argument("--run-id", required=True)
    sp.add_argument("--freeze-id", required=True)
    sp.set_defaults(func=cmd_freeze)

    sp = sub.add_parser("verify", help="independently verify a run and optionally compare reproducible runs")
    sp.add_argument("--run-id", required=True)
    sp.add_argument("--compare", default=None)
    sp.set_defaults(func=cmd_verify)

    sp = sub.add_parser("freeze-check", help="validate a freeze record against its dev run and the current code/config")
    sp.add_argument("--freeze-id", required=True)
    sp.add_argument("--config", default=None)
    sp.add_argument("--source", default=None)
    sp.add_argument("--snapshot", default=None)
    sp.add_argument("--history", default=None)
    sp.add_argument("--require-history", action="store_true")
    sp.set_defaults(func=cmd_freeze_check)

    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args) or 0)
    except QuantLabError as exc:
        print(f"ERROR [{exc.kind}]: {exc}", file=sys.stderr)
        return exc.exit_code
    except KeyboardInterrupt:
        print("Interrupted.", file=sys.stderr)
        return 4
    except Exception as exc:  # internal logic failure
        print(f"ERROR [internal]: {type(exc).__name__}: {exc}", file=sys.stderr)
        traceback.print_exc()
        return 4


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
