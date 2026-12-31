"""Snapshot ingestion, point-in-time cutoff loading and DuckDB view registration.

Flow
----
``ingest_snapshot(source, snapshot)``
    1. Read raw CSVs from ``data/raw/{source}/{snapshot}/`` (UTF-8, string codes
       preserved, dates parsed, timezone-aware ``available_at``).
    2. Validate them with :func:`quantlab.data.validate.validate_tables`.
    3. Write sorted Parquet tables, ``quality.json`` and ``manifest.json``
       (input/output SHA-256, row counts, validation summary) to
       ``data/processed/{source}/{snapshot}/``.
    4. (Re)create same-named DuckDB views in ``data/database/research.duckdb``.

``load_snapshot(source, snapshot, date_cutoff=None)``
    Auto-ingests when processed output is missing/stale (and auto-generates a
    synthetic fixture when its raw files are missing), then returns all eight
    normalized tables as ``dict[str, DataFrame]``.  ``date_cutoff`` is applied
    so that no table exposes information after the cutoff day.
"""

from __future__ import annotations

import json
import logging
import os
import re
from datetime import timedelta
from pathlib import Path
from typing import Any, Mapping

import numpy as np
import pandas as pd

from ..artifacts import PROJECT_ROOT, sha256_file, utc_now_iso, write_json
from ..errors import DataValidationError, InputError, QuantLabError
from .validate import (
    BOOL_COLUMNS,
    CORE_TABLES,
    DATE_COLUMNS,
    FLOAT_COLUMNS,
    INT_COLUMNS,
    OPTIONAL_TABLES,
    PRIMARY_KEYS,
    SCHEMAS,
    TABLE_ORDER,
    TZ_COLUMNS,
    empty_table,
    validate_tables,
)

LOGGER = logging.getLogger(__name__)

INGEST_VERSION = "1.0"
SAFE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_MISSING_NA = ["", "NA", "N/A", "NaN", "nan", "null", "NULL", "None", "none", "<NA>"]
_OFFSET_RE = r"(?:Z|[+-]\d{2}:?\d{2})$"


# ---------------------------------------------------------------------------
# Path helpers
# ---------------------------------------------------------------------------


def _safe_name(value: Any, kind: str) -> str:
    token = str(value).strip()
    if not token or token in {".", ".."} or ".." in token or not SAFE_NAME_RE.match(token):
        raise InputError(f"invalid {kind}: {value!r} (use letters/digits/._- only)")
    return token


def _project_root(root: Path | str | None = None) -> Path:
    return Path(root).resolve() if root is not None else PROJECT_ROOT


def raw_snapshot_dir(source: str, snapshot: str, root: Path | str | None = None) -> Path:
    """Return ``<root>/data/raw/{source}/{snapshot}``."""

    return _project_root(root) / "data" / "raw" / _safe_name(source, "source") / _safe_name(snapshot, "snapshot")


def processed_snapshot_dir(source: str, snapshot: str, root: Path | str | None = None) -> Path:
    """Return ``<root>/data/processed/{source}/{snapshot}``."""

    return _project_root(root) / "data" / "processed" / _safe_name(source, "source") / _safe_name(snapshot, "snapshot")


def database_path(root: Path | str | None = None) -> Path:
    """Return ``<root>/data/database/research.duckdb``."""

    return _project_root(root) / "data" / "database" / "research.duckdb"


