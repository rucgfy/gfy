"""QuantLab model layer: purged walk-forward splits, Ridge / LightGBM CV and predictions.

Public API
----------
``make_folds(labels, config, years=None) -> list[dict]``
    Purged walk-forward folds (default evaluation years 2020-2024; pass
    ``years=[2025]`` for the holdout).

``run_model_cv(score_panel, labels, folds, config) -> (predictions, model_trials, fold_audit)``
    Candidate selection by validation mean monthly Spearman Rank IC, refit on
    matured train+validation rows, and prediction of every test-year score
    panel row.

``select_top_k(predictions, k)``
    Deterministic score-descending / symbol-ascending top-k helper for wiring
    predictions into targets.

Contract: ``docs/IMPLEMENTATION_CONTRACT.md`` Module C and taskbook sections
8 and 11.  Models consume only the configured ``<factor>_pct`` feature
columns; test labels never influence predictions.
"""

from __future__ import annotations

from .predict import (
    MIN_IC_PAIRS,
    MODEL_IDS,
    PREDICTION_COLUMNS,
    empty_predictions,
    monthly_rank_ic,
    predict_scores,
    select_top_k,
)
from .splits import (
    DEFAULT_EVAL_YEARS,
    EVALUABLE_LABEL_STATUSES,
    make_folds,
    normalise_keys,
    prepare_labels,
)
from .train import (
    DEFAULT_MODELS_CONFIG,
    FOLD_AUDIT_COLUMNS,
    MODEL_TRIAL_COLUMNS,
    make_lgbm_regressor,
    make_ridge_pipeline,
    resolve_models_config,
    run_model_cv,
)

__all__ = [
    "DEFAULT_EVAL_YEARS",
    "DEFAULT_MODELS_CONFIG",
    "EVALUABLE_LABEL_STATUSES",
    "FOLD_AUDIT_COLUMNS",
    "MIN_IC_PAIRS",
    "MODEL_IDS",
    "MODEL_TRIAL_COLUMNS",
    "PREDICTION_COLUMNS",
    "empty_predictions",
    "make_folds",
    "make_lgbm_regressor",
    "make_ridge_pipeline",
    "monthly_rank_ic",
    "normalise_keys",
    "predict_scores",
    "prepare_labels",
    "resolve_models_config",
    "run_model_cv",
    "select_top_k",
]
