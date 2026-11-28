#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""csgo-cut · MCP 工具（stdio 传输，手写 JSON-RPC，零框架依赖）

三个工具：
  csgo_scan  扫描素材：转播模式 OCR 右上角击杀提示，本人视角模式认红框
  csgo_plan  由扫描结果生成剪辑单（换选手只跑这一步）
  csgo_cut   一条龙：扫描 → 剪辑单 → 出片

转播模式只要给 player 名字，任何选手都能剪；不给名字则走本人视角红框模式。
"""
import json
import os
import sys
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from lib import feed, render, util

DEFAULT_JOB_ROOT = os.path.join(HERE, "jobs")


def _job(src, job):
    import datetime
    if job:
        return job
    stem = os.path.splitext(os.path.basename(src))[0]
    tag = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in stem)[:60]
    return os.path.join(DEFAULT_JOB_ROOT, datetime.date.today().isoformat() + "-" + tag)


VIDEO_EXT = (".mp4", ".mkv", ".mov", ".flv", ".ts", ".webm")


def _video(src):
    """src 可以是单个文件，也可以是只装了一个视频的文件夹。"""
    if os.path.isfile(src):
        return src
    vids = sorted(os.path.join(src, f) for f in os.listdir(src)
                  if f.lower().endswith(VIDEO_EXT))
    if len(vids) == 1:
        return vids[0]
    if not vids:
        raise SystemExit("这个文件夹里没有视频：%s" % src)
    raise SystemExit("文件夹里有 %d 个视频，请指定具体文件：%s"
                     % (len(vids), "、".join(os.path.basename(v) for v in vids[:6])))


def _mode(a):
    mode = a.get("mode") or "auto"
    if mode == "auto":
        return "broadcast" if a.get("player") else "pov"
    return mode


def tool_scan(a):
    src = a["src"]
    job = _job(src, a.get("job"))
    for d in ("recon", "out"):
        os.makedirs(os.path.join(job, d), exist_ok=True)
    if _mode(a) == "pov":
        from lib import killscan
        killscan.main(src, job)
        return "本人视角扫描完成：%s" % job
    src = _video(src)
    roi = a.get("roi")
    roi = tuple(int(x) for x in roi.split(",")) if roi else feed.ROI
    meta = feed.scan(src, job, roi=roi, fps=float(a.get("scan_fps") or 1.0))
    names = "，".join("%s×%d" % (r["name"], r["count"]) for r in meta["roster"][:12])
    return ("转播扫描完成：%s\n识别到的选手：%s\n换人重剪不用重扫，直接 csgo_plan。"
            % (job, names))


def tool_plan(a):
    job = a["job"]
    meta_path = os.path.join(job, "recon", "feed_scan.json")
    if not os.path.exists(meta_path):
        return "这个任务目录还没做转播扫描（缺 recon/feed_scan.json）。"
    meta = json.load(open(meta_path, encoding="utf-8"))
    rows = feed.load_rows(job)
    clips, kills, deaths, me = feed.plan(
        rows, a["player"], meta.get("roster"),
        pre=float(a.get("pre") or 5.0), post=float(a.get("post") or 3.0),
        join=float(a.get("join") or 7.0), maxlen=float(a.get("maxlen") or 14.0),
        video=meta.get("video"))
    if not clips:
        return "没找到 %s 的击杀。这份素材里出现过：%s" % (
            a["player"], "，".join(r["name"] for r in meta["roster"][:12]))
    title = a.get("title") or "%s 击杀集锦" % me["name"]
    feed.write_spec(job, meta["video"], clips, title, fps=int(a.get("fps") or 30),
                    width=meta["width"], height=meta["height"])
    feed.write_report(job, me["name"], clips, deaths, title)
    total = sum(c["t1"] - c["t0"] for c in clips)
    lines = ["%s：%d 段 / %d 杀 / %.1f 秒" % (title, len(clips),
             sum(len(c["victims"]) for c in clips), total)]
    for i, c in enumerate(clips, 1):
        lines.append("S%02d %.1f-%.1fs %.1fs %s [%s]" % (
            i, c["t0"], c["t1"], c["t1"] - c["t0"], "、".join(c["victims"]) or "?", c["why"]))
    return "\n".join(lines)


def tool_cut(a):
    src = a["src"]
    job = _job(src, a.get("job"))
    for d in ("recon", "out"):
        os.makedirs(os.path.join(job, d), exist_ok=True)
    if _mode(a) == "pov":
        from lib import killscan, plan as povplan
        if not a.get("skip_scan"):
            killscan.main(src, job)
        povplan.main(job, int(a.get("fps") or 30), 1280, 960,
                     a.get("title") or "击杀集锦")
    else:
        if not a.get("player"):
            return "转播模式要指定 player（选手名）。"
        src = _video(src)
        if not a.get("skip_scan"):
            scan_out = tool_scan(a)
        else:
            scan_out = "（沿用已有扫描）"
        plan_out = tool_plan(a)
        if plan_out.startswith("没找到"):
            return scan_out + "\n" + plan_out
    spec = json.load(open(os.path.join(job, "spec.json"), encoding="utf-8"))
    name = "%s-%dp%d.mp4" % (spec["meta"]["title"], spec["meta"]["height"],
                             spec["meta"]["fps"])
    out = render.render(job, name, encoder=a.get("encoder") or "auto")
    return "成片：%s" % out


TOOLS = [
    {
        "name": "csgo_scan",
        "description": "扫描素材。给 player 走转播模式：OCR 右上角击杀提示，把整份录像里的击杀都记下来"
                       "（换选手不用重扫）。不给 player 走本人视角模式：认击杀提示红框。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "src": {"type": "string", "description": "录像文件或文件夹"},
                "job": {"type": "string", "description": "任务目录（可选）"},
                "player": {"type": "string", "description": "选手名，比如 ZywOo / NiKo；给了就是转播模式"},
                "mode": {"type": "string", "enum": ["auto", "broadcast", "pov"]},
                "roi": {"type": "string", "description": "击杀提示区域 x,y,w,h（1080p 坐标），默认 1450,88,470,240"},
                "scan_fps": {"type": "number", "description": "每秒抽几帧，默认 1"},
            },
            "required": ["src"],
        },
    },
    {
        "name": "csgo_plan",
        "description": "由已有扫描结果生成剪辑单 spec.json。转播模式下换选手只跑这一步，"
                       "死亡感知：杀完很快阵亡就在死亡处收尾，不会干放。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "job": {"type": "string", "description": "任务目录"},
                "player": {"type": "string", "description": "选手名"},
                "title": {"type": "string", "description": "片名"},
                "fps": {"type": "integer", "description": "输出帧率，默认 30"},
                "pre": {"type": "number", "description": "击杀前留几秒，默认 5"},
                "post": {"type": "number", "description": "没阵亡时击杀后留几秒，默认 3"},
                "join": {"type": "number", "description": "多近的两次击杀并成一段，默认 7"},
                "maxlen": {"type": "number", "description": "单段最长秒数，默认 14"},
            },
            "required": ["job", "player"],
        },
    },
    {
        "name": "csgo_cut",
        "description": "一条龙：扫描 → 剪辑单 → 出片。给 player 就是「剪某人的击杀」（转播 OCR），"
                       "不给就是「剪我自己的击杀」（本人视角红框）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "src": {"type": "string", "description": "录像文件或文件夹"},
                "player": {"type": "string", "description": "选手名"},
                "job": {"type": "string", "description": "任务目录（可选）"},
                "title": {"type": "string", "description": "片名"},
                "mode": {"type": "string", "enum": ["auto", "broadcast", "pov"]},
                "skip_scan": {"type": "boolean", "description": "沿用已有扫描结果"},
                "pre": {"type": "number"},
                "post": {"type": "number"},
                "encoder": {"type": "string", "enum": ["auto", "nvenc", "x264"]},
            },
            "required": ["src"],
        },
    },
]

HANDLERS = {"csgo_scan": tool_scan, "csgo_plan": tool_plan, "csgo_cut": tool_cut}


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
                        "serverInfo": {"name": "csgo-cut", "version": "2.0.0"}})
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
