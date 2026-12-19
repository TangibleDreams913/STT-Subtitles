# 路线图 — 实时系统音频悬浮字幕

> 更新：2026-12-20
> 当前状态：**阶段 0「框架」、A「需求基线」、B「双引擎实测对比」、C「实时核心管线」、D「实时翻译（后端）」已完成；`WorkerClient` 实时主流程 typed QML 桥接已实现。** 用户正在负责 QML 视觉/页面/图标改造；QML 控件绑定、悬浮窗、设置持久化与安装包尚未完成。
> 需求依据见 [REQUIREMENTS.md](REQUIREMENTS.md)。每个阶段都需项目所有者批准后实施。

## 方向

**实时抓取选定的系统播放声音 → 本地实时识别 → 置顶悬浮字幕；首版包含中英实时双语字幕，语言架构可扩展到中英之外。**

旧的“文件/视频批量转字幕 + 时间轴编辑 + 导出”路线**暂缓**（已有框架代码保留，见文末）。

## 阶段总览

| 阶段 | 状态 | 内容 | 出口 / 验收 |
|---|---|---|---|
| 0 · 框架 | 已完成 | Qt 6/QML 工程、sidecar 握手桥、测试、中性 UI 壳 | 构建、pytest 8、ctest 1/1、smoke 通过（见 README） |
| A · 需求基线 | 已完成 | `REQUIREMENTS.md`；README / ROADMAP / ARCHITECTURE / IPC 说明改写为实时方向 | 文档一致、现有测试仍全绿、文档提交 |
| B · 引擎对比验证 | **已完成** | 环回抓音验证；faster-whisper 准实时 vs sherpa-onnx 流式 | 报告与推荐已出；用户已选 Whisper |
| C · 实时核心管线 | **已完成** | 音频采集/回调缓冲/VAD/识别/字幕事件/会话管理/协议/无 UI 验收 | 控制台真实环路中英文通过；生命周期/错误/静音通过；10 分钟 soak 完成（期间有其它音频活动；RSS 稳定，详见 PHASE_C_VERIFICATION.md） |
| D · 实时翻译 | **已完成（后端）** | Ollama 中英互译、目标语言解析/切换、异步译文、失败降级 | 原文先出、译文后补；FIFO 对齐；53 项测试；真实 `llama3.2:3b` 中→英/英→中 各 3 句成功，热态 service 77–125ms；模型缺失/不可达/超时路径通过；详见 PHASE_D_VERIFICATION.md |
| E · 悬浮窗 + 控制/设置 UI | **进行中** | QML 视觉/图标由用户改造；`WorkerClient` 实时主流程 typed API 已完成（设备/语言/翻译/模型/开始停止/字幕与译文/错误；见 UI_BRIDGE.md）；后续用户绑定 QML 控件，再做悬浮窗/设置持久化 | 桥接单测 6 场景 + 可选真实 sidecar 选项加载通过；待 QML 绑定后做端到端与悬浮窗验收 |
| F · 安装包 | 未开始 | Inno Setup 等（待申请） | 安装→冷启动→转写/翻译→卸载 |

## 阶段 B — 技术验证与两条识别路线对比（已完成）

**结果**：两条路线都跑通“耳机播放 → WASAPI loopback 抓音 → 实时字幕事件”；详见 [STT_ENGINE_COMPARISON.md](STT_ENGINE_COMPARISON.md)。

- **Whisper**（`large-v3-turbo` + Silero VAD 分段/滚动 partial，GPU）：中文 CER **4.6% / 2.3%**（模拟 / 真实环路），英文 WER **2.7%**；final 平均延迟 **0.88–0.95s**，首个 partial **0.51–0.56s**；RSS 749–772MB，RTF 0.21–0.23，显存增量约 1.9GB。
- **sherpa multi2025**（原生流式 Zipformer，CPU 4 线程）：中文 CER **20.0% / 18.3%**，英文 WER **13.7%**；final 平均延迟 **1.32–1.37s**，首个 partial **0.62–0.78s**；RSS 460–486MB，RTF 0.06–0.07；模型不含韩语。
- 旧 `bilingual2023` 因严重重复（中文 CER 41.1%）淘汰。
- **结果**：用户已选 **Whisper 路线**（阶段 C 已按其实现）；sherpa 保留为实验记录，暂不接入。
- 实验代码在 `experiments/`；样音、模型、运行日志与原始指标在 `data/`（gitignore）。依赖与复现见 [experiments/README.md](../experiments/README.md)。
- **测试音频安全**：所有实验只使用 `扬声器 (2- Realtek(R) Audio)` 耳机端点；禁止 EDIFIER M25 等其它输出。早期一次 7 秒误播在用户提醒后已改为精确白名单。
- 本轮未做：翻译、悬浮窗、10 分钟以上稳定性、日语/韩语样音、噪声/会议素材（留阶段 C/E 验证）。样本为清晰的 SAPI TTS，单次运行。