def _rel(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except Exception:  # pragma: no cover - path outside root
        return path.as_posix()


def _source_kind(source: str) -> str:
    return "synthetic" if source == "synthetic" else "real"


# ---------------------------------------------------------------------------
# CSV -> normalized DataFrames
# ---------------------------------------------------------------------------


def _read_raw_csv(path: Path) -> pd.DataFrame:
    return pd.read_csv(
        path,
        dtype=str,
        keep_default_na=True,
        na_values=_MISSING_NA,
        encoding="utf-8-sig",
    )


def _strip_strings(s: pd.Series) -> pd.Series:
    return s.astype("string").str.strip()


def _parse_date_series(series: pd.Series, warnings: list[str], label: str) -> pd.Series:
    """Parse a trading-date column to timezone-naive datetime64[ns]."""

    strs = _strip_strings(series)
    nonnull = strs.notna()
    if not nonnull.any():
        return pd.Series(pd.NaT, index=series.index, dtype="datetime64[ns]")
    offset = strs.str.contains(_OFFSET_RE, regex=True, case=False, na=False)
    had_offset = bool(offset[nonnull].any())
    if had_offset:
        parsed = pd.to_datetime(strs, errors="coerce", utc=True).dt.tz_convert("Asia/Shanghai").dt.tz_localize(None)
        if bool(offset[nonnull].all()):
            warnings.append(f"{label}: timezone-aware date string(s) normalized to naive Asia/Shanghai dates")
        else:
            warnings.append(
                f"{label}: mixed timezone-aware/naive date strings; naive values were interpreted as UTC"
            )
    else:
        try:
            parsed = pd.to_datetime(strs, errors="coerce", format="mixed")
        except Exception:  # pragma: no cover - defensive fallback
            parsed = pd.Series(pd.NaT, index=series.index, dtype="datetime64[ns]")
        if not pd.api.types.is_datetime64_any_dtype(parsed):
            parsed = pd.to_datetime(strs, errors="coerce", utc=True).dt.tz_convert("Asia/Shanghai").dt.tz_localize(None)
            warnings.append(f"{label}: ambiguous date strings interpreted as Asia/Shanghai timestamps")
    parsed = pd.Series(parsed, index=series.index)
    if parsed.dtype == object:  # pragma: no cover - all-NaT mixed case
        parsed = pd.to_datetime(parsed, errors="coerce")
    if isinstance(parsed.dtype, pd.DatetimeTZDtype):
        parsed = parsed.dt.tz_convert("Asia/Shanghai").dt.tz_localize(None)
    parsed = parsed.astype("datetime64[ns]")
    # A date column should be a day stamp.  Non-midnight values are normalized
    # (ingest is the normalization boundary; validate warns for raw unnormalized input).
    has_time = parsed.notna() & (parsed != parsed.dt.normalize())
    if has_time.any():
        warnings.append(f"{label}: {int(has_time.sum())} date value(s) had a time component and were normalized to the day")
    return parsed.dt.normalize().astype("datetime64[ns]")


def _parse_available_at(series: pd.Series, warnings: list[str], label: str) -> pd.Series:
    """Parse ``available_at`` to tz-aware Asia/Shanghai timestamps."""

    strs = _strip_strings(series)
    nonnull = strs.notna()
    if not nonnull.any():
        return pd.Series(pd.NaT, index=series.index, dtype="datetime64[ns, Asia/Shanghai]")
    offset = strs.str.contains(_OFFSET_RE, regex=True, case=False, na=False)
    if bool(offset[nonnull].all()):
        parsed = pd.to_datetime(strs, errors="coerce", utc=True).dt.tz_convert("Asia/Shanghai")
    elif not bool(offset[nonnull].any()):
        naive = pd.to_datetime(strs, errors="coerce", format="mixed")
        if isinstance(naive.dtype, pd.DatetimeTZDtype):
            parsed = naive.dt.tz_convert("Asia/Shanghai")
        else:
            parsed = naive.dt.tz_localize("Asia/Shanghai")
        warnings.append(f"{label}: timezone-naive datetime(s) interpreted as Asia/Shanghai local time")
    else:
        parsed = pd.to_datetime(strs, errors="coerce", utc=True).dt.tz_convert("Asia/Shanghai")
        warnings.append(f"{label}: mixed tz-aware/naive datetimes; naive values interpreted as UTC")
    return pd.Series(parsed, index=series.index).astype("datetime64[ns, Asia/Shanghai]")


def _parse_bool_series(series: pd.Series) -> pd.Series:
    s = _strip_strings(series).str.lower()
    true_vals = {"true", "1", "1.0", "yes", "y", "t"}
    false_vals = {"false", "0", "0.0", "no", "n", "f"}
    mapped = s.map({**{k: True for k in true_vals}, **{k: False for k in false_vals}}).astype("boolean")
    if mapped.notna().all():
        return mapped.astype(bool)
    return mapped


def _parse_numeric_series(series: pd.Series, *, int_like: bool = False) -> pd.Series:
    num = pd.to_numeric(series, errors="coerce")
    if int_like and num.notna().all():
        arr = num.astype(float)
        if np.isfinite(arr).all() and (np.mod(arr, 1.0) == 0).all():
            return num.astype("int64")
    return num.astype("float64")


def _parse_string_series(series: pd.Series) -> pd.Series:
    s = series.astype("string").str.strip()
    return s.map(lambda v: None if pd.isna(v) else str(v)).astype(object)


def normalize_table(
    name: str,
    raw: pd.DataFrame,
) -> tuple[pd.DataFrame, list[str], list[str]]:
    """Convert a raw CSV frame into the canonical typed schema for ``name``.

    Returns ``(normalized, warnings, dropped_columns)``.  Missing required
    columns are *not* fabricated: validation reports them as blocking errors.
    Extra columns are dropped and recorded (never used silently).
    """

    if name not in SCHEMAS:
        raise KeyError(f"unknown table {name!r}")
    cols = SCHEMAS[name]
    dropped = [str(c) for c in raw.columns if c not in cols]
    present = [c for c in cols if c in raw.columns]
    out = pd.DataFrame(index=raw.index)
    warnings: list[str] = []

    for c in present:
        s = raw[c]
        if c in DATE_COLUMNS.get(name, ()):
            out[c] = _parse_date_series(s, warnings, f"{name}.{c}")
        elif c in TZ_COLUMNS.get(name, ()):
            out[c] = _parse_available_at(s, warnings, f"{name}.{c}")
        elif c in BOOL_COLUMNS.get(name, ()):
            out[c] = _parse_bool_series(s)
        elif c in INT_COLUMNS.get(name, ()):
            out[c] = _parse_numeric_series(s, int_like=True)
        elif c in FLOAT_COLUMNS.get(name, ()):
            out[c] = _parse_numeric_series(s, int_like=False)
        else:
            out[c] = _parse_string_series(s)

    out = out[[c for c in cols if c in out.columns]]
    return out, warnings, dropped


def _read_raw_tables(raw: Path) -> tuple[dict[str, pd.DataFrame], list[str], list[str], dict[str, list[str]]]:
    """Read all available raw CSVs; materialize empty optional tables when absent."""

    tables: dict[str, pd.DataFrame] = {}
    all_warnings: list[str] = []
    missing_optional: list[str] = []
    dropped: dict[str, list[str]] = {}
    for name in TABLE_ORDER:
        path = raw / f"{name}.csv"
        if not path.exists():
            if name in OPTIONAL_TABLES:
                missing_optional.append(name)
                tables[name] = empty_table(name)
                LOGGER.warning("optional raw file %s is missing; using an empty typed table", path.name)
            # core missing tables are left absent; validation reports them
            continue
        try:
            raw_df = _read_raw_csv(path)
        except Exception as exc:  # noqa: BLE001
            raise DataValidationError(f"cannot read raw CSV {path}: {exc}") from exc
        norm, warnings, drops = normalize_table(name, raw_df)
        tables[name] = norm
        all_warnings.extend(warnings)
        if drops:
            dropped[name] = drops
    return tables, all_warnings, missing_optional, dropped


# ---------------------------------------------------------------------------
# DuckDB views
# ---------------------------------------------------------------------------


def _sql_quote_path(path: Path) -> str:
    return str(path.resolve().as_posix()).replace("'", "''")


def _update_duckdb_views(db_path: Path, parquet_paths: Mapping[str, Path]) -> list[str]:
    """Create/replace same-named views over the processed Parquet files."""

    try:
        import duckdb
    except Exception as exc:  # pragma: no cover - dependency should be installed
        raise QuantLabError(f"duckdb is required to build research.duckdb views: {exc}") from exc

    db_path.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(db_path))
    try:
        for name in TABLE_ORDER:
            if name not in parquet_paths:
                continue
            target = _sql_quote_path(parquet_paths[name])
            # Views resolve an absolute path, so the database stays usable from
            # any working directory.  (DuckDB resolves relative paths against
            # the process cwd, not the database file.)
            con.execute(
                f'CREATE OR REPLACE VIEW "{name}" AS SELECT * FROM read_parquet(\'{target}\')'
            )
        rows = con.execute(
            "SELECT view_name FROM duckdb_views() WHERE NOT internal ORDER BY view_name"
        ).fetchall()
        views = [str(r[0]) for r in rows]
    finally:
        con.close()
    return views


