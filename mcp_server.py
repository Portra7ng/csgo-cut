#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""csgo-cut · MCP 工具（stdio 传输，手写 JSON-RPC，零框架依赖）

两个入口，对应两种活：
  csgo_pro   剪职业选手——给转播录像 + 选手名，OCR 认右上角击杀提示
  csgo_self  剪自己的——给本人视角录像，认击杀提示的红框

两个工具都按「扫描 → 剪辑单 → 出片」走，skip_scan=true 可跳过扫描直接换人重剪。
"""
import json
import os
import sys
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from lib import feed, render, util

VIDEO_EXT = (".mp4", ".mkv", ".mov", ".flv", ".ts", ".webm")


def _job(src, job):
    import datetime
    if job:
        return job
    stem = os.path.splitext(os.path.basename(os.path.normpath(src)))[0]
    tag = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in stem)[:60]
    return os.path.join(util.out_root(), datetime.date.today().isoformat() + "-" + tag)


def _video(src, latest=False, min_minutes=5.0):
    """src 可以是单个文件，也可以是文件夹；文件夹里自动跳过剪过的成片。"""
    return util.pick_video(src, latest=latest, min_minutes=min_minutes)


def _pro_scan(video, job, a):
    roi = a.get("roi")
    roi = tuple(int(x) for x in roi.split(",")) if roi else feed.ROI
    meta = feed.scan(video, job, roi=roi, fps=float(a.get("scan_fps") or 1.0))
    return meta


def tool_pro(a):
    if a.get("all") and os.path.isdir(a["src"]):
        from lib import collection
        player = (a.get("player") or "").strip()
        if not player:
            return "合集模式也要给 player 名字。"
        job = a.get("job") or collection.default_job(player)
        roi = a.get("roi")
        roi = tuple(int(x) for x in roi.split(",")) if roi else feed.ROI
        res = collection.run(a["src"], job, player, title=a.get("title"),
                             pre=float(a.get("pre") or 5.0),
                             post=float(a.get("post") or 3.0),
                             join=float(a.get("join") or 7.0),
                             maxlen=float(a.get("maxlen") or 14.0),
                             scan_fps=float(a.get("scan_fps") or 1.0),
                             roi=roi, encoder=a.get("encoder") or "auto")
        lines = ["%s：%d 段 / %.1f 秒 → %s" % (
            a.get("title") or "%s 击杀合集" % player,
            res["clips"], res["seconds"], res["out"])]
        for s0 in res["summary"]:
            lines.append("  %-50s %2d 段 / %2d 杀" % (
                os.path.basename(s0["video"])[:50], s0["clips"], s0["kills"]))
        return "\n".join(lines)
    video = _video(a["src"], latest=bool(a.get("latest")),
                   min_minutes=float(a.get("min_length") or 5.0))
    job = _job(video, a.get("job"))
    for d in ("recon", "out"):
        os.makedirs(os.path.join(job, d), exist_ok=True)
    player = (a.get("player") or "").strip()
    if not player:
        return "剪职业选手要给 player 名字，比如 ZywOo / NiKo / m0NESY。"

    if a.get("skip_scan"):
        meta_path = os.path.join(job, "recon", "feed_scan.json")
        if not os.path.exists(meta_path):
            return "这个任务目录还没有扫描结果，去掉 skip_scan 先扫一遍。"
        meta = json.load(open(meta_path, encoding="utf-8"))
    else:
        meta = _pro_scan(video, job, a)

    rows = feed.load_rows(job)
    clips, kills, deaths, me, off_cam = feed.plan(
        rows, player, meta.get("roster"),
        pre=float(a.get("pre") or 5.0), post=float(a.get("post") or 3.0),
        join=float(a.get("join") or 7.0), maxlen=float(a.get("maxlen") or 14.0),
        video=meta.get("video"), pov=not a.get("no_pov"))
    if not clips:
        return "没找到 %s 的击杀。这份素材里出现过：%s" % (
            player, "，".join(r["name"] for r in meta["roster"][:12]))

    title = a.get("title") or "%s 击杀集锦" % me["name"]
    feed.write_spec(job, meta["video"], clips, title, fps=30,
                    width=meta["width"], height=meta["height"])
    feed.write_report(job, me["name"], clips, deaths, title, off_cam)
    name = "%s-%dp30.mp4" % (title, meta["height"])
    out = render.render(job, name, encoder=a.get("encoder") or "auto")
    total = sum(c["t1"] - c["t0"] for c in clips)
    msg = "%s：%d 段 / %d 杀 / %.1f 秒 → %s" % (
        title, len(clips), sum(len(c["victims"]) for c in clips), total, out)
    if off_cam:
        msg += "\n（导播没给到他的视角，丢掉 %d 处）" % len(off_cam)
    return msg


def tool_self(a):
    src = a["src"]
    job = _job(src, a.get("job"))
    for d in ("recon", "out"):
        os.makedirs(os.path.join(job, d), exist_ok=True)
    from lib import killscan, plan as povplan
    if not a.get("skip_scan"):
        killscan.main(src, job)
    fps = int(a.get("fps") or 60)
    w = int(a.get("width") or 1280)
    h = int(a.get("height") or 960)
    title = a.get("title") or "我的击杀集锦"
    povplan.main(job, fps, w, h, title)
    name = "%s-%dp%d.mp4" % (title, h, fps)
    out = render.render(job, name, encoder=a.get("encoder") or "auto")
    return "成片：%s" % out


TOOLS = [
    {
        "name": "csgo_pro",
        "description": "剪职业选手的击杀：给赛事转播录像 + 选手名，OCR 读右上角击杀提示，"
                       "自动认出素材里出现过的所有选手；只剪导播把视角给到他的那几枪"
                       "（读屏幕正下方的观战选手名），杀完很快阵亡时在死亡处收尾，"
                       "并剔除转播回放。同一份素材换人重剪传 skip_scan=true，不用重扫。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "src": {"type": "string", "description": "转播录像文件，或只装了一个视频的文件夹"},
                "player": {"type": "string", "description": "选手名，比如 ZywOo / NiKo / m0NESY"},
                "job": {"type": "string", "description": "任务目录（可选）"},
                "title": {"type": "string", "description": "片名"},
                "skip_scan": {"type": "boolean", "description": "沿用已有扫描结果（换人重剪时用）"},
                "pre": {"type": "number", "description": "击杀前留几秒，默认 5"},
                "post": {"type": "number", "description": "没阵亡时击杀后留几秒，默认 3"},
                "join": {"type": "number", "description": "多近的两次击杀并成一段，默认 7"},
                "maxlen": {"type": "number", "description": "单段最长秒数，默认 14"},
                "scan_fps": {"type": "number", "description": "扫描时每秒抽几帧，默认 1"},
                "roi": {"type": "string",
                        "description": "击杀提示区域 x,y,w,h（1080p 坐标），默认 1450,88,470,240"},
                "encoder": {"type": "string", "enum": ["auto", "nvenc", "x264"]},
                "all": {"type": "boolean",
                        "description": "合集模式：src 是文件夹时，把里面所有原始录像里他的击杀剪成一条长片"},
                "latest": {"type": "boolean",
                           "description": "src 是文件夹时，取里面最新的新录像（下载完直接剪）"},
                "min_length": {"type": "number",
                               "description": "文件夹模式下短于这个分钟数的片子当作剪过的成片跳过，默认 5"},
                "no_pov": {"type": "boolean",
                           "description": "不筛视角：导播没给到本人也照剪（默认只剪画面里看得到的）"},
            },
            "required": ["src", "player"],
        },
    },
    {
        "name": "csgo_self",
        "description": "剪自己的击杀：给本人视角的录像（录屏/回放），认击杀提示的红框，不需要选手名。"
                       "会按提示条自动切片、排掉死亡镜头、合并连杀。默认输出 4:3 1280x960。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "src": {"type": "string", "description": "录像文件，或装满录像的文件夹"},
                "job": {"type": "string", "description": "任务目录（可选）"},
                "title": {"type": "string", "description": "片名，默认「我的击杀集锦」"},
                "skip_scan": {"type": "boolean", "description": "沿用已有红框扫描结果"},
                "fps": {"type": "integer", "description": "输出帧率，默认 60"},
                "width": {"type": "integer", "description": "输出宽，默认 1280"},
                "height": {"type": "integer", "description": "输出高，默认 960"},
                "encoder": {"type": "string", "enum": ["auto", "nvenc", "x264"]},
            },
            "required": ["src"],
        },
    },
]

HANDLERS = {"csgo_pro": tool_pro, "csgo_self": tool_self}


def reply(rid, result):
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": rid, "result": result},
                                ensure_ascii=False) + "\n")
    sys.stdout.flush()


def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except Exception:
            continue
        method = msg.get("method")
        rid = msg.get("id")
        if method == "initialize":
            reply(rid, {"protocolVersion": "2024-11-05",
                        "capabilities": {"tools": {}},
                        "serverInfo": {"name": "csgo-cut", "version": "2.5.1"}})
        elif method == "notifications/initialized":
            continue
        elif method == "tools/list":
            reply(rid, {"tools": TOOLS})
        elif method == "tools/call":
            params = msg.get("params") or {}
            name = params.get("name")
            args = params.get("arguments") or {}
            fn = HANDLERS.get(name)
            if not fn:
                reply(rid, {"content": [{"type": "text", "text": "未知工具: %s" % name}],
                            "isError": True})
                continue
            try:
                # 库函数会往 stdout 打印进度；MCP 的 stdout 是协议通道，先挪到 stderr
                _out = sys.stdout
                sys.stdout = sys.stderr
                try:
                    text = fn(args)
                finally:
                    sys.stdout = _out
                reply(rid, {"content": [{"type": "text", "text": text or "(no output)"}],
                            "isError": False})
            except SystemExit as e:
                reply(rid, {"content": [{"type": "text", "text": str(e)}], "isError": True})
            except Exception as e:
                reply(rid, {"content": [{"type": "text",
                                         "text": "%s: %s\n%s" % (type(e).__name__, e,
                                                                 traceback.format_exc()[-1200:])}],
                            "isError": True})
        elif rid is not None:
            reply(rid, {})


if __name__ == "__main__":
    main()
