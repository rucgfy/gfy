# 数据与复算

[返回研究首页](../README.md) · [报告](../report.pdf) · [交互图](../dashboard.html)

## 离线运行

需要 Python 3.10 或更高版本，仅使用标准库。从项目的 `analysis` 目录运行，保留默认的断言检查。所有输入均随仓库提供。

```sh
python check_games.py
python scope_verify.py
python margin_check.py
python dashboard_build.py
```

前两条只读数据，分别核验金币差与优势分属两队的结果、五路表现与英雄榜。第三条从逐局表计算 3 种分档及重抽区间，更新 `results/margin_bins.csv` 与 `results/margin_summary.csv`。第四条更新上一级的 `dashboard.html`。无需登录或联网。

### 核对报告第 4 页

1. 在 [games.csv](results/games.csv) 内对每局胜方计算团队净差率。公式为 `200 × (胜方金币 − 负方金币) / (胜方金币 + 负方金币)`，单位为百分数。保留负号。
2. 以打野的对位金币差正负分组。快照没有打野对位平局。将两种暗影目标计数差均为正的对局记为命中，分别统计每组命中率。不把两种龙的计数相加，也不把队伍击杀记为个人击杀。
3. 按 5%、10%、15% 切分成四档，边界归到更高一档。各档用该档总局数除以全部局数作为共同权重。两组各自计算加权命中率后相减。另两套界线为 4%、8%、12% 和 6%、12%、18%。若某档空缺，不得把命中率设为 0。
4. 每个赛期独立重抽整场系列赛，抽样次数与该赛期有效系列赛数相同，允许重复。每次重算共同权重。使用 Python 的 Random(20270101)，重复 5,000 次，取排序后下标 int(0.025 × n) 和 int(0.975 × n) 的值。各方案有效重抽次数见结果表。
5. 默认分档下，原始差 +17.27 个百分点，共同权重差 −0.82 个百分点，95% 百分位区间为 −8.29 至 +6.83 个百分点。团队经济本身包含打野经济，也可能受控龙影响。分档只用于检查构成差异，并未消除混杂或选择偏差。赛期、阵容、同队跨场相关等因素仍然存在。

### 17 张表

CSV 采用 UTF-8 BOM。除下表另有标记外，百分数按 0 至 100 量级记录。小局 ID 应作为文本读取。组别含重叠样本，请勿将“全部”和各赛期直接相加。

| 文件 | 记录单位与口径 |
| --- | --- |
| [coverage](results/coverage.csv) · [excluded](results/excluded.csv) | 每赛期覆盖和逐局剔除原因。双方分路各一人方可入样。替代口径仅要求两队各有唯一打野。 |
| [games](results/games.csv) | 1,534 个小局，每行按胜方减负方列出五路经济、团队总差及两种暗影目标差。 |
| [role_inputs](results/role_inputs.csv) | 3,068 个队局，每行含各路金币、对英雄伤害、承受英雄伤害、参与击杀数，另含全队击杀及技能、MVP 所属位置。仅存复核所需字段。 |
| [roles](results/roles.csv) | 队内占比按队局等权平均，经济差权重用累计差额相除。参团率用个人击杀加助攻除以全队击杀，剔除 86 个零击杀队局。队内第一含并列。只有 1,526 局有胜方 MVP 标记。 |
| [split](results/split.csv) | 打野与另一路对位优势分属两队的交叉统计。经济接近采用团队净差率绝对值不高于 5%，与有符号分档不同。 |
| [objectives](results/objectives.csv) | 惩击来自技能名。暗影目标使用团队字段 kill_dark_tyrant_num 和 kill_shadow_dragon_num。 |
| [margin_bins](results/margin_bins.csv) · [margin_summary](results/margin_summary.csv) | 各档命中、分母、共同权重（0 到 1）和重抽结果。率以百分数记，差值和区间用百分点。 |
| [jungle_heroes](results/jungle_heroes.csv) · [length](results/length.csv) | 战报标注打野的英雄分组、按 15 和 20 分钟划分的对局分组。组间差异不能视为单场成长。 |
| [leave_one](results/leave_one.csv) · [interval](results/interval.csv) | 每次剔除一场系列赛后的五路结果，以及按赛期重抽系列赛的打野减发育路经济差权重区间。 |
| [peak_inputs](results/peak_inputs.csv) | 3 个查询日期共 405 条英雄聚合记录。输入参团率、输出比、承伤比为 0 到 1 的比例，登场率为百分数。 |
| [peak](results/peak.csv) · [peak_coverage](results/peak_coverage.csv) · [sensitivity](results/sensitivity.csv) | 主口径按登场率加权单标签英雄。另比较首标签、平分标签和单标签英雄等权。覆盖率是登场率之和的覆盖比例。 |

## 原始公开来源与重新采集

- [腾讯赛程示例](https://prod.comp.smoba.qq.com/leaguesite/matches/open?league_id=20260005) · [单局战报示例](https://prod.comp.smoba.qq.com/leaguesite/battle/open?battle_id=434127376_12_1798789086) · [S46 正式服公告](https://pvp.qq.com/web201706/newsdetail.shtml?tid=814038)
- [第三方天元之弈数据站](https://tianyuanzhiyi.com/heroes) · [QQ 巅峰千强查询示例](https://tianyuanzhiyi.com/api/herostats?date=2026-12-31&gameMode=5)

按北京时间截至 2027 年 1 月 1 日筛选已结束的系列赛。沿用战报分路标记，无法追踪局中换线。三份英雄榜查询日期为 2026 年 12 月 29、30、31 日，数据库更新时间均在北京时间 2027 年 1 月 1 日。实际纳入玩家数、对局量、分路和各指标滚动窗口不详。两类数据均不能替代普通排位逐局记录。

若需从公开接口重新生成，请使用独立工作副本。网络请求会下载约 1,655 份战报，接口可能变动。依次执行以下命令，然后执行上面的四条离线命令。若输入表已存在，请在仅包含脚本的新目录里执行，避免重建的输入与旧表混用。

```sh
python more_collect.py
python jungle_analysis.py
python rank_study.py
python scope_verify.py --extract .
```

原始响应仅缓存在本地 `sources/` 和 `ranksearch/`。仓库只提供精简输入、派生表和脚本。离线核验可验证内部数据一致性，不能认证原始来源或修正抽样偏差。
