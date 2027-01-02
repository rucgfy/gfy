# DSGPT Studio · v0.2.0

Windows 本地编程协作工作台。Codex 负责规划与复审，DeepSeek 生成代码，使用者核对差异后决定是否写入项目。

工作台使用 Python 标准库、本地网页和 SQLite。可单独打开，也可以通过 MCP 从 Codex 创建任务。项目包含两轮可复跑的对照实验，比较独立开发与协作开发的正确性、耗时和模型用量。

![DSGPT Studio 的待写入任务、按需复审提示与分阶段用量记录](docs/studio.png)

图中使用固定的演示回复和模拟用量，展示检查通过后的补审入口。真实实验数据见下方的对照实验报告。

## 一次任务如何完成

1. 指定项目目录、目标和允许读写的文件，检查范围后确认执行。
2. Codex 给出方案和验收条件，DeepSeek 在独立会话中返回候选文件。
3. 工作台检查文件范围、语法和选定的 Python 测试。根据复审策略和检查结果返工、暂停或暂存。
4. 在「任务详情」查看记录，在「预览写入」核对差异。点击「确认保存到项目」才会改动目标文件。

写入前会核对原文件是否发生变化，并备份被替换的文件。多文件写入没有事务保证，建议先用有版本控制的测试项目体验。

## 什么时候可以省下一次复审

| 设置 | Codex 参与方式 | 推荐场景 |
|---|---|---|
| 每轮复审（默认） | 规划并逐轮复审 | 金额计算、权限、数据处理、跨模块修改 |
| 按需复审 | 仍由 Codex 规划。仅在下列条件全满足时跳过首轮复审 | 低风险的 Python 小改动，已有可信的自动测试 |

- 首轮仅修改一个已有的 Python 文件，DeepSeek 未提出阻塞问题。
- 启用单元测试，选定的每个受保护 `test_*.py` 文件至少提供一项测试。全部用例通过，没有跳过或预期失败。
- 测试运行期间观察到调用修改文件中的函数。此信号不能保证修改的每行代码或每个业务边界都已覆盖。

跳过复审时任务页和写入预览会给出提示。「补做 Codex 复审」只请求 Codex 检查当前暂存版本，消耗一次复审额度，保留已有差异。要求返工或补充信息时任务暂停，不会自动调用 DeepSeek。若检查未通过，即使模型批准也不能写入。

「用量明细」按轮次列出规划、实现、测试和复审耗时，两侧 token、复审原因和 DeepSeek 参考费用。仅计已收到的回执，旧任务不会补造分项数据。旧版任务继续使用每轮复审。

## 启动

在 Windows x64 安装 Python 3.13（含 Tk）、Codex CLI 和 DeepSeek Harness 桌面版。使用自己的账号分别登录 Codex CLI 与 DeepSeek Harness。若需检查 JavaScript 语法，请安装 Node.js。

在本目录打开 PowerShell。工作台尝试从 PATH 和常见安装位置查找程序。如果未找到，请先按实际情况设置下面的环境变量，路径仅为示例。

```powershell
$env:DSGPT_HARNESS_DIR = 'C:\Apps\DeepSeek Harness'
$env:DSGPT_CODEX_EXE = 'C:\Tools\codex.exe'
```

`DSGPT_HARNESS_DIR` 应指向包含 `DeepSeek Harness.exe` 的目录。适配器依赖此桌面版随附的 CLI 和配置格式，版本升级可能需要调整。Codex 需要支持 `exec`、结构化输出和 Windows 只读沙箱。

```powershell
python -X utf8 desktop.py
```

启动后自动打开本地窗口。服务仅监听 `127.0.0.1:38671`。窗口失效时重新运行启动命令。仓库提供可选启动器源码 `Launcher.cs`，未分发编译后的 exe。

点击「填入示例」体验为 `clamp` 增加可选上下界。原有测试只验证旧接口，建议自行补充新边界用例或使用每轮复审。确认执行会消耗模型额度。

## 从 Codex 发起任务（可选）

在本目录执行以下命令注册 MCP 服务。移动目录后需要更新脚本路径。

```powershell
$python = (Get-Command python.exe).Source
$server = (Resolve-Path .\mcp_server.py).Path
codex mcp add dsgpt-studio -- $python -X utf8 $server
codex mcp get dsgpt-studio
```

`dsgpt_dispatch` 创建草稿，`dsgpt_list` 和 `dsgpt_status` 查询任务，`dsgpt_guide` 提交建议，`dsgpt_pause` 请求暂停。草稿需在桌面确认，MCP 接口不提供直接写回操作。

派单时可传 `review_mode`，取值为 `always`（默认）或 `on_demand`。按需复审还要开启 `unit` 并选入已有测试，否则仍会复审。通过 `dsgpt_status` 可读取常规任务的 `review_state`、`review_reason`、`test_result` 和 `stages`。

## 隐私和使用边界

- 任务目标、选定文件、相关反馈和测试结果会发送给模型服务商。发送前请排除机密信息。只在可信项目上执行测试，Windows 只读沙箱不能保证读取隔离。
- 每次可选择 1 至 16 个 UTF-8 文件，单文件最多 64,000 字节，初始内容合计最多 60,000 字符。依赖文件需要一并选中。
- DeepSeek 默认走本机 Harness 账号 Flash，也可选择其他路线。使用 API 时在本机配置官方密钥。价格仅为估算，费用检查发生在轮次之间，实际用量以服务商为准。
- `.local` 包含历史、原文、备份、会话和窗口凭据。请勿上传或分享。使用同一 Windows 账户的 MCP 客户端共享任务库。

## 离线测试

```powershell
python -X utf8 -m unittest test_studio
python -X utf8 -m unittest discover -s 示例项目
node --check web/ui.js
```

## 对照实验

| 任务 | 组别 | 结果 | 资料 |
|---|---|---|---|
| 模拟券商订单对账 | Codex、DeepSeek、固定协作 | 三组均通过 24 组隐藏测试 | [协议](对照实验/实验协议.md) · [报告](对照实验/结果报告.md) |
| 多因子回测 | 另加按需协作 | 四组均通过 40 组隐藏测试 | [协议](回测实验/实验协议.md) · [报告](回测实验/结果报告.md) |

每题每组仅运行一次。第二轮固定协作比 Codex 独立开发少用 34.7% 的 Codex token，多用 86.02 秒，另有 DeepSeek 用量。实验 D 组由 DeepSeek 自行规划，未触发求助。v0.2.0 的按需复审保留 Codex 规划，并要求测试证据。上述历史数据不能用来预测新模式的节省比例。

两个实验目录各自包含题目、测试和评分器。进入相应目录运行 `python -X utf8 check.py` 可在 Codex 只读沙箱中自检评分器。运行 `python -X utf8 run.py --live` 会调用真实模型、消耗额度并在本地产生新的结果目录。第二轮可再用 `python -X utf8 report.py 结果/<批次目录名>` 生成看板。仓库仅保留汇总报告，原始会话和任务库留在本机。
