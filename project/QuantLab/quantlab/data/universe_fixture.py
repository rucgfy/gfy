"""Deterministic 320-symbol / 300-member synthetic snapshot (sim300).

This module is the large-universe sibling of quantlab.data.fixture.
It keeps the same economic and data mechanisms as sim42 (same log-normal
price process, factors, PIT annual fundamentals, board-lot rules, synthetic
benchmark and empty events table) but scales the universe to:

* **320 symbols** SIM0001..SIM0320;
* **300 members at any point in time** (left-closed, right-open intervals);
* **20-name rotation on the first July trading day** of each year, using the
  same FIFO tenure/bench mechanism as sim42 (4/60 = 6.7% per year there;
  20/300 = 6.7% per year here).

Everything is driven by numpy.random.default_rng(config['seed']) and weekday
dates in [warmup_start, data_end].  Bars for a name exist for the full calendar
even before its first inclusion, exactly as in sim42.

The output is an *engineering* fixture.  It is synthetic data and must never be
presented as real securities, real market data or real performance.
"""

from __future__ import annotations

from collections import deque
from pathlib import Path
from typing import Any, Mapping

import numpy as np
import pandas as pd

from ..artifacts import PROJECT_ROOT, sha256_file, utc_now_iso, write_json
from ..errors import DataValidationError, InputError
from . import fixture as _fixture
from .validate import (
    SCHEMA_VERSION,
    SCHEMAS,
    TABLE_ORDER,
    empty_table,
    validate_tables,
)

SOURCE = "synthetic"
SOURCE_KIND = "synthetic"
N_SYMBOLS = 320
N_MEMBERS = 300
N_REPLACEMENTS = 20
ROTATION_MONTH = 7
DEFAULT_SNAPSHOT = "sim300"
GENERATOR = "quantlab.data.universe_fixture"
GENERATOR_VERSION = "1.0"

# Shared mechanism constants, re-exported for callers/tests.
INDUSTRIES = _fixture.INDUSTRIES
BENCHMARK_INDEX_CODE = _fixture.BENCHMARK_INDEX_CODE
BENCHMARK_RETURN_TYPE = _fixture.BENCHMARK_RETURN_TYPE
LIMIT_UP_MULTIPLIER = _fixture.LIMIT_UP_MULTIPLIER
LIMIT_DOWN_MULTIPLIER = _fixture.LIMIT_DOWN_MULTIPLIER
LOT_SIZE = _fixture.LOT_SIZE
EFFECTIVE_ROTATION_RATIO = float(N_REPLACEMENTS) / float(N_MEMBERS)


def _symbols(n_symbols: int) -> np.ndarray:
    return np.array([f"SIM{i:04d}" for i in range(1, int(n_symbols) + 1)], dtype=object)


def _validate_sizes(n_symbols: int, n_members: int, n_replacements: int) -> None:
    for name, value in (
        ("n_symbols", n_symbols),
        ("n_members", n_members),
        ("n_replacements", n_replacements),
    ):
        if isinstance(value, bool) or int(value) != value or int(value) <= 0:
            raise InputError(f"{name} must be a positive integer, got {value!r}")
    if int(n_members) > int(n_symbols):
        raise InputError("n_members cannot exceed n_symbols")
    bench = int(n_symbols) - int(n_members)
    if int(n_replacements) > int(n_members) or int(n_replacements) > bench:
        raise InputError(
            "n_replacements must not exceed min(n_members, n_symbols - n_members): "
            f"got {n_replacements} with {n_symbols} symbols and {n_members} members"
        )


