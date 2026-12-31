from __future__ import annotations

import json
import os
from pathlib import Path

import pandas as pd
import pytest


APP = Path(__file__).resolve().parents[1] / "dashboard" / "app.py"


def _write_minimal_run(root: Path, run_id: str = "mini") -> Path:
    """Self-contained minimal run for the read-only Streamlit page (not demo-01)."""

    d = root / run_id
    for sub in ["metrics", "ledger", "research", "audit"]:
        (d / sub).mkdir(parents=True, exist_ok=True)
    symbols = [f"S{i:02d}" for i in range(1, 41)]
    dates = pd.to_datetime(["2024-01-31", "2024-02-29", "2024-03-29"])
    rows = []
    for k, dt in enumerate(dates):
        for i, sym in enumerate(symbols):
            rows.append({"sample": "dev", "signal_date": dt, "symbol": sym, "model_id": "lightgbm",
                         "score": 1.0 - i / 100.0 + k * 0.001, "training_cutoff": "2024-01-01 00:00:00+08:00"})
    predictions = pd.DataFrame(rows)
    predictions.to_parquet(d / "research" / "predictions.parquet", index=False)

    summary = pd.DataFrame([
        {"sample": "dev", "strategy_id": sid, "n_months": 3, "mean_monthly_return": 0.01, "annualized_return": 0.12,
         "annualized_volatility": 0.15, "sharpe_ratio": 0.8, "max_drawdown": 0.05,
         "information_ratio": 0.1 if sid != "A_equal_weight" else float("nan"), "mean_turnover_one_way": 0.25 if sid != "A_equal_weight" else 0.05}
        for sid in ["A_equal_weight", "B_equal_score", "C_ridge", "D_lightgbm"]
    ])
    summary.to_csv(d / "metrics" / "summary.csv", index=False)

    mr = []
    nav = []
    for sid in ["A_equal_weight", "B_equal_score", "C_ridge", "D_lightgbm"]:
        for k, dt in enumerate(dates):
            mr.append({"sample": "dev", "strategy_id": sid, "signal_date": dt, "return": 0.01 + 0.001 * k})
            for j in range(3):
                day = dt - pd.Timedelta(days=2 - j)
                nav.append({"sample": "dev", "strategy_id": sid, "date": day, "nav": 1.0 + 0.002 * (k * 3 + j)})
    pd.DataFrame(mr).to_csv(d / "metrics" / "monthly_returns.csv", index=False)
    pd.DataFrame(nav).to_csv(d / "ledger" / "nav_daily.csv", index=False)

    mi = []
    for m in ["equal_score", "ridge", "lightgbm"]:
        for dt in dates:
            mi.append({"sample": "dev", "signal_date": dt, "model_id": m, "n": 40, "rank_ic": 0.02, "q5_minus_q1": 0.005, "ic_status": "ok"})
    pd.DataFrame(mi).to_csv(d / "research" / "monthly_ic.csv", index=False)

    pd.DataFrame([
        {"sample": "dev", "layer": "ranking", "comparison": "lightgbm_minus_ridge", "n_months": 3, "mean_diff": 0.01,
         "ci_low": -0.01, "ci_high": 0.03, "win_rate": 0.67, "t_stat": 1.0},
        {"sample": "dev", "layer": "economic", "comparison": "lightgbm_minus_ridge", "n_months": 3, "mean_diff": 0.0,
         "ci_low": -0.01, "ci_high": 0.01, "win_rate": 0.5, "t_stat": 0.0},
    ]).to_csv(d / "metrics" / "comparisons.csv", index=False)

    top30 = pd.DataFrame({
        "sample": ["dev"] * 3, "signal_date": dates, "model_id": ["lightgbm"] * 3,
        "precision_at_30": [0.5, 0.5, 0.5], "top30_gross_return": [0.01] * 3,
        "top30_net_return": [0.009] * 3, "top30_turnover": [0.4, 0.4, 0.4], "score_gap_30_31": [0.002] * 3,
    })
    top30.to_csv(d / "metrics" / "top30_metrics.csv", index=False)
    pd.DataFrame({"sample": ["dev"] * 3, "signal_date": dates, "n_eligible": [40] * 3, "n_targets": [30] * 3}).to_csv(d / "audit" / "coverage.csv", index=False)

    target_rows = []
    for dt in dates:
        for i, sym in enumerate(symbols[:30]):
            target_rows.append({"sample": "dev", "strategy_id": "D_lightgbm", "signal_date": dt, "symbol": sym,
                                "rank": i + 1, "target_weight": 1 / 30})
    pd.DataFrame(target_rows).to_parquet(d / "audit" / "strategy_targets.parquet", index=False)

    order_rows = []
    for i, sym in enumerate(symbols[:5]):
        order_rows.append({"sample": "dev", "order_id": f"O{i}", "strategy_id": "D_lightgbm", "signal_date": dates[0],
                           "execution_date": pd.Timestamp("2024-02-01"), "symbol": sym, "side": "buy",
                           "target_qty": 100, "current_qty": 0, "requested_qty": 100, "filled_qty": 100 if i < 4 else 0,
                           "status": "filled" if i < 4 else "rejected", "reason": "" if i < 4 else "limit_up",
                           "notional": 1000.0, "fee": 0.5})
    pd.DataFrame(order_rows).to_parquet(d / "ledger" / "orders.parquet", index=False)
    pd.DataFrame(columns=["sample", "strategy_id", "signal_date", "symbol", "reason"]).to_parquet(
        d / "ledger" / "rejects.parquet", index=False)
    manifest = {"run_id": run_id, "stage": "demo", "run_level": "S1_offline", "source_kind": "synthetic",
                "snapshot": "mini", "synthetic": True, "n_signals": 3, "n_eval_months": 3,
                "config": {"cost_bps_each_side": 5.0}}
    (d / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    return d


def test_dashboard_apptest_uses_minimal_fixture_and_writes_nothing(tmp_path, monkeypatch):
    streamlit_testing = pytest.importorskip("streamlit.testing.v1")
    AppTest = streamlit_testing.AppTest
    _write_minimal_run(tmp_path)
    monkeypatch.setenv("QUANTLAB_RUNS_ROOT", str(tmp_path))
    monkeypatch.setenv("QUANTLAB_RUN_ID", "mini")
    before = {p.relative_to(tmp_path).as_posix(): p.stat().st_mtime_ns for p in tmp_path.rglob("*") if p.is_file()}
    at = AppTest.from_file(str(APP), default_timeout=90).run()
    assert not at.exception, [str(e.value) for e in at.exception]
    # Synthetic disclosure must be visible on every page load.
    assert any("模拟数据" in (e.value or "") for e in at.error)
    assert any("QuantLab" in (t.value or "") for t in at.title)
    assert len(at.selectbox) >= 3
    # Switch the strategy and rerun; switching only reads cache, no model training or writes.
    choices = list(at.selectbox[1].options)
    other = "C_ridge" if "C_ridge" in choices else choices[0]
    at.selectbox[1].select(other).run()
    assert not at.exception, [str(e.value) for e in at.exception]
    after = {p.relative_to(tmp_path).as_posix(): p.stat().st_mtime_ns for p in tmp_path.rglob("*") if p.is_file()}
    assert before == after
