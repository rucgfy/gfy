"""QuantLab data layer.

Public entry points
-------------------
* :func:`generate_fixture` -- deterministic synthetic snapshot (raw CSVs, data
  dictionary, raw manifest).
* :func:`ingest_snapshot` -- validate raw CSVs, write processed Parquet,
  ``quality.json``, ``manifest.json`` and DuckDB views.
* :func:`load_snapshot` -- auto-ingest (and auto-generate synthetic raw if
  missing) and return all normalized tables, optionally point-in-time cut off.
* :func:`validate_tables` -- contract validation; raises
  ``DataValidationError`` on blocking issues and returns a JSON-able quality
  summary otherwise.
* :func:`build_schedule` / :func:`universe_at` -- monthly signal schedule and
  left-closed/right-open PIT membership.
* :func:`fetch_snapshot` / :func:`availability` -- offline source probes and
  gap reports for the real-data branch (never falls back to synthetic).

The synthetic snapshot is an engineering fixture, not evidence about real
securities.
"""

from __future__ import annotations

from .calendar import (
    SCHEDULE_COLUMNS,
    build_schedule,
    build_schedule_audited,
    month_end_trading_days,
    universe_at,
)
from .fixture import generate_fixture
from .ingest import (
    apply_cutoff,
    database_path,
    ingest_snapshot,
    load_snapshot,
    processed_snapshot_dir,
    raw_snapshot_dir,
)
from .providers import availability, fetch_snapshot, probe_sources
from .validate import (
    CORE_TABLES,
    OPTIONAL_TABLES,
    PRIMARY_KEYS,
    SCHEMAS,
    TABLE_ORDER,
    empty_table,
    validate_tables,
)

__all__ = [
    "SCHEDULE_COLUMNS",
    "SCHEMAS",
    "PRIMARY_KEYS",
    "TABLE_ORDER",
    "CORE_TABLES",
    "OPTIONAL_TABLES",
    "generate_fixture",
    "ingest_snapshot",
    "load_snapshot",
    "apply_cutoff",
    "raw_snapshot_dir",
    "processed_snapshot_dir",
    "database_path",
    "validate_tables",
    "empty_table",
    "build_schedule",
    "build_schedule_audited",
    "month_end_trading_days",
    "universe_at",
    "fetch_snapshot",
    "availability",
    "probe_sources",
]
