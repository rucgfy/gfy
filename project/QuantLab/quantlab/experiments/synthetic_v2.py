"""Synthetic v2 runner: weak-signal power, C2 interaction control and cache safety.

Design:
* one JSON per (scenario, strength, seed) under <out>/raw/; identity is stored in
  every record and checked before any resume skip;
* legacy v1 records have no identity and are never accepted as v2 cache;
* invalid/conflicting/corrupt files are moved to <out>/quarantine/ (original
  bytes preserved) and the task is recomputed; events are logged;
* the config / protocol snapshots and the expected task identities are saved
  in <out>/run_manifest.json for independent re-validation;
* progress is written after every finished task so interrupted runs leave an
  explicit partial-progress marker.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import math
import os
import shutil
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

import numpy as np
import pandas as pd

from ..artifacts import (
    PROJECT_ROOT,
    code_fingerprint,
    configure_logging,
    environment_info,
    hash_object,
    sha256_file,
    utc_now_iso,
    write_json,
)
from ..backtest.engine import run_strategy
from ..config import load_config
from ..data.calendar import build_schedule
from ..data.ingest import apply_cutoff
from ..models import make_folds, run_model_cv
from ..pipeline import (
    DEV_YEARS,
    _A_targets,
    _B_targets,
    _compute_scores_for_schedule,
    _require_schedule,
    _score_frame_for_eval,
    _score_panel,
    _targets_from_predictions,
)
from ..reporting.performance import summarise_strategy
from ..research.diagnostics import evaluate_signals
from ..research.interaction import attach_interaction_feature
from ..research.labels import build_labels
from .c2_ridge import run_c2_predictions
from .phase2_dgp import build_market
from .task_identity import (
    CONTENT_BINDING_SCHEMA_VERSION,
    CONTENT_DIGEST_ALGO,
    CONTENT_MANIFEST_KIND,
    CONTENT_MANIFEST_NAME,
    CONTENT_SIDECAR_KIND,
    RECORD_SCHEMA_VERSION,
    V2_MODELS,
    V2_STRATEGIES,
    _json_safe,
    attach_content_digest,
    compute_content_digest,
    content_sidecar_path,
    expected_eval_dates,
    iter_raw_record_files,
    inspect_cache_file,
    make_task_identity,
    quarantine_invalid_file,
    validate_content_manifest_document,
    validate_v2_record,
    with_expected_suite,
)

DEFAULT_PROTOCOL = "configs/synthetic_v2.json"
DEFAULT_CONFIG = "configs/demo.toml"


def parse_seeds(text: str | None) -> list[int]:
    if text is None:
        return []
    text = str(text).strip()
    if not text:
        return []
    out: list[int] = []
    for part in text.split(","):
        part = part.strip()
        if not part:
            continue
        if ":" in part:
            a, b = part.split(":", 1)
            out.extend(range(int(a), int(b) + 1))
        elif "-" in part:
            a, b = part.split("-", 1)
            out.extend(range(int(a), int(b) + 1))
        else:
            out.append(int(part))
    return out


def resolve_path(path: str | os.PathLike[str]) -> Path:
    p = Path(path)
    return p if p.is_absolute() else (PROJECT_ROOT / p)


def load_protocol(path: str | os.PathLike[str]) -> tuple[dict[str, Any], str, Path]:
    p = resolve_path(path)
    if not p.exists():
        raise FileNotFoundError(f"protocol not found: {p}")
    raw = p.read_bytes()
    obj = json.loads(raw.decode("utf-8"))
    return obj, hashlib.sha256(raw).hexdigest(), p


def protocol_conditions(protocol: Mapping[str, Any]) -> list[dict[str, Any]]:
    conditions = protocol.get("conditions")
    if not isinstance(conditions, Mapping):
        raise ValueError("protocol.conditions must be a mapping of scenario -> list")
    out: list[dict[str, Any]] = []
    for scenario in ("null", "linear", "nonlinear"):
        for item in conditions.get(scenario, []) or []:
            cond = dict(item)
            cond.setdefault("scenario", scenario)
            if str(cond["scenario"]).lower() == "null":
                cond["strength"] = None
                cond.setdefault("tag", "null")
            else:
                cond["strength"] = float(cond["strength"])
                cond.setdefault("tag", f"{cond['scenario']}_s{cond['strength']:g}")
            out.append(cond)
    return out


def select_conditions(
    protocol: Mapping[str, Any],
    suite: str,
    *,
    scenarios: Sequence[str] | None = None,
    strengths: Sequence[float] | None = None,
) -> list[dict[str, Any]]:
    if suite == "reference":
        cond = dict(protocol.get("reference_condition", {"scenario": "null", "strength": None, "tag": "null"}))
        cond["scenario"] = str(cond.get("scenario", "null")).lower()
        cond["strength"] = None if cond["scenario"] == "null" else float(cond["strength"])
        cond.setdefault("tag", "null" if cond["strength"] is None else f"{cond['scenario']}_s{cond['strength']:g}")
        return [cond]
    items = protocol_conditions(protocol)
    if scenarios:
        wanted = {str(s).strip().lower() for s in scenarios if str(s).strip()}
        items = [c for c in items if c["scenario"] in wanted]
    if strengths:
        wanted_s = {float(s) for s in strengths}
        items = [c for c in items if c["scenario"] == "null" or (c["strength"] is not None and float(c["strength"]) in wanted_s)]
    return items


def task_key(scenario: str, strength: float | None, seed: int) -> tuple[str, float | None, int]:
    return (str(scenario), None if strength is None else float(strength), int(seed))


def raw_filename(scenario: str, strength: float | None, seed: int) -> str:
    tag = "snone" if strength is None else f"s{float(strength):g}"
    return f"{scenario}_{tag}_{int(seed)}.json"


def _frame_digest(df: pd.DataFrame, cols: Sequence[str], sort_keys: Sequence[str]) -> str:
    present = [c for c in cols if c in df.columns]
    out = df.loc[:, present].copy()
    keys = [k for k in sort_keys if k in out.columns]
    if keys:
        out = out.sort_values(keys, kind="mergesort")
    out = out.reset_index(drop=True)
    return hashlib.sha256(out.to_csv(index=False).encode("utf-8")).hexdigest()


def market_digest(tables: Mapping[str, pd.DataFrame]) -> str:
    h = hashlib.sha256()
    specs = [
        ("bars", ["date", "symbol", "open", "close", "adj_open", "adj_close", "turnover", "volume", "status"], ["date", "symbol"]),
        ("security_rules", ["date", "symbol", "buy_min", "buy_step", "sell_step", "limit_up", "limit_down", "has_limit", "can_buy_open", "can_sell_open"], ["date", "symbol"]),
        ("members", ["symbol", "in_date", "out_date"], ["symbol", "in_date"]),
        ("calendar", ["date", "is_trading_day"], ["date"]),
        ("exposures", ["date", "symbol", "market_cap"], ["date", "symbol"]),
    ]
    for name, cols, keys in specs:
        if name not in tables:
            continue
        h.update(name.encode("utf-8"))
        h.update(b"\0")
        h.update(_frame_digest(tables[name], cols, keys).encode("ascii"))
        h.update(b"\0")
    if "events" in tables and isinstance(tables["events"], pd.DataFrame):
        h.update(b"events\0")
        ev = tables["events"]
        ev_cols = sorted(str(c) for c in ev.columns)
        h.update(_frame_digest(ev, ev_cols, ev_cols[:2]).encode("ascii"))
    return h.hexdigest()


def _trading_unit_from_rules(tables: Mapping[str, pd.DataFrame]) -> dict[str, int]:
    rules = tables.get("security_rules")
    out: dict[str, int] = {}
    for col in ("buy_min", "buy_step", "sell_step"):
        if rules is None or col not in rules.columns:
            raise ValueError(f"security_rules missing {col}")
        vals = pd.to_numeric(rules[col], errors="coerce").dropna().unique()
        if len(vals) != 1:
            raise ValueError(f"security_rules.{col} is not constant: {vals[:5]}")
        out[col] = int(round(float(vals[0])))
    return out


def evaluate_market_v2(
    tables: Mapping[str, pd.DataFrame],
    cfg: Mapping[str, Any],
    *,
    scenario: str,
    strength: float | None,
    seed: int,
    identity: Mapping[str, Any],
    validate_inputs: bool = False,
) -> dict[str, Any]:
    """Run one synthetic market through A/B/C/D/C2 with the frozen protocol."""

    t0 = time.perf_counter()
    cfg = copy.deepcopy(dict(cfg))
    cfg["seed"] = int(seed)
    unit = _trading_unit_from_rules(tables)
    if unit != dict(identity["trading_unit"]):
        raise ValueError(f"market trading unit {unit} does not match identity {identity['trading_unit']}")
    tables_cut = apply_cutoff(tables, cfg["dev_end"])
    schedule = _require_schedule(build_schedule(
        tables_cut["calendar"], cfg["signal_start"], cfg["dev_end"], data_end=cfg["dev_end"]
    ))
    features, scores, targets_b, coverage = _compute_scores_for_schedule(tables_cut, schedule, cfg)
    labels = build_labels(schedule, tables_cut["bars"], tables_cut["events"])
    score_panel = _score_panel(scores, cfg)
    folds = make_folds(labels, cfg, years=DEV_YEARS)
    predictions, model_trials, fold_audit = run_model_cv(score_panel, labels, folds, cfg)
    # C2: same paths, folds, validation selection and portfolio rule; one extra
    # pre-specified interaction feature computed on the visible score panel.
    score_panel_c2 = attach_interaction_feature(score_panel)
    c2_preds, c2_trials = run_c2_predictions(score_panel_c2, labels, folds, cfg)
    predictions_all = pd.concat([predictions, c2_preds], ignore_index=True)
    if isinstance(c2_trials, pd.DataFrame):
        trials_all = pd.concat([model_trials, c2_trials], ignore_index=True)
    else:
        trials_all = model_trials
    eval_schedule = schedule.loc[pd.to_datetime(schedule["signal_date"]).dt.year.isin(DEV_YEARS)].copy()
    eval_dates = list(pd.to_datetime(eval_schedule["signal_date"]))
    scores_eval = _score_frame_for_eval(scores, predictions_all, eval_dates)
    labels_eval = labels.loc[pd.to_datetime(labels["signal_date"]).isin(eval_dates)].copy()
    monthly_ic, _ = evaluate_signals(scores_eval, labels_eval)
    ridge_pred = predictions_all.loc[predictions_all["model_id"] == "ridge"]
    lgbm_pred = predictions_all.loc[predictions_all["model_id"] == "lightgbm"]
    c2_pred = predictions_all.loc[predictions_all["model_id"] == "ridge_c2"]
    targets: dict[str, pd.DataFrame] = {}
    targets["A_equal_weight"] = _A_targets(scores, eval_dates, cfg)
    targets["B_equal_score"] = _B_targets(targets_b, eval_dates)
    targets["C_ridge"] = _targets_from_predictions(ridge_pred, cfg).drop(columns=["model_id"], errors="ignore")
    targets["D_lightgbm"] = _targets_from_predictions(lgbm_pred, cfg).drop(columns=["model_id"], errors="ignore")
    targets["C2_ridge_interaction"] = _targets_from_predictions(c2_pred, cfg).drop(columns=["model_id"], errors="ignore")
    market = {k: tables_cut[k] for k in ("bars", "security_rules", "events", "calendar") if k in tables_cut}
    monthly_ic_rows = [
        {
            "signal_date": pd.Timestamp(r.signal_date).strftime("%Y-%m-%d"),
            "model_id": str(r.model_id),
            "rank_ic": float(r.rank_ic) if pd.notna(r.rank_ic) else None,
            "n": int(r.n),
            "ic_status": str(getattr(r, "ic_status", "")),
        }
        for r in monthly_ic.itertuples(index=False)
    ]
    monthly_return_rows: list[dict[str, Any]] = []
    summaries: list[dict[str, Any]] = []
    for sid in V2_STRATEGIES:
        tg = targets.get(sid, pd.DataFrame())
        res = run_strategy(
            eval_schedule, tg, market, cfg, strategy_id=sid, initial_cash=float(cfg["initial_cash"])
        )
        mr = res["monthly_returns"]
        for row in mr.to_dict("records"):
            monthly_return_rows.append({
                "signal_date": pd.Timestamp(row["signal_date"]).strftime("%Y-%m-%d"),
                "start_date": pd.Timestamp(row["start_date"]).strftime("%Y-%m-%d"),
                "end_date": pd.Timestamp(row["end_date"]).strftime("%Y-%m-%d"),
                "strategy_id": sid,
                "return": float(row["return"]),
                "turnover": float(row["turnover"]),
                "fees": float(row["fees"]),
                "is_initial_build": bool(row["is_initial_build"]),
                "start_equity": float(row["start_equity"]),
                "end_equity": float(row["end_equity"]),
                "gross_return": float(row["gross_return"]),
                "fee_drag": float(row["fee_drag"]),
                "n_trades": int(row["n_trades"]),
            })
        sm = summarise_strategy(
            sample="dev", strategy_id=sid, monthly_returns=mr, nav_daily=res["nav_daily"],
            benchmark_returns=None, annual_rf=float(cfg["annual_rf"]), trading_days=int(cfg["trading_days"]),
        )
        nav = res["nav_daily"]
        if nav is not None and not nav.empty and "equity" in nav.columns:
            eq = pd.to_numeric(nav["equity"], errors="coerce")
            cash = pd.to_numeric(nav["cash"], errors="coerce")
            sm["avg_cash_weight"] = float((cash / eq).dropna().mean())
            sm["avg_invested_ratio"] = float(1.0 - sm["avg_cash_weight"])
        summaries.append(sm)
    pct_cols = [c for c in score_panel_c2.columns if c.endswith("_pct")]
    score_panel_c2_digest = hashlib.sha256(
        score_panel_c2.sort_values(["signal_date", "symbol"], kind="mergesort")
        .loc[:, pct_cols]
        .to_csv(index=False)
        .encode("utf-8")
    ).hexdigest()
    md = market_digest(tables_cut)
    took = time.perf_counter() - t0
    meta = {
        "scenario": scenario,
        "seed": int(seed),
        "strength": None if strength is None else float(strength),
        "minvar": False,
        "n_signals_all": int(len(schedule)),
        "n_months": int(len(eval_schedule)),
        "signal_start": str(eval_schedule["signal_date"].min().date()),
        "signal_end": str(eval_schedule["signal_date"].max().date()),
        "n_folds": int(len(folds)),
        "n_predictions": int(len(predictions_all)),
        "validate_inputs": bool(validate_inputs),
        "took_s": float(took),
        "finished_utc": utc_now_iso(),
        "status": "ok",
        "code_fingerprint": identity["code_fingerprint"],
        "protocol_sha256": identity["protocol_sha256"],
        "protocol_version": identity["protocol_version"],
        "identity": dict(identity),
        "market_digest": md,
        "score_panel_c2_digest": score_panel_c2_digest,
        "inputs_digest": hash_object({"market_digest": md, "score_panel_c2_digest": score_panel_c2_digest}),
        "schema_version": RECORD_SCHEMA_VERSION,
    }
    rec = _json_safe({
        "schema_version": RECORD_SCHEMA_VERSION,
        "meta": meta,
        "monthly_ic": monthly_ic_rows,
        "monthly_returns": monthly_return_rows,
        "summary": summaries,
        "model_trials": trials_all.to_dict("records") if isinstance(trials_all, pd.DataFrame) else [],
        "fold_audit": fold_audit.to_dict("records") if isinstance(fold_audit, pd.DataFrame) else [],
        "weight_audit": [],
    })
    # Production-time content digest: covers data, identity and all stable
    # meta fields; excludes meta.content_digest/took_s/finished_utc.
    attach_content_digest(rec)
    return rec

def expected_identities_for_protocol(
    protocol: Mapping[str, Any],
    cfg: Mapping[str, Any],
    *,
    suite: str,
    protocol_sha256: str,
    seeds: Sequence[int] | None = None,
    conditions: Sequence[Mapping[str, Any]] | None = None,
    code_fingerprint_override: str | None = None,
) -> dict[tuple[str, float | None, int], dict[str, Any]]:
    seed_list = list(seeds) if seeds else [int(s) for s in protocol["seeds"][suite]]
    conds = list(conditions) if conditions is not None else select_conditions(protocol, suite)
    out: dict[tuple[str, float | None, int], dict[str, Any]] = {}
    cp = code_fingerprint_override or protocol.get("code_fingerprint") or code_fingerprint()
    for cond in conds:
        for seed in seed_list:
            ident = make_task_identity(
                cfg,
                protocol,
                scenario=str(cond["scenario"]),
                strength=cond.get("strength"),
                seed=int(seed),
                protocol_sha256=protocol_sha256,
                code_fingerprint=cp,
                trading_unit=protocol.get("trading_unit"),
            )
            key = task_key(ident["market_mechanism"]["scenario"], ident["signal_strength"], int(seed))
            out[key] = with_expected_suite(ident, suite)
    return out


def build_tasks(
    protocol: Mapping[str, Any],
    *,
    suite: str,
    out_dir: Path,
    config_path: Path,
    protocol_path: Path,
    protocol_sha256: str,
    seeds: Sequence[int] | None = None,
    conditions: Sequence[Mapping[str, Any]] | None = None,
    resume: bool = True,
    validate_inputs: bool = False,
    code_fingerprint_override: str | None = None,
) -> list[dict[str, Any]]:
    cfg = load_config(str(config_path))
    seed_list = list(seeds) if seeds else [int(s) for s in protocol["seeds"][suite]]
    conds = list(conditions) if conditions is not None else select_conditions(protocol, suite)
    cp = code_fingerprint_override or protocol.get("code_fingerprint") or code_fingerprint()
    tasks: list[dict[str, Any]] = []
    for cond in conds:
        for seed in seed_list:
            ident = make_task_identity(
                cfg,
                protocol,
                scenario=str(cond["scenario"]),
                strength=cond.get("strength"),
                seed=int(seed),
                protocol_sha256=protocol_sha256,
                code_fingerprint=cp,
                trading_unit=protocol.get("trading_unit"),
            )
            ident = with_expected_suite(ident, suite)
            out_path = out_dir / "raw" / raw_filename(str(cond["scenario"]), cond.get("strength"), int(seed))
            tasks.append({
                "suite": suite,
                "scenario": str(cond["scenario"]),
                "strength": None if cond.get("strength") is None else float(cond["strength"]),
                "seed": int(seed),
                "out_path": str(out_path),
                "config_path": str(config_path),
                "protocol_path": str(protocol_path),
                "protocol_sha256": protocol_sha256,
                "identity": ident,
                "resume": bool(resume),
                "validate_inputs": bool(validate_inputs),
                "quarantine_dir": str(out_dir / "quarantine"),
                "label": f"{cond['scenario']}_s{cond.get('strength')}_{seed}",
            })
    return tasks


def _atomic_write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{time.time_ns()}.tmp")
    text = json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    tmp.write_text(text, encoding="utf-8")
    for attempt in range(20):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            time.sleep(0.05 * (attempt + 1))
    # Last resort: the destination is briefly held open by another reader on
    # Windows.  Write the complete payload directly instead of losing progress.
    path.write_text(text, encoding="utf-8")
    try:
        tmp.unlink()
    except OSError:
        pass


def write_content_sidecar(
    raw_path: str | os.PathLike[str],
    rec: Mapping[str, Any],
    *,
    written_utc: str | None = None,
) -> dict[str, Any]:
    """Write <raw>.json.sha256.json after the raw file was atomically written.

    The sidecar binds the exact bytes on disk (sha256 + bytes), the task
    identity hash and the record content digest produced at write time.
    """

    p = Path(raw_path)
    raw_bytes = p.read_bytes()
    file_sha = hashlib.sha256(raw_bytes).hexdigest()
    meta = rec.get("meta") if isinstance(rec, Mapping) else None
    if not isinstance(meta, Mapping):
        raise ValueError("record has no meta object")
    ident = meta.get("identity")
    if not isinstance(ident, Mapping):
        raise ValueError("record has no identity object")
    digest = meta.get("content_digest")
    if not isinstance(digest, str) or len(digest) != 64:
        raise ValueError("record has no valid meta.content_digest")
    sidecar = {
        "schema_version": CONTENT_BINDING_SCHEMA_VERSION,
        "kind": CONTENT_SIDECAR_KIND,
        "raw_file": p.name,
        "bytes": len(raw_bytes),
        "sha256": file_sha,
        "identity_sha256": ident.get("identity_sha256"),
        "content_digest": digest,
        "content_digest_algo": CONTENT_DIGEST_ALGO,
        "record_schema_version": rec.get("schema_version"),
        "code_fingerprint": ident.get("code_fingerprint"),
        "written_utc": written_utc or utc_now_iso(),
    }
    _atomic_write_json(content_sidecar_path(p), sidecar)
    return sidecar


def write_content_manifest(
    out_dir: str | os.PathLike[str],
    tasks: Sequence[Mapping[str, Any]],
    *,
    suite: str,
    protocol_sha256: str,
    code_fingerprint: str,
    partial: bool = False,
    n_expected_total: int | None = None,
    extra_errors: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Build the run-level content_manifest.json from production sidecars.

    Every listed entry is re-verified against the current raw bytes and the
    sidecar; the manifest records the production-time bytes/sha256,
    identity_sha256 and content_digest for restore, aggregation and analysis.
    """

    out = Path(out_dir)
    entries: list[dict[str, Any]] = []
    errors: list[str] = list(extra_errors or [])
    for task in tasks:
        raw_path = Path(task["out_path"])
        if not raw_path.exists():
            continue
        sidecar_p = content_sidecar_path(raw_path)
        if not sidecar_p.exists():
            errors.append(f"{raw_path.name}: sidecar_missing")
            continue
        try:
            sidecar = json.loads(sidecar_p.read_text(encoding="utf-8"))
            rec = json.loads(raw_path.read_text(encoding="utf-8"))
        except Exception as exc:
            errors.append(f"{raw_path.name}: unreadable: {type(exc).__name__}: {exc}")
            continue
        raw_bytes = raw_path.read_bytes()
        current_sha = hashlib.sha256(raw_bytes).hexdigest()
        problems: list[str] = []
        if not isinstance(sidecar, dict):
            problems.append("sidecar_not_object")
            sidecar = {}
        if sidecar.get("kind") != CONTENT_SIDECAR_KIND:
            problems.append("sidecar_kind_mismatch")
        if sidecar.get("schema_version") != CONTENT_BINDING_SCHEMA_VERSION:
            problems.append("sidecar_schema_version_mismatch")
        meta = rec.get("meta") if isinstance(rec, Mapping) else None
        ident = meta.get("identity") if isinstance(meta, Mapping) else None
        if not isinstance(meta, dict) or not isinstance(ident, dict):
            problems.append("record_meta_identity_missing")
        else:
            if sidecar.get("sha256") != current_sha:
                problems.append("sidecar_sha256_mismatch")
            if sidecar.get("bytes") != len(raw_bytes):
                problems.append("sidecar_bytes_mismatch")
            if sidecar.get("content_digest") != meta.get("content_digest"):
                problems.append("sidecar_content_digest_mismatch")
            if sidecar.get("identity_sha256") != ident.get("identity_sha256"):
                problems.append("sidecar_identity_sha256_mismatch")
            if ident.get("identity_sha256") != task["identity"].get("identity_sha256"):
                problems.append("task_identity_mismatch")
            if compute_content_digest(rec) != meta.get("content_digest"):
                problems.append("content_digest_mismatch")
        if problems:
            errors.append(f"{raw_path.name}: " + ",".join(problems))
            continue
        entries.append({
            "raw_file": raw_path.name,
            "bytes": len(raw_bytes),
            "sha256": current_sha,
            "identity_sha256": sidecar.get("identity_sha256"),
            "content_digest": sidecar.get("content_digest"),
            "written_utc": sidecar.get("written_utc"),
            "sidecar": sidecar_p.name,
            "sidecar_sha256": sha256_file(sidecar_p),
            "record_schema_version": rec.get("schema_version"),
        })
    entries.sort(key=lambda e: str(e["raw_file"]))
    n_expected = int(n_expected_total) if n_expected_total is not None else len(tasks)
    manifest = {
        "schema_version": CONTENT_BINDING_SCHEMA_VERSION,
        "kind": CONTENT_MANIFEST_KIND,
        "suite": suite,
        "generated_utc": utc_now_iso(),
        "protocol_sha256": protocol_sha256,
        "code_fingerprint": code_fingerprint,
        "binding_mode": "production_sidecar",
        "n_expected": n_expected,
        "n_files": len(entries),
        "partial": bool(partial),
        "binding_complete": not errors,
        "errors": errors,
        "files": entries,
        "files_manifest_sha256": hash_object(entries),
        "synthetic_only": True,
    }
    _atomic_write_json(out / CONTENT_MANIFEST_NAME, manifest)
    return manifest


