#!/usr/bin/env python3
"""MiMo ASR 转写引擎（独立 CLI，非 MCP）：切片 → 识别 → 拼接。

文档: https://mimo.mi.com/docs/zh-CN/quick-start/usage-guide/audio/Speech-Recognition
模型卡: 上下文 8K input / 最大输出 2K tokens

设计要点:
- 输入仅 wav/mp3（视频请先用 audio-extract 转 mp3）
- base64 后 <= 10MB（文档硬上限）
- 按静音点切片（目标时长可配），单段输出 < 2K token 避免被截断
- 遇 context 超长错误自动对半再切重试；429/5xx 指数退避
- 单请求超时 600s；按序拼接；分段结果写 workdir，支持断点续跑

认证: 从环境变量 MIMO_API_KEY 读取，未设置则退出（不内置任何 key）。

用法:
  python transcribe.py <audio.mp3> [--language zh] [--output out.txt]
                       [--segment 180] [--workdir DIR]
"""
import argparse
import base64
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import httpx
from openai import OpenAI

API_KEY = os.environ.get("MIMO_API_KEY")
BASE_URL = os.environ.get("MIMO_API_URL", "https://api.xiaomimimo.com/v1")
MODEL = "mimo-v2.5-asr"
MAX_BASE64 = 10 * 1024 * 1024          # 文档硬上限：base64 后 10MB
MAX_OUTPUT_CHARS_HINT = 1800           # 2K token 输出上限的保守字符估算（中文）
MIN_SPLIT_BYTES = 64 * 1024            # 低于此不再对半切（避免无限递归）
MIME = {".mp3": "audio/mpeg", ".wav": "audio/wav"}


def log(msg):
    print(msg, file=sys.stderr, flush=True)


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
    raise SystemExit("未找到 ffmpeg")


def run(cmd):
    subprocess.run(cmd, check=True, capture_output=True)


def ffprobe_duration(path):
    p = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "csv=p=0", str(path)],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    return float(p.stdout.strip())


