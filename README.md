# CS2 击杀集锦

一个项目，两条线：

| 剪谁 | 素材 | 怎么认 | 命令 |
|---|---|---|---|
| **职业选手** | 赛事转播录像 | OCR 读右上角击杀提示，按名字筛 | `pro --player ZywOo` |
| **自己** | 本人视角录屏 | 认击杀提示的红框（不需要名字） | `self` |

两条线共用一套「扫描 → 剪辑单 → ffmpeg 出片」的骨架，只有扫描那一步不同。

## 从下载到成片（最短路径）

你只需要把录像下载下来：

1. 录像丢进任意文件夹（B 站、Twitch、录屏都行）。
2. 一条命令，`--latest` 自动挑文件夹里**最新的新录像**：

   ```bash
   python csgo_highlight.py pro "D:/b站download/Download" --latest --player ZywOo
   ```

   文件夹里留着以前剪好的成片也没关系：名字里带「集锦 / 高光 / 混剪 / highlight」
   的直接跳过，短于 `--min-length`（默认 5 分钟）的也跳过，不会拿自己的旧片再剪一遍。

3. 成片在 `<产出目录>/<日期>-<视频名>/out/<片名>-1080p30.mp4`，击杀清单在同目录 `recon/kills.md`。

第一次要扫一遍（1 小时素材约 5 分钟）；同一份素材换人重剪加 `--skip-scan`，几十秒出片。

自己录的也一样，只是换个入口：`python csgo_highlight.py self "D:\Recordings\CS2"`。

## 一、剪职业选手

```bash
pip install -r requirements.txt          # rapidocr / numpy / pillow
python csgo_highlight.py pro "比赛录像.mp4" --player ZywOo
```

- **任意选手**：扫描时会把画面里出现过的名字聚成选手表（`Zyw0o / ZYWOO / zywoo` 归一个人），
  说个名字就能剪；名字被 OCR 粘在一起（`apEXkarrigan`）也会从右边反查拆开。
- **只认击杀者**：一行提示里最左边那个名字才是击杀者，`+` 后面是助攻——
  他助攻、他被杀，都不会算成他的击杀。
- **只剪画面里看得到的**：读屏幕正下方「当前观战视角」的选手名。导播没把视角给他，
  这一枪在画面上根本看不到，直接不剪；给到了，就从他出现在镜头里的那一刻剪到死亡/切走。
  所以不再需要固定「前几秒后几秒」——`--no-pov` 可以关掉这个筛选。
- **一场不够长就整个文件夹一起剪**：

  ```bash
  python csgo_highlight.py pro "D:\JiJiDown\Download" --all --player ZywOo
  ```

  文件夹里所有原始录像里他的击杀，按日期/局数排好拼成一条长片；每场单独缓存，
  中断重跑只补没扫过的场次。产物在 `<产出目录>/<日期>-<选手>合集/`。

- **扫一次，换人秒出**：

  ```bash
  python csgo_highlight.py plan --job "<产出目录>/2026-11-28-xxx" --player NiKo
  python csgo_highlight.py cut  --job "<产出目录>/2026-11-28-xxx"
  ```

- **自动剔回放**：转播回放左上角有红底 `REPLAY`，重复的击杀去掉；
  但如果某个击杀只在回放里出现过（实时那下没认出来），会保留回放版本。

### 为什么能认出来

击杀提示是一行：`击杀者 + 助攻 … 武器图标 … 受害者`，受害者名字右对齐贴边。
三个判据一起用，杂字进不来：

1. **几何**：受害者右边界在 x≈445，整行从 x≥110 开始。屏幕中央的路人文字、台标都过不了。
2. **位置**：只取最左边那一段的第一个词。
3. **选手表**：出现次数够多的名字聚成一类，OCR 的变体自动归一。

## 二、剪自己的

本人视角录像（Radeon Relive、OBS 录屏、比赛回放都行），击杀提示那一行会被红框框住：

```bash
python csgo_highlight.py self "D:\Recordings\Counter-Strike 2"
python csgo_highlight.py self "单场录像.mp4" --title "今天的五杀"
```

- **红框**：只认「够长的水平红色细线」，缩放按素材分辨率等比，细线不会被缩没。
- **褪色**：击杀提示红框在「我死了」时也会出现，靠死亡镜头的去饱和（掉 35% 以上）把死亡镜头排掉。
- **合枪**：两次击杀间隔 < 2.6 秒并成一个镜头，双杀不会被切开。
- 默认输出 4:3 1280x960 @60fps（CS 原生视野），`--width/--height/--fps` 可改。

## 剪辑规则

pro 线（转播）：

1. **先筛视角**：击杀那一刻画面正下方不是他 → 整段不要（`--no-pov` 可关）。
2. **入点**：视角切到他的那一刻，最多往前 12 秒。
3. **出点**：最后一杀后至少停 3 秒；他若在这 3 秒里阵亡，顺延到死亡 + 2 秒（最多到 5 秒）。镜头切走了也允许再撑 2.5 秒，不会一刀切；总长不超过单段 14 秒。
4. 段与段之间加转场：同一场比赛内 0.35 秒交叉溶解，换场（合集里不同比赛）0.7 秒淡黑；片头片尾各 0.3/0.4 秒淡入淡出。
5. 开头/结尾如果落在导播桌面或选手特写上，自动挪回比赛画面。