def detect_legacy_cache(out_dir: str | os.PathLike[str]) -> dict[str, Any]:
    """Classify an existing output directory for safe resume decisions.

    Legacy v2 runs have raw records without meta.content_digest and without
    production sidecars/content_manifest.  A new-format run (or a crashed new
    run with sidecars) is resumable; a directory containing legacy raw files
    is refused unless force=True so old evidence is never silently reused or
    retroactively given a production manifest.
    """

    out = Path(out_dir)
    raw_dir = out / "raw"
    if not raw_dir.exists():
        return {"legacy": False, "reason": "no_raw_dir", "n_legacy": 0, "n_bound": 0, "examples": []}
    manifest_path = out / CONTENT_MANIFEST_NAME
    if manifest_path.exists():
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except Exception:
            manifest = None
        if isinstance(manifest, dict) and manifest.get("binding_mode") == "production_sidecar":
            return {"legacy": False, "reason": "production_manifest_present", "n_legacy": 0, "n_bound": len(iter_raw_record_files(raw_dir)), "examples": []}
    n_legacy = 0
    n_bound = 0
    examples: list[str] = []
    for p in iter_raw_record_files(raw_dir):
        has_digest = False
        try:
            rec = json.loads(p.read_text(encoding="utf-8"))
            meta = rec.get("meta") if isinstance(rec, Mapping) else None
            has_digest = isinstance(meta, Mapping) and isinstance(meta.get("content_digest"), str)
        except Exception:
            has_digest = False
        if has_digest or content_sidecar_path(p).exists():
            n_bound += 1
        else:
            n_legacy += 1
            if len(examples) < 5:
                examples.append(p.name)
    return {
        "legacy": n_legacy > 0,
        "reason": "legacy_raw_without_content_binding" if n_legacy else "all_existing_raw_bound",
        "n_legacy": n_legacy,
        "n_bound": n_bound,
        "examples": examples,
    }


