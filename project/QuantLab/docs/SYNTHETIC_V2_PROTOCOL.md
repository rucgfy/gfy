# QuantLab｜合成研究 v2 预注册协议（synthetic_v2_1.0）

> 状态：**正式评价前锁定**。本协议在运行正式评价种子 3101–3200 与独立参考种子 4001–4200 之前冻结；结果出来后不修改。所有数据均为合成数据，仅用于方法、统计工具与工程验证，不代表真实 A 股结论，也不构成任何真实数据 S2/S3 研究。

## 0. 本轮范围与不做什么

- 本轮只做合成数据研究；不申请、下载、购买、导入真实金融数据；不开发或解锁真实 `dev/final`；不接券商；不做实盘。
- 保留 v1（Phase 2）的预注册规则、原始记录与判定；v1 协议锁 `reports/phase2_protocol_lock.json` 不被改写。v1 原始结果继续作为历史核对基准。
- 正式等级仍为 `S1_offline`；没有任何真实收益目标，不把正收益作为验收标准。

## 1. 研究问题与相对 v1 的增量

1. **P1.1 弱信号检出能力**：在 58 个月、60 只候选池、K=30、5bp 下，当预测能力较弱（目标平均 Rank IC 约 0.01/0.02/0.03/0.05）时，预测层（IC）与经济层（净收益差）分别从哪一档开始较容易被检出？
2. **P1.2 Ridge 加交互项的公平对照**：在 P1.1 相同路径上保留 A/B/C/D，新增 C2（原 Ridge + 预指定动量×低波动交互特征），比较 C2−C、D−C2、D−C。C2 是**结构先验对照**，不能据此断言 Ridge 能自动发现未知交互。
3. **无信号基准与统计解释（P0.2）**：在共同无信号基准上报告方向性拒绝率、区间含零比例、以及独立参考种子均值敏感性；收益端点的零值拒绝率不自动称为第一类错误率。
4. **P0.3 缓存安全**：每个任务带可复查身份；只有身份、结构、日期唯一性、策略完整性与数值/账本恒等式全部通过才可跳过；旧 v1 记录不得作为 v2 缓存。

## 2. 种子、路径与配对设计

| 用途 | 种子 | 数量 | 说明 |
|---|---|---:|---|
| 历史 v1 | 42、501–503、1001–1100、2001–2050 | — | 仅作历史核对；新实验不得混入 |
| 试跑/强度标定 | 3001–3010 | 10 | 只用于冻结强度网格；不进入正式统计 |
| 正式评价 | 3101–3200 | 100 | 9 个条件（1 无信号 + 4 线性 + 4 非线性），共 900 条 |
| 独立参考（null） | 4001–4200 | 200 | 仅用于 null 目标均值与参考稳定性，不参与正式拒绝率分母 |

- 种子占用在锁定前已对仓库 `runs/`、`data/`、`freezes/` 与配置/文档做冲突检查；上述新范围未出现在历史文件名/文档中。
- 同一正式种子在 null/linear/nonlinear 条件间配对：它们共享同一 seed 的基础 sim42 价格路径；线性/非线性仅在同一路径上叠加预注册漂移。所有条件模型随机种子固定为 `42`，只改变数据种子；模型随机性不随条件变化。
- 参考种子 4001–4200 为独立空路径（null），其 A/B/C/D 结果在 seed 1001 核对中与 v1 逐月 IC/收益/费用/turnover 完全一致（最大绝对差 0.0）；因此同一参考批次也用于 v1 净收益端点的参考均值敏感性，并在报告中注明此等价性仅验证于核对种子。
- 每个正式种子和参考种子的原始记录保存在 `runs/synthetic_v2/` 独立运行目录；报告只使用通过完整性校验的记录。

## 3. 数据生成、强度与 C2 特征

### 3.1 DGP（沿用 v1 phase2_dgp，不改公式）

- 基准：sim42 合成市场（64 只模拟证券、每期 60 只活跃成员、8 个量价因子、2015–2024 信号、开发期 2020–2024 共 58 个成熟持有期、T+1 开盘执行、K=30、单边 5bp、初始资金 10,000,000 元、月度调仓）。
- 线性信号：在每个月末信号日，用截至该日收盘的可见价格/换手率构造 8 个方向校正百分位均值，再做截面标准化并截断 ±3，得到 `z_t`；之后持有期叠加月度对数漂移 `alpha_L * z_t`。
- 非线性信号：`z_t = Z(Z(mom_pct_mean) * Z(lowvol_pct_mean))`，在信号日收盘可见，之后叠加 `alpha_N * z_t`；`mom` 为 3 个动量窗口，`lowvol` 为 2 个波动率窗口（方向校正）。
- 漂移在持有期交易日上均匀累加，只作用于信号日之后；随后按新价格重建涨跌停规则与市值，其他表不变。生成器对全部 64 只模拟证券计算漂移；模型评分/交互特征只在当期活跃合格成员池（通常 60 只）计算；二者横截面范围差异作为 P1.2 已知限制报告。
- 无信号（null）：同基础价格路径，无任何植入选股信号。

