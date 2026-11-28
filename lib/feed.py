# -*- coding: utf-8 -*-
"""赛事转播：右上角击杀提示的 OCR 扫描 + 任意选手的剪辑单。

设计要点
--------
* 扫描只做一次，结果落盘（recon/feed_ocr.jsonl）。之后换选手名只是重新算剪辑单，
  不用再花几分钟 OCR。
* 只认每行最左边的名字为击杀者（`+` 后面是助攻），所以「当助攻」「被击杀」都不会误判。
* 剪辑单带死亡感知：杀完人之后如果他很快死了，就在死亡后 0.7s 收尾，而不是干放 4 秒。
"""
import json
import logging
import os
import re
import shutil
import subprocess
import tempfile

import numpy as np
from PIL import Image
from rapidfuzz import fuzz

from . import util

logging.getLogger("RapidOCR").setLevel(logging.ERROR)

# BLAST 这版 1080p 转播 HUD 的实测值；换 HUD 就改这里或命令行参数
ROI = (1450, 88, 470, 240)      # x, y, w, h（y 从 88 起是为了避开 y15-84 的台标）
ROW_PITCH = 44
SCALE = 3


def extract(video, work, roi, fps, t0=0.0, t1=0.0):
    x, y, w, h = roi
    cmd = [util.FFMPEG, "-nostdin", "-v", "error", "-y"]
    if t0:
        cmd += ["-ss", "%.3f" % t0]
    if t1:
        cmd += ["-to", "%.3f" % t1]
    cmd += ["-i", video, "-vf", "fps=%g,crop=%d:%d:%d:%d" % (fps, w, h, x, y),
            "-start_number", "0", os.path.join(work, "f_%05d.png")]
    util.check(cmd)


def parse(res):
    items = []
    if res.txts:
        for txt, sc, bx in zip(res.txts, res.scores, res.boxes):
            ys = [p[1] for p in bx]
            xs = [p[0] for p in bx]
            items.append({"t": txt, "s": round(float(sc), 2),
                          "x": round(min(xs) / SCALE), "x2": round(max(xs) / SCALE),
                          "y": round((min(ys) + max(ys)) / (2 * SCALE))})
    items.sort(key=lambda d: (d["y"], d["x"]))
    rows = []
    for it in items:
        if rows and abs(it["y"] - rows[-1]["y"]) <= 12:
            rows[-1]["items"].append(it)
        else:
            rows.append({"y": it["y"], "items": [it]})
    for r in rows:
        r["items"].sort(key=lambda d: d["x"])
    return rows


def has_text(a):
    lum = a.mean(2)
    sat = a.max(2) - a.min(2)
    return int(((lum > 190) & (sat < 50)).sum()) >= 20


def scan(video, job, roi=ROI, fps=1.0, t0=0.0, t1=0.0, quiet=False):
    """抽帧 + OCR，写 recon/feed_ocr.jsonl 和 recon/feed_scan.json。"""
    from rapidocr import RapidOCR

    info = util.probe(video)
    sx, sy = info["width"] / 1920.0, info["height"] / 1080.0
    r = (int(roi[0] * sx), int(roi[1] * sy), int(roi[2] * sx), int(roi[3] * sy))
    recon = os.path.join(job, "recon")
    os.makedirs(recon, exist_ok=True)

    work = tempfile.mkdtemp(prefix="csgo_feed_")
    ocr = RapidOCR()
    try:
        if not quiet:
            print("抽帧 …", flush=True)
        extract(video, work, r, fps, t0, t1)
        files = sorted(f for f in os.listdir(work) if f.startswith("f_"))
        if not quiet:
            print("共 %d 帧，OCR …" % len(files), flush=True)
        out = os.path.join(recon, "feed_ocr.jsonl")
        n = 0
        with open(out, "w", encoding="utf-8") as fh:
            for i, name in enumerate(files):
                img = Image.open(os.path.join(work, name)).convert("RGB")
                a = np.asarray(img).astype(np.int16)
                if not has_text(a):
                    continue
                big = img.resize((img.width * SCALE, img.height * SCALE), Image.LANCZOS)
                rows = parse(ocr(np.asarray(big)))
                if not rows:
                    continue
                fh.write(json.dumps({"i": i, "t": round(t0 + i / fps, 3), "rows": rows},
                                    ensure_ascii=False) + "\n")
                n += 1
                if not quiet and n % 100 == 0:
                    print("  %d 行" % n, flush=True)
        meta = {"video": os.path.abspath(video), "width": info["width"],
                "height": info["height"], "fps": info["fps"], "duration": info["duration"],
                "roi": list(r), "sample_fps": fps, "seconds_with_text": n,
                "roster": build_roster(load_rows(job))}
        json.dump(meta, open(os.path.join(recon, "feed_scan.json"), "w", encoding="utf-8"),
                  ensure_ascii=False, indent=1)
        if not quiet:
            print("扫描完成：%d 秒有文字，可识别选手 %d 人"
                  % (n, len(meta["roster"])))
        return meta
    finally:
        shutil.rmtree(work, ignore_errors=True)