def _default_evaluate(task: Mapping[str, Any]) -> dict[str, Any]:
    cfg = load_config(task["config_path"])
    cfg["seed"] = int(task["seed"])
    tables, _market_meta = build_market(
        cfg,
        int(task["seed"]),
        str(task["scenario"]),
        strength=task.get("strength"),
        validate=bool(task.get("validate_inputs", False)),
    )
    return evaluate_market_v2(
        tables,
        cfg,
        scenario=str(task["scenario"]),
        strength=task.get("strength"),
        seed=int(task["seed"]),
        identity=task["identity"],
        validate_inputs=bool(task.get("validate_inputs", False)),
    )


def run_single_task(task: Mapping[str, Any], evaluator: Any = None) -> dict[str, Any]:
    out_path = Path(task["out_path"])
    identity = task["identity"]
    t0 = time.perf_counter()
    inspect_kwargs = {
        "expected_strategies": identity["strategies"],
        "expected_models": identity["models"],
        "expected_signal_dates": identity["sample"]["signal_dates"],
    }
    # During resume a stale run-level manifest may not yet list a freshly
    # produced sidecar-bound file; inspect_cache_file tolerates that here and
    # run_suite rewrites content_manifest.json from all sidecars at the end.
    # A corrupt manifest (JSON null, missing required digest, wrong suite or
    # protocol identity) is never treated as "pending": it raises an error in
    # inspect_cache_file regardless of this resume tolerance.
    expected_suite = task.get("suite") or getattr(identity, "expected_suite", None)
    inspection = inspect_cache_file(
        out_path, identity, allow_pending_manifest=True, expected_suite=expected_suite, **inspect_kwargs
    )
    if inspection["status"] == "valid" and task.get("resume", True):
        return {
            "scenario": task["scenario"],
            "seed": task["seed"],
            "strength": task["strength"],
            "label": task["label"],
            "status": "skipped",
            "out_path": str(out_path),
            "took_s": 0.0,
            "content_binding": inspection.get("content_binding"),
        }
    quarantine_info = None
    if inspection["status"] != "missing":
        reason = None if task.get("resume", True) else "force_rerun"
        dst = quarantine_invalid_file(
            out_path,
            inspection,
            quarantine_dir=task["quarantine_dir"],
            task_label=task["label"],
            reason_override=reason,
        )
        quarantine_info = {
            "original_status": inspection.get("status"),
            "quarantine_path": str(dst),
            "diffs": inspection.get("diffs"),
            "errors": inspection.get("errors"),
        }
        # quarantine_invalid_file moves <raw>.json.sha256.json next to the
        # quarantined raw file when it exists; record that evidence path.
        candidate_sidecar = dst.with_name(dst.name + content_sidecar_path(out_path).name[len(out_path.name):])
        if candidate_sidecar.exists():
            quarantine_info["sidecar_quarantine_path"] = str(candidate_sidecar)
    try:
        rec = (evaluator or _default_evaluate)(task)
        if not isinstance(rec, dict) or not isinstance(rec.get("meta"), dict):
            raise RuntimeError("evaluator returned a record without a meta object")
        rec["meta"]["took_s"] = float(time.perf_counter() - t0)
        # Production-time content digest, recomputed after the volatile took_s
        # update (took_s/finished_utc are excluded from the digest payload).
        rec["meta"]["content_digest"] = compute_content_digest(rec)
        validation = validate_v2_record(rec, identity, **inspect_kwargs, require_content_digest=True)
        if not validation["ok"]:
            raise RuntimeError("self-validation failed: " + "; ".join(validation["errors"][:8]))
        _atomic_write_json(out_path, rec)
        sidecar = write_content_sidecar(out_path, rec)
        return {
            "scenario": task["scenario"],
            "seed": task["seed"],
            "strength": task["strength"],
            "label": task["label"],
            "status": "ok",
            "out_path": str(out_path),
            "took_s": float(time.perf_counter() - t0),
            "quarantine": quarantine_info,
            "content_digest": rec["meta"]["content_digest"],
            "sidecar_path": str(content_sidecar_path(out_path)),
            "sidecar_sha256": sidecar.get("sha256"),
        }
    except Exception as exc:
        return {
            "scenario": task["scenario"],
            "seed": task["seed"],
            "strength": task["strength"],
            "label": task["label"],
            "status": "error",
            "error": f"{type(exc).__name__}: {exc}",
            "out_path": str(out_path),
            "took_s": float(time.perf_counter() - t0),
            "quarantine": quarantine_info,
        }