def _build_members(
    dates: pd.DatetimeIndex,
    symbols: np.ndarray,
    n_members: int,
    n_replacements: int,
) -> tuple[pd.DataFrame, list[dict[str, Any]]]:
    """Build non-overlapping membership intervals with an annual July rotation."""

    rows: list[dict[str, Any]] = []
    open_start: dict[str, pd.Timestamp] = {}
    tenure: deque[str] = deque(symbols[:n_members].tolist())
    bench: deque[str] = deque(symbols[n_members:].tolist())
    for s in tenure:
        open_start[s] = pd.Timestamp(dates[0])

    rotations: list[dict[str, Any]] = []
    for year in range(int(dates[0].year), int(dates[-1].year) + 1):
        july = dates[(dates.year == year) & (dates.month == ROTATION_MONTH)]
        if len(july) == 0:
            continue
        rot = pd.Timestamp(july[0])
        exits = [tenure.popleft() for _ in range(n_replacements)]
        for s in exits:
            rows.append({"symbol": s, "in_date": open_start.pop(s), "out_date": rot})
            bench.append(s)
        entrants = [bench.popleft() for _ in range(n_replacements)]
        for s in entrants:
            open_start[s] = rot
            tenure.append(s)
        rotations.append({"date": rot, "exits": exits, "entrants": entrants})
    for s, start in open_start.items():
        rows.append({"symbol": s, "in_date": start, "out_date": pd.NaT})

    members = pd.DataFrame(rows, columns=["symbol", "in_date", "out_date"])
    members["in_date"] = pd.to_datetime(members["in_date"]).astype("datetime64[ns]")
    members["out_date"] = pd.to_datetime(members["out_date"]).astype("datetime64[ns]")
    members = members.sort_values(["symbol", "in_date"], kind="mergesort").reset_index(drop=True)
    return members, rotations


