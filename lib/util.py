# -*- coding: utf-8 -*-
"""公共小工具：ffmpeg 定位、探测、名字归一化。"""
import json
import os
import re
import subprocess
import sys

# 允许用环境变量覆盖；否则走 PATH（GitHub 上别人 clone 下来最省事）
FFMPEG = os.environ.get("CSGO_FFMPEG") or "ffmpeg"
FFPROBE = os.environ.get("CSGO_FFPROBE") or "ffprobe"


def run(cmd, **kw):
    return subprocess.run(cmd, **kw)


def check(cmd):
    subprocess.run(cmd, check=True)


def probe(path):
    """返回 dict: width/height/fps/duration/audio。"""
    out = subprocess.run(
        [FFPROBE, "-v", "error", "-show_entries",
         "stream=codec_type,width,height,avg_frame_rate:format=duration",
         "-of", "json", path],
        capture_output=True, text=True, check=True).stdout
    j = json.loads(out)
    w = h = 0
    fps = 0.0
    audio = False
    for s in j.get("streams", []):
        if s.get("codec_type") == "video" and not w:
            w, h = int(s["width"]), int(s["height"])
            num, den = (s.get("avg_frame_rate") or "0/1").split("/")
            fps = float(num) / float(den or 1)
        elif s.get("codec_type") == "audio":
            audio = True
    dur = float(j.get("format", {}).get("duration") or 0)
    return {"width": w, "height": h, "fps": fps, "duration": dur, "audio": audio}


def norm(s):
    """OCR 名字归一：小写、0→o、1→l、去掉非字母。"""
    s = s.lower().replace("0", "o").replace("1", "l").replace("|", "l")
    return re.sub(r"[^a-z]", "", s)


def spawn_or_die(cmd, what):
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                       errors="replace")
    if p.returncode != 0:
        sys.stderr.write(p.stdout or "")
        sys.stderr.write(p.stderr or "")
        raise SystemExit("%s 失败（%d）" % (what, p.returncode))
    return p.stdout


VIDEO_EXT = (".mp4", ".mkv", ".mov", ".flv", ".ts", ".webm")
EDITED_HINTS = ("击杀集锦", "集锦", "高光", "混剪", "highlight", "montage")


def looks_edited(path):
    """文件名像自己剪过的成片。"""
    name = os.path.basename(path).lower()
    return any(h.lower() in name for h in EDITED_HINTS)


def pick_video(src, latest=False, min_minutes=5.0):
    """选要剪的素材。

    - 给单个文件：直接用。
    - 给文件夹：只认「像原始录像」的——跳过剪过的成片（名字带集锦/高光…）
      和短于 min_minutes 的片子。latest=True 取里面最新的；
      不开 latest 时，如果有多份合格素材会报错让你指定，免得剪错。
    """
    if os.path.isfile(src):
        return src
    vids = sorted((os.path.join(src, f) for f in os.listdir(src)
                   if f.lower().endswith(VIDEO_EXT)), key=os.path.getmtime)
    if not vids:
        raise SystemExit("这个文件夹里没有视频：%s" % src)

    good, skipped = [], []
    for p in vids:
        name = os.path.basename(p)
        if looks_edited(p):
            skipped.append((name, "像剪过的成片"))
            continue
        dur = probe(p)["duration"]
        if min_minutes and dur < min_minutes * 60:
            skipped.append((name, "只有 %.1f 分钟" % (dur / 60.0)))
            continue
        good.append(p)

    if not good:
        msg = ["文件夹里没有可剪的原始录像（跳过 %d 个）：" % len(skipped)]
        msg += ["  %s — %s" % (n, why) for n, why in skipped[:8]]
        msg.append("要剪其中一个就把它拖进来，或加 --min-length 0 关掉时长过滤。")
        raise SystemExit("\n".join(msg))
    if latest:
        return max(good, key=os.path.getmtime)
    if len(good) == 1:
        return good[0]
    raise SystemExit("有 %d 份可剪的录像，用 --latest 取最新的，或直接指定文件：%s"
                     % (len(good), "、".join(os.path.basename(p) for p in good[-6:])))


def out_root():
    """任务/成片的根目录。

    优先级：环境变量 CSGO_OUT > 仓库下 config.json 的 out_dir > 仓库下 output/。
    config.json 不进 git，专门留给本机改路径。
    """
    env = os.environ.get("CSGO_OUT")
    if env:
        return env
    repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    cfg = os.path.join(repo, "config.json")
    if os.path.exists(cfg):
        try:
            d = json.load(open(cfg, encoding="utf-8"))
            if d.get("out_dir"):
                return os.path.expanduser(d["out_dir"])
        except Exception:
            pass
    return os.path.join(repo, "output")
