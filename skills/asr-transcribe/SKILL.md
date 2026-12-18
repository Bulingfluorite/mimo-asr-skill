---
name: asr-transcribe
description: >
  用小米 MiMo ASR（mimo-v2.5-asr）把音频转文字。自动按静音点切片（规避
  8K 输入 / 2K 输出限制）、逐段识别、按序拼接为完整文本。Use when user
  wants to transcribe audio to text, 语音转文字, 会议转写, 或提到"转写"、
  "语音识别"、"字幕"。
---

# MiMo ASR 转写（切片 + 识别 + 拼接）

## 用途

把 mp3/wav 音频转文字。三阶段全自动：

1. **切片** — 按静音点切成小段（规避模型 8K 输入 / 2K 输出限制）
2. **识别** — 逐段调 MiMo ASR，429 指数退避、context 超长自动对半再切
3. **拼接** — 按序拼接全部片段，写 txt，支持断点续跑

## 认证

从环境变量 `MIMO_API_KEY` 读取 API Key，未设置则退出。**不内置任何 key**。

```powershell
$env:MIMO_API_KEY = "你的 key"
```

## 用法

```powershell
$env:PYTHONIOENCODING = "utf-8"; python "<repo>\skills\asr-transcribe\scripts\transcribe.py" "<音频.mp3>" --language zh --output "<输出.txt>"
```

## 关键参数（调用方）

| 参数 | 值 | 原因 |
|------|-----|------|
| `timeout` | `3600000`（1 小时） | 长音频需分段多次调用，默认 120s 必超时 |
| `workdir` | 输出目录 | 分段结果缓存于此，支持断点续跑 |

**长音频（>30 分钟）务必后台运行**，重定向日志后轮询进度，不要阻塞主会话：

```powershell
Start-Process -FilePath "python" `
  -ArgumentList 'transcribe.py','<音频>','--language','zh','--output','<out.txt>' `
  -WorkingDirectory "<repo>\skills\asr-transcribe\scripts" `
  -RedirectStandardError "<log.txt>" -RedirectStandardOutput "<stdout.txt>" -NoNewWindow
```

轮询：`Get-Content <log.txt> -Tail 5`，直到出现 `完成:`。

## 参数

| 参数 | 说明 |
|------|------|
| `--language` | `auto` / `zh` / `en`，默认 `zh` |
| `--segment` | 每段目标秒数，默认 `180`（3 分钟，保守避开 2K 输出截断） |
| `--output` | 输出 txt，默认同名 `.txt` |
| `--workdir` | 分段缓存目录，默认 `<输出目录>\.asr_work_<名>` |

## 约束（文档 + 模型卡）

- 模型 `mimo-v2.5-asr`，base_url `https://api.xiaomimimo.com/v1`（可用 `MIMO_API_URL` 覆盖）
- 输入仅 `wav` / `mp3`，base64 后 <= 10MB
- 上下文 8K input / 最大输出 2K tokens → 单段必须小，否则输出被截断
- 429 限流指数退避；单请求超时 600s

## 完整流程（配合 audio-extract）

1. `audio-extract` 把 mp4 → 16k 单声道 mp3
2. `asr-transcribe` 切片识别拼接 → txt