def load_rows(job):
    p = os.path.join(job, "recon", "feed_ocr.jsonl")
    with open(p, encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def first_word(txt):
    return re.split(r"[+|/\s]", txt.strip())[0]


def last_word(txt):
    parts = [p for p in re.split(r"\s+", txt.strip()) if p]
    return parts[-1] if parts else ""


def build_roster(rows, min_count=4):
    """从提示条里统计出现的名字，聚成选手表。含台标噪声也无所谓。"""
    raw = {}
    for fr in rows:
        for row in fr["rows"]:
            its = row["items"]
            if len(its) < 2:
                continue
            for tok in (its[0]["t"], its[-1]["t"]):
                word = first_word(tok)
                n = util.norm(word)
                if 2 <= len(n) <= 14:
                    d = raw.setdefault(n, {})
                    d[word.strip()] = d.get(word.strip(), 0) + 1
    clusters = []
    for n, variants in sorted(raw.items(), key=lambda x: -sum(x[1].values())):
        total = sum(variants.values())
        for c in clusters:
            if fuzz.ratio(n, c["norm"]) >= 78:
                c["count"] += total
                for k, v in variants.items():
                    c["variants"][k] = c["variants"].get(k, 0) + v
                break
        else:
            clusters.append({"norm": n, "count": total, "variants": dict(variants)})
    out = []
    for c in clusters:
        if c["count"] < min_count:
            continue
        name = pretty_name(c["variants"])
        out.append({"name": name, "norm": c["norm"], "count": c["count"],
                    "variants": sorted(c["variants"], key=lambda k: -c["variants"][k])[:5]})
    out.sort(key=lambda d: -d["count"])
    return out


def pretty_name(variants):
    """挑一个好看的写法：优先大小写混排、不含数字的那个。"""
    def score(item):
        word, cnt = item
        nice = 2 if (any(ch.isupper() for ch in word) and any(ch.islower() for ch in word)) else 1
        clean = 0 if any(ch.isdigit() for ch in word) else 1
        return cnt * nice * (3 if clean else 1)
    return max(variants.items(), key=score)[0]


def resolve(name, roster, threshold=82):
    """把用户给的名字落到选手表里的正式写法；认不出就返回 None。"""
    n = util.norm(name)
    if not n:
        return None
    best, score = None, 0
    for r in roster:
        s = fuzz.ratio(n, r["norm"])
        if n == r["norm"]:
            s = 100
        if s > score:
            best, score = r, s
    if best and score >= threshold:
        return dict(best, score=score)
    return None


def tail_name(txt, roster):
    """从右往左在文本尾巴上找选手名：能拆开被 OCR 粘在一起的 "apEXkarrigan"。"""
    n = util.norm(txt)
    best = None
    for r in roster:
        rn = r["norm"]
        if len(rn) >= 3 and n.endswith(rn):
            if best is None or len(rn) > len(best["norm"]):
                best = r
    return best["name"] if best else None


def canon(tok, roster):
    """把 OCR 出来的名字归到选手表；不认识的返回归一化原文。"""
    n = util.norm(first_word(tok))
    if not n:
        return None
    for r in roster:
        if n == r["norm"] or (n.startswith(r["norm"][:2]) and fuzz.ratio(n, r["norm"]) >= 80):
            return r["name"]
    return n


def plan(rows, player, roster=None, pre=5.0, post=3.0, join=7.0,
         maxlen=14.0, death_tail=2.0, death_window=6.0, feed_life=6.0,
         video=None, quiet=False, pov=True):
    """算镜头。返回 (clips, kills, deaths, note)。

    收尾优先级：击杀后 death_window 秒内本人阵亡 → 死亡 + death_tail；
    否则 → 最后一杀 + post；总长不超过 maxlen。
    """
    roster = roster or build_roster(rows)
    me = resolve(player, roster)
    if me is None:                       # 名字不在表里：退化成归一化直配
        me = {"name": player, "norm": util.norm(player)}
    target = me["norm"]

    def is_me(tok):
        n = util.norm(first_word(tok))
        if not n:
            return False
        if n == target or fuzz.ratio(n, target) >= 85:
            return True
        return n.startswith(target) and len(n) > len(target)   # 名字被粘在一起时也能认

    kills, deaths = [], []
    for fr in rows:
        t = fr["t"]
        for row in fr["rows"]:
            its = sorted(row["items"], key=lambda d: d["x"])
            if not its:
                continue
            # 真·击杀行的几何特征：受害者名字右对齐贴边（x2≈445），
            # 整行从左侧 110px 之后开始。缺受害者的行、屏幕中央的杂字都被排除。
            if its[-1]["x2"] < 430 or its[0]["x"] < 110:
                continue
            killer = first_word(its[0]["t"])
            victim = tail_name(its[-1]["t"], roster)
            me_victim = bool(victim) and is_me(victim)
            if me_victim:
                deaths.append({"t": t})
            elif is_me(killer):
                kills.append({"t": t, "victim": victim})

    # 同一次击杀的提示会在屏幕上停几秒：同名受害者 6 秒内只算一次；
    # 名字没读出来的，只要最近几秒已经算过一次，也并进去。
    kills.sort(key=lambda d: d["t"])
    uniq = []
    for k in kills:
        dup = False
        for u in reversed(uniq):
            if k["t"] - u["t"] > feed_life:
                break
            if k["victim"] and u["victim"] and k["victim"] == u["victim"]:
                dup = True
                break
            if not k["victim"] and k["t"] - u["t"] <= 4.0:
                dup = True
                break
        if not dup:
            uniq.append(k)
    kills = uniq

    deaths.sort(key=lambda d: d["t"])
    uniq = []
    for d in deaths:
        if uniq and d["t"] - uniq[-1]["t"] <= feed_life:
            continue
        uniq.append(d)
    deaths = uniq

    # 连杀并成一段
    bursts = []
    for k in kills:
        if bursts and k["t"] - bursts[-1]["last"] <= join:
            bursts[-1]["kills"].append(k)
            bursts[-1]["last"] = k["t"]
        else:
            bursts.append({"first": k["t"], "last": k["t"], "kills": [k]})

    replays, off_cam = [], []
    ocr = None
    if video:
        bursts, replays = drop_replays(video, bursts, quiet=quiet)
        from rapidocr import RapidOCR
        ocr = RapidOCR()
        if pov:
            cache, keep = {}, []
            for b in bursts:
                t = b["first"]
                who = None
                for dt in (0.0, -0.7):
                    who = observed(video, t + dt, ocr, roster, cache)
                    if who is not None:
                        break
                if who != me["name"]:
                    off_cam.append({"t": t, "who": who})
                    continue
                # 视角给他的区间：从切到他开始，到切走/阵亡为止
                s0, e0 = t, t
                for _ in range(12):
                    if observed(video, s0 - 1.0, ocr, roster, cache) != me["name"]:
                        break
                    s0 -= 1.0
                for _ in range(10):
                    if observed(video, e0 + 1.0, ocr, roster, cache) != me["name"]:
                        break
                    e0 += 1.0
                b["pov_s"], b["pov_e"] = s0, e0
                keep.append(b)
            bursts = keep

    clips, prev_end, prev_death = [], -1e9, -1e9
    for b in bursts:
        d = next((x["t"] for x in deaths
                  if b["last"] < x["t"] <= b["last"] + death_window), None)
        # 统一节奏：最后一杀后至少停 post 秒（默认 3）；他若在这个窗口里阵亡，
        # 就顺延到死亡 + death_tail（默认 2）。这样每段尾巴看起来差不多长。
        end, why = b["last"] + post, "存活"
        if d is not None and d <= b["last"] + post:
            end, why = max(end, d + death_tail), "击杀后阵亡"
        if "pov_e" in b:                      # 镜头切走了也允许再撑 2.5 秒
            end = min(end, b["pov_e"] + 2.5, b["first"] + 12.0)
        end = min(end, b["last"] + maxlen)
        if ocr is not None:                   # 收尾别停在导播切走的桌面镜头上
            for _ in range(10):
                if is_gameplay(video, max(0.0, end - 0.05), ocr):
                    break
                end -= 0.4
            end = max(end, b["last"] + 0.8)
        base_pre = max(pre, 12.0) if "pov_s" in b else pre
        start = max(0.0, b["first"] - base_pre)
        if "pov_s" in b:
            start = max(start, b["pov_s"] - 0.2)
        start = max(start, prev_end + 0.25, prev_death + 1.0)
        if end - start < 2.5:                 # 杀完立刻死：至少留 2.5 秒
            start = max(0.0, end - 2.5)
        if ocr is not None:                   # 开头也别从桌面镜头切进来
            for _ in range(6):
                if is_gameplay(video, start + 0.2, ocr):
                    break
                start += 0.5
            start = min(start, end - 2.0)
        seen, vs = set(), []
        for k in b["kills"]:
            if k["victim"] and k["victim"] not in seen:
                seen.add(k["victim"])
                vs.append(k["victim"])
        clips.append({"t0": round(start, 2), "t1": round(end, 2),
                      "kill": b["first"], "victims": vs, "why": why})
        prev_end = end
        prev_death = max([prev_death] + [x["t"] for x in deaths if x["t"] < end])

    if ocr is not None:
        clean = []
        for c in clips:
            span = (c["t0"] + 0.8, (c["t0"] + c["t1"]) / 2.0, max(c["t0"] + 1.0, c["t1"] - 0.8))
            if any(is_replay(video, tt, ocr) for tt in span):
                replays.append({"first": c["kill"], "replay_clip": True})
                continue
            clean.append(c)
        clips = clean
    me = dict(me, name=player)
    return clips, kills, deaths, me, off_cam


def is_replay(video, t, ocr):
    """转播回放左上角有红底 REPLAY；OCR 常读成 BEPLAY/REPLAV，用相似度认。
    转播回放有时比提示条晚一两秒才打标，所以往后多查两次。"""
    for probe in (t, t + 2.0, t + 4.0):
        p = os.path.join(tempfile.gettempdir(), "csgo_replay_%d.png" % os.getpid())
        subprocess.run([util.FFMPEG, "-nostdin", "-v", "error", "-ss", "%.2f" % probe,
                        "-i", video, "-vf", "crop=320:64:0:0,scale=1280:256:flags=lanczos",
                        "-frames:v", "1", "-y", p], check=True)
        try:
            r = ocr(p)
            for txt in (r.txts or []):
                n = util.norm(txt)
                if not n:
                    continue
                if ("replay" in n or n.startswith("rep")) and fuzz.ratio(n, "replay") >= 55:
                    return True
        finally:
            if os.path.exists(p):
                os.remove(p)
    return False


OBS_ROI = (850, 1016, 230, 48)      # 屏幕正下方「当前视角选手」血条条的名字区


def observed(video, t, ocr, roster, cache=None):
    """导播现在把视角给了谁。读不出来返回 None（选手特写/桌面镜头）。"""
    key = round(t, 1)
    if cache is not None and key in cache:
        return cache[key]
    p = os.path.join(tempfile.gettempdir(), "csgo_obs_%d.png" % os.getpid())
    x, y, w, h = OBS_ROI
    subprocess.run([util.FFMPEG, "-nostdin", "-v", "error", "-ss", "%.2f" % t,
                    "-i", video, "-vf", "crop=%d:%d:%d:%d,scale=%d:%d:flags=lanczos"
                    % (w, h, x, y, w * 4, h * 4), "-frames:v", "1", "-y", p], check=True)
    name = None
    try:
        r = ocr(p)
        best, score = None, 0.0
        for tok in (r.txts or []):
            n = util.norm(tok)
            if len(n) < 3:
                continue
            for it in roster:
                sc = 100.0 if n == it["norm"] else fuzz.ratio(n, it["norm"])
                if sc > score:
                    best, score = it["name"], sc
        if score >= 70:
            name = best
    finally:
        if os.path.exists(p):
            os.remove(p)
    if cache is not None:
        cache[key] = name
    return name


def is_gameplay(video, t, ocr):
    """比赛画面顶部有 ROUND n/24 和回合计时；桌面/选手特写没有。"""
    p = os.path.join(tempfile.gettempdir(), "csgo_hud_%d.png" % os.getpid())
    subprocess.run([util.FFMPEG, "-nostdin", "-v", "error", "-ss", "%.2f" % t,
                    "-i", video, "-vf", "crop=400:56:640:4,scale=1600:224:flags=lanczos",
                    "-frames:v", "1", "-y", p], check=True)
    try:
        r = ocr(p)
        text = " ".join(r.txts or [])
        return bool(re.search(r"ROUND|\d\s*[:.]\s*\d\d", text, re.I))
    finally:
        if os.path.exists(p):
            os.remove(p)


def drop_replays(video, bursts, quiet=False, window=90.0):
    """去掉转播回放。回放里出现的击杀通常实时已经剪过一次；
    但如果这一段回放在前后 window 秒内找不到同名受害者的实时版本，
    说明实时那一下没认出来——宁可用回放也不漏杀。"""
    from rapidocr import RapidOCR
    ocr = RapidOCR()
    keep, dropped = [], []
    for b in bursts:
        if not is_replay(video, b["first"], ocr):
            keep.append(b)
            continue
        victims = {k["victim"] for k in b["kills"] if k["victim"]}
        seen = any(abs(b["first"] - o["first"]) <= window
                   and victims & {k["victim"] for k in o["kills"] if k["victim"]}
                   for o in keep)
        if seen:
            dropped.append(b)
        else:
            b["replay_only"] = True
            keep.append(b)
    if dropped and not quiet:
        print("  剔除 %d 段转播回放：%s" % (len(dropped),
              "、".join("%.0fs" % b["first"] for b in dropped)))
    return keep, dropped


def write_spec(job, video, clips, title, fps=30, width=1920, height=1080):
    shots = []
    for i, c in enumerate(clips, 1):
        shots.append({"id": "S%02d" % i, "src": os.path.abspath(video),
                      "in": c["t0"], "dur": round(c["t1"] - c["t0"], 2)})
    spec = {"meta": {"title": title, "fps": fps, "width": width, "height": height,
                     "look": "neutral", "deliver": "auto"}, "shots": shots}
    json.dump(spec, open(os.path.join(job, "spec.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    return spec


def write_report(job, player, clips, deaths, title, off_cam=None):
    total = sum(c["t1"] - c["t0"] for c in clips)
    lines = ["# %s 击杀清单" % player, "",
             "| # | 击杀 | 入点 | 出点 | 时长 | 受害者 | 收尾 |",
             "|---|---|---|---|---|---|---|"]
    for i, c in enumerate(clips, 1):
        lines.append("| S%02d | %.0fs | %.2fs | %.2fs | %.1fs | %s | %s |"
                     % (i, c["kill"], c["t0"], c["t1"], c["t1"] - c["t0"],
                        "、".join(c["victims"]), c["why"]))
    lines += ["", "共 %d 段 / %d 杀 / %.1f 秒。" % (len(clips),
              sum(len(c["victims"]) for c in clips), total)]
    if off_cam:
        lines += ["", "导播没把视角给他、因此没剪的击杀：%d 处（%s）"
                  % (len(off_cam), "、".join("%.0fs" % x["t"] for x in off_cam))]
    p = os.path.join(job, "recon", "kills.md")
    open(p, "w", encoding="utf-8").write("\n".join(lines) + "\n")
    return p
