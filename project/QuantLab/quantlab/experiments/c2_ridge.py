"""C2: the original Ridge with a pre-specified momentum x low-volatility feature.

Research role (taskbook P1.2)
------------------------------
C2 answers a narrow question: how much of the LightGBM-vs-Ridge gap remains
when Ridge is handed the interaction that the nonlinear generator actually
uses?  It is a **structural-prior control**, not evidence that Ridge can
automatically discover unknown interactions.  The feature is fixed in
advance (``MOM20/60/120_pct`` mean x ``VOL20/60_pct`` mean, transformed by
``Z(Z(M) * Z(V))``); only this module and
``quantlab.research.interaction`` are involved.  No generator latent drift,
future return, or future price enters the feature: it is computed from the
scorer's direction-adjusted percentiles on the eligible universe rows of
each signal date.

Implementation contract
-----------------------
``run_c2_predictions(score_panel, labels, folds, cfg)`` requires
``score_panel`` to already contain ``INTERACTION_pct`` (see
``attach_interaction_feature``).  It builds::

    cfg_c2 = {**cfg,
              "factors": [*cfg["factors"], "INTERACTION"],
              "models": ["ridge"]}

and calls :func:`quantlab.models.train.run_model_cv` unchanged.  Folds,
label purging, validation mean-Rank-IC selection, refit on admitted
train+validation rows, Ridge pipeline (``StandardScaler -> Ridge``) and
hyperparameter grid therefore stay byte-for-byte the same code path as C;
the only difference is the extra feature column and the report-level model
id.  Returned predictions use the trainer's ``PREDICTION_COLUMNS`` schema and
``model_id = "ridge_c2"``; ``model_trials.model_id`` is renamed to match,
which also identifies the C2 candidate in validation-selection evidence.

Nothing in ``quantlab/models/train.py`` or the shared pipeline is modified.
The caller is responsible for supplying the *same* folds, labels and score
panel used for the baseline Ridge, so paired C2-C / D-C2 comparisons are on
identical dates and names.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

import pandas as pd

from quantlab.errors import InputError
from quantlab.models.predict import PREDICTION_COLUMNS
from quantlab.models.train import MODEL_TRIAL_COLUMNS, run_model_cv

C2_MODEL_ID: str = "ridge_c2"
C2_FACTOR: str = "INTERACTION"
C2_INTERACTION_COLUMN: str = "INTERACTION_pct"
_BASE_MODEL_ID: str = "ridge"

__all__ = [
    "C2_FACTOR",
    "C2_INTERACTION_COLUMN",
    "C2_MODEL_ID",
    "run_c2_cv",
    "run_c2_predictions",
]


def _c2_config(cfg: Mapping[str, Any]) -> dict[str, Any]:
    """Return ``cfg`` with the C2 feature appended and only Ridge enabled."""

    if not isinstance(cfg, Mapping):
        raise InputError(f"cfg must be a mapping, got {type(cfg).__name__}")
    raw_factors = cfg.get("factors")
    if raw_factors is None:
        raise InputError("cfg missing required key 'factors' for the C2 run")
    if isinstance(raw_factors, (str, bytes)):
        raise InputError("cfg['factors'] must be a sequence of factor names, not a string")
    try:
        base_factors = [str(f) for f in raw_factors]
    except TypeError as exc:
        raise InputError("cfg['factors'] must be a sequence of factor names") from exc
    if not base_factors or any(not f.strip() for f in base_factors):
        raise InputError("cfg['factors'] must be a non-empty sequence of non-empty names")
    if C2_FACTOR in base_factors:
        raise InputError(
            "cfg['factors'] already contains 'INTERACTION'; pass the baseline "
            "factor list (without INTERACTION) so C2 appends it exactly once"
        )
    if len(set(base_factors)) != len(base_factors):
        raise InputError(f"cfg['factors'] contains duplicates: {base_factors}")
    return {**cfg, "factors": [*base_factors, C2_FACTOR], "models": ["ridge"]}


def _validate_score_panel(score_panel: pd.DataFrame) -> None:
    if not isinstance(score_panel, pd.DataFrame):
        raise InputError(
            f"score_panel must be a pandas DataFrame, got {type(score_panel).__name__}"
        )
    if C2_INTERACTION_COLUMN not in score_panel.columns:
        raise InputError(
            f"score_panel missing required C2 column '{C2_INTERACTION_COLUMN}'; "
            "compute it on the eligible score panel first with "
            "quantlab.research.interaction.attach_interaction_feature(score_panel)"
        )


def _rename_predictions(predictions: pd.DataFrame) -> pd.DataFrame:
    out = predictions.copy()
    if "model_id" not in out.columns:
        if len(out) == 0:
            out["model_id"] = pd.Series(index=out.index, dtype="object")
        else:
            raise InputError("internal error: predictions from run_model_cv lack 'model_id'")
    unexpected = sorted(set(out["model_id"].astype(str)) - {_BASE_MODEL_ID})
    if unexpected:
        raise InputError(
            f"internal error: run_model_cv returned unexpected model_id(s) {unexpected} "
            "for the ridge-only C2 config"
        )
    out["model_id"] = pd.Series(
        [C2_MODEL_ID] * len(out), index=out.index, dtype="object"
    )
    return out.loc[:, PREDICTION_COLUMNS]


def _rename_trials(model_trials: pd.DataFrame) -> pd.DataFrame:
    out = model_trials.copy()
    if len(out) > 0:
        if "model_id" not in out.columns:
            raise InputError("internal error: model_trials from run_model_cv lack 'model_id'")
        unexpected = sorted(set(out["model_id"].astype(str)) - {_BASE_MODEL_ID})
        if unexpected:
            raise InputError(
                f"internal error: model_trials contain unexpected model_id(s) {unexpected} "
                "for the ridge-only C2 config"
            )
    if "model_id" in out.columns:
        out["model_id"] = pd.Series(
            [C2_MODEL_ID] * len(out), index=out.index, dtype="object"
        )
    if list(out.columns) != MODEL_TRIAL_COLUMNS:
        out = out.reindex(columns=MODEL_TRIAL_COLUMNS)
    return out


def _rename_fold_audit(fold_audit: pd.DataFrame) -> pd.DataFrame:
    out = fold_audit.copy()
    if "predicted_models" in out.columns:
        out["predicted_models"] = (
            out["predicted_models"].astype(str).str.replace(_BASE_MODEL_ID, C2_MODEL_ID, regex=False)
        )
    return out


def run_c2_cv(
    score_panel: pd.DataFrame,
    labels: pd.DataFrame,
    folds: Sequence[Mapping[str, Any]] | None,
    cfg: Mapping[str, Any],
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Run the C2 Ridge path and also return the trainer's fold audit.

    Same inputs and contract as :func:`run_c2_predictions`; the third return
    value is ``run_model_cv``'s ``fold_audit`` with only
    ``predicted_models`` relabelled from ``ridge`` to ``ridge_c2``.  Its
    ``ridge_*`` audit columns describe the internal Ridge candidate (C2 uses
    exactly that code path), so they are intentionally left unchanged.
    """

    cfg_c2 = _c2_config(cfg)
    _validate_score_panel(score_panel)
    predictions, model_trials, fold_audit = run_model_cv(
        score_panel, labels, folds, cfg_c2
    )
    return (
        _rename_predictions(predictions),
        _rename_trials(model_trials),
        _rename_fold_audit(fold_audit),
    )


