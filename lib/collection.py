# -*- coding: utf-8 -*-
"""合集模式：把一个文件夹里所有原始录像里某个选手的击杀，剪成一条长片。

每条录像单独一个 part 任务目录（各自缓存扫描结果），最后把各 part 的镜头单
按录像顺序拼成一份 spec，一次渲染出片。中断后重跑只补没扫过的录像。
"""
import glob
import json
import os
import re
from datetime import date

from . import feed, render, util


def order_key(path):
    """按「11月12日 / P2」排序，让合集按比赛日期和局数推进。"""
    name = os.path.basename(path)
    m = re.search(r"(\d{1,2})月(\d{1,2})日", name)
    day = int(m.group(2)) if m else 0
    pm = re.search(r"[Pp](\d)", name)
    part = int(pm.group(1)) if pm else 0
    return (day, part, name)


def sources(folder, min_minutes=5.0):
    """文件夹里所有「像原始录像」的视频，按日期/局数排好。"""
    vids = [p for p in glob.glob(os.path.join(folder, "*"))
            if p.lower().endswith(util.VIDEO_EXT)]
    good, skipped = [], []
    for p in vids:
        if util.looks_edited(p):
            skipped.append((os.path.basename(p), "像剪过的成片"))
            continue
        dur = util.probe(p)["duration"]
        if min_minutes and dur < min_minutes * 60:
            skipped.append((os.path.basename(p), "只有 %.1f 分钟" % (dur / 60.0)))
            continue
        good.append(p)
    good.sort(key=order_key)
    return good, skipped


def safe_stem(path, n=48):
    stem = os.path.splitext(os.path.basename(path))[0]
    return "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in stem)[:n]


def run(folder, base_job, player, title=None, pre=5.0, post=3.0, join=7.0,
        maxlen=14.0, scan_fps=1.0, roi=feed.ROI, encoder="auto",
        maxlen_scan=None, quiet=False):
    videos, skipped = sources(folder)
    if not videos:
        raise SystemExit("文件夹里没有可剪的原始录像：%s" % folder)
    title = title or "%s 击杀合集" % player
    for d in ("recon", "out"):
        os.makedirs(os.path.join(base_job, d), exist_ok=True)

    all_shots, summary = [], []
    width = height = fps = None
    for i, v in enumerate(videos, 1):
        part = os.path.join(base_job, "parts", "%02d-%s" % (i, safe_stem(v)))
        for d in ("recon", "out"):
            os.makedirs(os.path.join(part, d), exist_ok=True)
        meta_path = os.path.join(part, "recon", "feed_scan.json")
        if os.path.exists(meta_path):
            meta = json.load(open(meta_path, encoding="utf-8"))
            meta["video"] = os.path.abspath(v)
            if not quiet:
                print("[%d/%d] 用已有扫描：%s" % (i, len(videos), os.path.basename(v)), flush=True)
        else:
            if not quiet:
                print("[%d/%d] 扫描：%s" % (i, len(videos), os.path.basename(v)), flush=True)
            meta = feed.scan(v, part, roi=roi, fps=scan_fps, quiet=True)
        rows = feed.load_rows(part)
        clips, kills, deaths, me, off_cam = feed.plan(
            rows, player, meta.get("roster"), pre=pre, post=post, join=join,
            maxlen=maxlen, video=v)
        n_kill = sum(len(c["victims"]) for c in clips)
        summary.append({"video": v, "clips": len(clips), "kills": n_kill,
                        "off_cam": len(off_cam)})
        if not clips:
            if not quiet:
                print("      没剪到（导播没给视角或这局没他击杀）", flush=True)
            continue
        feed.write_spec(part, v, clips, player, fps=30,
                        width=meta["width"], height=meta["height"])
        spec = json.load(open(os.path.join(part, "spec.json"), encoding="utf-8"))
        if width is None:
            width, height, fps = meta["width"], meta["height"], 30
        all_shots += [dict(sh, match=i) for sh in spec["shots"]]
        if not quiet:
            print("      %d 段 / %d 杀" % (len(clips), n_kill), flush=True)

    if not all_shots:
        raise SystemExit("所有录像里都没有 %s 能剪的击杀。" % player)

    shots = [dict(s, id="S%02d" % (i + 1)) for i, s in enumerate(all_shots)]
    spec = {"meta": {"title": title, "fps": fps, "width": width, "height": height,
                     "look": "neutral", "deliver": "auto"}, "shots": shots}
    json.dump(spec, open(os.path.join(base_job, "spec.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)

    total = sum(s["dur"] for s in shots)
    lines = ["# %s" % title, "",
             "| # | 素材 | 段 | 杀 | 未给视角 |", "|---|---|---|---|---|"]
    for n, s in enumerate(summary, 1):
        lines.append("| %d | %s | %d | %d | %d |" % (
            n, os.path.basename(s["video"])[:60], s["clips"], s["kills"], s["off_cam"]))
    lines += ["", "共 %d 段 / %.1f 秒。" % (len(shots), total)]
    open(os.path.join(base_job, "recon", "kills.md"), "w", encoding="utf-8").write(
        "\n".join(lines) + "\n")

    name = "%s-%dp%d.mp4" % (title, height, fps)
    out = render.render(base_job, name, encoder=encoder)
    real = util.probe(out)["duration"] or total
    return {"out": out, "clips": len(shots), "seconds": real, "summary": summary}


def default_job(player):
    """默认任务目录：已有同名合集就复用（跨天重出不会重扫），否则按日期新建。"""
    root = util.out_root()
    existing = sorted(glob.glob(os.path.join(root, "*%s合集" % player)),
                      key=os.path.getmtime)
    if existing:
        return existing[-1]
    stamp = date.today().isoformat()
    return os.path.join(root, "%s-%s合集" % (stamp, player))
