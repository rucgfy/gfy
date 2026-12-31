# QuantLab 实现接口契约（内部）

> 本契约补充 `AGENT_TASKBOOK_v2.md`，用于并行实现和后续 `verify`。所有日期除特别注明外均为 `pd.Timestamp`/`datetime64[ns]` 的**无时区日期**，表示 Asia/Shanghai 的交易日；`available_at`、`label_end` 为 `Asia/Shanghai` 时区感知时间。
> 配置是 `quantlab.config.load_config()` 返回的 dict。因子方向、成本、T+1、top_k 等一律从 config 读取，不硬编码第二套。

## 共享数据表

- `calendar`: `date`
- `members`: `symbol, in_date, out_date`（左闭右开；out_date 可 NaT）
- `bars`: `date, symbol, open, close, adj_open, adj_close, turnover, status, volume, is_st`（可额外 high/low）；status ∈ {normal, suspended}
- `security_rules`: `date, symbol, buy_min, buy_step, sell_step, limit_up, limit_down, has_limit, can_buy_open, can_sell_open`
- `events`: `event_id, symbol, type, record_date, effective_date, pay_date, cash_per_share, share_multiplier, settlement_price`；type ∈ {dividend, stock_bonus/split, delisting} 等
- `benchmark`: `date, close, index_code, return_type`
- `fundamentals`: `symbol, report_end, available_at, version, net_profit_ytd, equity, revenue_ytd, assets, liabilities, ocf_ytd`
- `exposures`: `date, symbol, industry, market_cap`
- `schedule`: `signal_date, entry_date, next_signal_date, next_entry_date`（后三者可附 `label_end`，但 labels 为准）
- `scores`: 至少 `signal_date, symbol, <factor>_pct（按 config.factors 顺序）..., score, score_rank`
- `targets`: `signal_date, symbol, rank, score, target_weight, model_id`
- `labels`: `signal_date, symbol, entry_date, label_end, forward_return, label_status`

## 模块 A：`quantlab/data/`（数据层）

写文件：`quantlab/data/__init__.py`, `fixture.py`, `providers.py`, `ingest.py`, `validate.py`, `calendar.py`, `tests/test_data_layer.py`。不要改其它文件。

1. `fixture.generate_fixture(config: dict, snapshot: str, root: Path | None = None) -> Path`
   - 用 `numpy.random.default_rng(config["seed"])`。
   - 日历：`config["warmup_start"]` 至 `config["data_end"]` 的**工作日**（明确合成，不是真实交易所日历）。
   - 证券：`SIM0001`–`SIM0064`；每期 60 只；每年 7 月首个模拟交易日轮换 4 只；被纳入前也保留行情。
   - 行情：正价格；共同冲击+独立冲击；`adj_open=open, adj_close=close`（合成主样本没有公司行为；公司行为由专门测试夹具覆盖）；turnover 为非负小数；正常 `status=normal`；`is_st=False`。正常行情价格不因未来收益构造选择信号。
   - 生成 `benchmark`（合成指数）、`exposures`、`security_rules`、`fundamentals`（例如年报的 `available_at` 晚于报告期；可含极少数更正版），`events.csv` 可写空表头（公司行为专门测试另建小夹具）。
   - 写出 `data/raw/synthetic/{snapshot}/` 下规范化 CSV（UTF-8），含 `_manifest.json`、`_data_dictionary.md`；返回目录。
   - `configs/demo.toml` 的数据边界：2014-01-01..2026-02-28；2020-2024 评估年与 2025 留出均需可用；2024-01-31 是一个交易日，walk-forward 需 2015–2018 训练数据。

2. `ingest.ingest_snapshot(source: str, snapshot: str, root: Path | None = None) -> dict`
   - 读 `data/raw/{source}/{snapshot}/*.csv`，调用 `validate.validate_tables`，写 `data/processed/{source}/{snapshot}/*.parquet`、`quality.json`、`manifest.json`（文件含输入/输出 SHA-256）。
   - 创建/更新 `data/database/research.duckdb`：对每张规范化表建同名 view（用绝对路径或相对项目根解析）。允许重复 ingest 覆盖自己的 processed 结果；不删除用户数据。
   - 返回 `{"tables":..., "quality":..., "snapshot_dir":...}`。

