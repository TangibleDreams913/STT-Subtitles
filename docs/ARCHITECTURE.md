# 架构说明 — 实时悬浮字幕

> 更新：2026-12-19 · 需求见 [REQUIREMENTS.md](REQUIREMENTS.md) · 路线图见 [ROADMAP.md](ROADMAP.md)
>
> **现状**：阶段 0 的框架（Qt 6/QML 壳 + Python sidecar 握手桥）已实现并验证；阶段 B 的实时抓音与双引擎对比已完成，**等待用户选定引擎，阶段 C 尚未开始**。阶段 B 的正式结论见 [STT_ENGINE_COMPARISON.md](STT_ENGINE_COMPARISON.md)。
> 文中标注「计划」的组件/协议/界面均未实现，不是当前代码的一部分。

## 1. 产品链路（目标）

```text
选定的系统播放设备
      │  WASAPI loopback（sidecar，首选 Python SoundCard）
      ▼
16 kHz 单声道 PCM ──► 环形缓冲 ──► VAD / 端点检测
                                      │
                                      ▼
                            本地实时识别引擎（待阶段 B 选型）
                                      │
                                      ▼
                          字幕片段稳定 / 去重 / 断句
                              │               │
                              ▼               ▼（final 片段）
                        QML 悬浮窗 ◄── 桥 ◄── Ollama 翻译队列
                        原文 + 译文             （Ollama 本地）

 QML 控制/设置窗口 ──► WorkerClient（C++）──JSON-lines──► Python sidecar
```

## 2. 关键决策

| 决策 | 选择 | 说明 |
|---|---|---|
| 桌面技术 | C++ Qt 6 + QML | 用户要求 QML 原生 Qt 页面；已有 Qt 6.10.2 MSVC 套件、QtMultimedia、Qt Creator |
| 计算层 | Python sidecar（项目 `.venv`） | faster-whisper / sherpa-onnx / 音频库生态在 Python；避免另装 CUDA Toolkit |
| 抓音位置 | 首选 Python sidecar 的 WASAPI loopback（`soundcard`，已在本机枚举到 7 个 loopback 设备） | 音频直接进入识别进程，不跨进程搬 PCM；若不稳定，备选 `PyAudioWPatch` 或 C++ 原生 WASAPI，协议/UI 不受影响 |
| 进程间通信 | 现有 v1 JSON-lines 继续做控制/事件通道 | 若未来需要大量 PCM 跨进程，再评估专用二进制通道；首选方案不需要 |
| 实时识别引擎 | **阶段 B 推荐 Whisper，待用户选型**：faster-whisper + VAD 准实时 vs sherpa-onnx 原生流式 | 阶段 B 实测：Whisper 准确率/延迟/多语言更优；sherpa 纯 CPU、更省资源但准确率较低。详见 [STT_ENGINE_COMPARISON.md](STT_ENGINE_COMPARISON.md) |
| 翻译 | 先 Ollama 本地大模型；本地专用引擎预留 | 只翻译 final 片段；原文先出、译文异步；不阻塞识别 |
| 语言 | 识别语言、翻译目标都可切换；**多语言可扩展，不只中英** | 首版先验收中↔英；模型/协议/设置不写死中英 |
| UI | 悬浮窗 + 控制/设置窗口；视觉与配色由用户决定 | 当前 `qml/Main.qml`、`Theme.qml` 仅中性占位 |
| 旧文件转写路线 | 暂缓 | 现有框架保留；批量/编辑/导出不再作为首版目标 |

## 3. 当前已实现（阶段 0 框架 + 阶段 B 实验）

### 3.1 组件

```text
┌────────────────────────────────────────────────────────────┐
│ STTSubtitles.exe（C++20, Qt 6.10.2）                        │
│  QML：qml/Main.qml（中性占位）、qml/theme/Theme.qml          │
│  main.cpp：加载 QML；--smoke-test / --screenshot；生命周期   │
│  WorkerClient：QProcess、请求 id/超时、事件、状态、日志      │
│  JsonLineParser：字节流 → 完整行                             │
└──────────────────────────┬─────────────────────────────────┘
                           │ stdin/stdout：UTF-8 JSON，一行一帧
                           │ stderr：日志
┌──────────────────────────▼─────────────────────────────────┐
│ python -u -m stt_worker（项目 .venv, Python 3.12）           │
│  protocol.py：信封、校验、错误码                             │
│  worker.py：同步分发 ping / capabilities / shutdown         │
│  __main__.py：stdio、日志、异常兜底                          │
└────────────────────────────────────────────────────────────┘
```