def _build_tables(
    dates: pd.DatetimeIndex,
    seed: int,
    data_end: pd.Timestamp,
    n_symbols: int,
    n_members: int,
    n_replacements: int,
) -> tuple[dict[str, pd.DataFrame], dict[str, Any]]:
    """Build the eight canonical tables with the same mechanism as fixture.py."""

    rng = np.random.default_rng(seed)
    n = len(dates)
    m = int(n_symbols)
    symbols = _symbols(m)

    # ---- security characteristics -------------------------------------
    base_price = np.clip(np.exp(rng.normal(np.log(18.0), 0.45, size=m)), 5.0, 120.0)
    float_shares = np.clip(
        np.round(np.exp(rng.normal(np.log(6.0e8), 0.45, size=m)) / 1e4) * 1e4, 5.0e7, 3.0e9
    )
    total_ratio = rng.uniform(1.15, 1.90, size=m)
    total_shares = np.round(float_shares * total_ratio / 1e4) * 1e4
    industry_cycle = np.array(INDUSTRIES, dtype=object)[np.arange(m) % len(INDUSTRIES)]
    industry_for_symbol = industry_cycle[rng.permutation(m)]

    # ---- common + idiosyncratic return shocks --------------------------
    mkt_overnight = rng.normal(0.00005, 0.0040, size=n)
    mkt_intraday = rng.normal(0.00015, 0.0085, size=n)
    idio_overnight = rng.normal(0.0, 0.0090, size=(n, m))
    idio_intraday = rng.normal(0.0, 0.0140, size=(n, m))

    log_overnight = mkt_overnight[:, None] + idio_overnight
    log_intraday = mkt_intraday[:, None] + idio_intraday
    log_close = np.log(base_price)[None, :] + np.cumsum(log_overnight + log_intraday, axis=0)
    log_open = log_close - log_intraday
    open_px = np.maximum(np.round(np.exp(log_open), 2), 0.01)
    close_px = np.maximum(np.round(np.exp(log_close), 2), 0.01)
    adj_open = open_px.copy()
    adj_close = close_px.copy()
    prev_close = np.vstack([base_price[None, :], close_px[:-1]])

    # ---- turnover / volume --------------------------------------------
    turnover_base = np.exp(rng.normal(np.log(0.011), 0.45, size=m))
    turnover_noise = rng.normal(0.0, 0.55, size=(n, m))
    turnover = turnover_base[None, :] * np.exp(turnover_noise) * (1.0 + 2.5 * np.abs(mkt_intraday[:, None]))
    turnover = np.round(np.clip(turnover, 0.0001, 0.35), 6)
    volume = np.maximum(np.floor(turnover * float_shares[None, :] / LOT_SIZE) * LOT_SIZE, LOT_SIZE).astype("int64")

    date_rep = np.repeat(dates.values, m)
    symbol_tile = np.tile(symbols, n)
    flat_dates = pd.to_datetime(date_rep)

    bars = pd.DataFrame(
        {
            "date": flat_dates,
            "symbol": symbol_tile,
            "open": open_px.ravel(),
            "close": close_px.ravel(),
            "adj_open": adj_open.ravel(),
            "adj_close": adj_close.ravel(),
            "turnover": turnover.ravel(),
            "status": np.full(n * m, "normal", dtype=object),
            "volume": volume.ravel(),
            "is_st": np.zeros(n * m, dtype=bool),
        }
    )

    # ---- security rules ------------------------------------------------
    limit_up = np.round(prev_close * LIMIT_UP_MULTIPLIER, 2)
    limit_down = np.round(prev_close * LIMIT_DOWN_MULTIPLIER, 2)
    can_buy_open = open_px < limit_up
    can_sell_open = open_px > limit_down
    security_rules = pd.DataFrame(
        {
            "date": flat_dates,
            "symbol": symbol_tile,
            "buy_min": np.full(n * m, LOT_SIZE, dtype="int64"),
            "buy_step": np.full(n * m, LOT_SIZE, dtype="int64"),
            "sell_step": np.full(n * m, LOT_SIZE, dtype="int64"),
            "limit_up": limit_up.ravel(),
            "limit_down": limit_down.ravel(),
            "has_limit": np.ones(n * m, dtype=bool),
            "can_buy_open": can_buy_open.ravel(),
            "can_sell_open": can_sell_open.ravel(),
        }
    )

    # ---- exposures -----------------------------------------------------
    market_cap = np.round(close_px * total_shares[None, :], 2)
    exposures = pd.DataFrame(
        {
            "date": flat_dates,
            "symbol": symbol_tile,
            "industry": np.tile(industry_for_symbol, n),
            "market_cap": market_cap.ravel(),
        }
    )

    # ---- benchmark -----------------------------------------------------
    market_simple = np.exp(mkt_overnight + mkt_intraday) - 1.0
    bench_close = 1000.0 * np.cumprod(1.0 + market_simple)
    benchmark = pd.DataFrame(
        {
            "date": dates.values,
            "close": np.round(bench_close, 4),
            "index_code": BENCHMARK_INDEX_CODE,
            "return_type": BENCHMARK_RETURN_TYPE,
        }
    )

    # ---- members / fundamentals / events --------------------------------
    members, rotations = _build_members(dates, symbols, n_members, n_replacements)
    # Same PIT annual-report generator as sim42 (imported, never modified).
    fundamentals, fundamentals_meta = _fixture._build_fundamentals(rng, dates, data_end, symbols)
    events = empty_table("events")
    calendar = pd.DataFrame({"date": dates.values})

    tables = {
        "calendar": calendar,
        "members": members,
        "bars": bars,
        "security_rules": security_rules,
        "events": events,
        "benchmark": benchmark,
        "fundamentals": fundamentals,
        "exposures": exposures,
    }
    tables = {name: tables[name][SCHEMAS[name]].copy() for name in TABLE_ORDER}

    meta: dict[str, Any] = {
        "symbols": [str(s) for s in symbols],
        "rotations": rotations,
        "fundamentals": fundamentals_meta,
        "data_end": pd.Timestamp(data_end),
        "limit_up_open_blocks": int((~can_buy_open).sum()),
        "limit_down_open_blocks": int((~can_sell_open).sum()),
        "first_trading_day": dates[0],
        "last_trading_day": dates[-1],
        "n_trading_days": n,
        "industry_for_symbol": {str(s): str(ind) for s, ind in zip(symbols, industry_for_symbol)},
        "total_shares": {str(s): float(x) for s, x in zip(symbols, total_shares)},
    }
    return tables, meta