3. `ingest.load_snapshot(source: str, snapshot: str, date_cutoff: str | date | None = None, root: Path | None = None) -> dict[str, DataFrame]`
   - 缺 processed 时自动 ingest（如果是 synthetic 可先生成）。
   - `date_cutoff` 必须严格裁剪所有可能含未来信息的表：日历/行情/规则/暴露按 date，members 按 in_date（保留区间），events 按 effective_date/record_date <= cutoff，fundamentals 按 available_at <= cutoff，benchmark 按 date。返回全部规范化表。
   - 额外返回 `schema`/quality 不要求；只返回 dict 表。

4. `validate.validate_tables(tables: dict) -> dict`
   - 检查必需列、主键唯一、日期先后、证券代码字符串、正价格、`status`、`is_st`、区间成员不重叠、bar 日期在日历、复权价正、金额非负。重复主键/成员重叠/坏价格等是阻塞错误：抛 `quantlab.errors.DataValidationError`。
   - 返回可 JSON 序列化的 quality 汇总：检查项、行数、warning 数、reports/rejects 路径（如有）。不得静默去重/填零。
   - 允许 `members_monthly` 替代 intervals（若能简单支持）；v1 主用 members.csv。

5. `calendar.build_schedule(calendar, signal_start, signal_end, data_end=None) -> DataFrame`
   - 对 [signal_start, signal_end] 内每个月取该月最后一个交易日为 signal；entry 为下一交易日；next_signal 为下月最后交易日；next_entry 为 next_signal 的下一交易日；若所需的末日/下一交易日不存在（或超过 data_end），跳过该不完整月份并在日志/返回中可审计。
   - `signal_start/end` 可接受字符串或 date；返回日期列。
   - `calendar.universe_at(members, signal_date) -> list[str]`：左闭右开；检测重叠区间。
   - 需要能处理 `calendar` 只有到 2024-12-31 的情况（自动输出至 2024-10 月的最后一个可完整评估信号）。

## 模块 B：`quantlab/research/`（研究层）

写 `features.py`, `labels.py`, `factors.py`, `diagnostics.py`, `__init__.py`, `tests/test_research_layer.py`。不要改其它文件。

- `features.make_daily_features(bars, calendar, factors=None) -> DataFrame`：按 `symbol,date` 输出；严格窗口、`pct_change(fill_method=None)`、停牌/缺失不填补；`MOM20/MOM60/MOM120 = P_t/P_{t-N}-1`、`REV5=1-P_t/P_{t-5}`、`VOL20/60 = std(ddof=1)`、`TURN20/60 = 均值`；需要 N+1 个有效连续价格（VOL 需要 N 个连续有效日收益；TURN 需要 N 个有效换手）；保留 status/is_st。先全历史计算，后按信号日筛成员。
- `features.make_fundamentals(...)`（若时间允许；至少实现按 `available_at` 的 point-in-time 取数；可先做 EP/BP/SP/ROE 的 TTM 近似并披露版本；相关测试必须通过。不要为了它阻塞核心闭环）。
- `labels.build_labels(schedule, bars, events) -> DataFrame`：字段 `signal_date,symbol,entry_date,label_end,forward_return,label_status`。开→开 adj_open 收益。`label_end` 为退出日 09:30 Asia/Shanghai。若不满足，标记 `missing_entry` / `missing_exit`，不填 0。若有退市事件：仅在可核实 settlement_price 时计算，`label_end = max(exit 09:30, pay_date 15:00)`，`label_status="delisted_settlement"`；否则 `label_status="delisting_unresolved"` 且 forward_return NaN。**可评估/可训练状态为 `{"ok", "delisted_settlement"}`**；其余不进入训练/IC。
- `factors.score_cross_section(features, members, signal_date, config) -> (scores, targets, coverage)`：见任务书 4.2。`members` 可为 list/Series 或含 `symbol,in_date,out_date` 的 DataFrame。只用当日可用信息；排除 ST、非 normal、任一因子缺失。输出因子原始值、方向校正百分位列（列名 `<f>_pct`）、`score`、`score_rank`；`targets` 前 top_k（不足 min_names 时为空并标 `insufficient_universe`）；coverage dict。tie-break：score 降序、symbol 升序。
- `diagnostics.evaluate_signals(scores, labels) -> (monthly_ic, quintile_returns)`：对 `score`/`forward_return` 有效且可评估的全体股票，Pearson IC、Spearman Rank IC、n、Q1–Q5 均值；若 scores 有 `model_id` 按模型分组。少于 5 对或常数返回 NA。Q1 最低分，Q5 最高分，`q5_minus_q1`。分位组要用事前 score，并列稳定。返回列见任务书。
- 关键测试：MOM20=0.1、REV5≈0.0178571429；120 点前无 MOM120；重排行序一致；停牌/缺失处理；无未来收益参与打分；三只股票 RankIC=0.5；无效月份空 targets。

