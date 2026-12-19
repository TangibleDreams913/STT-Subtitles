# 阶段 B/C/D 实验与验收：实时抓音、双引擎对比与翻译

本目录是阶段 B 的可复现实验代码，不是正式产品代码。完整结论与数据见
[../docs/STT_ENGINE_COMPARISON.md](../docs/STT_ENGINE_COMPARISON.md)。
阶段 C 另加了正式 worker 的无 UI 验收客户端与检查脚本，记录见
[../docs/PHASE_C_VERIFICATION.md](../docs/PHASE_C_VERIFICATION.md)。
阶段 D 加了文本级真实 Ollama 翻译探针与 console 翻译参数，记录见
[../docs/PHASE_D_VERIFICATION.md](../docs/PHASE_D_VERIFICATION.md)。

## ⚠ 测试音频安全规则

所有测试的播放与抓音**只允许**使用用户的耳机端点：

```text
扬声器 (2- Realtek(R) Audio)   # Windows 默认输出；loopback 输入 index 39 / 输出 index 29（本机当时）
```

- 不得向 **EDIFIER M25** 或其他任何输出设备播放测试音频（用户晚上在休息；2026-12-19 明确要求）。
- `audio_common.py` 用精确端点名做白名单（不是只匹配 "2- Realtek(R) Audio"，因为 `Realtek Digital Output (2- Realtek(R) Audio)` 也包含该字样，但不是耳机）。
- `capture_probe.py --device 38`（EDIFIER M25）或 `--device 36`（Realtek Digital Output）会直接 `REFUSED`，不会打开播放/采集流。
- `run_engine.py --source live` 同样经过 `resolve_loopback("test")`，因此只能走耳机端点。
- 设备 index 可能变化；白名单按名称，`--list` 可查看当前索引。
- 记录：在用户提醒之前，阶段 B 早期“非默认设备”验证曾向 EDIFIER M25 播放约 7 秒短样音；用户提醒后立即取消该测试并改为精确白名单。当前与本报告之后的所有实测均只用耳机端点。

## 文件

| 文件 | 作用 |
|---|---|
| `audio_common.py` | PyAudioWPatch loopback 采集、允许设备解析、定向播放（`PlaybackSession`）、重采样与 RMS |
| `capture_probe.py` | 列设备、播放样音并环回抓取为 16k WAV；静音检测 |
| `make_tts_samples.ps1` | 用本机 SAPI（Huihui / Zira）逐句合成 TTS WAV + 文本 manifest |
| `build_fixtures.py` | 裁掉首尾静音、按 1.2s 间隔拼接、写出参考时间与 `fixtures.json` |
| `download_models.py` | 下载 Whisper / sherpa 模型到 `data/models/`（gitignore） |
| `engines.py` | `WhisperStreamEngine`（VAD 分段 + 滚动 partial）与 `SherpaStreamEngine`（原生流式） |
| `run_engine.py` | 以模拟实时或真实 loopback 方式运行一个引擎，保存事件与资源数据到 `data/runs/` |
| `evaluate.py` | 准确率（CER/WER）、首个 partial 延迟、final 完成延迟、稳定性指标；写 `data/runs/summary.json` |
| `cuda_bootstrap.py` | 将本机已有 torch/lib 的 CUDA DLL 目录加入当前进程搜索路径（不拷贝、不装系统组件） |
| `realtime_console.py` | **阶段 C/D**：无 UI 验收客户端——启动正式 `python -m stt_worker`，可选播放 TTS 到耳机，打印 `session.state`/partial/final；`--translate-to`/`--ollama-model` 可启用翻译并打印 `translation.final`/`translation.error`；支持静音 soak、RSS 采样与 JSON 输出 |
| `play_fixture.py` | **阶段 C**：把中文/英文 fixture 播放到耳机，供 C++ `--realtime-probe` 验收配合（白名单同样只允许耳机） |
| `phase_c_checks.py` | **阶段 C**：无声协议/生命周期检查（busy、停止、重启、shutdown during session、模型缺失） |
| `translate_probe.py` | **阶段 D**：文本级真实 Ollama 冒烟——假音频/假 ASR → 正式 `SessionManager`/翻译队列 → 真实 Ollama（不播放声音、不使用真实采集/Whisper）；默认 `llama3.2:3b`，支持冷/热/缺失模型/不可达路径 |

