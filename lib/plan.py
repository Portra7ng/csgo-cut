# -*- coding: utf-8 -*-
"""把红框段整理成镜头单和剪辑单。

用法: python plan.py <任务目录> [--fps 60] [--width 1280] [--height 960]

做四件事：
  1. 合并相邻红框段（同一条提示会闪烁）
  2. 褪色检测：CS2 死亡镜头会去掉饱和度，据此排掉「我被打死」
  3. 去重：同一处提示 8 秒内的重复出现只算一次
  4. 相邻击杀合并成一个镜头（双杀），并写出 spec.json
"""
import argparse
import json
import os
import subprocess

import numpy as np

FF = os.environ.get("CSGO_FFMPEG") or "ffmpeg"
MERGE_GAP = 0.7          # 红框闪烁合并阈值
DEDUPE_SEC = 8.0         # 击杀提示停留约 8 秒，窗口内的重复只算一次
PRE = 2.0                # 镜头在击杀前多少秒开始
POST = 1.2               # 击杀后多少秒结束
MAXLEN = 3.0             # 单镜头在击杀后再撑多久（连杀时用到）
JOIN = 2.6               # 两次击杀间隔小于此值 → 并成一个镜头（双杀）
DESAT_DROP = 0.45        # 饱和度掉这么多 = 死亡镜头（实测击杀 0~6%，死亡 51%）