## 模块 C：`quantlab/models/`（模型与切分）

写 `splits.py`, `train.py`, `predict.py`, `__init__.py`, `tests/test_models_layer.py`。不要改其它文件。

- `splits.make_folds(labels, config, years=None) -> list[dict]`：默认评估年 `[2020,2021,2022,2023,2024]`。每折含 `test_year`, `train_years`, `val_year`, `fit_asof`（`Y-01-01 00:00 Asia/Shanghai`）, `train_keys`, `val_keys`, `test_keys`, `audit`。训练候选 Y−5..Y−2，验证 Y−1；仅有 `label_status=="ok"` 且 `label_end < fit_asof` 的标签进入 train/val。`test_keys` 为 test 年所有信号的可评分股票键（用于预测）。记录每折排除的未成熟标签数、月数、行数。
- `train.run_model_cv(score_panel, labels, folds, config) -> (predictions, model_trials, fold_audit)`：
  - `score_panel` 列 `signal_date,symbol,<f>_pct...`；模型只用 8 个 `<f>_pct`，不得用日期、symbol、未来收益。
  - Ridge：StandardScaler+Ridge，alpha ∈ `model_params.ridge_alphas`；LGBM：按 taskbook 参数（`n_estimators=100, learning_rate=0.05, random_state=42, n_jobs=1, deterministic=True, force_col_wise=True`, `num_leaves` ∈ `[7,15]`）。用验证期各月 Spearman Rank IC 算术平均选参，平局取列表靠前；无有效验证月则标不可评估。
  - 选参后用 train+val 中 `label_end < fit_asof` 的行重拟合一次，预测 test 年所有 score_panel 行（不依赖测试标签）。`predictions` 含 `model_id∈{ridge,lightgbm}`, `signal_date,symbol,score,training_cutoff`。`model_trials` 含每个候选及是否 selected、验证均 IC、月数。`fold_audit` 含计数。
  - 必须保证改变测试标签不会改变预测（测试将验证）。
- `predict.py` 可放少量 helper（例如 select top_k）；主入口名仍为 `run_model_cv`。
- 测试：purge 边界；测试标签扰动不影响预测；同样输入确定；alpha/leaf 选择；没有验证数据时正确报不可评估。

## 模块 D：`quantlab/portfolio/` + `quantlab/backtest/`（组合与账户）

写 `portfolio/weights.py`, `portfolio/orders.py`, `backtest/broker.py`, `backtest/ledger.py`, `backtest/engine.py`, `backtest/metrics.py`, 对应 `__init__.py`, `tests/test_backtest_layer.py`。不要改其它文件。以任务书第 6、9、10 节为准，以下为集成约定。

- `weights.make_weights(scores, pre_weights, history, mode, config) -> (weights_df, info)`：
  - 输入 scores 为某信号日 D 的预测/或其选出的 top_k；模式 `equal`, `inverse_vol`, `min_variance`；E1/E2 固定同一 D top_k 名单。
  - `history` 为日收益宽表（index=date, columns=symbol, 124+ 行，截至 signal 前）。E1 60 日、E2 120 日；E2 用 LedoitWolf + scipy SLSQP，约束 sum=1、0≤w≤cfg.max_weight；初值等权。失败/不足20只/历史不足→可行 False、保留旧仓或按规则回退，info 写 `fallback_reason`；不得违反约束。E1 5% cap 迭代再分配。
  - 返回字段至少 symbol,target_weight,eligible/feasible,fallback_reason。空名单不交易。
