# QuantLab 多因子选股与组合优化

**合成数据研究项目。** 在相同股票池和交易规则下，比较 Ridge、LightGBM 与等权因子打分。研究分两步进行，先检验排序能力是否改善，再检验实际买入前 30 只股票后，组合能否获得更高的扣费后收益。

在 sim42 合成路径上，LightGBM 在开发期的排序表现优于 Ridge，扣费后收益优势未获确认。所有数值用于验证研究方法和回测实现，不能代表真实 A 股表现。

## 主要结果

下表列出 LightGBM 减 Ridge 的月均差及 95% 置信区间。按信号月配对，采用循环分块 Bootstrap，块长 6 个月，重采样 10,000 次。

| 合成样本 | Rank IC 差 | 扣费后收益差（百分点/月） |
| --- | ---: | ---: |
| 2020–2024 开发期，58 个持有期 | +0.0418 [0.0076, 0.0741] | +0.170 [−0.097, +0.426] |
| 2025 留出期，12 个持有期 | +0.0215 [−0.1302, 0.1733] | −0.111 [−1.547, +1.324] |

[查看月度配对统计](reports/tables/comparisons.csv) 和 [逐月账本](reports/tables/monthly_returns.csv)。留出期只有 12 个月，无法据此判断两种模型等效。

## 组合优化与信息时点

在相同的选股名单上，对最小方差组合比较 6 档换手惩罚。系数从 0 调至 4 时，剔除首次建仓的月均实际单边换手率从 **58.04% 降至 49.81%**。在单边费率假设为 5 bp 的情景下，累计模拟费用下降 **13.75%**。未来波动率没有随惩罚增强而持续下降。

![合成数据换手惩罚实验](reports/synthetic_v2_1/figures/p2_turnover_tradeoff.png)

旧版用次日开盘价反推信号日的持仓权重，受影响的结论已撤回。修订版使用信号日收盘时的账户持仓与已知价格。把下一交易日 SIM0034 的开盘价上调 3% 后，六档参数的当期目标权重和委托数量均保持不变，次日实际成交仍可变化。详见 [扰动检查表](reports/synthetic_v2_1/tables/p2_turnover_future_invariance.csv)。

## 快速运行

本地验证使用 Windows、PowerShell 和 Python 3.13。进入仓库根目录后，首次运行以下命令。依赖安装需要可用的软件包源，合成数据由本地生成。

```powershell
py -3.13 -m venv .venv
$py = '.\.venv\Scripts\python.exe'
& $py -m pip install -r requirements.lock
& $py -m quantlab fixture --config configs/demo.toml --snapshot sim42
& $py -m quantlab run --stage demo --config configs/demo.toml --source synthetic --snapshot sim42 --run-id demo-clean-01
& $py -m quantlab verify --run-id demo-clean-01
& $py -m streamlit run dashboard/app.py -- --run-id demo-clean-01
```

再次运行请使用未占用的 run ID，同步调整 verify 与页面参数。只想核对已提交的统计数字，可用 Python 标准库直接运行 `python check_results.py`，无需安装建模依赖。

## 代码导航

| 模块 | 实现 |
| --- | --- |
| 特征与预测 | [8 个量价因子](quantlab/research/features.py)，[预测与 Rank IC](quantlab/models/predict.py)，[演示配置](configs/demo.toml) |
| 回测与账户 | [交易时序](quantlab/backtest/engine.py)，[逐日账本](quantlab/backtest/ledger.py)，[费用](quantlab/backtest/fees.py) |
| 研究检验 | [配对差和分块抽样](quantlab/reporting/tables.py)，[最小方差与换手惩罚](scripts/p2_turnover_penalty.py) |
| 复现与验证 | [评估协议](docs/EVALUATION_PROTOCOL.md)，[测试](tests/)，[研究结果索引](reports/README.md) |

## 版本与限制

本仓库保存 v2.1.1 的工程源码、测试、配置和精选合成结果。完整工作区验收有条件通过，缓存校验仍有两类边界问题，详见 [版本说明](STATUS.md)。历史运行目录、全量实验原始记录、虚拟环境和个人求职文件不随仓库发布。依赖归档材料的测试可能跳过。

个人项目，研究问题、评价口径与验收要求由项目作者制定，使用 DeepSeek 和 Codex 辅助开发与复核。