### 3.2 强度标定（只在 pilot 3001–3010 上选择）

- 目标平均月 Rank IC：`{0.01, 0.02, 0.03, 0.05}`。标尺：线性场景用 C（Ridge）的平均月 Rank IC；非线性场景用 D（LightGBM）的平均月 Rank IC。
- Pilot 网格：线性 `[0.001, 0.0015, 0.002, 0.0025, 0.003, 0.004, 0.005, 0.006]`；非线性 `[0.003, 0.004, 0.005, 0.006, 0.008, 0.010, 0.012, 0.015]`；共 null + 16 个信号条件 × 10 种子 = 170 条 pilot 记录（独立于正式与参考种子）。
- 选择规则：对每个目标 IC，在 pilot 均值 IC 曲线上取相邻单调点做分段线性插值（若目标未被 bracket，则取最近网格点）；四舍五入到 3 位有效数字；若插值后重复则取最近未用网格点。规则与网格在查看任何正式种子之前写入协议；禁止用正式结果调参。
- 选定冻结强度（`alpha` 月对数漂移）：

| 场景 | 目标 IC | 选定 alpha | 标尺 |
|---|---:|---:|---|
| linear | 0.01 | 0.00144 | C 平均 Rank IC |
| linear | 0.02 | 0.00230 | C 平均 Rank IC |
| linear | 0.03 | 0.00303 | C 平均 Rank IC |
| linear | 0.05 | 0.00452 | C 平均 Rank IC |
| nonlinear | 0.01 | 0.00321 | D 平均 Rank IC |
| nonlinear | 0.02 | 0.00473 | D 平均 Rank IC |
| nonlinear | 0.03 | 0.00629 | D 平均 Rank IC |
| nonlinear | 0.05 | 0.00833 | D 平均 Rank IC |

- Pilot 证据：`runs/synthetic_v2/pilot_3001_3010_v1/`（170 条；run_manifest、raw 身份与校验）；`reports/synthetic_v2/tables/v2_pilot_condition_ic_means.csv`、`v2_pilot_strength_calibration.csv`。正式实验必须同时报告注入强度、实际平均 IC（正式种子）、D−C 平均差与不确定性；pilot 的插值目标不等于正式实际 IC。
- v1 强信号（线性 0.015、非线性 0.02，种子 1001–1100）仅作为历史功效参照，不与 v2 弱信号合并统计。

### 3.3 C2 交互特征（固定定义）

对每个信号日、当期评分面板合格股票池 `G`（`_score_panel` 输出行；通常 60 只活跃合格成员）：

1. `M_i = mean(MOM20_pct_i, MOM60_pct_i, MOM120_pct_i)`；`V_i = mean(VOL20_pct_i, VOL60_pct_i)`，其中百分位均由评分器先按 `raw * sign` 后做 average-rank percentile（VOL 的 sign=-1，故 V 高表示低波动）。
2. `z(x)_i = clip((x_i - mean_G(x)) / std_G(x, ddof=1), -3, +3)`；若有限值少于 2 个或 `std <= 1e-12`（零方差），整组 z=0；非有限值不参与 mean/std 且该行 z=0。
3. `INTERACTION_pct_i = z(z(M)_i * z(V)_i)`（同样 ddof=1、±3、零方差规则）。

只使用当时可见因子百分位；禁止使用生成器潜在漂移、未来收益或未来价格。C2 = 原 Ridge 在同一训练窗口、验证选参（alpha 网格 {0.1, 1.0, 10.0}）、相同 folds/purge、相同 Top30 等权与账本上的 9 特征模型。C2 标为**获得结构先验的对照**；其横截面为 60 合格池，而生成器漂移用 64 只，二者是高度相关但非恒等代理（pilot 诊断见 P1.2 报告）。

### 3.4 策略与模型

- 模型：B=8 因子等权打分；C=8 因子标准化 Ridge；D=8 因子 LightGBM（num_leaves 7/15，其余固定，random_state=42）；C2=8 因子 + INTERACTION 的 Ridge。
- 策略：A=同池等权；B/C/D/C2 各取预测前 30 名等权；所有策略共用同一逐日原始价格账本、同一费用/整手规则。
- 评价期：2020-01-31 至 2024-10-31 共 58 个信号月；只有 58 个成熟持有期进入统计。

## 4. 端点、原假设与多重性

### 4.1 端点清单

