# 真实数据需求与阻塞说明

> 当前等级：**S1 离线通过（synthetic sim42）**。真实研究分支尚未运行，不能声称 S2/S3。
> 2026-12-23 在 `QuantLab` 执行 `fetch --source auto --snapshot pilot01 --start 2023-06-01 --end 2024-03-05` 的结果：`status="unavailable"`，没有任何授权真实快照；没有用合成数据冒充真实数据（`fallback_to_synthetic_used=false`）。

## 为什么停在这里

1. 本机没有学校 Wind / CSMAR / RESSET / Tushare 的授权导出，也没有真实快照。
2. 公开数据源此前实测存在关键缺口：BaoStock 历史沪深 300 月频快照 8/132 个日期与公告源不一致；腾讯前复权收益在无公司行为期间也发生漂移；新浪前复权在试点区间可用，但不能据此确认 2015–2025 全区间、退市、停牌/ST/涨跌停和公司行为的完整性。
3. 任务书允许真实数据不足时交付 S1 离线全流程并明确阻塞；本交付选择不把未核验的真实数据装入主结果。

## 要升级到 S2/S3，需要哪些数据

把规范化 CSV 放在：

```text
data/raw/local/<snapshot>/          # 推荐；source=local
# 或 data/raw/real/<snapshot>/     # source=real
```

然后运行：

```powershell
# Run from the repository root.
.\.venv\Scripts\python.exe -m quantlab fetch --source auto --config configs/base.toml --start 2014-01-01 --end 2026-02-28 --snapshot hist01
```

### 必备（缺一项都不能做真实历史选股）

| 文件 | 字段 | 要求 |
|---|---|---|
| `calendar.csv` | `date` | 真实 A 股交易日历，2014-01-01 至 2026-02-28 至少覆盖；无周末/节假日；日期唯一 |
| `members.csv` | `symbol,in_date,out_date` | 沪深 300 历史有效名单；左闭右开；纳入/剔除按生效日；包含后来退出/退市/合并的股票；不能只用今天的成分 |
| `bars.csv` | `date,symbol,open,close,adj_open,adj_close,turnover,status,volume,is_st` | 未复权与含分红复权两套价格；状态 normal/suspended；换手率小数；覆盖入选前至少 120 个交易日；退市股保留历史 |

### 真实交易与会计必需

| 文件 | 字段 | 说明 |
|---|---|---|
| `security_rules.csv` | `date,symbol,buy_min,buy_step,sell_step,limit_up,limit_down,has_limit,can_buy_open,can_sell_open` | 实际申报单位、涨跌停价与开盘可交易性；不能用“统一 10%”替代 ST/科创/创业板/新股规则 |
| `events.csv` | `event_id,symbol,type,record_date,effective_date,pay_date,cash_per_share,share_multiplier,settlement_price` | 分红、送转、配股、退市结算；退市必须有可核实终值，不能默认最后收盘价 |
| `benchmark.csv` | `date,close,index_code,return_type` | 真实基准；H00300 为全收益，000300 为价格指数；若只有收盘，不能做开→开比较 |

### 可选（扩展现有主实验才会用）

| 文件 | 字段 | 说明 |
|---|---|---|
| `fundamentals.csv` | `symbol,report_end,available_at,version,net_profit_ytd,equity,revenue_ytd,assets,liabilities,ocf_ytd` | 必须有实际公告时间和历史版本（重述保留），否则不能做严格 PIT 的 EP/BP/ROE |
| `exposures.csv` | `date,symbol,industry,market_cap` | 当时已知的行业和总市值；用于暴露检查/中性化 |

## 最小真实分支路线

1. 先取得 **2014–2024-12-31 的历史快照**，运行 `run --stage dev`；`verify` 通过后 `freeze`。
2. 再取得 **2025-01-01 至 2026-02-28 的 test 快照**；用 `--history hist01 --freeze-id lock-01` 运行一次 final。不能重新下载覆盖历史或无记录地改历史。
3. 任何财务因子必须有 PIT 版本；本仓库的 `make_fundamentals` 已通过 PIT 测试，但不会用未核验真实财报结果。
4. 只有真实数据、历史成分、复权、停牌/涨跌停、公司行为、费用/成交约束和独立留出全部通过，才能把结果等级写成 S3。

## 当前真实分支能做什么

- `python -m quantlab fetch --source auto ...`：检查 `data/raw/local/`、`data/raw/real/`，返回缺失文件/缺口报告；**不会回退 synthetic**。
- `fetch` 当前是离线导入探测，不联网下载；公开源的在线适配器未接入。若你取得授权 CSV，先把它们放到上述目录，再运行 `fetch` 和相应 `run`。
- `run --source real --stage dev/final` 在本版本会明确报阻塞，不会把 synthetic 标成 real。

## 必须核对的数据质量清单

- 历史名单 132 个月末、300 只；用中证调整公告核对 2021-12-10、2022-12-09、2023-06-09、2024-06-14 等关键事件。
- 复权收益与“未复权价格 + 公司行为”逐事件核对；至少 10 个股息/送转/配股样本。
- `available_at <= signal_time` 逐行检查；抽查 5 条以上公告 PDF。
- 停牌、ST、涨停买不到、跌停卖不掉、退市清算、送转/分红入账各至少一个真实样本与对账证据。
- 不可因“只保留有完整收益的样本”删掉失败/缺失公司；所有排除都要记录原因。

> 更详细的第一阶段数据实测和来源审计记录已在第一阶段归档；本轮交付的 `STATUS.md` 说明为什么只到 S1。
