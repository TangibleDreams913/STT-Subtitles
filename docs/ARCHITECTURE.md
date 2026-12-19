# 架构说明 — 实时系统音频悬浮字幕

> 更新：2026-12-20 · 需求见 [REQUIREMENTS.md](REQUIREMENTS.md) · 路线图见 [ROADMAP.md](ROADMAP.md) · 验收见 [PHASE_C_VERIFICATION.md](PHASE_C_VERIFICATION.md) / [PHASE_D_VERIFICATION.md](PHASE_D_VERIFICATION.md)
>
> **现状**：阶段 0 框架、阶段 A 需求、阶段 B 引擎对比、阶段 C 实时核心管线、阶段 D 实时翻译后端已完成。识别为 **faster-whisper `large-v3-turbo`**；翻译为 **Ollama 本地大模型**。用户正在负责 QML 视觉/页面/图标改造；阶段 E 的 UI 接线/悬浮窗、设置持久化与阶段 F 安装包尚未完成。

## 1. 产品链路（已实现：识别 + 翻译后端；UI 待接）

```text
选定的系统播放设备
      │  WASAPI loopback（worker 会话线程，PyAudioWPatch 回调）
      ▼
48 kHz 立体声 PCM（回调）──► 有界队列 ──► 16 kHz 单声道（soxr）
                                                │
                                                ▼
                                   WhisperStreamEngine
                              Silero VAD 分段 / 端点 / partial 重转
                                          │
                                          ▼
                                subtitle.partial / subtitle.final
                                          │
                         ┌────────────────┴────────────────┐
                         ▼                                 ▼
             subtitle.final（带 language）       TranslationQueue（FIFO 线程）
                         │                         Ollama /api/chat（只翻 final）
                         │                                 │
                         │                                 ▼
                         │                       translation.final / error
                         ▼                                 ▼
                       C++ WorkerClient（通用 request/event + 实时 typed QML API）
                                          │
                             阶段 E：QML 悬浮窗（尚未实现；当前 QML 为用户在改的静态页面）
```

阶段 D 已实现：final 片段 → 翻译队列（Ollama，原文先出/译文后到）→ `translation.final`；阶段 E 再消费这些事件显示双语。

## 2. 关键决策

| 决策 | 选择 | 备注 |
|---|---|---|
| 桌面技术 | C++20 Qt 6 + QML | 用户要求 QML 原生 Qt；UI 由用户决定，当前仍是中性占位 |
| 计算层 | Python sidecar（项目 `.venv`） | faster-whisper/音频库生态；不安装 torch 到项目 venv |
| 抓音 | PyAudioWPatch WASAPI loopback，**回调 + 有界队列** | SoundCard 在本机抓到全 0，已弃用；阻塞 read 在系统静音时会无限等待，故用回调；`read_chunk` 0.25s 超时返回 None |
| 识别 | faster-whisper `large-v3-turbo`，CUDA float16，CPU int8 回退 | 阶段 B 实测对比后用户选定；参数与实验一致（VAD 0.55s 端点 / 0.8s 合并 / 0.55s partial / 12s 强切） |
| 模型加载 | 会话线程内首次加载，之后常驻 | `session.start` 响应先于事件；首个 listening 约 3.25s，第二次约 0.17s |
| 语言 | 数据驱动注册表，当前 13 项（auto/zh/en/ja/ko/es/fr/de/ru/pt/it/ar/hi） | 不只中英；日/韩为优先扩展但尚未做质量验证 |
| 翻译 | Ollama 本地大模型（标准库 HTTP，90s 超时，`STT_OLLAMA_URL` 可配）；本地引擎预留 | 阶段 D 后端已完成：只翻 final、FIFO 队列、LRU 去重、1 次重试、失败只报非致命 `translation.error`；自动目标仅中↔英，其它源语言需显式目标；会话内模型/目标固定 |
| 测试音频安全 | 只允许 `扬声器 (2- Realtek(R) Audio)` 耳机端点 | 生产采集不硬编码设备；实验/验收脚本与 C++ probe 使用精确白名单；禁止 EDIFIER M25 等 |
| 旧文件路线 | 暂缓 | 框架代码保留，不再作为首版目标 |

## 3. 已实现的 sidecar（阶段 C + D）

