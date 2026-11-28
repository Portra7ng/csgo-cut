# CS2 击杀集锦 · OCR 版

把一场 CS2 **赛事转播**录像，剪成**指定选手**的击杀集锦。不认红框，直接读右上角击杀提示里的字。

```
转播录像 ──► 区域裁切 ──► OCR ──► 谁杀了谁 ──► 剪辑单 ──► ffmpeg 出片
```

- **任意选手**：画面里出现过的人都会进选手表，说个名字就能剪（`--player NiKo`）。
- **不干放**：杀完人之后如果几秒内就阵亡，片子在死亡那一刻收，而不是硬放 4 秒。
- **扫一次，换人秒出**：OCR 结果落盘，换选手只重算剪辑单，不用再扫 5 分钟。
- **回放自动剔**：转播回放左上角有 `REPLAY` 标，重复击杀自动去掉。
- **本人视角也能用**：POV 录像（击杀提示带红框）走另一条路，不需要选手名。

## 快速开始

依赖：Python 3.10+、ffmpeg、`pip install -r requirements.txt`（rapidocr / numpy / pillow）。

```bash
python csgo_highlight.py run "比赛录像.mp4" --player ZywOo
```

产物在 `jobs/<日期>-<录像名>/`：

```
recon/feed_ocr.jsonl   每一秒的 OCR 原始结果
recon/feed_scan.json   素材信息 + 识别到的选手表
recon/kills.md         击杀清单（含每段的收尾原因）
spec.json              剪辑单
out/<片名>-1080p30.mp4 成片
```

换个人剪，不用重扫：

```bash
python csgo_highlight.py plan --job "jobs/2026-11-28-xxx" --player NiKo
python csgo_highlight.py cut  --job "jobs/2026-11-28-xxx"
```

本人视角素材（没有转播 HUD）：

```bash
python csgo_highlight.py run "我的录像" --mode pov
```

## 作为 DSH 插件

`bundle/` 是一个 DeepSeek Harness 的 MCP bundle。安装后对助手说「把这场录像里 ZywOo 的击杀剪出来」，它会调用：

| 工具 | 作用 |
|---|---|
| `csgo_scan` | 扫描素材：给 `player` 走转播 OCR，不给走 POV 红框 |
| `csgo_plan` | 由扫描结果出剪辑单（换选手只跑这一步） |
| `csgo_cut` | 一条龙：扫描 → 剪辑单 → 出片 |

安装前改 `bundle/cordis.patch.yml` 里这两行，指向你 clone 的位置：

```yaml
command: 'D:\Miniconda3\python.exe'
args:    - '<你的路径>/mcp_server.py'
```

然后在 DSH 里 `install_bundle` 指向 `bundle/` 目录。

## 它怎么认人

击杀提示是一行：`击杀者 + 助攻 … 武器图标 … 受害者`，击杀者在最左边，受害者名字右对齐贴边。
三个判据一起用，噪字基本进不来：

1. **几何**：受害者的右边界在 x≈445，整行从 x≥110 开始。屏幕中央的路人文字、台标都过不了。
2. **位置**：只认最左边那一段的第一个词——`+` 后面是助攻，所以「他助攻」「他被杀」都不会算成他的击杀。
3. **选手表**：整份录像里出现次数够多的名字自动聚类成选手表，`Zyw0o / ZYWOO / zywoo` 都归到同一个人。
   被 OCR 粘在一起的名字（`apEXkarrigan`）从右边反查选手表拆开。

## 剪辑规则

| 参数 | 默认 | 含义 |
|---|---|---|
| `--pre` | 5.0 | 击杀前留几秒 |
| `--post` | 3.0 | **没死**时击杀后留几秒 |
| `--join` | 7.0 | 多近的两次击杀并成一段（连杀） |
| `--maxlen` | 14.0 | 单段最长秒数 |

收尾优先级：

1. 击杀后 6 秒内本人阵亡 → 在死亡 + 0.7 秒收；
2. 否则 → 最后一杀 + `--post`；
3. 两种情况都不超过 `--maxlen`，且两段之间不会重叠（会从上一段结束处接着开）。

## 换一个 HUD

默认区域按 BLAST 这一版 1080p 转播调的：`x=1450 y=88 w=470 h=240`，第一行 y≈94-134，行距 44px。
`y=88` 是有讲究的——右上角 y15-84 是台标（Lomz / REFRAG），从 88 起裁正好躲开。

换台就改这四个数，其它不用动：

```bash
python csgo_highlight.py scan "录像.mp4" --roi 1450,88,470,240
```

## 目录

```
csgo_highlight.py   CLI
mcp_server.py       MCP 工具（stdio JSON-RPC）
lib/feed.py         转播 OCR 扫描 + 选手表 + 剪辑单
lib/render.py       剪辑单 → 成片（NVENC 优先，自动退回 x264）
lib/killscan.py     本人视角红框扫描（POV）
lib/plan.py         POV 剪辑单
lib/util.py         ffmpeg 定位、探测、名字归一化
bundle/             DSH 插件包
```

## 已知限制

- 转播画面里看不到的击杀（导播没切过去）只能剪到提示条出现的那一刻，这是素材本身的问题。
- 换台标位置/分辨率需要改 ROI；分辨率按 1080p 等比缩放，其它分辨率一般也能用。
- OCR 偶尔会把名字读错，选手表聚类能救大部分；实在漏了可以手改 `spec.json` 再 `cut`。
- 导播切到选手特写/桌面时，击杀提示不在画面里，那一杀就录不到——成片里的击杀数可能比计分板少 1 个。
- 没有 NVENC 会自动用 x264，慢一些但能出片。

## English

Cut a CS2 broadcast VOD into one player's kill highlights. It OCRs the top-right kill feed,
auto-discovers the player roster, drops broadcast replays, and ends each clip at the player's
death instead of a fixed tail.

```bash
pip install -r requirements.txt
python csgo_highlight.py run match.mp4 --player ZywOo
python csgo_highlight.py plan --job jobs/xxx --player NiKo   # same scan, other player
python csgo_highlight.py cut  --job jobs/xxx
```

## License

MIT
