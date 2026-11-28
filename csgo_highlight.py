# -*- coding: utf-8 -*-
"""CS2 击杀集锦命令行入口。

    python csgo_highlight.py run 录播.mp4 --player ZywOo
    python csgo_highlight.py scan 录播.mp4 --job jobs/xxx
    python csgo_highlight.py plan --job jobs/xxx --player NiKo
    python csgo_highlight.py cut  --job jobs/xxx

转播模式（默认，给了 --player）：OCR 右上角击杀提示，谁杀谁一清二楚。
本人视角模式（--mode pov）：认击杀提示的红框，不需要选手名。
"""
import argparse
import json
import os
import sys
from datetime import date

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from lib import feed, render, util


def pick_video(src, latest=False, min_minutes=5.0):
    return util.pick_video(src, latest=latest, min_minutes=min_minutes)


def default_job(video):
    stem = os.path.splitext(os.path.basename(video))[0]
    tag = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in stem)[:60]
    return os.path.join(util.out_root(), "%s-%s" % (date.today().isoformat(), tag))


def ensure_dirs(job):
    for d in ("recon", "out"):
        os.makedirs(os.path.join(job, d), exist_ok=True)


def cmd_scan(a):
    a.video = pick_video(a.video, latest=getattr(a, "latest", False),
                         min_minutes=getattr(a, "min_length", 5.0))
    job = a.job or default_job(a.video)
    ensure_dirs(job)
    feed.scan(a.video, job, roi=tuple(int(x) for x in a.roi.split(",")),
              fps=a.scan_fps, t0=a.start, t1=a.end)
    meta = json.load(open(os.path.join(job, "recon", "feed_scan.json"), encoding="utf-8"))
    roster = [r["name"] for r in meta["roster"]]
    print("任务目录:", job)
    print("识别到的选手（出现次数）:", "，".join(
        "%s×%d" % (r["name"], r["count"]) for r in meta["roster"][:12]))
    if roster:
        print("换人重剪不用重扫，直接: csgo_highlight.py plan --job \"%s\" --player <名字>" % job)
    return 0


def cmd_plan(a):
    job = a.job
    meta_path = os.path.join(job, "recon", "feed_scan.json")
    if not os.path.exists(meta_path):
        raise SystemExit("还没扫描：%s" % meta_path)
    meta = json.load(open(meta_path, encoding="utf-8"))
    rows = feed.load_rows(job)
    clips, kills, deaths, me, off_cam = feed.plan(
        rows, a.player, meta.get("roster"), pre=a.pre, post=a.post,
        join=a.join, maxlen=a.maxlen, video=meta.get("video"), pov=not getattr(a, "no_pov", False))
    if not clips:
        print("没找到 %s 的击杀。看看这些名字：" % a.player,
              "，".join(r["name"] for r in meta["roster"][:12]))
        return 1
    title = a.title or "%s 击杀集锦" % me["name"]
    feed.write_spec(job, meta["video"], clips, title, fps=a.fps,
                    width=meta["width"], height=meta["height"])
    feed.write_report(job, me["name"], clips, deaths, title, off_cam)
    total = sum(c["t1"] - c["t0"] for c in clips)
    print("%s：%d 段 / %d 杀 / %.1f 秒（识别为 %s）"
          % (title, len(clips), sum(len(c["victims"]) for c in clips), total, me["name"]))
    if off_cam:
        print("  导播没给到他的视角，丢掉 %d 处：%s"
              % (len(off_cam), "、".join("%.0fs" % x["t"] for x in off_cam[:12])))
    for i, c in enumerate(clips, 1):
        print("  S%02d %7.2f-%7.2f  %.1fs  %s  [%s]"
              % (i, c["t0"], c["t1"], c["t1"] - c["t0"], "、".join(c["victims"]), c["why"]))
    return 0


def cmd_cut(a):
    job = a.job
    spec = json.load(open(os.path.join(job, "spec.json"), encoding="utf-8"))
    name = getattr(a, "out", None) or ("%s-%dp%d.mp4" % (
        spec["meta"]["title"], spec["meta"]["height"], spec["meta"]["fps"]))
    out = render.render(job, name, encoder=a.encoder, cq=a.cq,
                        hwaccel=getattr(a, "hwaccel", "none"),
                        transition=not getattr(a, "no_transition", False))
    print("成片:", out)
    return 0


def cmd_pro(a):
    """剪职业选手：转播录像 + 名字 → OCR 认击杀提示。"""
    if getattr(a, "all", False):
        if not os.path.isdir(a.video):
            raise SystemExit("--all 要给一个装录像的文件夹")
        from lib import collection
        job = a.job or collection.default_job(a.player)
        res = collection.run(
            a.video, job, a.player, title=a.title, pre=a.pre, post=a.post,
            join=a.join, maxlen=a.maxlen, scan_fps=a.scan_fps,
            roi=tuple(int(x) for x in a.roi.split(",")), encoder=a.encoder)
        print("成片:", res["out"])
        print("共 %d 段 / %.1f 秒" % (res["clips"], res["seconds"]))
        return 0
    a.video = pick_video(a.video, latest=getattr(a, "latest", False),
                         min_minutes=getattr(a, "min_length", 5.0))
    job = a.job or default_job(a.video)
    ensure_dirs(job)
    if not a.player:
        raise SystemExit("剪职业选手要给名字，例如 --player ZywOo")
    if not a.skip_scan:
        cmd_scan(a)
    if cmd_plan(a) != 0:
        return 1
    return cmd_cut(a)