| 模块 | 职责 |
|---|---|
| `audio.py` | `list_loopback_devices`（仅 WASAPI loopback，非麦克风）、`select_loopback_device(index/name/default)`、`LoopbackCapture`（回调→有界队列；`read_chunk(timeout=.25)` 返回 16k mono 或 None） |
| `asr_whisper.py` | `WhisperRuntime`（模型加载/常驻/CUDA→CPU 回退/VAD/转写）、`WhisperStreamEngine`（每会话状态：utteranceId `u1…`、revision、VAD 分组、partial/final） |
| `session.py` | `RealtimeSession`（后台线程、状态事件、抓音循环、停止时 finish 收尾、错误分类）、`SessionManager`（单会话、创建/停止/超时） |
| `languages.py` | 语言 code/label 注册表；`normalize_language`；翻译目标 `normalize_target_language` / `list_target_languages` / `resolve_target_language`；不合法 → `UnsupportedLanguageError` |
| `translation.py` | `OllamaTranslator`（`/api/tags`、`/api/chat`，超时/错误映射）、`parse_translation_config`、`TranslationQueue`（final FIFO、LRU 256、重试 1 次/0.25s、停止 2s 宽限+迟到抑制、事件 `translation.final/error`） |
| `cuda_runtime.py` | 开发期定位 cuBLAS/cuDNN DLL：`STT_CUDA_LIB_DIR` → 系统 Python 的 `torch\lib`；只改进程 DLL 搜索路径 |
| `protocol.py` | 帧编码、请求校验、错误码；`JsonLineWriter` 加锁（主线程响应 + 会话线程事件） |
| `worker.py` | 方法路由：`ping`、`capabilities`、`audio.listDevices`、`translation.listModels`、`session.start/stop`、`shutdown`；`after_response` 保证建会话事件晚于响应；shutdown 级联停会话；翻译配置解析/校验与可注入的模型列表/翻译器工厂 |
| `__main__.py` | stdio/日志设置；压掉第三方 INFO 噪音 |

### 3.1 线程与生命周期

```text
主线程：读 stdin → 解析 → dispatch → 写响应 → after_response（启动会话线程）→ 继续读
会话线程：starting → 加载/预热 Whisper → 打开 loopback → listening
          循环：队列取 PCM（0.25s 超时）→ feed → 发 partial/final
          启用翻译时：final 写出后入翻译队列；独立 FIFO 翻译线程（daemon）串行调 Ollama
          停止：stop_event → finish() 收尾 final → 停翻译队列（≤2s；迟到抑制）→ stopped
          错误：→ session.state error（错误分类见 IPC_PROTOCOL.md）
事件写：JsonLineWriter.send 加锁（不与响应字节交错）
```

- `Worker` 支持注入 `session_manager`、`device_lister`、`device_selector`，便于无声单测。
- 模型加载发生在会话线程、`listening` 之前；若加载期间收到 stop，加载结束后直接 stopped。
- 静音时 loopback 可能没有回调数据；`read_chunk` 超时返回 `None`，会话循环继续检查 stop_event，所以不会卡住停止/关闭，也没有字幕输出。
- 正常停止调用 `engine.finish()`，把当前活动句收尾为 final；错误结束不 flush。
- 停止/超时：`session.stop` join 最多 5s；超时 → `session_stop_timeout`；`shutdown` 先停会话再退出。
- 翻译线程：每会话一个 `stt-translation-<sessionId>`；只有 final 入队，原文先发；会话停止后不再接收/发出译文。模型为空时在 listening 后发一次会话级 `translation_model_required`，不阻塞原文；Ollama 不可达/模型不存在/超时只发非致命 `translation.error`。
- worker 不负责播放；验收脚本在独立进程里用 PyAudioWPatch 播放到耳机（不被 worker 混用）。

### 3.2 识别参数（与阶段 B 一致）

- `large-v3-turbo`（`data/models/whisper-large-v3-turbo`，`STT_MODEL_DIR` 可覆盖），CUDA float16；失败时尝试 CPU int8；`STT_ASR_DEVICE=cpu` 可强制 CPU。
- Silero VAD：threshold 0.5、min_speech 250ms、min_silence 300ms、speech_pad 200ms；间隔 <0.8s 合并；尾静音 ≥0.55s 出 final；最长 12s 强切；partial 每 0.55s（beam 1），final beam 5；`condition_on_previous_text=False`、`without_timestamps=True`。
- 预热：模型加载后用 1s 全零音频做一次与测试无关的 warm-up。
- 语言 `auto` 时不传 language 给 Whisper；手动 code 直接传入。
- 尚未做术语/热词提示词；专有名词错误（WASAPI loopback/Qt 6.10）保留为后续优化项。

### 3.3 能力与协议

完整规范见 [IPC_PROTOCOL.md](IPC_PROTOCOL.md)。实现摘要：

