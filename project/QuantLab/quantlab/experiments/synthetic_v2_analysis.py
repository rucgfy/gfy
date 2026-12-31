"""Synthetic v2 statistical analysis: power, directional rates and C2 paired contrasts.

All results are synthetic engineering evidence.  This module strictly validates
every raw record and the full seed/condition set against the protocol before
aggregating, and binds the input file hashes into the output identity.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np
import pandas as pd

from ..artifacts import PROJECT_ROOT, code_fingerprint, hash_object, sha256_file, utc_now_iso, write_json
from ..config import load_config
from .phase2_analysis import bootstrap_indices, ci_from_idx, t_ci, wilson
from .synthetic_v2 import (
    expected_identities_for_protocol,
    load_protocol,
    resolve_path,
    select_conditions,
    task_key,
    verify_protocol_lock,
)
from .task_identity import (
    CONTENT_MANIFEST_NAME,
    V2_MODELS,
    V2_STRATEGIES,
    build_analysis_identity,
    inspect_content_binding,
    iter_raw_record_files,
    load_frozen_legacy_anchors,
    validate_aggregate,
    validate_content_manifest_document,
    validate_v2_record,
)

IC_LEVELS: list[tuple[str, str]] = [
    ("ic_B", "equal_score"),
    ("ic_C", "ridge"),
    ("ic_D", "lightgbm"),
    ("ic_C2", "ridge_c2"),
]
IC_PAIRS: list[tuple[str, str, str]] = [
    ("ic_D_minus_C", "lightgbm", "ridge"),
    ("ic_C2_minus_C", "ridge_c2", "ridge"),
    ("ic_D_minus_C2", "lightgbm", "ridge_c2"),
    ("ic_D_minus_B", "lightgbm", "equal_score"),
    ("ic_C_minus_B", "ridge", "equal_score"),
    ("ic_C2_minus_B", "ridge_c2", "equal_score"),
]
RET_PAIRS: list[tuple[str, str, str]] = [
    ("ret_B_minus_A", "B_equal_score", "A_equal_weight"),
    ("ret_C_minus_A", "C_ridge", "A_equal_weight"),
    ("ret_D_minus_A", "D_lightgbm", "A_equal_weight"),
    ("ret_D_minus_C", "D_lightgbm", "C_ridge"),
    ("ret_C2_minus_C", "C2_ridge_interaction", "C_ridge"),
    ("ret_C2_minus_A", "C2_ridge_interaction", "A_equal_weight"),
    ("ret_D_minus_C2", "D_lightgbm", "C2_ridge_interaction"),
    ("ret_D_minus_B", "D_lightgbm", "B_equal_score"),
    ("ret_C_minus_B", "C_ridge", "B_equal_score"),
    ("ret_C2_minus_B", "C2_ridge_interaction", "B_equal_score"),
]
ENDPOINTS: list[str] = [name for name, _ in IC_LEVELS] + [p[0] for p in IC_PAIRS] + [p[0] for p in RET_PAIRS]
C2_ENDPOINTS: list[str] = [
    "ic_C2_minus_C", "ret_C2_minus_C", "ic_D_minus_C2", "ret_D_minus_C2", "ic_D_minus_C", "ret_D_minus_C",
]
RETURN_ENDPOINTS: set[str] = {p[0] for p in RET_PAIRS}
IC_ENDPOINTS: set[str] = {n for n, _ in IC_LEVELS} | {p[0] for p in IC_PAIRS}


def endpoint_series(rec: Mapping[str, Any]) -> dict[str, pd.Series]:
    ic = pd.DataFrame(rec["monthly_ic"]).copy()
    ic["signal_date"] = pd.to_datetime(ic["signal_date"])
    ic["rank_ic"] = pd.to_numeric(ic["rank_ic"], errors="coerce")
    wic = ic.pivot_table(index="signal_date", columns="model_id", values="rank_ic", aggfunc="mean")
    ret = pd.DataFrame(rec["monthly_returns"]).copy()
    ret["signal_date"] = pd.to_datetime(ret["signal_date"])
    ret["return"] = pd.to_numeric(ret["return"], errors="coerce")
    wrt = ret.pivot_table(index="signal_date", columns="strategy_id", values="return", aggfunc="mean")
    out: dict[str, pd.Series] = {}
    for name, model in IC_LEVELS:
        if model not in wic.columns:
            raise KeyError(f"monthly_ic missing model {model}")
        out[name] = wic[model].dropna()
    for name, left, right in IC_PAIRS:
        if left not in wic.columns or right not in wic.columns:
            raise KeyError(f"monthly_ic missing pair {left}/{right}")
        out[name] = (wic[left] - wic[right]).dropna()
    for name, left, right in RET_PAIRS:
        if left not in wrt.columns or right not in wrt.columns:
            raise KeyError(f"monthly_returns missing pair {left}/{right}")
        out[name] = (wrt[left] - wrt[right]).dropna()
    return {k: v.sort_index().astype(float) for k, v in out.items()}


def _condition_tag(scenario: str, strength: float | None) -> str:
    return "null" if strength is None else f"{scenario}_s{float(strength):g}"


def _rel_to_root(path: Path, base: Path | None = None) -> str:
    base = base or PROJECT_ROOT
    try:
        return Path(path).resolve().relative_to(Path(base).resolve()).as_posix()
    except Exception:
        return Path(path).as_posix()


def _build_legacy_anchor_bindings(
    entries: list[dict[str, Any]],
) -> tuple[dict[str, dict[str, Any]], dict[str, Any], list[str]]:
    """Bind legacy raw files to the frozen pre-v2.1 analysis-identity anchors."""

    anchors_doc = load_frozen_legacy_anchors(PROJECT_ROOT)
    anchors: dict[str, dict[str, Any]] = anchors_doc["anchors"]
    bindings: dict[str, dict[str, Any]] = {}
    errors: list[str] = []
    for entry in entries:
        p = Path(str(entry.get("path")))
        if not p.exists():
            errors.append(f"{p}: raw file missing")
            continue
        rel = _rel_to_root(p)
        anchor = anchors.get(rel)
        if anchor is None:
            errors.append(f"{rel}: legacy_absent input has no frozen external anchor")
            continue
        current_sha = sha256_file(p)
        current_bytes = p.stat().st_size
        if current_sha != anchor.get("sha256") or current_bytes != anchor.get("bytes"):
            errors.append(
                f"{rel}: legacy_anchor_mismatch current={current_sha[:16]}/{current_bytes} "
                f"anchor={str(anchor.get('sha256'))[:16]}/{anchor.get('bytes')}"
            )
            continue
        bindings[str(p)] = {
            "source": "legacy_anchor",
            "sha256": anchor.get("sha256"),
            "bytes": anchor.get("bytes"),
            "legacy_absent": True,
            "anchor_path": anchor.get("anchor_path"),
            "anchor_file_sha256": anchor.get("anchor_file_sha256"),
            "anchor_analysis_identity_sha256": anchor.get("anchor_analysis_identity_sha256"),
        }
    summary = {
        "mode": "legacy_anchor",
        "legacy_absent": True,
        "production_bound": False,
        "n_files": len(entries),
        "n_anchor_verified": len(bindings),
        "anchor_files": anchors_doc.get("anchor_files", []),
        "note": (
            "No production-time content_digest/sidecar/content_manifest exists for this pre-v2.1 run. "
            "Legacy_absent is recorded explicitly; current bytes are checked against the frozen input "
            "SHA-256 lists in the pre-existing v2_formal/v2_pilot analysis-identity files. No manifest "
            "or sidecar was fabricated for old raw files."
        ),
    }
    return bindings, summary, errors


def _build_production_manifest_bindings(
    out_dir: Path,
    entries: list[dict[str, Any]],
    *,
    expected_suite: str | None = None,
    protocol_sha256: str | None = None,
    code_fingerprint: str | None = None,
) -> tuple[dict[str, dict[str, Any]], dict[str, Any], list[str]]:
    """Bind new-format raw files to content_manifest.json + sidecars.

    v2.1.1: this uses the same strict manifest document and per-file
    content-binding validator as inspect_cache_file/validate_aggregate.  A JSON
    null/non-object/corrupt manifest, a missing manifest digest/entry digest, a
    changed sidecar byte hash or a suite/protocol/code-fingerprint mismatch is
    an error; it is never treated as a pending record.
    """

    manifest_path = out_dir / CONTENT_MANIFEST_NAME
    errors: list[str] = []
    bindings: dict[str, dict[str, Any]] = {}
    manifest: dict[str, Any] | None = None
    files: list[Any] = []
    try:
        loaded = json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception as exc:
        errors.append(f"content_manifest_unreadable:{type(exc).__name__}: {exc}")
    else:
        doc = validate_content_manifest_document(
            loaded,
            expected_suite=expected_suite,
            expected_protocol_sha256=protocol_sha256,
            expected_code_fingerprint=code_fingerprint,
        )
        errors.extend(doc["structural"])
        errors.extend(doc["mismatch"])
        files = list(doc.get("files") or [])
        if isinstance(loaded, dict):
            manifest = loaded
            if manifest.get("binding_complete") is False or manifest.get("errors"):
                errors.append(f"content_manifest_incomplete:{manifest.get('errors', [])[:4]}")
    if manifest is not None:
        manifest_by_file = {
            str(item.get("raw_file")): item for item in files if isinstance(item, Mapping)
        }
        raw_paths = [Path(str(e.get("path"))) for e in entries]
        raw_names = {p.name for p in raw_paths}
        missing_from_manifest = sorted(raw_names - set(manifest_by_file))
        extra_in_manifest = sorted(set(manifest_by_file) - raw_names)
        if missing_from_manifest:
            errors.append(f"content_manifest_missing_raw_files:{missing_from_manifest[:8]}")
        if extra_in_manifest:
            errors.append(f"content_manifest_extra_files_absent_on_disk:{extra_in_manifest[:8]}")
        manifest_sha = sha256_file(manifest_path) if manifest_path.exists() else None
        for entry, p in zip(entries, raw_paths):
            item = manifest_by_file.get(p.name)
            if item is None or not p.exists():
                continue
            rec = entry.get("record")
            meta = rec.get("meta") if isinstance(rec, dict) else None
            ident = meta.get("identity") if isinstance(meta, Mapping) else None
            if not isinstance(ident, Mapping):
                errors.append(f"{p.name}: production_binding_record_identity_missing")
                continue
            binding = inspect_content_binding(
                p, ident, rec, require_manifest=True, expected_suite=expected_suite,
            )
            if not binding["ok"]:
                errors.append(
                    f"{p.name}: production_binding_invalid:{binding.get('status')}:{binding.get('errors', [])[:4]}"
                )
                continue
            sidecar_info = binding.get("sidecar") if isinstance(binding.get("sidecar"), Mapping) else {}
            bindings[str(p)] = {
                "source": "production_manifest",
                "sha256": item.get("sha256"),
                "bytes": item.get("bytes"),
                "content_digest": item.get("content_digest"),
                "written_utc": item.get("written_utc"),
                "sidecar_path": _rel_to_root(Path(str(p) + ".sha256.json")),
                "sidecar_file_sha256": sidecar_info.get("file_sha256"),
                "manifest_path": _rel_to_root(manifest_path),
                "manifest_file_sha256": manifest_sha,
                "manifest_files_sha256": manifest.get("files_manifest_sha256"),
            }
    summary = {
        "mode": "production_manifest",
        "legacy_absent": False,
        "production_bound": bool(bindings) and not errors,
        "n_files": len(entries),
        "n_manifest_files": len(files),
        "manifest_path": _rel_to_root(manifest_path),
        "manifest_file_sha256": sha256_file(manifest_path) if manifest_path.exists() else None,
        "manifest_files_sha256": manifest.get("files_manifest_sha256") if manifest is not None else None,
        "sidecar_pattern": "<raw>.json.sha256.json",
        "note": (
            "Input SHA-256/bytes/content_digest are bound from the production-time run content_manifest.json "
            "and per-file sidecars; the manifest digest, required entry fields, actual sidecar byte hashes, "
            "suite/protocol/code identity and current raw bytes are all re-verified."
        ),
    }
    return bindings, summary, errors


def load_validated_run(
    out_dir: str | Path,
    protocol_path: str | Path,
    config_path: str | Path,
    *,
    suite: str,
    allow_partial: bool = False,
    enforce_lock: bool = True,
) -> dict[str, Any]:
    """Load and strictly validate all raw records of a run directory."""

    protocol, protocol_sha, proto_p = load_protocol(protocol_path)
    cfg_p = resolve_path(config_path)
    lock_report = None
    if enforce_lock:
        lock_report = verify_protocol_lock(protocol, proto_p, cfg_p, suite=suite)
    cfg = load_config(str(cfg_p))
    cp_override = protocol.get("code_fingerprint")
    if not cp_override:
        # For draft/pilot protocols derive the identity code fingerprint from
        # the raw records themselves (all must agree); fall back to manifest.
        raw_fps: set[str] = set()
        raw_probe = Path(out_dir) / "raw"
        if raw_probe.exists():
            for p in iter_raw_record_files(raw_probe):
                try:
                    rec0 = json.loads(p.read_text(encoding="utf-8"))
                    fp0 = rec0.get("meta", {}).get("identity", {}).get("code_fingerprint")
                    if fp0:
                        raw_fps.add(str(fp0))
                except Exception:
                    continue
        if len(raw_fps) == 1:
            cp_override = next(iter(raw_fps))
        elif not raw_fps:
            manifest_path = Path(out_dir) / "run_manifest.json"
            if manifest_path.exists():
                try:
                    cp_override = json.loads(manifest_path.read_text(encoding="utf-8")).get("code_fingerprint")
                except Exception:
                    cp_override = None
        else:
            cp_override = None
    if not cp_override:
        cp_override = code_fingerprint()
    expected = expected_identities_for_protocol(
        protocol, cfg, suite=suite, protocol_sha256=protocol_sha,
        code_fingerprint_override=cp_override,
    )
    raw_dir = Path(out_dir) / "raw"
    entries: list[dict[str, Any]] = []
    paths: list[Path] = []
    if raw_dir.exists():
        for p in iter_raw_record_files(raw_dir):
            paths.append(p)
            try:
                rec = json.loads(p.read_text(encoding="utf-8"))
            except Exception as exc:
                entries.append({"path": str(p), "record": None, "parse_error": f"{type(exc).__name__}: {exc}"})
                continue
            meta = rec.get("meta") if isinstance(rec, dict) else None
            key = None
            if isinstance(meta, dict):
                try:
                    rs = meta.get("strength")
                    key = (str(meta.get("scenario")), None if rs is None else float(rs), int(meta.get("seed")))
                except Exception:
                    key = None
            validation = None
            if key is not None and key in expected:
                validation = validate_v2_record(rec, expected[key])
            entries.append({"path": str(p), "record": rec, "validation": validation})

    # Validate records first (validate_aggregate recomputes validation itself and
    # also verifies on-disk sidecar/manifest bindings for each existing path).
    agg = validate_aggregate(entries, expected, allow_partial=allow_partial, expected_suite=suite)
    if not agg["ok"]:
        raise ValueError(f"aggregate validation failed: {agg['errors'][:10]}")

    out_path = Path(out_dir)
    manifest_path = out_path / CONTENT_MANIFEST_NAME
    any_bound_record = False
    any_sidecar = False
    for entry in entries:
        rec = entry.get("record")
        meta = rec.get("meta") if isinstance(rec, dict) else None
        if isinstance(meta, dict) and isinstance(meta.get("content_digest"), str):
            any_bound_record = True
        p = Path(str(entry.get("path")))
        if (p.parent / (p.name + ".sha256.json")).exists():
            any_sidecar = True
    if manifest_path.exists():
        input_bindings, content_binding, binding_errors = _build_production_manifest_bindings(
            out_path,
            entries,
            expected_suite=suite,
            protocol_sha256=protocol_sha,
            code_fingerprint=cp_override,
        )
    else:
        if any_bound_record or any_sidecar:
            raise ValueError(
                "content binding validation failed: bound record/sidecar exists but run-level content_manifest.json is missing "
                "(new runs must have content_manifest.json; resume the suite to rebuild it)"
            )
        input_bindings, content_binding, binding_errors = _build_legacy_anchor_bindings(entries)
    if binding_errors:
        raise ValueError(f"content binding validation failed: {binding_errors[:10]}")
    if content_binding.get("mode") == "legacy_anchor" and content_binding.get("n_anchor_verified") != len(entries):
        raise ValueError("content binding validation failed: legacy anchor coverage incomplete")

    records: list[dict[str, Any]] = []
    for entry in entries:
        rec = entry.get("record")
        if isinstance(rec, dict) and isinstance(entry.get("validation"), dict) and entry["validation"].get("ok"):
            records.append(rec)
    records.sort(key=lambda r: (str(r["meta"]["scenario"]), -1.0 if r["meta"].get("strength") is None else float(r["meta"]["strength"]), int(r["meta"]["seed"])))
    return {
        "protocol": protocol,
        "protocol_sha256": protocol_sha,
        "protocol_path": str(proto_p),
        "config_path": str(cfg_p),
        "config": cfg,
        "suite": suite,
        "records": records,
        "aggregate": agg,
        "expected": expected,
        "input_paths": [str(p) for p in paths],
        "input_bindings": input_bindings,
        "content_binding": content_binding,
        "lock_report": lock_report,
        "code_fingerprint": cp_override,
    }


def _condition_summary_rows(seed_rows: pd.DataFrame) -> pd.DataFrame:
    out = []
    for (scenario, strength, endpoint, block), g in seed_rows.groupby(["scenario", "strength", "endpoint", "block_len"], dropna=False, sort=True):
        n = int(len(g))
        n_pos = int(g["positive_reject"].sum())
        n_neg = int(g["negative_reject"].sum())
        n_two = int(g["reject_zero"].sum())
        n_cov = int(g["covered_zero"].sum())
        pl, ph = wilson(n_pos, n)
        nl, nh = wilson(n_neg, n)
        tl, th = wilson(n_two, n)
        cl, ch = wilson(n_cov, n)
        p_pos = n_pos / n if n else float("nan")
        p_neg = n_neg / n if n else float("nan")
        p_two = n_two / n if n else float("nan")
        p_cov = n_cov / n if n else float("nan")
        out.append({
            "scenario": scenario,
            "strength": strength,
            "condition": _condition_tag(str(scenario), None if pd.isna(strength) else float(strength)),
            "endpoint": endpoint,
            "block_len": int(block),
            "n_seeds": n,
            "is_return_endpoint": endpoint in RETURN_ENDPOINTS,
            "positive_reject_count": n_pos,
            "positive_reject_rate": p_pos,
            "positive_reject_wilson_low": pl,
            "positive_reject_wilson_high": ph,
            "positive_reject_mcse": math.sqrt(p_pos * (1 - p_pos) / n) if n else float("nan"),
            "negative_reject_count": n_neg,
            "negative_reject_rate": p_neg,
            "negative_reject_wilson_low": nl,
            "negative_reject_wilson_high": nh,
            "negative_reject_mcse": math.sqrt(p_neg * (1 - p_neg) / n) if n else float("nan"),
            "zero_value_reject_count": n_two,
            "zero_value_reject_rate": p_two,
            "zero_value_reject_wilson_low": tl,
            "zero_value_reject_wilson_high": th,
            "zero_value_reject_mcse": math.sqrt(p_two * (1 - p_two) / n) if n else float("nan"),
            "contains_zero_count": n_cov,
            "contains_zero_rate": p_cov,
            "contains_zero_wilson_low": cl,
            "contains_zero_wilson_high": ch,
            "contains_zero_mcse": math.sqrt(p_cov * (1 - p_cov) / n) if n else float("nan"),
            "mean_seed_estimate": float(g["mean"].mean()),
            "sd_seed_estimate": float(g["mean"].std(ddof=1)) if n > 1 else float("nan"),
            "median_seed_estimate": float(g["mean"].median()),
            "mean_ci_width": float((g["ci_high"] - g["ci_low"]).mean()),
            "min_ci_low": float(g["ci_low"].min()),
            "max_ci_high": float(g["ci_high"].max()),
        })
    return pd.DataFrame(out)


def _seed_ci_and_endpoints(load: Mapping[str, Any], protocol: Mapping[str, Any], *, n_boot: int, block_lengths: Sequence[int], seed_offset: int) -> tuple[pd.DataFrame, pd.DataFrame]:
    seed_rows: list[dict[str, Any]] = []
    endpoint_rows: list[dict[str, Any]] = []
    bootstrap_cache: dict[tuple[int, int], np.ndarray] = {}
    for rec in load["records"]:
        meta = rec["meta"]
        scenario = str(meta["scenario"])
        strength = None if meta.get("strength") is None else float(meta["strength"])
        seed = int(meta["seed"])
        series = endpoint_series(rec)
        missing = [e for e in ENDPOINTS if e not in series]
        if missing:
            raise KeyError(f"record {scenario}/{strength}/{seed} missing endpoints {missing}")
        arrays = [series[e].to_numpy(dtype=float) for e in ENDPOINTS]
        lengths = {len(a) for a in arrays}
        if lengths != {58}:
            raise ValueError(f"record {scenario}/{strength}/{seed} endpoint lengths {lengths} != 58")
        X = np.column_stack(arrays)
        dates = series[ENDPOINTS[0]].index
        for j, e in enumerate(ENDPOINTS):
            endpoint_rows.append({
                "scenario": scenario,
                "strength": strength,
                "condition": _condition_tag(scenario, strength),
                "seed": seed,
                "endpoint": e,
                "n": int(len(arrays[j])),
                "mean": float(np.mean(arrays[j])),
                "sd": float(np.std(arrays[j], ddof=1)),
                "min": float(np.min(arrays[j])),
                "max": float(np.max(arrays[j])),
            })
        n = X.shape[0]
        for block in block_lengths:
            rng = np.random.default_rng(int(seed_offset) + seed)
            idx = bootstrap_indices(n, int(block), int(n_boot), rng)
            flat = (np.arange(int(n_boot))[:, None] * n + idx).ravel()
            counts = np.bincount(flat, minlength=int(n_boot) * n).reshape(int(n_boot), n).astype(np.float64)
            boot_means = (counts @ X) / float(n)
            for j, e in enumerate(ENDPOINTS):
                means = boot_means[:, j]
                lo, hi = np.quantile(means, [0.025, 0.975])
                seed_rows.append({
                    "scenario": scenario,
                    "strength": strength,
                    "condition": _condition_tag(scenario, strength),
                    "seed": seed,
                    "endpoint": e,
                    "block_len": int(block),
                    "n": int(n),
                    "mean": float(np.mean(arrays[j])),
                    "ci_low": float(lo),
                    "ci_high": float(hi),
                    "covered_zero": bool(lo <= 0.0 <= hi),
                    "reject_zero": bool(lo > 0.0 or hi < 0.0),
                    "positive_reject": bool(lo > 0.0),
                    "negative_reject": bool(hi < 0.0),
                })
    return pd.DataFrame(seed_rows), pd.DataFrame(endpoint_rows)

def _seed_level_tests(seed_endpoints: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for (scenario, strength, endpoint), g in seed_endpoints.groupby(["scenario", "strength", "endpoint"], dropna=False, sort=True):
        stats = t_ci(g["mean"].to_numpy(dtype=float))
        rows.append({
            "scenario": scenario,
            "strength": strength,
            "condition": _condition_tag(str(scenario), None if pd.isna(strength) else float(strength)),
            "endpoint": endpoint,
            "n_seeds": stats["n"],
            "seed_mean": stats["mean"],
            "seed_sd": stats["sd"],
            "seed_se": (stats["sd"] / math.sqrt(stats["n"])) if stats["sd"] is not None and stats["n"] > 0 else None,
            "t_ci_low": stats["ci_low"],
            "t_ci_high": stats["ci_high"],
            "p_two_sided": stats["p_two_sided"],
        })
    return pd.DataFrame(rows)


def _condition_ic_means(seed_endpoints: pd.DataFrame) -> pd.DataFrame:
    ic_names = [n for n, _ in IC_LEVELS] + [p[0] for p in IC_PAIRS]
    sub = seed_endpoints.loc[seed_endpoints["endpoint"].isin(ic_names)]
    piv = sub.pivot_table(index=["condition", "scenario", "strength"], columns="endpoint", values="mean", aggfunc="mean").reset_index()
    counts = sub.groupby(["condition", "scenario", "strength"])["seed"].nunique().reset_index(name="n_seeds")
    out = piv.merge(counts, on=["condition", "scenario", "strength"], how="left")
    return out.sort_values(["scenario", "strength"], na_position="first").reset_index(drop=True)


def _strategy_metrics(records: Sequence[Mapping[str, Any]]) -> pd.DataFrame:
    rows = []
    for rec in records:
        meta = rec["meta"]
        scenario = str(meta["scenario"])
        strength = None if meta.get("strength") is None else float(meta["strength"])
        seed = int(meta["seed"])
        mr = pd.DataFrame(rec["monthly_returns"])
        by_strat = {sid: g for sid, g in mr.groupby("strategy_id")}
        for sm in rec["summary"]:
            sid = str(sm["strategy_id"])
            g = by_strat.get(sid)
            rows.append({
                "condition": _condition_tag(scenario, strength),
                "scenario": scenario,
                "strength": strength,
                "seed": seed,
                "strategy_id": sid,
                "annualized_return": sm.get("annualized_return"),
                "annualized_volatility": sm.get("annualized_volatility"),
                "sharpe_ratio": sm.get("sharpe_ratio"),
                "max_drawdown": sm.get("max_drawdown"),
                "mean_turnover_one_way": sm.get("mean_turnover_one_way"),
                "total_fees": sm.get("total_fees"),
                "avg_cash_weight": sm.get("avg_cash_weight"),
                "monthly_turnover_mean": float(g["turnover"].mean()) if g is not None and len(g) else None,
                "monthly_fees_mean": float(g["fees"].mean()) if g is not None and len(g) else None,
                "monthly_return_mean": float(g["return"].mean()) if g is not None and len(g) else None,
                "monthly_gross_return_mean": float(g["gross_return"].mean()) if g is not None and len(g) else None,
                "monthly_fee_drag_mean": float(g["fee_drag"].mean()) if g is not None and len(g) else None,
            })
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    agg = df.groupby(["condition", "scenario", "strength", "strategy_id"], dropna=False, sort=True).agg(
        n_seeds=("seed", "nunique"),
        annualized_return_mean=("annualized_return", "mean"),
        annualized_volatility_mean=("annualized_volatility", "mean"),
        sharpe_ratio_mean=("sharpe_ratio", "mean"),
        max_drawdown_mean=("max_drawdown", "mean"),
        mean_turnover_one_way_mean=("mean_turnover_one_way", "mean"),
        total_fees_mean=("total_fees", "mean"),
        avg_cash_weight_mean=("avg_cash_weight", "mean"),
        monthly_turnover_mean=("monthly_turnover_mean", "mean"),
        monthly_fees_mean=("monthly_fees_mean", "mean"),
        monthly_return_mean=("monthly_return_mean", "mean"),
        monthly_gross_return_mean=("monthly_gross_return_mean", "mean"),
        monthly_fee_drag_mean=("monthly_fee_drag_mean", "mean"),
    ).reset_index()
    return agg


def _pair_turnover_fees(records: Sequence[Mapping[str, Any]]) -> pd.DataFrame:
    rows = []
    for rec in records:
        meta = rec["meta"]
        scenario = str(meta["scenario"])
        strength = None if meta.get("strength") is None else float(meta["strength"])
        seed = int(meta["seed"])
        mr = pd.DataFrame(rec["monthly_returns"])
        stats = {}
        for sid, g in mr.groupby("strategy_id"):
            stats[sid] = {
                "turnover": float(g["turnover"].mean()),
                "fees": float(g["fees"].mean()),
                "total_fees": float(g["fees"].sum()),
                "return": float(g["return"].mean()),
                "gross_return": float(g["gross_return"].mean()),
            }
        for name, left, right in [("C2_minus_C", "C2_ridge_interaction", "C_ridge"), ("D_minus_C2", "D_lightgbm", "C2_ridge_interaction"), ("D_minus_C", "D_lightgbm", "C_ridge")]:
            if left in stats and right in stats:
                row = {"condition": _condition_tag(scenario, strength), "scenario": scenario, "strength": strength, "seed": seed, "pair": name}
                for key in ("turnover", "fees", "total_fees", "return", "gross_return"):
                    row[f"diff_{key}"] = stats[left][key] - stats[right][key]
                rows.append(row)
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    value_cols = [c for c in df.columns if c.startswith("diff_")]
    out = []
    for (cond, scenario, strength, pair), g in df.groupby(["condition", "scenario", "strength", "pair"], dropna=False, sort=True):
        row = {"condition": cond, "scenario": scenario, "strength": strength, "pair": pair, "n_seeds": int(g["seed"].nunique())}
        for c in value_cols:
            stats = t_ci(g[c].to_numpy(dtype=float))
            row[f"{c}_mean"] = stats["mean"]
            row[f"{c}_t_ci_low"] = stats["ci_low"]
            row[f"{c}_t_ci_high"] = stats["ci_high"]
        out.append(row)
    return pd.DataFrame(out)


def reference_sensitivity(
    eval_seed_ci: pd.DataFrame,
    ref_load: Mapping[str, Any],
    *,
    block_lengths: Sequence[int],
) -> tuple[pd.DataFrame, pd.DataFrame]:
    ref_rows = []
    for rec in ref_load["records"]:
        meta = rec["meta"]
        series = endpoint_series(rec)
        for e in ENDPOINTS:
            arr = series[e].to_numpy(dtype=float)
            ref_rows.append({"seed": int(meta["seed"]), "endpoint": e, "mean": float(np.mean(arr)), "sd": float(np.std(arr, ddof=1)), "n": int(len(arr))})
    ref_ep = pd.DataFrame(ref_rows)
    ref_stats: dict[str, dict[str, Any]] = {}
    ref_summary_rows = []
    for e, g in ref_ep.groupby("endpoint", sort=True):
        stats = t_ci(g["mean"].to_numpy(dtype=float))
        n = int(stats["n"])
        ref_stats[e] = {**stats, "n": n}
        ref_summary_rows.append({"endpoint": e, "n_ref": n, **{k: stats[k] for k in ("mean", "sd", "ci_low", "ci_high", "p_two_sided")}, "mc_se": (stats["sd"] / math.sqrt(n)) if stats["sd"] is not None else None})
    out = []
    null_ci = eval_seed_ci.loc[eval_seed_ci["scenario"] == "null"].copy()
    for (endpoint, block), g in null_ci.groupby(["endpoint", "block_len"], sort=True):
        if endpoint not in ref_stats:
            continue
        rs = ref_stats[endpoint]
        ref_mean = float(rs["mean"])
        ref_lo = float(rs["ci_low"])
        ref_hi = float(rs["ci_high"])
        lo = g["ci_low"].to_numpy(dtype=float)
        hi = g["ci_high"].to_numpy(dtype=float)
        n_eval = int(len(g))
        n_contain_point = int(np.sum((lo <= ref_mean) & (hi >= ref_mean)))
        n_contain_ref_ci = int(np.sum((lo <= ref_lo) & (hi >= ref_hi)))
        n_intersect = int(np.sum(~((hi < ref_lo) | (lo > ref_hi))))
        mean_width = float(np.mean(hi - lo))
        ref_half = (ref_hi - ref_lo) / 2.0
        ratio = (ref_half * 2.0 / mean_width) if mean_width > 0 else float("inf")
        adequate = bool(ratio <= 0.25)
        out.append({
            "condition": "null",
            "scenario": "null",
            "endpoint": endpoint,
            "block_len": int(block),
            "n_eval": n_eval,
            "n_ref": int(rs["n"]),
            "reference_mean": ref_mean,
            "reference_sd": rs["sd"],
            "reference_mc_se": (rs["sd"] / math.sqrt(rs["n"])) if rs["sd"] is not None else None,
            "reference_t_ci_low": ref_lo,
            "reference_t_ci_high": ref_hi,
            "reference_ci_width": float(ref_hi - ref_lo),
            "eval_mean_ci_width": mean_width,
            "ref_half_to_eval_half_ratio": ratio,
            "reference_precision_adequate": adequate,
            "contains_reference_point_count": n_contain_point,
            "contains_reference_point_share": n_contain_point / n_eval if n_eval else float("nan"),
            "contains_reference_point_wilson_low": wilson(n_contain_point, n_eval)[0],
            "contains_reference_point_wilson_high": wilson(n_contain_point, n_eval)[1],
            "contains_reference_ci_count": n_contain_ref_ci,
            "contains_reference_ci_share": n_contain_ref_ci / n_eval if n_eval else float("nan"),
            "contains_reference_ci_wilson_low": wilson(n_contain_ref_ci, n_eval)[0],
            "contains_reference_ci_wilson_high": wilson(n_contain_ref_ci, n_eval)[1],
            "intersects_reference_ci_count": n_intersect,
            "intersects_reference_ci_share": n_intersect / n_eval if n_eval else float("nan"),
            "intersects_reference_ci_wilson_low": wilson(n_intersect, n_eval)[0],
            "intersects_reference_ci_wilson_high": wilson(n_intersect, n_eval)[1],
            "coverage_status": "precision_adequate_sensitivity_only" if adequate else "coverage_not_confirmed_low_reference_precision",
            "note": "Sensitivity shares are NOT exact coverage; see taskbook P0.2.",
        })
    return pd.DataFrame(out), pd.DataFrame(ref_summary_rows)

def analyze_run(
    out_dir: str | Path,
    *,
    protocol_path: str | Path = "configs/synthetic_v2.json",
    config_path: str | Path = "configs/demo.toml",
    suite: str = "formal",
    reports_dir: str | Path | None = None,
    reference_dir: str | Path | None = None,
    allow_partial: bool = False,
    enforce_lock: bool = True,
    prefix: str | None = None,
    n_boot: int | None = None,
    block_lengths: Sequence[int] | None = None,
    bootstrap_seed_offset: int | None = None,
) -> dict[str, Any]:
    load = load_validated_run(out_dir, protocol_path, config_path, suite=suite, allow_partial=allow_partial, enforce_lock=enforce_lock)
    protocol = load["protocol"]
    acfg = protocol.get("analysis", {})
    blocks = [int(x) for x in (block_lengths or acfg.get("block_lengths", [1, 3, 6, 12]))]
    primary_block = int(acfg.get("primary_block_length", 6))
    nb = int(n_boot if n_boot is not None else acfg.get("n_boot", 10000))
    offset = int(bootstrap_seed_offset if bootstrap_seed_offset is not None else acfg.get("bootstrap_seed_offset", 20263000))
    prefix = prefix or f"v2_{suite}"
    reports = resolve_path(reports_dir) if reports_dir is not None else (PROJECT_ROOT / "reports" / "synthetic_v2" / "tables")
    reports.mkdir(parents=True, exist_ok=True)
    seed_ci, seed_endpoints = _seed_ci_and_endpoints(load, protocol, n_boot=nb, block_lengths=blocks, seed_offset=offset)
    summary_all = _condition_summary_rows(seed_ci)
    seed_tests = _seed_level_tests(seed_endpoints)
    ic_means = _condition_ic_means(seed_endpoints)
    strategy_metrics = _strategy_metrics(load["records"])
    pair_tf = _pair_turnover_fees(load["records"])
    primary = summary_all.loc[summary_all["block_len"] == primary_block].copy()
    prim_cfg = acfg.get("primary_endpoints", {})
    c2_eps = set(acfg.get("c2_endpoints", C2_ENDPOINTS))
    primary["is_primary"] = [
        bool(e in prim_cfg.get(str(sc), [])) for sc, e in zip(primary["scenario"], primary["endpoint"])
    ]
    primary["is_c2_contrast"] = primary["endpoint"].isin(c2_eps)
    power = primary.loc[primary["scenario"].isin(["linear", "nonlinear"])].copy()
    c2 = summary_all.loc[summary_all["endpoint"].isin(c2_eps)].copy()
    outputs = {
        "seed_ci": reports / f"{prefix}_seed_ci.csv",
        "seed_endpoints": reports / f"{prefix}_seed_endpoints.csv",
        "condition_endpoint_summary": reports / f"{prefix}_condition_endpoint_summary.csv",
        "power_summary": reports / f"{prefix}_power_summary.csv",
        "c2_contrasts": reports / f"{prefix}_c2_contrasts.csv",
        "seed_level_tests": reports / f"{prefix}_seed_level_tests.csv",
        "condition_ic_means": reports / f"{prefix}_condition_ic_means.csv",
        "strategy_metrics": reports / f"{prefix}_strategy_metrics.csv",
        "pair_turnover_fees": reports / f"{prefix}_pair_turnover_fees.csv",
    }
    seed_ci.to_csv(outputs["seed_ci"], index=False)
    seed_endpoints.to_csv(outputs["seed_endpoints"], index=False)
    summary_all.to_csv(outputs["condition_endpoint_summary"], index=False)
    power.to_csv(outputs["power_summary"], index=False)
    c2.sort_values(["scenario", "strength", "endpoint", "block_len"]).to_csv(outputs["c2_contrasts"], index=False)
    seed_tests.to_csv(outputs["seed_level_tests"], index=False)
    ic_means.to_csv(outputs["condition_ic_means"], index=False)
    strategy_metrics.to_csv(outputs["strategy_metrics"], index=False)
    pair_tf.to_csv(outputs["pair_turnover_fees"], index=False)
    ref_summary = None
    ref_sens = None
    ref_load = None
    ref_paths: list[str] = []
    if reference_dir is not None:
        ref_load = load_validated_run(reference_dir, protocol_path, config_path, suite="reference", allow_partial=False, enforce_lock=enforce_lock)
        ref_sens, ref_summary = reference_sensitivity(seed_ci, ref_load, block_lengths=blocks)
        outputs["reference_sensitivity"] = reports / f"{prefix}_reference_sensitivity.csv"
        outputs["reference_summary"] = reports / f"{prefix}_reference_summary.csv"
        ref_sens.to_csv(outputs["reference_sensitivity"], index=False)
        ref_summary.to_csv(outputs["reference_summary"], index=False)
        ref_paths = list(ref_load["input_paths"])
    input_paths = list(load["input_paths"]) + ref_paths
    all_bindings: dict[str, dict[str, Any]] = dict(load.get("input_bindings") or {})
    if ref_load is not None:
        all_bindings.update(ref_load.get("input_bindings") or {})
    eval_cb = load.get("content_binding") or {}
    ref_cb = (ref_load.get("content_binding") if ref_load is not None else None) or {}
    eval_mode = eval_cb.get("mode")
    ref_mode = ref_cb.get("mode")
    combined_mode = eval_mode if (not ref_mode or ref_mode == eval_mode) else "mixed"
    content_binding_summary = {
        "mode": combined_mode,
        "legacy_absent": bool(eval_cb.get("legacy_absent")) or bool(ref_cb.get("legacy_absent")),
        "production_bound": bool(eval_cb.get("production_bound")) and (ref_load is None or bool(ref_cb.get("production_bound"))),
        "evaluation": load.get("content_binding"),
        "reference": ref_load.get("content_binding") if ref_load is not None else None,
    }
    seed_sets = {
        "evaluation": {
            "suite": suite,
            "n_seeds_expected": len(load["expected"]),
            "n_records": len(load["records"]),
        },
        "reference": ({"n_records": len(ref_load["records"]), "suite": "reference"} if ref_load is not None else None),
    }
    analysis_identity = build_analysis_identity(
        protocol,
        input_paths,
        protocol_sha256=load["protocol_sha256"],
        block_lengths=blocks,
        primary_block_length=primary_block,
        n_boot=nb,
        bootstrap_seed_offset=offset,
        endpoints=ENDPOINTS,
        primary_endpoints=prim_cfg,
        seed_sets=seed_sets,
        method="Seed-level paired endpoint series; circular block bootstrap per seed (same RNG offset+seed across endpoints, common random numbers); directional and two-sided rejection shares with Wilson 95% and MC SE; across-seed t CI of seed-mean effects; null reference-mean sensitivity with independent seeds.",
        input_base=PROJECT_ROOT,
        code_fingerprint=load.get("code_fingerprint") or protocol.get("code_fingerprint") or code_fingerprint(),
        input_bindings=all_bindings,
        content_binding_summary=content_binding_summary,
    )
    analysis_identity["aggregate_validation"] = load["aggregate"]
    analysis_identity["partial"] = bool(load["aggregate"].get("partial"))
    analysis_identity["generated_utc"] = utc_now_iso()
    (reports / f"{prefix}_analysis_identity.json").write_text(json.dumps(analysis_identity, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    summary = {
        "generated_utc": utc_now_iso(),
        "suite": suite,
        "out_dir": str(out_dir),
        "n_records": len(load["records"]),
        "n_expected": len(load["expected"]),
        "partial": bool(load["aggregate"].get("partial")),
        "aggregate_validation": {
            "ok": load["aggregate"]["ok"],
            "partial": load["aggregate"]["partial"],
            "n_expected": load["aggregate"]["n_expected"],
            "n_valid": load["aggregate"]["n_valid"],
            "missing": load["aggregate"]["missing"],
        },
        "n_boot": nb,
        "block_lengths": blocks,
        "primary_block_length": primary_block,
        "bootstrap_seed_offset": offset,
        "endpoints": ENDPOINTS,
        "analysis_identity_sha256": analysis_identity["analysis_identity_sha256"],
        "content_binding": content_binding_summary,
        "analysis_identity": {
            "protocol_version": analysis_identity["protocol_version"],
            "protocol_sha256": analysis_identity["protocol_sha256"],
            "code_fingerprint": analysis_identity["code_fingerprint"],
            "inputs_manifest_sha256": analysis_identity["inputs"]["manifest_sha256"],
            "n_input_files": analysis_identity["inputs"]["n_files"],
            "analysis_schema_version": analysis_identity["analysis_schema_version"],
            "content_binding_mode": analysis_identity["content_binding"].get("mode") if isinstance(analysis_identity["content_binding"], Mapping) else None,
        },
        "outputs": {k: str(v) for k, v in outputs.items()},
        "notes": [
            "Synthetic data only; not real A-share evidence.",
            "zero_value_reject_rate = share of seeds whose 95% block-bootstrap CI excludes zero; contains_zero_rate is its complement.",
            "positive_reject_rate requires CI low > 0; negative_reject_rate requires CI high < 0.",
            "For return endpoints the null expectation need not be zero due to fees/turnover/cash/lot differences; zero-value rejection is not automatically FPR.",
            "Reference-mean containment/intersection shares are sensitivity ranges, not exact coverage.",
        ],
    }
    if ref_sens is not None:
        prim_ref = ref_sens.loc[(ref_sens["block_len"] == primary_block)]
        summary["reference_sensitivity_primary_block"] = {
            row.endpoint: {
                "reference_mean": row.reference_mean,
                "reference_mc_se": row.reference_mc_se,
                "reference_t_ci": [row.reference_t_ci_low, row.reference_t_ci_high],
                "contains_reference_ci_share": row.contains_reference_ci_share,
                "intersects_reference_ci_share": row.intersects_reference_ci_share,
                "reference_precision_adequate": bool(row.reference_precision_adequate),
            }
            for row in prim_ref.itertuples(index=False)
        }
    write_json(reports / f"{prefix}_analysis_summary.json", summary)
    analysis_dir = Path(out_dir) / "analysis"
    analysis_dir.mkdir(parents=True, exist_ok=True)
    write_json(analysis_dir / "analysis_summary.json", summary)
    write_json(analysis_dir / "analysis_identity.json", analysis_identity)
    return summary


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m quantlab.experiments.synthetic_v2_analysis")
    p.add_argument("--out-dir", required=True)
    p.add_argument("--protocol", default="configs/synthetic_v2.json")
    p.add_argument("--config", default="configs/demo.toml")
    p.add_argument("--suite", choices=["pilot", "formal", "reference"], default="formal")
    p.add_argument("--reports-dir", default=None)
    p.add_argument("--reference-dir", default=None)
    p.add_argument("--allow-partial", action="store_true")
    p.add_argument("--no-lock-enforcement", action="store_true")
    p.add_argument("--prefix", default=None)
    p.add_argument("--n-boot", type=int, default=None)
    p.add_argument("--blocks", default=None)
    args = p.parse_args(argv)
    blocks = [int(x) for x in args.blocks.split(",") if x.strip()] if args.blocks else None
    summary = analyze_run(
        args.out_dir,
        protocol_path=args.protocol,
        config_path=args.config,
        suite=args.suite,
        reports_dir=args.reports_dir,
        reference_dir=args.reference_dir,
        allow_partial=args.allow_partial,
        enforce_lock=not args.no_lock_enforcement,
        prefix=args.prefix,
        n_boot=args.n_boot,
        block_lengths=blocks,
    )
    print(json.dumps({k: summary[k] for k in ("suite", "n_records", "n_expected", "partial", "primary_block_length", "analysis_identity_sha256")}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