## 阶段 C — 实时核心管线（已完成）

**结果**：正式 sidecar 已具备实时识别会话能力，无 UI 控制台与 C++ 探针均完成真实环路验收；详见 [PHASE_C_VERIFICATION.md](PHASE_C_VERIFICATION.md) 与 [IPC_PROTOCOL.md](IPC_PROTOCOL.md)。

- 新模块：`audio.py`（PyAudioWPatch loopback 回调采集、设备枚举/选择、16k 重采样）、`asr_whisper.py`（`WhisperRuntime` + 带 utteranceId/revision 的 VAD 分段引擎、CUDA→CPU 回退）、`session.py`（单会话状态机/线程/停止/错误映射）、`languages.py`（多语言注册表）、`cuda_runtime.py`（开发期 CUDA DLL 定位）。
- 协议 v1 增量已实现：`audio.listDevices`、`session.start`、`session.stop`；事件 `session.state`、`subtitle.partial`、`subtitle.final`；线程安全 stdout writer；`session.start` 响应先于会话事件。
- `capabilities.engines.asr.status = "available"`；语言表 13 项（auto/zh/en/ja/ko/es/fr/de/ru/pt/it/ar/hi）；阶段 C 时翻译仍 `planned`（阶段 D 已实现，见下）。
- 真实环路：中文（6 finals / 53 partials）与英文（5 finals / 39 partials）经耳机播放 → loopback → 正式 worker → 事件；内容与阶段 B 相当。
- 静音 8s 无 partial/final；重启复用已加载模型（首次 listening 3.25s → 第二次 0.17s）；`session_busy`、`session_stop_timeout`、`model_unavailable`、`audio_device_unavailable` 等错误路径验证；shutdown during session 干净退出。
- C++ `--realtime-probe --language zh --seconds 58` 真实环路：收到 `REALTIME_PROBE_OK finals=7 partials=45`；C++ 事件通路验证通过。QML/正式 UI 未改。
- 关键修复：PyAudioWPatch 阻塞 `read` 在系统完全静音时会一直等待 → 改为**回调 + 有界队列**，`read_chunk` 0.25s 超时返回 `None`，静音时 stop/shutdown 保持响应；会话工厂在开启采集前预加载模型（避免 listening 误报与停止超时）。
- 测试：pytest 29 项通过（旧 8 + 新 21）；ctest 1/1；build/smoke 通过。
- 未做：翻译、QML/悬浮窗/设置、安装包、日/韩质量验证；10 分钟 soak 的最终数值见 PHASE_C_VERIFICATION.md。

## 阶段 D — 实时翻译（后端已完成，2026-12-20）

**结果**：翻译后端已接入正式 sidecar；详见 [PHASE_D_VERIFICATION.md](PHASE_D_VERIFICATION.md) 与 [IPC_PROTOCOL.md](IPC_PROTOCOL.md)。**本轮未改 C++/QML**（用户正在自行做 UI）。

- 新增 `backend/stt_worker/translation.py`：`OllamaTranslator`（标准库 HTTP，默认 `http://127.0.0.1:11434`，可用 `STT_OLLAMA_URL` / 请求 `url` 覆盖；单次超时 90s）、`TranslationConfig`、`TranslationQueue`。
- 协议 v1 增量：`translation.listModels`；`session.start.translation {enabled, engine, model, targetLanguage, url?}`；事件 `translation.final` / `translation.error`；`subtitle.final.language`（Whisper 检测语言）。
- 行为：只翻 final；原文先发、译文异步后到；FIFO 队列；LRU 去重缓存；可重试错误重试 1 次（0.25s 间隔）；失败降级只显示原文；`auto` = 中↔英，其它源语言需显式目标；同语种跳过。
- 故障隔离：Ollama 不可达 / 模型不存在 / 未选模型都不让 `session.start` 失败，也不阻塞 ASR；逐句 `translation.error`（或会话级 `translation_model_required`）；`session.state` 仍 listening。
- 停止：`finish()` final → 翻译队列最多等当前在途约 2s（排队未开始丢弃、迟到结果抑制）→ `stopped`；`session.stop` 仍约 5s 预算。
- `capabilities.engines.translation` 更新为 `available`；`ollama` available、`local` planned（本地专用引擎仍预留）。
- 验证：pytest **53 passed**（阶段 C 29 → +24）；真实 `llama3.2:3b` 中→英、英→中 各 3 句全部成功（热态 service 77–125ms；`ollama stop` 后冷启动首句 2406ms；更早一次极端冷启动约 58s，默认超时已放宽到 90s）；模型不存在 → 3 原文照常 + 3 `translation_model_not_found`；地址不可达 → `translation_unavailable`；正式 worker 静音会话带翻译配置正常启动/停止。
- 未做：QML/UI 接线、`translation.retry`、会话内切换模型/目标、本地引擎实现、日/韩真实质量、播放音频的真实环路翻译验收（留待 UI/后续；本轮不播放声音）。

