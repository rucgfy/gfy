# 万物皆有「人」· 校史篇

中国人民大学主题短片《万物皆有「人」》的校史篇，附制作脚本、必要素材、出处文档与预览。

- 成片：[万物皆有人-校史篇.mp4](./万物皆有人-校史篇.mp4)
- 预览：[preview.jpg](./preview.jpg)
- 影像与史料出处：[校史篇-影像出处.txt](./校史篇-影像出处.txt)

## 规格

- 时长：52.00 秒
- 画面：1920×1080，30 fps，H.264
- 声音：AAC，48 kHz 立体声

## 内容

从 1937 年陕北公学、华北联大、1948 年华北大学、1978 年复校，到今日校园；结尾为“实事求是”校训石、校徽、片名与校训。

片中使用 MiDaS v2.1 small 在本机推断相对深度，为历史照片与校园实拍画面加入镜头运动。其中部分段落为 AI 参考实拍重构，仅作示意，不代表真实活动或历史现场。历史照片保留原貌和人物姿态，景深与运动来自后期模拟。

配乐：cici_《把回忆拼好给你（新版）》02:41.50–03:23.10，以 0.8 倍速播放，音高随之下降。

## 目录

```text
.
├── 万物皆有人-校史篇.mp4
├── preview.jpg
├── 校史篇-影像出处.txt
├── requirements.txt
├── cici_-把回忆拼好给你.flac / .lrc
├── 添加本地配乐.cmd
└── film/
    ├── make.py                # 概念版生成脚本
    ├── ruc.html               # sources.py 使用的新闻页快照
    ├── assets/                # 概念版视觉素材与 30 秒配乐
    └── real/
        ├── cut.py             # 校园实景版
        ├── scored.py          # 实景配乐版
        ├── slow.py            # 0.8 倍速降调版
        ├── history_cut.py     # 校史篇
        ├── music.py           # 给校园实景版附加本地配乐
        ├── verify.py          # 配乐版校验
        ├── sources.py         # 从新闻页快照提取图片来源
        ├── *.txt              # 17 个出处与来源链接文档
        ├── 源图片             # 脚本实际引用的 35 张图片
        ├── midas.onnx         # MiDaS v2.1 small 深度模型
        ├── history52.wav      # 校史篇配乐素材（52 秒慢放前的源片段）
        ├── clip30.wav         # 30 秒配乐片段
        └── 分镜与抽帧预览
```

本目录只收录了《校史篇》成片。其余四个版本可由脚本重新生成，生成的成片会写到本目录根下。

## 脚本与生成文件

| 脚本 | 生成文件 | 说明 |
|---|---|---|
| `film/make.py render` | `万物皆有人.mp4` | 30 秒视觉概念版，24 fps |
| `film/real/cut.py render` | `万物皆有人-校园实景版.mp4` | 30 秒校园实景版，无音轨 |
| `film/real/scored.py` | `万物皆有人-实景配乐版-cici.mp4` | 按配乐节拍重新定时，并生成 `clip30.wav` |
| `film/real/slow.py render` | `万物皆有人-先圆后人-0.8降调版.mp4` | 37.5 秒，0.8 倍速、降调 |
| `film/real/history_cut.py render` | `万物皆有人-校史篇.mp4` | 52 秒校史篇，使用 `midas.onnx` 与 `history52.wav` |
| `film/real/music.py` | `万物皆有人-实景配乐版*.mp4` | 需要先生成校园实景版；`添加本地配乐.cmd` 是它的 Windows 启动器 |

各脚本也支持 `proof` 模式输出分镜预览；`history_cut.py check` 与 `verify.py` 用于成片校验。

## 运行环境

- 在 Windows 11、Python 3.13.7 下验证；依赖见 `requirements.txt`：
  `pip install -r requirements.txt`
- 字体使用 Windows 自带字体：`STSONG.TTF`（华文宋体）、`STKAITI.TTF`（华文楷体）和 `times.ttf`；未随仓库分发，缺少时请修改脚本中的字体路径或安装对应字体。
- `ffmpeg` 由 `imageio-ffmpeg` 提供；未上传本地 `film/deps`、`film/lib`、`wheel` 等可重建的依赖目录。
- 校史篇最小复现命令：

```powershell
pip install -r requirements.txt
python film/real/history_cut.py render
```

## 素材说明

- 仓库包含脚本实际引用的 35 张源图片、`film/assets`、`midas.onnx`、`history52.wav`、`clip30.wav` 和配乐 FLAC；未引用的 300 余张来源图片、其他网页快照、中间视频与 `campus.zip` 未收录。
- 来源 URL、摄影署名与逐镜头出处见 `film/real/*.txt`，包括 [校史篇-影像出处.txt](./校史篇-影像出处.txt)。
- MiDaS v2.1 small 模型来自 <https://github.com/isl-org/MiDaS/releases/tag/v2_1>。

## 版权与使用

本片为个人创意样片与作品归档，非学校官方发布。原图、历史照片、校徽、肖像和音乐（包括随仓库保存的配乐 FLAC）权益归相应权利人所有；公开传播或再使用前请核实并取得必要授权。
