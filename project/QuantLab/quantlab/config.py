"""TOML configuration loading and strict validation.

The taskbook's top-level keys remain available for compatibility.  The
``[evaluation]`` section is the authoritative declaration of the three-level
evaluation hierarchy adopted after the research-design review.
"""

from __future__ import annotations

import copy
from datetime import date
from pathlib import Path
from typing import Any, Mapping

import tomllib

from .artifacts import PROJECT_ROOT, resolve_under_root
from .errors import InputError

REQUIRED_KEYS = [
    "seed",
    "timezone",
    "universe",
    "warmup_start",
    "signal_start",
    "dev_end",
    "holdout_start",
    "holdout_end",
    "data_end",
    "initial_cash",
    "top_k",
    "min_names",
    "rebalance",
    "execution",
    "cost_bps_each_side",
    "stress_bps",
    "max_weight",
    "trading_days",
    "annual_rf",
    "factors",
    "signs",
    "models",
    "primary_metric",
]

EVALUATION_KEYS = [
    "model_selection_metric",
    "ranking_primary_metric",
    "economic_primary_metric",
    "economic_reference",
    "primary_comparison",
    "secondary_comparisons",
    "market_benchmark",
    "risk_metrics",
    "top_k_metrics",
    "allow_holdout_tuning",
]

DATE_KEYS = ["warmup_start", "signal_start", "dev_end", "holdout_start", "holdout_end", "data_end"]


def _parse_date(value: Any, key: str) -> date:
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value))
    except ValueError as exc:
        raise InputError(f"config {key!r} must be YYYY-MM-DD, got {value!r}") from exc