def curve(path, t0, t1, fps=10, w=160, h=120):
    p = subprocess.run([FF, "-nostdin", "-v", "error", "-ss", "%.3f" % max(0, t0),
                        "-t", "%.3f" % max(0.2, t1 - t0), "-i", path, "-an",
                        "-vf", "fps=%d,scale=%d:%d,format=rgb24" % (fps, w, h),
                        "-f", "rawvideo", "-"], capture_output=True, check=True)
    a = np.frombuffer(p.stdout, dtype=np.uint8)
    a = a[:(a.size // (w * h * 3)) * (w * h * 3)].reshape(-1, h, w, 3).astype(np.float32)
    mx, mn = a.max(axis=3), a.min(axis=3)
    return ((mx - mn) / np.maximum(mx, 1.0)).mean(axis=(1, 2))


def desat_drop(path, tk):
    sat = curve(path, tk - 1.2, tk + 1.4)
    if sat.size < 6:
        return 0.0
    n = len(sat)
    pre = float(np.mean(sat[:max(1, int(n * 0.35))]))
    post = float(np.mean(sat[int(n * 0.72):]))
    return (pre - post) / max(pre, 1e-6)


def merge(segs, gap=MERGE_GAP):
    out, cur = [], None
    for s in segs:
        if cur and s["t0"] - cur["t1"] < gap:
            cur["t1"] = s["t1"]
            cur["maxrows"] = max(cur["maxrows"], s["maxrows"])
        else:
            if cur:
                out.append(cur)
            cur = dict(s)
    if cur:
        out.append(cur)
    for e in out:
        e["dur"] = round(e["t1"] - e["t0"], 2)
    return out


def main(job, fps, W, H, title):
    recon = os.path.join(job, "recon")
    scan = json.load(open(os.path.join(recon, "killscan.json"), encoding="utf-8"))
    kills, dropped = [], []

    # 人工排除表：<job>/recon/exclude.json
    #   {"files": ["文件名片段"], "times": {"文件名片段": [12.3, 45.6]}}
    # 用于排掉颜色启发式没挡住的红块（烟雾、路牌），以及整段不想用的素材。
    ex_path = os.path.join(recon, "exclude.json")
    ex = json.load(open(ex_path, encoding="utf-8")) if os.path.exists(ex_path) else {}
    ex_files = ex.get("files") or []
    ex_times = ex.get("times") or {}

    for fi, row in enumerate(scan, 1):
        if any(s in row["file"] for s in ex_files):
            print("排除整段: %s" % row["file"][:40])
            continue
        bad_times = []
        for k, v in ex_times.items():
            if k in row["file"]:
                bad_times.extend(v)
        evs = merge(row["segments"])
        last = -1e9
        for e in evs:
            if any(abs(e["t0"] - b) < 1.0 for b in bad_times):
                dropped.append(dict(e, file=row["file"], why="人工排除"))
                continue
            if e["t0"] - last < DEDUPE_SEC:
                dropped.append(dict(e, file=row["file"], why="同一提示重复"))
                continue
            drop = desat_drop(row["src"], e["t0"])
            if drop > DESAT_DROP:
                dropped.append(dict(e, file=row["file"], why="褪色 %.0f%% → 死亡镜头" % (drop * 100)))
                last = e["t0"]
                continue
            e["desat"] = round(drop, 3)
            e["file"] = row["file"]
            e["src"] = row["src"]
            e["file_idx"] = fi
            kills.append(e)
            last = e["t0"]

    kills.sort(key=lambda k: (k["file_idx"], k["t0"]))

    # 相邻击杀并成一个镜头
    shots, cur = [], None
    for k in kills:
        if cur and k["file_idx"] == cur["file_idx"] and k["t0"] - cur["last"] <= JOIN:
            cur["last"] = k["t0"]
            cur["end"] = max(cur["end"], k["t1"])
            cur["kills"].append(k)
        else:
            if cur:
                shots.append(cur)
            cur = {"file_idx": k["file_idx"], "src": k["src"], "file": k["file"],
                   "first": k["t0"], "last": k["t0"], "end": k["t1"], "kills": [k]}
    if cur:
        shots.append(cur)

    draft, spec_shots, total = [], [], 0
    for i, s in enumerate(shots, 1):
        t0 = max(0.0, s["first"] - PRE)
        t1 = s["first"] + max(POST, min(MAXLEN, s["end"] - s["first"]))
        n = int(round((t1 - t0) * fps))
        total += n
        draft.append({"id": "S%02d" % i, "src": s["file_idx"], "t0": round(t0, 2),
                      "t1": round(t1, 2),
                      "note": " / ".join("%.2fs" % k["t0"] for k in s["kills"])
                              + ("（%d 连杀）" % len(s["kills"]) if len(s["kills"]) > 1 else "")})
        spec_shots.append({"id": "S%02d" % i,
                           "src": "conform/src%d.mp4" % s["file_idx"],
                           "in": round(t0, 3),
                           "dur": round((n + 0.25) / fps, 6),
                           "look": "neutral", "caption": ""})

    json.dump(draft, open(os.path.join(job, "shots_draft.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    spec = {"meta": {"title": title, "fps": fps, "width": W, "height": H,
                     "look": "neutral", "deliver": "nvenc"},
            "shots": spec_shots}
    json.dump(spec, open(os.path.join(job, "spec.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)

    rep = ["# 击杀清单", "", "| # | 文件 | 击杀时刻 | 前 %.1fs → 后 %.1fs | 褪色 |" % (PRE, POST),
           "|---|---|---|---|---|"]
    for i, s in enumerate(shots, 1):
        tk = "、".join("%.2fs" % k["t0"] for k in s["kills"])
        rep.append("| S%02d | %s | %s | %.2f → %.2f | %s |"
                   % (i, s["file"][:28], tk, max(0, s["first"] - PRE), s["last"] + POST,
                      "正常"))
    if dropped:
        rep += ["", "## 被排除的", ""]
        for d in dropped:
            rep.append("- %s %.2fs：%s" % (d["file"][:28], d["t0"], d["why"]))
    open(os.path.join(recon, "kills.md"), "w", encoding="utf-8").write("\n".join(rep) + "\n")

    print("击杀 %d 处 → 镜头 %d 个，共 %d 帧 = %.2f 秒"
          % (len(kills), len(shots), total, total / fps))
    for d in draft:
        print("  %s  src%d  %.2f-%.2fs  %s" % (d["id"], d["src"], d["t0"], d["t1"], d["note"]))
    if dropped:
        print("排除 %d 处：" % len(dropped))
        for d in dropped:
            print("  %s %.2fs  %s" % (d["file"][:24], d["t0"], d["why"]))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("job")
    ap.add_argument("--fps", type=int, default=60)
    ap.add_argument("--width", type=int, default=1280)
    ap.add_argument("--height", type=int, default=960)
    ap.add_argument("--title", default="击杀集锦")
    a = ap.parse_args()
    main(a.job, a.fps, a.width, a.height, a.title)
