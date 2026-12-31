"""Read-only Streamlit demo for a completed QuantLab run.

Run:
    .venv/Scripts/python.exe -m streamlit run dashboard/app.py -- --run-id demo-01

The page never trains a model and never writes to the run directory.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
RUNS_ROOT = Path(os.environ.get("QUANTLAB_RUNS_ROOT", str(ROOT / "runs")))


def _parse_run_id() -> str:
    args = sys.argv[1:]
    if "--" in args:
        args = args[args.index("--") + 1 :]
    p = argparse.ArgumentParser(add_help=False)
    p.add_argument("--run-id", default=os.environ.get("QUANTLAB_RUN_ID", "demo-01"))
    known, _ = p.parse_known_args(args)
    return known.run_id


@st.cache_data(show_spinner=False)
def _read_csv(path: str) -> pd.DataFrame:
    return pd.read_csv(path)


@st.cache_data(show_spinner=False)
def _read_parquet(path: str) -> pd.DataFrame:
    return pd.read_parquet(path)


def _fmt_pct(x) -> str:
    try:
        if pd.isna(x):
            return "NA"
        return f"{float(x) * 100:.2f}%"
    except Exception:
        return str(x)


def main() -> None:
    run_id = _parse_run_id()
    run_dir = RUNS_ROOT / run_id
    st.set_page_config(page_title=f"QuantLab · {run_id}", layout="wide")

    if not run_dir.exists():
        st.error(f"Run not found: {run_dir}")
        st.stop()

    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    synthetic = bool(manifest.get("synthetic"))
    if synthetic:
        st.error("模拟数据警告：以下结果来自合成数据 sim42，仅验证工程与统计实现，不是真实市场表现，不能作为投资或简历业绩证据。")
    st.title("QuantLab｜历史成分股多因子与机器学习研究")
    st.caption(
        f"run: {run_id} | stage: {manifest.get('stage')} | level: {manifest.get('run_level')} | "
        f"来源: {manifest.get('source_kind')}/{manifest.get('snapshot')} | 单边成本假设: {manifest.get('config', {}).get('cost_bps_each_side')} bps"
    )

    summary = _read_csv(str(run_dir / "metrics" / "summary.csv"))
    monthly_returns = _read_csv(str(run_dir / "metrics" / "monthly_returns.csv"))
    nav = _read_csv(str(run_dir / "ledger" / "nav_daily.csv"))
    monthly_ic = _read_csv(str(run_dir / "research" / "monthly_ic.csv"))
    comparisons = _read_csv(str(run_dir / "metrics" / "comparisons.csv"))
    top30 = _read_csv(str(run_dir / "metrics" / "top30_metrics.csv"))
    coverage = _read_csv(str(run_dir / "audit" / "coverage.csv"))
    orders = _read_parquet(str(run_dir / "ledger" / "orders.parquet"))
    rejects = _read_parquet(str(run_dir / "ledger" / "rejects.parquet"))
    targets = _read_parquet(str(run_dir / "audit" / "strategy_targets.parquet"))
    predictions = _read_parquet(str(run_dir / "research" / "predictions.parquet"))

    samples = sorted(monthly_returns["sample"].dropna().unique().tolist())
    sidebar = st.sidebar
    sidebar.header("筛选")
    sample = sidebar.selectbox("样本", samples, index=0)
    strategies = [s for s in summary["strategy_id"].dropna().unique() if s in set(monthly_returns["strategy_id"])]
    strategy = sidebar.selectbox("策略", strategies, index=strategies.index("D_lightgbm") if "D_lightgbm" in strategies else 0)
    if sample == "smoke":
        st.info("这是单信号 smoke，只含一期，没有滚动模型和跨期对照。")
    st.caption("只读页面：不训练模型、不改写任何研究文件；所有图表读取已保存的 run 产物。")

    st.markdown("### 1. 数据质量与范围")
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("信号月", int(manifest.get("n_signals", 0)))
    c2.metric("评估持有期", int(manifest.get("n_eval_months", 0)))
    cov = coverage.loc[coverage["sample"] == sample] if "sample" in coverage.columns else coverage
    if cov.empty:
        cov = coverage
    c3.metric("平均可选股票", f"{pd.to_numeric(cov.get('n_eligible'), errors='coerce').mean():.1f}")
    c4.metric("来源类型", "模拟" if synthetic else "真实")
    st.dataframe(cov.head(12), use_container_width=True, hide_index=True)

    st.markdown("### 2. 净值、回撤与阶段表现")
    s = nav.loc[nav["sample"] == sample].copy() if "sample" in nav.columns else nav.copy()
    s["date"] = pd.to_datetime(s["date"])
    fig = go.Figure()
    for sid in strategies:
        d = s.loc[s["strategy_id"] == sid].sort_values("date")
        if d.empty:
            continue
        fig.add_trace(go.Scatter(x=d["date"], y=d["nav"], mode="lines", name=sid))
    fig.update_layout(height=390, title=f"{sample}｜日度收盘净值（非开→开持有期曲线）", yaxis_title="NAV", xaxis_title="日期", legend_orientation="h")
    st.plotly_chart(fig, use_container_width=True)
    dd_fig = go.Figure()
    for sid in [x for x in ["A_equal_weight", "B_equal_score", "C_ridge", "D_lightgbm"] if x in strategies]:
        d = s.loc[s["strategy_id"] == sid].sort_values("date").copy()
        if d.empty:
            continue
        d["dd"] = d["nav"] / d["nav"].cummax() - 1.0
        dd_fig.add_trace(go.Scatter(x=d["date"], y=d["dd"] * 100, mode="lines", name=sid))
    dd_fig.update_layout(height=300, title=f"{sample}｜日度回撤 (%)", yaxis_title="drawdown %", xaxis_title="日期", legend_orientation="h")
    st.plotly_chart(dd_fig, use_container_width=True)

    st.markdown("### 3. 模型与组合对照")
    sub = summary.loc[summary["sample"] == sample].copy()
    show_cols = [c for c in ["strategy_id", "n_months", "mean_monthly_return", "annualized_return", "annualized_volatility", "sharpe_ratio", "max_drawdown", "information_ratio", "mean_turnover_one_way"] if c in sub.columns]
    show = sub[show_cols].copy()
    for c in ["mean_monthly_return", "annualized_return", "annualized_volatility", "max_drawdown", "mean_turnover_one_way"]:
        if c in show.columns:
            show[c] = show[c].map(_fmt_pct)
    st.dataframe(show, use_container_width=True, hide_index=True)
    mi = monthly_ic.loc[monthly_ic["sample"] == sample] if "sample" in monthly_ic.columns else monthly_ic
    if not mi.empty:
        agg = mi.groupby("model_id")["rank_ic"].agg(["mean", "std", "count"]).reset_index()
        agg["icir"] = agg["mean"] / agg["std"].replace(0, pd.NA)
        st.caption("Rank IC 是排序诊断，不是投资价值主指标；D−C 的月度扣费收益差才是主经济对照。")
        st.dataframe(agg, use_container_width=True, hide_index=True)
    cmp_show = comparisons.loc[comparisons["sample"] == sample] if "sample" in comparisons.columns else comparisons
    if not cmp_show.empty:
        st.dataframe(cmp_show, use_container_width=True, hide_index=True)

    st.markdown("### 4. 头部选股诊断")
    tk = top30.loc[top30["sample"] == sample] if "sample" in top30.columns else top30
    if not tk.empty:
        cols = [c for c in ["model_id", "precision_at_30", "top30_gross_return", "top30_net_return", "top30_turnover", "score_gap_30_31"] if c in tk.columns]
        agg = tk[cols].groupby("model_id", dropna=False).mean().reset_index()
        st.dataframe(agg, use_container_width=True, hide_index=True)
        st.caption("排名前 30 的集合重合率不等于收益；Top30 换手属于交易成本层。")

    st.markdown("### 5. 单日调仓复盘")
    dates = sorted(pd.to_datetime(targets.loc[targets["strategy_id"] == strategy, "signal_date"]).dropna().unique().tolist()) if not targets.empty else sorted(pd.to_datetime(predictions["signal_date"]).dropna().unique().tolist())
    if not dates:
        st.info("这个 run 没有可追溯的调仓目标。")
    else:
        chosen = st.selectbox("信号日", [pd.Timestamp(x).date().isoformat() for x in dates])
        sd = pd.Timestamp(chosen)
        # Ranking model behind the selected strategy; E1/E2 have no own ranking signal display, use D.
        rank_model = {"B_equal_score": "equal_score", "C_ridge": "ridge", "D_lightgbm": "lightgbm"}.get(strategy, "lightgbm")
        pred_src = predictions.loc[predictions["sample"] == sample] if "sample" in predictions.columns else predictions
        pr = pred_src.loc[(pred_src["signal_date"] == sd) & (pred_src["model_id"] == rank_model)].copy()
        if pr.empty:
            pr = pred_src.loc[(pred_src["signal_date"] == sd) & (pred_src["model_id"] == rank_model)].copy()
        pr = pr.sort_values(["score", "symbol"], ascending=[False, True], kind="mergesort").reset_index(drop=True)
        pr["rank"] = range(1, len(pr) + 1)
        if not pr.empty:
            boundary = pr.loc[pr["rank"].isin([30, 31])].copy()
            st.markdown(f"**{rank_model} 排名第 30/31 名**（仅此处的第 30/31 名来自模型分数；A/E1/E2 共用同一排名参考）")
            st.dataframe(boundary[["rank", "symbol", "score"]], use_container_width=True, hide_index=True)
        tg = targets.loc[(targets["strategy_id"] == strategy) & (pd.to_datetime(targets["signal_date"]) == sd)].copy()
        if "sample" in tg.columns:
            tg = tg.loc[tg["sample"] == sample].copy()
        st.markdown(f"**{strategy} 当日目标权重（前 10 行）**")
        st.dataframe(tg.head(10), use_container_width=True, hide_index=True)
        od = orders.loc[(orders["sample"] == sample) & (orders["strategy_id"] == strategy) & (pd.to_datetime(orders["signal_date"]) == sd)].copy()
        st.markdown("**订单：目标股数、实际成交与未成交原因**")
        if od.empty:
            st.info("该信号没有订单（可能为空仓/不交易）。")
        else:
            cols = [c for c in ["symbol", "side", "target_qty", "current_qty", "requested_qty", "filled_qty", "status", "reason", "notional", "fee"] if c in od.columns]
            st.dataframe(od[cols], use_container_width=True, hide_index=True)
            bad = od.loc[od["status"].astype(str).str.lower().isin(["rejected", "partial", "unfilled"])]
            st.caption(f"未完全成交 {len(bad)} 条；拒单原因来自引擎当日开盘可知状态，未使用未来价格。")
            if not rejects.empty:
                rj = rejects.loc[rejects["signal_date"].astype(str) == chosen]
                if not rj.empty:
                    st.dataframe(rj, use_container_width=True, hide_index=True)
        st.caption("模拟数据的 2024-01-31 是一个交易日；历史日期的信号日来自 schedule.csv，不使用网页内重新训练。")

    st.markdown("### 6. 报告与证据")
    if (run_dir / "report.md").exists():
        st.markdown("完整研究报告：[report.md](" + str(run_dir / "report.md") + ")")
    st.caption("图表和表格读取自当前 run；更多真实性/限制请见 report.md、verification.json 与 STATUS.md。")


if __name__ == "__main__":
    main()