def verify_protocol_lock(
    protocol: Mapping[str, Any],
    protocol_path: Path,
    config_path: Path,
    *,
    suite: str,
) -> dict[str, Any]:
    if suite not in {"formal", "reference"}:
        return {"required": False, "ok": True, "note": "pilot/draft suites are not lock-gated"}
    status = protocol.get("status")
    if status != "locked_before_formal_evaluation":
        raise RuntimeError(f"protocol status must be locked_before_formal_evaluation for {suite}, got {status!r}")
    lock_path = resolve_path(protocol.get("lock_path", "reports/synthetic_v2_protocol_lock.json"))
    if not lock_path.exists():
        raise RuntimeError(f"protocol lock not found: {lock_path}")
    lock = json.loads(lock_path.read_text(encoding="utf-8"))
    actual_protocol_sha = sha256_file(protocol_path)
    checks = {
        "protocol_sha256": lock.get("protocol_sha256") == actual_protocol_sha,
        "config_sha256": lock.get("config_sha256") == sha256_file(config_path),
        "code_fingerprint": lock.get("code_fingerprint") == code_fingerprint(),
    }
    if not all(checks.values()):
        raise RuntimeError(f"protocol lock mismatch: {checks}; lock={lock_path}")
    files = lock.get("file_sha256", {})
    mismatched = [rel for rel, expected in files.items() if not (resolve_path(rel).exists() and sha256_file(resolve_path(rel)) == expected)]
    if mismatched:
        raise RuntimeError(f"protocol lock file hashes mismatch: {mismatched[:8]}")
    if protocol.get("code_fingerprint") != code_fingerprint():
        raise RuntimeError("protocol.code_fingerprint does not equal current code_fingerprint")
    return {"required": True, "ok": True, "lock_path": str(lock_path), "protocol_sha256": actual_protocol_sha, **checks}


