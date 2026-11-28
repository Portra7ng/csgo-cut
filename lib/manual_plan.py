# -*- coding: utf-8 -*-
"""用人工定稿的击杀清单生成镜头单和剪辑单（跳过自动扫描结论）。

用法: python manual_plan.py <任务目录> [--title 片名] [--fps 60]
读取 <任务目录>/recon/kills_manual.json，写出 shots_draft.json 和 spec.json。
"""
import argparse
import json
import os

PRE, POST, JOIN = 2.0, 1.2, 3.6


def main(job, title, fps, W, H, originals=False):
    recon = os.path.join(job, "recon")
    scan = json.load(open(os.path.join(recon, "killscan.json"), encoding="utf-8"))
    man = json.load(open(os.path.join(recon, "kills_manual.json"), encoding="utf-8-sig"))["kills"]
    ks = sorted([{"idx": k["src"], "t": float(k["t"]), "victim": k.get("victim", "")}
                 for k in man], key=lambda k: (k["idx"], k["t"]))

    groups, cur = [], None
    for k in ks:
        if cur and k["idx"] == cur["idx"] and k["t"] - cur["last"] <= JOIN:
            cur["last"] = k["t"]
            cur["kills"].append(k)
        else:
            if cur:
                groups.append(cur)
            cur = {"idx": k["idx"], "first": k["t"], "last": k["t"], "kills": [k]}
    if cur:
        groups.append(cur)

    draft, spec_shots, total = [], [], 0
    for i, g in enumerate(groups, 1):
        t0 = max(0.0, g["first"] - PRE)
        t1 = g["last"] + POST
        n = int(round((t1 - t0) * fps))
        total += n
        names = "、".join(k["victim"] for k in g["kills"])
        draft.append({"id": "S%02d" % i, "src": g["idx"], "t0": round(t0, 2),
                      "t1": round(t1, 2),
                      "note": "%s%s" % (names, "（%d 连杀）" % len(g["kills"])
                                        if len(g["kills"]) > 1 else "")})
        spec_shots.append({"id": "S%02d" % i,
                           "src": (scan[g["idx"] - 1]["src"] if originals
                                   else "conform/src%d.mp4" % g["idx"]),
                           "in": round(t0, 3), "dur": round((n + 0.25) / fps, 6),
                           "look": "neutral", "caption": ""})

    json.dump(draft, open(os.path.join(job, "shots_draft.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    json.dump({"meta": {"title": title, "fps": fps, "width": W, "height": H,
                        "look": "neutral", "deliver": "nvenc"},
               "shots": spec_shots},
              open(os.path.join(job, "spec.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    print("%d 处击杀 → %d 个镜头，共 %d 帧 = %.2f 秒" % (len(ks), len(groups), total, total / fps))
    for d in draft:
        print("  %s  src%d  %.2f-%.2fs  %s" % (d["id"], d["src"], d["t0"], d["t1"], d["note"]))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("job")
    ap.add_argument("--title", default="击杀集锦")
    ap.add_argument("--fps", type=int, default=60)
    ap.add_argument("--width", type=int, default=1280)
    ap.add_argument("--height", type=int, default=960)
    ap.add_argument("--originals", action="store_true")
    a = ap.parse_args()
    main(a.job, a.title, a.fps, a.width, a.height, a.originals)