# ---------------------------------------------------------------------------
# Ingest
# ---------------------------------------------------------------------------


def _finalize_frame(name: str, df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    for c in BOOL_COLUMNS.get(name, ()):
        if c in out.columns:
            out[c] = out[c].astype(bool)
    keys = [k for k in PRIMARY_KEYS[name] if k in out.columns]
    if len(keys) == len(PRIMARY_KEYS[name]) and len(out):
        out = out.sort_values(keys, kind="mergesort")
    return out.reset_index(drop=True)[SCHEMAS[name]]


def _annotate_quality(
    quality: dict[str, Any],
    *,
    source: str,
    snapshot: str,
    ok: bool,
    warnings: list[str] | None = None,
    missing_optional: list[str] | None = None,
    dropped: Mapping[str, list[str]] | None = None,
    root: Path,
    raw: Path,
    proc: Path,
) -> dict[str, Any]:
    q = dict(quality)
    q["source"] = source
    q["source_kind"] = _source_kind(source)
    q["is_synthetic"] = _source_kind(source) == "synthetic"
    q["snapshot"] = snapshot
    q["ingest_ok"] = bool(ok)
    q["normalization_warnings"] = list(warnings or [])
    q["missing_optional_files"] = list(missing_optional or [])
    q["dropped_columns"] = {k: list(v) for k, v in (dropped or {}).items()}
    q["raw_dir"] = _rel(raw, root)
    q["processed_dir"] = _rel(proc, root)
    return q


def ingest_snapshot(
    source: str,
    snapshot: str,
    root: Path | str | None = None,
) -> dict[str, Any]:
    """Validate raw CSVs, write processed Parquet/manifests and update DuckDB views.

    Returns a dict with (among others) ``tables`` (name -> DataFrame),
    ``quality``, ``snapshot_dir`` (processed dir), ``raw_dir``, ``manifest``,
    ``table_counts`` and ``duckdb`` (database path).
    """

    src = _safe_name(source, "source")
    snap = _safe_name(snapshot, "snapshot")
    root_path = _project_root(root)
    raw = raw_snapshot_dir(src, snap, root_path)
    proc = processed_snapshot_dir(src, snap, root_path)
    kind = _source_kind(src)

    if not raw.is_dir():
        raise InputError(
            f"raw snapshot not found: {raw}. Generate a synthetic snapshot with "
            f"`python -m quantlab fixture --config configs/demo.toml --snapshot {snap}` "
            "or fetch/localize real input first."
        )
    proc.mkdir(parents=True, exist_ok=True)

    # Hash every raw file that exists (inputs); the CSV subset is what makes
    # processed output stale when raw data changes.
    raw_files = sorted(p for p in raw.iterdir() if p.is_file())
    raw_hashes = {
        p.name: {"sha256": sha256_file(p), "bytes": int(p.stat().st_size)} for p in raw_files
    }
    data_inputs = {k: v for k, v in raw_hashes.items() if k.endswith(".csv")}

    tables, norm_warnings, missing_optional, dropped = _read_raw_tables(raw)

    # ---- validate (raises DataValidationError with attached quality) -----
    try:
        quality = validate_tables(tables, reject_dir=proc)
    except DataValidationError as exc:
        failed_quality = getattr(exc, "quality", None) or {
            "schema_version": 1,
            "ok": False,
            "error_count": 0,
            "warning_count": 0,
            "errors": [{"table": "-", "check": "validation", "message": str(exc)}],
            "warnings": [],
            "checks": [],
            "tables": {},
            "row_counts": {},
        }
        failed_quality = _annotate_quality(
            failed_quality,
            source=src,
            snapshot=snap,
            ok=False,
            warnings=norm_warnings,
            missing_optional=missing_optional,
            dropped=dropped,
            root=root_path,
            raw=raw,
            proc=proc,
        )
        write_json(proc / "quality.json", failed_quality)
        exc.quality = failed_quality  # type: ignore[attr-defined]
        LOGGER.error("ingest failed validation for %s/%s: %s", src, snap, exc)
        raise

    # ---- finalize + write parquet ---------------------------------------
    final_tables: dict[str, pd.DataFrame] = {}
    parquet_paths: dict[str, Path] = {}
    table_manifest: dict[str, Any] = {}
    for name in TABLE_ORDER:
        frame = _finalize_frame(name, tables[name])
        final_tables[name] = frame
        path = proc / f"{name}.parquet"
        frame.to_parquet(path, index=False, engine="pyarrow")
        parquet_paths[name] = path
        table_manifest[name] = {
            "rows": int(len(frame)),
            "columns": list(frame.columns),
            "dtypes": {c: str(frame[c].dtype) for c in frame.columns},
            "parquet": f"{name}.parquet",
            "sha256": sha256_file(path),
            "bytes": int(path.stat().st_size),
        }

    # ---- quality.json (hashed as an output, written before manifest) -----
    quality = _annotate_quality(
        quality,
        source=src,
        snapshot=snap,
        ok=True,
        warnings=norm_warnings,
        missing_optional=missing_optional,
        dropped=dropped,
        root=root_path,
        raw=raw,
        proc=proc,
    )
    quality_path = proc / "quality.json"
    write_json(quality_path, quality)

    # ---- DuckDB views -----------------------------------------------------
    db_path = database_path(root_path)
    views = _update_duckdb_views(db_path, parquet_paths)

    # ---- manifest ----------------------------------------------------------
    raw_manifest_info: dict[str, Any] | None = None
    raw_manifest_path = raw / "_manifest.json"
    if raw_manifest_path.exists():
        try:
            raw_manifest = json.loads(raw_manifest_path.read_text(encoding="utf-8"))
            raw_manifest_info = {
                "sha256": sha256_file(raw_manifest_path),
                "seed": raw_manifest.get("seed"),
                "generated_at": raw_manifest.get("generated_at"),
                "source_kind": raw_manifest.get("source_kind"),
                "generator": raw_manifest.get("generator"),
            }
            if raw_manifest.get("source_kind") == "synthetic" and kind != "synthetic":
                LOGGER.warning(
                    "raw manifest for %s/%s says synthetic but source is %s; keeping raw source declaration",
                    src,
                    snap,
                    src,
                )
        except Exception as exc:  # noqa: BLE001
            LOGGER.warning("could not parse raw manifest %s: %s", raw_manifest_path, exc)

    outputs: dict[str, Any] = {}
    for name in TABLE_ORDER:
        info = table_manifest[name]
        outputs[info["parquet"]] = {"sha256": info["sha256"], "bytes": info["bytes"], "rows": info["rows"]}
    outputs["quality.json"] = {
        "sha256": sha256_file(quality_path),
        "bytes": int(quality_path.stat().st_size),
    }

    manifest: dict[str, Any] = {
        "schema_version": 1,
        "kind": "processed",
        "ingest_version": INGEST_VERSION,
        "source": src,
        "source_kind": kind,
        "is_synthetic": kind == "synthetic",
        "snapshot": snap,
        "created_at": utc_now_iso(),
        "generator": "quantlab.data.ingest",
        "raw_dir": _rel(raw, root_path),
        "processed_dir": _rel(proc, root_path),
        "raw_manifest": raw_manifest_info,
        "data_dictionary": _rel(raw / "_data_dictionary.md", root_path)
        if (raw / "_data_dictionary.md").exists()
        else None,
        "row_counts": {name: int(len(final_tables[name])) for name in TABLE_ORDER},
        "total_rows": int(sum(len(final_tables[name]) for name in TABLE_ORDER)),
        "tables": table_manifest,
        "inputs": raw_hashes,
        "data_inputs": data_inputs,
        "outputs": outputs,
        "duckdb": {
            "path": _rel(db_path, root_path),
            "views": views,
            "view_tables": [v for v in TABLE_ORDER if v in views],
        },
        "validation": {
            "ok": True,
            "error_count": int(quality.get("error_count", 0)),
            "warning_count": int(quality.get("warning_count", 0)),
            "n_checks": int(quality.get("n_checks", 0)),
            "n_checks_passed": int(quality.get("n_checks_passed", 0)),
            "quality_file": "quality.json",
        },
        "normalization_warnings": norm_warnings,
        "missing_optional_files": missing_optional,
        "dropped_columns": dropped,
    }
    write_json(proc / "manifest.json", manifest)

    LOGGER.info(
        "ingested %s/%s: %d rows across %d tables; warnings=%d; views=%s",
        src,
        snap,
        manifest["total_rows"],
        len(TABLE_ORDER),
        quality.get("warning_count", 0),
        ",".join(TABLE_ORDER),
    )

    return {
        "tables": final_tables,
        "quality": quality,
        "manifest": manifest,
        "snapshot_dir": str(proc),
        "raw_dir": str(raw),
        "table_counts": manifest["row_counts"],
        "duckdb": str(db_path),
        "duckdb_views": views,
    }


# ---------------------------------------------------------------------------
# Loading with point-in-time cutoff
# ---------------------------------------------------------------------------


def _parse_cutoff(date_cutoff: Any) -> pd.Timestamp:
    try:
        ts = pd.Timestamp(date_cutoff)
    except Exception as exc:  # noqa: BLE001
        raise InputError(f"invalid date_cutoff: {date_cutoff!r}") from exc
    if pd.isna(ts):
        raise InputError(f"invalid date_cutoff: {date_cutoff!r}")
    if ts.tzinfo is not None:
        ts = ts.tz_convert("Asia/Shanghai").tz_localize(None)
    return ts.normalize()


def _naive_dates(s: pd.Series) -> pd.Series:
    """Return a naive datetime Series view for cutoff filtering."""

    if isinstance(s.dtype, pd.DatetimeTZDtype):
        return s.dt.tz_convert("Asia/Shanghai").dt.tz_localize(None)
    return pd.to_datetime(s, errors="coerce")


def apply_cutoff(tables: Mapping[str, pd.DataFrame], date_cutoff: Any) -> dict[str, pd.DataFrame]:
    """Return copies of all tables truncated to information known by ``date_cutoff``.

    The cutoff is inclusive of the whole cutoff day (Asia/Shanghai):

    * ``calendar`` / ``bars`` / ``security_rules`` / ``exposures`` / ``benchmark``: ``date <= cutoff``.
    * ``members``: rows with ``in_date <= cutoff``; intervals are kept whole
      (left-closed/right-open; a membership that extends past the cutoff stays
      valid through the cutoff day).
    * ``events``: ``effective_date <= cutoff`` AND (``record_date`` is NaT or
      ``record_date <= cutoff``) -- announced and already effective events only.
    * ``fundamentals``: ``available_at`` (Asia/Shanghai) within the cutoff day.
    * ``members_monthly`` (if present): ``signal_date <= cutoff``.
    """

    cutoff_day = _parse_cutoff(date_cutoff)
    cutoff_end = (cutoff_day + timedelta(days=1)).tz_localize("Asia/Shanghai")  # exclusive

    out: dict[str, pd.DataFrame] = {}
    for name, df in tables.items():
        if not isinstance(df, pd.DataFrame):
            out[name] = df
            continue
        frame = df.copy()
        if name == "members":
            if "in_date" in frame.columns:
                mask = _naive_dates(frame["in_date"]) <= cutoff_day
                frame = frame.loc[mask]
        elif name == "events":
            if "effective_date" in frame.columns:
                eff = _naive_dates(frame["effective_date"])
                mask = eff.isna() | (eff <= cutoff_day)
                if "record_date" in frame.columns:
                    rec = _naive_dates(frame["record_date"])
                    mask &= rec.isna() | (rec <= cutoff_day)
                frame = frame.loc[mask]
        elif name == "fundamentals":
            if "available_at" in frame.columns:
                avail = frame["available_at"]
                if not isinstance(avail.dtype, pd.DatetimeTZDtype):
                    avail = pd.to_datetime(avail, errors="coerce").dt.tz_localize("Asia/Shanghai")
                mask = avail < cutoff_end
                frame = frame.loc[mask]
        elif name == "members_monthly":
            if "signal_date" in frame.columns:
                mask = _naive_dates(frame["signal_date"]) <= cutoff_day
                frame = frame.loc[mask]
        elif "date" in frame.columns:
            mask = _naive_dates(frame["date"]) <= cutoff_day
            frame = frame.loc[mask]
        out[name] = frame.reset_index(drop=True)
    return out


def _read_processed(proc: Path) -> dict[str, pd.DataFrame]:
    tables: dict[str, pd.DataFrame] = {}
    for name in TABLE_ORDER:
        path = proc / f"{name}.parquet"
        if not path.exists():
            raise FileNotFoundError(f"processed table missing: {path}")
        tables[name] = pd.read_parquet(path)
    return tables


def _processed_manifest(proc: Path) -> dict[str, Any] | None:
    path = proc / "manifest.json"
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None


def _processed_is_usable(proc: Path) -> bool:
    manifest = _processed_manifest(proc)
    if manifest is None:
        return False
    if not manifest.get("validation", {}).get("ok", False):
        return False
    if not (proc / "quality.json").exists():
        return False
    for name in TABLE_ORDER:
        if not (proc / f"{name}.parquet").exists():
            return False
    return True


def _processed_matches_raw(proc: Path, raw: Path) -> bool:
    manifest = _processed_manifest(proc) or {}
    data_inputs = manifest.get("data_inputs")
    if not isinstance(data_inputs, dict):
        return False
    raw_csv = sorted(f"{t}.csv" for t in TABLE_ORDER if (raw / f"{t}.csv").exists())
    if sorted(data_inputs.keys()) != raw_csv:
        return False
    for fname in raw_csv:
        info = data_inputs.get(fname) or {}
        expected = info.get("sha256")
        if not expected:
            return False
        try:
            if sha256_file(raw / fname) != expected:
                return False
        except OSError:  # pragma: no cover
            return False
    # Also verify the auxiliary inputs (raw manifest / data dictionary) recorded
    # in ``inputs`` so lineage hashes in the processed manifest stay truthful
    # after a raw snapshot is regenerated.
    inputs = manifest.get("inputs")
    if isinstance(inputs, dict):
        for fname, info in inputs.items():
            p = raw / fname
            if not p.exists():
                return False
            expected = info.get("sha256") if isinstance(info, dict) else None
            if expected and sha256_file(p) != expected:
                return False
    return True


def _find_fixture_config(root: Path, snapshot: str) -> dict[str, Any]:
    from ..config import load_config

    env = os.environ.get("QUANTLAB_FIXTURE_CONFIG")
    candidates: list[Path] = []
    if env:
        candidates.append(Path(env))
    candidates.extend(
        [
            root / "configs" / f"{snapshot}.toml",
            root / "configs" / "demo.toml",
            root / "configs" / "base.toml",
        ]
    )
    for cand in candidates:
        if cand.exists():
            return load_config(cand)
    raise InputError(
        f"synthetic raw snapshot {snapshot!r} is missing and no fixture config was found; "
        "call quantlab.data.fixture.generate_fixture(config, snapshot, root=...) first "
        "or set QUANTLAB_FIXTURE_CONFIG"
    )


def load_snapshot(
    source: str,
    snapshot: str,
    date_cutoff: str | Any | None = None,
    root: Path | str | None = None,
    *,
    config: Mapping[str, Any] | None = None,
) -> dict[str, pd.DataFrame]:
    """Load all normalized tables for a snapshot, optionally point-in-time truncated.

    * Processed output is reused when it matches the current raw CSV hashes;
      otherwise it is re-ingested automatically.
    * For ``source="synthetic"`` a missing raw snapshot is generated from
      ``configs/demo.toml`` (or ``config`` / ``QUANTLAB_FIXTURE_CONFIG``).
    * ``date_cutoff`` trims every table that could carry future information
      (see :func:`apply_cutoff`).  No metadata keys are added: the return value
      is a plain ``dict[str, DataFrame]`` with the eight canonical tables.
    """

    src = _safe_name(source, "source")
    snap = _safe_name(snapshot, "snapshot")
    root_path = _project_root(root)
    raw = raw_snapshot_dir(src, snap, root_path)
    proc = processed_snapshot_dir(src, snap, root_path)

    need_ingest = True
    if _processed_is_usable(proc):
        if raw.is_dir():
            need_ingest = not _processed_matches_raw(proc, raw)
        else:
            # Trust an existing validated processed snapshot when raw was archived.
            need_ingest = False

    if need_ingest:
        if not raw.is_dir():
            if src == "synthetic":
                from .fixture import generate_fixture

                cfg = dict(config) if config is not None else _find_fixture_config(root_path, snap)
                LOGGER.info("raw synthetic snapshot %s missing; generating from config", snap)
                generate_fixture(cfg, snap, root=root_path)
            else:
                raise InputError(
                    f"raw snapshot not found: {raw}; localize/fetch authorized real data first "
                    "(synthetic data is never substituted for real data)"
                )
        ingest_snapshot(src, snap, root=root_path)

    try:
        tables = _read_processed(proc)
    except Exception as first_exc:  # noqa: BLE001 - recover once by re-ingesting
        if not raw.is_dir():
            raise InputError(f"processed snapshot {proc} is unreadable and raw data is missing: {first_exc}") from first_exc
        LOGGER.warning("processed snapshot %s unreadable (%s); re-ingesting", proc, first_exc)
        ingest_snapshot(src, snap, root=root_path)
        tables = _read_processed(proc)

    if date_cutoff is not None:
        tables = apply_cutoff(tables, date_cutoff)
    return tables


__all__ = [
    "ingest_snapshot",
    "load_snapshot",
    "apply_cutoff",
    "normalize_table",
    "raw_snapshot_dir",
    "processed_snapshot_dir",
    "database_path",
]
