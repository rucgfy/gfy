# 星门 · Stargate — Codex 四景启动器

**双击后先播放一段随机抽中的主题短片（9–14 秒、静音），动画结束（或按 Esc / 空格 / 单击跳过）后，再恢复、置前或启动 Codex 桌面客户端。**

Windows 10/11 x64 · .NET Framework 4.8 · 素材全部本地离线 · 程序本身不联网

![星门四套主题预览](docs/preview-grid.jpg)

## 下载即用

**你需要**：Windows 10/11 x64，以及已安装的 OpenAI Codex 桌面客户端（Microsoft Store / MSIX 版）。不需要另装 .NET、Python、FFmpeg 或任何运行库；Windows 自带的 .NET Framework 4.8 与 WPF 媒体组件即可运行。

1. 下载 **[Stargate-v2.0.0-win-x64.zip](https://github.com/rucgfy/gfy/releases/download/stargate-v2.0.0/Stargate-v2.0.0-win-x64.zip)**（约 107 MB，完整项目包），解压到任意文件夹。
   也可以直接使用本目录里已经放好的 `星门.exe`、`media/` 与源码；[Releases 页面](https://github.com/rucgfy/gfy/releases/tag/stargate-v2.0.0) 还附有 SHA-256 校验值。
2. 双击 `星门.exe`。请保留 `星门.exe` 与 `media/` 子目录的相对位置，不要只单独拷走 exe。
3. 等动画播完，或按 `Esc`、空格、单击画面、直接关掉播放器窗口跳过；随后 Codex 会自动出现。
4. （可选，推荐）在本目录打开 PowerShell，运行下面的命令生成桌面快捷方式「Codex 星门」和四个主题预览快捷方式：

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\创建快捷方式.ps1
   ```

   以后移动了文件夹，再运行一次脚本即可刷新快捷方式指向。

> 首次运行若遇到 SmartScreen「Windows 已保护你的电脑」：点「更多信息」→「仍要运行」。这是一个未做代码签名的 20 KB 小工具，源码就在 `src/`，也可以按文末说明自行编译。

## 它会做什么

每次启动，从四套主题里**独立、等概率**随机抽取一套（用加密随机数生成器；四套齐全时各 25%，允许连续抽到同一套），然后：

1. 播放一段约 16:9、无边框置顶的静音短片，居中显示在**当前鼠标所在的显示器**上。播放期间不会启动、唤醒、恢复或抢焦点给 Codex；原本已可见的桌面窗口保持原状。
2. 视频自然播放结束，或你手动跳过之后，播放器才彻底关闭。
3. 关闭之后才去处理客户端：已有最小化窗口就恢复；已有可见窗口就切到前台；完全没运行时，通过已安装应用入口 `shell:AppsFolder\OpenAI.Codex_2p2nqsd0c76g0!App` 冷启动。
4. 若视频播放失败，会弹窗询问是否仍然打开 Codex；选「否」退出。使用主题预览时无论播放成功与否都不会启动客户端。

同一时间只允许一个星门实例（重复双击时后一个直接退出）。程序不会发起网络请求；只会在所在目录写入运行日志 `last-run.txt`，记录主题、视频状态与唤醒次序，**不保存聊天正文或截图**。直接双击 `media\` 里的 MP4、或用 `--preview` 播放，都不会打开 Codex。

## 四套主题

| 主题 | 参数 | 时长 / 规格 | 画面 |
|---|---|---|---|
| 极光星海 | `--aurora` | 9 秒 · 1080p 48 fps | 流动光幕、流星与湖面倒影 |
| 龙娘 | `--dragon` | 约 14 秒 · 1080p 24 fps | 沿用 Dragon Codex Boot 的原版视频画面 |
| 星际穿越 | `--warp` | 9 秒 · 1080p 48 fps | 加速星轨、穿过虫洞、行星日出 |
| 赛博朋克 | `--neon` | 9 秒 · 1080p 48 fps | 霓虹夜雨、灯光反射、飞行器掠过 |

四套全部静音。三套原创主题以 imagegen 环境图为底（提示词见 [`src/Prompts.txt`](src/Prompts.txt)），动态效果由 Direct3D 11 与 [`render/Stages.hlsl`](render/Stages.hlsl) 离线渲染，再编码成 H.264；**启动时不需要运行着色器或 FFmpeg**。龙娘主题来自开源项目 Dragon Codex Boot，本包中的 `startup.mp4` 只保留原视频轨、不含原音轨，详见 [`media/MEDIA_NOTICE.md`](media/MEDIA_NOTICE.md) 与 [`LICENSE-Dragon.txt`](LICENSE-Dragon.txt)。

## 命令行

| 参数 | 作用 |
|---|---|
| 无参数 | 随机主题 → 播放 → 进入 Codex |
| `--aurora` / `--dragon` / `--warp` / `--neon` | 指定主题；播放后仍会进入 Codex |
| `--preview` | 只播放，不启动、不唤醒 Codex；可与主题参数组合 |
| `--check` | 自检：检查四套素材是否存在，并做 4000 次随机抽取统计（会写日志） |

示例：

```powershell
& '.\星门.exe' --preview --dragon
& '.\星门.exe' --warp
```

## 已验证

v2.0.0 在本机 Windows 上做过如下验收（原始记录见 [`docs/验收-v2.txt`](docs/验收-v2.txt)）：

- 四个 MP4 均通过 FFmpeg 解码校验；aurora / warp / neon 各 432 帧、1920×1080、48 fps、9 秒，startup 保留 338 帧、24 fps；四段都在 WPF 离屏预览中播放结束，且未触发 Codex。
- 用 `--warp` 完整播放实测：动画可见期间 293 次采样，Codex 提前恢复 0 次；9.00 秒播完后 59.317 播放器关闭 → 59.365 发现 Codex 仍最小化 → 59.397 确认 Codex 前台。
- 用 `--dragon` 中途按 Esc 实测：动画可见期间 91 次采样，Codex 提前恢复 0 次；跳过 → 播放器关闭 → 恢复最小化窗口 → 置前。
- 修复过「Codex 最小化后窗口尺寸过小、被误判为不存在」的问题：现在按最小化状态优先识别。
- 尚未执行的测试：强制结束真实 Codex 聊天进程后的**冷启动**（现有记录中冷启动路径只验证到统一调度这一步）。48 fps 是视频编码帧率，不代表显示器实际刷新率。

## 常见问题

**播完动画没有出现 Codex？**
先确认 Codex 桌面客户端已安装且能从开始菜单正常打开。星门的置前/启动针对 MSIX 安装的 `OpenAI.Codex_2p2nqsd0c76g0` 应用；未安装 Codex、或安装方式不同（例如只有 CLI 或网页版）时，动画仍可播放，但不会有客户端被启动。可以看同目录 `last-run.txt` 最后几行排查。

**我只想看动画，不想启动 Codex？**
用 `--preview`，或运行快捷方式脚本后用「主题预览」里的四个快捷方式。

**为什么连续两次是同一个主题？**
每次都是独立抽取，连续相同是正常现象（四选一时概率 25%）。

**动画出现在哪块屏幕？**
当前鼠标所在的显示器，居中，无边框置顶。若要临时跳过，按 Esc 或空格。

**Windows N 版 / 精简版提示缺少媒体组件？**
Windows N 版默认不含 WPF 媒体功能，需要安装微软官方的 Media Feature Pack；精简系统也可能移除了 Windows Media 组件。

**会被杀毒软件报毒吗？**
程序未签名、体积小、且会调用 Win32 API 查找并置前窗口，个别安全软件可能敏感。源码完全公开，可用下面的命令自行编译核对。

## 目录结构

```
星门/
├─ 星门.exe                预编译启动器（v2.0.0.0，20 KB）
├─ 使用说明.txt             简短的使用说明
├─ 构建.ps1                 从源码重新编译启动器
├─ 创建快捷方式.ps1          生成桌面与主题预览快捷方式
├─ LICENSE                 MIT（星门原创代码与文档）
├─ LICENSE-Dragon.txt      上游 Dragon Codex Boot 的 MIT 许可
├─ media/
│  ├─ aurora.mp4 / warp.mp4 / neon.mp4   三套原创主题视频
│  ├─ startup.mp4                        龙娘主题视频（仅视频轨）
│  ├─ aurora.png / warp.png / neon.png   三套原创主题的底图
│  └─ MEDIA_NOTICE.md                    龙娘视频的素材说明
├─ src/
│  ├─ Launcher.cs / Native.cs / Scene.cs 启动器 C# 源码
│  ├─ app.manifest / Stargate.ico        应用清单与图标
│  └─ Prompts.txt                        三张底图的 imagegen 提示词
├─ render/
│  ├─ Render.cs / Stages.hlsl            三套原创主题的离线渲染参考源码
├─ docs/
│  ├─ preview-grid.jpg                   四套主题预览图
│  └─ 验收-v2.txt                        本机验收记录
└─ .gitignore
```

主题渲染源码 `render/` 仅作参考，**不在常规构建链路中**：重新生成视频需要 Windows 10+ 的 Direct3D 11、.NET Framework 编译器以及带 libx264 的 FFmpeg，并要按 `Render.cs` 中的目录约定自行准备 `check/ffmpeg.exe` 与输出目录。日常使用和重新编译启动器都不需要它们。

## 从源码构建

需要 Windows x64 与 .NET Framework 4.8（Windows 10/11 一般已自带，不需要 Visual Studio）。在项目目录运行：

```powershell
powershell -ExecutionPolicy Bypass -File .\构建.ps1
```

脚本调用系统自带的 `csc.exe` 重新生成同目录的 `星门.exe`。构建产物只替换启动器，不触碰 `media/`。

## 许可与署名

- 启动器的窗口查找与激活思路改编自 [Dragon Codex Boot](https://github.com/yushua0808-cpu/dragon-codex-boot)（MIT 许可，版权归其贡献者，见 [`LICENSE-Dragon.txt`](LICENSE-Dragon.txt)）。`src/Native.cs` 开头保留了对应的 MIT 声明。
- 星门的原创代码、脚本与文档以 MIT 许可发布，见 [`LICENSE`](LICENSE)。
- **龙娘视频不是 MIT 素材**：`media/startup.mp4` 来自 Dragon Codex Boot，其角色形象、音轨与第三方标识不随软件 MIT 许可自动授权；本包已移除原音轨并保留 [`media/MEDIA_NOTICE.md`](media/MEDIA_NOTICE.md)。如要把视频素材用于其他作品、商业用途或单独建立素材库，请先核实相关权利；分享完整项目时请保留该说明。
- 本项目是社区爱好者作品，与 OpenAI 无关联；Codex、ChatGPT、OpenAI 等名称与标识归其各自权利人所有。

## 反馈

发现问题或有想法，欢迎在 [rucgfy/gfy 仓库](https://github.com/rucgfy/gfy/issues) 提 Issue。