所有测试素材与结果在 `data/` 下（已 gitignore），不进入仓库。

## 环境与依赖

本阶段在项目 `.venv` 中新增（见根 `pyproject.toml` / `uv.lock`）：

```text
numpy soundfile soxr pyaudiowpatch psutil
faster-whisper sherpa-onnx jiwer av>=15,<19
```

注意：

- **`av` 必须低于 19**：`faster-whisper 1.2.1` 调用 `av.open(..., metadata_errors=...)`，`av 19.1.0` 已移除该参数；实测 `av 18.1.1` 可用。
- **CUDA DLL**：项目 `.venv` 不安装 PyTorch。`cuda_bootstrap.enable_cuda_dlls()` 把系统 Python 的 `torch\lib`（含 `cublas64_12.dll`、`cudnn_*64_9.dll`）加入当前进程 DLL 搜索路径；可用 `STT_CUDA_LIB_DIR` 覆盖。这是阶段 B 的临时做法，正式打包需单独解决 CUDA 运行库分发。
- 诊断期间试过 `SoundCard`：能枚举 loopback，但本机抓到的全是 0（播放也未真正出声），已弃用并从依赖移除；`PyAudioWPatch` 的采集与定向播放均实测成功。
- `pyaudiowpatch` 的播放/采集流都在主线程创建；只在工作线程里做阻塞 `write`。若在后台线程再创建新的 `PyAudio` 实例，本机出现过 `0xC0000005` 访问冲突。

系统环境：Windows 11 Pro（AMD Ryzen 7 9800X3D / 31.2GB RAM / RTX 5070 Ti 16GB，驱动 621.14）。

## 复现步骤

```powershell
cd "E:\STT Subtitles"
$env:PYTHONIOENCODING = "utf-8"

# 1) 生成 TTS 样音并组装带时间边界的 fixtures（写入 data/samples）
powershell -ExecutionPolicy Bypass -File .\experiments\make_tts_samples.ps1
uv run python experiments/build_fixtures.py

# 2) 下载模型（约 2.07GB；写入 data/models）
uv run python experiments/download_models.py

# 3) 列出 loopback 设备（只读）；确认允许的耳机端点
uv run python experiments/capture_probe.py --list

# 4) 抓音探针（会通过耳机播放样音）
uv run python experiments/capture_probe.py --device test `
    --play data\samples\raw\zh_01.wav --pre-roll 0.8 --post-roll 1.2 `
    --out data\samples\probe\zh_headphones_short.wav

# 5) 模拟实时（不播放声音）：中英文 × 两个引擎
foreach ($lang in "zh","en") {
    uv run python experiments/run_engine.py --engine whisper --fixture $lang --source sim
    uv run python experiments/run_engine.py --engine sherpa  --fixture $lang --source sim --sherpa-model multi2025
}

# 6) 真实环路（只通过耳机播放；中文，约 49 秒/次）
uv run python experiments/run_engine.py --engine whisper --fixture zh --source live
uv run python experiments/run_engine.py --engine sherpa  --fixture zh --source live --sherpa-model multi2025

# 7) 汇总
uv run python experiments/evaluate.py
```

可选：`--sherpa-model bilingual2023` 复现旧双语模型的淘汰试验（中文 CER 41.1%，大量重复）。

## 阶段 C（正式 worker）验收命令

以下命令使用**正式** `backend/stt_worker`，不是阶段 B 的独立引擎脚本；仍遵守耳机白名单。

```powershell
$env:PYTHONIOENCODING = "utf-8"

# 1) 静音会话（不出声）：列设备 → session.start → listening → 停止；也可用于 soak
uv run python experiments/realtime_console.py --language zh --seconds 30 `
    --out data/runs/phase_c_silent_30s.json

# 2) 中文真实环路：通过耳机播放 zh_mixed.wav，抓回 loopback 喂正式 worker
uv run python experiments/realtime_console.py --language zh `
    --play data/samples/zh_mixed.wav --out data/runs/phase_c_console_zh_live.json

# 3) 英文真实环路
uv run python experiments/realtime_console.py --language en `
    --play data/samples/en.wav --out data/runs/phase_c_console_en_live.json