def _quarantine_invalid_content_manifest(
    out_dir: str | os.PathLike[str],
    *,
    suite: str,
    protocol_sha256: str,
    code_fingerprint: str,
) -> dict[str, Any] | None:
    """Move a corrupt/mismatched run-level manifest aside before resume.

    Valid per-file sidecars stay in place and can be reused; the damaged
    manifest bytes are preserved under <out>/quarantine/.  A valid (even
    partial) manifest is left untouched so per-file entries are still checked
    individually by run_single_task.  A missing manifest is genuine pending
    progress and is not an error here.
    """

    out = Path(out_dir)
    manifest_path = out / CONTENT_MANIFEST_NAME
    if not manifest_path.exists():
        return None
    errors: list[str] = []
    status = "content_manifest_corrupt"
    try:
        parsed = json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception as exc:
        errors.append(f"manifest_corrupt_json:{type(exc).__name__}: {exc}")
    else:
        doc = validate_content_manifest_document(
            parsed,
            expected_suite=suite,
            expected_protocol_sha256=protocol_sha256,
            expected_code_fingerprint=code_fingerprint,
        )
        if doc["ok"]:
            return None
        errors.extend(doc["structural"])
        errors.extend(doc["mismatch"])
        status = "content_manifest_corrupt" if doc["structural"] else "content_manifest_mismatch"
    qdir = out / "quarantine"
    qdir.mkdir(parents=True, exist_ok=True)
    stamp = utc_now_iso().replace(":", "").replace("-", "").replace("+", "z")
    dst = qdir / f"content_manifest.{status}.{stamp}.json"
    counter = 1
    while dst.exists():
        dst = qdir / f"content_manifest.{status}.{stamp}.{counter}.json"
        counter += 1
    os.replace(manifest_path, dst)
    return {
        "utc": utc_now_iso(),
        "event": "quarantine_invalid_content_manifest",
        "original_path": str(manifest_path),
        "quarantine_path": str(dst),
        "status": status,
        "errors": errors[:12],
    }


