# QuantLab 研究报告｜run `demo-clean-01`

> **等级/阶段：S1_offline｜数据：synthetic/sim42｜生成阶段：demo**

> **模拟数据警告：本报告由合成数据 `sim42` 生成，仅验证工程、会计与统计实现，不能作为真实市场、真实选股能力或简历业绩证据。**


运行时间（UTC）：2026-12-23T15:15:11+00:00 → 2026-12-23T15:17:02+00:00  
数据截止：2026-02-28；有效信号数：130；评估持有期：70


## 0. 先看结论（限制在本次运行）

本报告不把 Rank IC、毛收益和扣费收益混为一谈。下面逐层给出：


### dev

- 预测层：D−C 月均 Rank IC 差：均值 +0.041794，95% block bootstrap CI [+0.007623, +0.074062]（不含 0，为正）。
- 经济层：D−C 月均扣费后收益差（同账户、同一持有期）：均值 +0.001704，95% block bootstrap CI [-0.000968, +0.004260]（跨 0，不能据此宣称改善或伤害）。
- 判定：排序能力有统计可辨的改善，但扣费后经济结果未能区分于 0／为负——未转化为可确认的经济收益。

### holdout

- 预测层：D−C 月均 Rank IC 差：均值 +0.021544，95% block bootstrap CI [-0.130249, +0.173336]（跨 0，不能据此宣称改善或伤害）。
- 经济层：D−C 月均扣费后收益差（同账户、同一持有期）：均值 -0.001112，95% block bootstrap CI [-0.015467, +0.013243]（跨 0，不能据此宣称改善或伤害）。
- 判定：当前实验未发现 D 相对 C 的一致改善（以区间是否排除 0 为准，而非只看点估计）。

> 说明：上述“判定”只是预注册判定表的机械应用；2025 只有 12 个持有期，不能单独作为显著性或可推广性的证明。


## 1. 预测能力（预测层）

| sample | model_id | n_months | mean_rank_ic | std_rank_ic | icir | hit_rate | mean_q5_minus_q1 |
|---|---|---|---|---|---|---|---|
| dev | equal_score | 58 | -0.0167 | 0.1220 | -0.1365 | 0.4310 | -0.0051 |
| dev | lightgbm | 58 | 0.0393 | 0.1445 | 0.2718 | 0.6207 | 0.0096 |
| dev | ridge | 58 | -0.0025 | 0.1284 | -0.0195 | 0.5172 | -0.0036 |
| holdout | equal_score | 12 | -0.0350 | 0.1274 | -0.2749 | 0.3333 | -0.0152 |
| holdout | lightgbm | 12 | 0.0408 | 0.1036 | 0.3939 | 0.6667 | 0.0096 |
| holdout | ridge | 12 | 0.0192 | 0.1799 | 0.1070 | 0.5833 | -0.0020 |


- `Mean RankIC` 为月均 Spearman；`ICIR` 是月均/月标准差，不年化；`hit_rate` 为 RankIC>0 的月份比例。


## 2. 经济表现（经济层与风险）

| sample | strategy_id | n_months | mean_monthly_return | total_return | annualized_return | annualized_volatility | sharpe_ratio | max_drawdown | information_ratio | mean_turnover_one_way |
|---|---|---|---|---|---|---|---|---|---|---|
| dev | A_equal_weight | 58 | 1.64% | 143.28% | 20.19% | 15.62% | 1.22 | 21.97% | NA | 4.45% |
| dev | B_equal_score | 58 | 1.57% | 133.78% | 19.21% | 15.99% | 1.15 | 22.25% | -0.22 | 29.37% |
| dev | C_ridge | 58 | 1.70% | 151.11% | 20.98% | 15.92% | 1.24 | 21.19% | 0.19 | 50.73% |
| dev | D_lightgbm | 58 | 1.87% | 177.94% | 23.55% | 16.04% | 1.36 | 20.04% | 0.81 | 49.98% |
| dev | E1_inverse_vol | 58 | 1.86% | 176.47% | 23.42% | 16.04% | 1.36 | 20.34% | 0.77 | 50.62% |
| dev | E2_min_variance | 58 | 2.03% | 204.90% | 25.94% | 16.38% | 1.45 | 18.77% | 1.06 | 57.90% |
| holdout | A_equal_weight | 12 | 2.38% | 31.07% | 31.07% | 14.84% | 1.87 | 9.86% | NA | 7.56% |
| holdout | B_equal_score | 12 | 2.08% | 26.57% | 26.57% | 15.22% | 1.61 | 10.75% | -0.96 | 29.87% |
| holdout | C_ridge | 12 | 2.57% | 34.06% | 34.06% | 15.38% | 1.94 | 8.81% | 0.58 | 44.85% |
| holdout | D_lightgbm | 12 | 2.46% | 32.31% | 32.31% | 15.41% | 1.86 | 9.12% | 0.28 | 50.15% |
| holdout | E1_inverse_vol | 12 | 2.46% | 32.38% | 32.38% | 15.44% | 1.86 | 9.08% | 0.29 | 50.62% |
| holdout | E2_min_variance | 12 | 2.46% | 32.25% | 32.25% | 15.65% | 1.84 | 9.39% | 0.23 | 55.33% |