_COLUMN_DOCS_OVERRIDES: dict[str, dict[str, str]] = {
    "members": {"symbol": f"Security code string, SIM0001..SIM{N_SYMBOLS:04d}."},
    "bars": {"symbol": f"Security code string, SIM0001..SIM{N_SYMBOLS:04d}."},
}


def _render_data_dictionary(
    snapshot: str,
    seed: int,
    dates: pd.DatetimeIndex,
    tables: Mapping[str, pd.DataFrame],
    meta: Mapping[str, Any],
    n_symbols: int,
    n_members: int,
    n_replacements: int,
) -> str:
    lines: list[str] = []
    lines.append(f"# QuantLab synthetic snapshot data dictionary - {snapshot}")
    lines.append("")
    lines.append(
        "> **SYNTHETIC / simulated data - NOT REAL MARKET DATA.** This snapshot is a deterministic "
        "engineering fixture for the large-universe robustness experiments. It must never be presented "
        "as evidence about real securities or real trading performance."
    )
    lines.append("")
    lines.append("## Snapshot overview")
    lines.append("")
    lines.append("| item | value |")
    lines.append("|---|---|")
    lines.append(f"| source / source_kind | {SOURCE} / {SOURCE_KIND} |")
    lines.append(f"| snapshot | {snapshot} |")
    lines.append(f"| generator | {GENERATOR} (generator version {GENERATOR_VERSION}) |")
    lines.append(f"| RNG | numpy.random.default_rng({seed}) |")
    lines.append(
        f"| config date range | warmup_start = {dates[0].date()}, data_end = {pd.Timestamp(meta['data_end']).date()} |"
    )
    lines.append(f"| first / last trading day | {dates[0].date()} / {dates[-1].date()} (all weekdays, synthetic) |")
    lines.append(f"| trading days | {len(dates)} |")
    lines.append(f"| symbols | {n_symbols} (SIM0001..SIM{n_symbols:04d}) |")
    lines.append(f"| members at any instant | {n_members} |")
    lines.append(
        f"| rotation | {n_replacements} names on the first July trading day of each year "
        "(FIFO tenure/bench, same as sim42) |"
    )
    lines.append(f"| membership rows | {len(tables['members'])} |")
    lines.append(f"| bars rows | {len(tables['bars']):,} |")
    lines.append(f"| rotations | {len(meta['rotations'])} |")
    lines.append("")
    lines.append("## Mechanism")
    lines.append("")
    lines.append(
        "Prices, turnover, board-lot/limit rules, exposures, benchmark, PIT annual fundamentals and the empty "
        "events table follow the same mechanism as quantlab.data.fixture (sim42); only the universe size and "
        "rotation count differ. Bars are kept for non-members before inclusion and after exit so that factor "
        "histories are complete at inclusion."
    )
    lines.append("")
    lines.append("## Tables")
    lines.append("")
    for name in TABLE_ORDER:
        df = tables[name]
        lines.append(f"### {name}.csv - {len(df):,} rows")
        lines.append("")
        lines.append(f"Primary key: ({', '.join(_fixture._pk(name))})")
        lines.append("")
        lines.append("| column | dtype | description |")
        lines.append("|---|---|---|")
        for c in SCHEMAS[name]:
            dtype = _fixture._dtype_label(df[c])
            desc = _COLUMN_DOCS_OVERRIDES.get(name, {}).get(c, _fixture._COLUMN_DOCS.get(name, {}).get(c, ""))
            lines.append(f"| {c} | {dtype} | {desc} |")
        lines.append("")
        if name == "members":
            open_rows = int(df["out_date"].isna().sum())
            lines.append(
                f"Rows with an open interval (out_date empty): {open_rows}. Intervals are left-closed/right-open "
                "and non-overlapping; exited names can re-enter later."
            )
            lines.append("")
        if name == "events":
            lines.append(
                "The empty table is intentional: no corporate actions, suspensions, ST names or limit-hit events "
                "are modelled in this main synthetic snapshot. Mechanism coverage for events lives in separate fixture tests."
            )
            lines.append("")
        if name == "fundamentals":
            lines.append(
                f"Report years present: {meta['fundamentals']['report_years']}. First/last available_at: "
                f"{meta['fundamentals']['first_available_at']} / {meta['fundamentals']['last_available_at']}. "
                f"Restatements: {meta['fundamentals']['restatements']}."
            )
            lines.append("")
        if name == "benchmark":
            lines.append(
                f"index_code={BENCHMARK_INDEX_CODE}, return_type={BENCHMARK_RETURN_TYPE}. "
                "Synthetic common-factor price index, not a real benchmark."
            )
            lines.append("")
    lines.append("## Point-in-time rules")
    lines.append("")
    lines.append("- Universe membership on a date is in_date <= date < out_date; never use a current roster for a historical date.")
    lines.append("- Annual reports are visible only from available_at; no report is available before 15 March of the following year.")
    lines.append("- Bars before inclusion are retained for factor warm-up only; they never make a non-member eligible.")
    lines.append("")
    lines.append("## Known limitations (non-claims)")
    lines.append("")
    lines.append("- Weekdays only: no real exchange holidays; not a real A-share calendar.")
    lines.append("- No corporate actions, dividends, splits, suspensions, ST names, delistings or limit-hit events.")
    lines.append("- Annual fundamentals only; values are simulated, not from any company. Industry labels are arbitrary and static.")
    lines.append("- Synthetic common-factor price index, not a published index.")
    lines.append(
        "- The larger cross-section means the common market factor explains less of any single name's variance "
        "than in sim42; this is a property of the simulation, not real diversification."
    )
    lines.append("")
    return "\n".join(lines)


