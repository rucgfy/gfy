"""QuantLab research layer: features, factors, labels and diagnostics.

Public contract (``docs/IMPLEMENTATION_CONTRACT.md`` Module B)::

    make_daily_features(bars, calendar, factors=None) -> DataFrame
    make_fundamentals(fundamentals, exposures=None, signal_dates=None, calendar=None)
    score_cross_section(features, members, signal_date, config) -> scores, targets, coverage
    build_labels(schedule, bars, events=None) -> labels
    evaluate_signals(scores, labels) -> monthly_ic, quintile_returns

Optional helpers: ``pearson_ic``, ``spearman_rank_ic`` (the raw three-stock
worked example gives 0.5), ``summarize_ic`` (non-annualised ICIR) and the
``LABEL_*`` / ``EVALUABLE_LABEL_STATUSES`` constants.
"""

from __future__ import annotations

from .diagnostics import (
    MIN_PAIRS,
    evaluate_signals,
    pearson_ic,
    rank_ic,
    spearman_rank_ic,
    summarize_ic,
)
from .factors import (
    DEFAULT_MODEL_ID,
    TARGET_COLUMNS,
    score_cross_section,
)
from .features import (
    FACTOR_NAMES,
    FUNDAMENTAL_COLUMNS,
    FUNDAMENTAL_FEATURE_COLUMNS,
    make_daily_features,
    make_fundamentals,
)
from .labels import (
    EVALUABLE_LABEL_STATUSES,
    LABEL_COLUMNS,
    LABEL_DELISTED_SETTLEMENT,
    LABEL_DELISTING_UNRESOLVED,
    LABEL_MISSING_ENTRY,
    LABEL_MISSING_EXIT,
    LABEL_OK,
    build_labels,
)

__all__ = [
    # features
    "FACTOR_NAMES",
    "FUNDAMENTAL_COLUMNS",
    "FUNDAMENTAL_FEATURE_COLUMNS",
    "make_daily_features",
    "make_fundamentals",
    # factors
    "DEFAULT_MODEL_ID",
    "TARGET_COLUMNS",
    "score_cross_section",
    # labels
    "EVALUABLE_LABEL_STATUSES",
    "LABEL_COLUMNS",
    "LABEL_DELISTED_SETTLEMENT",
    "LABEL_DELISTING_UNRESOLVED",
    "LABEL_MISSING_ENTRY",
    "LABEL_MISSING_EXIT",
    "LABEL_OK",
    "build_labels",
    # diagnostics
    "MIN_PAIRS",
    "evaluate_signals",
    "pearson_ic",
    "rank_ic",
    "spearman_rank_ic",
    "summarize_ic",
]