def validate_config(raw: Mapping[str, Any]) -> dict[str, Any]:
    cfg: dict[str, Any] = copy.deepcopy(dict(raw))
    missing = [k for k in REQUIRED_KEYS if k not in cfg]
    if missing:
        raise InputError(f"config missing required keys: {missing}")

    ev = cfg.get("evaluation")
    if not isinstance(ev, dict):
        raise InputError("config requires an [evaluation] table")
    missing_ev = [k for k in EVALUATION_KEYS if k not in ev]
    if missing_ev:
        raise InputError(f"[evaluation] missing required keys: {missing_ev}")

    parsed_dates = {k: _parse_date(cfg[k], k) for k in DATE_KEYS}
    if not (parsed_dates["warmup_start"] < parsed_dates["signal_start"]):
        raise InputError("warmup_start must be before signal_start")
    if not (parsed_dates["signal_start"] < parsed_dates["dev_end"]):
        raise InputError("signal_start must be before dev_end")
    if not (parsed_dates["dev_end"] < parsed_dates["holdout_start"]):
        raise InputError("dev_end must be before holdout_start")
    if not (parsed_dates["holdout_start"] <= parsed_dates["holdout_end"]):
        raise InputError("holdout_start must not be after holdout_end")
    if not (parsed_dates["holdout_end"] < parsed_dates["data_end"]):
        raise InputError("holdout_end must be before data_end (labels need a buffer)")

    if cfg["rebalance"] != "monthly":
        raise InputError("only rebalance='monthly' is supported in v1")
    if cfg["execution"] != "next_open":
        raise InputError("only execution='next_open' is supported in v1")

    numeric_positive = ["initial_cash", "top_k", "min_names", "trading_days"]
    for key in numeric_positive:
        if not isinstance(cfg[key], (int, float)) or cfg[key] <= 0:
            raise InputError(f"config {key!r} must be positive")
    if int(cfg["top_k"]) != cfg["top_k"] or int(cfg["min_names"]) != cfg["min_names"]:
        raise InputError("top_k and min_names must be integers")
    if cfg["top_k"] > cfg["min_names"]:
        raise InputError("top_k cannot exceed min_names")
    if not 0 < float(cfg["max_weight"]) <= 1:
        raise InputError("max_weight must be in (0, 1]")
    if float(cfg["max_weight"]) * int(cfg["top_k"]) + 1e-12 < 1.0:
        raise InputError("max_weight * top_k < 1: full investment is infeasible")
    if float(cfg["cost_bps_each_side"]) < 0:
        raise InputError("cost_bps_each_side must be non-negative")
    if float(cfg["annual_rf"]) <= -1:
        raise InputError("annual_rf must be greater than -1")
    stress = [float(x) for x in cfg["stress_bps"]]
    if not stress or any(x < 0 for x in stress):
        raise InputError("stress_bps must be a non-empty list of non-negative numbers")
    cfg["stress_bps"] = stress

    factors = list(cfg["factors"])
    signs = list(cfg["signs"])
    if not factors or len(factors) != len(signs):
        raise InputError("factors and signs must be non-empty and the same length")
    if len(set(factors)) != len(factors):
        raise InputError("factor names must be unique")
    if any(int(s) not in (-1, 1) for s in signs):
        raise InputError("signs must contain only +1/-1")
    cfg["factors"] = [str(x) for x in factors]
    cfg["signs"] = [int(x) for x in signs]
    cfg["seed"] = int(cfg["seed"])
    cfg["top_k"] = int(cfg["top_k"])
    cfg["min_names"] = int(cfg["min_names"])
    cfg["trading_days"] = int(cfg["trading_days"])
    cfg["initial_cash"] = float(cfg["initial_cash"])
    cfg["cost_bps_each_side"] = float(cfg["cost_bps_each_side"])
    cfg["max_weight"] = float(cfg["max_weight"])
    cfg["annual_rf"] = float(cfg["annual_rf"])

    allowed_models = {"equal_score", "ridge", "lightgbm"}
    models = list(cfg["models"])
    if not models or any(m not in allowed_models for m in models):
        raise InputError(f"models must be a non-empty subset of {sorted(allowed_models)}")
    cfg["models"] = models

    if ev.get("allow_holdout_tuning") is not False:
        raise InputError("evaluation.allow_holdout_tuning must be false")
    if ev.get("primary_comparison") != "lightgbm_minus_ridge":
        raise InputError("evaluation.primary_comparison must be 'lightgbm_minus_ridge'")
    if ev.get("economic_reference") != "ridge":
        raise InputError("evaluation.economic_reference must be 'ridge'")
    if ev.get("market_benchmark") != "same_pool_equal_weight":
        raise InputError("evaluation.market_benchmark must be 'same_pool_equal_weight'")
    # Model settings are carried in the config so they are captured in the manifest.
    models_cfg = cfg.setdefault("models_config", {})
    defaults = {
        "ridge_alphas": [0.1, 1.0, 10.0],
        "lgbm_num_leaves": [7, 15],
        "lgbm_n_estimators": 100,
        "lgbm_learning_rate": 0.05,
        "lgbm_random_state": cfg["seed"],
        "lgbm_n_jobs": 1,
        "lgbm_deterministic": True,
        "lgbm_force_col_wise": True,
    }
    for k, v in defaults.items():
        models_cfg.setdefault(k, v)
    cfg["models_config"] = models_cfg

    return cfg


def load_config(path: str | Path) -> dict[str, Any]:
    p = resolve_under_root(path)
    if not p.exists():
        raise InputError(f"config file not found: {p}")
    try:
        raw = tomllib.loads(p.read_text(encoding="utf-8"))
    except Exception as exc:
        raise InputError(f"cannot parse TOML config {p}: {exc}") from exc
    # The taskbook's `models` plus `[model_params]` are both part of the config.
    if isinstance(raw.get("model_params"), dict):
        raw["models_config"] = raw.pop("model_params")
    cfg = validate_config(raw)
    cfg["config_path"] = str(p)
    cfg["config_sha256"] = __import__("hashlib").sha256(p.read_bytes()).hexdigest()
    return cfg


def config_for_manifest(cfg: Mapping[str, Any]) -> dict[str, Any]:
    """Strip local-only path fields before persisting a run configuration."""

    out = copy.deepcopy(dict(cfg))
    out.pop("config_path", None)
    out.pop("config_sha256", None)
    return out


def write_effective_config(cfg: Mapping[str, Any], path: str | Path) -> None:
    """Write normalized JSON for the run directory (TOML round-trip is lossy)."""

    import json

    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(config_for_manifest(cfg), ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")