self 线（本人视角）：红框扫描 → 排掉死亡镜头 → 两次击杀间隔 < 2.6 秒并成一段。

| 参数 | 默认 | 含义 |
|---|---|---|
| `--pre` | 5.0 | 视角没识别到时的兜底前留（pro） |
| `--post` | 3.0 | 没死时击杀后留几秒（pro） |
| `--join` | 7.0 | 多近的两次击杀并成一段（pro） |
| `--maxlen` | 14.0 | 单段最长秒数（pro） |
| `--encoder` | auto | `auto` 有 NVENC 就用 GPU，没有退回 x264 |
| `--cq` | 26 | NVENC 的画质（越小越好）；x264 固定 crf 20 |

## 合集模式

`pro ... --all` 会给每场录像建一个 `parts/NN-<视频名>/` 子任务（扫描结果各自缓存），
最后把各场的镜头单按顺序合并成 `<日期>-<选手>合集/spec.json`，一次渲染出片。
某一场里他一次镜头都没拿到也不会中断，跳过继续。

## 产物

产出目录优先级：环境变量 `CSGO_OUT` > 仓库下 `config.json` 的 `out_dir` > 仓库下 `output/`。
把 `config.example.json` 复制成 `config.json` 改一行就行（`config.json` 不进 git）：

```json
{ "out_dir": "G:/video out" }
```

```
<产出目录>/<日期>-<素材名>/
  recon/feed_ocr.jsonl   每秒的 OCR 原始结果（pro）
  recon/feed_scan.json   素材信息 + 选手表（pro）
  recon/killscan.json    红框扫描结果（self）
  recon/kills.md         击杀清单（含每段收尾原因）
  spec.json              剪辑单
  out/<片名>-<高>p<帧率>.mp4
```

## 作为 DSH 插件

`bundle/` 是一个 DeepSeek Harness 的 MCP bundle，装好后有两个工具：

| 工具 | 用途 |
|---|---|
| `csgo_pro` | 转播录像 + 选手名。`skip_scan=true` 换人重剪 |
| `csgo_self` | 本人视角录像，不需要名字 |

对助手说「把这场录像里 ZywOo 的击杀剪出来」或「把我今天的击杀剪成集锦」即可。

安装前改 `bundle/cordis.patch.yml` 里这两行，指向你 clone 的位置：

```yaml
command: 'D:\Miniconda3\python.exe'
args:    - '<你的路径>/mcp_server.py'
```

然后在 DSH 里安装 `bundle/` 目录。

## 换一个 HUD

转播 HUD 默认按 BLAST 1080p 调的：`x=1450 y=88 w=470 h=240`，第一行 y≈94-134，行距 44px。
`y=88` 是有讲究的——右上角 y15-84 是台标（Lomz / REFRAG），从 88 起裁正好躲开。
换台改这四个数：

```bash
python csgo_highlight.py pro "录像.mp4" --player ZywOo --roi 1450,88,470,240
```

分辨率按 1080p 等比缩放，其它分辨率一般也能用。

## 目录

```
csgo_highlight.py   CLI：pro / self / scan / plan / cut
mcp_server.py       MCP 工具（stdio JSON-RPC）
lib/feed.py         转播 OCR 扫描 + 选手表 + 剪辑单（pro）
lib/killscan.py     本人视角红框扫描（self）
lib/plan.py         红框剪辑单（self）
lib/render.py       剪辑单 → 成片（NVENC 优先，自动退回 x264）
lib/util.py         ffmpeg 定位、探测、名字归一化
bundle/             DSH 插件包
csgo-cut.ps1        旧的一键脚本（等价于 self）
```

## 已知限制

- 导播没把视角给到目标选手时，那一枪在画面上看不到，会被整段丢掉——成片里的击杀数常常只有计分板的一半。
- 导播切到选手特写/桌面时，击杀提示不在画面里，那一杀也录不到。
- 换台标位置/分辨率需要改 ROI。
- OCR 偶尔读错名字，选手表聚类能救大部分；实在漏了可以手改 `spec.json` 再 `cut`。
- self 线只认本人视角的红框：观战队友的击杀、别人的击杀不会进片。
- 编码默认 GPU（NVENC）：同一段 30 秒 1080p，NVENC cq26 约 4.5 秒、x264 crf20 约 6.8 秒；
  没有 NVENC 的机器会自动退回 x264，慢一些但能出片。

## English

Two ways to cut CS2 kill highlights:

- **Pro players** — `python csgo_highlight.py pro match.mp4 --player ZywOo`: OCRs the broadcast
  kill feed, auto-discovers the roster, drops replays, ends each clip at the player's death.
- **Your own** — `python csgo_highlight.py self recordings/`: detects the red kill-notification box
  in first-person footage, skips death cams, merges multi-kills.

Both share the same scan → plan → ffmpeg pipeline. `requirements.txt` and ffmpeg are all you need.

## License

MIT
