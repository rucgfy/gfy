# 赤峡哨站 · Red Mesa 07

**信标行动 2.1**　|　单人射击　·　第一人称与越肩视角　·　Windows 离线试玩　·　Unity 2022.3 LTS 工程

先清掉无人机再进圈，还是在交叉火力下抢点？每波无伤通过能多拿 300 分。信标点亮时，场上每留一架敌机就多拿 50 分。

**[下载 Windows 试玩包](https://github.com/rucgfy/gfy/releases/download/red-mesa-v2.1.0/RedMesa-2.1-Windows.zip)**　·　[63 秒战斗演示 MP4](https://github.com/rucgfy/gfy/releases/download/red-mesa-v2.1.0/RedMesa-2.1-Gameplay.mp4)　·　[完整工程与试玩包](https://github.com/rucgfy/gfy/releases/download/red-mesa-v2.1.0/RedMesa-2.1-Complete.zip)　·　[操作与编辑器入门](先读我.md)

[![哨站战场、占领目标与独立备弹显示](Preview/Outpost.png)](https://github.com/rucgfy/gfy/releases/download/red-mesa-v2.1.0/RedMesa-2.1-Gameplay.mp4)

## 2.1 更新

**转身和细瞄分开处理。** 缓慢移动时保留选定的平滑，快速甩动时逐渐减弱平滑，高速时直接使用当帧位移。Windows 版批量读取鼠标位移，战斗中按 **F3** 查看帧率、帧时间 P95 和输入状态。

| 标准难度 | 2.0 | 2.1 |
| --- | --- | --- |
| 侦察机生命值 | 82 | 140 |
| 常规射击间隔 | 3.37 秒 | 1.65 秒 |
| 侦察机单发伤害 | 11 | 19 |
| 掩体 | 8 处 | 4 处 |
| 步枪、霰弹、狙击初始弹匣 | 24、6、4 发 | 16、4、3 发 |
| 三把枪的初始备弹 | 无限 | 32、8、6 发 |

标准与精英难度的敌人会预判移动。三枪全部耗尽，每波第一次自动申请补给，4 秒后获得 6 发步枪弹，之后需按 R 呼叫。新一波开始会补满弹匣和备弹。

[查看 2.1 更新记录](https://github.com/rucgfy/gfy/releases/tag/red-mesa-v2.1.0)　·　[下载上一个版本 2.0](https://github.com/rucgfy/gfy/releases/tag/red-mesa-v2.0.0)

## 试一局

解压 Windows 试玩包，双击 `赤峡哨站.exe`，按 **Enter** 开始。用 **WASD** 走进青色圈，鼠标左键射击，右键瞄准。红色镜头承受双倍伤害。占领进度会保留，空袭时可以先冲出红圈。

| 想做什么 | 操作 |
| --- | --- |
| 选择玩法和难度 | 主菜单按 **T** 切换五波信标行动、三波经典防守或随机无尽挑战，**Q** 选难度 |
| 换枪 | **1** 步枪、**2** 霰弹、**3** 磁轨狙击，滚轮也能切换。**R** 换弹 |
| 逃离包围 | **Shift** 冲刺。能量充满后按 **E** 清除炮弹、解除空袭并瘫痪附近敌机 |
| 调整视角 | **V** 切换第一人称和越肩。主菜单 **F2** 或战斗中 **Esc** 调整灵敏度、视野和鼠标平滑 |
| 选择强化 | 每波结束后按 **1 / 2 / 3** 选择火力、装甲或脉冲充能 |

| 第二波 · 越肩视角 | 波间选择 · 强化可以叠加 |
| --- | --- |
| ![越肩持霰弹枪](Preview/Scatter.png) | ![三种升级选择](Preview/Upgrade.png) |

## 打开工程

- **只想玩**　Windows 试玩版使用 .NET Framework 4.x 和 OpenGL，解压后可离线运行，无需安装 Unity。
- **想改关卡**　在 Unity Hub 中添加 [UnityProject](UnityProject/) 文件夹，使用 2022.3.62f3 打开 [Outpost 场景](UnityProject/Assets/RedMesa/Scenes/Outpost.unity)。[入门教程](先读我.md) 有调武器伤害和移动掩体两个实验。
- **想读代码**　[Game.cs](UnityProject/Assets/RedMesa/Scripts/Game.cs) 控制移动和战斗流程，[Missions.cs](UnityProject/Assets/RedMesa/Scripts/Missions.cs) 处理占点与计分，[Weapons.cs](UnityProject/Assets/RedMesa/Scripts/Weapons.cs) 处理霰弹、穿透和弱点命中。两端共享规则、模型和界面布局，分别实现输入、渲染与声音。
- **想复现测试**　在本目录打开 Windows PowerShell，运行 `.\Build.ps1 -Test` 编译 Windows 版并执行[自动测试](Tests/)。需要 .NET Framework 编译器和支持 OpenGL 的图形环境。

## 验证范围

Windows 版通过 485 项自动检查，包含 30 至 240 帧下的模拟甩枪反向与急停，覆盖三档难度、不同帧率、武器切换、冲刺、遮挡、视角和存档。视频由[测试程序](Tools/RoutePilot.cs)驱动，使用游戏实际渲染和音效。程序能读取敌机位置，演示成绩不能代表真人水平。

Unity 工程通过结构校验和 C# 编译检查。受测试环境的许可证限制，尚未在 Unity 编辑器内验证场景导入、Play 和正式打包。可下载的 Windows 程序为独立编译版本。