def cmd_self(a):
    """剪自己的：本人视角录像，认击杀提示红框，不需要名字。"""
    src = a.src
    job = a.job or default_job(src)
    ensure_dirs(job)
    from lib import killscan, plan as povplan
    if not a.skip_scan:
        killscan.main(src, job)
    povplan.main(job, a.fps, a.width, a.height, a.title or "我的击杀集锦")
    return cmd_cut(a)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="csgo_highlight", description="CS2 击杀集锦")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p):
        p.add_argument("--job", help="任务目录（默认 jobs/<日期>-<视频名>）")
        p.add_argument("--title", help="片名")
        p.add_argument("--fps", type=int, default=30)
        p.add_argument("--encoder", default="auto", choices=["auto", "nvenc", "x264"])
        p.add_argument("--hwaccel", default="none", choices=["none", "cuda"],
                       help="用 NVDEC 在显卡上解码（默认 CPU 解码）")
        p.add_argument("--cq", type=int, default=26, help="NVENC 画质，越小越好；x264 用固定 crf 20")

    p = sub.add_parser("pro", help="剪职业选手：转播录像 + 选手名")
    p.add_argument("video", help="转播录像，或只装了一个视频的文件夹")
    p.add_argument("--player", required=True, help="选手名，例如 ZywOo / NiKo")
    p.add_argument("--latest", action="store_true",
                   help="给文件夹时取里面最新的视频（下载完直接跑）")
    p.add_argument("--all", action="store_true",
                   help="合集模式：把文件夹里所有原始录像里他的击杀剪成一条长片")
    p.add_argument("--min-length", type=float, default=5.0,
                   help="文件夹模式下，短于这个分钟数的片子当作剪过的成片跳过（默认 5，0=不过滤）")
    p.add_argument("--skip-scan", action="store_true", help="沿用已有扫描（换人重剪时用）")
    p.add_argument("--scan-fps", type=float, default=1.0)
    p.add_argument("--roi", default="1450,88,470,240", help="击杀提示区域 x,y,w,h（1080p 坐标）")
    p.add_argument("--start", type=float, default=0.0)
    p.add_argument("--end", type=float, default=0.0)
    p.add_argument("--pre", type=float, default=5.0, help="击杀前留几秒")
    p.add_argument("--post", type=float, default=3.0, help="没死时击杀后留几秒")
    p.add_argument("--join", type=float, default=7.0, help="多近的两次击杀并成一段")
    p.add_argument("--maxlen", type=float, default=14.0, help="单段最长秒数")
    p.add_argument("--out")
    p.add_argument("--no-pov", action="store_true",
                   help="不筛视角：导播没给到本人也照剪（默认只剪画面里看得到的）")
    common(p)
    p.set_defaults(func=cmd_pro)

    p = sub.add_parser("self", help="剪自己的：本人视角录像（红框）")
    p.add_argument("src", help="录像文件或文件夹")
    p.add_argument("--skip-scan", action="store_true")
    p.add_argument("--width", type=int, default=1280)
    p.add_argument("--height", type=int, default=960)
    p.add_argument("--out")
    common(p)
    p.set_defaults(func=cmd_self, fps=60)

    p = sub.add_parser("scan", help="只扫描")
    p.add_argument("video")
    p.add_argument("--scan-fps", type=float, default=1.0)
    p.add_argument("--roi", default="1450,88,470,240")
    p.add_argument("--start", type=float, default=0.0)
    p.add_argument("--end", type=float, default=0.0)
    p.add_argument("--player")
    common(p)
    p.set_defaults(func=cmd_scan)

    p = sub.add_parser("plan", help="由扫描结果出剪辑单（换人只跑这一步）")
    p.add_argument("--player", required=True)
    p.add_argument("--pre", type=float, default=5.0)
    p.add_argument("--post", type=float, default=3.0)
    p.add_argument("--join", type=float, default=7.0)
    p.add_argument("--maxlen", type=float, default=14.0)
    common(p)
    p.set_defaults(func=cmd_plan)

    p = sub.add_parser("cut", help="按剪辑单出片")
    p.add_argument("--out")
    p.add_argument("--no-transition", action="store_true", help="不要转场，硬切")
    common(p)
    p.set_defaults(func=cmd_cut)

    a = ap.parse_args(argv)
    return a.func(a)


if __name__ == "__main__":
    sys.exit(main())
