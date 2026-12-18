---
name: audio-extract
description: >
  把视频/音频文件（mp4/mkv/avi/mov/flac 等）转成 MiMo ASR 支持的输入格式
  （16kHz 单声道 mp3/wav，base64 <= 10MB）。Use when user wants to extract
  audio from a video, convert mp4 to mp3, or prep audio for transcription.
---

# Audio Extract（视频/音频 → ASR 可用音频）

## 用途

MiMo ASR 只接受 `wav` / `mp3`，base64 后 <= 10MB。本 skill 把 mp4 等任意格式转成 16kHz 单声道 mp3（ASR 够用，文件更小）。

## 用法

```powershell
$env:PYTHONIOENCODING = "utf-8"; python "<repo>\skills\audio-extract\scripts\extract.py" "<输入文件>" --output "<输出.mp3>"
```

## 参数

| 参数 | 说明 |
|------|------|
| `<输入>` | 任意 ffmpeg 支持的视频/音频路径（绝对路径） |
| `--output` | 输出路径，默认同名 `.mp3` |
| `--format` | `mp3`（默认）或 `wav` |

## 注意

- 脚本自动在常见 miniconda 环境 `Library/bin` 查找 ffmpeg，找不到时回退到系统 `ffmpeg`。
- 输出固定 16kHz 单声道 64kbps mp3，ASR 识别足够，无需高码率。
- 处理大文件时给调用方设 `timeout` 至少 `600000`（10 min）。

## 典型流程

1. `audio-extract` 转 mp3 → 2. `asr-transcribe` 切片识别拼接。