# 4) 无声协议/生命周期检查（不播放音频）
uv run python experiments/phase_c_checks.py

# 5) 10 分钟静音 loopback soak（不出声；约 10.5 分钟）
uv run python experiments/realtime_console.py --language zh --seconds 600 `
    --out data/runs/phase_c_soak_600s.json
```

**C++ 事件探针**（开发用；只允许耳机端点）：先启动 exe 的 `--realtime-probe --language zh --seconds 58`，看到 `state=listening` 后另开终端运行 `uv run python experiments/play_fixture.py --fixture zh`；它会打印 `REALTIME_PROBE_OK finals=… partials=…`。
在 PowerShell 中用 `Start-Process ... -RedirectStandardOutput <file> -RedirectStandardError <file>` 捕获 GUI 子系统的输出最可靠（直接管道可能截断）。完整示例见 [../docs/PHASE_C_VERIFICATION.md](../docs/PHASE_C_VERIFICATION.md)。

## 阶段 D（翻译后端）验收命令

```powershell
$env:PYTHONIOENCODING = "utf-8"

# 1) 真实 Ollama 热态冒烟：zh->en + en->zh，各 3 句；不播放声音
uv run python experiments/translate_probe.py --model llama3.2:3b

# 2) 冷启动对比（会停止本机已加载的 llama3.2:3b）
ollama stop llama3.2:3b
uv run python experiments/translate_probe.py --model llama3.2:3b `
    --out data/runs/phase_d_translate_probe_cold_llama32_3b.json

# 3) 故障路径：模型不存在 / Ollama 地址不可达
uv run python experiments/translate_probe.py --model llama3.2:3b-missing --scenario zh-en `
    --out data/runs/phase_d_translate_probe_missing_model.json
uv run python experiments/translate_probe.py --url http://127.0.0.1:1 --scenario zh-en

# 4) 正式 worker 静音会话 + 翻译配置（不播放音频）
uv run python experiments/realtime_console.py --language zh --seconds 3 `
    --translate-to auto --ollama-model llama3.2:3b `
    --out data/runs/phase_d_silent_console.json
```

说明：`realtime_console.py --translate-to auto --ollama-model <model> --play <fixture>` 也能做真实环路+翻译，但会播放音频，**只允许耳机端点且需用户同意**；阶段 D 本轮未运行该组合。`translate_probe.py` 不打开真实音频设备，不会出声。

## 引擎配置摘要

- **Whisper（路线 A）**：`large-v3-turbo`、CUDA float16；Silero VAD（threshold 0.5 / min_speech 250ms / min_silence 300ms / pad 200ms）；连续片段间隔 <0.8s 合并；尾静音 0.55s 触发 final；最长 12s 强切；partial 每 0.55s 重转（beam 1），final beam 5；`condition_on_previous_text=False`、`without_timestamps=True`；启动时做一次与测试素材无关的 CUDA warm-up。
- **Sherpa（路线 B）**：`multi2025` 流式 Zipformer，int8 encoder/joiner + decoder，4 线程 CPU；`rule1=2.4s`、`rule2=0.7s`、`rule3=20s`；100ms 分块；启动 warm-up。
- 两个引擎都按 100ms chunk 接收 16k 单声道 float32；事件只含 `partial` / `final` 和文本。

## 评测口径与复现注意

- 模拟实时：按 16k 采样率、100ms 步长“实时喂入”fixture，并计时；不会发声。
- 真实环路：`PlaybackSession` 通过耳机输出端点播放同一 fixture，`LoopbackCapture` 采回 16k 单声道后喂给同一引擎；同时保存 `*_live_capture.wav`。
- `final_completion_lag`：与参考句子匹配的最后一个 final 时间 − 参考句结束时间（fixture 的 TTS 边界）；
  匹配用去标点/小写后的 `partial_ratio ≥ 50`；长句被拆成多个 final 时取最后一个。
- `first_visible_delay`：第一个 partial 时间 − 第一句参考起始时间。
- 准确率：把全部 final 拼接后，对比参考全文；中文按字符 CER（去标点/空白、小写），英文按词 WER（去标点、小写）。
- 均为**单次**运行、TTS 清晰语音；不是噪声/会议/口音的统计结论。参考边界由能量门限裁剪得到，约有 ±0.1s 的近似误差。
