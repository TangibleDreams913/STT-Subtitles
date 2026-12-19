# 阶段 D 验收记录 — 实时翻译（Ollama）

> 日期：2026-12-20 · 状态：**阶段 D 后端完成**（QML/UI 由用户自行改造，本轮未动 QML）
> 协议见 [IPC_PROTOCOL.md](IPC_PROTOCOL.md) · 需求见 [REQUIREMENTS.md](REQUIREMENTS.md) · 路线图见 [ROADMAP.md](ROADMAP.md)
> 原始数据在 `data/runs/`（gitignore）；验收命令见 [experiments/README.md](../experiments/README.md)

## 1. 结论

阶段 D 的**翻译后端**已实现并通过验收：

- Ollama 客户端 + 会话级 FIFO 翻译队列 + 目标语言解析/去重/重试/超时/失败降级；
- 只翻译 final；原文先发、译文异步后到；Ollama 故障不阻塞抓音/识别，也不会让 `session.state` 变成 `error`；
- 协议 v1 增量：`translation.listModels`、`session.start.translation`、`translation.final` / `translation.error`、`subtitle.final.language`；
- 自动化测试 **53 passed**（阶段 C 29 → 53，新增 24 项翻译/集成/worker 测试）；
- 真实 `llama3.2:3b`：中→英、英→中 各 3 句全部成功、顺序正确、会话干净停止；热态服务耗时约 **77–125ms**；
- 故障路径：模型不存在 → 每句 `translation_model_not_found`，3 条原文仍正常发出；Ollama 地址不可达 → `translation_unavailable`；会话可正常停止。

**未做/不在本阶段**：QML/悬浮窗/设置 UI、翻译模型选择的界面、`translation.retry`、本地专用引擎实现、日/韩真实翻译质量、带音频播放的真实环路翻译验收。C++ 与 QML 本轮均未改动。

## 2. 环境

- Windows 11 Pro x64；AMD Ryzen 7 9800X3D / 31.2GB RAM / RTX 5070 Ti 16GB。
- Ollama **0.40.24**，本机 `http://127.0.0.1:11434`；真实冒烟使用已安装的 **`llama3.2:3b`**（未下载新模型）。
- Python `.venv` 3.12.8；翻译只使用 Python 标准库 `urllib`，**没有新增依赖**。
- 本轮所有验证**不播放任何音频、不打开真实采集设备**（真实 Ollama 部分用假音频/假 ASR 驱动正式 `SessionManager`，再连真实 Ollama）；测试音频安全规则未被触发。

## 3. 实现概要

### 3.1 新增

- `backend/stt_worker/translation.py`
  - `TranslationConfig` / `parse_translation_config`：解析/校验 `session.start.translation`
  - `OllamaTranslator`：`/api/tags` 列模型、`/api/chat` 非流式翻译；标准库 HTTP；超时 90s；404→`translation_model_not_found`、5xx/连接失败→`translation_unavailable`、超时→`translation_timeout`、其他→`translation_failed`
  - `TranslationQueue`：会话级 FIFO 线程；只处理 final；LRU 缓存（256，key=engine+model+source+target+text）；可重试错误最多重试 1 次（间隔 0.25s）；不可重试错误直接报错；停止时有界等待（默认 2s）并抑制迟到事件
  - 目标解析：`auto` = `zh→en` / `en→zh`；其它源语言需要显式目标；显式目标等于源语言时跳过
  - 事件字段：`latencyMs`（入队→译文，含排队/冷启动）、`queueWaitMs`、`serviceMs`（worker 内实际耗时，含重试）
- `backend/tests/test_translation.py`（15 项）：目标/配置解析、清洗、顺序/去重、重试、不可重试错误、缺失模型、auto 目标限制、停止有界+迟到抑制、Ollama HTTP（用本地假 HTTP 服务，含 404/500/非法响应/超时/不可达）
- `experiments/translate_probe.py`：真实 Ollama 文本级冒烟——假音频/假 ASR → 正式 `SessionManager`/`TranslationQueue` → 真实 Ollama；**不播放声音**

### 3.2 修改

