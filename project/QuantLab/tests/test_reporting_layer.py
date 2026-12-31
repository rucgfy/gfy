from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quantlab.reporting.performance import (
    annualized_return_from_monthly,
    information_ratio,
    max_drawdown,
    sharpe_ratio,
)
from quantlab.reporting.tables import block_bootstrap_ci, compute_top30_metrics, paired_difference_stats


def test_block_bootstrap_is_deterministic_and_brackets_mean():
    x = np.array([0.01, 0.02, -0.01, 0.03, 0.0, 0.015, -0.02, 0.005])
    a = block_bootstrap_ci(x, n_boot=500, seed=7)
    b = block_bootstrap_ci(x, n_boot=500, seed=7)
    assert a == b
    assert a["n"] == len(x)
    assert a["ci_low"] <= a["mean"] <= a["ci_high"]
    assert a["mean"] == pytest.approx(float(x.mean()))


def test_top30_precision_excess_and_turnover_are_deterministic():
    # Two dates, 6 symbols each, top_k=2 (small synthetic analogue of top30).
    predictions = pd.DataFrame(
        {
            "model_id": ["m"] * 12,
            "signal_date": pd.to_datetime(["2024-01-31"] * 6 + ["2024-02-29"] * 6),
            "symbol": ["A", "B", "C", "D", "E", "F"] * 2,
            "score": [0.9, 0.8, 0.7, 0.6, 0.5, 0.4, 0.9, 0.7, 0.8, 0.6, 0.5, 0.4],
        }
    )
    labels = pd.DataFrame(
        {
            "signal_date": pd.to_datetime(["2024-01-31"] * 6 + ["2024-02-29"] * 6),
            "symbol": ["A", "B", "C", "D", "E", "F"] * 2,
            "forward_return": [0.10, 0.20, 0.0, 0.05, -0.01, 0.03, 0.01, 0.02, 0.10, 0.0, -0.02, 0.03],
            "label_status": ["ok"] * 12,
        }
    )
    out = compute_top30_metrics(predictions, labels, top_k=2, model_ids=["m"]).sort_values("signal_date").reset_index(drop=True)
    # 1/31: predicted {A,B}; actual top2 by return = {B,A} -> precision 1.
    assert out.loc[0, "precision_at_30"] == pytest.approx(1.0)
    assert out.loc[0, "top30_gross_return"] == pytest.approx(0.15)
    assert out.loc[0, "universe_mean_return"] == pytest.approx((0.10 + 0.20 + 0 + 0.05 - 0.01 + 0.03) / 6)
    assert out.loc[0, "top30_excess_vs_A"] == pytest.approx(0.15 - 0.06166666666666667)
    assert pd.isna(out.loc[0, "top30_turnover"])
    # 2/29: scores top2 are A (0.9) and C (0.8); prior {A,B}; one-way set turnover = 1 - 1/2 = .5
    assert out.loc[1, "top30_turnover"] == pytest.approx(0.5)
    # score gap 2/29 = 0.9 - 0.8
    assert out.loc[1, "score_gap_30_31"] == pytest.approx(0.1)


def test_top30_precision_is_nan_when_actual_ranking_has_fewer_than_k():
    predictions = pd.DataFrame({"model_id": ["m", "m"], "signal_date": pd.to_datetime(["2024-01-31", "2024-01-31"]),
                                "symbol": ["A", "B"], "score": [0.9, 0.8]})
    labels = pd.DataFrame({"signal_date": pd.to_datetime(["2024-01-31", "2024-01-31"]),
                           "symbol": ["A", "B"], "forward_return": [0.1, 0.2], "label_status": ["ok", "missing_exit"]})
    out = compute_top30_metrics(predictions, labels, top_k=2, model_ids=["m"])
    assert pd.isna(out.loc[0, "precision_at_30"])


def test_paired_difference_stats_aligns_by_month_and_ignores_missing():
    frame = pd.DataFrame({
        "signal_date": pd.to_datetime(["2024-01-31"] * 2 + ["2024-02-29"] * 2 + ["2024-03-31"] * 2),
        "strategy_id": ["D_lightgbm", "C_ridge"] * 3,
        "return": [0.02, 0.01, 0.00, 0.02, 0.01, 0.01],
    })
    d = paired_difference_stats(frame, value_col="return", group_col="strategy_id", left="D_lightgbm", right="C_ridge", n_boot=500)
    assert d["n_months"] == 3
    assert d["mean_diff"] == pytest.approx((0.01 - 0.02 + 0.0) / 3)
    assert d["ci_low"] <= d["mean_diff"] <= d["ci_high"]


def test_performance_conventions_match_taskbook():
    assert max_drawdown(pd.Series([1.2, 0.9, 1.1])) == pytest.approx(0.25)
    assert np.isnan(sharpe_ratio(pd.Series([0.0, 0.0, 0.0])))
    monthly = pd.Series([0.01, 0.02, -0.01])
    assert annualized_return_from_monthly(monthly) == pytest.approx((1.01 * 1.02 * 0.99) ** 4 - 1)
    s = pd.Series([0.01, -0.02, 0.03, 0.01])
    b = pd.Series([0.00, -0.01, 0.02, 0.00])
    assert np.isfinite(information_ratio(s, b))
