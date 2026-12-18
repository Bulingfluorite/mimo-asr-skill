#!/usr/bin/env python3
"""视频/音频 → MiMo ASR 支持的输入格式（16kHz 单声道 mp3/wav）。

用法:
  python extract.py <input> [--output out.mp3] [--format mp3]

依赖: ffmpeg（自动在 miniconda study 环境 Library/bin 查找）
"""
import argparse
import os
import shutil
import subprocess
from pathlib import Path


def find_ffmpeg():
    if shutil.which("ffmpeg"):
        return
    for c in (
        Path.home() / "miniconda3" / "envs" / "study" / "Library" / "bin",
        Path.home() / "miniconda3" / "Library" / "bin",
        Path.home() / "Miniconda3" / "envs" / "study" / "Library" / "bin",
    ):
        if (c / "ffmpeg.exe").exists():
            os.environ["PATH"] = str(c) + os.pathsep + os.environ.get("PATH", "")
            return
    raise SystemExit("未找到 ffmpeg，请检查安装路径")


def main():
    ap = argparse.ArgumentParser(description="转成 ASR 支持的 16kHz 单声道音频")
    ap.add_argument("input", help="输入视频/音频路径")
    ap.add_argument("--output", default="", help="输出路径（默认同名 .mp3）")
    ap.add_argument("--format", default="mp3", choices=["mp3", "wav"])
    a = ap.parse_args()

    src = Path(a.input).expanduser()
    if not src.exists():
        raise SystemExit(f"文件不存在: {src}")
    find_ffmpeg()

    dst = Path(a.output) if a.output else src.with_suffix("." + a.format)
    if a.format == "mp3":
        cmd = ["ffmpeg", "-y", "-i", str(src), "-vn", "-ac", "1",
               "-ar", "16000", "-b:a", "64k", str(dst)]
    else:
        cmd = ["ffmpeg", "-y", "-i", str(src), "-vn", "-ac", "1",
               "-ar", "16000", str(dst)]
    subprocess.run(cmd, check=True, capture_output=True)
    print(dst)


if __name__ == "__main__":
    main()