- IC 水平：`ic_B, ic_C, ic_D, ic_C2`（月均 Rank IC，先每种子 58 个月均值再跨种子等权）。
- IC 差：`ic_D_minus_C, ic_C2_minus_C, ic_D_minus_C2, ic_D_minus_B, ic_C_minus_B, ic_C2_minus_B`。
- 净收益差（扣费后月度持有期收益差，先每种子均值再跨种子）：`ret_B_minus_A, ret_C_minus_A, ret_D_minus_A, ret_D_minus_C, ret_C2_minus_C, ret_C2_minus_A, ret_D_minus_C2, ret_D_minus_B, ret_C_minus_B, ret_C2_minus_B`。
- 全部 20 个端点均报告；另报告各策略年化收益、年化波动、Sharpe、最大回撤、换手、费用、现金权重。

### 4.2 每个场景的主端点（预注册）

- **null**：`ic_D_minus_C`、`ret_D_minus_C`（v1 主对照复现）；`ic_C2_minus_C`、`ret_C2_minus_C`、`ic_D_minus_C2`、`ret_D_minus_C2`（新增 C2 的零值诊断）。
- **linear**：`ic_C`（线性标尺的预测层功效）；`ret_C_minus_A`（经济层功效）。
- **nonlinear**：`ic_D_minus_C`、`ret_D_minus_C`、`ret_D_minus_A`（预测层/经济层功效，沿用 v1 语义）。
- **C2 配对对比（P1.2，预注册）**：`ic_C2_minus_C, ret_C2_minus_C, ic_D_minus_C2, ret_D_minus_C2, ic_D_minus_C, ret_D_minus_C`，在所有 9 个条件报告。
- 其余端点为次要/探索性；不得用次要端点结果覆盖主端点结论，也不得因结果删减端点。

### 4.3 原假设与命名

- 在无信号 DGP 中，IC 差的生成期望为 0（两类模型在无信号下都应无预测力），可使用「零值拒绝率」并说明其原假设；即使如此，仍统一报告方向性分解与区间含零比例。
- 收益端点（扣费净收益差）在无信号市场中**不必**具有零均值：换手、最低佣金、现金闲置、整手取整等会使策略期望净收益不同。因此收益端点统一称为「零值拒绝率」（相对 0 的区间排除比例）与「区间含零比例」；除非参考均值区间证明目标非零，否则不得称为第一类错误率（FPR）。
- 「正拒绝率」= 95% 区间下界 > 0；「负拒绝率」= 上界 < 0；「双侧/零值拒绝率」= 二者之一；「区间含零比例」= 1 − 双侧拒绝率（两者互补，不是两份独立证据）。

### 4.4 多重性、功效阈值与报告规则

- 主端点与 C2 六项配对对比为预注册；其余为探索性。不对全部 20 个端点/9 个条件做族错误率调整，因为每个主对比对应不同研究问题；报告所有结果并明确标注主/次/探索。
- 功效/拒绝率：每个条件、端点给出有效种子数、正/负/双侧拒绝计数与比例、Wilson 95% 区间、蒙特卡洛标准误 `sqrt(p(1-p)/n)`、区间含零比例、平均 CI 宽度。
- 若报告「80% 检出率」阈值：必须同时注明是网格点估计还是 Wilson 区间下界；未达到就如实写未达到。不得把 100/100 写成未来必然检出；不得把任意方向显著都算成 D 胜出（非线性下的负向 D−C 等必须单独解释）。
- 次要证据：对每个条件/端点的种子级均值做跨种子 t 检验 95% CI 与双侧 p 值（100 个独立种子；仅作平均效应不确定性的补充，不替代每种子 block bootstrap 的拒绝率口径）。

## 5. 统计方法

- 主区间：月度序列 circular block bootstrap，块长 L=6，重复 10,000 次，取 2.5%/97.5% 分位；敏感性 L∈{1,3,12}。
- Bootstrap RNG 种子：`20263000 + data_seed`（每个块长重置同一随机数流），同一 seed/块长下各端点共享同一 bootstrap 抽样（common random numbers），与 v1 口径一致但使用新偏移避免复用 v1 随机流。
- 所有端点先按种子计算 58 个月均值与 bootstrap 区间，再跨种子等权汇总（100 种子）。
- 独立参考精度（null）：200 个参考种子（4001–4200）的种子级均值给出 target mean、Monte Carlo SE=`sd/sqrt(n_ref)`、95% t 区间。对每个评估种子的 95% block bootstrap 区间，报告：完整包含参考均值区间的比例、与参考均值区间相交的比例、包含参考点的比例。若参考均值 95% CI 半宽 > 平均评估 CI 半宽的 25%，记为「参考精度不足」，覆盖率标为「未确认」；这些比例只是基准不确定性敏感性范围，不是精确覆盖率。
- 缺失/无效处理：聚合前按协议核对场景、强度、种子集合、身份与结构；重复、缺失、混合版本或未登记结果被拒绝；最终报告只使用通过校验的记录。中断时允许输出明确标注 `partial=true` 的进度，不得当全量结果。