def _preserve_content_manifest_before_rewrite(out_dir: str | os.PathLike[str]) -> dict[str, Any] | None:
    """Copy the previous manifest into quarantine before a damaged run rewrites it."""

    out = Path(out_dir)
    manifest_path = out / CONTENT_MANIFEST_NAME
    if not manifest_path.exists():
        return None
    qdir = out / "quarantine"
    qdir.mkdir(parents=True, exist_ok=True)
    stamp = utc_now_iso().replace(":", "").replace("-", "").replace("+", "z")
    dst = qdir / f"content_manifest.before_rewrite.{stamp}.json"
    counter = 1
    while dst.exists():
        dst = qdir / f"content_manifest.before_rewrite.{stamp}.{counter}.json"
        counter += 1
    shutil.copy2(manifest_path, dst)
    return {
        "utc": utc_now_iso(),
        "event": "preserve_manifest_before_rewrite",
        "original_path": str(manifest_path),
        "copy_path": str(dst),
    }


def run_suite(
    *,
    suite: str,
    protocol_path: str | os.PathLike[str] = DEFAULT_PROTOCOL,
    config_path: str | os.PathLike[str] = DEFAULT_CONFIG,
    out_dir: str | os.PathLike[str] | None = None,
    workers: int = 8,
    seeds: Sequence[int] | None = None,
    scenarios: Sequence[str] | None = None,
    strengths: Sequence[float] | None = None,
    force: bool = False,
    limit: int | None = None,
    validate_inputs: bool = False,
    code_fingerprint_override: str | None = None,
) -> dict[str, Any]:
    logger = configure_logging()
    if code_fingerprint_override and suite != "pilot":
        raise RuntimeError("code_fingerprint_override is only allowed for pilot/draft suites")
    protocol, protocol_sha, proto_p = load_protocol(protocol_path)
    cfg_p = resolve_path(config_path)
    if out_dir is None:
        stamp = utc_now_iso().replace(":", "").replace("-", "")
        out_dir_p = PROJECT_ROOT / "runs" / "synthetic_v2" / f"{suite}_{stamp}"
    else:
        out_dir_p = resolve_path(out_dir)
    out_dir_p.mkdir(parents=True, exist_ok=True)
    legacy_probe = detect_legacy_cache(out_dir_p)
    if legacy_probe["legacy"] and not force:
        raise RuntimeError(
            "refusing to resume a legacy v2 cache without production content binding: "
            f"{legacy_probe['n_legacy']} legacy raw file(s) e.g. {legacy_probe['examples'][:3]}; "
            "use a new output directory or --force (old bytes are quarantined, never retro-bound)"
        )
    lock_report = verify_protocol_lock(protocol, proto_p, cfg_p, suite=suite)
    conds = select_conditions(protocol, suite, scenarios=scenarios, strengths=strengths)
    if not conds:
        raise RuntimeError("no conditions selected")
    seed_list = list(seeds) if seeds else [int(s) for s in protocol["seeds"][suite]]
    tasks = build_tasks(
        protocol, suite=suite, out_dir=out_dir_p, config_path=cfg_p,
        protocol_path=proto_p, protocol_sha256=protocol_sha, seeds=seed_list,
        conditions=conds, resume=not force, validate_inputs=validate_inputs,
        code_fingerprint_override=code_fingerprint_override,
    )
    total_requested = len(tasks)
    stopped_early = False
    if limit is not None and int(limit) < len(tasks):
        tasks = tasks[: int(limit)]
        stopped_early = True
    shutil.copyfile(proto_p, out_dir_p / "protocol_used.json")
    shutil.copyfile(cfg_p, out_dir_p / "config_used.toml")
    run_code_fingerprint = tasks[0]["identity"]["code_fingerprint"] if tasks else (protocol.get("code_fingerprint") or code_fingerprint())
    manifest_prequarantine = _quarantine_invalid_content_manifest(
        out_dir_p, suite=suite, protocol_sha256=protocol_sha, code_fingerprint=run_code_fingerprint
    )
    cache_events: list[dict[str, Any]] = []
    if manifest_prequarantine is not None:
        cache_events.append(manifest_prequarantine)
    expected_keys = [
        {
            "scenario": t["scenario"],
            "strength": t["strength"],
            "seed": t["seed"],
            "raw_file": Path(t["out_path"]).name,
            "identity_sha256": t["identity"]["identity_sha256"],
        }
        for t in tasks
    ]
    manifest = {
        "schema_version": 2,
        "suite": suite,
        "started_utc": utc_now_iso(),
        "protocol_path": str(proto_p),
        "protocol_version": protocol.get("version"),
        "protocol_sha256": protocol_sha,
        "config_path": str(cfg_p),
        "config_sha256": sha256_file(cfg_p),
        "code_fingerprint": run_code_fingerprint,
        "lock_verification": lock_report,
        "workers": int(workers),
        "n_expected": len(tasks),
        "stopped_early_requested": stopped_early,
        "expected_tasks": expected_keys,
        "environment": environment_info(),
        "synthetic_only": True,
    }
    stamp_files = utc_now_iso().replace(":", "").replace("-", "")
    manifest_path = out_dir_p / "run_manifest.json"
    manifest_target = manifest_path if not manifest_path.exists() else (out_dir_p / f"run_manifest_resume_{stamp_files}.json")
    _atomic_write_json(manifest_target, manifest)
    status_path = out_dir_p / "run_status.json"
    if status_path.exists():
        try:
            old_status = json.loads(status_path.read_text(encoding="utf-8"))
            if old_status.get("status") == "running":
                shutil.copyfile(status_path, out_dir_p / f"run_status_interrupted_{stamp_files}.json")
        except Exception:
            pass
    progress = {
        "suite": suite,
        "status": "running",
        "n_expected": len(tasks),
        "n_done": 0,
        "n_ok": 0,
        "n_skipped": 0,
        "n_error": 0,
        "n_quarantined": 0,
        "partial": True,
        "stopped_early": stopped_early,
        "started_utc": manifest["started_utc"],
        "updated_utc": utc_now_iso(),
        "errors": [],
        "events": [],
    }
    if manifest_prequarantine is not None:
        progress["events"].append(manifest_prequarantine)
        progress["manifest_prequarantine"] = manifest_prequarantine
    _atomic_write_json(status_path, progress)
    results: list[dict[str, Any]] = []
    if workers <= 1:
        for i, t in enumerate(tasks, 1):
            res = run_single_task(t)
            results.append(res)
            _account_result(res, progress, cache_events)
            progress["n_done"] = len(results)
            progress["updated_utc"] = utc_now_iso()
            _atomic_write_json(status_path, progress)
            logger.info("[%s] %d/%d %s status=%s took=%.1fs", suite, i, len(tasks), res["label"], res["status"], res["took_s"])
    else:
        with ProcessPoolExecutor(max_workers=int(workers)) as ex:
            futs = {ex.submit(run_single_task, t): t for t in tasks}
            for i, fut in enumerate(as_completed(futs), 1):
                res = fut.result()
                results.append(res)
                _account_result(res, progress, cache_events)
                progress["n_done"] = len(results)
                progress["updated_utc"] = utc_now_iso()
                _atomic_write_json(status_path, progress)
                logger.info("[%s] %d/%d %s status=%s took=%.1fs", suite, i, len(tasks), res["label"], res["status"], res["took_s"])
    progress["n_done"] = len(results)
    progress["updated_utc"] = utc_now_iso()
    progress["partial"] = bool(progress["n_done"] < total_requested) or bool(progress["n_error"])
    # Preserve the pre-rewrite manifest when this resume quarantined anything
    # (corrupt run-level manifest or per-file damage) so the damaged scene stays
    # available next to the quarantined raw/sidecar bytes.
    if cache_events:
        preserved = _preserve_content_manifest_before_rewrite(out_dir_p)
        if preserved is not None:
            progress["events"].append(preserved)
            cache_events.append(preserved)
    # Run-level production content manifest: every produced/reused raw file must
    # have a matching sidecar and current bytes; this is written for new runs
    # (including partial/resumed runs) and never for legacy directories.
    content_manifest = write_content_manifest(
        out_dir_p,
        tasks,
        suite=suite,
        protocol_sha256=protocol_sha,
        code_fingerprint=run_code_fingerprint,
        partial=bool(progress["partial"] or stopped_early),
        n_expected_total=total_requested,
    )
    if content_manifest["errors"]:
        progress["content_binding_errors"] = content_manifest["errors"]
        progress["partial"] = True
        content_manifest = write_content_manifest(
            out_dir_p,
            tasks,
            suite=suite,
            protocol_sha256=protocol_sha,
            code_fingerprint=run_code_fingerprint,
            partial=True,
            n_expected_total=total_requested,
        )
    if progress["n_error"] or content_manifest["errors"]:
        progress["status"] = "completed_with_errors"
    elif progress["partial"]:
        progress["status"] = "partial"
    else:
        progress["status"] = "complete"
    progress["finished_utc"] = utc_now_iso()
    _atomic_write_json(status_path, progress)
    if cache_events:
        with (out_dir_p / "cache_events.jsonl").open("a", encoding="utf-8") as fh:
            for ev in cache_events:
                fh.write(json.dumps(_json_safe(ev), ensure_ascii=False) + "\n")
    if progress["n_error"]:
        _atomic_write_json(out_dir_p / "errors.json", [r for r in results if r["status"] == "error"])
    summary = {
        "out_dir": str(out_dir_p),
        "suite": suite,
        "n_expected": total_requested,
        "n_done": progress["n_done"],
        "n_ok": progress["n_ok"],
        "n_skipped": progress["n_skipped"],
        "n_error": progress["n_error"],
        "n_quarantined": progress["n_quarantined"],
        "partial": progress["partial"],
        "status": progress["status"],
        "content_manifest_path": str(out_dir_p / CONTENT_MANIFEST_NAME),
        "n_manifest_files": content_manifest["n_files"],
        "content_binding_ok": bool(content_manifest["binding_complete"]),
        "content_binding_errors": list(content_manifest["errors"]),
    }
    return summary