- 当前 sidecar 只用标准库；**没有**音频、识别、翻译、持久化代码。
- 当前 QML 只显示标题、占位说明、sidecar 状态与 pong；**还不是**实时字幕界面。
- 现有测试：pytest 8 项（真实子进程协议）、Qt Test 1 项（行解析）、`--smoke-test`、开窗/关窗生命周期。
- 阶段 B 的实时能力在 `experiments/` 中验证（`PyAudioWPatch` loopback → 16k → faster-whisper VAD 或 sherpa-onnx 流式 → partial/final 事件）；尚未接入正式 sidecar/QML。安全规则：仅允许 `扬声器 (2- Realtek(R) Audio)` 耳机端点。详见 [experiments/README.md](../experiments/README.md)。

### 3.2 当前生命周期

```text
主程序启动
  → --smoke-test ? 无窗口握手（ready → ping → pong → shutdown）并退出
  → 加载 QML（失败 → 非 0 退出）
  → worker.start()（starting）
  → ready 事件 → ready；交互模式自动 ping()
  → pong → lastPong 更新，QML 显示
  → 关窗 → aboutToQuit → WorkerClient::shutdown()
      → 发 shutdown → 等最多 2s → terminate 1s → kill 0.5s
  → 退出
```

`WorkerClient` 的解释器解析顺序：`STT_WORKER_PYTHON` → 从 exe 目录向上找 `.venv\Scripts\python.exe` / `python\python.exe`；找到源码根时自动补 `PYTHONPATH=<root>/backend`。详细见 [IPC_PROTOCOL.md](IPC_PROTOCOL.md)。

## 4. 目标架构（计划）

### 4.1 Python sidecar：实时管线

计划模块（文件名可在阶段 C 细化，职责边界如下）：

| 模块 | 职责 |
|---|---|
| 音频采集 | 枚举输出设备、选定设备、WASAPI loopback 持续读取 PCM；设备变化/错误事件 |
| 重采样 / 环形缓冲 | 任意设备格式 → 16 kHz 单声道；有界缓冲、丢弃过旧数据；背压保护 |
| VAD / 端点 | 静音门控、语音段起止、最长片段切分；避免无语音时调用识别 |
| 识别适配器 | 阶段 B 胜出引擎（faster-whisper 或 sherpa-onnx）的封装；输出 partial/final、时间戳与语言信息 |
| 字幕稳定器 | 片段合并/去重、尾部修正、断句；区分部分结果与已稳定结果 |
| 会话管理 | 开始/停止/取消；线程生命周期；错误回报；单会话限制；资源清理 |
| 翻译队列 | 仅消费 final 片段；顺序、重试、超时、缓存；Ollama 请求；与识别线程解耦 |
| 事件发送 | 所有 stdout 写入串行化（锁/队列）；stderr 日志；不能让事件阻塞识别主路径 |

**线程模型（计划）**：抓音线程 → 有界定长队列 → VAD/识别工作线程 → 字幕事件；翻译线程单独消费 final 片段；主线程继续读取 JSON 请求并分发。当前 `run_worker` 的同步循环需要演进为“控制循环 + 后台会话线程”，且保持 `ping`/`capabilities`/`shutdown` 行为兼容。

**输出策略（计划）**：

- partial：用于悬浮窗即时显示，可被后续修订替代；不送翻译。
- final：端点确定/稳定后的片段；进入字幕显示与翻译队列；带稳定 id 与起止时间。
- 停止会话后，未完成片段丢弃或收尾（阶段 C 明确）。

### 4.2 协议（计划，阶段 C 冻结）

继续使用 [IPC_PROTOCOL.md](IPC_PROTOCOL.md) 的 NDJSON 信封。计划新增（**未实现、未冻结**）：

- 请求：`audio.listDevices`、`session.start`、`session.stop`（可加 `session.pause/resume`）、翻译配置/模型列表等
- 事件：`session.state`、`subtitle.partial`、`subtitle.final`、`translation.final`（或统一在字幕事件中）、`session.error`、`session.metrics`
- 长任务事件带 `requestId` 或 `sessionId`；客户端按 id 关联，不依赖帧顺序
- 兼容性：现有 v1 方法/帧格式保留；若必须破坏兼容则提升 `PROTOCOL_VERSION` 并在 C++ 明确拒绝旧版

### 4.3 C++ / QML：从框架到产品

