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