- `backend/stt_worker/languages.py`：`normalize_target_language` / `list_target_languages` / `resolve_target_language`
- `backend/stt_worker/asr_whisper.py`
  - `WhisperRuntime.transcribe_detailed()` 返回 `(text, detected_language)`（`transcribe()` 保持原返回类型）；final 事件带检测语言
  - `WhisperStreamEngine` 的 final 事件在可用时带 `language`
- `backend/stt_worker/session.py`
  - `RealtimeSession` / `SessionManager` 接收 `TranslationConfig`、`translator_factory`、停止宽限
  - `subtitle.final` 先发出，再入翻译队列；final 带可选 `language`；翻译错误非致命
  - `_run` 在 `listening` 后启动翻译队列；停止时先 `finish()` 收尾 final，再停翻译队列（≤2s），最后发 `stopped`/`error`
- `backend/stt_worker/worker.py`
  - 新增方法 `translation.listModels`（Ollama 不可达也返回 `ok:true` + `available:false` + error）
  - `session.start` 解析并校验 `translation`；配置错误映射 `invalid_params` / `unsupported_language`；不因 Ollama 状态拒绝会话
  - `capabilities.engines.translation`：`status:"available"`、`defaultEngine`、`defaultUrl`、`defaultTargetLanguage`、`targetLanguages`、engine `ollama` available / `local` planned
  - 可注入 `translator_factory` / `translation_model_lister` 便于测试
- `experiments/realtime_console.py`：新增 `--translate-to` / `--ollama-model` / `--ollama-url` / `--require-translations`；打印 `translation.final`/`translation.error`，JSON 增加 `translation` 摘要
- 测试：`test_languages.py`（+1）、`test_session.py`（+5）、`test_worker_realtime.py`（+3）、`test_protocol.py`（capabilities 断言更新）；其余旧测试未改语义
- `docs/IPC_PROTOCOL.md`：翻译协议冻结（§4.4、§4.5、§5.3–§5.5、§6.3、§7 行为规则、§9/§10）

## 4. 协议摘要（详见 IPC_PROTOCOL.md）

- `translation.listModels { url? }` → `{available, url, models:[{name,sizeBytes,modifiedAt}], error?}`；Ollama 不可达不报请求失败。
- `session.start { ..., translation?: {enabled?, engine?, model?, targetLanguage?, url?} }`；省略/`false` 关闭；结构/engine/url 错误 `invalid_params`；未知目标 `unsupported_language`；模型缺失或 Ollama 不可达不在同步阶段失败。
- 事件：
  - `subtitle.final` 可选 `language`（Whisper 检测语言）
  - `translation.final { sessionId, utteranceId, sourceLanguage, targetLanguage, text, engine, model, cached, latencyMs, queueWaitMs, serviceMs }`
  - `translation.error { sessionId, utteranceId|null, code, message, retryable }`
- 错误码：`translation_model_required`、`translation_target_required`、`translation_unavailable`、`translation_timeout`、`translation_model_not_found`、`translation_failed`。
- 停会话：收尾 final → 翻译队列最多等当前在途请求约 2s（排队未开始丢弃、迟到结果抑制）→ `session.state stopped`；`session.stop` 总时限仍约 5s。

## 5. 验收证据

### 5.1 自动化测试

```text
uv run pytest backend/tests -q   → 53 passed
```

分文件：`test_audio_devices.py` 3、`test_languages.py` 4、`test_protocol.py` 10、`test_session.py` 11、`test_translation.py` 15、`test_worker_realtime.py` 10。  
另有 `uv run python -m compileall -q backend experiments` 通过；本轮未改 C++/CMake/QML，未运行 C++ build/ctest（不影响后端测试）。

关键行为测试：