def run_c2_predictions(
    score_panel: pd.DataFrame,
    labels: pd.DataFrame,
    folds: Sequence[Mapping[str, Any]] | None,
    cfg: Mapping[str, Any],
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Run C2 (Ridge + pre-specified interaction) and return its outputs.

    Parameters
    ----------
    score_panel:
        The eligible-universe score panel with ``signal_date``, ``symbol``,
        every baseline ``<factor>_pct`` column required by ``cfg["factors"]``,
        and ``INTERACTION_pct`` attached by
        :func:`quantlab.research.interaction.attach_interaction_feature`.
        The interaction must already be computed on each signal date's eligible
        rows; C2 does not re-estimate percentiles or use latent drift.
    labels:
        Label table accepted by ``run_model_cv`` (same object used for C).
    folds:
        Fold list from ``make_folds`` (same object used for C); ``None`` lets
        ``run_model_cv`` rebuild its default folds from ``labels`` and ``cfg``.
    cfg:
        Effective baseline configuration.  It is not mutated; C2 derives
        ``cfg_c2 = {**cfg, "factors": [*cfg["factors"], "INTERACTION"],
        "models": ["ridge"]}`` and delegates to ``run_model_cv``.

    Returns
    -------
    predictions:
        ``run_model_cv`` predictions with the schema ``PREDICTION_COLUMNS``
        (``model_id, signal_date, symbol, score, training_cutoff``) and
        ``model_id == "ridge_c2"``.
    model_trials:
        ``run_model_cv`` validation-selection trials with ``model_id ==
        "ridge_c2"``; candidate indices, alphas, validation mean Rank ICs and
        selected flags are otherwise exactly those of the shared Ridge path.

    Notes
    -----
    C2 is a structural-prior control: it receives the correct interaction
    in advance and therefore cannot show that Ridge discovers unknown
    interactions on its own.  A non-zero D-C2 gap is not automatically
    evidence of LightGBM's automatic interaction discovery either; it is the
    residual difference after this one pre-specified feature is supplied.
    """

    predictions, model_trials, _ = run_c2_cv(score_panel, labels, folds, cfg)
    return predictions, model_trials
