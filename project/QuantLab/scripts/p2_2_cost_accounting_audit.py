"""P2.2 v2.1 corporate-action cost accounting audit (T4).

SYNTHETIC ENGINEERING VALIDATION ONLY.  All prices, events, trades and
accounts are hand-authored or engine-generated synthetic fixtures; nothing
here is real market data, a real index or a real trading calendar.

This script recomputes, on the fixed ledger:

* the existing P2.2 record-date eligibility fixture: 10 engine scenarios and
  500 hand checks (shares, eligibility, cash and timing must be unchanged);
* the existing 51 direct-ledger phased probes;
* the 10-scenario P2.2 cost audit, where the scenario's trades are replayed
  through the real broker and ledger and the per-share book cost
  (avg_cost), total book cost, last price and marks are compared with an
  independent hand-derived expectation;
* 27 direct-ledger cost probes (the 4 official before-fix probes plus bonus,
  reverse-split, combo, cash, delisting, lock and idempotency cases).  When
  the pre-fix source snapshot is available it is replayed in a subprocess and
  the before/after values are recorded side by side;
* a 320-cell total-book-cost conservation matrix (multiplier x eligible x
  current x avg_cost x last price);
* the original events01 baseline (73 hand checks), the minimal P2.2 repro and
  the P2.2 identity / timeline / bug tables.

Outputs are written only under
    runs/synthetic_v2_1/p2_2_cost/
    reports/synthetic_v2_1/tables/p2_2_cost_*
Old evidence under reports/synthetic_v2/ and runs/synthetic_v2/ is never
written; its hashes are compared before and after the run.

Run from the repository root:
    .\\.venv\\Scripts\\python.exe scripts\\p2_2_cost_accounting_audit.py
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Mapping

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
RUN_REL = Path("runs/synthetic_v2_1/p2_2_cost")
TABLE_REL = Path("reports/synthetic_v2_1/tables")
PREFIX = "p2_2_cost_"
BEFORE_JSON_REL = Path("reports/synthetic_v2_1/before_failures/ledger_bonus_probes_before.json")
SNAPSHOT_DEFAULT = ROOT.parent / "QuantLab_snapshots" / "quantlab_src_v2_1_before_20261229"

R_ISO = "2024-02-29"
E_ISO = "2024-03-06"
P_ISO = "2024-03-08"
S1_ISO = "2024-03-01"
S2_ISO = "2024-03-04"
S3_ISO = "2024-03-05"

DATE_TOKENS = {
    "R": pd.Timestamp(R_ISO),
    "E": pd.Timestamp(E_ISO),
    "P": pd.Timestamp(P_ISO),
    "S1": pd.Timestamp(S1_ISO),
    "S2": pd.Timestamp(S2_ISO),
    "S3": pd.Timestamp(S3_ISO),
}

OLD_EVIDENCE_PATTERNS = (
    "reports/synthetic_v2/p2_record_date_eligibility.md",
    "reports/synthetic_v2/tables/p2_event_*",
    "runs/synthetic_v2/p2_event_fixture/**/*",
    "reports/synthetic_v2/main_report.md",
    "reports/synthetic_v2/tables/v2_formal_power_summary.csv",
    "reports/*protocol_lock.json",
    "docs/SYNTHETIC_V2_PROTOCOL.md",
)


# ---------------------------------------------------------------------------
# Small utilities
# ---------------------------------------------------------------------------

def _old_evidence_cross_check(root: Path, old_files: Mapping[str, str]) -> list[dict[str, Any]]:
    """Compare the current old-evidence hashes with the pre-work baseline manifest."""
    entries: dict[str, str] = {}
    manifest_path = root / "reports/synthetic_v2_1/baseline_before/before_evidence_manifest.json"
    if manifest_path.is_file():
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            for entry in manifest.get("files", []):
                raw = str(entry.get("path", "")).replace("\\", "/")
                if "QuantLab/" in raw:
                    entries[raw.split("QuantLab/", 1)[1]] = str(entry.get("sha256", ""))
        except Exception:
            entries = {}
    rows: list[dict[str, Any]] = []
    for rel, sha in sorted(old_files.items()):
        base = entries.get(rel)
        rows.append(
            {
                "path": rel,
                "sha256_now": sha,
                "sha256_baseline_manifest": base,
                "in_baseline_manifest": base is not None,
                "matches_baseline_manifest": (base == sha) if base is not None else None,
            }
        )
    return rows


def _critical_file_hashes(root: Path) -> dict[str, dict[str, Any]]:
    """Hashes of the files that matter for the v1/v2 lock and this fix."""
    keys = (
        "quantlab/backtest/ledger.py",
        "quantlab/backtest/engine.py",
        "quantlab/backtest/broker.py",
        "docs/SYNTHETIC_V2_PROTOCOL.md",
        "reports/synthetic_v2_protocol_lock.json",
        "reports/synthetic_v2/tables/v2_formal_power_summary.csv",
        "reports/synthetic_v2/p2_record_date_eligibility.md",
    )
    before: dict[str, str] = {}
    key_path = root / "reports/synthetic_v2_1/baseline_before/before_key_hashes.json"
    if key_path.is_file():
        try:
            before = dict(json.loads(key_path.read_text(encoding="utf-8")).get("hashes", {}))
        except Exception:
            before = {}
    out: dict[str, dict[str, Any]] = {}
    for rel in keys:
        path = root / rel
        if not path.is_file():
            continue
        sha = _sha256_file(path)
        out[rel] = {
            "sha256": sha,
            "before_sha256": before.get(rel),
            "same_as_before": (sha == before[rel]) if rel in before else None,
        }
    return out


def _default_snapshot() -> Path | None:
    candidates: list[Path] = []
    env = os.environ.get("QUANTLAB_BEFORE_SNAPSHOT")
    if env:
        candidates.append(Path(env))
    candidates.extend(
        [
            SNAPSHOT_DEFAULT,
            Path.cwd().parent / "QuantLab_snapshots" / SNAPSHOT_DEFAULT.name,
            Path.cwd() / "QuantLab_snapshots" / SNAPSHOT_DEFAULT.name,
        ]
    )
    for candidate in candidates:
        if candidate.is_dir():
            return candidate.resolve()
    return None


def _jsonable(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    if isinstance(value, (np.bool_, bool)):
        return bool(value)
    if isinstance(value, (np.integer, int)):
        return int(value)
    if isinstance(value, (np.floating, float)):
        out = float(value)
        return out if np.isfinite(out) else None
    if isinstance(value, pd.Timestamp):
        return value.strftime("%Y-%m-%d")
    if value is None or isinstance(value, str):
        return value
    if pd.isna(value):
        return None
    return str(value)


def _write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(_jsonable(obj), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def _write_csv(df: pd.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    out = df.copy()
    for col in out.columns:
        if pd.api.types.is_datetime64_any_dtype(out[col]) and not isinstance(
            out[col].dtype, pd.DatetimeTZDtype
        ):
            out[col] = out[col].dt.strftime("%Y-%m-%d")
    out.to_csv(path, index=False, encoding="utf-8", lineterminator="\n")


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _old_evidence_hashes(root: Path) -> tuple[dict[str, str], str]:
    files: dict[str, str] = {}
    for pattern in OLD_EVIDENCE_PATTERNS:
        for path in sorted(root.glob(pattern)):
            if path.is_file():
                files[path.relative_to(root).as_posix()] = _sha256_file(path)
    joined = "\n".join(f"{key}\0{value}" for key, value in sorted(files.items()))
    digest = hashlib.sha256(joined.encode("utf-8")).hexdigest()
    return files, digest


# ---------------------------------------------------------------------------
# Generic direct-ledger probe interpreter (used for the new ledger and the
# pre-fix snapshot replay).  Values are compared with hand-derived
# expectations; the interpreter never reads expected values.
# ---------------------------------------------------------------------------
def _resolve_date(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, str) and value in DATE_TOKENS:
        return DATE_TOKENS[value]
    return pd.Timestamp(value)


def _mark_probe(state: Any, symbol: str, quote: Any, mark_fn: Any) -> dict[str, Any]:
    clone = state.clone()
    prices = {} if quote is None else {symbol: float(quote)}
    try:
        result = mark_fn(clone, prices)
        pos = result["positions"].get(symbol, {})
        return {
            "stock_value": float(result["stock_value"]),
            "stale": result["stale_days"].get(symbol),
            "mark_price": float(pos["mark_price"]) if pos else None,
            "error": None,
        }
    except Exception as exc:  # the audit records the error instead of hiding it
        return {
            "stock_value": None,
            "stale": None,
            "mark_price": None,
            "error": f"{type(exc).__name__}: {exc}",
        }


def _capture_probe(state: Any, spec: Mapping[str, Any], mark_fn: Any) -> dict[str, Any]:
    ev = spec["event"]
    symbol = str(ev["symbol"])
    event_id = str(ev["event_id"])
    qty = float(state.positions.get(symbol, 0.0))
    avg = state.avg_cost.get(symbol)
    last = state.last_prices.get(symbol)
    locked = float(state.locked.get(symbol, 0.0))
    rec = state.entitlements.get(event_id) or {}
    total = qty * float(avg) if (qty > 0 and avg is not None) else 0.0
    empty = _mark_probe(state, symbol, None, mark_fn)
    quote = spec.get("quote")
    quoted = (
        _mark_probe(state, symbol, float(quote), mark_fn)
        if quote is not None
        else {"stock_value": None, "stale": None, "mark_price": None, "error": None}
    )
    return {
        "positions": qty,
        "eligible_qty": float(rec.get("eligible_qty", 0.0)),
        "avg_cost": None if avg is None else float(avg),
        "last_price": None if last is None else float(last),
        "total_cost": float(total),
        "locked": locked,
        "receivable": float(state.receivable),
        "cash": float(state.cash),
        "shares_added": float(rec.get("shares_added", 0.0)),
        "delisted_qty": float(rec.get("delisted_qty", 0.0)),
        "processed": event_id in state.processed_events,
        "mark_empty_stock": empty["stock_value"],
        "mark_empty_stale": empty["stale"],
        "mark_empty_price": empty["mark_price"],
        "mark_empty_error": empty["error"],
        "mark_quote_stock": quoted["stock_value"],
        "mark_quote_stale": quoted["stale"],
        "mark_quote_error": quoted["error"],
    }


def _run_probe(spec: Mapping[str, Any], ledger: Mapping[str, Any]) -> dict[str, Any]:
    LedgerState = ledger["LedgerState"]
    apply_event = ledger["apply_event"]
    mark_fn = ledger["mark"]
    event = dict(spec["event"])
    seed = spec.get("seed", {})
    state = LedgerState(
        cash=float(seed.get("cash", 0.0)),
        positions={str(k): float(v) for k, v in (seed.get("positions") or {}).items()},
        avg_cost={str(k): float(v) for k, v in (seed.get("avg_cost") or {}).items()},
        last_prices={str(k): float(v) for k, v in (seed.get("last_prices") or {}).items()},
        locked={str(k): float(v) for k, v in (seed.get("locked") or {}).items()},
        lock_date=_resolve_date(seed.get("lock_date")),
    )
    for op in spec.get("ops", []):
        kind = op["op"]
        if kind == "apply":
            apply_event(
                state,
                event,
                date=_resolve_date(op.get("date")),
                phase=op.get("phase"),
            )
        elif kind == "begin_day":
            state.begin_day(_resolve_date(op["date"]))
        elif kind == "set":
            field = op["field"]
            value = op.get("value")
            if field in ("positions", "avg_cost", "last_prices", "locked"):
                setattr(
                    state,
                    field,
                    {str(k): float(v) for k, v in (value or {}).items()},
                )
            elif field == "lock_date":
                state.lock_date = _resolve_date(value)
            else:
                setattr(state, field, value)
        else:
            raise ValueError(f"unknown probe op {kind!r}")
    return _capture_probe(state, spec, mark_fn)


def _values_match(expected: Any, actual: Any, *, rel: float = 1e-9, abs_tol: float = 1e-8) -> bool:
    if expected is None:
        return actual is None
    if isinstance(expected, (bool, np.bool_)):
        return isinstance(actual, (bool, np.bool_)) and bool(actual) is bool(expected)
    if isinstance(expected, str):
        return str(actual) == expected
    if actual is None:
        return False
    try:
        actual_f = float(actual)
        expected_f = float(expected)
    except (TypeError, ValueError):
        return False
    if not (np.isfinite(actual_f) and np.isfinite(expected_f)):
        return False
    return abs(actual_f - expected_f) <= max(abs_tol, rel * abs(expected_f))


def _compare_expected(expected: Mapping[str, Any], actual: Mapping[str, Any]) -> list[str]:
    failures: list[str] = []
    for key, exp in expected.items():
        act = actual.get(key)
        if not _values_match(exp, act):
            failures.append(f"{key}: expected {exp!r}, got {act!r}")
    return failures


# ---------------------------------------------------------------------------
# Probe specs: declarative so the same spec runs on the new and old ledgers
# ---------------------------------------------------------------------------
def _ev(
    event_id: str,
    *,
    etype: str = "stock_bonus",
    mult: Any = 2.0,
    cash: float = 0.0,
    record: Any = R_ISO,
    effective: Any = E_ISO,
    pay: Any = None,
    settlement: Any = None,
) -> dict[str, Any]:
    return {
        "event_id": event_id,
        "symbol": "X",
        "type": etype,
        "record_date": record,
        "effective_date": effective,
        "pay_date": pay,
        "cash_per_share": float(cash),
        "share_multiplier": mult,
        "settlement_price": settlement,
    }


def _seed(
    *,
    positions: Any = None,
    avg_cost: Any = None,
    last_prices: Any = None,
    locked: Any = None,
    lock_date: Any = None,
    cash: float = 0.0,
) -> dict[str, Any]:
    return {
        "cash": float(cash),
        "positions": dict(positions or {}),
        "avg_cost": dict(avg_cost or {}),
        "last_prices": dict(last_prices or {}),
        "locked": dict(locked or {}),
        "lock_date": lock_date,
    }


def _apply(date: Any, phase: Any) -> dict[str, Any]:
    return {"op": "apply", "date": date, "phase": phase}


def _set(field: str, value: Any) -> dict[str, Any]:
    return {"op": "set", "field": field, "value": value}


def _spec(
    probe: str,
    group: str,
    description: str,
    event: Mapping[str, Any],
    inputs: Mapping[str, Any],
    seed: Mapping[str, Any],
    ops: list[dict[str, Any]],
    expected: Mapping[str, Any],
    *,
    quote: Any = None,
    before_official: bool = False,
) -> dict[str, Any]:
    return {
        "probe": probe,
        "group": group,
        "description": description,
        "event": dict(event),
        "inputs": dict(inputs),
        "seed": dict(seed),
        "ops": list(ops),
        "expected": dict(expected),
        "quote": quote,
        "before_official": bool(before_official),
    }


def _probe_specs() -> list[dict[str, Any]]:
    bon = _ev("CA-BON-1TO1")
    bon_same = _ev("CA-BON-SAMEDAY", record=R_ISO, effective=R_ISO)
    bon_norec = _ev("CA-BON-NOREC", record=None, effective=E_ISO)
    bon_x3 = _ev("CA-BON-2TO1", mult=3.0)
    bon_15 = _ev("CA-BON-3TO2", mult=1.5)
    combo = _ev("CA-COMBO", etype="stock_bonus_cash_dividend", mult=1.5, cash=1.0, pay=P_ISO)
    rev = _ev("CA-REV", etype="reverse_split", mult=0.5)
    cash = _ev("CA-CASH", etype="cash_dividend", mult=None, cash=1.0, pay=P_ISO)
    delist = _ev("CA-DEL", etype="delisting", mult=None, settlement=8.0, pay=P_ISO)

    specs: list[dict[str, Any]] = []

    # --- official before-fix probes: 1-for-1, initial avg_cost/last_price 10 ---
    specs.append(
        _spec(
            "bonus_e0_c100",
            "official_before",
            "record 0 shares, buy 100 before ex (eligible=0, current=100)",
            bon,
            {"eligible": 0.0, "current": 100.0, "avg_cost": 10.0, "last_price": 10.0},
            _seed(last_prices={"X": 10.0}),
            [_apply("R", "close"), _set("positions", {"X": 100.0}), _set("avg_cost", {"X": 10.0}), _apply("E", "open")],
            {
                "positions": 100.0, "eligible_qty": 0.0, "avg_cost": 10.0, "last_price": 5.0,
                "total_cost": 1000.0, "locked": 0.0, "receivable": 0.0, "cash": 0.0,
                "shares_added": 0.0, "delisted_qty": 0.0, "processed": True,
                "mark_empty_stock": 500.0, "mark_empty_stale": 1,
                "mark_quote_stock": 550.0, "mark_quote_stale": 0,
            },
            quote=5.5,
            before_official=True,
        )
    )
    specs.append(
        _spec(
            "bonus_e100_c50",
            "official_before",
            "record 100 shares, sell 50 before ex (eligible=100, current=50)",
            bon,
            {"eligible": 100.0, "current": 50.0, "avg_cost": 10.0, "last_price": 10.0},
            _seed(positions={"X": 100.0}, avg_cost={"X": 10.0}, last_prices={"X": 10.0}),
            [_apply("R", "close"), _set("positions", {"X": 50.0}), _set("avg_cost", {"X": 10.0}), _apply("E", "open")],
            {
                "positions": 150.0, "eligible_qty": 100.0, "avg_cost": 500.0 / 150.0, "last_price": 5.0,
                "total_cost": 500.0, "locked": 0.0, "receivable": 0.0, "cash": 0.0,
                "shares_added": 100.0, "delisted_qty": 0.0, "processed": True,
                "mark_empty_stock": 750.0, "mark_empty_stale": 1,
            },
            before_official=True,
        )
    )
    specs.append(
        _spec(
            "bonus_e100_c100",
            "official_before",
            "record 100 shares and hold 100 through ex (eligible=100, current=100)",
            bon,
            {"eligible": 100.0, "current": 100.0, "avg_cost": 10.0, "last_price": 10.0},
            _seed(positions={"X": 100.0}, avg_cost={"X": 10.0}, last_prices={"X": 10.0}),
            [_apply("R", "close"), _apply("E", "open")],
            {
                "positions": 200.0, "eligible_qty": 100.0, "avg_cost": 5.0, "last_price": 5.0,
                "total_cost": 1000.0, "locked": 0.0, "receivable": 0.0, "cash": 0.0,
                "shares_added": 100.0, "delisted_qty": 0.0, "processed": True,
                "mark_empty_stock": 1000.0, "mark_empty_stale": 1,
            },
            before_official=True,
        )
    )
    specs.append(
        _spec(
            "bonus_e100_c0_stale",
            "official_before",
            "record 100 shares, sell all, bonus arrives; stale avg_cost=10 was left on the flat position",
            bon,
            {"eligible": 100.0, "current": 0.0, "avg_cost": 10.0, "last_price": 10.0},
            _seed(positions={"X": 100.0}, avg_cost={"X": 10.0}, last_prices={"X": 10.0}),
            [_apply("R", "close"), _set("positions", {}), _apply("E", "open")],
            {
                "positions": 100.0, "eligible_qty": 100.0, "avg_cost": None, "last_price": 5.0,
                "total_cost": 0.0, "locked": 0.0, "receivable": 0.0, "cash": 0.0,
                "shares_added": 100.0, "delisted_qty": 0.0, "processed": True,
                "mark_empty_stock": 500.0, "mark_empty_stale": 1,
                "mark_quote_stock": 550.0, "mark_quote_stale": 0,
            },
            quote=5.5,
            before_official=True,
        )
    )

    # --- additional bonus cases ---
    specs.append(
        _spec(
            "bonus_e0_c0",
            "bonus",
            "no position at all; no shares are created, the unit price still adjusts",
            bon,
            {"eligible": 0.0, "current": 0.0, "avg_cost": None, "last_price": 10.0},
            _seed(last_prices={"X": 10.0}),
            [_apply("R", "close"), _apply("E", "open")],
            {
                "positions": 0.0, "eligible_qty": 0.0, "avg_cost": None, "last_price": 5.0,
                "total_cost": 0.0, "locked": 0.0, "receivable": 0.0, "cash": 0.0,
                "shares_added": 0.0, "delisted_qty": 0.0, "processed": True,
                "mark_empty_stock": 0.0, "mark_empty_stale": None,
            },
        )
    )
    specs.append(
        _spec(
            "bonus_e0_c100_no_last",
            "bonus",
            "unentitled 100 shares, no last price: avg_cost 10 is kept and is the mark fallback",
            bon,
            {"eligible": 0.0, "current": 100.0, "avg_cost": 10.0, "last_price": None},
            _seed(),
            [_apply("R", "close"), _set("positions", {"X": 100.0}), _set("avg_cost", {"X": 10.0}), _apply("E", "open")],
            {
                "positions": 100.0, "eligible_qty": 0.0, "avg_cost": 10.0, "last_price": None,
                "total_cost": 1000.0, "locked": 0.0, "receivable": 0.0, "cash": 0.0,
                "shares_added": 0.0, "delisted_qty": 0.0, "processed": True,
                "mark_empty_stock": 1000.0, "mark_empty_stale": 1,
            },
        )
    )
    specs.append(
        _spec(
            "bonus_e100_c100_no_last",
            "bonus",
            "entitled 100 shares, no last price: cost 1000 spread over 200 shares, mark falls back to avg 5",
            bon,
            {"eligible": 100.0, "current": 100.0, "avg_cost": 10.0, "last_price": None},
            _seed(positions={"X": 100.0}, avg_cost={"X": 10.0}),
            [_apply("R", "close"), _apply("E", "open")],
            {
                "positions": 200.0, "eligible_qty": 100.0, "avg_cost": 5.0, "last_price": None,
                "total_cost": 1000.0, "locked": 0.0, "receivable": 0.0, "cash": 0.0,
                "shares_added": 100.0, "delisted_qty": 0.0, "processed": True,
                "mark_empty_stock": 1000.0, "mark_empty_stale": 1,
            },
        )
    )
    specs.append(
        _spec(
            "bonus_e100_c100_avg_missing",
            "bonus",
            "avg_cost missing, last price present: shares and last price adjust, cost stays unknown",
            bon,
            {"eligible": 100.0, "current": 100.0, "avg_cost": None, "last_price": 10.0},
            _seed(positions={"X": 100.0}, last_prices={"X": 10.0}),
            [_apply("R", "close"), _apply("E", "open")],
            {
                "positions": 200.0, "eligible_qty": 100.0, "avg_cost": None, "last_price": 5.0,
                "total_cost": 0.0, "locked": 0.0, "receivable": 0.0, "cash": 0.0,
                "shares_added": 100.0, "delisted_qty": 0.0, "processed": True,
                "mark_empty_stock": 1000.0, "mark_empty_stale": 1,
                "mark_quote_stock": 1100.0, "mark_quote_stale": 0,
            },
            quote=5.5,
        )
    )
    specs.append(
        _spec(
            "bonus_2to1_e100_c100",
            "bonus",
            "2-for-1 bonus (mult 3): 100 -> 300 shares, avg 10/3, last 12 -> 4, total 1000",
            bon_x3,
            {"eligible": 100.0, "current": 100.0, "avg_cost": 10.0, "last_price": 12.0},
            _seed(positions={"X": 100.0}, avg_cost={"X": 10.0}, last_prices={"X": 12.0}),
            [_apply("R", "close"), _apply("E", "open")],
            {
                "positions": 300.0, "eligible_qty": 100.0, "avg_cost": 10.0 / 3.0, "last_price": 4.0,
                "total_cost": 1000.0, "locked": 0.0, "receivable": 0.0, "cash": 0.0,
                "shares_added": 200.0, "delisted_qty": 0.0, "processed": True,
                "mark_empty_stock": 1200.0, "mark_empty_stale": 1,
            },
        )
    )
    specs.append(
        _spec(
            "bonus_3to2_e150_c50",
            "bonus",
            "10-for-5 (mult 1.5), eligible 150, current 50: 75 bonus shares, avg 500/125 = 4",
            bon_15,
            {"eligible": 150.0, "current": 50.0, "avg_cost": 10.0, "last_price": 12.0},
            _seed(positions={"X": 150.0}, avg_cost={"X": 10.0}, last_prices={"X": 12.0}),
            [_apply("R", "close"), _set("positions", {"X": 50.0}), _set("avg_cost", {"X": 10.0}), _apply("E", "open")],
            {
                "positions": 125.0, "eligible_qty": 150.0, "avg_cost": 4.0, "last_price": 8.0,
                "total_cost": 500.0, "locked": 0.0, "receivable": 0.0, "cash": 0.0,
                "shares_added": 75.0, "delisted_qty": 0.0, "processed": True,
                "mark_empty_stock": 1000.0, "mark_empty_stale": 1,
            },
        )
    )

    # --- combo / cash / delisting ---
    specs.append(
        _spec(
            "combo_1.5_e100_c50",
            "combo",
            "combined 10-for-5 + 1.00 cash, eligible 100, current 50: 100 shares, avg 5, receivable 100",
            combo,
            {"eligible": 100.0, "current": 50.0, "avg_cost": 10.0, "last_price": 10.0},
            _seed(positions={"X": 100.0}, avg_cost={"X": 10.0}, last_prices={"X": 10.0}),
            [_apply("R", "close"), _set("positions", {"X": 50.0}), _set("avg_cost", {"X": 10.0}), _apply("E", "open")],
            {
                "positions": 100.0, "eligible_qty": 100.0, "avg_cost": 5.0, "last_price": 10.0 / 1.5,
                "total_cost": 500.0, "locked": 0.0, "receivable": 100.0, "cash": 0.0,
                "shares_added": 50.0, "delisted_qty": 0.0, "processed": False,
                "mark_empty_stock": 100.0 * (10.0 / 1.5), "mark_empty_stale": 1,
            },
        )
    )
    specs.append(
        _spec(
            "combo_1.5_e100_c100_pay",
            "combo",
            "combined 10-for-5 + 1.00 cash, 100 eligible shares held; paid on pay date",
            combo,
            {"eligible": 100.0, "current": 100.0, "avg_cost": 10.0, "last_price": 10.0},
            _seed(positions={"X": 100.0}, avg_cost={"X": 10.0}, last_prices={"X": 10.0}),
            [_apply("R", "close"), _apply("E", "open"), _apply("P", "open")],
            {
                "positions": 150.0, "eligible_qty": 100.0, "avg_cost": 1000.0 / 150.0, "last_price": 10.0 / 1.5,
                "total_cost": 1000.0, "locked": 0.0, "receivable": 0.0, "cash": 100.0,
                "shares_added": 50.0, "delisted_qty": 0.0, "processed": True,
                "mark_empty_stock": 1000.0, "mark_empty_stale": 1,
                "mark_quote_stock": 900.0, "mark_quote_stale": 0,
            },
            quote=6.0,
        )
    )
    specs.append(
        _spec(
            "reverse_e100_c100",
            "reverse_split",
            "reverse split 2-for-1 (mult 0.5): 100 -> 50 shares, avg 10 -> 20, last 10 -> 20, total 1000",
            rev,
            {"eligible": 100.0, "current": 100.0, "avg_cost": 10.0, "last_price": 10.0},
            _seed(positions={"X": 100.0}, avg_cost={"X": 10.0}, last_prices={"X": 10.0}),
            [_apply("R", "close"), _apply("E", "open")],
            {
                "positions": 50.0, "eligible_qty": 100.0, "avg_cost": 20.0, "last_price": 20.0,
                "total_cost": 1000.0, "locked": 0.0, "receivable": 0.0, "cash": 0.0,
                "shares_added": -50.0, "delisted_qty": 0.0, "processed": True,
                "mark_empty_stock": 1000.0, "mark_empty_stale": 1,
                "mark_quote_stock": 1000.0, "mark_quote_stale": 0,
            },
            quote=20.0,
        )
    )
    specs.append(
        _spec(
            "reverse_e0_c100",
            "reverse_split",
            "unentitled holder still consolidates: eligible 0, current 100 -> 50 shares, avg 20",
            rev,
            {"eligible": 0.0, "current": 100.0, "avg_cost": 10.0, "last_price": 10.0},
            _seed(last_prices={"X": 10.0}),
            [_apply("R", "close"), _set("positions", {"X": 100.0}), _set("avg_cost", {"X": 10.0}), _apply("E", "open")],
            {
                "positions": 50.0, "eligible_qty": 0.0, "avg_cost": 20.0, "last_price": 20.0,
                "total_cost": 1000.0, "locked": 0.0, "receivable": 0.0, "cash": 0.0,
                "shares_added": -50.0, "delisted_qty": 0.0, "processed": True,
                "mark_empty_stock": 1000.0, "mark_empty_stale": 1,
            },
        )
    )
    specs.append(
        _spec(
            "reverse_e100_c50",
            "reverse_split",
            "reverse split after selling half: eligible 100, current 50 -> 25 shares, avg 20, total 500",
            rev,
            {"eligible": 100.0, "current": 50.0, "avg_cost": 10.0, "last_price": 10.0},
            _seed(positions={"X": 100.0}, avg_cost={"X": 10.0}, last_prices={"X": 10.0}),
            [_apply("R", "close"), _set("positions", {"X": 50.0}), _set("avg_cost", {"X": 10.0}), _apply("E", "open")],
            {
                "positions": 25.0, "eligible_qty": 100.0, "avg_cost": 20.0, "last_price": 20.0,
                "total_cost": 500.0, "locked": 0.0, "receivable": 0.0, "cash": 0.0,
                "shares_added": -25.0, "delisted_qty": 0.0, "processed": True,
                "mark_empty_stock": 500.0, "mark_empty_stale": 1,
            },
        )
    )
    specs.append(
        _spec(
            "cash_e100_c50",
            "cash",
            "cash dividend 1.00, eligible 100, current 50: receivable 100; qty, avg, last unchanged",
            cash,
            {"eligible": 100.0, "current": 50.0, "avg_cost": 10.0, "last_price": 10.0},
            _seed(positions={"X": 100.0}, avg_cost={"X": 10.0}, last_prices={"X": 10.0}),
            [_apply("R", "close"), _set("positions", {"X": 50.0}), _set("avg_cost", {"X": 10.0}), _apply("E", "open")],
            {
                "positions": 50.0, "eligible_qty": 100.0, "avg_cost": 10.0, "last_price": 10.0,
                "total_cost": 500.0, "locked": 0.0, "receivable": 100.0, "cash": 0.0,
                "shares_added": 0.0, "delisted_qty": 0.0, "processed": False,
                "mark_empty_stock": 500.0, "mark_empty_stale": 1,
            },
        )
    )
    specs.append(
        _spec(
            "cash_e100_c0_pay",
            "cash",
            "cash dividend after a full sale: receivable 100 then cash 100; no cost or price change",
            cash,
            {"eligible": 100.0, "current": 0.0, "avg_cost": 10.0, "last_price": 10.0},
            _seed(positions={"X": 100.0}, avg_cost={"X": 10.0}, last_prices={"X": 10.0}),
            [_apply("R", "close"), _set("positions", {}), _set("avg_cost", {}), _apply("E", "open"), _apply("P", "open")],
            {
                "positions": 0.0, "eligible_qty": 100.0, "avg_cost": None, "last_price": 10.0,
                "total_cost": 0.0, "locked": 0.0, "receivable": 0.0, "cash": 100.0,
                "shares_added": 0.0, "delisted_qty": 0.0, "processed": True,
                "mark_empty_stock": 0.0, "mark_empty_stale": None,
            },
        )
    )
    specs.append(
        _spec(
            "delist_e100_c100",
            "delist",
            "delisting at 8.00 on 100 held shares: receivable 800 then cash 800; cost/locks/stale cleared",
            delist,
            {"eligible": 100.0, "current": 100.0, "avg_cost": 10.0, "last_price": 10.0},
            _seed(positions={"X": 100.0}, avg_cost={"X": 10.0}, last_prices={"X": 10.0}),
            [_apply("R", "close"), _apply("E", "open"), _apply("P", "open")],
            {
                "positions": 0.0, "eligible_qty": 100.0, "avg_cost": None, "last_price": 10.0,
                "total_cost": 0.0, "locked": 0.0, "receivable": 0.0, "cash": 800.0,
                "shares_added": 0.0, "delisted_qty": 100.0, "processed": True,
                "mark_empty_stock": 0.0, "mark_empty_stale": None,
            },
        )
    )
    specs.append(
        _spec(
            "delist_e100_c50",
            "delist",
            "delisting after selling half: settlement follows the 50 shares still held (400), not the 100 eligible",
            delist,
            {"eligible": 100.0, "current": 50.0, "avg_cost": 10.0, "last_price": 10.0},
            _seed(positions={"X": 100.0}, avg_cost={"X": 10.0}, last_prices={"X": 10.0}),
            [_apply("R", "close"), _set("positions", {"X": 50.0}), _set("avg_cost", {"X": 10.0}), _apply("E", "open"), _apply("P", "open")],
            {
                "positions": 0.0, "eligible_qty": 100.0, "avg_cost": None, "last_price": 10.0,
                "total_cost": 0.0, "locked": 0.0, "receivable": 0.0, "cash": 400.0,
                "shares_added": 0.0, "delisted_qty": 50.0, "processed": True,
                "mark_empty_stock": 0.0, "mark_empty_stale": None,
            },
        )
    )

    # --- T+1 locks ---
    specs.append(
        _spec(
            "lock_same_day_e100_c100",
            "lock",
            "same-day record+effective, 100 shares bought today and T+1 locked: 200 shares, locked 200",
            bon_same,
            {"eligible": 100.0, "current": 100.0, "avg_cost": 10.0, "last_price": 10.0, "locked": 100.0},
            _seed(positions={"X": 100.0}, avg_cost={"X": 10.0}, last_prices={"X": 10.0}, locked={"X": 100.0}, lock_date=R_ISO),
            [_apply(None, None)],
            {
                "positions": 200.0, "eligible_qty": 100.0, "avg_cost": 5.0, "last_price": 5.0,
                "total_cost": 1000.0, "locked": 200.0, "receivable": 0.0, "cash": 0.0,
                "shares_added": 100.0, "delisted_qty": 0.0, "processed": True,
                "mark_empty_stock": 1000.0, "mark_empty_stale": 1,
            },
        )
    )
    specs.append(
        _spec(
            "lock_after_record_e100_c200",
            "lock",
            "record 100, buy 100 more after record (locked 100, lock_date 3/1), ex 1:1: locked stays 100, avg 2000/300",
            bon,
            {"eligible": 100.0, "current": 200.0, "avg_cost": 10.0, "last_price": 10.0, "locked": 100.0},
            _seed(positions={"X": 100.0}, avg_cost={"X": 10.0}, last_prices={"X": 10.0}),
            [
                _apply("R", "close"),
                _set("positions", {"X": 200.0}),
                _set("avg_cost", {"X": 10.0}),
                _set("last_prices", {"X": 10.0}),
                _set("locked", {"X": 100.0}),
                _set("lock_date", S1_ISO),
                _apply("E", "open"),
            ],
            {
                "positions": 300.0, "eligible_qty": 100.0, "avg_cost": 2000.0 / 300.0, "last_price": 5.0,
                "total_cost": 2000.0, "locked": 100.0, "receivable": 0.0, "cash": 0.0,
                "shares_added": 100.0, "delisted_qty": 0.0, "processed": True,
                "mark_empty_stock": 1500.0, "mark_empty_stale": 1,
                "mark_quote_stock": 1650.0, "mark_quote_stale": 0,
            },
            quote=5.5,
        )
    )
    specs.append(
        _spec(
            "lock_no_record_same_day_e100_c100",
            "lock",
            "no record date, effective date equals lock date: locked 100 qualifies -> locked 200",
            bon_norec,
            {"eligible": 100.0, "current": 100.0, "avg_cost": 10.0, "last_price": 10.0, "locked": 100.0},
            _seed(positions={"X": 100.0}, avg_cost={"X": 10.0}, last_prices={"X": 10.0}, locked={"X": 100.0}, lock_date=E_ISO),
            [_apply(None, None)],
            {
                "positions": 200.0, "eligible_qty": 100.0, "avg_cost": 5.0, "last_price": 5.0,
                "total_cost": 1000.0, "locked": 200.0, "receivable": 0.0, "cash": 0.0,
                "shares_added": 100.0, "delisted_qty": 0.0, "processed": True,
                "mark_empty_stock": 1000.0, "mark_empty_stale": 1,
            },
        )
    )
    specs.append(
        _spec(
            "lock_no_record_before_e100_c100",
            "lock",
            "no record date, lock created before the effective date: locked stays 100",
            bon_norec,
            {"eligible": 100.0, "current": 100.0, "avg_cost": 10.0, "last_price": 10.0, "locked": 100.0},
            _seed(positions={"X": 100.0}, avg_cost={"X": 10.0}, last_prices={"X": 10.0}, locked={"X": 100.0}, lock_date=S1_ISO),
            [_apply(None, None)],
            {
                "positions": 200.0, "eligible_qty": 100.0, "avg_cost": 5.0, "last_price": 5.0,
                "total_cost": 1000.0, "locked": 100.0, "receivable": 0.0, "cash": 0.0,
                "shares_added": 100.0, "delisted_qty": 0.0, "processed": True,
                "mark_empty_stock": 1000.0, "mark_empty_stale": 1,
            },
        )
    )
    specs.append(
        _spec(
            "reverse_locked_e200_c200",
            "lock",
            "reverse split with 100 of 200 shares T+1 locked: all locked shares consolidate to 50",
            rev,
            {"eligible": 200.0, "current": 200.0, "avg_cost": 10.0, "last_price": 10.0, "locked": 100.0},
            _seed(positions={"X": 200.0}, avg_cost={"X": 10.0}, last_prices={"X": 10.0}),
            [_apply("R", "close"), _set("locked", {"X": 100.0}), _set("lock_date", S1_ISO), _apply("E", "open")],
            {
                "positions": 100.0, "eligible_qty": 200.0, "avg_cost": 20.0, "last_price": 20.0,
                "total_cost": 2000.0, "locked": 50.0, "receivable": 0.0, "cash": 0.0,
                "shares_added": -100.0, "delisted_qty": 0.0, "processed": True,
                "mark_empty_stock": 2000.0, "mark_empty_stale": 1,
            },
        )
    )

    # --- combinations and idempotency ---
    specs.append(
        _spec(
            "partial_rebuy_e200_c200_avg11",
            "combination",
            "200 shares, sell 100 at 10, buy 100 at 12 -> 200 shares avg 11; ex 1:1 -> 400 shares avg 5.5, total 2200",
            bon,
            {"eligible": 200.0, "current": 200.0, "avg_cost": 11.0, "last_price": 12.0},
            _seed(positions={"X": 200.0}, avg_cost={"X": 11.0}, last_prices={"X": 12.0}),
            [_apply("R", "close"), _apply("E", "open")],
            {
                "positions": 400.0, "eligible_qty": 200.0, "avg_cost": 5.5, "last_price": 6.0,
                "total_cost": 2200.0, "locked": 0.0, "receivable": 0.0, "cash": 0.0,
                "shares_added": 200.0, "delisted_qty": 0.0, "processed": True,
                "mark_empty_stock": 2400.0, "mark_empty_stale": 1,
            },
        )
    )
    specs.append(
        _spec(
            "idempotent_bonus_repeat",
            "idempotency",
            "1-for-1 bonus applied many times (same phase, other phases, immediate, later dates): unchanged",
            bon,
            {"eligible": 100.0, "current": 100.0, "avg_cost": 10.0, "last_price": 10.0},
            _seed(positions={"X": 100.0}, avg_cost={"X": 10.0}, last_prices={"X": 10.0}),
            [
                _apply("R", "close"),
                _apply("E", "open"),
                _apply("E", "open"),
                _apply(None, None),
                _apply("2024-03-11", "open"),
                _apply("R", "close"),
                _apply("E", "open"),
            ],
            {
                "positions": 200.0, "eligible_qty": 100.0, "avg_cost": 5.0, "last_price": 5.0,
                "total_cost": 1000.0, "locked": 0.0, "receivable": 0.0, "cash": 0.0,
                "shares_added": 100.0, "delisted_qty": 0.0, "processed": True,
                "mark_empty_stock": 1000.0, "mark_empty_stale": 1,
            },
        )
    )
    specs.append(
        _spec(
            "idempotent_combo_repeat",
            "idempotency",
            "combined bonus+cash applied many times: one bonus, one price adjustment, one 100 payment",
            combo,
            {"eligible": 100.0, "current": 100.0, "avg_cost": 10.0, "last_price": 10.0},
            _seed(positions={"X": 100.0}, avg_cost={"X": 10.0}, last_prices={"X": 10.0}),
            [
                _apply("R", "close"),
                _apply("E", "open"),
                _apply("E", "open"),
                _apply("R", "close"),
                _apply("P", "open"),
                _apply("P", "open"),
                _apply(None, None),
                _apply("2024-03-11", "open"),
            ],
            {
                "positions": 150.0, "eligible_qty": 100.0, "avg_cost": 1000.0 / 150.0, "last_price": 10.0 / 1.5,
                "total_cost": 1000.0, "locked": 0.0, "receivable": 0.0, "cash": 100.0,
                "shares_added": 50.0, "delisted_qty": 0.0, "processed": True,
                "mark_empty_stock": 1000.0, "mark_empty_stale": 1,
                "mark_quote_stock": 1050.0, "mark_quote_stale": 0,
            },
            quote=7.0,
        )
    )
    return specs


# ---------------------------------------------------------------------------
# Pre-fix snapshot replay mode
# ---------------------------------------------------------------------------
def _run_replay_mode(args: argparse.Namespace) -> int:
    snapshot = Path(args.replay_old).resolve()
    sys.path.insert(0, str(snapshot))
    from quantlab.backtest.ledger import LedgerState, apply_event, mark

    module = sys.modules["quantlab.backtest.ledger"]
    module_path = Path(module.__file__).resolve()
    if not module_path.is_relative_to(snapshot):
        raise SystemExit(f"replay imported the wrong ledger: {module_path}")
    specs = json.loads(Path(args.specs).read_text(encoding="utf-8"))
    ledger = {
        "LedgerState": LedgerState,
        "apply_event": apply_event,
        "mark": mark,
        "module_file": str(module_path),
    }
    results = {str(spec["probe"]): _run_probe(spec, ledger) for spec in specs}
    payload = {
        "snapshot_root": str(snapshot),
        "module_file": str(module_path),
        "results": results,
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(_jsonable(payload), ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    return 0


def _run_snapshot_replay(specs: list[dict[str, Any]], snapshot: Path | None, run_dir: Path) -> dict[str, Any]:
    if snapshot is None or not Path(snapshot).is_dir():
        return {"available": False, "reason": f"pre-fix snapshot not found: {snapshot}"}
    specs_path = run_dir / f"{PREFIX}before_probe_specs.json"
    out_path = run_dir / f"{PREFIX}before_replay.json"
    _write_json(specs_path, specs)
    script = Path(__file__).resolve()
    cmd = [
        sys.executable,
        str(script),
        "--replay-old",
        str(Path(snapshot).resolve()),
        "--specs",
        str(specs_path),
        "--out",
        str(out_path),
    ]
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(Path(snapshot).resolve()),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=180,
        )
    except Exception as exc:
        return {"available": False, "reason": f"replay failed to start: {exc}"}
    if proc.returncode != 0 or not out_path.is_file():
        tail = (proc.stderr or proc.stdout or "")[-800:]
        return {"available": False, "reason": f"replay exit {proc.returncode}: {tail}"}
    payload = json.loads(out_path.read_text(encoding="utf-8"))
    payload["available"] = True
    payload["command"] = " ".join(str(part) for part in cmd)
    return payload


def _load_saved_before() -> list[dict[str, Any]]:
    path = ROOT / BEFORE_JSON_REL
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return []
    return data if isinstance(data, list) else []


OFFICIAL_PROBES = (
    "bonus_e0_c100",
    "bonus_e100_c50",
    "bonus_e100_c100",
    "bonus_e100_c0_stale",
)


def _saved_before_matches(saved: Mapping[str, Any], replayed: Mapping[str, Any] | None) -> bool | None:
    if replayed is None:
        return None
    pairs = (
        ("positions", "positions"),
        ("avg_cost", "avg_cost"),
        ("last_price", "last_price"),
        ("total_cost", "total_cost"),
    )
    return all(_values_match(saved.get(sk), replayed.get(rk)) for sk, rk in pairs)


# ---------------------------------------------------------------------------
# 320-cell total-book-cost conservation matrix
# ---------------------------------------------------------------------------
def _cost_matrix(ledger: Mapping[str, Any]) -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    for mult in (0.5, 1.5, 2.0, 3.0):
        for eligible in (0.0, 50.0, 100.0, 150.0):
            for current in (0.0, 25.0, 50.0, 100.0, 150.0):
                for avg_cost in (7.5, 10.0):
                    for last_price in (10.0, None):
                        seed = _seed(
                            positions={} if eligible == 0 else {"X": eligible},
                            avg_cost={"X": avg_cost} if eligible > 0 else {},
                            last_prices={"X": last_price} if last_price is not None else {},
                        )
                        spec = {
                            "probe": f"matrix_{mult}_{eligible}_{current}_{avg_cost}_{last_price}",
                            "event": _ev("CA-MATRIX", mult=mult),
                            "seed": seed,
                            "ops": [
                                _apply("R", "close"),
                                _set("positions", {"X": current} if current > 0 else {}),
                                _set("avg_cost", {"X": avg_cost} if current > 0 else {}),
                                _apply("E", "open"),
                            ],
                        }
                        actual = _run_probe(spec, ledger)
                        raw_qty = current + eligible * (mult - 1.0) if mult > 1.0 else current * mult
                        expected_qty = float(round(raw_qty)) if abs(raw_qty - round(raw_qty)) < 1e-8 else float(raw_qty)
                        expected_avg = (
                            current * avg_cost / expected_qty
                            if (current > 0.0 and expected_qty > 0.0)
                            else None
                        )
                        total_before = current * avg_cost if current > 0.0 else 0.0
                        actual_avg = actual["avg_cost"]
                        total_after = actual["positions"] * actual_avg if actual_avg is not None else 0.0
                        expected_last = last_price / mult if last_price is not None else None
                        conserved = abs(total_after - total_before) <= max(1e-8, 1e-12 * abs(total_before))
                        checks = [
                            _values_match(expected_qty, actual["positions"], rel=1e-12, abs_tol=1e-9),
                            _values_match(expected_avg, actual_avg, rel=1e-12, abs_tol=1e-12),
                            _values_match(total_before, total_after, rel=1e-9, abs_tol=1e-9),
                            _values_match(expected_last, actual["last_price"], rel=1e-12, abs_tol=1e-12),
                            conserved,
                        ]
                        rows.append(
                            {
                                "multiplier": mult,
                                "eligible": eligible,
                                "current": current,
                                "avg_cost_in": avg_cost,
                                "last_price_in": last_price,
                                "expected_positions": expected_qty,
                                "actual_positions": actual["positions"],
                                "expected_avg_cost": expected_avg,
                                "actual_avg_cost": actual_avg,
                                "expected_last_price": expected_last,
                                "actual_last_price": actual["last_price"],
                                "total_cost_before": total_before,
                                "total_cost_after": total_after,
                                "cost_conserved": bool(conserved),
                                "shares_added_expected": expected_qty - current,
                                "shares_added_actual": actual["shares_added"],
                                "passed": bool(all(checks)),
                            }
                        )
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# P2.2 scenario cost audit (replay trades through broker + ledger)
# ---------------------------------------------------------------------------
def _expected_scenario_cost(trades: pd.DataFrame, event: Mapping[str, Any], initial_cash: float) -> dict[str, Any]:
    mult = float(event["share_multiplier"])
    cash_ps = float(event["cash_per_share"])
    record = event["record_date"]
    effective = event["effective_date"]
    rows = [dict(row) for row in trades.to_dict("records")]
    dates = {pd.Timestamp(row["date"]) for row in rows}
    if record is not None:
        dates.add(pd.Timestamp(record))
    if effective is not None:
        dates.add(pd.Timestamp(effective))
    qty = 0.0
    avg: float | None = None
    last: float | None = None
    eligible = 0.0
    cash = float(initial_cash)
    ex_qty: float | None = None
    ex_avg: float | None = None
    ex_last: float | None = None
    for day in sorted(dates):
        if effective is not None and day == pd.Timestamp(effective):
            current = qty
            if abs(mult - 1.0) > 1e-15:
                raw = current + eligible * (mult - 1.0) if mult > 1.0 else current * mult
                new_qty = float(round(raw)) if abs(raw - round(raw)) < 1e-8 else float(raw)
                if abs(new_qty - current) > 1e-12:
                    if current > 0.0 and new_qty > 0.0 and avg is not None:
                        avg = current * avg / new_qty
                    elif current <= 0.0 and new_qty > 0.0:
                        avg = None
                    qty = new_qty
                if last is not None and last > 0.0:
                    last = last / mult
            ex_qty, ex_avg, ex_last = qty, avg, last
        for row in rows:
            if pd.Timestamp(row["date"]) != day:
                continue
            fill = float(row["fill_qty"])
            price = float(row["fill_price"])
            fee = float(row["fee"])
            notional = float(row["notional"])
            if str(row["side"]) == "buy":
                old_qty = qty
                old_avg = float(avg) if avg is not None else 0.0
                qty = old_qty + fill
                avg = (old_qty * old_avg + notional + fee) / qty if qty > 0 else None
                last = price
                cash -= notional + fee
            else:
                qty = qty - fill
                if qty <= 1e-9:
                    qty = 0.0
                    avg = None
                last = price
                cash += notional - fee
        if record is not None and day == pd.Timestamp(record):
            eligible = qty
    if ex_qty is None:
        ex_qty, ex_avg, ex_last = qty, avg, last
    after_ex = (
        any(pd.Timestamp(row["date"]) >= pd.Timestamp(effective) for row in rows)
        if effective is not None
        else False
    )
    return {
        "eligible": eligible,
        "qty": ex_qty,
        "avg_cost": ex_avg,
        "last_price": ex_last,
        "cash": cash,
        "cash_dividend_due": eligible * cash_ps if cash_ps > 0 else 0.0,
        "trades_after_ex": after_ex,
        "final_qty": qty,
        "final_avg_cost": avg,
    }


def _old_policy_after(pre_qty: float, pre_avg: float | None, pre_last: float | None, mult: float) -> tuple[float | None, float | None]:
    """v2 pre-fix formula: divide avg_cost and last price by mult when current > 0."""
    old_avg = pre_avg
    old_last = pre_last
    if pre_qty > 0.0:
        if pre_avg is not None and pre_avg > 0.0:
            old_avg = pre_avg / mult
        if pre_last is not None and pre_last > 0.0:
            old_last = pre_last / mult
    return old_avg, old_last


def _replay_scenario_cost(
    out: Mapping[str, Any],
    event: Mapping[str, Any],
    symbol: str,
    *,
    initial_cash: float,
    cost_bps: float,
    cal_start: Any,
    cal_end: Any,
    effective_date: Any,
    LedgerState: Any,
    apply_event: Any,
    fill_orders: Any,
) -> dict[str, Any]:
    state = LedgerState(cash=float(initial_cash))
    trades = out["trades"]
    trades_by_day: dict[pd.Timestamp, list[dict[str, Any]]] = {}
    for row in trades.to_dict("records"):
        trades_by_day.setdefault(pd.Timestamp(row["date"]), []).append(row)
    event_id = str(event["event_id"])
    qty_path: dict[pd.Timestamp, float] = {}
    pre_ex: dict[str, Any] | None = None
    ex_snapshot: dict[str, Any] | None = None
    trade_match_errors: list[str] = []
    eff_ts = pd.Timestamp(effective_date)
    rec_ts = pd.Timestamp(event["record_date"]) if event["record_date"] is not None else None
    pay_ts = pd.Timestamp(event["pay_date"]) if event["pay_date"] is not None else None
    event_dates = [d for d in (rec_ts, eff_ts, pay_ts) if d is not None]
    for day in pd.bdate_range(cal_start, cal_end):
        day = pd.Timestamp(day).normalize()
        state.begin_day(day)
        if day == eff_ts:
            pre_ex = {
                "qty": float(state.positions.get(symbol, 0.0)),
                "avg_cost": state.avg_cost.get(symbol),
                "last_price": state.last_prices.get(symbol),
            }
        if event_id not in state.processed_events:
            if not (event_dates and min(event_dates) > day):
                apply_event(state, event, date=day, phase="open")
        for row in trades_by_day.get(day, []):
            orders = pd.DataFrame(
                [
                    {
                        "symbol": symbol,
                        "side": str(row["side"]),
                        "requested_qty": float(row["requested_qty"]),
                    }
                ]
            )
            fills, rejects, state = fill_orders(
                orders,
                {symbol: {"open": float(row["fill_price"]), "status": "normal"}},
                state,
                {"cost_bps_each_side": float(cost_bps)},
                trade_date=day,
            )
            if not rejects.empty:
                trade_match_errors.append(f"reject on {day.date()}: {rejects.to_dict('records')}")
            if (
                len(fills) != 1
                or int(fills.iloc[0]["fill_qty"]) != int(row["fill_qty"])
                or abs(float(fills.iloc[0]["fill_price"]) - float(row["fill_price"])) > 1e-9
                or abs(float(fills.iloc[0]["fee"]) - float(row["fee"])) > 1e-6
            ):
                trade_match_errors.append(
                    f"fill mismatch on {day.date()}: engine {row} vs replay {fills.to_dict('records')}"
                )
        if rec_ts is not None and day == rec_ts and event_id not in state.processed_events:
            apply_event(state, event, date=day, phase="close")
        qty_path[day] = float(state.positions.get(symbol, 0.0))
        if day == eff_ts:
            rec = state.entitlements.get(event_id) or {}
            ex_snapshot = {
                "qty": float(state.positions.get(symbol, 0.0)),
                "avg_cost": state.avg_cost.get(symbol),
                "last_price": state.last_prices.get(symbol),
                "receivable": float(state.receivable),
                "cash": float(state.cash),
                "eligible": float(rec.get("eligible_qty", 0.0)),
                "shares_added": float(rec.get("shares_added", 0.0)),
                "processed": event_id in state.processed_events,
            }
    engine_pos = out["positions"]
    max_qty_error = 0.0
    for day in out["nav_daily"]["date"]:
        d = pd.Timestamp(day)
        sel = engine_pos.loc[(engine_pos["date"] == d) & (engine_pos["symbol"] == symbol)]
        engine_qty = float(sel.iloc[0]["qty"]) if len(sel) else 0.0
        max_qty_error = max(max_qty_error, abs(engine_qty - qty_path.get(d, 0.0)))
    return {
        "pre_ex": pre_ex,
        "ex": ex_snapshot,
        "qty_path": qty_path,
        "max_qty_path_error": float(max_qty_error),
        "trade_match_errors": trade_match_errors,
    }


def _scenario_cost_audit(p2: Any, outputs: Mapping[str, Any], fixture: Mapping[str, Any], *, LedgerState: Any, apply_event: Any, normalise_event: Any, fill_orders: Any) -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    for spec in p2.SCENARIO_SPECS:
        key = str(spec["key"])
        symbol = str(spec["symbol"])
        event_id = str(spec["event_id"])
        out = outputs[key]
        event_row = fixture["events"].loc[fixture["events"]["event_id"] == event_id].iloc[0].to_dict()
        event = normalise_event(event_row)
        expected = _expected_scenario_cost(out["trades"], event, float(p2.INITIAL_CASH))
        replay = _replay_scenario_cost(
            out,
            event,
            symbol,
            initial_cash=float(p2.INITIAL_CASH),
            cost_bps=float(p2.COST_BPS),
            cal_start=p2.CAL_START,
            cal_end=p2.CAL_END,
            effective_date=p2.EFFECTIVE_DATE,
            LedgerState=LedgerState,
            apply_event=apply_event,
            fill_orders=fill_orders,
        )
        pre = replay["pre_ex"]
        ex = replay["ex"]
        ex_price = float(p2.SYMBOL_EVENTS[symbol]["ex_price"])
        nav_e = out["nav_daily"].loc[out["nav_daily"]["date"] == p2.EFFECTIVE_DATE]
        engine_cash = float(nav_e.iloc[0]["cash"])
        engine_recv = float(nav_e.iloc[0]["receivable"])
        engine_stock = float(nav_e.iloc[0]["stock_value"])
        engine_qty = float(p2._pos_value(out, p2.EFFECTIVE_DATE, symbol))
        mult = float(event["share_multiplier"])
        old_avg, old_last = _old_policy_after(pre["qty"], pre["avg_cost"], pre["last_price"], mult)
        total_before = pre["qty"] * pre["avg_cost"] if (pre["qty"] > 0.0 and pre["avg_cost"] is not None) else 0.0
        total_after = ex["qty"] * ex["avg_cost"] if ex["avg_cost"] is not None else 0.0
        old_total = ex["qty"] * old_avg if old_avg is not None else 0.0
        expected_mark = expected["qty"] * ex_price
        cost_conserved = abs(total_after - total_before) <= max(1e-8, 1e-11 * abs(total_before))
        checks = {
            "eligible": _values_match(expected["eligible"], ex["eligible"], abs_tol=1e-9),
            "qty_expected_vs_ledger": _values_match(expected["qty"], ex["qty"], abs_tol=1e-9),
            "qty_expected_vs_engine": _values_match(expected["qty"], engine_qty, abs_tol=1e-9),
            "avg_cost": _values_match(expected["avg_cost"], ex["avg_cost"], rel=1e-9, abs_tol=1e-9),
            "last_price": _values_match(expected["last_price"], ex["last_price"], rel=1e-9, abs_tol=1e-9),
            "cost_conserved": bool(cost_conserved),
            "cash": _values_match(expected["cash"], engine_cash, abs_tol=1e-6),
            "receivable": _values_match(expected["cash_dividend_due"], engine_recv, abs_tol=1e-6),
            "stock_value": _values_match(expected_mark, engine_stock, abs_tol=1e-6),
            "qty_path": replay["max_qty_path_error"] <= 1e-9,
            "trade_replay": not replay["trade_match_errors"],
        }
        failures = [name for name, ok in checks.items() if not ok]
        rows.append(
            {
                "scenario": key,
                "strategy_id": spec["strategy_id"],
                "symbol": symbol,
                "event_id": event_id,
                "event_type": event["type"],
                "multiplier": mult,
                "cash_per_share": float(event["cash_per_share"]),
                "eligible_expected": expected["eligible"],
                "eligible_actual": ex["eligible"],
                "pre_ex_qty": pre["qty"],
                "pre_ex_avg_cost": pre["avg_cost"],
                "pre_ex_last_price": pre["last_price"],
                "ex_qty_expected": expected["qty"],
                "ex_qty_actual": ex["qty"],
                "ex_qty_actual_engine": engine_qty,
                "ex_avg_cost_expected": expected["avg_cost"],
                "ex_avg_cost_actual": ex["avg_cost"],
                "ex_avg_cost_old_policy": old_avg,
                "ex_last_price_expected": expected["last_price"],
                "ex_last_price_actual": ex["last_price"],
                "ex_last_price_old_policy": old_last,
                "ex_total_cost_expected": total_before,
                "ex_total_cost_actual": total_after,
                "ex_total_cost_old_policy": old_total,
                "cost_conserved": bool(cost_conserved),
                "ex_cash_expected": expected["cash"],
                "ex_cash_actual_engine": engine_cash,
                "ex_receivable_expected": expected["cash_dividend_due"],
                "ex_receivable_actual_engine": engine_recv,
                "ex_stock_value_expected": expected_mark,
                "ex_stock_value_actual_engine": engine_stock,
                "shares_added_expected": expected["qty"] - (pre["qty"] if pre["qty"] is not None else 0.0),
                "shares_added_actual": ex["shares_added"],
                "max_qty_path_error": replay["max_qty_path_error"],
                "trade_replay_ok": not replay["trade_match_errors"],
                "passed": bool(not failures),
                "failed_checks": ";".join(failures),
                "old_policy_note": "old policy = v2 pre-fix formula: avg_cost/mult and last_price/mult when current>0",
            }
        )
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# Main audit
# ---------------------------------------------------------------------------
def run_audit(root: str | None = None, before_snapshot: str | None = None, skip_before_replay: bool = False) -> dict[str, Any]:
    t0 = time.perf_counter()
    started_utc = pd.Timestamp.utcnow().isoformat()
    root_path = Path(root).resolve() if root is not None else ROOT
    run_dir = root_path / RUN_REL
    tables_dir = root_path / TABLE_REL
    run_dir.mkdir(parents=True, exist_ok=True)
    tables_dir.mkdir(parents=True, exist_ok=True)

    for path in (ROOT, ROOT / "scripts"):
        if str(path) not in sys.path:
            sys.path.insert(0, str(path))

    import p2_event_record_eligibility as p2
    from quantlab.artifacts import code_fingerprint, sha256_file, utc_now_iso
    from quantlab.backtest.broker import fill_orders
    from quantlab.backtest.ledger import LedgerState, apply_event, mark, normalise_event

    ledger = {
        "LedgerState": LedgerState,
        "apply_event": apply_event,
        "mark": mark,
        "module_file": str(Path(sys.modules["quantlab.backtest.ledger"].__file__).resolve()),
    }
    ledger_sha = sha256_file(ROOT / "quantlab" / "backtest" / "ledger.py")
    fingerprint = code_fingerprint()

    old_files_before, old_digest_before = _old_evidence_hashes(ROOT)
    old_evidence_df = pd.DataFrame(_old_evidence_cross_check(ROOT, old_files_before))
    critical_files = _critical_file_hashes(ROOT)

    # ---- 1. new-code cost probes -----------------------------------------
    specs = _probe_specs()
    new_results = {str(spec["probe"]): _run_probe(spec, ledger) for spec in specs}

    # ---- 2. pre-fix snapshot replay (optional, isolated subprocess) ------
    snapshot = Path(before_snapshot) if before_snapshot is not None else _default_snapshot()
    before_payload: dict[str, Any] = {"available": False, "reason": "disabled"}
    if not skip_before_replay:
        before_payload = _run_snapshot_replay(specs, snapshot, run_dir)
    before_results: dict[str, Any] = dict(before_payload.get("results", {})) if before_payload.get("available") else {}

    saved_before = _load_saved_before()
    official_saved = {
        probe: saved_before[index]
        for index, probe in enumerate(OFFICIAL_PROBES)
        if index < len(saved_before)
    }
    saved_matches: dict[str, bool | None] = {}
    for probe in OFFICIAL_PROBES:
        if probe in official_saved and before_results.get(probe) is not None:
            saved_matches[probe] = _saved_before_matches(official_saved[probe], before_results[probe])
        else:
            saved_matches[probe] = None
    # If the snapshot replay is unavailable, fall back to the saved before JSON
    # for the 4 official probes so the before/after table still shows them.
    before_source = "snapshot_replay" if before_results else ("saved_before_json" if official_saved else "unavailable")
    if not before_results and official_saved:
        for probe, saved in official_saved.items():
            before_results[probe] = {
                "positions": saved.get("positions"),
                "avg_cost": saved.get("avg_cost"),
                "last_price": saved.get("last_price"),
                "total_cost": saved.get("total_cost"),
            }

    probe_rows: list[dict[str, Any]] = []
    probe_assertions = 0
    for spec in specs:
        probe = str(spec["probe"])
        after = new_results[probe]
        before = before_results.get(probe)
        expected = spec["expected"]
        probe_assertions += len(expected)
        failures = _compare_expected(expected, after)
        inputs = spec.get("inputs", {})
        row: dict[str, Any] = {
            "probe": probe,
            "group": spec["group"],
            "description": spec["description"],
            "eligible": inputs.get("eligible"),
            "current": inputs.get("current"),
            "multiplier": spec["event"].get("share_multiplier"),
            "cash_per_share": spec["event"].get("cash_per_share"),
            "initial_avg_cost": inputs.get("avg_cost"),
            "initial_last_price": inputs.get("last_price"),
            "initial_locked": inputs.get("locked", 0.0),
            "before_positions": before.get("positions") if before else None,
            "after_positions": after["positions"],
            "expected_positions": expected.get("positions"),
            "before_avg_cost": before.get("avg_cost") if before else None,
            "after_avg_cost": after["avg_cost"],
            "expected_avg_cost": expected.get("avg_cost"),
            "before_last_price": before.get("last_price") if before else None,
            "after_last_price": after["last_price"],
            "expected_last_price": expected.get("last_price"),
            "before_total_cost": before.get("total_cost") if before else None,
            "after_total_cost": after["total_cost"],
            "expected_total_cost": expected.get("total_cost"),
            "before_locked": before.get("locked") if before else None,
            "after_locked": after["locked"],
            "expected_locked": expected.get("locked"),
            "before_receivable": before.get("receivable") if before else None,
            "after_receivable": after["receivable"],
            "expected_receivable": expected.get("receivable"),
            "before_cash": before.get("cash") if before else None,
            "after_cash": after["cash"],
            "expected_cash": expected.get("cash"),
            "before_shares_added": before.get("shares_added") if before else None,
            "after_shares_added": after["shares_added"],
            "expected_shares_added": expected.get("shares_added"),
            "before_delisted_qty": before.get("delisted_qty") if before else None,
            "after_delisted_qty": after["delisted_qty"],
            "expected_delisted_qty": expected.get("delisted_qty"),
            "before_mark_empty_stock": before.get("mark_empty_stock") if before else None,
            "after_mark_empty_stock": after["mark_empty_stock"],
            "expected_mark_empty_stock": expected.get("mark_empty_stock"),
            "after_mark_empty_stale": after["mark_empty_stale"],
            "expected_mark_empty_stale": expected.get("mark_empty_stale"),
            "before_processed": before.get("processed") if before else None,
            "after_processed": after["processed"],
            "expected_processed": expected.get("processed"),
            "before_source": before_source if before else "",
            "saved_before_matches_replay": saved_matches.get(probe) if spec.get("before_official") else None,
            "passed_after": bool(not failures),
            "failed_checks": "; ".join(failures),
        }
        if spec.get("quote") is not None:
            row["before_mark_quote_stock"] = before.get("mark_quote_stock") if before else None
            row["after_mark_quote_stock"] = after["mark_quote_stock"]
            row["expected_mark_quote_stock"] = expected.get("mark_quote_stock")
            row["after_mark_quote_stale"] = after["mark_quote_stale"]
            row["expected_mark_quote_stale"] = expected.get("mark_quote_stale")
        probe_rows.append(row)
    probes_df = pd.DataFrame(probe_rows)

    # ---- 3. 320-cell matrix ----------------------------------------------
    matrix_df = _cost_matrix(ledger)

    # ---- 4. existing P2.2 fixture: 500 hand checks + 51 probes -----------
    fixture = p2.build_fixture()
    outputs = p2.run_p2_scenarios()
    checks = p2.compute_hand_checks()
    hand_passed = int(checks["passed"].sum())
    hand_total = int(len(checks))
    summary_df = p2.scenario_summary(checks, outputs)
    entitlement_df = p2.entitlement_audit(checks, outputs)
    timeline_df = p2.timeline_table(outputs)
    bug_df = p2.bug_repro_table(outputs)
    identity_df = p2.identity_table(outputs)
    probe_checks = p2.evaluate_ledger_probe()
    probe_passed = int(probe_checks["passed"].sum())
    probe_total = int(len(probe_checks))
    minimal = p2.minimal_ledger_repro()
    minimal_df = p2.minimal_repro_table(minimal)
    events01 = p2.events01_baseline()

    # ---- 5. scenario cost audit ------------------------------------------
    scenario_cost_df = _scenario_cost_audit(
        p2,
        outputs,
        fixture,
        LedgerState=LedgerState,
        apply_event=apply_event,
        normalise_event=normalise_event,
        fill_orders=fill_orders,
    )

    # ---- 6. old evidence must be untouched --------------------------------
    old_files_after, old_digest_after = _old_evidence_hashes(ROOT)
    old_evidence_unchanged = old_files_before == old_files_after

    # ---- write tables (same content to runs/ and reports/tables/) --------
    table_map: dict[str, pd.DataFrame] = {
        f"{PREFIX}probes.csv": probes_df,
        f"{PREFIX}matrix.csv": matrix_df,
        f"{PREFIX}scenario_cost_audit.csv": scenario_cost_df,
        f"{PREFIX}hand_checks.csv": checks,
        f"{PREFIX}probe_checks.csv": probe_checks,
        f"{PREFIX}scenario_summary.csv": summary_df,
        f"{PREFIX}entitlement_audit.csv": entitlement_df,
        f"{PREFIX}identity.csv": identity_df,
        f"{PREFIX}timeline.csv": timeline_df,
        f"{PREFIX}bug_repro.csv": bug_df,
        f"{PREFIX}minimal_repro.csv": minimal_df,
        f"{PREFIX}old_evidence.csv": old_evidence_df,
    }
    written: list[Path] = []
    for extra in (
        run_dir / f"{PREFIX}before_probe_specs.json",
        run_dir / f"{PREFIX}before_replay.json",
    ):
        if extra.is_file():
            written.append(extra)
    for name, frame in table_map.items():
        _write_csv(frame, run_dir / name)
        _write_csv(frame, tables_dir / name)
        written.extend([run_dir / name, tables_dir / name])

    events01_path_run = run_dir / f"{PREFIX}events01_baseline.json"
    events01_path_tbl = tables_dir / f"{PREFIX}events01_baseline.json"
    _write_json(events01_path_run, events01)
    _write_json(events01_path_tbl, events01)
    written.extend([events01_path_run, events01_path_tbl])

    before_summary = {
        "available": bool(before_payload.get("available")),
        "reason": before_payload.get("reason"),
        "snapshot_root": before_payload.get("snapshot_root") or (str(snapshot) if snapshot is not None else None),
        "module_file": before_payload.get("module_file"),
        "command": before_payload.get("command"),
        "saved_before_json": str(BEFORE_JSON_REL),
        "saved_before_matches_replay": {
            k: v for k, v in saved_matches.items() if v is not None
        },
    }
    counts = {
        "hand_checks": {"n": hand_total, "passed": hand_passed, "failed": hand_total - hand_passed},
        "ledger_probe_checks": {"n": probe_total, "passed": probe_passed, "failed": probe_total - probe_passed},
        "cost_probes": {
            "n": int(len(probes_df)),
            "passed": int(probes_df["passed_after"].sum()),
            "failed": int((~probes_df["passed_after"]).sum()),
            "assertions": int(probe_assertions),
        },
        "cost_matrix": {
            "n": int(len(matrix_df)),
            "passed": int(matrix_df["passed"].sum()),
            "failed": int((~matrix_df["passed"]).sum()),
            "cost_conserved": int(matrix_df["cost_conserved"].sum()),
        },
        "scenario_cost": {
            "n": int(len(scenario_cost_df)),
            "passed": int(scenario_cost_df["passed"].sum()),
            "failed": int((~scenario_cost_df["passed"]).sum()),
            "cost_conserved": int(scenario_cost_df["cost_conserved"].sum()),
        },
        "events01": {
            "n": int(events01.get("n_checks", 0)),
            "passed": int(events01.get("n_passed", 0)),
            "failed": int(events01.get("n_checks", 0)) - int(events01.get("n_passed", 0)),
        },
        "minimal_repro": {
            "n": int(len(minimal_df)),
            "passed": int(minimal_df["passed_after"].sum()),
            "failed": int((~minimal_df["passed_after"]).sum()),
        },
        "scenario_summary": {
            "n": int(len(summary_df)),
            "passed": int(summary_df["all_checks_pass"].sum()),
            "failed": int((~summary_df["all_checks_pass"]).sum()),
        },
        "identity": {
            "n": int(len(identity_df)),
            "equity_identity_ok": int(identity_df["equity_identity_ok"].sum()),
            "cashflow_ok": int(identity_df["cashflow_ok"].sum()),
            "fees_ok": int(identity_df["fees_ok"].sum()),
        },
    }
    checks_summary = {
        "audit": "P2.2 v2.1 corporate-action cost accounting (T4)",
        "synthetic_only": True,
        "disclaimer": "合成数据，仅用于方法与工程验证（SYNTHETIC ENGINEERING VALIDATION ONLY）",
        "generated_at_utc": started_utc,
        "finished_at_utc": utc_now_iso(),
        "root": str(root_path),
        "code_fingerprint": fingerprint,
        "ledger_sha256": ledger_sha,
        "ledger_module_file": ledger["module_file"],
        "before_snapshot": before_summary,
        "counts": counts,
        "old_evidence": {
            "patterns": list(OLD_EVIDENCE_PATTERNS),
            "files": len(old_files_before),
            "digest_before": old_digest_before,
            "digest_after": old_digest_after,
            "unchanged": bool(old_evidence_unchanged),
            "baseline_manifest_checked": int((old_evidence_df["in_baseline_manifest"] == True).sum()) if len(old_evidence_df) else 0,
            "baseline_manifest_matched": int((old_evidence_df["matches_baseline_manifest"] == True).sum()) if len(old_evidence_df) else 0,
            "baseline_manifest_mismatched": int((old_evidence_df["matches_baseline_manifest"] == False).sum()) if len(old_evidence_df) else 0,
            "not_in_baseline_manifest": [str(p) for p in old_evidence_df.loc[old_evidence_df["in_baseline_manifest"] == False, "path"].tolist()] if len(old_evidence_df) else [],
        },
        "critical_files": critical_files,
        "cost_policy": {
            "bonus_shares": "bonus = eligible_qty * (multiplier - 1); zero incremental cost",
            "cost_conservation": "qty_after * avg_cost_after = qty_before * avg_cost_before",
            "avg_cost_after": "current_qty * avg_cost_before / new_qty when current_qty > 0 and avg_cost exists",
            "flat_position_bonus": "current_qty == 0 and bonus > 0 -> avg_cost removed (no old cost basis)",
            "unentitled": "eligible_qty == 0 -> new_qty = current_qty, avg_cost unchanged",
            "reverse_split": "new_qty = current_qty * multiplier; new_avg = old_avg / multiplier",
            "last_price": "positive last_prices divided by multiplier regardless of current_qty",
            "locked": "mult>1: locked + min(locked, eligible)*(mult-1) only when lock_date == record_date (or effective_date when no record date); mult<1: locked*mult; clamped to [0, new_qty]",
            "idempotency": "rec['applied'] guard + processed_events/entitlements; no double shares, cash, cost or price adjustment",
        },
        "outputs": {
            "run_dir": str(run_dir),
            "tables_dir": str(tables_dir),
            "prefix": PREFIX,
        },
    }
    all_passed = (
        hand_passed == hand_total
        and probe_passed == probe_total
        and counts["cost_probes"]["failed"] == 0
        and counts["cost_matrix"]["failed"] == 0
        and counts["cost_matrix"]["cost_conserved"] == len(matrix_df)
        and counts["scenario_cost"]["failed"] == 0
        and counts["scenario_cost"]["cost_conserved"] == len(scenario_cost_df)
        and counts["events01"]["failed"] == 0
        and counts["minimal_repro"]["failed"] == 0
        and counts["scenario_summary"]["failed"] == 0
        and counts["identity"]["equity_identity_ok"] == len(identity_df)
        and counts["identity"]["cashflow_ok"] == len(identity_df)
        and counts["identity"]["fees_ok"] == len(identity_df)
        and old_evidence_unchanged
        and all(v is not False for v in saved_matches.values())
    )
    checks_summary["all_passed"] = bool(all_passed)
    checks_summary["runtime_seconds"] = round(time.perf_counter() - t0, 3)

    checks_path_run = run_dir / f"{PREFIX}checks.json"
    checks_path_tbl = tables_dir / f"{PREFIX}checks.json"
    _write_json(checks_path_run, checks_summary)
    _write_json(checks_path_tbl, checks_summary)
    written.extend([checks_path_run, checks_path_tbl])

    # manifest of every file written (hashes), excluding the manifests themselves
    file_entries: list[dict[str, Any]] = []
    for path in sorted(set(written)):
        if not path.is_file():
            continue
        rel = path.relative_to(root_path).as_posix() if path.is_relative_to(root_path) else str(path)
        file_entries.append(
            {
                "path": rel,
                "bytes": int(path.stat().st_size),
                "sha256": _sha256_file(path),
            }
        )
    manifest = {
        "audit": checks_summary["audit"],
        "generated_at_utc": checks_summary["finished_at_utc"],
        "code_fingerprint": fingerprint,
        "ledger_sha256": ledger_sha,
        "before_snapshot_ledger_sha256": (
            sha256_file(Path(before_payload["module_file"]))
            if before_payload.get("available") and before_payload.get("module_file")
            else None
        ),
        "old_evidence_unchanged": bool(old_evidence_unchanged),
        "old_evidence_digest": old_digest_after,
        "files": file_entries,
    }
    manifest_run = run_dir / f"{PREFIX}manifest.json"
    manifest_tbl = tables_dir / f"{PREFIX}manifest.json"
    _write_json(manifest_run, manifest)
    _write_json(manifest_tbl, manifest)

    checks_summary["manifest"] = {
        "run": str(manifest_run),
        "table": str(manifest_tbl),
        "n_files": len(file_entries),
    }
    # Refresh checks.json with the manifest paths (manifest hashes cover the
    # earlier checks.json; the updated file hashes are stable enough to report
    # in the console/manifest only, so keep the manifest as the hash authority).
    return checks_summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="P2.2 v2.1 corporate-action cost accounting audit")
    parser.add_argument("--root", default=None, help="output root (default: repository root)")
    parser.add_argument("--before-snapshot", default=None, help="pre-fix source snapshot root")
    parser.add_argument("--skip-before-replay", action="store_true", help="do not replay the pre-fix snapshot")
    parser.add_argument("--replay-old", default=None, help=argparse.SUPPRESS)
    parser.add_argument("--specs", default=None, help=argparse.SUPPRESS)
    parser.add_argument("--out", default=None, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.replay_old:
        if not args.specs or not args.out:
            parser.error("--replay-old requires --specs and --out")
        return _run_replay_mode(args)
    summary = run_audit(args.root, args.before_snapshot, args.skip_before_replay)
    print(json.dumps(_jsonable({"all_passed": summary["all_passed"], "counts": summary["counts"], "run_dir": summary["outputs"]["run_dir"], "tables_dir": summary["outputs"]["tables_dir"], "runtime_seconds": summary["runtime_seconds"], "old_evidence_unchanged": summary["old_evidence"]["unchanged"]}), ensure_ascii=False, indent=2))
    return 0 if summary["all_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