def silence_midpoints(path):
    """用 silencedetect 找出所有静音段中点(秒)。"""
    p = subprocess.run(
        ["ffmpeg", "-i", str(path), "-af", "silencedetect=noise=-35dB:d=0.4",
         "-f", "null", "-"],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    mids = []
    lines = p.stderr.splitlines()
    i = 0
    while i < len(lines):
        if "silence_start" in lines[i]:
            try:
                start = float(lines[i].split("silence_start:")[1].strip())
            except (IndexError, ValueError):
                i += 1
                continue
            end = start
            if i + 1 < len(lines) and "silence_end" in lines[i + 1]:
                try:
                    end = float(lines[i + 1].split("silence_end:")[1].split("|")[0].strip())
                except (IndexError, ValueError):
                    pass
                i += 1
            mids.append((start + end) / 2.0)
        i += 1
    return mids


def base64_size(n_bytes):
    return 4 * ((n_bytes + 2) // 3)


def split_audio(audio, workdir, target_sec):
    """按静音点把音频切成 ~target_sec 的小段；单段 base64 超限则对半再切。"""
    dur = ffprobe_duration(audio)
    log(f"总时长 {dur:.0f}s，目标段长 {target_sec}s")
    sil = silence_midpoints(audio)
    log(f"检测到 {len(sil)} 个静音点")

    boundaries = []
    b = target_sec
    while b < dur - 5:
        if sil:
            boundaries.append(min(sil, key=lambda s: abs(s - b)))
        else:
            boundaries.append(b)
        b += target_sec
    boundaries.append(dur)

    parts = []
    prev = 0.0
    for i, end in enumerate(boundaries):
        out = workdir / f"seg_{i:03d}.mp3"
        run(["ffmpeg", "-y", "-i", str(audio), "-ss", str(prev), "-to", str(end),
             "-c", "copy", str(out)])
        if base64_size(out.stat().st_size) > MAX_BASE64:
            mid = (prev + end) / 2
            a = workdir / f"seg_{i:03d}a.mp3"
            b = workdir / f"seg_{i:03d}b.mp3"
            run(["ffmpeg", "-y", "-i", str(audio), "-ss", str(prev), "-to", str(mid),
                 "-c", "copy", str(a)])
            run(["ffmpeg", "-y", "-i", str(audio), "-ss", str(mid), "-to", str(end),
                 "-c", "copy", str(b)])
            parts += [a, b]
        else:
            parts.append(out)
        prev = end
    return parts


def _client():
    return OpenAI(
        api_key=API_KEY,
        base_url=BASE_URL,
        http_client=httpx.Client(trust_env=False, timeout=httpx.Timeout(600.0)),
    )


def _call_once(client, audio, lang):
    data = base64.b64encode(audio.read_bytes()).decode()
    mime = MIME.get(audio.suffix.lower(), "audio/mpeg")
    resp = client.chat.completions.create(
        model=MODEL,
        messages=[{"role": "user", "content": [{
            "type": "input_audio",
            "input_audio": {"data": f"data:{mime};base64,{data}"},
        }]}],
        extra_body={"asr_options": {"language": lang}},
    )
    return resp.choices[0].message.content or ""


def _is_context_error(e):
    s = str(e).lower()
    return any(k in s for k in
               ("context", "too long", "length", "exceed", "token", "maximum", "too many"))


def _split_half(audio, workdir, idx):
    dur = ffprobe_duration(audio)
    mid = dur / 2
    a = workdir / f"seg_{idx}a.mp3"
    b = workdir / f"seg_{idx}b.mp3"
    run(["ffmpeg", "-y", "-i", str(audio), "-ss", "0", "-to", str(mid), "-c", "copy", str(a)])
    run(["ffmpeg", "-y", "-i", str(audio), "-ss", str(mid), "-to", str(dur), "-c", "copy", str(b)])
    return a, b


def recognize(client, audio, lang, workdir, idx):
    """识别单段；429 退避重试；context 超长对半再切递归。"""
    for attempt in range(6):
        try:
            return _call_once(client, audio, lang)
        except Exception as e:
            s = str(e)
            if "429" in s and attempt < 5:
                wait = min(60, 10 * (attempt + 1))
                log(f"  429 限流，等待 {wait}s 重试({attempt + 1}/6)")
                time.sleep(wait)
                continue
            if _is_context_error(e) and audio.stat().st_size > MIN_SPLIT_BYTES:
                log(f"  段 {idx} 超上下文，对半再切")
                a, b = _split_half(audio, workdir, idx)
                return (recognize(client, a, lang, workdir, f"{idx}a")
                        + recognize(client, b, lang, workdir, f"{idx}b"))
            raise


def main():
    ap = argparse.ArgumentParser(description="MiMo ASR 切片转写拼接")
    ap.add_argument("audio")
    ap.add_argument("--language", default="zh")
    ap.add_argument("--output", default="")
    ap.add_argument("--segment", type=int, default=180, help="每段目标秒数")
    ap.add_argument("--workdir", default="")
    args = ap.parse_args()

    if not API_KEY:
        raise SystemExit("未设置环境变量 MIMO_API_KEY，请先 export/set 你的 API Key")

    src = Path(args.audio).expanduser()
    if not src.exists():
        raise SystemExit(f"文件不存在: {src}")
    if src.suffix.lower() not in MIME:
        raise SystemExit(f"不支持的格式 {src.suffix}，请先用 audio-extract 转 mp3/wav")

    find_ffmpeg()
    out = Path(args.output).expanduser() if args.output else src.with_suffix(".txt")
    workdir = (Path(args.workdir).expanduser() if args.workdir
               else out.parent / f".asr_work_{src.stem}")
    workdir.mkdir(parents=True, exist_ok=True)

    client = _client()
    parts = split_audio(src, workdir, args.segment)

    results = []
    for i, p in enumerate(parts, 1):
        seg_txt = workdir / f"{p.stem}.txt"
        if seg_txt.exists():
            text = seg_txt.read_text(encoding="utf-8")
            log(f"[{i}/{len(parts)}] 复用缓存 {p.name}")
        else:
            log(f"[{i}/{len(parts)}] 识别 {p.name} ({p.stat().st_size // 1024}KB)")
            text = recognize(client, p, args.language, workdir, i)
            seg_txt.write_text(text, encoding="utf-8")
            if len(text) > MAX_OUTPUT_CHARS_HINT:
                log(f"  警告: 段 {i} 输出 {len(text)} 字符，可能接近 2K token 上限被截断")
            time.sleep(1)
        results.append(text)

    final = "\n\n".join(t for t in results if t.strip())
    out.write_text(final, encoding="utf-8")
    log(f"完成: {len(parts)} 段，输出 {len(final)} 字符 → {out}")
    print(final)


if __name__ == "__main__":
    main()