- 请求：`audio.listDevices`、`translation.listModels`、`session.start`（含可选 `translation` 配置）、`session.stop`，保留 `ping`/`capabilities`/`shutdown`。
- 事件：`session.state`（starting/listening/stopped/error；listening 带 device/language/asrDevice）、`subtitle.partial`（sessionId/utteranceId/revision/text）、`subtitle.final`（同 id 替换 partial；可选 `language` 检测语言）、`translation.final`（`utteranceId` 关联，含 `latencyMs/queueWaitMs/serviceMs/cached`）、`translation.error`（非致命，`code/retryable/utteranceId`）。
- `capabilities.engines.asr`：`status: available`、`engine: faster-whisper`、`model: large-v3-turbo`、`languages`、`defaultLanguage: auto`；`capabilities.engines.translation`：`status: available`、`defaultEngine: ollama`、`defaultUrl`、`targetLanguages`、`ollama` available / `local` planned。
- 同一 worker 单会话；新会话 `s1, s2…`；utteranceId 会话内递增。
- 错误码与客户端侧错误见协议文档 §6。

## 4. C++ / QML 侧

- **WorkerClient**：QProcess 启动 sidecar、请求 id/超时、`responseReceived`/`eventReceived`/`requestFailed`、日志转发、状态属性；`shutdown()` 同步兜底。阶段 C/D 的协议仍通过通用 `request()` 透传；在既有对象上新增了**实时主流程的 typed QML API**（`devices/languages/translationTargets/translationModels`、`selected*Row`、`translationEnabled`、`sessionState/isRunning/canStart/canStop`、`partialText/captions`、`sessionError*/translationError*`、`refreshOptions/refreshDevices/refreshTranslationModels/startSession/stopSession/clearCaptions`）。QML 的 `worker` 对象不用改名；字段/状态机/绑定示例见 [UI_BRIDGE.md](UI_BRIDGE.md)。
- **main.cpp 模式**：
  - `--smoke-test`：无窗口 ready→ping→pong→shutdown（框架回归）。
  - `--realtime-probe --language zh --seconds 58`：开发用 C++ 事件探针；仅接受 `扬声器 (2- Realtek(R) Audio)` 端点，`session.start`→打印事件→到时间 stop→`REALTIME_PROBE_OK finals=… partials=…`。播放由 `experiments/play_fixture.py` 驱动。非正式产品 UI。
  - 默认：加载中性 QML 主窗口（未接实时功能）。
  - `--screenshot`：开发截图。
- **QML（UI 试验版）**：按用户要求先暂停后续阶段，参照 TrashGo 改成 `qml/Main.qml` 的侧边栏（240px）+ 顶部栏（80px）+ `Loader` 异步动态加载页面；新增 `qml/components/{SidebarButton,Icon,WaveMark}.qml` 与 `qml/pages/{LivePage,HistoryPage,SettingsPage}.qml`。通用图标封装 `Icon.qml` 用 `Image` + `ColorOverlay`，`Icon.name` 直接对应 `assets/icons/<name>.svg`（CMake 注册为 `qrc:/icons/<name>.svg`，无映射表）。页面为静态视觉稿：参考 GarbagePage 的半透明卡片 + 主渐变 + 内嵌面板层次，只放用户向内容，不显示 worker/协议/引擎/页面文件名等工程信息；侧栏底部只留语音识别就绪状态。配色仍为中性 `Theme.qml` token；最终视觉由用户决定。尚未加 TrashGo 的 ripple/Toast/自定义字体/主题切换；实时控制与设置尚未接入。
- **QML 控件绑定**：桥接层（typed API）已就绪并有 Qt Test（6 场景假后端 + 可选真实 sidecar 选项加载）；但 `qml/` 控件尚未绑定开始/停止、设备/语言/翻译/模型、字幕列表——由用户自行改 QML。桥接只扩展 `WorkerClient`，未新增 context property；`main.cpp` 未改。

## 5. 阶段 B 实验（保留）

`experiments/` 保存双引擎对比脚本与报告：`audio_common.py`、`capture_probe.py`、`engines.py`、`run_engine.py`、`evaluate.py` 等；`docs/STT_ENGINE_COMPARISON.md` 为报告。它们不进入正式 sidecar 依赖路径（仅 `realtime_console.py`/`play_fixture.py` 复用 `audio_common` 的播放与白名单）。实验依赖仍在 `pyproject.toml` 中，打包前再拆分。

## 6. 目录（当前）