## 阶段 E — 悬浮窗 + 控制/设置界面

- 先按约定把交互/布局方案给用户确认；配色与视觉由用户决定（当前中性 token 只是占位）
- `qml/Overlay.qml`：置顶、无边框、透明、可拖动、锁定点击穿透、原文/译文、可调行数；`Main.qml` 改造为控制与设置窗口
- 外观：字号、位置、透明度、背景、显示行数；即时生效；设置持久化到 `%LOCALAPPDATA%\STT Subtitles\`
- 首版不含全局热键、托盘、历史（未选）；从控制窗口解锁/停止
- 验证：真实浏览器/播放器播放下的悬浮字幕；拖动/锁定/点击穿透；多显示器与 DPI；设置持久化；截图存档
- 风险：Windows 顶层窗口与点击穿透细节；其他窗口遮挡；独占全屏不保证

## 阶段 F — 打包与安装包

- 本机尚无 Inno Setup / NSIS / WiX；到阶段 F 再向用户申请安装 Inno Setup 6（或用户指定工具）
- 打包 Qt 运行库、Python sidecar 与依赖、模型（或首次下载）；确定数据/模型目录；卸载清理
- 验证：安装 → 冷启动 → 抓系统音频 → 双语悬浮字幕 → 关闭卸载；README 更新
- 风险：安装包体积（模型/CUDA）、路径、首次启动模型下载体验

## 多语言路线（正式需求）

- 识别语言与翻译目标都不能写死为中/英：设置与协议使用可扩展语言列表；识别语言可选“自动”或手动指定。
- 首版先以中↔英验收（已有 TTS 样音）；**用户已选日语、韩语为优先扩展语言**；其他候选包括西班牙语、法语、德语等（具体验收顺序待确认）。
- 各引擎对语言的支持不同（例如某些流式模型仅中英；Ollama 可处理多语言翻译）；阶段 B/C 选型时应把扩展语言的可行性纳入评估，避免后续被单一模型锁死。
- 阶段 B/C/D 的实测只覆盖中英；Whisper 单一多语言模型更利于日/韩扩展，sherpa multi2025 不含韩语。日/韩样音与识别/翻译质量验证尚未进行，留待后续补测。

## 暂缓（旧路线）

- 文件上传、批量队列、时间轴字幕编辑器、SRT/VTT/TXT/JSON 导出、媒体预览与文件历史
- 相关讨论见 git 历史及旧版文档；阶段 0 的 Qt/QML 壳、sidecar 桥、构建/测试仍被复用
- 何时恢复由用户决定，不在当前路线承诺内

## 待用户决定

1. 阶段 D 翻译后端与 `WorkerClient` 实时桥接已完成；接下来用户按 [UI_BRIDGE.md](UI_BRIDGE.md) 绑定 QML 控件（设备/语言/翻译/模型/开始停止/字幕），再做悬浮窗/设置持久化，最后阶段 F 安装包。
2. 日语、韩语已选为优先扩展语言；尚未做样音/识别/翻译质量验证（本机无日韩 SAPI 语音，可能用在线 TTS 或你提供的素材）。
3. 本地专用翻译引擎的最终选型（Argos / NLLB / opus-mt / 其他）。
4. 悬浮窗与设置窗口的 UI/配色/布局（阶段 E 前）；当前为中性占位。
5. 阶段 F 的安装包工具（Inno Setup 是否可安装）与模型分发方式。
6. 控制窗口关闭后的行为（暂定退出应用，不做托盘/热键）。

## 已明确不在首版

- 独占全屏游戏覆盖、DRM/受保护内容
- 麦克风采集/混音
- 全局热键、系统托盘、字幕历史（未选，可后续加）
- 云端 STT、默认云端翻译、账号/同步
- macOS / Linux 适配、自动更新