- `WorkerClient`：在现有通用 `request()` 之上增加实时方法的封装与事件分发；请求超时对长会话不适用（`timeoutMs=0` 或改用事件驱动）。
- `qml/Main.qml`：阶段 E 改造为控制/设置窗口（开始/停止、设备、语言、翻译、外观、状态、延迟）。
- `qml/Overlay.qml`（计划）：独立无边框置顶窗口；透明背景；可拖动；锁定点击穿透（Win32 `WS_EX_LAYERED`/`WS_EX_TRANSPARENT`/`WS_EX_NOACTIVATE` 等，具体在 E 阶段验证）；不抢焦点、不占任务栏。
- `qml/theme/Theme.qml`：保留 token 机制；**最终视觉/配色由用户决定**。
- 设置持久化：`%LOCALAPPDATA%\STT Subtitles\`（QSettings 或 JSON；阶段 E 定）；模型与音频不写入设置文件。

### 4.4 翻译（计划）

- 提供统一翻译接口 `translate(texts, sourceLang, targetLang, context)`；先实现 Ollama 提供者；本地专用引擎作为另一提供者预留（界面置灰）。
- Ollama 默认地址 `http://127.0.0.1:11434`；模型列表从本机获取；默认模型首次由用户选择（用户此前选择）。
- 仅翻译 final 片段；按顺序发送；译文事件带对应片段 id；失败保留原文并显示非阻塞错误。
- 多语言：识别语言与翻译目标来自可扩展列表；首版验收中↔英，扩展语言清单待确认。

## 5. 目录（目标）

```text
STT Subtitles/
├─ src/…                      现有 C++ 桥（保留、演进）
├─ qml/Main.qml              现为中性壳；阶段 E 改为控制/设置窗口
├─ qml/theme/Theme.qml       中性 token 占位（最终由用户定）
├─ qml/Overlay.qml           计划（阶段 E）
├─ backend/stt_worker/       现有协议；阶段 C/D 新增音频、识别、翻译等模块
├─ experiments/              阶段 B：抓音探针、双引擎脚本、样音与评测（实际存在）
├─ data/models/              计划：模型缓存（gitignore）
├─ docs/
│  ├─ REQUIREMENTS.md        需求基线（本版）
│  ├─ ARCHITECTURE.md        本文
│  ├─ IPC_PROTOCOL.md        协议 v1 + 计划中的实时扩展
│  ├─ ROADMAP.md             阶段与决策
│  └─ STT_ENGINE_COMPARISON.md  阶段 B 实测报告（实际存在）
├─ scripts/build.ps1, run.ps1  现有构建/运行脚本（保留）
└─ tests/, backend/tests/    现有测试（保留、扩展）
```

旧文件路线相关文档/计划已从主线撤下；代码与历史提交保留。

## 6. 风险与缓解（当前重点）

1. **引擎不确定**：faster-whisper 不是原生流式、延迟/断句需调；sherpa-onnx 原生流式但质量/中英混合/模型语言支持需实测。→ 阶段 B 同条件对比；不提前写死正式接口。
2. **环回抓音**：设备格式多样、静音/独占/DRM、设备切换；`soundcard` 在长时间运行下的稳定性未知。→ 先做抓音探针；必要时换 `PyAudioWPatch` 或 C++ WASAPI；保底不抓麦克风。
3. **CUDA 环境**：新 `.venv` 需要 cuBLAS/cuDNN；系统 Python 里的 torch DLL 不会自动共享。→ 阶段 B 安装并实测 GPU；保留 CPU 回退与明示。
4. **字幕幻觉/重复**：VAD、模型、滚动识别都可能产生；→ 阶段 B 记录重复/闪烁指标，阶段 C 加稳定器与静音门控。
5. **线程与背压**：实时管线需要异步会话，现有同步分发器需重构；→ 有界队列、取消/超时、单会话、资源回收；先写协议规范再实现。
6. **多语言扩展**：不同引擎/模型语言能力不同，不能只围绕中英设计。→ 语言列表数据化；阶段 B/C 评估扩语言可行性；首批清单待用户确认。
7. **UI/覆盖**：置顶/穿透涉及 Win32 细节，独占全屏不保证；→ 先按普通浏览器/播放器场景实现与验证。
8. **打包体积**：Python + CUDA + 模型可能很大；→ 到 F 阶段评估模型随包/首次下载，再申请安装工具。

## 7. 历史说明

阶段 0 曾按“文件批量转字幕（含翻译、编辑、导出）”方向搭建框架；项目所有者随后澄清真实目标为“实时系统音频 → STT → 悬浮字幕”。本版架构以新方向为准，旧文件工作流暂缓；Qt/QML 外壳、sidecar 桥、协议基础、测试与脚本继续沿用。