- 只翻 final：session 集成测试确认 `subtitle.partial` 不产生翻译；final 后才有 `translation.final`；
- 顺序/去重：同一队列 3 句（第 3 句重复第 1 句）→ 译文顺序 `u1,u2,u3`；`cached` = `false,false,true`；Ollama 只被调用 2 次；
- 重试：可重试错误首次失败、第二次成功 → 只发译文；连续失败 → 只发一次 `translation.error`（`retryable:true`）；
- 404 模型不存在 → `translation_model_not_found`，`retryable:false`，不重试；
- 没选模型 → listening 后一条 `translation.error`（`utteranceId:null`, `translation_model_required`），原文不受影响；
- `auto` + 日语源 → `translation_target_required`；显式目标 `ja→en` 正常；
- 会话停止：翻译在途阻塞时 `session.stop(timeout=2)` < 1.5s 返回，晚到译文被抑制，`stopped` 正常；
- 翻译失败不影响会话：`subtitle.final` 仍在，`session.state` 不进入 `error`，可正常 `stopped`。

### 5.2 真实 Ollama — 热态（`llama3.2:3b`，`data/runs/phase_d_translate_probe.json`）

假音频/假 ASR → 正式 `SessionManager` → 真实 Ollama；每个场景 3 句 final，全部按序得到译文，session 正常 stopped。

| 场景 | u1 service / total | u2 service / total | u3 service / total | 整场景 wall |
|---|---|---|---|---|
| 中文 → 英文（target `auto`） | 79ms / 79ms | 77ms / 157ms | 92ms / 250ms | 0.28s |
| 英文 → 中文（target `auto`） | 108ms / 108ms | 79ms / 187ms | 92ms / 280ms | 0.28s |

`total` = `latencyMs`（含排队）；第 2/3 句的 `queueWaitMs` 分别为前面句子的 service 累计，因此端到端大于上表 service。

译文抽查（6/6 成功，无错误）：

- 大家好，欢迎来到今天的科技节目。→ *Hello everyone, welcome to today's technology program.*
- 今天我们要聊的是人工智能和实时字幕。→ *Today we're going to discuss artificial intelligence and real-time subtitles.*
- 语音只在本机处理，不会上传云端。→ *Audio is only processed on the local machine and will not be uploaded to the cloud.*
- Hello everyone, and welcome to today's technology podcast. → 大家好，欢迎来到今天的技术播客。
- Today we are talking about artificial intelligence and real-time subtitles. → 今天我们讨论了人工智能和实时字幕。
- Thank you for listening, and see you next time. → 感谢您倾听，下次见面。

### 5.3 冷启动（`ollama stop llama3.2:3b` 后，`data/runs/phase_d_translate_probe_cold_llama32_3b.json`）

- 第一次 zh→en 请求：`serviceMs` **2406ms**，u1 `latencyMs` 2406ms；u2/u3 随后的 service 为 108/125ms；该场景 wall 2.64s；
- 之后的 en→zh 场景 wall 0.28s（service 108/79/77ms）。
- 另一次更早的首次冷启动（Ollama 长时间空闲后）曾观测到 **约 58 秒**才返回第一句（开发期日志，未写入 JSON）；因此将默认单次请求超时从 30s 放宽到 **90s**。冷启动主要取决于 Ollama/模型加载；`latencyMs` 会如实包含这段时间。
- 热态/冷态都验证了：原文 final 先出，译文随后；会话不因等待翻译而跳过原文。

### 5.4 故障路径（真实路径 + 单测）

**模型不存在**（`data/runs/phase_d_translate_probe_missing_model.json`）：

```text
[final u=u1..u3] 3 条原文均正常发出
[translation.error u=u1..u3] translation_model_not_found: model 'llama3.2:3b-missing' not found
subtitle_finals=3 translations=0 errors=3 stopped=True stop_ok=True
```

探针返回 1（未全部成功），但会话正常停止、原文未受影响。

**Ollama 地址不可达**：

```text
[probe] cannot list Ollama models: translation_unavailable: cannot reach Ollama at http://127.0.0.1:1: [WinError 10061] ...
```

`translation.listModels` 返回 `available:false` + `error{code:"translation_unavailable"}`（worker 单元测试）；`OllamaTranslator` 对不可达/超时/5xx 的重试与错误映射由单测覆盖（本地假 HTTP 服务，不依赖真实 Ollama）。会话内 Ollama 不可达时逐句 `translation.error`、原文继续，不会把 `session.state` 置为 `error`（session 集成测试覆盖）。

### 5.5 正式 worker 协议层

