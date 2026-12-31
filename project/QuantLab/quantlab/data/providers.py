"""Data-source availability and fetch helpers.

The synthetic fixture is fully local.  Real-data acquisition (BaoStock, Tushare,
Wind/CSMAR/RESSET exports, ...) belongs to the real-data branch and is
deliberately **not** implemented here beyond availability probing and gap
reporting.  This module never fabricates real data and never falls back to
synthetic data when a real source is requested.
"""

from __future__ import annotations

import importlib.util
import os
import re
from pathlib import Path
from typing import Any, Mapping

from ..artifacts import PROJECT_ROOT, utc_now_iso
from ..errors import InputError
from .validate import CORE_TABLES, OPTIONAL_TABLES, TABLE_ORDER

KNOWN_SOURCES: tuple[str, ...] = (
    "synthetic",
    "local",
    "real",
    "auto",
    "baostock",
    "tushare",
    "akshare",
    "wind",
    "csmar",
    "resset",
)
OPTIONAL_ONLINE_PROVIDERS: tuple[str, ...] = ("baostock", "tushare", "akshare", "wind", "csmar", "resset")
_SAFE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_REQUIRED_CSVS: tuple[str, ...] = tuple(f"{t}.csv" for t in TABLE_ORDER)


def _root(root: Path | str | None = None) -> Path:
    return Path(root).resolve() if root is not None else PROJECT_ROOT


def _snapshot_token(snapshot: str) -> str:
    token = str(snapshot).strip()
    if not token or token in {".", ".."} or ".." in token or not _SAFE_RE.match(token):
        raise InputError(f"invalid snapshot name: {snapshot!r}")
    return token


def _existing_snapshots(base: Path) -> list[str]:
    if not base.is_dir():
        return []
    return sorted(p.name for p in base.iterdir() if p.is_dir())


def _installed(package: str) -> bool:
    try:
        return importlib.util.find_spec(package) is not None
    except Exception:  # pragma: no cover - defensive
        return False


def availability(root: Path | str | None = None) -> dict[str, Any]:
    """Report available data sources and importable optional providers (JSON-friendly, offline)."""

    root_path = _root(root)
    raw_root = root_path / "data" / "raw"
    raw_synthetic = raw_root / "synthetic"
    raw_local = raw_root / "local"
    raw_real = raw_root / "real"
    installed = {pkg: _installed(pkg) for pkg in OPTIONAL_ONLINE_PROVIDERS}
    token_present = bool(os.environ.get("TUSHARE_TOKEN"))
    wind_env = sorted(k for k in os.environ if k.upper().startswith("WIND"))
    return {
        "schema_version": 1,
        "checked_at": utc_now_iso(),
        "synthetic": {
            "available": True,
            "kind": "synthetic",
            "snapshots": _existing_snapshots(raw_synthetic),
            "note": "offline deterministic fixture; generate with `python -m quantlab fixture --config configs/demo.toml --snapshot sim42`",
            "is_real_data": False,
        },
        "local": {
            "available": True,
            "kind": "authorized local export",
            "snapshots": _existing_snapshots(raw_local),
            "raw_dir": str(raw_local),
            "required_files": list(_REQUIRED_CSVS),
            "note": "place UTF-8 normalized CSVs under data/raw/local/<snapshot>/ (core: calendar, members, bars)",
            "is_real_data": True,
        },
        "real": {
            "available": True,
            "kind": "real-data branch namespace",
            "snapshots": _existing_snapshots(raw_real),
            "raw_dir": str(raw_real),
            "is_real_data": True,
        },
        "online_providers": {
            pkg: {
                "installed": installed[pkg],
                "adapter_implemented": False,
                "note": "real-data acquisition is handled by the real-data branch; no network calls are made here",
            }
            for pkg in OPTIONAL_ONLINE_PROVIDERS
        },
        "environment": {
            "tushare_token_present": token_present,
            "wind_environment_variables": wind_env,
        },
        "real_data_ready": bool(_existing_snapshots(raw_local) or _existing_snapshots(raw_real)),
        "fallback_to_synthetic_allowed": False,
    }


# Alias used by CLI/doctor style callers.
probe_sources = availability


def _fixture_config(root_path: Path, snapshot: str, config: Mapping[str, Any] | None) -> dict[str, Any]:
    if config is not None:
        return dict(config)
    from ..config import load_config

    env = os.environ.get("QUANTLAB_FIXTURE_CONFIG")
    candidates: list[Path] = []
    if env:
        candidates.append(Path(env))
    candidates.extend(
        [
            root_path / "configs" / f"{snapshot}.toml",
            root_path / "configs" / "demo.toml",
            root_path / "configs" / "base.toml",
        ]
    )
    for cand in candidates:
        if cand.exists():
            return load_config(cand)
    raise InputError(
        f"no fixture config found for synthetic snapshot {snapshot!r}; pass config=... or set QUANTLAB_FIXTURE_CONFIG"
    )


