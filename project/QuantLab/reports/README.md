# 合成研究结果索引

本目录保留便于核查的报告与汇总表。时间标签是模拟日历，股票代码是合成标识。所有费用均为情景假设。

- [sim42 报告](research_report.md) 给出开发期和留出期的排名、净收益及不确定性。[模型配对统计](tables/comparisons.csv) 与 [月度账本](tables/monthly_returns.csv) 中的收益按小数记录。
- [多种子功效汇总](synthetic_v2/tables/v2_formal_power_summary.csv) 来自 100 个评价种子和 9 种条件。不同条件共用种子，900 条正式记录不能视为 900 个独立样本。参见 [口径勘误](../docs/SYNTHETIC_V2_PROTOCOL_ERRATUM.md)。
- [实际持仓版换手实验](synthetic_v2_1/tables/p2_turnover_lambda_summary.csv) 记录 6 档惩罚系数、换手率、费用与风险。[未来信息检查](synthetic_v2_1/tables/p2_turnover_future_invariance.csv) 记录各项扰动及容差。
- [数据要求](data_requirements.md) 说明为什么不能将本项目当作真实市场回测。

历史协议锁保留各自生成时的版本标识。部分原始研究文档和脚本提及作者本地的运行记录、路径与归档附件，这些材料未随源码快照一并发布。建议从仓库首页的合成演示开始。
