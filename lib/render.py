# -*- coding: utf-8 -*-
"""剪辑单 → 成片：一条 filter graph 里切、拼、缩放、编码。"""
import json
import os
import subprocess
import time

from . import util


def _has_encoder(name):
    try:
        out = subprocess.run([util.FFMPEG, "-hide_banner", "-encoders"],
                             capture_output=True, text=True).stdout
        return name in out
    except Exception:
        return False


def _nvenc_works():
    # 注意：NVENC 有最小分辨率限制（约 145x49），用 64x64 试会永远失败
    if not _has_encoder("h264_nvenc"):
        return False
    p = subprocess.run([util.FFMPEG, "-hide_banner", "-v", "error", "-f", "lavfi",
                        "-i", "color=black:s=256x256:d=0.1", "-c:v", "h264_nvenc",
                        "-f", "null", "-"], capture_output=True)
    return p.returncode == 0


def pick_encoder(pref="auto"):
    if pref == "nvenc":
        return "h264_nvenc"
    if pref == "x264":
        return "libx264"
    return "h264_nvenc" if _nvenc_works() else "libx264"


def _source_map(killscan):
    """把 conform/srcN.mp4 映射回原始素材。兼容 list 和 {files:[...]} 两种落盘格式。"""
    rows = killscan if isinstance(killscan, list) else (
        killscan.get("files") or killscan.get("rows") or [])
    out = {}
    for i, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            continue
        src = row.get("src") or row.get("file")
        if not src:
            continue
        out["src%d.mp4" % i] = src
        out[os.path.basename(src)] = src
    return out


def resolve_src(job, src, killscan):
    if os.path.isabs(src) and os.path.exists(src):
        return src
    base = os.path.basename(src)
    if killscan:
        hit = _source_map(killscan).get(base)
        if hit:
            return hit
    p = os.path.join(job, src)
    if os.path.exists(p):
        return p
    raise SystemExit("找不到素材：%s" % src)


def render(job, out_name, encoder="auto", cq=26, hwaccel="none", transition=True):
    spec = json.load(open(os.path.join(job, "spec.json"), encoding="utf-8"))
    meta = spec["meta"]
    fps = int(meta.get("fps") or 30)
    W = int(meta.get("width") or 1920)
    H = int(meta.get("height") or 1080)
    shots = spec["shots"]
    if not shots:
        raise SystemExit("剪辑单是空的")

    ks_path = os.path.join(job, "recon", "killscan.json")
    killscan = json.load(open(ks_path, encoding="utf-8")) if os.path.exists(ks_path) else None

    enc = pick_encoder(encoder)
    cmd = [util.FFMPEG, "-nostdin", "-hide_banner", "-v", "warning", "-stats", "-y"]
    first = util.probe(resolve_src(job, shots[0]["src"], killscan))
    same = (first["width"] == W and first["height"] == H)
    chains = []
    durs = []
    for i, sh in enumerate(shots):
        src = resolve_src(job, sh["src"], killscan)
        t0 = float(sh.get("in") or 0)
        dur = float(sh["dur"])
        durs.append(dur)
        if hwaccel == "cuda":
            cmd += ["-hwaccel", "cuda"]
        cmd += ["-ss", "%.3f" % t0, "-t", "%.3f" % dur, "-i", src]
        scale = "" if same else "scale=%d:%d:flags=lanczos," % (W, H)
        chains.append("[%d:v]fps=%d,%ssetsar=1,setpts=PTS-STARTPTS[v%d]"
                      % (i, fps, scale, i))
        chains.append("[%d:a]aresample=48000,asetpts=PTS-STARTPTS[a%d]" % (i, i))

    n = len(shots)
    if n >= 2 and transition:
        # 段内交叉溶解；换场（collection 里不同比赛）用淡黑，起章节感
        vprev, aprev = "v0", "a0"
        acc = durs[0]
        for i in range(1, n):
            prev, cur = shots[i - 1], shots[i]
            d, kind = 0.35, "fade"
            if (prev.get("match") is not None and cur.get("match") is not None
                    and prev["match"] != cur["match"]):
                d, kind = 0.70, "fadeblack"
            d = min(d, durs[i - 1] * 0.4, durs[i] * 0.4)
            off = acc - d
            chains.append("[%s][v%d]xfade=transition=%s:duration=%.3f:offset=%.3f[vx%d]"
                          % (vprev, i, kind, d, off, i))
            chains.append("[%s][a%d]acrossfade=d=%.3f[ax%d]" % (aprev, i, d, i))
            vprev, aprev = "vx%d" % i, "ax%d" % i
            acc = acc + durs[i] - d
        total = acc
        vpre, apre = vprev, aprev
    else:
        joined = "".join("[v%d][a%d]" % (i, i) for i in range(n))
        chains.append("%sconcat=n=%d:v=1:a=1[vcat][acat]" % (joined, n))
        total = sum(durs)
        vpre, apre = "vcat", "acat"

    # 首尾淡入淡出，收得干净
    fin, fout = 0.30, 0.40
    chains.append("[%s]fade=t=in:st=0:d=%.2f,fade=t=out:st=%.3f:d=%.2f[vc]"
                  % (vpre, fin, max(0.0, total - fout), fout))
    graph = ";".join(chains) + (";[%s]afade=t=in:st=0:d=%.2f,"
                                "afade=t=out:st=%.3f:d=%.2f,"
                                "loudnorm=I=-16:TP=-1.5:LRA=11[ac2]"
                                % (apre, fin, max(0.0, total - fout), fout))
    os.makedirs(os.path.join(job, "out"), exist_ok=True)
    out = os.path.join(job, "out", out_name)
    cmd += ["-filter_complex", graph, "-map", "[vc]", "-map", "[ac2]"]
    if enc == "h264_nvenc":
        cmd += ["-c:v", "h264_nvenc", "-preset", "p7", "-tune", "hq",
                "-rc", "vbr", "-cq", str(cq), "-b:v", "0",
                "-spatial-aq", "1", "-temporal-aq", "1"]
    else:
        cmd += ["-c:v", "libx264", "-preset", "medium", "-crf", "20"]
    cmd += ["-pix_fmt", "yuv420p", "-profile:v", "high",
            "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
            "-movflags", "+faststart", out]
    t0 = time.time()
    print("编码器 %s → %s" % (enc, out), flush=True)
    r = subprocess.run(cmd)
    if r.returncode != 0 or not os.path.exists(out):
        raise SystemExit("出片失败（%d）" % r.returncode)
    print("出片 %.1fs  %.1f MB" % (time.time() - t0, os.path.getsize(out) / 1048576.0))
    return out