- 真实 worker 子进程调用 `translation.listModels`：`available=true`，返回 **18** 个本机模型，包含 `llama3.2:3b`；`url=http://127.0.0.1:11434`。
- 静音会话（不播放音频）带翻译配置启动/停止：`experiments/realtime_console.py --language zh --seconds 3 --translate-to auto --ollama-model llama3.2:3b` → `CONSOLE_OK`，`finals=0 partials=0 translations=0 translation_errors=0`，exit 0，worker RSS 峰值 693.8MB；见 `data/runs/phase_d_silent_console.json`。
- 本轮没有播放测试音频；真实的“音频→译文”完整链路留待 UI 接线后按耳机白名单再做（音频识别链路已在阶段 C 验证）。

## 6. 质量观察与限制

- 质量样本只有 6 句清晰 TTS 文本（`llama3.2:3b`），译文通顺、语义正确；**不是统计性质量评估**，未测噪声/会议/长难句/专有名词/日韩。
- `auto` 目标只定义中↔英；日/韩等需显式 target；未做日/韩真实译文质量验证。
- 翻译目标/模型在会话内固定，切换需重新 `session.start`；`translation.retry` 未实现；本地专用翻译引擎仍 `planned`。
- 单 worker FIFO 串行：后面的句子 `latencyMs` 会包含排队时间；`serviceMs` 单独给出。若 Ollama 持续很慢，队列会积压（不丢原文，不阻塞 ASR）。
- 冷启动可能较长（2.4s–约 58s 观察值），取决于 Ollama 模型加载/显存状态；默认 90s 超时。
- 错误消息是英文诊断文本；UI 应按 `code` 本地化显示。
- 不自动下载/启动 Ollama 模型；`llama3.2:3b` 必须已安装且 Ollama 正在运行，否则原文可用、译文报错。
- `subtitle.final.language` 依赖 Whisper `info.language`；无检测语言的测试替身/引擎会省略该字段，自动目标可能退化为 `translation_target_required`（显式目标仍可用）。

## 7. 复现

```powershell
cd "E:\STT Subtitles"
$env:PYTHONIOENCODING = "utf-8"

# 全部后端测试
uv run pytest backend/tests -q

# 真实 Ollama 冒烟（文本级；不播放声音；默认 llama3.2:3b、中英双向）
uv run python experiments/translate_probe.py --model llama3.2:3b

# 冷启动对比（会停止本机 llama3.2:3b 的已加载实例）
ollama stop llama3.2:3b
uv run python experiments/translate_probe.py --model llama3.2:3b `
    --out data/runs/phase_d_translate_probe_cold_llama32_3b.json

# 故障路径
uv run python experiments/translate_probe.py --model llama3.2:3b-missing --scenario zh-en `
    --out data/runs/phase_d_translate_probe_missing_model.json
uv run python experiments/translate_probe.py --url http://127.0.0.1:1 --scenario zh-en

# 静音 worker 协议（带翻译配置；不播放声音）
uv run python experiments/realtime_console.py --language zh --seconds 3 `
    --translate-to auto --ollama-model llama3.2:3b `
    --out data/runs/phase_d_silent_console.json

# 可选：播放测试音频 + 翻译（只允许耳机端点，需用户同意；本轮未运行）
# uv run python experiments/realtime_console.py --language zh --play data/samples/zh_mixed.wav `
#     --translate-to auto --ollama-model llama3.2:3b
```

产物在 `data/runs/`（gitignore）：

- `phase_d_translate_probe.json`（热态）
- `phase_d_translate_probe_cold_llama32_3b.json`（冷启动）
- `phase_d_translate_probe_missing_model.json`（模型不存在）
- `phase_d_silent_console.json`（静音 worker + 翻译配置）

## 8. 下一步

1. 用户完成 QML 视觉/页面改造；之后由用户/授权后再接实时 UI；
2. 阶段 E 桥接（typed `WorkerClient`/控制器）与悬浮窗；UI 可调用 `translation.listModels` 与 `session.start.translation`，消费 `translation.final`/`translation.error`；
3. 可选增强：`translation.retry`、会话内切换模型/目标、本地引擎、日/韩质量验证、真实音频环路翻译验收。