- `orders.plan_orders(targets, positions, close_prices, nav, rules)`：按 signal 收盘可知价格与原始手数规则；目标股数 floor 到合规单位；差量订单含 `symbol,side,requested_qty,target_qty,current_qty,priority,price_ref`；不读取次日开盘价。
- `broker.fill_orders(orders, market_open, state, fees)`：先卖后买；买单按 priority(分数) 降序、symbol 升序；检查停牌/开盘涨跌停（can_buy_open/can_sell_open）、T+1、股数/资金/费用预留；资金不足按规则缩量或拒单；未成部分撤销；返回 fills/rejects 与更新后 state。费用 `fees` 可以是 `{"cost_bps_each_side": 5.0}`；fill_price=open；成交额×bps；不得透支。支持 `sell` 先入现金再买。
- `ledger.LedgerState`（dataclass）包含 cash、positions、receivable、processed_events、entitlements、last_prices、stale_days 等；`apply_event(state,event)` 对股权登记/除权/派息/拆送/退市幂等处理（以 event_id 去重），`mark(state,prices)` 返回 cash/receivable/stock_value/equity/stale 信息；缺价沿用最后可靠价并增 stale_days，不能把持仓计 0。
- `engine.run_strategy(schedule, targets, market, config, strategy_id="strategy", initial_cash=None) -> dict`：逐日推进真实账本；参数 `schedule` 为评估所用信号（最后信号的 `next_entry_date` 是终止开盘）；`targets` 每信号目标权重，先卖后买；事件先处理；日终 mark；输出 `nav_daily, orders, trades, positions, cashflows, monthly_returns, terminal_open, open_equity_marks`。
  - 初始资金=config.initial_cash（或传入）；从首个 signal 收盘开始，在次日 entry open 建仓；每个信号按目标权重在次日开盘调仓；最后持有期到最后一个 `next_entry_date` 开盘估值后停止（不再调下一期）。
  - **收益口径**：每个 signal 的 net holding-period return = `W_end / W_start - 1`，`W_start` 是该 signal entry open 调仓前权益（首个=初始现金），`W_end` 是下一信号 entry open 调仓前权益（最后=终止开盘前权益）。这样扣费发生在期初；最终 58/12 个月可复利。输出 `monthly_returns` 含 signal_date,start_date,end_date,return,gross?、nav等。
  - `nav_daily` 为收盘 mark 序列（含 phase='close'），需含 `date, cash, receivable, stock_value, equity, nav, return, drawdown, fees, turnover`；首日从现金开始，含交易费用。`terminal_open` 单列最后 open 估值，不能和收盘当两天算收益。
  - 可买/可卖：配置与 security_rules；没有规则时保守默认仅在 open 非空且 status normal 时成交；`can_buy_open=False` 拒买、`can_sell_open=False` 拒卖。
  - `turnover` 单边 = (buy_notional+sell_notional)/(2*pre_trade_equity)；首次建仓单列。`fees` 只计实际成交。
  - 账户必须日度守恒 `cash+receivable+stock_value == equity`；无负现金、无卖空、不提前成交；对订单/成交/持仓都有记录。
- `metrics.py` 至少：`max_drawdown(nav)`, `annualized_volatility`, `sharpe_ratio`, `annualized_return`, `information_ratio`, `turnover_one_way`, `compute_summary(strategy_nav, benchmark_returns=None)`。测试：NAV [1,1.2,0.9,1.1] MDD=25%；零波动→Sharpe NA；sample std ddof=1；无风险利率按 `(1+annual_rf)^(1/252)-1`。
- 必须通过任务书 6.3 的确定性订单、停牌卖不出、现金不足、股数取整、费用、公司行为（100 股每股派0.2元，然后1拆2 -> 现金20元一次、股数200、拆股不创造收益）、19只/奇异协方差回退测试。
- 引擎/账本/费用/公司行为是核心；请优先保正确和对账，不要为了 demo 简化掉账本守恒。

## 集成约定

- 所有模块从 `quantlab.errors` 抛 `InputError` / `DataValidationError`；不要 `sys.exit`。
- 所有输出表主键显式列为列，不再依赖 index；按主键排序。
- 数据/模型的日期比较：日期列无时区；`label_end/available_at` 时区感知；cutoff 使用 Asia/Shanghai。
- 测试用 `pytest`，可在测试内自建小 DataFrame，不依赖已生成的 demo 结果；不要修改用户目录。运行 `python -m pytest -q tests/test_*layer.py`。