- 年化收益由持有期月度净收益几何折算；年化波动、Sharpe、最大回撤取自日度收盘 NAV；`information_ratio` 为相对同池等权 A 的日主动收益。`annual_rf` 见配置（默认 0）。

- 费用为配置的单边 bps 情景，不是实际券商费率；不应把 5bp 称为“真实税费”。


## 3. 头部选股诊断（不是主指标）

| sample | model_id | precision_at_30 | top30_gross_return | top30_excess_vs_A | top30_net_return | top30_net_excess_vs_A | top30_turnover | score_gap_30_31 |
|---|---|---|---|---|---|---|---|---|
| dev | equal_score | 49.540% | 1.608% | -0.046% | 1.570% | -0.067% | 27.544% | 0.00528 |
| dev | lightgbm | 52.299% | 1.929% | 0.275% | 1.872% | 0.235% | 48.129% | 0.00028 |
| dev | ridge | 50.460% | 1.760% | 0.106% | 1.702% | 0.064% | 48.363% | 0.00018 |
| holdout | equal_score | 48.889% | 2.119% | -0.295% | 2.077% | -0.307% | 26.667% | 0.00868 |
| holdout | lightgbm | 51.944% | 2.524% | 0.110% | 2.460% | 0.076% | 48.788% | 0.00008 |
| holdout | ridge | 51.667% | 2.624% | 0.210% | 2.571% | 0.187% | 42.727% | 0.00012 |


- `precision_at_30` 是预测 Top30 与事后实际 Top30 的交集/30；随机参考约为 30/N。它不是收益，也不替代扣费后主指标。

- `top30_turnover` 为预测名单的单边集合换手；首个调仓期不计算换手。`top30_net_return` 来自同一信号的实际回测月度净收益（B/C/D 对应同一模型）。


## 4. 主要对照与不确定性

| sample | layer | comparison | n_months | mean_diff | ci_low | ci_high | win_rate | t_stat |
|---|---|---|---|---|---|---|---|---|
| dev | ranking | lightgbm_minus_ridge | 58 | 0.041794 | 0.007623 | 0.074062 | 0.620690 | 1.81 |
| dev | ranking | lightgbm_minus_equal_score | 58 | 0.055937 | 0.010616 | 0.102096 | 0.689655 | 2.02 |
| dev | ranking | ridge_minus_equal_score | 58 | 0.014143 | -0.033758 | 0.059691 | 0.603448 | 0.51 |
| dev | economic | lightgbm_minus_ridge | 58 | 0.001704 | -0.000968 | 0.004260 | 0.551724 | 0.97 |
| dev | economic | lightgbm_minus_equal_score | 58 | 0.003017 | -0.001258 | 0.006918 | 0.586207 | 1.41 |
| dev | economic | ridge_minus_equal_score | 58 | 0.001313 | -0.003233 | 0.005833 | 0.586207 | 0.63 |
| dev | economic | lightgbm_minus_A_equal_weight | 58 | 0.002346 | 0.000208 | 0.004540 | 0.551724 | 1.71 |
| dev | economic | equal_score_minus_A_equal_weight | 58 | -0.000671 | -0.002987 | 0.002114 | 0.413793 | -0.53 |
| holdout | ranking | lightgbm_minus_ridge | 12 | 0.021544 | -0.130249 | 0.173336 | 0.333333 | 0.32 |
| holdout | ranking | lightgbm_minus_equal_score | 12 | 0.075806 | 0.048145 | 0.103467 | 0.750000 | 2.13 |
| holdout | ranking | ridge_minus_equal_score | 12 | 0.054262 | -0.091451 | 0.199975 | 0.750000 | 0.77 |
| holdout | economic | lightgbm_minus_ridge | 12 | -0.001112 | -0.015467 | 0.013243 | 0.416667 | -0.17 |
| holdout | economic | lightgbm_minus_equal_score | 12 | 0.003831 | -0.005700 | 0.013362 | 0.666667 | 0.87 |
| holdout | economic | ridge_minus_equal_score | 12 | 0.004943 | -0.001827 | 0.011714 | 0.666667 | 1.09 |
| holdout | economic | lightgbm_minus_A_equal_weight | 12 | 0.000760 | -0.006666 | 0.008186 | 0.500000 | 0.20 |
| holdout | economic | equal_score_minus_A_equal_weight | 12 | -0.003071 | -0.006645 | 0.000504 | 0.416667 | -1.12 |


