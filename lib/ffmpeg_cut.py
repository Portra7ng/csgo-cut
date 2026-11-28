# -*- coding: utf-8 -*-
"""纯 ffmpeg 出片（本人视角老链路兼容入口）。

用法: python ffmpeg_cut.py <任务目录> [--out 文件名]

真正的渲染在 lib/render.py；这里只是把老命令行的参数接过去。
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from lib import render


def main(job, out_name):
    spec_path = os.path.join(job, "spec.json")
    if not os.path.exists(spec_path):
        print("没有剪辑单：%s" % spec_path)
        return 1
    render.render(job, out_name, encoder="auto")
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("job")
    ap.add_argument("--out", default="ffmpeg版.mp4")
    a = ap.parse_args()
    sys.exit(main(a.job, a.out))