def _gap_report(raw_dir: Path) -> dict[str, Any]:
    present = [p.name for p in sorted(raw_dir.glob("*.csv"))] if raw_dir.is_dir() else []
    missing = [f"{t}.csv" for t in TABLE_ORDER if not (raw_dir / f"{t}.csv").exists()]
    missing_core = [f"{t}.csv" for t in CORE_TABLES if not (raw_dir / f"{t}.csv").exists()]
    missing_optional = [f"{t}.csv" for t in OPTIONAL_TABLES if not (raw_dir / f"{t}.csv").exists()]
    return {
        "present_files": present,
        "missing_files": missing,
        "missing_core_files": missing_core,
        "missing_optional_files": missing_optional,
        "complete": len(missing_core) == 0,
    }


def fetch_snapshot(
    source: str = "auto",
    snapshot: str = "",
    root: Path | str | None = None,
    config: Mapping[str, Any] | None = None,
    start: str | None = None,
    end: str | None = None,
) -> dict[str, Any]:
    """Prepare/probe a raw snapshot and return a JSON-serializable gap report.

    * ``synthetic``: generate the deterministic raw fixture if missing (does not
      itself write processed Parquet; ``ingest_snapshot`` / ``load_snapshot`` do).
    * ``local`` / ``real``: inspect ``data/raw/local/<snapshot>`` or
      ``data/raw/real/<snapshot>`` and list missing required files.  Nothing is
      downloaded and no substitute data is created.
    * ``auto``: resolve to an existing local/real raw snapshot; otherwise return
      ``status="unavailable"`` with the gap list.  Never falls back to synthetic.
    * named online providers (baostock/tushare/...): report that the real-data
      adapter belongs to the real-data branch; no network calls are made.
    """

    src = str(source or "auto").strip().lower()
    if src not in KNOWN_SOURCES:
        raise InputError(f"unknown data source {source!r}; expected one of {sorted(KNOWN_SOURCES)}")
    snap = _snapshot_token(snapshot)
    root_path = _root(root)
    base: dict[str, Any] = {
        "source": src,
        "snapshot": snap,
        "start": start,
        "end": end,
        "fallback_to_synthetic_used": False,
    }

    if src == "synthetic":
        from .fixture import generate_fixture
        from .ingest import raw_snapshot_dir

        raw = raw_snapshot_dir("synthetic", snap, root_path)
        generated = False
        if not raw.is_dir():
            cfg = _fixture_config(root_path, snap, config)
            generate_fixture(cfg, snap, root=root_path)
            generated = True
        gaps = _gap_report(raw)
        base.update(
            {
                "status": "ready" if gaps["complete"] else "incomplete",
                "raw_dir": str(raw),
                "generated": generated,
                "requires_ingest": True,
                "next_command": f"python -m quantlab fixture --config configs/demo.toml --snapshot {snap}",
                "is_synthetic": True,
                "note": "synthetic fixture is an engineering test path, not real-market evidence",
                **gaps,
            }
        )
        if start or end:
            base["range_note"] = "synthetic calendar is derived from config warmup_start/data_end; start/end are informational"
        return base

    if src in {"local", "real", "auto"}:
        from .ingest import raw_snapshot_dir

        candidates: list[str]
        if src == "auto":
            candidates = ["local", "real"]
        else:
            candidates = [src]
        chosen: str | None = None
        raw = None
        for cand in candidates:
            cand_dir = raw_snapshot_dir(cand, snap, root_path)
            if cand_dir.is_dir():
                chosen = cand
                raw = cand_dir
                break
        if raw is None:
            first = raw_snapshot_dir(candidates[0], snap, root_path)
            base.update(
                {
                    "status": "unavailable",
                    "raw_dir": str(first),
                    "missing_files": list(_REQUIRED_CSVS),
                    "missing_core_files": [f"{t}.csv" for t in CORE_TABLES],
                    "missing_optional_files": [f"{t}.csv" for t in OPTIONAL_TABLES],
                    "present_files": [],
                    "complete": False,
                    "next_command": (
                        "place authorized normalized CSVs in data/raw/local/{snap}/ "
                        "(or data/raw/real/{snap}/) and rerun; synthetic is never substituted for real data"
                    ).format(snap=snap),
                    "note": "no authorized real snapshot found (offline probe; nothing was downloaded)",
                    "is_synthetic": False,
                }
            )
            base["resolved_source"] = None
            return base
        gaps = _gap_report(raw)
        base.update(
            {
                "status": "ready" if gaps["complete"] else "incomplete",
                "resolved_source": chosen,
                "raw_dir": str(raw),
                "generated": False,
                "requires_ingest": True,
                "next_command": f"python -m quantlab run --stage smoke --source {chosen} --snapshot {snap} --config configs/base.toml --signal 2024-01-31 --run-id real-smoke",
                "is_synthetic": False,
                **gaps,
            }
        )
        return base

    # Named online providers: probe only, never network, never fabricate.
    installed = _installed(src)
    base.update(
        {
            "status": "not_implemented",
            "installed": installed,
            "raw_dir": None,
            "complete": False,
            "missing_files": list(_REQUIRED_CSVS),
            "is_synthetic": False,
            "note": (
                f"{src} online acquisition is not implemented in the v1 data layer; "
                "use an authorized export under data/raw/local/<snapshot>/ (or data/raw/real/<snapshot>/) "
                "and ingest that snapshot instead"
            ),
        }
    )
    return base


__all__ = ["KNOWN_SOURCES", "availability", "probe_sources", "fetch_snapshot"]