```text
STT Subtitles/
├─ src/main.cpp, src/worker/*          C++ bridge + probe
├─ qml/Main.qml, qml/theme/Theme.qml   UI 试验：侧栏/顶栏/Loader + 中性 token
├─ qml/components, qml/pages           SidebarButton/Icon/WaveMark + 三个用户向静态页面
├─ assets/icons/                       SVG 图标；文件名 = Icon.name = qrc:/icons/<name>.svg
├─ backend/stt_worker/                 已实现：audio, asr_whisper, session, languages,
│                                      translation, cuda_runtime, protocol, worker, __main__
├─ backend/tests/                      pytest 53 项（阶段 C 29 + 阶段 D 24）
├─ experiments/                        阶段 B 对比 + 阶段 C 验收 + 阶段 D 翻译探针
├─ tests/                              Qt Test：JsonLineParser + WorkerClient 实时桥接单测（6 场景）+ 可选 live
├─ scripts/build.ps1, run.ps1          构建/运行
├─ docs/REQUIREMENTS.md, ARCHITECTURE.md, IPC_PROTOCOL.md, ROADMAP.md,
│      STT_ENGINE_COMPARISON.md, PHASE_C_VERIFICATION.md, PHASE_D_VERIFICATION.md, UI_BRIDGE.md
├─ data/models, data/samples, data/runs（gitignore）
└─ build/, .venv/（gitignore）
```

## 7. 阶段进展与后续落点

### 阶段 D — 实时翻译后端（已完成，2026-12-20）

- `translation.py`：Ollama（本机 `http://127.0.0.1:11434`，`STT_OLLAMA_URL` 或请求 `url` 可配；模型来自本机 `translation.listModels`；不自动下载/启动模型）；本地专用引擎仍 `planned`。
- 只翻译 final；FIFO 队列、LRU 去重、1 次重试、90s 超时、2s 停止宽限；`translation.final` 按 `utteranceId` 关联；原文先发、译文后到；失败只发非致命 `translation.error`，不阻塞识别。
- 目标：`auto` = 中↔英；其它源语言需显式目标；同语种跳过；会话内固定目标/模型，切换需重新 `session.start`。
- 验收与限制见 [PHASE_D_VERIFICATION.md](PHASE_D_VERIFICATION.md)；`translation.retry`、会话内切换、本地引擎、日/韩质量、真实音频环路+翻译与 UI 消费未做。

### 阶段 E — 悬浮窗 + 控制/设置 UI

- `qml/Overlay.qml`：置顶/无边框/透明/可拖动/锁定点击穿透（Win32 扩展样式）、原文+译文、行数可调；`Main.qml` 改为控制/设置（开始/停止、设备、语言、翻译、Ollama 模型、外观、状态）。
- 设置持久化 `%LOCALAPPDATA%\STT Subtitles\`；多显示器/DPI；截图与真实浏览器/播放器覆盖验收；首版无全局热键/托盘/历史。
- 开工前先给用户确认布局/交互；配色由用户决定。

### 阶段 F — 打包

- Inno Setup（需申请安装）或用户指定工具；Qt 运行库、Python 运行时/sidecar 依赖（CUDA DLL、PyAudioWPatch 等）、模型（随包或首次下载）；数据/模型目录；安装→冷启动→识别/翻译→卸载。

## 8. 风险与待确认

1. **CUDA 分发**：开发期依赖系统 torch\lib 的 DLL；正式安装包必须自包含 CUDA 运行库（体积）或明确要求环境；CPU 回退本轮未测实时速度。
2. **与 Ollama 显存并存**：Whisper 约 1.9GB 显存，16GB 卡可同时承载常见 Ollama 模型；阶段 D 文本级探针未同时加载 Whisper，**并发显存/延迟/队列积压仍需在 UI 端到端阶段实测**，必要时错峰或卸载。冷启动可能 2.4s–约 58s（已观测）；默认 90s 超时。
3. **多语言质量**：日/韩已选优先，但本轮未测；本机无日韩 SAPI 语音，需要在线 TTS 或用户素材；Whisper 多语言能力需样音验证。
4. **专有名词/partial 抖动**：Whisper 对 WASAPI/Qt 等仍会误识；partial 更新较多，阶段 E 需 UI 节流/淡入；可评估术语提示词。
5. **设备热插拔/索引漂移**：当前错误路径能上报；自动跟随默认设备/热切换未做。
6. **独占全屏/DRM**：不保证覆盖；阶段 E 按普通浏览器/播放器场景验收。
7. **打包体积**：模型 + CUDA + Python 可能数 GB；阶段 F 评估模型随包/首启下载。
8. **控制窗口关闭行为**：暂定关闭退出；托盘/热键未选。

## 9. 历史

阶段 0 曾按“文件批量转字幕（含翻译、编辑、导出）”搭建了 Qt/QML 壳与 sidecar 握手桥；2026-12-19 用户澄清真实目标为“实时系统音频 → STT → 悬浮字幕”，方向修订并完成 A/B/C。2026-12-20 完成 D 翻译后端（Ollama，真实 `llama3.2:3b` 文本级冒烟）并继续由用户主导 QML/图标改造。旧文件工作流暂缓，相关代码/提交保留。