def generate_universe_fixture(
    config: Mapping[str, Any],
    snapshot: str = DEFAULT_SNAPSHOT,
    root: Path | None = None,
    *,
    n_symbols: int = N_SYMBOLS,
    n_members: int = N_MEMBERS,
    n_replacements: int = N_REPLACEMENTS,
    force: bool = False,
) -> Path:
    """Generate the deterministic sim300 snapshot and return the raw directory.

    Defaults give 320 symbols, 300 members and 20 annual replacements.  When the
    raw directory already exists with a matching manifest (same seed, date
    range, sizes) and all files present, the existing snapshot is returned
    unchanged unless force=True.
    """

    if not isinstance(config, Mapping):
        raise InputError("generate_universe_fixture expects the parsed config dict")
    token = _fixture._safe_token(snapshot, "snapshot")
    _validate_sizes(n_symbols, n_members, n_replacements)
    seed = int(config.get("seed", 42))
    warmup_start = _fixture._config_date(config, "warmup_start")
    data_end = _fixture._config_date(config, "data_end")
    if warmup_start > data_end:
        raise InputError(f"warmup_start ({warmup_start.date()}) must not be after data_end ({data_end.date()})")

    dates = pd.bdate_range(warmup_start, data_end)
    if len(dates) == 0:
        raise InputError(f"no weekdays between warmup_start={warmup_start.date()} and data_end={data_end.date()}")
    dates = pd.DatetimeIndex(dates)

    root_path = Path(root).resolve() if root is not None else PROJECT_ROOT
    out_dir = root_path / "data" / "raw" / SOURCE / token
    expected = [f"{name}.csv" for name in TABLE_ORDER] + ["_manifest.json", "_data_dictionary.md"]
    manifest_path = out_dir / "_manifest.json"
    if not force and manifest_path.exists() and all((out_dir / f).exists() for f in expected):
        try:
            import json

            old = json.loads(manifest_path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001 - regenerate a damaged manifest
            old = {}
        same = (
            old.get("generator") == GENERATOR
            and old.get("snapshot") == token
            and int(old.get("seed", -1)) == seed
            and old.get("config_dates")
            == {"warmup_start": str(warmup_start.date()), "data_end": str(data_end.date())}
            and old.get("membership", {}).get("initial_members") == int(n_members)
            and int(old.get("counts", {}).get("bars", -1)) == int(len(dates)) * int(n_symbols)
            and len(old.get("symbols", [])) == int(n_symbols)
        )
        if same:
            return out_dir

    out_dir.mkdir(parents=True, exist_ok=True)
    tables, meta = _build_tables(dates, seed, data_end, n_symbols, n_members, n_replacements)

    quality = validate_tables(tables)
    if not quality["ok"]:  # pragma: no cover - would indicate a generator bug
        raise DataValidationError(
            "generated sim300 snapshot failed its own validation: "
            + "; ".join(f"{e['table']}.{e['check']}: {e['message']}" for e in quality["errors"][:5])
        )

    files: dict[str, dict[str, Any]] = {}
    for name in TABLE_ORDER:
        path = out_dir / f"{name}.csv"
        _fixture._write_csv(tables[name], path)
        files[f"{name}.csv"] = {
            "sha256": sha256_file(path),
            "bytes": path.stat().st_size,
            "rows": int(len(tables[name])),
            "columns": SCHEMAS[name],
        }

    dictionary = _render_data_dictionary(token, seed, dates, tables, meta, n_symbols, n_members, n_replacements)
    dict_path = out_dir / "_data_dictionary.md"
    dict_path.write_text(dictionary, encoding="utf-8", newline="\n")
    files[dict_path.name] = {"sha256": sha256_file(dict_path), "bytes": dict_path.stat().st_size}

    manifest: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "kind": "raw",
        "source": SOURCE,
        "source_kind": SOURCE_KIND,
        "is_synthetic": True,
        "snapshot": token,
        "seed": seed,
        "generator": GENERATOR,
        "generator_version": GENERATOR_VERSION,
        "generated_at": utc_now_iso(),
        "config_dates": {
            "warmup_start": str(warmup_start.date()),
            "data_end": str(data_end.date()),
        },
        "calendar": {
            "first_trading_day": str(dates[0].date()),
            "last_trading_day": str(dates[-1].date()),
            "n_trading_days": int(len(dates)),
            "rule": "all weekdays (Mon-Fri) in [warmup_start, data_end]; NOT a real exchange calendar",
        },
        "counts": {name: int(len(tables[name])) for name in TABLE_ORDER},
        "symbols": meta["symbols"],
        "membership": {
            "initial_members": int(n_members),
            "replacements_per_year": int(n_replacements),
            "rotation_cadence": "first July trading day of each year (FIFO tenure/bench, same as sim42)",
            "rotation_month": ROTATION_MONTH,
            "effective_annual_rotation_ratio": EFFECTIVE_ROTATION_RATIO,
            "rotations": [
                {
                    "date": str(pd.Timestamp(r["date"]).date()),
                    "exits": r["exits"],
                    "entrants": r["entrants"],
                }
                for r in meta["rotations"]
            ],
        },
        "fundamentals": meta["fundamentals"],
        "security_rules_notes": {
            "limit_rule": "round(prev_close * 1.10 / 0.90, 2); approximate",
            "limit_up_open_blocks": meta["limit_up_open_blocks"],
            "limit_down_open_blocks": meta["limit_down_open_blocks"],
        },
        "files": files,
        "data_dictionary": "_data_dictionary.md",
        "notes": [
            "SYNTHETIC engineering fixture; not evidence about real securities.",
            "320 symbols / 300 members / 20 annual replacements; same mechanism as sim42.",
            "Weekdays only; no real holidays, suspensions, ST, corporate actions or limit hits are modelled in this snapshot.",
            "Adjusted prices equal raw prices; events is an empty typed table.",
        ],
    }
    write_json(manifest_path, manifest)
    return out_dir