def _account_result(res: Mapping[str, Any], progress: dict[str, Any], cache_events: list[dict[str, Any]]) -> None:
    status = res.get("status")
    if status == "ok":
        progress["n_ok"] += 1
    elif status == "skipped":
        progress["n_skipped"] += 1
    elif status == "error":
        progress["n_error"] += 1
        progress["errors"].append({k: res.get(k) for k in ("label", "scenario", "seed", "strength", "error")})
    if res.get("quarantine"):
        progress["n_quarantined"] += 1
        ev = {
            "utc": utc_now_iso(),
            "label": res.get("label"),
            "scenario": res.get("scenario"),
            "seed": res.get("seed"),
            "strength": res.get("strength"),
            **res["quarantine"],
        }
        progress["events"].append(ev)
        cache_events.append(ev)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m quantlab.experiments.synthetic_v2", description="Synthetic v2 runner with cache identity validation")
    sub = p.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run")
    run.add_argument("--suite", choices=["pilot", "formal", "reference"], required=True)
    run.add_argument("--protocol", default=DEFAULT_PROTOCOL)
    run.add_argument("--config", default=DEFAULT_CONFIG)
    run.add_argument("--out", default=None)
    run.add_argument("--workers", type=int, default=8)
    run.add_argument("--seeds", default=None)
    run.add_argument("--scenarios", default=None)
    run.add_argument("--strengths", default=None)
    run.add_argument("--force", action="store_true")
    run.add_argument("--limit", type=int, default=None)
    run.add_argument("--validate-inputs", action="store_true")
    run.add_argument("--pilot-code-fingerprint", default=None, help="pilot/draft only: pin the code fingerprint for resuming a run started before later non-evaluation code additions")
    args = p.parse_args(argv)
    seeds = parse_seeds(args.seeds) if args.seeds else None
    scenarios = [s.strip() for s in args.scenarios.split(",") if s.strip()] if args.scenarios else None
    strengths = [float(s) for s in args.strengths.split(",") if s.strip()] if args.strengths else None
    summary = run_suite(
        suite=args.suite,
        protocol_path=args.protocol,
        config_path=args.config,
        out_dir=args.out,
        workers=args.workers,
        seeds=seeds,
        scenarios=scenarios,
        strengths=strengths,
        force=args.force,
        limit=args.limit,
        validate_inputs=args.validate_inputs,
        code_fingerprint_override=args.pilot_code_fingerprint,
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 4 if summary["n_error"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
