# -*- coding: utf-8 -*-
"""扫描击杀红框。用法: python killscan.py <素材目录> <任务目录>

击杀提示出现时，本人那一行会被红色矩形边框住。这里只认「够长的水平红色细线」：
沙壁、暖光、红色路牌、烟雾都不会形成这种直线。
缩放按素材分辨率等比，否则高分辨率素材的细线会在缩放中消失（这是旧版漏检的原因）。
"""
import json
import os
import subprocess
import sys

import numpy as np

FF = os.environ.get("CSGO_FFMPEG") or "ffmpeg"
FP = os.environ.get("CSGO_FFPROBE") or "ffprobe"
FPS = 8
REGION_H = 0.30          # 只扫右半屏上缘这一条


def probe_size(path):
    out = subprocess.run([FP, "-v", "error", "-select_streams", "v:0",
                          "-show_entries", "stream=width,height",
                          "-of", "csv=p=0", path],
                         capture_output=True, text=True, check=True).stdout.strip()
    w, h = out.split(",")[:2]
    return int(w), int(h)


def max_run(row_mask):
    idx = np.flatnonzero(row_mask)
    if idx.size == 0:
        return 0
    runs = np.split(idx, np.flatnonzero(np.diff(idx) != 1) + 1)
    return int(max(len(r) for r in runs))


def scan(path, w, h):
    cw, chh = w // 2, int(h * REGION_H)
    ow, oh = cw // 2, chh // 2
    run_min = int(ow * 0.08)   # 名字越短框越窄、线越短：milk ✱ 离心率 这类只有 0.08 才扫得出
    vf = ("fps=%d,crop=%d:%d:%d:0,scale=%d:%d,format=rgb24"
          % (FPS, cw, chh, w // 2, ow, oh))
    p = subprocess.Popen([FF, "-nostdin", "-v", "error", "-i", path, "-an", "-vf", vf,
                          "-f", "rawvideo", "-"], stdout=subprocess.PIPE)
    scores = []
    fsz = ow * oh * 3
    while True:
        buf = p.stdout.read(fsz)
        if len(buf) < fsz:
            break
        fr = np.frombuffer(buf, dtype=np.uint8).reshape(oh, ow, 3).astype(np.int16)
        r, g, b = fr[..., 0], fr[..., 1], fr[..., 2]
        mask = (r >= 105) & (r - g >= 50) & (r - b >= 50) & (g <= 100) & (b <= 100)
        # 击杀框只有两条细边（红色占比很低）。烟雾、火焰、红色路牌会糊满整块，
        # 用红色占比把它们挡掉——这是唯一可靠的区分。
        if mask.mean() > 0.30:
            scores.append(0)
            continue
        scores.append(sum(1 for y in range(oh) if max_run(mask[y]) >= run_min))
    p.stdout.close()
    p.wait()
    return np.array(scores)


def segments(scores, thr=2):
    on = scores >= thr
    segs, s = [], None
    for i, v in enumerate(on):
        if v and s is None:
            s = i
        elif not v and s is not None:
            segs.append((s, i - 1))
            s = None
    if s is not None:
        segs.append((s, len(on) - 1))
    out = []
    for s, e in segs:
        if (e - s + 1) / float(FPS) < 0.25:
            continue
        out.append({"t0": round(s / float(FPS), 2), "t1": round((e + 1) / float(FPS), 2),
                    "dur": round((e - s + 1) / float(FPS), 2),
                    "maxrows": int(scores[s:e + 1].max())})
    return out


EXT = (".mp4", ".mkv", ".mov")


def main(src, job):
    """src 可以是装满录像的文件夹，也可以是单个文件。"""
    recon = os.path.join(job, "recon")
    os.makedirs(recon, exist_ok=True)
    if os.path.isfile(src):
        root = os.path.dirname(os.path.abspath(src))
        files = [os.path.basename(src)]
    else:
        root = src
        files = sorted(f for f in os.listdir(src) if f.lower().endswith(EXT))
    rows = []
    for i, f in enumerate(files, 1):
        p = os.path.join(root, f)
        w, h = probe_size(p)
        segs = segments(scan(p, w, h))
        rows.append({"file": f, "src": p, "w": w, "h": h, "segments": segs})
        print("src%d %-40s %dx%d  红框 %d 处" % (i, f[:38], w, h, len(segs)), flush=True)
        for s in segs:
            print("      %.2f - %.2f s (%.2fs) 行%d"
                  % (s["t0"], s["t1"], s["dur"], s["maxrows"]), flush=True)
    dst = os.path.join(recon, "killscan.json")
    json.dump(rows, open(dst, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("-> %s  合计 %d 段" % (dst, sum(len(r["segments"]) for r in rows)))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