def ensure_sim300(
    config: Mapping[str, Any],
    snapshot: str = DEFAULT_SNAPSHOT,
    root: Path | str | None = None,
    *,
    local_db_dir: Path | str | None = None,
    force: bool = False,
    n_symbols: int = N_SYMBOLS,
    n_members: int = N_MEMBERS,
    n_replacements: int = N_REPLACEMENTS,
) -> dict[str, Any]:
    """Generate the raw sim300 snapshot if needed and make it ingestable.

    Returns a dict with raw_dir, processed_dir, counts, quality, manifest,
    duckdb, duckdb_views and ingested (bool).  When processed output is usable
    and matches the raw CSV hashes, no re-ingest is performed.

    local_db_dir:
        Optional directory for the DuckDB file that registers the processed
        views.  When omitted the normal project path
        (data/database/research.duckdb) is used.  The experiment scripts pass a
        run-local directory so that the shared database is not rewritten.
    """

    from . import ingest as ingest_mod

    root_path = Path(root).resolve() if root is not None else PROJECT_ROOT
    raw_dir = generate_universe_fixture(
        config,
        snapshot,
        root=root_path,
        n_symbols=n_symbols,
        n_members=n_members,
        n_replacements=n_replacements,
        force=force,
    )
    proc = ingest_mod.processed_snapshot_dir(SOURCE, snapshot, root=root_path)
    raw_proc = ingest_mod.raw_snapshot_dir(SOURCE, snapshot, root=root_path)
    usable = False
    if not force:
        try:
            usable = bool(
                ingest_mod._processed_is_usable(proc) and ingest_mod._processed_matches_raw(proc, raw_proc)
            )
        except Exception:  # noqa: BLE001 - treat unreadable processed output as stale
            usable = False
    if usable:
        import json

        manifest = json.loads((proc / "manifest.json").read_text(encoding="utf-8"))
        quality = json.loads((proc / "quality.json").read_text(encoding="utf-8"))
        raw_manifest = json.loads((Path(raw_dir) / "_manifest.json").read_text(encoding="utf-8"))
        duckdb_info = manifest.get("duckdb", {}) if isinstance(manifest.get("duckdb"), dict) else {}
        return {
            "raw_dir": str(raw_dir),
            "processed_dir": str(proc),
            "counts": manifest.get("row_counts", {}),
            "quality": quality,
            "manifest": manifest,
            "raw_manifest": raw_manifest,
            "duckdb": duckdb_info.get("path", ""),
            "duckdb_views": list(duckdb_info.get("views", [])),
            "ingested": False,
        }

    original_database_path = ingest_mod.database_path
    try:
        if local_db_dir is not None:
            db_dir = Path(local_db_dir)
            db_dir.mkdir(parents=True, exist_ok=True)
            local_db = (db_dir / f"research_{snapshot}.duckdb").resolve()
            ingest_mod.database_path = lambda root=None: local_db  # type: ignore[assignment]
        info = ingest_mod.ingest_snapshot(SOURCE, snapshot, root=root_path)
    finally:
        ingest_mod.database_path = original_database_path
    import json

    raw_manifest = json.loads((Path(raw_dir) / "_manifest.json").read_text(encoding="utf-8"))
    return {
        "raw_dir": str(raw_dir),
        "processed_dir": info["snapshot_dir"],
        "counts": info["table_counts"],
        "quality": info["quality"],
        "manifest": info["manifest"],
        "raw_manifest": raw_manifest,
        "duckdb": str(info["duckdb"]),
        "duckdb_views": list(info["duckdb_views"]),
        "ingested": True,
    }


__all__ = [
    "generate_universe_fixture",
    "ensure_sim300",
    "SOURCE",
    "SOURCE_KIND",
    "N_SYMBOLS",
    "N_MEMBERS",
    "N_REPLACEMENTS",
    "DEFAULT_SNAPSHOT",
    "GENERATOR",
    "GENERATOR_VERSION",
]