- 区间为月度序列的 circular block bootstrap（块长 6，10,000 次，固定种子 42）；独立单位主要是月份，不是股票×月记录数。

- 主对照 D−C 已预注册；其余为二级/探索性，不用于改写主结论。


### 4.1 开发期成本压力（同一目标、同一引擎重跑，不是从毛收益近似减去费用）

| sample | bps | strategy_id | mean_monthly_return | annualized_return | annualized_volatility | sharpe_ratio | max_drawdown | mean_turnover_one_way |
|---|---|---|---|---|---|---|---|---|
| dev | 0.0000 | B_equal_score | 1.60% | 19.62% | 16.00% | 1.17 | 22.06% | 29.38% |
| dev | 0.0000 | C_ridge | 1.75% | 21.72% | 15.92% | 1.28 | 20.86% | 50.73% |
| dev | 0.0000 | D_lightgbm | 1.92% | 24.26% | 16.04% | 1.40 | 19.76% | 49.97% |
| dev | 5.0000 | B_equal_score | 1.57% | 19.21% | 15.99% | 1.15 | 22.25% | 29.37% |
| dev | 5.0000 | C_ridge | 1.70% | 20.98% | 15.92% | 1.24 | 21.19% | 50.73% |
| dev | 5.0000 | D_lightgbm | 1.87% | 23.55% | 16.04% | 1.36 | 20.04% | 49.98% |
| dev | 10.0000 | B_equal_score | 1.54% | 18.79% | 16.00% | 1.13 | 22.43% | 29.39% |
| dev | 10.0000 | C_ridge | 1.65% | 20.25% | 15.93% | 1.20 | 21.50% | 50.72% |
| dev | 10.0000 | D_lightgbm | 1.82% | 22.81% | 16.05% | 1.33 | 20.31% | 49.98% |
| dev | 20.0000 | B_equal_score | 1.48% | 17.96% | 16.01% | 1.08 | 22.81% | 29.39% |
| dev | 20.0000 | C_ridge | 1.55% | 18.80% | 15.94% | 1.13 | 22.12% | 50.73% |
| dev | 20.0000 | D_lightgbm | 1.72% | 21.36% | 16.06% | 1.25 | 20.88% | 49.98% |
| dev | 30.0000 | B_equal_score | 1.42% | 17.12% | 16.02% | 1.04 | 23.19% | 29.40% |
| dev | 30.0000 | C_ridge | 1.44% | 17.35% | 15.96% | 1.05 | 22.74% | 50.70% |
| dev | 30.0000 | D_lightgbm | 1.62% | 19.93% | 16.08% | 1.18 | 21.40% | 49.97% |
| dev | 50.0000 | B_equal_score | 1.31% | 15.51% | 16.05% | 0.96 | 23.91% | 29.40% |
| dev | 50.0000 | C_ridge | 1.24% | 14.51% | 16.02% | 0.90 | 23.96% | 50.64% |
| dev | 50.0000 | D_lightgbm | 1.42% | 17.12% | 16.13% | 1.04 | 22.58% | 49.91% |


- 成本压力只在开发期、只对 B/C/D 重跑；E1/E2 的优化过程未在压力下重算，不能把该表当作全策略成本敏感性。

- 5bp 是情景；若在此情景下优势消失，不能声称可交易价值。


## 5. 切分、purge 与评估边界

