"""Report and figure generation for a QuantLab run (read-only outputs)."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from .tables import model_rank_summary

STRATEGY_ORDER = ["A_equal_weight", "B_equal_score", "C_ridge", "D_lightgbm", "E1_inverse_vol", "E2_min_variance"]
SHORT = {
    "A_equal_weight": "A equal-weight",
    "B_equal_score": "B equal-score",
    "C_ridge": "C Ridge",
    "D_lightgbm": "D LightGBM",
    "E1_inverse_vol": "E1 inverse-vol",
    "E2_min_variance": "E2 min-var",
}
MODEL_ORDER = ["equal_score", "ridge", "lightgbm"]
MODEL_SHORT = {"equal_score": "B equal-score", "ridge": "C Ridge", "lightgbm": "D LightGBM"}


def _fmt(x: Any, pct: bool = False, digits: int = 4) -> str:
    try:
        if x is None or pd.isna(x):
            return "NA"
        v = float(x)
        if not np.isfinite(v):
            return "NA"
        if pct:
            return f"{v * 100:.{digits}f}%"
        return f"{v:.{digits}f}"
    except Exception:
        return str(x)


def _markdown_table(df: pd.DataFrame) -> str:
    if df is None or df.empty:
        return "_（没有可报告的行）_\n"
    cols = list(df.columns)
    lines = ["| " + " | ".join(str(c) for c in cols) + " |", "|" + "|".join(["---"] * len(cols)) + "|"]
    for row in df.itertuples(index=False):
        vals = []
        for v in row:
            if isinstance(v, float):
                vals.append(_fmt(v))
            else:
                vals.append(str(v).replace("|", "/"))
        lines.append("| " + " | ".join(vals) + " |")
    return "\n".join(lines) + "\n"


def _get_comparison(comparisons: pd.DataFrame, sample: str, layer: str, name: str) -> dict:
    if comparisons is None or comparisons.empty:
        return {}
    d = comparisons.loc[(comparisons["sample"] == sample) & (comparisons["layer"] == layer) & (comparisons["comparison"] == name)]
    return d.iloc[0].to_dict() if not d.empty else {}


def _describe_primary(row: dict, *, label: str) -> str:
    if not row or pd.isna(row.get("mean_diff")):
        return f"{label}：不可估计。"
    mean, lo, hi = row.get("mean_diff"), row.get("ci_low"), row.get("ci_high")
    sig = (lo is not None and hi is not None and np.isfinite(lo) and np.isfinite(hi) and (lo > 0 or hi < 0))
    direction = "为正" if mean > 0 else "为负"
    if sig:
        return f"{label}：均值 {mean:+.6f}，95% block bootstrap CI [{lo:+.6f}, {hi:+.6f}]（不含 0，{direction}）。"
    return f"{label}：均值 {mean:+.6f}，95% block bootstrap CI [{lo:+.6f}, {hi:+.6f}]（跨 0，不能据此宣称改善或伤害）。"


def _ci_significant(row: dict) -> bool:
    lo, hi = row.get("ci_low"), row.get("ci_high")
    return bool(lo is not None and hi is not None and np.isfinite(lo) and np.isfinite(hi) and (lo > 0 or hi < 0))


def write_report(
    run_dir: Path,
    *,
    cfg: dict,
    meta: dict,
    summary: pd.DataFrame,
    monthly_ic: pd.DataFrame,
    top30: pd.DataFrame,
    comparisons: pd.DataFrame,
    annual_returns: pd.DataFrame,
    excluded: pd.DataFrame,
    bundles: list | None = None,
    monthly_returns: Optional[pd.DataFrame] = None,
    nav_daily: Optional[pd.DataFrame] = None,
    fold_audit: Optional[pd.DataFrame] = None,
) -> None:
    """Write a candid report using only actual generated values."""

    synthetic = bool(meta.get("synthetic"))
    run_dir = Path(run_dir)
    lines: list[str] = []
    lines.append(f"# QuantLab 研究报告｜run `{meta.get('run_id')}`\n")
    lines.append(f"> **等级/阶段：{meta.get('run_level')}｜数据：{meta.get('source_kind')}/{meta.get('snapshot')}｜生成阶段：{meta.get('stage')}**\n")
    if synthetic:
        lines.append("> **模拟数据警告：本报告由合成数据 `sim42` 生成，仅验证工程、会计与统计实现，不能作为真实市场、真实选股能力或简历业绩证据。**\n")
    else:
        lines.append("> 真实数据分支：请先阅读 `STATUS.md` 与 `reports/data_requirements.md`，确认缺口与等级后再引用数字。\n")
    lines.append(f"\n运行时间（UTC）：{meta.get('started_utc', 'NA')} → {meta.get('finished_utc', 'NA')}  ")
    lines.append(f"数据截止：{meta.get('data_end', 'NA')}；有效信号数：{meta.get('n_signals', 'NA')}；评估持有期：{meta.get('n_eval_months', 'NA')}\n")

    lines.append("\n## 0. 先看结论（限制在本次运行）\n")
    lines.append("本报告不把 Rank IC、毛收益和扣费收益混为一谈。下面逐层给出：\n")
    for sample in [s for s in ["dev", "holdout", "smoke"] if (comparisons is not None and not comparisons.empty and s in set(comparisons["sample"])) or (summary is not None and not summary.empty and s in set(summary["sample"]))]:
        ic = _get_comparison(comparisons, sample, "ranking", "lightgbm_minus_ridge")
        ec = _get_comparison(comparisons, sample, "economic", "lightgbm_minus_ridge")
        lines.append(f"\n### {sample}\n")
        lines.append("- 预测层：" + _describe_primary(ic, label="D−C 月均 Rank IC 差"))
        lines.append("- 经济层：" + _describe_primary(ec, label="D−C 月均扣费后收益差（同账户、同一持有期）"))
        if ic and ec:
            ic_sig, ec_sig = _ci_significant(ic), _ci_significant(ec)
            ic_pos, ec_pos = ic.get("mean_diff", np.nan) > 0, ec.get("mean_diff", np.nan) > 0
            if ic_sig and ic_pos and ec_sig and ec_pos:
                lines.append("- 判定：两层区间均支持正向改善（限于当前样本、成本与股票池，不能外推未来）。")
            elif ic_sig and ic_pos:
                lines.append("- 判定：排序能力有统计可辨的改善，但扣费后经济结果未能区分于 0／为负——未转化为可确认的经济收益。")
            elif ec_sig and ec_pos:
                lines.append("- 判定：经济结果为正向且区间不含 0，但排序区间不支持全面改善；可能存在头部选股或风险暴露，不能直接归因于模型预测力。")
            else:
                lines.append("- 判定：当前实验未发现 D 相对 C 的一致改善（以区间是否排除 0 为准，而非只看点估计）。")
    lines.append("\n> 说明：上述“判定”只是预注册判定表的机械应用；2025 只有 12 个持有期，不能单独作为显著性或可推广性的证明。\n")

    # prediction layer table
    lines.append("\n## 1. 预测能力（预测层）\n")
    if monthly_ic is not None and not monthly_ic.empty:
        rs = model_rank_summary(monthly_ic)
        lines.append(_markdown_table(rs))
        lines.append("\n- `Mean RankIC` 为月均 Spearman；`ICIR` 是月均/月标准差，不年化；`hit_rate` 为 RankIC>0 的月份比例。\n")
    else:
        lines.append("_本次运行是 smoke，没有跨期模型 Rank IC。_\n")

    # economic table
    lines.append("\n## 2. 经济表现（经济层与风险）\n")
    if summary is not None and not summary.empty:
        show = summary.copy()
        cols = ["sample", "strategy_id", "n_months", "mean_monthly_return", "total_return", "annualized_return",
                "annualized_volatility", "sharpe_ratio", "max_drawdown", "information_ratio", "mean_turnover_one_way"]
        show = show[[c for c in cols if c in show.columns]]
        for c in ["mean_monthly_return", "total_return", "annualized_return", "annualized_volatility", "max_drawdown", "mean_turnover_one_way"]:
            if c in show.columns:
                show[c] = show[c].map(lambda x: _fmt(x, pct=True, digits=2))
        if "information_ratio" in show.columns:
            show["information_ratio"] = show["information_ratio"].map(lambda x: _fmt(x, digits=2))
        for c in ["sharpe_ratio", "n_months"]:
            if c in show.columns:
                show[c] = show[c].map(lambda x: _fmt(x, digits=2) if c == "sharpe_ratio" else str(x))
        lines.append(_markdown_table(show))
        lines.append("\n- 年化收益由持有期月度净收益几何折算；年化波动、Sharpe、最大回撤取自日度收盘 NAV；`information_ratio` 为相对同池等权 A 的日主动收益。`annual_rf` 见配置（默认 0）。\n")
        lines.append("- 费用为配置的单边 bps 情景，不是实际券商费率；不应把 5bp 称为“真实税费”。\n")
    else:
        lines.append("_没有经济汇总。_\n")

    # top 30 diag
    if top30 is not None and not top30.empty:
        lines.append("\n## 3. 头部选股诊断（不是主指标）\n")
        aggcols = [c for c in ["precision_at_30", "top30_gross_return", "top30_excess_vs_A", "top30_net_return",
                                "top30_net_excess_vs_A", "top30_turnover", "score_gap_30_31"] if c in top30.columns]
        agg = top30.groupby(["sample", "model_id"], dropna=False)[aggcols].mean().reset_index()
        for c in ["precision_at_30", "top30_gross_return", "top30_excess_vs_A", "top30_net_return",
                  "top30_net_excess_vs_A", "top30_turnover"]:
            if c in agg.columns:
                agg[c] = agg[c].map(lambda x: _fmt(x, pct=True if "return" in c or "excess" in c or "precision" in c or "turnover" in c else False, digits=3))
        if "score_gap_30_31" in agg.columns:
            agg["score_gap_30_31"] = agg["score_gap_30_31"].map(lambda x: _fmt(x, digits=5))
        lines.append(_markdown_table(agg))
        lines.append("\n- `precision_at_30` 是预测 Top30 与事后实际 Top30 的交集/30；随机参考约为 30/N。它不是收益，也不替代扣费后主指标。\n")
        lines.append("- `top30_turnover` 为预测名单的单边集合换手；首个调仓期不计算换手。`top30_net_return` 来自同一信号的实际回测月度净收益（B/C/D 对应同一模型）。\n")

    if comparisons is not None and not comparisons.empty:
        lines.append("\n## 4. 主要对照与不确定性\n")
        cshow = comparisons.copy()
        cshow = cshow[["sample", "layer", "comparison", "n_months", "mean_diff", "ci_low", "ci_high", "win_rate", "t_stat"]]
        for c in ["mean_diff", "ci_low", "ci_high", "win_rate"]:
            cshow[c] = cshow[c].map(lambda x: _fmt(x, digits=6))
        for c in ["t_stat"]:
            cshow[c] = cshow[c].map(lambda x: _fmt(x, digits=2))
        lines.append(_markdown_table(cshow))
        lines.append("\n- 区间为月度序列的 circular block bootstrap（块长 6，10,000 次，固定种子 42）；独立单位主要是月份，不是股票×月记录数。\n")
        lines.append("- 主对照 D−C 已预注册；其余为二级/探索性，不用于改写主结论。\n")

    stress_path = run_dir / "metrics" / "stress.csv"
    if stress_path.exists():
        try:
            stress = pd.read_csv(stress_path)
            if not stress.empty:
                lines.append("\n### 4.1 开发期成本压力（同一目标、同一引擎重跑，不是从毛收益近似减去费用）\n")
                sshow = stress[stress["strategy_id"].isin(["B_equal_score", "C_ridge", "D_lightgbm"])].copy()
                cols = [c for c in ["sample", "bps", "strategy_id", "mean_monthly_return", "annualized_return",
                                    "annualized_volatility", "sharpe_ratio", "max_drawdown", "mean_turnover_one_way"]
                        if c in sshow.columns]
                sshow = sshow[cols]
                for c in ["mean_monthly_return", "annualized_return", "annualized_volatility", "max_drawdown", "mean_turnover_one_way"]:
                    if c in sshow.columns:
                        sshow[c] = sshow[c].map(lambda x: _fmt(x, pct=True, digits=2))
                if "sharpe_ratio" in sshow.columns:
                    sshow["sharpe_ratio"] = sshow["sharpe_ratio"].map(lambda x: _fmt(x, digits=2))
                lines.append(_markdown_table(sshow))
                lines.append("\n- 成本压力只在开发期、只对 B/C/D 重跑；E1/E2 的优化过程未在压力下重算，不能把该表当作全策略成本敏感性。\n")
                lines.append("- 5bp 是情景；若在此情景下优势消失，不能声称可交易价值。\n")
        except Exception:
            pass

    lines.append("\n## 5. 切分、purge 与评估边界\n")
    if fold_audit is not None and not fold_audit.empty:
        cols = [c for c in ["sample", "test_year", "fit_asof", "validation_start", "train_rows_used", "val_rows_used",
                            "refit_rows", "train_max_label_end", "val_max_label_end", "test_score_months",
                            "prediction_rows", "ridge_alpha", "lightgbm_num_leaves"] if c in fold_audit.columns]
        lines.append(_markdown_table(fold_audit[cols]))
        lines.append("\n- 训练仅保留 `label_end < validation_start`；验证仅保留 `label_end < fit_asof`；测试期预测不依赖测试标签。未知/未成熟/交叠标签分别计数，不混为“缺失”。\n")
    else:
        lines.append("_本次为 smoke，不涉及训练切分。_\n")
    if excluded is not None and not excluded.empty:
        lines.append("\n被开发期截止剔除的信号：\n")
        lines.append(_markdown_table(excluded))
        lines.append("\n2024-11 与 2024-12 的持有期标签在 2024-12-31 尚未兑现，故 2020–2024 主评估是 58 个月（2024 为 10 个月）。2025 留出另起账户，共 12 个月。\n")
    lines.append("\n## 6. 最差月份（诊断，不用于事后调参）\n")
    if monthly_returns is not None and not monthly_returns.empty:
        for sample in monthly_returns["sample"].dropna().unique():
            m = monthly_returns.loc[monthly_returns["sample"] == sample]
            piv = m.pivot_table(index="signal_date", columns="strategy_id", values="return", aggfunc="mean")
            for left, right, name in [("D_lightgbm", "C_ridge", "D−C"), ("D_lightgbm", "A_equal_weight", "D−A")]:
                if left in piv and right in piv:
                    d = (piv[left] - piv[right]).dropna().sort_values()
                    if len(d):
                        worst = d.head(3)
                        lines.append(f"- {sample} {name} 最差三个月：" + "；".join(
                            f"{pd.Timestamp(k).date()} {v * 100:+.2f}%" for k, v in worst.items()) + "。")
    else:
        lines.append("_没有月度收益。_\n")

    lines.append("\n## 7. 试验记录与失败/限制\n")
    exp_path = run_dir / "audit" / "experiment_log.csv"
    if exp_path.exists():
        try:
            lines.append(_markdown_table(pd.read_csv(exp_path)))
        except Exception:
            pass
        lines.append("\n")
    lines.append("- 超参数只用验证期月均 Rank IC 选择；因此经济结果为“按 IC 选参的模型”的结果；不是按收益选参。\n")
    lines.append("- 年化收益基于持有期月度收益，Sharpe/波动/回撤基于日度收盘 NAV；终止开盘估值独立记录，不与收盘序列混算。\n")
    lines.append("- 全收益指数在本项目当前真实数据源中只有收盘价，不能用于开→开比较；本 demo 不声称相对真实指数超额。\n")
    lines.append("- demo 的合成主样本没有公司行为/停牌/涨跌停命中；这些路径由专门测试夹具覆盖，不能由此声称真实市场事件统计覆盖完全。\n")
    lines.append("- 5bp 为情景假设；真实券商佣金、最低 5 元、印花税、过户费和滑点尚未按日期接入真实分支。\n")
    lines.append("- 财务因子扩展没有进入主模型；PIT 财报可用性由测试与 `make_fundamentals` 单独覆盖。\n")
    lines.append("- 2025 留出期只有 12 个月持有期，只能作方向性检查，不能单独证明显著或可推广。\n")

    lines.append("\n## 8. 复现与证据文件\n")
    lines.append("```powershell\n")
    lines.append("Set-Location -LiteralPath 'G:\\量化\\QuantLab'\n")
    lines.append(".\\.venv\\Scripts\\python.exe -m pytest -q tests\n")
    lines.append(".\\.venv\\Scripts\\python.exe -m quantlab verify --run-id " + str(meta.get("run_id")) + "\n")
    lines.append("```\n")
    lines.append("- `audit/`：schedule、coverage、fold_audit、model_trials、strategy_targets、weight_audit、experiment_log。\n")
    lines.append("- `research/`：features、scores、labels、predictions、monthly_ic、quintile_returns。\n")
    lines.append("- `ledger/`：orders、trades、positions、cashflows、nav_daily、open_equity_marks、terminal_open。\n")
    lines.append("- `metrics/`：summary、monthly_returns、annual_returns、comparisons、top30_metrics、stress、excluded_periods。\n")
    lines.append("- `manifest.json`、`config.json`、`config.toml`、`verification.json`：输入/输出散列、配置、校验记录。\n")

    (run_dir / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _watermark(fig, synthetic: bool) -> None:
    if synthetic:
        fig.text(0.5, 0.006, "SYNTHETIC DATA — ENGINEERING VERIFICATION ONLY", ha="center",
                 color="#b00020", fontsize=10, fontweight="bold")


def _bar_ic(path: Path, monthly_ic: pd.DataFrame, synthetic: bool) -> None:
    fig, axes = plt.subplots(1, max(1, monthly_ic["sample"].nunique()), figsize=(12, 4.2), squeeze=False)
    for ax, sample in zip(axes[0], [s for s in ["dev", "holdout"] if s in set(monthly_ic["sample"])] or ["smoke"]):
        d = monthly_ic.loc[monthly_ic["sample"] == sample]
        means = d.groupby("model_id")["rank_ic"].agg(["mean", "std"]).reindex([m for m in MODEL_ORDER if m in set(d["model_id"])])
        ax.bar(means.index, means["mean"], color=["#7f8c8d", "#2c7fb8", "#d95f0e"][:len(means)])
        ax.axhline(0, color="black", lw=0.8)
        ax.set_title(f"{sample}: mean monthly Rank IC")
        ax.tick_params(axis="x", rotation=20)
    _watermark(fig, synthetic)
    fig.tight_layout(rect=(0, 0.03, 1, 1))
    fig.savefig(path, dpi=160)
    plt.close(fig)


def write_figures(
    run_dir: Path,
    *,
    cfg: dict,
    meta: dict,
    summary: pd.DataFrame,
    monthly_returns: Optional[pd.DataFrame] = None,
    monthly_ic: Optional[pd.DataFrame] = None,
    quintile: Optional[pd.DataFrame] = None,
    top30: Optional[pd.DataFrame] = None,
    bundles: list | None = None,
    nav_daily: Optional[pd.DataFrame] = None,
) -> None:
    """Create the five required PNG figures with period/data/cost labels."""

    run_dir = Path(run_dir)
    fig_dir = run_dir / "figures"
    fig_dir.mkdir(parents=True, exist_ok=True)
    synthetic = bool(meta.get("synthetic"))
    plt.rcParams.update({"font.size": 9, "axes.grid": True, "grid.alpha": 0.25})
    title_note = f"{meta.get('source_kind')}/{meta.get('snapshot')} | cost {cfg['cost_bps_each_side']} bps/side"

    # 1) cumulative net-return curve from monthly holding-period returns
    if monthly_returns is not None and not monthly_returns.empty:
        samples = [s for s in ["dev", "holdout"] if s in set(monthly_returns["sample"])]
        fig, axes = plt.subplots(1, max(1, len(samples)), figsize=(13, 4.6), squeeze=False)
        for ax, sample in zip(axes[0], samples or ["smoke"]):
            m = monthly_returns.loc[monthly_returns["sample"] == sample]
            for sid in STRATEGY_ORDER:
                sub = m.loc[m["strategy_id"] == sid].sort_values("signal_date")
                if sub.empty:
                    continue
                nav = (1.0 + pd.to_numeric(sub["return"], errors="coerce").fillna(0)).cumprod()
                ax.plot(pd.to_datetime(sub["signal_date"]), nav, label=SHORT.get(sid, sid), lw=1.4)
            ax.set_title(f"{sample}: cumulative net return (holding periods)")
            ax.set_ylabel("growth of 1")
            ax.legend(fontsize=7, ncol=2)
        fig.suptitle(f"Net asset curves | {title_note}", fontsize=11)
        _watermark(fig, synthetic)
        fig.tight_layout(rect=(0, 0.04, 1, 0.96))
        fig.savefig(fig_dir / "nav.png", dpi=160)
        plt.close(fig)

    # 2) drawdown from daily close NAV
    if nav_daily is not None and not nav_daily.empty:
        samples = [s for s in ["dev", "holdout"] if s in set(nav_daily["sample"])]
        fig, axes = plt.subplots(1, max(1, len(samples)), figsize=(13, 4.2), squeeze=False)
        for ax, sample in zip(axes[0], samples or ["smoke"]):
            d = nav_daily.loc[nav_daily["sample"] == sample]
            for sid in ["A_equal_weight", "B_equal_score", "C_ridge", "D_lightgbm"]:
                sub = d.loc[d["strategy_id"] == sid].sort_values("date")
                if sub.empty:
                    continue
                nav = pd.to_numeric(sub["nav"], errors="coerce").ffill()
                peak = nav.cummax()
                dd = nav / peak - 1.0
                ax.plot(pd.to_datetime(sub["date"]), dd * 100, label=SHORT.get(sid, sid), lw=1.1)
            ax.set_title(f"{sample}: drawdown from daily close NAV (%)")
            ax.set_ylabel("%")
            ax.legend(fontsize=7)
        fig.suptitle(f"Drawdown | {title_note}", fontsize=11)
        _watermark(fig, synthetic)
        fig.tight_layout(rect=(0, 0.04, 1, 0.96))
        fig.savefig(fig_dir / "drawdown.png", dpi=160)
        plt.close(fig)

    # 3) IC series / mean bars
    if monthly_ic is not None and not monthly_ic.empty:
        _bar_ic(fig_dir / "ic.png", monthly_ic, synthetic)

    # 4) quintile averages
    if quintile is not None and not quintile.empty:
        samples = [s for s in ["dev", "holdout"] if s in set(quintile["sample"])]
        fig, axes = plt.subplots(1, max(1, len(samples)), figsize=(12, 4.2), squeeze=False)
        for ax, sample in zip(axes[0], samples or ["smoke"]):
            d = quintile.loc[quintile["sample"] == sample]
            models = [m for m in MODEL_ORDER if m in set(d["model_id"])]
            x = np.arange(5)
            width = 0.8 / max(1, len(models))
            for j, model in enumerate(models):
                dm = d.loc[d["model_id"] == model]
                vals = [pd.to_numeric(dm[f"q{i}"], errors="coerce").mean() for i in range(1, 6)]
                ax.bar(x + (j - (len(models) - 1) / 2) * width, vals, width=width * 0.9, label=MODEL_SHORT.get(model, model))
            ax.axhline(0, color="black", lw=0.8)
            ax.set_xticks(x, [f"Q{i}" for i in range(1, 6)])
            ax.set_title(f"{sample}: mean forward return by ex-ante quintile")
            ax.set_ylabel("mean forward return")
            ax.legend(fontsize=7)
        fig.suptitle(f"Quintile returns (diagnostic) | {title_note}", fontsize=11)
        _watermark(fig, synthetic)
        fig.tight_layout(rect=(0, 0.04, 1, 0.96))
        fig.savefig(fig_dir / "quintiles.png", dpi=160)
        plt.close(fig)

    # 5) cost/turnover diagnostic
    if summary is not None and not summary.empty and "mean_turnover_one_way" in summary.columns:
        fig, ax = plt.subplots(figsize=(12, 4.2))
        x = np.arange(len(summary))
        ax.bar(x, pd.to_numeric(summary["mean_turnover_one_way"], errors="coerce").fillna(0) * 100,
               color="#4c72b0")
        ax.set_xticks(x, [f"{r.sample}:{SHORT.get(r.strategy_id, r.strategy_id)}" for r in summary.itertuples()], rotation=30, ha="right", fontsize=7)
        ax.set_ylabel("mean one-way turnover per rebalance (%)")
        ax.set_title(f"Turnover and cost model | {title_note}")
        _watermark(fig, synthetic)
        fig.tight_layout(rect=(0, 0.06, 1, 1))
        fig.savefig(fig_dir / "costs.png", dpi=160)
        plt.close(fig)