## 6. 缓存身份与断点续跑（P0.3）

每个任务身份字段至少包含：协议版本与协议 SHA-256、完整生效配置（含 canonical 哈希）、全局代码指纹、DGP 机制/版本、信号强度、数据种子、模型种子、策略集、模型集、样本期间与 58 个评估信号日期、K=30、min_names=30、费用模型与 5bp、交易单位 100/100/100、C2 特征定义。每条记录另存 `market_digest`、`score_panel_c2_digest` 与 `inputs_digest`；统计输出身份绑定所有输入 raw 文件 SHA-256、块长、重复次数、bootstrap 偏移、端点、主端点和种子集合。

- 跳过条件：身份完全一致 + schema/status 正确 + 4 模型 × 58 月 IC 完整且唯一 + 5 策略 × 58 月收益完整且唯一 + 数值有限 + 权益/费用/收益恒等式通过。
- 旧 v1 记录没有 identity：仅作为 v1 历史输入读取；不得自动当成 v2 缓存（v2 runner 会隔离并重算到新路径）。
- 损坏 JSON、缺月、策略缺失、身份不符（改强度/改费用/错种子/协议不一致/旧版本）时：原文件移入 `quarantine/` 保留字节，记录事件到 `cache_events.jsonl`，随后在新路径执行并写入新记录。
- 聚合前校验：`validate_aggregate` 拒绝重复、缺失、未登记（如 pilot 混入正式）、混合版本/协议/代码；`allow_partial` 仅用于显式 partial 输出。
- 正式与参考运行要求协议状态为 `locked_before_formal_evaluation`、协议锁文件与所有关键源码/配置哈希一致；不允许在锁后用不同代码运行正式/参考。

## 7. 判定与非声明

- 本协议不预设任何「D 更好」或正收益结论；线性场景下 D−C 负向、非线性下 C2 可能优于 D 等均按结果如实报告。
- 校准不是全局真理：只针对该 DGP、60 股池、K=30、5bp、58 月、模型随机种子 42；外推到其他池/成本/真实市场需新校准。
- 所有结论均标注「合成数据，仅用于方法与工程验证」。

## 8. 冻结与复现

- 协议文件：`configs/synthetic_v2.json`；本文件：`docs/SYNTHETIC_V2_PROTOCOL.md`；协议锁：`reports/synthetic_v2_protocol_lock.json`（副本 `freezes/synthetic_v2-protocol.json`）。锁文件记录协议 SHA-256、配置 SHA-256、全局代码指纹与关键源码/配置/测试/脚本文件 SHA-256。
- 正式运行命令（示例，使用新目录避免覆盖）：

```powershell
Set-Location -LiteralPath 'F:\量化\QuantLab'
.\.venv\Scripts\python.exe -m quantlab.experiments.synthetic_v2 run --suite formal --protocol configs/synthetic_v2.json --workers 14 --out runs/synthetic_v2/formal_3101_3200_v1
.\.venv\Scripts\python.exe -m quantlab.experiments.synthetic_v2 run --suite reference --protocol configs/synthetic_v2.json --workers 14 --out runs/synthetic_v2/reference_null_4001_4200_v1
.\.venv\Scripts\python.exe -m quantlab.experiments.synthetic_v2_analysis --out-dir runs/synthetic_v2/formal_3101_3200_v1 --protocol configs/synthetic_v2.json --suite formal --reference-dir runs/synthetic_v2/reference_null_4001_4200_v1 --prefix v2_formal
```

- 若需修改 DGP、强度、端点、块长、C2 定义或代码：必须新建协议版本与全新未用种子，不得覆盖本记录或旧锁。

## 9. Pilot 运行记录与身份说明

- Pilot 协议 `configs/synthetic_v2_pilot.json` 与 170 条 raw 位于 `runs/synthetic_v2/pilot_3001_3010_v1/`。所有 pilot raw 身份共享 `code_fingerprint=bd1d19ae…`（pilot 启动时捕获）；pilot 运行期间新增了其他 v2 模块、且 `interaction.py` 仅改过一句 docstring，数值路径未变。
- Pilot 第一次进度写入在 150/170 时被 Windows 文件占用打断（`run_status.json.tmp` 保留）；恢复运行对 170/170 条 raw 全部通过身份+结构+账本恒等式校验并跳过，未重算。初始 `run_manifest.json` 因启动瞬间的并发源码编辑而记录了不同的 manifest 指纹（`c5d572…`），此竞态已在 formal 前修复（manifest 使用任务 identity 的指纹）；原始 manifest 与恢复 manifest 均保留以供审计。
- 正式协议锁使用最终代码指纹（锁文件记录）；pilot 身份仅用于强度标定证据，不进入正式统计。

