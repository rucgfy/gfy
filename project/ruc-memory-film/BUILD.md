# 在本地复现《校史篇》

[返回作品首页](./README.md)　·　[制作手记](./MAKING_OF.md)　·　[命令行入口](./film/real/history_cut.py)

下列 PowerShell 命令从仓库的 `project/ruc-memory-film` 目录运行。完成过整片渲染的环境为 Windows 11、Python 3.13.7。FFmpeg 由 `imageio-ffmpeg` 提供。

## 1. 安装依赖

```powershell
python -m venv .venv
$py = ".\.venv\Scripts\python.exe"
& $py -m pip install -r requirements.txt
& $py film/real/history_cut.py --help
```

如果只想检查现有成片，可直接跳到第 3 步。检查时无需加载深度模型、字体或源照片。

## 2. 先看分镜，再渲染

确认 `film/assets/vi1.png`、`film/real/` 下的照片、五张 `sim*.png` 和 `midas.onnx` 都在本地。模型为 [MiDaS v2.1 small](https://github.com/isl-org/MiDaS/releases/tag/v2_1)，通过 OpenCV DNN 在本机运行。

程序默认从 `C:\Windows\Fonts` 读取华文宋体 `STSONG.TTF`、华文楷体 `STKAITI.TTF` 和 `times.ttf`。若字体在其他目录，可在运行前设置 `$env:RUC_FONT_DIR = "D:\Fonts"`，其中应包含这三个文件。字体未随项目分发。

```powershell
# 从源素材合成 20 个关键画面，输出 build/history-board.jpg
& $py film/real/history_cut.py proof

# 只渲染画面，不需要音频文件，输出 build/history-silent.mp4
& $py film/real/history_cut.py render --silent

# 渲染有声版，输出 build/history.mp4
& $py film/real/history_cut.py render
```

两种渲染可以独立运行。已有 MP4 不会被覆盖。再次渲染时可用 `render --output build/take-02.mp4` 指定一个新文件名。分镜和抽帧图会随每次运行更新。

有声版读取 `film/real/history52.wav`，需要 48 kHz、16 位、双声道 PCM。文件名里的 52 指成片时长，实际输入是 **41.6 秒**。FFmpeg 先按 38.4 kHz 解释原采样，再重采样回 48 kHz，得到 52 秒的同步降速降调音轨。请在授权范围内使用配乐。

## 3. 检查导出结果

```powershell
# 不指定路径时，检查项目根目录归档的《万物皆有人-校史篇.mp4》
& $py film/real/history_cut.py check

# 检查本地重新生成的文件
& $py film/real/history_cut.py check build/history.mp4
& $py film/real/history_cut.py check build/history-silent.mp4 --silent
```

检查程序验证帧数、帧率与尺寸，抽取 20 帧保存到 `build/history-final.jpg`，并用 FFmpeg 从头到尾解码。默认还会检查音频时长，并将第 1 至 50 秒的波形与变速参考音轨比较，相关系数低于 0.95 时报告错误。`check --silent` 跳过音频比对，也可用于只有成片、没有参考 WAV 的情况。

| 归档成片 | 校验值 |
| --- | --- |
| 视频 | 1920 × 1080，30 fps，1,560 帧 |
| 音频 | AAC，48 kHz，双声道，52 秒 |
| 文件大小 | 88,632,617 字节 |
| SHA-256 | `22d0db3d3814e1e7d0b90fd4a617f4800a24e0e8ed8d5ae577dea466d57019bb` |

可以用 `Get-FileHash -Algorithm SHA256 -LiteralPath '.\万物皆有人-校史篇.mp4'` 检查原文件。字体、编码器或运行环境改变时，重新渲染的文件哈希可能不同。

## 历次实验

下列脚本用于回看创作过程。《校史篇》可以直接生成，无需按顺序运行旧版脚本。旧版仍按原逻辑输出到项目根目录。

| 脚本 | 用途 |
| --- | --- |
| [film/make.py](./film/make.py) | 30 秒视觉概念版，24 fps，使用 `film/assets/` 中的素材 |
| [cut.py](./film/real/cut.py) | 30 秒校园实景无声版，包含校徽的曲线和遮罩 |
| [scored.py](./film/real/scored.py) | 按节拍重排实景版，使用本地音源生成 `clip30.wav` |
| [verify.py](./film/real/verify.py) | 检查实景配乐版 |
| [slow.py](./film/real/slow.py) | 37.5 秒降调版，包含外圈与三个「人」的书写动画 |
| [music.py](./film/real/music.py) | 给已有校园实景版添加本地配乐，Windows 入口为 `添加本地配乐.cmd` |

素材网址、摄影署名及重构画面的参考图编号见[校史篇影像出处](./校史篇-影像出处.txt)。