| sample | test_year | fit_asof | validation_start | train_rows_used | val_rows_used | refit_rows | train_max_label_end | val_max_label_end | test_score_months | prediction_rows | ridge_alpha | lightgbm_num_leaves |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| dev | 2020 | 2020-01-01 00:00:00+08:00 | 2019-01-01 00:00:00+08:00 | 2760 | 600 | 3360 | 2018-12-03 09:30:00+08:00 | 2019-12-02 09:30:00+08:00 | 12 | 1440 | 10.0000 | 7 |
| dev | 2021 | 2021-01-01 00:00:00+08:00 | 2020-01-01 00:00:00+08:00 | 2760 | 600 | 3360 | 2019-12-02 09:30:00+08:00 | 2020-12-01 09:30:00+08:00 | 12 | 1440 | 10.0000 | 7 |
| dev | 2022 | 2022-01-01 00:00:00+08:00 | 2021-01-01 00:00:00+08:00 | 2760 | 600 | 3360 | 2020-12-01 09:30:00+08:00 | 2021-12-01 09:30:00+08:00 | 12 | 1440 | 10.0000 | 15 |
| dev | 2023 | 2023-01-01 00:00:00+08:00 | 2022-01-01 00:00:00+08:00 | 2760 | 600 | 3360 | 2021-12-01 09:30:00+08:00 | 2022-12-01 09:30:00+08:00 | 12 | 1440 | 10.0000 | 7 |
| dev | 2024 | 2024-01-01 00:00:00+08:00 | 2023-01-01 00:00:00+08:00 | 2760 | 600 | 3360 | 2022-12-01 09:30:00+08:00 | 2023-12-01 09:30:00+08:00 | 10 | 1200 | 1.0000 | 15 |
| holdout | 2025 | 2025-01-01 00:00:00+08:00 | 2024-01-01 00:00:00+08:00 | 2760 | 600 | 3360 | 2023-12-01 09:30:00+08:00 | 2024-12-02 09:30:00+08:00 | 12 | 1440 | 0.1000 | 7 |


- 训练仅保留 `label_end < validation_start`；验证仅保留 `label_end < fit_asof`；测试期预测不依赖测试标签。未知/未成熟/交叠标签分别计数，不混为“缺失”。


被开发期截止剔除的信号：

| sample | signal_date | reason | label_end_date |
|---|---|---|---|
| dev | 2024-11-29 00:00:00 | label_not_matured_by_dev_end | 2025-01-01 00:00:00 |
| dev | 2024-12-31 00:00:00 | label_not_matured_by_dev_end | 2025-02-03 00:00:00 |


2024-11 与 2024-12 的持有期标签在 2024-12-31 尚未兑现，故 2020–2024 主评估是 58 个月（2024 为 10 个月）。2025 留出另起账户，共 12 个月。


## 6. 最差月份（诊断，不用于事后调参）

- dev D−C 最差三个月：2020-01-31 -3.02%；2020-09-30 -2.51%；2022-10-31 -2.41%。
- dev D−A 最差三个月：2021-03-31 -2.54%；2023-07-31 -2.16%；2020-09-30 -1.93%。
- holdout D−C 最差三个月：2025-04-30 -3.78%；2025-05-30 -2.05%；2025-07-31 -2.05%。
- holdout D−A 最差三个月：2025-04-30 -2.91%；2025-05-30 -0.63%；2025-07-31 -0.63%。

## 7. 试验记录与失败/限制

| experiment_id | description | scenario_id | status | exploratory |
|---|---|---|---|---|
| base | primary base-cost strategies | base | run | False |
| cost_stress | 0/5/10/20/30/50 bp one-way cost stress for B/C/D | cost | run | True |
| top_k_stress | K=30/50/100 | topk | not_run | True |
| quarterly | quarterly rebalance | freq | not_run | True |



- 超参数只用验证期月均 Rank IC 选择；因此经济结果为“按 IC 选参的模型”的结果；不是按收益选参。

- 年化收益基于持有期月度收益，Sharpe/波动/回撤基于日度收盘 NAV；终止开盘估值独立记录，不与收盘序列混算。

- 全收益指数在本项目当前真实数据源中只有收盘价，不能用于开→开比较；本 demo 不声称相对真实指数超额。

- demo 的合成主样本没有公司行为/停牌/涨跌停命中；这些路径由专门测试夹具覆盖，不能由此声称真实市场事件统计覆盖完全。

- 5bp 为情景假设；真实券商佣金、最低 5 元、印花税、过户费和滑点尚未按日期接入真实分支。

- 财务因子扩展没有进入主模型；PIT 财报可用性由测试与 `make_fundamentals` 单独覆盖。

- 2025 留出期只有 12 个月持有期，只能作方向性检查，不能单独证明显著或可推广。


## 8. 复现与证据文件

```powershell

# Run from the repository root.

.\.venv\Scripts\python.exe -m pytest -q tests

.\.venv\Scripts\python.exe -m quantlab verify --run-id demo-clean-01

```

- `audit/`：schedule、coverage、fold_audit、model_trials、strategy_targets、weight_audit、experiment_log。

- `research/`：features、scores、labels、predictions、monthly_ic、quintile_returns。

- `ledger/`：orders、trades、positions、cashflows、nav_daily、open_equity_marks、terminal_open。

- `metrics/`：summary、monthly_returns、annual_returns、comparisons、top30_metrics、stress、excluded_periods。

- `manifest.json`、`config.json`、`config.toml`、`verification.json`：输入/输出散列、配置、校验记录。

