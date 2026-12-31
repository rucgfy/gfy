"""Task identity and cache-validation helpers for synthetic v2 experiments.

P0.3 requirement: a cached per-seed result may be skipped only when its full
identity matches, its structure is complete, dates are unique, every strategy
is present, numbers are finite and ledger identities hold.  Legacy v1 records
without an identity field are readable as historical inputs but are never
accepted as a v2 cache.

v2.1 hardening (task T2):
* every identity hash is recomputed (effective_config_sha256 and full
  identity_sha256) and every identity field is compared against the plan;
* semantic checks cover Rank IC range, eligible-pool sample size, the protocol
  calendar (signal/entry/next_entry dates), equity chains and every summary
  metric that can be rebuilt from monthly_returns;
* new production records carry meta.content_digest, a per-file sidecar
  (<raw>.json.sha256.json) and a run-level content_manifest.json;
* restore, aggregate and analysis share validate_v2_record; a supplied
  ``validation`` object is never trusted by validate_aggregate;
* old runs without production-time bindings are marked ``legacy_absent`` and
  may only be bound through the frozen pre-existing analysis-identity anchors.
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np
import pandas as pd

from ..artifacts import (
    PROJECT_ROOT,
    canonical_json,
    code_fingerprint as current_code_fingerprint,
    hash_object,
    sha256_file,
    utc_now_iso,
)
from ..backtest.fees import fee_schedule_enabled

TASK_IDENTITY_SCHEMA = 1
RECORD_SCHEMA_VERSION = 2
ANALYSIS_SCHEMA_VERSION = 2
CONTENT_BINDING_SCHEMA_VERSION = 1

# Production-time content binding constants.
CONTENT_SIDECAR_SUFFIX = ".sha256.json"
CONTENT_MANIFEST_NAME = "content_manifest.json"
CONTENT_SIDECAR_KIND = "quantlab_raw_content_sidecar"
CONTENT_MANIFEST_KIND = "quantlab_run_content_manifest"
CONTENT_DIGEST_ALGO = "sha256(canonical_json(record without meta.content_digest,took_s,finished_utc))"
CONTENT_DIGEST_EXCLUDED_META_FIELDS: tuple[str, ...] = ("content_digest", "took_s", "finished_utc")

# v2.1.1: strict new-format bindings.  Production sidecars/manifests written
# by synthetic_v2.write_content_sidecar / write_content_manifest always carry
# these fields; missing or non-object JSON is corruption, never "pending".
CONTENT_SIDECAR_REQUIRED_FIELDS: tuple[str, ...] = (
    "schema_version", "kind", "raw_file", "bytes", "sha256",
    "identity_sha256", "content_digest", "written_utc",
    "record_schema_version", "code_fingerprint",
)
CONTENT_MANIFEST_REQUIRED_ENTRY_FIELDS: tuple[str, ...] = (
    "raw_file", "bytes", "sha256", "identity_sha256", "content_digest",
    "written_utc", "sidecar", "sidecar_sha256", "record_schema_version",
)


class TaskIdentity(dict):
    """Expected task identity carrying a non-serialized expected-suite context.

    The identity hash and the serialized record deliberately include only
    mapping items, so historical identity hashes do not change.  Production
    builders attach the expected suite (formal/reference/pilot) here; callers
    holding a plain dict can still pass ``expected_suite=`` explicitly.
    """

    def __init__(self, *args: Any, expected_suite: str | None = None, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.expected_suite = None if expected_suite is None else str(expected_suite)


def with_expected_suite(identity: Mapping[str, Any], suite: str | None) -> TaskIdentity:
    """Return an expected identity mapping that remembers which suite it is for."""

    if isinstance(identity, TaskIdentity) and identity.expected_suite == (None if suite is None else str(suite)):
        return identity
    return TaskIdentity(identity, expected_suite=suite)

# Frozen synthetic v2 protocol: each month the eligible long pool has at most
# 60 names (all 1,270 legacy raw records have n == 60).  This is a protocol
# bound, not a per-file hint; n must be a positive integer <= 60.
ELIGIBLE_POOL_MAX = 60
RANK_IC_MIN = -1.0
RANK_IC_MAX = 1.0

# Tolerance policy (absolute, relative).  Relative tolerance is applied to
# max(1, |a|, |b|).  Old 1,270 raw records have max ledger/summary error
# 1.2e-10 (total_fees, daily-vs-monthly sum), so these bounds are strict:
# ledger return/gross 1e-9 abs + 1e-8 rel; fee_drag 1e-12 abs + 1e-8 rel;
# equity chain/initial equity 1e-6 abs + 1e-9 rel; summary 1e-9 abs + 1e-8 rel;
# total_fees 1e-6 abs + 1e-8 rel.  ``tol`` may only tighten the 1e-8 rel bound.
LEDGER_ATOL = 1e-9
LEDGER_RTOL = 1e-8
FEE_DRAG_ATOL = 1e-12
EQUITY_ATOL = 1e-6
EQUITY_RTOL = 1e-9
INITIAL_EQUITY_ATOL = 1e-6
SUMMARY_ATOL = 1e-9
SUMMARY_RTOL = 1e-8
TOTAL_FEES_ATOL = 1e-6
TOTAL_FEES_RTOL = 1e-8
SUMMARY_MAX_ANNUALIZED_VOLATILITY = 10.0
SUMMARY_MAX_ABS_SHARPE = 100.0

# Pre-existing, frozen external anchors for legacy v2 runs that were produced
# before production-time content binding existed.  These files are never
# rewritten by v2.1; their input SHA-256 lists are used read-only.
FROZEN_LEGACY_ANALYSIS_IDENTITY_PATHS: tuple[str, ...] = (
    "reports/synthetic_v2/tables/v2_formal_analysis_identity.json",
    "reports/synthetic_v2/tables/v2_pilot_analysis_identity.json",
)

V2_MODELS: tuple[str, ...] = ("equal_score", "ridge", "lightgbm", "ridge_c2")
V2_STRATEGIES: tuple[str, ...] = (
    "A_equal_weight",
    "B_equal_score",
    "C_ridge",
    "D_lightgbm",
    "C2_ridge_interaction",
)
DEFAULT_TRADING_UNIT: dict[str, int] = {"buy_min": 100, "buy_step": 100, "sell_step": 100}
DEFAULT_C2_SPEC: dict[str, Any] = {
    "name": "interaction_pct",
    "factor_name": "INTERACTION",
    "column": "INTERACTION_pct",
    "momentum_factors": ["MOM20", "MOM60", "MOM120"],
    "low_vol_factors": ["VOL20", "VOL60"],
    "z_ddof": 1,
    "clip": 3.0,
    "scope": "visible eligible cross-section in the scoring panel",
    "formula": "Z(Z(mean(MOM pct)) * Z(mean(low-vol pct)))",
}
DEFAULT_FEATURE_SPEC: dict[str, Any] = {
    "factors": ["MOM20", "MOM60", "MOM120", "REV5", "VOL20", "VOL60", "TURN20", "TURN60"],
    "signs": [1, 1, 1, 1, -1, -1, -1, -1],
    "c2": DEFAULT_C2_SPEC,
}
REQUIRED_SUMMARY_REBUILD_FIELDS: tuple[str, ...] = (
    "n_months",
    "annualized_return",
    "mean_monthly_return",
    "monthly_win_rate",
    "total_return",
    "total_fees",
    "mean_turnover_one_way",
)


def _json_safe(obj: Any) -> Any:
    if isinstance(obj, Mapping):
        return {str(k): _json_safe(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_json_safe(v) for v in obj]
    if isinstance(obj, pd.Timestamp):
        return pd.Timestamp(obj).isoformat()
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, (np.floating, float)):
        value = float(obj)
        return value if math.isfinite(value) else None
    if isinstance(obj, (np.bool_, bool)):
        return bool(obj)
    if obj is None or isinstance(obj, (str, int)):
        return obj
    if isinstance(obj, Path):
        return str(obj)
    return str(obj)


def _resolve_fees(cfg: Mapping[str, Any]) -> dict[str, Any]:
    fees_cfg = cfg.get("fees")
    enabled = bool(fee_schedule_enabled(fees_cfg))
    out: dict[str, Any] = {
        "structured_fees_enabled": enabled,
        "cost_bps_each_side": float(cfg.get("cost_bps_each_side", 0.0)),
    }
    if enabled:
        out["fees"] = _json_safe(fees_cfg)
    else:
        out["model"] = "legacy_fixed_bps"
    return out


def _eval_years(cfg: Mapping[str, Any]) -> list[int]:
    resolved = cfg.get("resolved")
    if isinstance(resolved, Mapping):
        sample = resolved.get("sample")
        if isinstance(sample, Mapping) and sample.get("eval_years"):
            return [int(y) for y in sample["eval_years"]]
    return [2020, 2021, 2022, 2023, 2024]


_SCHEDULE_CACHE: dict[tuple[str, str, str, tuple[int, ...]], tuple[list[dict[str, str]], set[str]]] = {}


def _schedule_and_calendar(cfg: Mapping[str, Any]) -> tuple[list[dict[str, str]], set[str]]:
    """Build (and cache) the business-day schedule and calendar date set."""

    from ..data.calendar import build_schedule

    years = tuple(_eval_years(cfg))
    key = (str(cfg["warmup_start"]), str(cfg["signal_start"]), str(cfg["dev_end"]), years)
    cached = _SCHEDULE_CACHE.get(key)
    if cached is not None:
        return cached
    dates = pd.bdate_range(str(cfg["warmup_start"]), str(cfg["dev_end"]))
    calendar = pd.DataFrame({"date": dates, "is_trading_day": True})
    schedule = build_schedule(
        calendar, str(cfg["signal_start"]), str(cfg["dev_end"]), data_end=str(cfg["dev_end"])
    )
    sched = schedule.loc[pd.to_datetime(schedule["signal_date"]).dt.year.isin(set(years))]
    rows: list[dict[str, str]] = []
    for row in sched.itertuples(index=False):
        rows.append({
            "signal_date": pd.Timestamp(row.signal_date).strftime("%Y-%m-%d"),
            "entry_date": pd.Timestamp(row.entry_date).strftime("%Y-%m-%d"),
            "next_signal_date": pd.Timestamp(row.next_signal_date).strftime("%Y-%m-%d"),
            "next_entry_date": pd.Timestamp(row.next_entry_date).strftime("%Y-%m-%d"),
        })
    cal_set = {pd.Timestamp(d).strftime("%Y-%m-%d") for d in dates}
    result = (rows, cal_set)
    _SCHEDULE_CACHE[key] = result
    return result


def expected_schedule_dates(cfg: Mapping[str, Any]) -> list[dict[str, str]]:
    """Rebuild the protocol schedule (58 rows for sim42) from effective config.

    The synthetic v2 market calendar is the Monday-Friday business-day calendar
    from warmup_start to dev_end (the same construction used by
    expected_eval_dates and by all 1,270 legacy raw records).  Each returned row
    has signal_date, entry_date, next_signal_date and next_entry_date as
    YYYY-MM-DD strings, restricted to the evaluation years.
    """

    rows, _calendar = _schedule_and_calendar(cfg)
    return [dict(row) for row in rows]


def expected_eval_dates(cfg: Mapping[str, Any]) -> list[str]:
    """Return the 58 expected evaluation signal dates (YYYY-MM-DD) for sim42 dev."""

    return [row["signal_date"] for row in expected_schedule_dates(cfg)]


def make_task_identity(
    cfg: Mapping[str, Any],
    protocol: Mapping[str, Any],
    *,
    scenario: str,
    strength: float | None,
    seed: int,
    protocol_sha256: str,
    strategies: Sequence[str] = V2_STRATEGIES,
    models: Sequence[str] = V2_MODELS,
    trading_unit: Mapping[str, Any] | None = None,
    dgp_version: str = "phase2_dgp_v1",
    code_fingerprint: str | None = None,
    signal_dates: Sequence[str] | None = None,
    expected_months: int = 58,
) -> dict[str, Any]:
    """Build the full, reviewable identity of one (scenario, strength, seed) task."""

    scenario_norm = str(scenario).strip().lower()
    if scenario_norm in {"null", "vol_regime"}:
        strength_value = None
    else:
        if strength is None:
            raise ValueError(f"strength is required for scenario {scenario_norm!r}")
        strength_value = float(strength)
    seed_int = int(seed)
    unit = _json_safe(dict(trading_unit or DEFAULT_TRADING_UNIT))
    if signal_dates is None:
        signal_dates = expected_eval_dates(cfg)
    dates = [str(d) for d in signal_dates]
    mc = cfg.get("models_config") or {}
    model_seed = int(mc.get("lgbm_random_state", 42))
    cfg_safe = _json_safe(dict(cfg))
    cfg_safe.pop("config_path", None)
    cfg_safe["seed"] = seed_int
    effective_config = {
        **cfg_safe,
        "resolved": {
            "data_seed": seed_int,
            "model_seed": model_seed,
            "fee_model": _resolve_fees(cfg),
            "trading_unit": unit,
            "dgp": {
                "name": "synthetic_phase2_dgp",
                "version": dgp_version,
                "scenario": scenario_norm,
                "strength": strength_value,
            },
            "sample": {
                "signal_start": str(cfg["signal_start"]),
                "dev_end": str(cfg["dev_end"]),
                "eval_years": [2020, 2021, 2022, 2023, 2024],
                "n_months_expected": int(expected_months),
                "signal_dates": dates,
            },
            "c2": _json_safe(protocol.get("c2", DEFAULT_C2_SPEC)),
            "minvar": False,
        },
    }
    feature_spec = _json_safe(protocol.get("feature_spec", DEFAULT_FEATURE_SPEC))
    model_spec = {
        "models": list(models),
        "ridge_alphas": list(mc.get("ridge_alphas", [])),
        "lgbm_num_leaves": list(mc.get("lgbm_num_leaves", [])),
        "lgbm_n_estimators": mc.get("lgbm_n_estimators"),
        "lgbm_learning_rate": mc.get("lgbm_learning_rate"),
        "lgbm_random_state": model_seed,
        "selection_metric": "mean_monthly_rank_ic",
    }
    identity: dict[str, Any] = {
        "schema_version": TASK_IDENTITY_SCHEMA,
        "protocol_version": str(protocol.get("version")),
        "protocol_sha256": str(protocol_sha256),
        "code_fingerprint": str(
            code_fingerprint or protocol.get("code_fingerprint") or current_code_fingerprint()
        ),
        "effective_config": effective_config,
        "effective_config_sha256": hash_object(effective_config),
        "market_mechanism": {
            "name": scenario_norm,
            "dgp_version": dgp_version,
            "scenario": scenario_norm,
            "strength": strength_value,
        },
        "signal_strength": strength_value,
        "data_seed": seed_int,
        "model_seed": model_seed,
        "strategies": list(strategies),
        "models": list(models),
        "feature_spec": feature_spec,
        "model_spec": model_spec,
        "sample": effective_config["resolved"]["sample"],
        "top_k": int(cfg["top_k"]),
        "min_names": int(cfg["min_names"]),
        "fees": effective_config["resolved"]["fee_model"],
        "trading_unit": unit,
        "minvar": False,
    }
    identity["identity_sha256"] = hash_object(identity)
    return identity


def identity_mismatch_details(expected: Mapping[str, Any], actual: Mapping[str, Any]) -> list[str]:
    """Human-readable list of identity fields that differ (all fields included)."""

    if not isinstance(actual, Mapping):
        return ["identity_not_a_mapping"]
    diffs: list[str] = []
    expected_keys = set(expected)
    actual_keys = set(actual)
    if expected_keys - actual_keys:
        diffs.append(f"missing_keys: {sorted(expected_keys - actual_keys)}")
    if actual_keys - expected_keys:
        diffs.append(f"extra_keys: {sorted(actual_keys - expected_keys)}")
    for key in sorted(expected_keys - {"identity_sha256"}):
        if canonical_json(expected.get(key)) != canonical_json(actual.get(key)):
            ev = str(expected.get(key))
            av = str(actual.get(key))
            if len(ev) > 160:
                ev = ev[:160] + "..."
            if len(av) > 160:
                av = av[:160] + "..."
            diffs.append(f"{key}: expected {ev} got {av}")
    if expected.get("identity_sha256") != actual.get("identity_sha256"):
        diffs.append("identity_sha256 differs")
    if not diffs:
        diffs.append("identity_sha256 differs")
    return diffs


def _tol_ok(a: float, b: float, *, atol: float = 1e-8, rtol: float = 1e-7) -> bool:
    return bool(np.isfinite(a) and np.isfinite(b) and abs(a - b) <= atol + rtol * max(1.0, abs(a), abs(b)))


def _as_float(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def _as_int(value: Any) -> int | None:
    """Return an integer for int or integer-valued finite float; never bool."""

    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, np.integer)):
        return int(value)
    if isinstance(value, (float, np.floating)):
        fv = float(value)
        if math.isfinite(fv) and fv.is_integer():
            return int(fv)
    return None


# ---------------------------------------------------------------------------
# Production-time content binding helpers
# ---------------------------------------------------------------------------


def content_digest_payload(rec: Any) -> Any:
    """Record content covered by meta.content_digest.

    Volatile fields are excluded: meta.content_digest itself, meta.took_s and
    meta.finished_utc.  Everything else (data, identity, meta inputs digests,
    model_trials, fold_audit, ...) is covered by canonical JSON.
    """

    if not isinstance(rec, Mapping):
        return rec
    out = dict(rec)
    meta = out.get("meta")
    if isinstance(meta, Mapping):
        meta_out = dict(meta)
        for key in CONTENT_DIGEST_EXCLUDED_META_FIELDS:
            meta_out.pop(key, None)
        out["meta"] = meta_out
    return out


def compute_content_digest(rec: Any) -> str:
    return hash_object(content_digest_payload(rec))


def attach_content_digest(rec: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(rec, dict) or not isinstance(rec.get("meta"), dict):
        raise ValueError("cannot attach content digest: record/meta not object")
    rec["meta"]["content_digest"] = compute_content_digest(rec)
    return rec


def content_sidecar_path(raw_path: str | os.PathLike[str]) -> Path:
    p = Path(raw_path)
    return p.with_name(p.name + CONTENT_SIDECAR_SUFFIX)


def is_content_sidecar_file(path: str | os.PathLike[str]) -> bool:
    return Path(path).name.endswith(CONTENT_SIDECAR_SUFFIX)


def iter_raw_record_files(raw_dir: str | os.PathLike[str]) -> list[Path]:
    """List raw record JSON files, excluding production sidecars."""

    return [p for p in sorted(Path(raw_dir).glob("*.json")) if not is_content_sidecar_file(p)]


def find_run_content_manifest(raw_path: str | os.PathLike[str]) -> Path | None:
    p = Path(raw_path)
    candidates: list[Path] = []
    if p.parent.name == "raw":
        candidates.append(p.parent.parent / CONTENT_MANIFEST_NAME)
    candidates.append(p.parent / CONTENT_MANIFEST_NAME)
    seen: set[str] = set()
    for candidate in candidates:
        key = str(candidate)
        if key in seen:
            continue
        seen.add(key)
        if candidate.exists():
            return candidate
    return None


def load_frozen_legacy_anchors(project_root: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    """Read the frozen pre-v2.1 analysis identities as external SHA-256 anchors.

    Nothing is written; these files are historical evidence of the input file
    hashes that existed before production-time content binding was added.
    """

    root = Path(project_root) if project_root is not None else PROJECT_ROOT
    anchors: dict[str, dict[str, Any]] = {}
    anchor_files: list[dict[str, Any]] = []
    for rel in FROZEN_LEGACY_ANALYSIS_IDENTITY_PATHS:
        p = root / rel
        if not p.exists():
            continue
        doc = json.loads(p.read_text(encoding="utf-8"))
        info = {
            "anchor_path": rel,
            "anchor_file_sha256": sha256_file(p),
            "anchor_analysis_identity_sha256": doc.get("analysis_identity_sha256"),
            "anchor_analysis_schema_version": doc.get("analysis_schema_version"),
        }
        anchor_files.append({"path": rel, **{k: v for k, v in info.items() if k != "anchor_path"}})
        for item in (doc.get("inputs") or {}).get("files", []) or []:
            if not isinstance(item, Mapping):
                continue
            relp = str(item.get("path", "")).replace("\\", "/")
            if not relp:
                continue
            anchors[relp] = {
                "sha256": str(item.get("sha256", "")),
                "bytes": int(item.get("bytes", -1)),
                **info,
            }
    return {"anchors": anchors, "anchor_files": anchor_files, "n_anchors": len(anchors)}


def _resolve_expected_suite(
    expected_identity: Mapping[str, Any],
    expected_suite: str | None = None,
    raw_path: str | os.PathLike[str] | None = None,
) -> str | None:
    """Resolve which suite the run manifest must belong to.

    Priority: explicit caller value, non-serialized suite attached by the
    production task/protocol builders, then a sibling run_manifest.json written
    by run_suite.  A corrupt content_manifest is never used as its own context.
    """

    if expected_suite is not None:
        return str(expected_suite)
    attached = getattr(expected_identity, "expected_suite", None)
    if attached:
        return str(attached)
    if raw_path is not None:
        p = Path(raw_path)
        for candidate in (p.parent.parent / "run_manifest.json", p.parent / "run_manifest.json"):
            if not candidate.exists():
                continue
            try:
                doc = json.loads(candidate.read_text(encoding="utf-8"))
            except Exception:
                continue
            if isinstance(doc, Mapping):
                suite = doc.get("suite")
                if isinstance(suite, str) and suite.strip():
                    return suite.strip()
    return None


def _inspect_sidecar_fields(
    sidecar: Mapping[str, Any],
    *,
    raw_path: Path,
    current_bytes: int | None,
    current_sha: str | None,
    rec: Mapping[str, Any],
    expected_identity: Mapping[str, Any],
) -> tuple[list[str], str | None]:
    """Return (errors, single_error_prefix) for a parsed sidecar object."""

    errors: list[str] = []
    meta = rec.get("meta") if isinstance(rec.get("meta"), Mapping) else {}
    for field in CONTENT_SIDECAR_REQUIRED_FIELDS:
        if field not in sidecar:
            errors.append(f"sidecar_field_missing:{field}")
    if "kind" in sidecar and sidecar.get("kind") != CONTENT_SIDECAR_KIND:
        errors.append(f"sidecar_kind_mismatch:{sidecar.get('kind')!r}")
    if "schema_version" in sidecar:
        schema_ok = False
        try:
            schema_ok = (not isinstance(sidecar.get("schema_version"), bool)) and int(sidecar.get("schema_version", -1)) == CONTENT_BINDING_SCHEMA_VERSION
        except (TypeError, ValueError):
            schema_ok = False
        if not schema_ok:
            errors.append(f"sidecar_schema_version_mismatch:{sidecar.get('schema_version')!r}")
    if "raw_file" in sidecar and str(sidecar.get("raw_file")) != raw_path.name:
        errors.append(f"sidecar_raw_file_mismatch:{sidecar.get('raw_file')!r}")
    if sidecar.get("bytes") != current_bytes:
        errors.append(f"sidecar_bytes_mismatch: sidecar={sidecar.get('bytes')!r} current={current_bytes!r}")
    if sidecar.get("sha256") != current_sha:
        errors.append(f"sidecar_sha256_mismatch: sidecar={sidecar.get('sha256')!r} current={current_sha!r}")
    if sidecar.get("identity_sha256") != expected_identity.get("identity_sha256"):
        errors.append("sidecar_identity_sha256_mismatch")
    if sidecar.get("content_digest") != meta.get("content_digest"):
        errors.append("sidecar_content_digest_mismatch")
    if "record_schema_version" in sidecar and sidecar.get("record_schema_version") != rec.get("schema_version"):
        errors.append("sidecar_record_schema_version_mismatch")
    if "code_fingerprint" in sidecar and sidecar.get("code_fingerprint") != expected_identity.get("code_fingerprint"):
        errors.append("sidecar_code_fingerprint_mismatch")
    written = sidecar.get("written_utc")
    if "written_utc" in sidecar and (not isinstance(written, str) or not written.strip()):
        errors.append("sidecar_written_utc_invalid")
    prefix = None
    if any("bytes" in e or "sha256_mismatch" in e for e in errors):
        prefix = "content_digest_mismatch"
    return errors, prefix


def validate_content_manifest_document(
    manifest: Any,
    *,
    expected_suite: str | None = None,
    expected_protocol_sha256: str | None = None,
    expected_code_fingerprint: str | None = None,
) -> dict[str, Any]:
    """Validate the run-level content_manifest document (not per-file entries).

    ``structural`` problems are malformed/required-field/manifest-digest
    problems; ``mismatch`` problems are self-consistent manifest values that
    disagree with the expected suite/protocol/code identity.  Both are never
    treated as a pending manifest.
    """

    structural: list[str] = []
    mismatch: list[str] = []
    if not isinstance(manifest, Mapping):
        return {"ok": False, "structural": ["manifest_not_object"], "mismatch": [], "files": [], "corrupt": True}
    files = manifest.get("files")
    if not isinstance(files, list):
        structural.append("manifest_files_not_list")
        files = []
    if "kind" not in manifest:
        structural.append("manifest_kind_missing")
    elif manifest.get("kind") != CONTENT_MANIFEST_KIND:
        mismatch.append(f"manifest_kind_mismatch:{manifest.get('kind')!r}")
    if "binding_mode" not in manifest:
        structural.append("manifest_binding_mode_missing")
    elif manifest.get("binding_mode") != "production_sidecar":
        mismatch.append(f"manifest_binding_mode_mismatch:{manifest.get('binding_mode')!r}")
    if "files_manifest_sha256" not in manifest:
        structural.append("manifest_files_sha256_missing")
    elif manifest.get("files_manifest_sha256") != hash_object(files):
        mismatch.append("manifest_files_sha256_mismatch")
    if manifest.get("n_files") != len(files):
        structural.append(f"manifest_n_files_mismatch:{manifest.get('n_files')!r}!={len(files)}")
    seen_names: set[str] = set()
    for idx, item in enumerate(files):
        if not isinstance(item, Mapping):
            structural.append(f"manifest_entry_not_object:{idx}")
            continue
        raw_name = item.get("raw_file")
        if not isinstance(raw_name, str) or not raw_name:
            structural.append(f"manifest_entry_raw_file_missing:{idx}")
            label = str(idx)
        else:
            label = raw_name
            if raw_name in seen_names:
                structural.append(f"manifest_duplicate_entry:{raw_name}")
            seen_names.add(raw_name)
        for field in CONTENT_MANIFEST_REQUIRED_ENTRY_FIELDS:
            if field not in item:
                structural.append(f"manifest_entry_field_missing:{label}:{field}")
    if expected_protocol_sha256 is not None:
        if "protocol_sha256" not in manifest:
            structural.append("manifest_protocol_sha256_missing")
        elif manifest.get("protocol_sha256") != expected_protocol_sha256:
            mismatch.append("manifest_protocol_sha256_mismatch")
    if expected_code_fingerprint is not None:
        if "code_fingerprint" not in manifest:
            structural.append("manifest_code_fingerprint_missing")
        elif manifest.get("code_fingerprint") != expected_code_fingerprint:
            mismatch.append("manifest_code_fingerprint_mismatch")
    suite_value = manifest.get("suite")
    if not isinstance(suite_value, str) or not suite_value.strip():
        structural.append("manifest_suite_missing")
    elif expected_suite is not None and suite_value != str(expected_suite):
        mismatch.append(f"manifest_suite_mismatch:{suite_value!r}!={expected_suite!r}")
    return {
        "ok": not structural and not mismatch,
        "structural": structural,
        "mismatch": mismatch,
        "files": files,
        "corrupt": bool(structural),
    }


def inspect_content_binding(
    raw_path: str | os.PathLike[str],
    expected_identity: Mapping[str, Any],
    rec: Mapping[str, Any] | None = None,
    *,
    require_manifest: bool = False,
    expected_suite: str | None = None,
) -> dict[str, Any]:
    """Verify production-time content bindings for one raw record.

    Production record (has meta.content_digest): requires a matching per-file
    sidecar and, when a run-level content_manifest.json exists, validates the
    full manifest document (required files_manifest_sha256, required entry
    fields, actual sidecar-byte SHA-256, suite/protocol/code identity and every
    raw/identity/content binding).  JSON null, non-object JSON and corrupt JSON
    are always errors: an existing damaged manifest is never treated as a
    pending record.  Only a genuinely absent manifest (or an absent entry
    during resume when require_manifest=False) is tolerated.  Legacy record (no
    content_digest): accepted only when no sidecar and no run manifest exist,
    and is marked legacy_absent; callers that aggregate legacy data must still
    verify the frozen external anchors.  Never modifies any file.
    """

    p = Path(raw_path)
    result: dict[str, Any] = {
        "ok": False,
        "mode": None,
        "status": None,
        "raw_file": p.name,
        "errors": [],
        "warnings": [],
    }
    if rec is None:
        try:
            rec = json.loads(p.read_text(encoding="utf-8"))
        except Exception as exc:
            result["status"] = "corrupt_json"
            result["errors"].append(f"{type(exc).__name__}: {exc}")
            return result
    if not isinstance(rec, Mapping):
        result["status"] = "schema_invalid"
        result["errors"].append("record_not_object")
        return result
    meta = rec.get("meta")
    if not isinstance(meta, Mapping):
        result["status"] = "schema_invalid"
        result["errors"].append("meta_missing_or_not_object")
        return result
    digest = meta.get("content_digest")
    has_digest = isinstance(digest, str) and len(digest) == 64
    sidecar_p = content_sidecar_path(p)
    sidecar_exists = sidecar_p.exists()
    manifest_p = find_run_content_manifest(p)
    manifest_exists = manifest_p is not None
    result["sidecar"] = {"path": str(sidecar_p), "exists": bool(sidecar_exists)}
    result["manifest"] = {"path": str(manifest_p) if manifest_p is not None else None, "exists": bool(manifest_exists)}

    if not has_digest:
        if sidecar_exists:
            result["status"] = "sidecar_without_content_digest"
            result["errors"].append("sidecar exists but record has no meta.content_digest")
            return result
        if manifest_exists:
            result["status"] = "content_digest_missing_for_manifest_run"
            result["errors"].append("run content_manifest.json exists but record has no meta.content_digest")
            return result
        result["ok"] = True
        result["mode"] = "legacy_absent"
        result["status"] = "legacy_absent"
        result["warnings"].append("legacy_absent: no production content_digest/sidecar/content_manifest; verify frozen external anchor before aggregation")
        return result

    warnings: list[str] = []
    current_bytes = p.stat().st_size if p.exists() else None
    current_sha = sha256_file(p) if p.exists() else None
    sidecar: dict[str, Any] | None = None
    sidecar_errors: list[str] = []
    if not sidecar_exists:
        sidecar_errors.append("sidecar_missing")
    else:
        loaded: Any = None
        sidecar_parse_failed = False
        try:
            loaded = json.loads(sidecar_p.read_text(encoding="utf-8"))
        except Exception as exc:
            sidecar_parse_failed = True
            sidecar_errors.append(f"sidecar_corrupt_json:{type(exc).__name__}: {exc}")
        if not sidecar_parse_failed:
            if not isinstance(loaded, dict):
                sidecar_errors.append(f"sidecar_not_object:{type(loaded).__name__}")
            else:
                sidecar = loaded
                sc_errors, _prefix = _inspect_sidecar_fields(
                    loaded,
                    raw_path=p,
                    current_bytes=current_bytes,
                    current_sha=current_sha,
                    rec=rec,
                    expected_identity=expected_identity,
                )
                sidecar_errors.extend(sc_errors)
                result["sidecar"].update({
                    "bytes": loaded.get("bytes"),
                    "sha256": loaded.get("sha256"),
                    "identity_sha256": loaded.get("identity_sha256"),
                    "content_digest": loaded.get("content_digest"),
                    "written_utc": loaded.get("written_utc"),
                    "file_sha256": sha256_file(sidecar_p) if sidecar_p.exists() else None,
                })

    manifest: dict[str, Any] | None = None
    manifest_files: list[Any] = []
    manifest_entry: dict[str, Any] | None = None
    manifest_structural: list[str] = []
    manifest_mismatch: list[str] = []
    manifest_corrupt = False
    resolved_suite: str | None = None
    if manifest_exists and manifest_p is not None:
        parsed_manifest: Any = None
        manifest_parse_failed = False
        try:
            parsed_manifest = json.loads(manifest_p.read_text(encoding="utf-8"))
        except Exception as exc:
            manifest_parse_failed = True
            manifest_structural.append(f"manifest_corrupt_json:{type(exc).__name__}: {exc}")
        if not manifest_parse_failed:
            resolved_suite = _resolve_expected_suite(expected_identity, expected_suite, p)
            doc_check = validate_content_manifest_document(
                parsed_manifest,
                expected_suite=resolved_suite,
                expected_protocol_sha256=expected_identity.get("protocol_sha256"),
                expected_code_fingerprint=expected_identity.get("code_fingerprint"),
            )
            manifest_structural.extend(doc_check["structural"])
            manifest_mismatch.extend(doc_check["mismatch"])
            manifest_files = list(doc_check["files"])
            manifest_corrupt = bool(doc_check["corrupt"])
            if isinstance(parsed_manifest, Mapping):
                manifest = parsed_manifest
                matching = [
                    item for item in manifest_files
                    if isinstance(item, Mapping) and str(item.get("raw_file")) == p.name
                ]
                if len(matching) > 1:
                    manifest_structural.append(f"manifest_duplicate_entry_for_raw_file:{p.name}")
                    manifest_corrupt = True
                if len(matching) == 1:
                    manifest_entry = dict(matching[0])
                if manifest_entry is None:
                    msg = "manifest_entry_absent_for_raw_file"
                    if require_manifest:
                        manifest_mismatch.append(msg)
                    else:
                        warnings.append(msg + ": tolerated during resume; validate_aggregate/analysis enforce coverage")
                else:
                    if manifest_entry.get("bytes") != current_bytes:
                        manifest_mismatch.append(f"manifest_entry_bytes_mismatch:{manifest_entry.get('bytes')!r}!={current_bytes!r}")
                    if manifest_entry.get("sha256") != current_sha:
                        manifest_mismatch.append("manifest_entry_sha256_mismatch")
                    if manifest_entry.get("identity_sha256") != expected_identity.get("identity_sha256"):
                        manifest_mismatch.append("manifest_entry_identity_sha256_mismatch")
                    if manifest_entry.get("content_digest") != digest:
                        manifest_mismatch.append("manifest_entry_content_digest_mismatch")
                    if manifest_entry.get("sidecar") != sidecar_p.name:
                        manifest_mismatch.append(f"manifest_entry_sidecar_name_mismatch:{manifest_entry.get('sidecar')!r}!={sidecar_p.name!r}")
                    actual_sidecar_sha = sha256_file(sidecar_p) if sidecar_p.exists() else None
                    if manifest_entry.get("sidecar_sha256") != actual_sidecar_sha:
                        manifest_mismatch.append("manifest_entry_sidecar_sha256_mismatch")
                    if manifest_entry.get("record_schema_version") != rec.get("schema_version"):
                        manifest_mismatch.append("manifest_entry_record_schema_version_mismatch")
                    if sidecar is None:
                        if manifest_entry.get("written_utc") is not None:
                            manifest_mismatch.append("manifest_entry_sidecar_unverifiable")
                    else:
                        if manifest_entry.get("written_utc") != sidecar.get("written_utc"):
                            manifest_mismatch.append("manifest_entry_written_utc_mismatch")
                        for key in ("bytes", "sha256", "identity_sha256", "content_digest", "written_utc", "record_schema_version"):
                            if manifest_entry.get(key) != sidecar.get(key):
                                manifest_mismatch.append(f"manifest_vs_sidecar_mismatch:{key}")
            result["manifest"].update({
                "file_sha256": sha256_file(manifest_p) if manifest_p.exists() else None,
                "suite": manifest.get("suite") if manifest is not None else None,
                "expected_suite": resolved_suite,
                "binding_mode": manifest.get("binding_mode") if manifest is not None else None,
                "n_files": manifest.get("n_files") if manifest is not None else None,
                "partial": manifest.get("partial") if manifest is not None else None,
                "entry": manifest_entry,
                "errors": manifest_structural + manifest_mismatch,
            })
        if manifest is None:
            result["manifest"].update({"file_sha256": sha256_file(manifest_p) if manifest_p.exists() else None, "errors": manifest_structural + manifest_mismatch})
    else:
        warnings.append("run_content_manifest_absent")
        if require_manifest:
            manifest_mismatch.append("content_manifest_missing")
    errors: list[str] = [*sidecar_errors, *manifest_structural, *manifest_mismatch]
    result["warnings"] = warnings
    result["errors"] = errors
    if errors:
        if manifest_corrupt or manifest_structural:
            result["status"] = "content_manifest_corrupt"
        elif any(e.startswith("sidecar_missing") for e in sidecar_errors):
            result["status"] = "content_binding_missing"
        elif sidecar_errors:
            result["status"] = "content_digest_mismatch"
        elif manifest_mismatch:
            result["status"] = "content_manifest_mismatch"
        else:
            result["status"] = "content_binding_invalid"
        return result
    result["ok"] = True
    result["mode"] = "production_manifest" if manifest_exists else "production_sidecar"
    result["status"] = "bound"
    return result


# ---------------------------------------------------------------------------
# Record validation (shared by restore, aggregate and analysis)
# ---------------------------------------------------------------------------


def validate_v2_record(
    rec: Any,
    expected_identity: Mapping[str, Any],
    *,
    expected_strategies: Sequence[str] | None = None,
    expected_models: Sequence[str] | None = None,
    expected_signal_dates: Sequence[str] | None = None,
    tol: float = 1e-8,
    require_content_digest: bool = False,
) -> dict[str, Any]:
    """Validate one v2 raw record against an expected task identity."""

    errors: list[str] = []
    warnings: list[str] = []
    checks: dict[str, Any] = {}
    if not isinstance(rec, dict):
        return {"ok": False, "errors": ["record_not_object"], "warnings": [], "checks": checks}
    if not isinstance(expected_identity, Mapping):
        return {"ok": False, "errors": ["expected_identity_not_object"], "warnings": [], "checks": checks}
    rtol = min(max(float(tol), 0.0), SUMMARY_RTOL)
    if rec.get("schema_version") != RECORD_SCHEMA_VERSION:
        errors.append(f"record_schema_version: expected {RECORD_SCHEMA_VERSION} got {rec.get("schema_version")!r}")
    meta = rec.get("meta")
    if not isinstance(meta, dict):
        return {"ok": False, "errors": ["meta_missing_or_not_object"], "warnings": [], "checks": checks}
    if meta.get("schema_version") != RECORD_SCHEMA_VERSION:
        errors.append(f"meta_schema_version_mismatch: expected {RECORD_SCHEMA_VERSION} got {meta.get("schema_version")!r}")
    if meta.get("status") != "ok":
        errors.append(f"meta_status_not_ok: {meta.get("status")!r}")

    # -------------------------------------------------- expected plan identity
    expected_effective = expected_identity.get("effective_config")
    expected_effective_sha = expected_identity.get("effective_config_sha256")
    expected_identity_sha = expected_identity.get("identity_sha256")
    if not isinstance(expected_effective, Mapping):
        errors.append("expected_effective_config_missing")
    else:
        calc_expected_effective = hash_object(expected_effective)
        checks["expected_effective_config_sha256"] = calc_expected_effective
        if expected_effective_sha != calc_expected_effective:
            errors.append("expected_identity_effective_config_sha256_inconsistent")
    calc_expected_identity = hash_object(
        {k: v for k, v in expected_identity.items() if k != "identity_sha256"}
    )
    checks["expected_identity_sha256"] = calc_expected_identity
    if expected_identity_sha != calc_expected_identity:
        errors.append("expected_identity_sha256_inconsistent")

    mm = expected_identity.get("market_mechanism")
    expected_scenario = mm.get("scenario") if isinstance(mm, Mapping) else None
    expected_seed = expected_identity.get("data_seed")
    expected_strength = expected_identity.get("signal_strength")
    if expected_scenario is None or expected_seed is None:
        errors.append("expected_identity_incomplete")
    if meta.get("scenario") != expected_scenario:
        errors.append(f"scenario_mismatch: expected {expected_scenario!r} got {meta.get("scenario")!r}")
    try:
        seed_ok = int(meta.get("seed", -1)) == int(expected_seed) and not isinstance(meta.get("seed"), bool)
    except Exception:
        seed_ok = False
    if not seed_ok:
        errors.append(f"seed_mismatch: expected {expected_seed} got {meta.get("seed")!r}")
    actual_strength = meta.get("strength")
    if expected_strength is None:
        if actual_strength is not None:
            errors.append(f"strength_mismatch: expected None got {actual_strength!r}")
    else:
        got = _as_float(actual_strength)
        if got is None or not _tol_ok(got, float(expected_strength), atol=1e-12, rtol=0.0):
            errors.append(f"strength_mismatch: expected {expected_strength!r} got {actual_strength!r}")
    if meta.get("protocol_sha256") != expected_identity.get("protocol_sha256"):
        errors.append("protocol_sha256_mismatch")
    if meta.get("code_fingerprint") != expected_identity.get("code_fingerprint"):
        errors.append("code_fingerprint_mismatch")
    if meta.get("protocol_version") != expected_identity.get("protocol_version"):
        errors.append(f"meta_protocol_version_mismatch: expected {expected_identity.get("protocol_version")!r} got {meta.get("protocol_version")!r}")
    if meta.get("minvar") != expected_identity.get("minvar", False):
        errors.append(f"meta_minvar_mismatch: expected {expected_identity.get("minvar", False)!r} got {meta.get("minvar")!r}")

    # -------------------------------------------------------- identity hashes
    identity = meta.get("identity")
    actual_effective_ok = False
    if not isinstance(identity, dict):
        errors.append("missing_identity")
    else:
        stored_sha = identity.get("identity_sha256")
        calc_sha = hash_object({k: v for k, v in identity.items() if k != "identity_sha256"})
        checks["identity_sha256_recomputed"] = calc_sha
        if stored_sha != calc_sha:
            errors.append(f"identity_sha256_recompute_mismatch: stored {stored_sha!r} recomputed {calc_sha!r}")
        if stored_sha != expected_identity_sha:
            errors.append("identity_sha256_mismatch")
        if calc_sha != calc_expected_identity:
            errors.append("identity_canonical_hash_vs_expected_mismatch")
        actual_effective = identity.get("effective_config")
        stored_effective_sha = identity.get("effective_config_sha256")
        if not isinstance(actual_effective, Mapping):
            errors.append("effective_config_missing_or_not_object")
        else:
            calc_effective = hash_object(actual_effective)
            checks["effective_config_sha256_recomputed"] = calc_effective
            if stored_effective_sha != calc_effective:
                errors.append(
                    f"effective_config_sha256_recompute_mismatch: stored {stored_effective_sha!r} recomputed {calc_effective!r}"
                )
            if isinstance(expected_effective, Mapping):
                if calc_effective != hash_object(expected_effective):
                    errors.append("effective_config_hash_vs_expected_mismatch")
                if stored_effective_sha != expected_effective_sha:
                    errors.append("effective_config_sha256_mismatch")
                actual_effective_ok = calc_effective == hash_object(expected_effective)
        expected_keys = set(expected_identity)
        actual_keys = set(identity)
        missing_keys = sorted(expected_keys - actual_keys)
        extra_keys = sorted(actual_keys - expected_keys)
        if missing_keys:
            errors.append(f"identity_missing_keys:{missing_keys}")
        if extra_keys:
            errors.append(f"identity_extra_keys:{extra_keys}")
        for key in sorted(expected_keys - {"identity_sha256"}):
            if canonical_json(expected_identity.get(key)) != canonical_json(identity.get(key)):
                errors.append(f"identity_field_mismatch:{key}")
        for key in ("data_seed", "signal_strength", "market_mechanism", "strategies", "models", "sample", "top_k", "fees", "trading_unit"):
            if canonical_json(expected_identity.get(key)) != canonical_json(identity.get(key)):
                errors.append(f"identity_field_mismatch:{key}")

    # ------------------------------------------------ schedule and calendar
    schedule_rows: list[dict[str, str]] = []
    cal_set: set[str] = set()
    if isinstance(expected_effective, Mapping):
        try:
            cached_rows, cal_set = _schedule_and_calendar(expected_effective)
            schedule_rows = [dict(row) for row in cached_rows]
        except Exception as exc:
            schedule_rows = []
            cal_set = set()
            errors.append(f"expected_schedule_unavailable:{type(exc).__name__}: {exc}")
    if not schedule_rows:
        if not any(e.startswith("expected_schedule_unavailable") for e in errors):
            errors.append("expected_schedule_unavailable")
        schedule_rows = []
    schedule_dates = [row["signal_date"] for row in schedule_rows]
    expected_set = set(schedule_dates)
    checks["expected_schedule_months"] = len(schedule_dates)
    if schedule_rows:
        if meta.get("n_months") != len(schedule_dates):
            errors.append(f"meta_n_months_mismatch: expected {len(schedule_dates)} got {meta.get("n_months")!r}")
        if meta.get("signal_start") != schedule_dates[0]:
            errors.append(f"meta_signal_start_mismatch: expected {schedule_dates[0]} got {meta.get("signal_start")!r}")
        if meta.get("signal_end") != schedule_dates[-1]:
            errors.append(f"meta_signal_end_mismatch: expected {schedule_dates[-1]} got {meta.get("signal_end")!r}")
        id_sample = identity.get("sample") if isinstance(identity, dict) and isinstance(identity.get("sample"), Mapping) else None
        id_dates = [str(d) for d in (id_sample or {}).get("signal_dates", [])]
        if id_dates != schedule_dates:
            errors.append("identity_signal_dates_calendar_mismatch")
        supplied = expected_signal_dates if expected_signal_dates is not None else id_dates
        try:
            norm_supplied = [pd.Timestamp(d).strftime("%Y-%m-%d") for d in supplied]
        except Exception:
            norm_supplied = []
            errors.append("expected_signal_dates_unparseable")
        if norm_supplied != schedule_dates:
            errors.append(
                f"expected_signal_dates_calendar_mismatch: supplied={len(norm_supplied)} schedule={len(schedule_dates)}"
            )
        if len(norm_supplied) != len(set(norm_supplied)):
            errors.append("expected_signal_dates_not_unique")

    # ------------------------------------------------------------ monthly IC
    strategies = list(expected_strategies or expected_identity.get("strategies") or V2_STRATEGIES)
    models = list(expected_models or expected_identity.get("models") or V2_MODELS)
    ic_rows = rec.get("monthly_ic")
    ic_by_model: dict[str, dict[str, float]] = {}
    if not isinstance(ic_rows, list) or not ic_rows:
        errors.append("monthly_ic_missing_or_empty")
    else:
        for i, row in enumerate(ic_rows):
            if not isinstance(row, dict):
                errors.append(f"monthly_ic_row_{i}_not_object")
                continue
            required = ("signal_date", "model_id", "rank_ic", "n")
            if any(k not in row for k in required):
                errors.append(f"monthly_ic_row_{i}_missing_fields")
                continue
            model_id = str(row["model_id"])
            if model_id not in models:
                errors.append(f"monthly_ic_unexpected_model:{model_id}")
                continue
            try:
                date = pd.Timestamp(row["signal_date"]).strftime("%Y-%m-%d")
            except Exception:
                errors.append(f"monthly_ic_row_{i}_bad_date")
                continue
            if date in ic_by_model.setdefault(model_id, {}):
                errors.append(f"monthly_ic_duplicate:{model_id}:{date}")
                continue
            raw_ic = row["rank_ic"]
            value = _as_float(raw_ic)
            if value is None:
                errors.append(f"monthly_ic_nonfinite:{model_id}:{date}")
                continue
            if value < RANK_IC_MIN or value > RANK_IC_MAX:
                errors.append(f"monthly_ic_out_of_range:{model_id}:{date}:{value!r}")
            raw_n = row["n"]
            n_int = _as_int(raw_n)
            if n_int is None:
                errors.append(f"monthly_ic_bad_n_not_integer:{model_id}:{date}:{raw_n!r}")
            elif n_int <= 0:
                errors.append(f"monthly_ic_bad_n_nonpositive:{model_id}:{date}:{n_int}")
            elif n_int > ELIGIBLE_POOL_MAX:
                errors.append(
                    f"monthly_ic_bad_n_exceeds_eligible_pool:{model_id}:{date}:{n_int}>{ELIGIBLE_POOL_MAX}"
                )
            ic_by_model[model_id][date] = value
        for model_id in models:
            got = ic_by_model.get(model_id, {})
            if set(got) != expected_set:
                errors.append(
                    f"monthly_ic_dates_mismatch:{model_id}:missing={len(expected_set - set(got))}:extra={len(set(got) - expected_set)}"
                )
        checks["monthly_ic_counts"] = {m: len(ic_by_model.get(m, {})) for m in models}

    # -------------------------------------------------------- monthly returns
    ret_rows = rec.get("monthly_returns")
    ret_by_strategy: dict[str, list[dict[str, Any]]] = {}
    valid_ret_by_strategy: dict[str, list[dict[str, Any]]] = {}
    schedule_by_date = {row["signal_date"]: row for row in schedule_rows}
    initial_cash: float | None = None
    if isinstance(expected_effective, Mapping):
        initial_cash = _as_float(expected_effective.get("initial_cash"))
    if initial_cash is None:
        errors.append("expected_initial_cash_missing")
    if not isinstance(ret_rows, list) or not ret_rows:
        errors.append("monthly_returns_missing_or_empty")
    else:
        for i, row in enumerate(ret_rows):
            if not isinstance(row, dict):
                errors.append(f"monthly_returns_row_{i}_not_object")
                continue
            sid = str(row.get("strategy_id"))
            if sid not in strategies:
                errors.append(f"monthly_returns_unexpected_strategy:{sid}")
                continue
            ret_by_strategy.setdefault(sid, []).append(row)
        max_abs: dict[str, float] = checks.setdefault("max_abs_errors", {})

        def _note_error(name: str, value: float) -> None:
            if not (isinstance(value, float) and math.isfinite(value)):
                value = float("inf")
            if value > max_abs.get(name, -1.0):
                max_abs[name] = float(value)

        for sid in strategies:
            rows = ret_by_strategy.get(sid, [])
            if not rows:
                errors.append(f"monthly_returns_missing_strategy:{sid}")
                continue
            seen: set[str] = set()
            for row in rows:
                try:
                    date = pd.Timestamp(row.get("signal_date")).strftime("%Y-%m-%d")
                except Exception:
                    errors.append(f"monthly_returns_bad_date:{sid}")
                    continue
                if date in seen:
                    errors.append(f"monthly_returns_duplicate:{sid}:{date}")
                    continue
                seen.add(date)
            if seen != expected_set:
                errors.append(
                    f"monthly_returns_dates_mismatch:{sid}:missing={len(expected_set - seen)}:extra={len(seen - expected_set)}"
                )
            rows_by_date: dict[str, dict[str, Any]] = {}
            for row in rows:
                try:
                    d = pd.Timestamp(row.get("signal_date")).strftime("%Y-%m-%d")
                except Exception:
                    continue
                rows_by_date.setdefault(d, row)
            prev_end: float | None = None
            valid_rows: list[dict[str, Any]] = []
            for idx, sched_row in enumerate(schedule_rows):
                date = sched_row["signal_date"]
                row = rows_by_date.get(date)
                if row is None:
                    continue
                # ---- date semantics: start == entry, end == next_entry
                raw_start = row.get("start_date")
                raw_end = row.get("end_date")
                try:
                    start_date = pd.Timestamp(raw_start).strftime("%Y-%m-%d")
                except Exception:
                    start_date = None
                    errors.append(f"monthly_returns_bad_start_date:{sid}:{date}:{raw_start!r}")
                try:
                    end_date = pd.Timestamp(raw_end).strftime("%Y-%m-%d")
                except Exception:
                    end_date = None
                    errors.append(f"monthly_returns_bad_end_date:{sid}:{date}:{raw_end!r}")
                if start_date is not None and start_date != sched_row["entry_date"]:
                    errors.append(
                        f"monthly_returns_start_date_mismatch:{sid}:{date}: expected {sched_row["entry_date"]} got {start_date}"
                    )
                if end_date is not None and end_date != sched_row["next_entry_date"]:
                    errors.append(
                        f"monthly_returns_end_date_mismatch:{sid}:{date}: expected {sched_row["next_entry_date"]} got {end_date}"
                    )
                if start_date is not None and end_date is not None:
                    if not (date < start_date < end_date):
                        errors.append(f"monthly_returns_date_order:{sid}:{date}: start={start_date} end={end_date}")
                for label, dval in (("signal", date), ("start", start_date), ("end", end_date)):
                    if dval is not None and cal_set and dval not in cal_set:
                        errors.append(f"monthly_returns_{label}_date_not_in_calendar:{sid}:{date}:{dval}")
                net = _as_float(row.get("return"))
                fees = _as_float(row.get("fees"))
                turnover = _as_float(row.get("turnover"))
                start_eq = _as_float(row.get("start_equity"))
                end_eq = _as_float(row.get("end_equity"))
                gross = _as_float(row.get("gross_return"))
                drag = _as_float(row.get("fee_drag"))
                if any(v is None for v in (net, fees, turnover, start_eq, end_eq, gross, drag)):
                    errors.append(f"monthly_returns_nonfinite:{sid}:{date}")
                    continue
                assert net is not None and fees is not None and turnover is not None
                assert start_eq is not None and end_eq is not None and gross is not None and drag is not None
                if fees < -1e-12 or turnover < -1e-12:
                    errors.append(f"monthly_returns_negative_cost_or_turnover:{sid}:{date}")
                if start_eq <= 0 or end_eq <= 0:
                    errors.append(f"monthly_returns_nonpositive_equity:{sid}:{date}")
                    continue
                e_ret = abs((end_eq / start_eq - 1.0) - net)
                e_drag = abs(fees / start_eq - drag)
                e_gross = abs((net + drag) - gross)
                _note_error("return_identity", e_ret)
                _note_error("fee_drag_identity", e_drag)
                _note_error("gross_identity", e_gross)
                if not _tol_ok(end_eq / start_eq - 1.0, net, atol=LEDGER_ATOL, rtol=rtol):
                    errors.append(f"monthly_returns_return_identity:{sid}:{date}")
                if not _tol_ok(fees / start_eq, drag, atol=FEE_DRAG_ATOL, rtol=rtol):
                    errors.append(f"monthly_returns_fee_drag_identity:{sid}:{date}")
                if not _tol_ok(net + drag, gross, atol=LEDGER_ATOL, rtol=rtol):
                    errors.append(f"monthly_returns_gross_identity:{sid}:{date}")
                if idx == 0:
                    if initial_cash is not None:
                        _note_error("initial_equity", abs(start_eq - initial_cash))
                        if not _tol_ok(start_eq, initial_cash, atol=INITIAL_EQUITY_ATOL, rtol=0.0):
                            errors.append(f"monthly_returns_initial_equity:{sid}:{date}")
                elif prev_end is not None:
                    e_chain = abs(prev_end - start_eq)
                    _note_error("equity_chain", e_chain)
                    if not _tol_ok(prev_end, start_eq, atol=EQUITY_ATOL, rtol=EQUITY_RTOL):
                        errors.append(f"monthly_returns_equity_chain:{sid}:{date}")
                prev_end = end_eq
                valid_rows.append(row)
            valid_ret_by_strategy[sid] = valid_rows
        checks["monthly_return_counts"] = {s: len(ret_by_strategy.get(s, [])) for s in strategies}

    # ---------------------------------------------------------------- summary
    summary = rec.get("summary")
    summary_by_strategy: dict[str, dict[str, Any]] = {}
    if isinstance(summary, list):
        seen_s: list[str] = []
        for row in summary:
            if not isinstance(row, dict):
                errors.append("summary_row_not_object")
                continue
            sid = str(row.get("strategy_id"))
            seen_s.append(sid)
            if sid in summary_by_strategy:
                errors.append(f"summary_duplicate_strategy:{sid}")
                continue
            summary_by_strategy[sid] = row
        if set(seen_s) != set(strategies) or len(seen_s) != len(set(seen_s)):
            errors.append(f"summary_strategies_mismatch: got {seen_s}")
        for sid in strategies:
            if sid not in summary_by_strategy:
                errors.append(f"summary_missing_strategy:{sid}")
    else:
        errors.append("summary_missing_or_not_list")

    for sid in strategies:
        sm = summary_by_strategy.get(sid)
        if not isinstance(sm, dict):
            continue
        # ---- required fields and finite values
        for field in REQUIRED_SUMMARY_REBUILD_FIELDS:
            if field not in sm:
                errors.append(f"summary_missing_field:{sid}:{field}")
        if "sample" in sm and sm.get("sample") != "dev":
            errors.append(f"summary_sample_mismatch:{sid}:{sm.get("sample")!r}")
        n_months_val = _as_int(sm.get("n_months"))
        if n_months_val is None or n_months_val <= 0:
            errors.append(f"summary_bad_n_months:{sid}:{sm.get("n_months")!r}")
        vol = _as_float(sm.get("annualized_volatility"))
        if vol is None:
            errors.append(f"summary_annualized_volatility_nonfinite:{sid}:{sm.get("annualized_volatility")!r}")
        elif vol < 0.0 or vol > SUMMARY_MAX_ANNUALIZED_VOLATILITY:
            errors.append(f"summary_annualized_volatility_out_of_range:{sid}:{vol}")
        sharpe = _as_float(sm.get("sharpe_ratio"))
        if sharpe is None:
            errors.append(f"summary_sharpe_ratio_nonfinite:{sid}:{sm.get("sharpe_ratio")!r}")
        elif abs(sharpe) > SUMMARY_MAX_ABS_SHARPE:
            errors.append(f"summary_sharpe_ratio_out_of_range:{sid}:{sharpe}")
        mdd = _as_float(sm.get("max_drawdown"))
        if mdd is None:
            errors.append(f"summary_max_drawdown_nonfinite:{sid}:{sm.get("max_drawdown")!r}")
        elif mdd < 0.0 or mdd > 1.0:
            errors.append(f"summary_max_drawdown_out_of_range:{sid}:{mdd}")
        for field in ("annualized_return", "mean_monthly_return", "total_return", "mean_turnover_one_way", "total_fees", "monthly_win_rate"):
            val = _as_float(sm.get(field))
            if val is None:
                errors.append(f"summary_nonfinite:{sid}:{field}:{sm.get(field)!r}")
        win_val = _as_float(sm.get("monthly_win_rate"))
        if win_val is not None and not (0.0 <= win_val <= 1.0):
            errors.append(f"summary_monthly_win_rate_out_of_range:{sid}:{win_val}")
        fees_val = _as_float(sm.get("total_fees"))
        if fees_val is not None and fees_val < -1e-12:
            errors.append(f"summary_negative_total_fees:{sid}:{fees_val}")
        turn_val = _as_float(sm.get("mean_turnover_one_way"))
        if turn_val is not None and turn_val < -1e-12:
            errors.append(f"summary_negative_mean_turnover:{sid}:{turn_val}")
        if "n_turnover_obs" in sm:
            nto = _as_int(sm.get("n_turnover_obs"))
            if nto is None or (n_months_val is not None and nto != n_months_val):
                errors.append(f"summary_n_turnover_obs_mismatch:{sid}:{sm.get("n_turnover_obs")!r}")
        if "calmar_ratio" in sm and sm.get("calmar_ratio") is not None:
            if _as_float(sm.get("calmar_ratio")) is None:
                errors.append(f"summary_calmar_ratio_nonfinite:{sid}")
        for field in ("avg_cash_weight", "avg_invested_ratio"):
            if field in sm and sm.get(field) is not None:
                val = _as_float(sm.get(field))
                if val is None or not (0.0 <= val <= 1.0):
                    errors.append(f"summary_{field}_out_of_range:{sid}:{sm.get(field)!r}")
        if "information_ratio" in sm and sm.get("information_ratio") is not None:
            if _as_float(sm.get("information_ratio")) is None:
                errors.append(f"summary_information_ratio_nonfinite:{sid}")
        if "annual_rf" in sm and _as_float(sm.get("annual_rf")) is None:
            errors.append(f"summary_annual_rf_nonfinite:{sid}")
        if "trading_days" in sm:
            td = _as_int(sm.get("trading_days"))
            if td is None or td <= 0:
                errors.append(f"summary_trading_days_invalid:{sid}:{sm.get("trading_days")!r}")
        if "n_daily" in sm:
            nd = _as_int(sm.get("n_daily"))
            if nd is None or nd <= 0:
                errors.append(f"summary_n_daily_invalid:{sid}:{sm.get("n_daily")!r}")
        # ---- rebuild every summary metric that can be derived from monthly_returns
        valid_rows = valid_ret_by_strategy.get(sid, [])
        if len(valid_rows) == len(schedule_rows) and valid_rows:
            ordered = sorted(valid_rows, key=lambda r: pd.Timestamp(r["signal_date"]))
            rets = np.array([float(r["return"]) for r in ordered], dtype=float)
            fees_arr = np.array([float(r["fees"]) for r in ordered], dtype=float)
            turnover_arr = np.array([float(r["turnover"]) for r in ordered], dtype=float)
            n = len(ordered)
            first = ordered[0]
            last = ordered[-1]
            first_start = float(first["start_equity"])
            last_end = float(last["end_equity"])
            try:
                ann_rebuilt = (last_end / first_start) ** (12.0 / n) - 1.0
            except Exception:
                ann_rebuilt = float("nan")
            total_rebuilt = float(np.prod(1.0 + rets) - 1.0)
            mean_rebuilt = float(np.mean(rets))
            median_rebuilt = float(np.median(rets))
            win_rebuilt = float(np.mean(rets > 0.0))
            fees_rebuilt = float(np.sum(fees_arr))
            turn_rebuilt = float(np.mean(turnover_arr))
            md = checks.setdefault("max_abs_errors", {})

            def _summary_cmp(field: str, rebuilt: float, *, atol: float = SUMMARY_ATOL, rtol_local: float = rtol) -> None:
                got_val = _as_float(sm.get(field))
                if got_val is None:
                    return  # already reported as missing/nonfinite
                err = abs(got_val - rebuilt)
                if math.isfinite(err):
                    key = f"summary_{field}"
                    if err > md.get(key, -1.0):
                        md[key] = float(err)
                if not _tol_ok(got_val, rebuilt, atol=atol, rtol=rtol_local):
                    errors.append(f"summary_{field}_mismatch:{sid}: rebuilt={rebuilt!r} got={got_val!r}")

            if n_months_val is not None and n_months_val != n:
                errors.append(f"summary_n_months_mismatch:{sid}: expected {n} got {n_months_val}")
            _summary_cmp("annualized_return", ann_rebuilt)
            _summary_cmp("mean_monthly_return", mean_rebuilt)
            _summary_cmp("monthly_win_rate", win_rebuilt)
            _summary_cmp("total_return", total_rebuilt)
            _summary_cmp("total_fees", fees_rebuilt, atol=TOTAL_FEES_ATOL, rtol_local=min(rtol, TOTAL_FEES_RTOL))
            _summary_cmp("mean_turnover_one_way", turn_rebuilt)
            if "median_monthly_return" in sm:
                _summary_cmp("median_monthly_return", median_rebuilt)
            checks.setdefault("summary_rebuild", {})[sid] = {
                "n": n,
                "annualized_return": ann_rebuilt,
                "total_return": total_rebuilt,
                "mean_monthly_return": mean_rebuilt,
                "monthly_win_rate": win_rebuilt,
                "total_fees": fees_rebuilt,
                "mean_turnover_one_way": turn_rebuilt,
            }
        else:
            errors.append(f"summary_rebuild_unavailable:{sid}: valid_rows={len(valid_rows)} expected={len(schedule_rows)}")

    # ----------------------------------------------------------- content digest
    if "content_digest" in meta:
        stored_digest = meta.get("content_digest")
        checks["content_digest_present"] = True
        checks["content_digest_algo"] = CONTENT_DIGEST_ALGO
        if not isinstance(stored_digest, str) or len(stored_digest) != 64:
            errors.append(f"content_digest_invalid: {stored_digest!r}")
        else:
            calc_digest = compute_content_digest(rec)
            checks["content_digest_computed"] = calc_digest
            if calc_digest != stored_digest:
                errors.append(
                    f"content_digest_mismatch: stored={stored_digest[:16]}... recomputed={calc_digest[:16]}..."
                )
    else:
        checks["content_digest_present"] = False
        if require_content_digest:
            errors.append("content_digest_missing: required for new production records")
        else:
            warnings.append(
                "content_digest_absent_legacy_record: accepted only as legacy_absent history; legacy runs require frozen external anchor"
            )

    checks["errors"] = len(errors)
    checks["warnings"] = len(warnings)
    return {"ok": not errors, "errors": errors, "warnings": warnings, "checks": checks}


# ---------------------------------------------------------------------------
# Cache inspection, quarantine, aggregation and analysis identity
# ---------------------------------------------------------------------------


def inspect_cache_file(
    path: str | os.PathLike[str],
    expected_identity: Mapping[str, Any],
    *,
    allow_pending_manifest: bool = False,
    expected_suite: str | None = None,
    **validation_kwargs: Any,
) -> dict[str, Any]:
    """Classify an existing cache file without modifying it."""

    p = Path(path)
    if not p.exists():
        return {"status": "missing", "usable": False, "path": str(p)}
    try:
        rec = json.loads(p.read_text(encoding="utf-8"))
    except Exception as exc:
        return {
            "status": "corrupt_json",
            "usable": False,
            "path": str(p),
            "reason": f"{type(exc).__name__}: {exc}",
        }
    if not isinstance(rec, dict) or not isinstance(rec.get("meta"), dict):
        return {"status": "schema_invalid", "usable": False, "path": str(p), "reason": "missing meta object"}
    meta = rec["meta"]
    if "identity" not in meta:
        status = "legacy_v1_or_unidentified" if meta.get("status") == "ok" else "incomplete"
        return {
            "status": status,
            "usable": False,
            "path": str(p),
            "reason": "record has no identity field; allowed as v1 history only, never as v2 cache",
        }
    ident = meta.get("identity")
    if not isinstance(ident, dict):
        return {"status": "schema_invalid", "usable": False, "path": str(p), "reason": "identity is not an object"}
    if ident.get("identity_sha256") != expected_identity.get("identity_sha256"):
        return {
            "status": "identity_mismatch",
            "usable": False,
            "path": str(p),
            "diffs": identity_mismatch_details(expected_identity, ident),
        }
    validation = validate_v2_record(rec, expected_identity, **validation_kwargs)
    if not validation["ok"]:
        return {
            "status": "invalid_record",
            "usable": False,
            "path": str(p),
            "errors": validation["errors"],
        }
    manifest_present = find_run_content_manifest(p) is not None
    binding = inspect_content_binding(
        p,
        expected_identity,
        rec,
        require_manifest=bool(manifest_present and not allow_pending_manifest),
        expected_suite=expected_suite,
    )
    if not binding["ok"]:
        return {
            "status": binding.get("status") or "content_binding_invalid",
            "usable": False,
            "path": str(p),
            "errors": binding.get("errors", []),
            "warnings": binding.get("warnings", []),
            "content_binding": binding.get("mode"),
            "binding": binding,
        }
    return {
        "status": "valid",
        "usable": True,
        "path": str(p),
        "content_binding": binding.get("mode"),
        "binding": binding,
        "warnings": validation.get("warnings", []),
    }


def quarantine_invalid_file(
    path: str | os.PathLike[str],
    inspection: Mapping[str, Any],
    *,
    quarantine_dir: str | os.PathLike[str],
    cache_log_path: str | os.PathLike[str] | None = None,
    task_label: str | None = None,
    reason_override: str | None = None,
) -> Path:
    """Move an invalid cache file aside, preserving its original bytes.

    A production sidecar (<raw>.json.sha256.json), if present, is moved next to
    the quarantined raw file so both pieces of evidence stay together.
    """

    src = Path(path)
    qdir = Path(quarantine_dir)
    qdir.mkdir(parents=True, exist_ok=True)
    reason = reason_override or str(inspection.get("status", "invalid"))
    stamp = utc_now_iso().replace(":", "").replace("-", "").replace("+", "z")
    base = f"{src.stem}.{reason}.{stamp}"
    dst = qdir / f"{base}.json"
    counter = 1
    while dst.exists():
        dst = qdir / f"{base}.{counter}.json"
        counter += 1
    os.replace(src, dst)
    sidecar_src = content_sidecar_path(src)
    sidecar_dst: Path | None = None
    if sidecar_src.exists():
        candidate = dst.with_name(dst.name + CONTENT_SIDECAR_SUFFIX)
        os.replace(sidecar_src, candidate)
        sidecar_dst = candidate
    entry = {
        "utc": utc_now_iso(),
        "event": "quarantine_invalid_cache",
        "task": task_label,
        "original_path": str(src),
        "quarantine_path": str(dst),
        "status": inspection.get("status"),
        "reason": inspection.get("reason"),
        "diffs": inspection.get("diffs"),
        "errors": inspection.get("errors"),
        "sidecar_original_path": str(sidecar_src) if sidecar_dst is not None else None,
        "sidecar_quarantine_path": str(sidecar_dst) if sidecar_dst is not None else None,
    }
    if cache_log_path is not None:
        log_path = Path(cache_log_path)
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with log_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(_json_safe(entry), ensure_ascii=False) + "\n")
    return dst


def validate_aggregate(
    entries: Sequence[Mapping[str, Any]],
    expected_identities: Mapping[tuple[str, float | None, int], Mapping[str, Any]],
    *,
    allow_partial: bool = False,
    expected_suite: str | None = None,
) -> dict[str, Any]:
    """Validate a set of loaded records before aggregation.

    Each entry provides path, record and optionally validation fields.  The
    supplied ``validation`` field is deliberately ignored: validate_v2_record
    is always recomputed here, and when the path exists the record must equal
    the file on disk and pass inspect_content_binding (sidecar/manifest).
    Duplicates, unregistered records, mixed identities/protocols and invalid
    records are always rejected; missing records are rejected unless
    allow_partial=True (then reported explicitly as partial progress).
    """

    duplicates: list[str] = []
    unregistered: list[str] = []
    mixed: list[str] = []
    invalid: list[str] = []
    seen: dict[tuple[str, float | None, int], str] = {}
    n_valid = 0
    n_bound = 0
    n_legacy_absent = 0
    binding_modes: dict[str, int] = {}
    ignored_validation_claims = 0
    resolved_suite = expected_suite
    if resolved_suite is None:
        attached_suites = {
            str(getattr(ident, "expected_suite"))
            for ident in expected_identities.values()
            if getattr(ident, "expected_suite", None)
        }
        if len(attached_suites) == 1:
            resolved_suite = next(iter(attached_suites))
    for entry in entries:
        path = str(entry.get("path"))
        rec = entry.get("record")
        if "validation" in entry:
            ignored_validation_claims += 1
        if not isinstance(rec, dict) or not isinstance(rec.get("meta"), dict):
            invalid.append(f"{path}: record/meta not object")
            continue
        meta = rec["meta"]
        try:
            raw_strength = meta.get("strength")
            key = (
                str(meta.get("scenario")),
                None if raw_strength is None else _as_float(raw_strength),
                int(meta.get("seed")),
            )
        except Exception:
            invalid.append(f"{path}: cannot derive task key")
            continue
        if key not in expected_identities:
            unregistered.append(f"{path}: unregistered task {key}")
            continue
        if key in seen:
            duplicates.append(f"{key}: {seen[key]} and {path}")
            continue
        seen[key] = path
        expected = expected_identities[key]
        identity = meta.get("identity")
        if not isinstance(identity, dict) or identity.get("identity_sha256") != expected.get("identity_sha256"):
            diffs = identity_mismatch_details(expected, identity) if isinstance(identity, dict) else ["missing identity"]
            mixed.append(f"{path}: identity mismatch: {diffs[:3]}")
            continue
        # Never trust entry["validation"]: recompute from the raw record.
        validation = validate_v2_record(rec, expected)
        if not validation.get("ok"):
            invalid.append(f"{path}: {validation.get("errors", [])[:5]}")
            continue
        p = Path(path)
        mode = "legacy_absent"
        if p.exists():
            try:
                disk_rec = json.loads(p.read_text(encoding="utf-8"))
            except Exception as exc:
                invalid.append(f"{path}: disk record unreadable: {type(exc).__name__}: {exc}")
                continue
            if canonical_json(disk_rec) != canonical_json(rec):
                invalid.append(f"{path}: in-memory record differs from file on disk")
                continue
            binding = inspect_content_binding(
                p,
                expected,
                rec,
                require_manifest=find_run_content_manifest(p) is not None,
                expected_suite=resolved_suite,
            )
            if not binding["ok"]:
                invalid.append(
                    f"{path}: content_binding {binding.get("status")}: {binding.get("errors", [])[:4]}"
                )
                continue
            mode = str(binding.get("mode") or "unknown")
            binding_modes[mode] = binding_modes.get(mode, 0) + 1
            if mode == "legacy_absent":
                n_legacy_absent += 1
            else:
                n_bound += 1
        else:
            digest = meta.get("content_digest")
            if isinstance(digest, str) and digest:
                invalid.append(f"{path}: bound record path does not exist; cannot verify production content binding")
                continue
            binding_modes["legacy_absent_in_memory"] = binding_modes.get("legacy_absent_in_memory", 0) + 1
            n_legacy_absent += 1
        n_valid += 1
    missing_keys = sorted(
        set(expected_identities) - set(seen),
        key=lambda k: (k[0], -1.0 if k[1] is None else float(k[1]), k[2]),
    )
    missing = [str(k) for k in missing_keys]
    errors: list[str] = []
    if duplicates:
        errors.extend("duplicate: " + x for x in duplicates)
    if unregistered:
        errors.extend("unregistered: " + x for x in unregistered)
    if mixed:
        errors.extend("mixed: " + x for x in mixed)
    if invalid:
        errors.extend("invalid: " + x for x in invalid)
    if missing and not allow_partial:
        errors.extend("missing: " + x for x in missing)
    partial = bool(missing) and bool(allow_partial)
    return {
        "ok": not errors,
        "partial": partial,
        "n_expected": len(expected_identities),
        "n_valid": n_valid,
        "n_seen": len(seen),
        "n_bound": n_bound,
        "n_legacy_absent": n_legacy_absent,
        "binding_modes": binding_modes,
        "ignored_validation_claims": ignored_validation_claims,
        "missing": missing,
        "duplicates": duplicates,
        "unregistered": unregistered,
        "mixed": mixed,
        "invalid": invalid,
        "errors": errors,
    }


def build_analysis_identity(
    protocol: Mapping[str, Any],
    input_paths: Sequence[str | os.PathLike[str]],
    *,
    protocol_sha256: str,
    block_lengths: Sequence[int],
    primary_block_length: int,
    n_boot: int,
    bootstrap_seed_offset: int,
    endpoints: Sequence[str],
    primary_endpoints: Mapping[str, Any],
    seed_sets: Mapping[str, Any],
    method: str,
    input_base: str | os.PathLike[str] | None = None,
    code_fingerprint: str | None = None,
    input_bindings: Mapping[str, Mapping[str, Any]] | None = None,
    content_binding_summary: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Identity for a statistical output, binding production-time input digests.

    When input_bindings are supplied (from load_validated_run: production
    sidecar/manifest or frozen legacy anchor), the bound bytes/sha256 come from
    that binding and the current file must still match them; hashes are not
    merely re-derived from the current file.  Without bindings the legacy
    fallback is explicitly marked ``current_file_unbound``.
    """

    base = Path(input_base) if input_base is not None else PROJECT_ROOT
    files: list[dict[str, Any]] = []
    sources: dict[str, int] = {}
    for raw_path in sorted(str(p) for p in input_paths):
        p = Path(raw_path)
        try:
            rel = p.resolve().relative_to(base.resolve()).as_posix()
        except Exception:
            rel = p.as_posix()
        current_bytes = p.stat().st_size
        current_sha = sha256_file(p)
        binding: Mapping[str, Any] | None = None
        if isinstance(input_bindings, Mapping):
            for key in (str(raw_path), str(p), p.as_posix(), rel):
                candidate = input_bindings.get(key)
                if isinstance(candidate, Mapping):
                    binding = candidate
                    break
        if binding is None:
            entry: dict[str, Any] = {
                "path": rel,
                "bytes": current_bytes,
                "sha256": current_sha,
                "binding_source": "current_file_unbound",
                "content_production_bound": False,
            }
            source = "current_file_unbound"
        else:
            source = str(binding.get("source") or binding.get("binding_source") or "unknown")
            bound_sha = str(binding.get("sha256") or "")
            bound_bytes_raw = binding.get("bytes")
            if not bound_sha or bound_bytes_raw is None:
                raise ValueError(f"input binding for {rel} lacks sha256/bytes")
            bound_bytes = int(bound_bytes_raw)
            if current_sha != bound_sha or current_bytes != bound_bytes:
                raise ValueError(
                    f"input binding mismatch for {rel}: current bytes/sha256 differ from {source} binding"
                )
            entry = {
                "path": rel,
                "bytes": bound_bytes,
                "sha256": bound_sha,
                "binding_source": source,
                "content_production_bound": source in {"production_manifest", "production_sidecar"},
            }
            for extra in (
                "content_digest",
                "written_utc",
                "sidecar_path",
                "manifest_path",
                "manifest_file_sha256",
                "anchor_path",
                "anchor_file_sha256",
                "anchor_analysis_identity_sha256",
                "legacy_absent",
            ):
                if extra in binding and binding[extra] is not None:
                    entry[extra] = _json_safe(binding[extra])
        files.append(entry)
        sources[source] = sources.get(source, 0) + 1
    if content_binding_summary is not None:
        content_binding = _json_safe(dict(content_binding_summary))
    else:
        source_set = set(sources)
        if source_set == {"production_manifest"}:
            mode = "production_manifest"
        elif source_set == {"production_sidecar"}:
            mode = "production_sidecar"
        elif source_set == {"legacy_anchor"}:
            mode = "legacy_anchor"
        elif not source_set:
            mode = "empty"
        else:
            mode = "mixed_or_unbound"
        content_binding = {
            "mode": mode,
            "sources": dict(sorted(sources.items())),
            "legacy_absent": bool(source_set and source_set == {"legacy_anchor"}),
            "production_bound": bool(source_set and source_set <= {"production_manifest", "production_sidecar"}),
        }
    identity: dict[str, Any] = {
        "analysis_schema_version": ANALYSIS_SCHEMA_VERSION,
        "protocol_version": str(protocol.get("version")),
        "protocol_sha256": str(protocol_sha256),
        "code_fingerprint": str(
            code_fingerprint or protocol.get("code_fingerprint") or current_code_fingerprint()
        ),
        "inputs": {"files": files, "n_files": len(files), "manifest_sha256": hash_object(files)},
        "content_binding": content_binding,
        "block_lengths": [int(x) for x in block_lengths],
        "primary_block_length": int(primary_block_length),
        "n_boot": int(n_boot),
        "bootstrap_seed_offset": int(bootstrap_seed_offset),
        "endpoints": list(endpoints),
        "primary_endpoints": _json_safe(primary_endpoints),
        "seed_sets": _json_safe(seed_sets),
        "method": method,
    }
    identity["analysis_identity_sha256"] = hash_object(identity)
    return identity


def hash_json_file(path: str | os.PathLike[str]) -> str:
    return sha256_file(path)
