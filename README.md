# STT Subtitles

Windows 本地**实时系统音频悬浮字幕**工具（开发中）。

> **方向已于 2026-12-19 修订**：本项目的目标是——实时抓取电脑正在播放的声音，在本机做语音识别，并在置顶悬浮窗中显示字幕；首版包含实时中英双语字幕，语言架构支持扩展到中英之外。此前“把文件批量转成可编辑/可导出字幕”的路线**暂缓**，相关框架代码保留。
>
> **当前状态：阶段 0「框架」、阶段 A「需求基线」、阶段 B「引擎实测对比」、阶段 C「实时核心管线」、阶段 D「实时翻译（后端）」已完成；`WorkerClient` 的实时主流程 typed QML 桥接也已实现。** 用户正在负责 QML 视觉/页面/图标改造（已换成通用 `Icon` + SVG 资源）；QML 控件绑定、悬浮窗、设置持久化与安装包尚未完成。
> 需求基线见 [docs/REQUIREMENTS.md](docs/REQUIREMENTS.md)，路线图见 [docs/ROADMAP.md](docs/ROADMAP.md)，实测报告见 [docs/STT_ENGINE_COMPARISON.md](docs/STT_ENGINE_COMPARISON.md)，阶段 C 验收见 [docs/PHASE_C_VERIFICATION.md](docs/PHASE_C_VERIFICATION.md)，阶段 D 验收见 [docs/PHASE_D_VERIFICATION.md](docs/PHASE_D_VERIFICATION.md)。

![UI 试验：侧边栏 + 顶部栏 + Loader 页面](docs/screenshots/ui-sidebar-topbar.png)

*UI 试验版「实时字幕」页：240px 侧边栏 + 80px 顶部栏 + Loader 异步页面；半透明卡片叠在中性渐变上（参考 GarbagePage 的材质层次），配色是中性占位，最终由你调整。*

## 目标（修订后）

- **声音**：用 WASAPI loopback 抓取系统播放声音；默认输出设备 + 设置里可选择其他输出设备；不抓麦克风
- **识别**：本地实时识别；识别语言可设为“自动”或手动指定，**语言不限于中英**（首版先验收中↔英；你已选日语、韩语为优先扩展语言，其他待定）
- **翻译**：首版就做实时中英双语字幕；翻译目标可切换（英文 / 中文 / 关闭，后续扩展更多语言）；原文先出、译文随后
- **翻译引擎**：先接本地 Ollama 大模型；本地专用引擎保留接口与置灰入口
- **悬浮窗**：置顶、无边框、半透明、可拖动；锁定后点击穿透；字号、位置、透明度、背景、显示行数可调
- **控制窗口**：开始/停止、设备、识别语言、翻译设置、外观、状态与延迟
- **场景**：浏览器视频、网课/会议、本地播放器（窗口化或全屏无边框）；不保证独占全屏游戏
- **隐私**：系统音频只在本机处理；默认不使用云端

实时识别已完成实测对比，用户选定 **Whisper 路线**（faster-whisper `large-v3-turbo` + Silero VAD，GPU）；sherpa-onnx 仅保留为实验对比与潜在 CPU 备选。
翻译后端（阶段 D）已接本机 **Ollama**：只翻译 final、原文先出/译文异步后到、FIFO 队列/去重/重试/失败降级；默认超时 90s，真实冒烟使用本机 `llama3.2:3b`。UI 尚未接入翻译。

## 现在能做什么

- **正式 sidecar 实时识别（无 UI）**：`audio.listDevices` 枚举 WASAPI loopback 输出设备；`session.start` / `session.stop` 管理单会话；事件 `session.state`、`subtitle.partial`、`subtitle.final`；GPU 优先、CPU 回退；静音不产字且可及时停止；模型常驻复用。
- **实时翻译后端（无 UI）**：`translation.listModels` 查询 Ollama 已装模型；`session.start.translation` 开启翻译；事件 `translation.final` / `translation.error`；Ollama 不可达/模型不存在只报非致命错误，原文与识别不中断。真实 `llama3.2:3b` 中→英/英→中已通过，见 [阶段 D 验收](docs/PHASE_D_VERIFICATION.md)。
- **无 UI 验收客户端**：`experiments/realtime_console.py` 启动正式 worker，可选通过耳机播放 TTS 样音并环回抓取，实时打印字幕；已跑通中文与英文。
- **C++ 探针**：`--realtime-probe --language zh --seconds 58` 经正式 `WorkerClient` 收到会话与字幕事件（只允许耳机端点）；QML 侧使用下面的 typed API。
- **QML↔后端实时桥接（`WorkerClient`）**：QML 现有的 `worker` 对象新增 `devices / languages / translationTargets / translationModels`、对应 `selected*Row`、`translationEnabled`、`sessionState / isRunning / canStart / canStop / partialText / captions`、`sessionError* / translationError*`，以及 `refreshOptions / refreshDevices / refreshTranslationModels / startSession / stopSession / clearCaptions`。字段、状态机与 QML 绑定示例见 [docs/UI_BRIDGE.md](docs/UI_BRIDGE.md)。**QML 控件尚未绑定**（由用户改；本轮未改 QML）。
- **UI 试验版（Loader 动态加载）**：主窗口改为侧边栏（实时字幕/历史记录/设置）+ 顶部栏 + `Loader` 异步页面；三个页面是用户向的静态视觉稿，切换时顶栏标题与侧栏高亮联动；侧栏底部只显示语音识别就绪状态。
- 开发用 `--smoke-test`、`--screenshot <path>`；`run.ps1` 构建/启动链路不变。
- 自动化测试：**pytest 53 项**（阶段 C 29 + 阶段 D 新增 24）、Qt Test **3 项**（`tst_jsonlineparser`、`tst_workerclient_realtime`、可选真实 sidecar `tst_workerclient_live`，默认跳过）；真实环路/翻译/静音/重启/错误/10 分钟 soak 见验收文档。

**还没有**：悬浮字幕窗、正式控制/设置界面（QML 仍由用户改造中，页面还是静态稿）、实时 UI 接线、设置持久化、安装包；本地专用翻译引擎、`translation.retry`、日/韩质量验证也未做。Ollama 翻译后端本身已可用（无 UI）。

此前文件工作流的“拖拽上传、批量队列、字幕编辑、SRT/VTT 导出、历史记录”也不在当前版本中（暂缓）。

## UI 试验版：Loader 动态加载 + 侧边栏 + 顶部栏

参照 `F:\TrashGo\TrashGo` 的整体结构重新搭了 `qml/Main.qml`，但**只借鉴结构与交互思路，不复制素材/字体/代码**：

- **布局**：1280×810（最小 1080×680）；240px 侧边栏 + 80px 顶部栏 + Loader 页面区；中性渐变背景 + 半透明 bar 与卡片（参考 GarbagePage 的 `theme.card` / `borderColor` / 内嵌面板层次）。
- **侧边栏**：品牌区（ST 徽标 + STT Subtitles + “本地实时字幕”）、分隔线、3 个导航项（实时字幕 / 历史记录 / 设置）；按钮为圆角 pill，带 hover/press 颜色过渡与 `Behavior` 动画；图标用通用 `Icon` 封装（`qml/components/Icon.qml`，`Image` + `ColorOverlay`，`name` 对应 `assets/icons/<name>.svg`）。
- **顶部栏**：高度 80，左对齐标题（36px、DemiBold、字距 4），标题跟随当前页（实时字幕/历史记录/设置），底部细分隔线。
- **Loader 动态加载**：`currentTab` → `Loader.source: pageSource(currentTab)`，`asynchronous: true`；切换时页面淡入（140ms）；`pages/LivePage.qml`、`HistoryPage.qml`、`SettingsPage.qml` 为三个独立页面。模仿 TrashGo 的 `Loader` 分页模式，但用数据驱动 navModel + Repeater，便于扩展。
- **用户向页面内容**（不再是工程自检信息）：
  - `LivePage`：仿 GarbagePage 的左右两张半透明大卡 + 底部步骤条。左卡是“实时字幕”引导（波形、说明、三个特点标签、语音识别就绪状态）；右卡是“字幕预览”空态（等待声音、说明、柔和的字幕占位条、隐私提示）。
  - `HistoryPage`：玻璃卡片 + 大号空态（还没有字幕记录）+ 三条柔和的未来列表占位。
  - `SettingsPage`：仿 SettingItem 的横向设置行（42px 图标块 + 标题 + 说明 + “即将开放”标签），六行：声音来源 / 识别语言 / 实时翻译 / 翻译引擎 / 字幕外观 / 悬浮字幕。
  - 页面中**不显示** worker、协议、Loader、页面文件名、引擎型号等开发/架构文案；“页面加载中…”仅作为普通的加载提示。
- **侧栏底部状态**：只保留用户向的“语音识别已就绪 / 正在准备语音识别… / 语音识别暂不可用”，不再显示 worker 版本与协议号。
- **配色由你决定**：颜色/圆角/字号/间距集中在 `qml/theme/Theme.qml`（新增 `card`、`highOpacityCard`、`highlightedCard`、`borderColor`；以及 bar、navHighlighted、navHover、navPressed、navIcon 等 token）。
- **图标资源**：SVG 放在 `assets/icons/`，文件名 = `Icon.name`；CMake 注册为 `qrc:/icons/<name>.svg`，没有映射表。图标使用位置与新增步骤见 [assets/icons/README.md](assets/icons/README.md)。
- **当前是静态视觉稿**：侧栏/顶栏/Loader 切换可操作；实时开始/停止、设备与语言选择、设置控件尚未接入，因此页面里没有放假按钮。实时控制与翻译接入后再补交互。
- **开发用参数**：`--ui-tab 0|1|2` 可打开指定页面（仅截图/调试用）；`--screenshot` 仍可用。

试验截图：`docs/screenshots/ui-sidebar-topbar.png`（实时字幕）、`ui-sidebar-topbar-tab1.png`（历史记录）、`ui-sidebar-topbar-tab2.png`（设置）。

与 TrashGo 相比：本轮已学 **半透明卡片 + 主背景渐变 + 内嵌面板** 的 GarbagePage 材质层次；**暂未照搬** 自定义字体、Logo 图片、点击 ripple 动画、Toast 气泡、主题切换。旧版中性占位截图留作历史：`docs/screenshots/framework-shell.png`。

## 技术栈

| 层 | 当前 | 计划 |
|---|---|---|
| 桌面外壳与界面 | C++20 + Qt 6.10.2（Qt Quick / QML；`QQuickStyle::setStyle("Basic")`）；UI 试验：侧栏/顶栏/Loader 占位页 | 正式页面与悬浮窗（无边框/置顶/点击穿透）；QtMultimedia 已安装，当前未使用 |
| 构建 | CMake 3.30.5 + Ninja 1.12.1 + MSVC 2022 x64 | 安装包（阶段 F） |
| Python sidecar | Python 3.12 + uv；已实现 loopback 采集、Whisper 实时识别、会话管理、Ollama 翻译（`audio/asr_whisper/session/languages/translation`）；阶段 B 实验依赖仍在 `pyproject.toml` | 阶段 E UI 接线；打包前再拆分生产/实验依赖 |
| 通信 | `QProcess` + stdin/stdout 按行 UTF-8 JSON（协议 v1）；`audio.listDevices`、`translation.listModels`、`session.start/stop`、`session.state`、`subtitle.partial/final`、`translation.final/error` 已实现；`WorkerClient` 暴露实时主流程 typed QML API | QML 控件绑定（由用户接线）；悬浮窗联动 |
| 识别 | **已选并接入 Whisper 路线**：`faster-whisper large-v3-turbo` + Silero VAD，CUDA float16 / CPU int8 回退；模型在 `data/models/`（gitignore） | 术语提示/partial 体验优化；日/韩样音质量验证 |
| 翻译 | **后端已实现**：Ollama（本机 `127.0.0.1:11434`，标准库 HTTP，90s 超时）；只翻 final、FIFO 队列、去重、重试、失败降级；`llama3.2:3b` 真实冒烟通过 | UI 接线、`translation.retry`、会话内切模型/目标、本地专用引擎预留、日/韩质量验证 |

阶段 B 对比了 `faster-whisper` 与 `sherpa-onnx`；阶段 C 将 Whisper 路线接入正式 sidecar，并用 `PyAudioWPatch` 完成 WASAPI loopback 采集（回调 + 有界队列，静音时不会卡住 stop）。详见 [实测报告](docs/STT_ENGINE_COMPARISON.md) 与 [阶段 C 验收](docs/PHASE_C_VERIFICATION.md)。
阶段 D 加入 Ollama 翻译后端与文本级真实探针，详见 [阶段 D 验收](docs/PHASE_D_VERIFICATION.md)。

> **测试音频安全（用户要求）**：所有测试的播放与抓音只允许使用 **`扬声器 (2- Realtek(R) Audio)`** 耳机端点；不得向 **EDIFIER M25** 或其他输出设备播放。实验代码用精确端点名硬白名单，违规选择会直接拒绝。

## 目录结构

```text
STT Subtitles/
├─ CMakeLists.txt            C++/QML 主工程与 QML 模块 SttSubtitles
├─ CMakePresets.json         dev / release 配置与构建预设（Ninja + MSVC）
├─ pyproject.toml            Python sidecar 项目与 pytest 配置（uv）
├─ uv.lock                   锁定的 Python 开发依赖
├─ src/
│  ├─ main.cpp               QML 启动、--smoke-test、--screenshot、生命周期接线
│  └─ worker/
│     ├─ JsonLineParser.*    增量按行分帧（支持任意分片、CRLF、UTF-8）
│     └─ WorkerClient.*      QProcess 管理、通用请求/事件 + 实时主流程 typed QML API
├─ qml/
│  ├─ Main.qml               UI 试验：侧边栏 + 顶部栏 + Loader 动态加载
│  ├─ theme/Theme.qml        中性主题 token（等你定配色）
│  ├─ components/            SidebarButton、Icon、WaveMark
│  └─ pages/                 LivePage、HistoryPage、SettingsPage（占位页）
├─ backend/
│  ├─ stt_worker/
│  │  ├─ __init__.py / __main__.py / protocol.py / worker.py   入口、帧与请求分发
│  │  ├─ audio.py            WASAPI loopback 枚举、选择、回调采集、16k 重采样
│  │  ├─ asr_whisper.py      WhisperRuntime + VAD 分段/partial/final 引擎
│  │  ├─ session.py          单会话状态机、线程、停止、错误分类
│  │  ├─ languages.py        语言/翻译目标注册表（13 项，可扩展）
│  │  ├─ translation.py      Ollama 客户端、翻译配置/目标解析、FIFO 队列/缓存/重试
│  │  └─ cuda_runtime.py     开发期 CUDA DLL 搜索路径
│  └─ tests/                 pytest 53 项：协议、音频、语言、会话、翻译、worker 实时映射
├─ assets/icons/             SVG 图标（文件名 = Icon.name = qrc:/icons/<name>.svg）
├─ experiments/              阶段 B 对比 + 阶段 C 验收客户端/检查（详见其 README）
├─ tests/
│  ├─ CMakeLists.txt
│  ├─ tst_jsonlineparser.cpp Qt Test（5 个用例）
│  ├─ tst_workerclient_realtime.cpp  桥接单测（6 个场景，假后端）
│  └─ tst_workerclient_live.cpp      可选真实 sidecar 选项加载（STT_LIVE_BRIDGE_TEST=1）
├─ scripts/
│  ├─ build.ps1              加载 VS 开发环境 → CMake configure → Ninja 构建
│  └─ run.ps1                加 Qt DLL 搜索路径、设 STT_WORKER_PYTHON、启动程序
├─ docs/
│  ├─ REQUIREMENTS.md        需求基线（实时悬浮字幕，多语言可扩展）
│  ├─ ARCHITECTURE.md        当前实现 + 后续落点、边界、风险
│  ├─ IPC_PROTOCOL.md        JSON-lines 协议 v1（含已实现实时接口）
│  ├─ STT_ENGINE_COMPARISON.md  阶段 B 实测报告
│  ├─ PHASE_C_VERIFICATION.md   阶段 C 验收记录与数据
│  ├─ ROADMAP.md             阶段与待你决定的事项
│  └─ screenshots/framework-shell.png
├─ .venv/                    Python sidecar 虚拟环境（不入库，由 uv sync 创建）
└─ build/                    CMake 构建产物（不入库）
```

`experiments/` 与 `data/models/`、`data/samples/`、`data/runs/` 已存在；后三者被 gitignore。阶段 E 将新增 `qml/Overlay.qml` 等，尚未创建。

## 环境要求

当前只在 **Windows 11 x64 + 上述工具链版本** 下验证过。默认路径（可用环境变量覆盖，见下表）：

| 组件 | 默认位置 / 版本 |
|---|---|
| Qt | `F:\Qt\6.10.2\msvc2022_64`（Qt Creator 20.0.1 在 `F:\Qt\Tools\QtCreator`） |
| CMake / Ninja | `F:\Qt\Tools\CMake_64\bin\cmake.exe`（3.30.5）、`F:\Qt\Tools\Ninja\ninja.exe`（1.12.1） |
| MSVC | VS 2022 Community，`...\VC\Auxiliary\Build\vcvars64.bat` |
| Python / uv | Python 3.12.8、uv 在 PATH 中 |
| 其他（计划） | ffmpeg 9 已在 PATH；Ollama 已运行并提供本机模型；NVIDIA RTX 5070 Ti 16GB |

环境变量覆盖：`QT_PREFIX`、`VS_DEV_CMD`、`QT_CMAKE`、`QT_NINJA_DIR`（构建）；`STT_WORKER_PYTHON`（指定 sidecar 的 python.exe）、`STT_WORKER_LOG_LEVEL`（默认 `INFO`，可设 `DEBUG`）；`STT_MODEL_DIR`（Whisper 模型目录，默认 `data/models/whisper-large-v3-turbo`）、`STT_ASR_DEVICE`（`auto`/`cuda`/`cpu`）、`STT_CUDA_LIB_DIR`（CUDA DLL 目录覆盖）。

## 快速开始（PowerShell）

```powershell
cd "E:\STT Subtitles"
uv sync                              # 创建 .venv 并安装项目依赖（faster-whisper、PyAudioWPatch 等）
.\scripts\build.ps1 -Preset dev      # 配置并构建 → build\dev\STTSubtitles.exe
.\scripts\run.ps1                    # 打开中性骨架窗口，自动连接 sidecar
```

关闭窗口即退出；worker 会被优雅关闭。`run.ps1` 会自动把 Qt `bin` 加入 PATH，并设置 `STT_WORKER_PYTHON`。

> 直接运行 `build\dev\STTSubtitles.exe` 时，需要自行让 `PATH` 包含 `F:\Qt\6.10.2\msvc2022_64\bin`。`STT_WORKER_PYTHON` 不设时，程序会从 exe 所在目录向上查找 `.venv\Scripts\python.exe`（已验证可用）。

### 其他开发命令

```powershell
# 冷配置再构建
.\scripts\build.ps1 -Preset dev -Fresh

# Python sidecar 协议测试
uv run pytest backend/tests -q

# Qt Test（ctest 需要能加载 Qt DLL，所以先加 PATH）
$env:PATH = "F:\Qt\6.10.2\msvc2022_64\bin;$env:PATH"
& 'F:\Qt\Tools\CMake_64\bin\ctest.exe' --test-dir build\dev --output-on-failure

# 无窗口真实握手烟测（应输出 SMOKE_OK ... 且退出码 0）
.\scripts\run.ps1 -Smoke

# 重新生成骨架截图
.\scripts\run.ps1 --screenshot "docs\screenshots\framework-shell.png"

# 阶段 C 无 UI 实时验收：耳机播放中文样音 → 正式 worker → 字幕事件（只走耳机端点）
uv run python experiments\realtime_console.py --language zh --play data\samples\zh_mixed.wav --out data\runs\phase_c_console_zh_live.json

# 静音会话（不出声；验证无幻觉/停止/soak）
uv run python experiments\realtime_console.py --language zh --seconds 30

# 无声协议/生命周期检查（busy、重启、shutdown、模型缺失）
uv run python experiments\phase_c_checks.py

# 查看 sidecar 调试日志
$env:STT_WORKER_LOG_LEVEL = "DEBUG"
$env:QT_FORCE_STDERR_LOGGING = "1"
.\scripts\run.ps1
```

也可以用 Qt Creator 20 打开根 `CMakeLists.txt`，选择 Qt 6.10.2 MSVC 2022 64-bit kit；本轮验收只跑了上面的命令行流程，Qt Creator 内的构建/运行未单独验证。若 Qt Creator 的构建目录在项目之外，请设置 `STT_WORKER_PYTHON` 指向 `.venv\Scripts\python.exe`。

## 阶段 B 实测结果（2026-12-19）

| 指标 | Whisper 路线 | sherpa-onnx multi2025 路线 |
|---|---:|---:|
| 中文 CER（模拟 / 真实环路） | **4.6% / 2.3%** | 20.0% / 18.3% |
| 英文 WER（模拟） | **2.7%** | 13.7% |
| final 平均延迟（中文模拟 / 中文真实 / 英文模拟） | **0.92 / 0.95 / 0.88 s** | 1.35 / 1.37 / 1.32 s |
| 首个 partial 延迟（相对首句开始） | **0.51–0.56 s** | 0.62–0.78 s |
| 计算 RTF | 0.21–0.23（GPU） | **0.06–0.07（CPU）** |
| 进程峰值 RSS | 749–772 MB | **460–486 MB** |

- 两条路线都已跑通“耳机播放 → WASAPI loopback 抓音 → 实时字幕事件”；真实环回只测了中文。
- **阶段 B 推荐 Whisper 路线**（准确率、final 延迟与多语言更好）；sherpa 胜在纯 CPU、内存低，但本轮准确率差距较大。**你已选定 Whisper；阶段 C 已按其接入并完成验收。**
- 样本是清晰 SAPI TTS（中文 47.3s / 英文 35.2s），单次运行；不代表噪声、会议、口音或长时间稳定性。
- 完整方法、配置、误差、淘汰候选与风险见 [docs/STT_ENGINE_COMPARISON.md](docs/STT_ENGINE_COMPARISON.md)；复现见 [experiments/README.md](experiments/README.md)。

## 阶段 C 验收摘要（2026-12-19）

- **中文真实环路**（耳机播放 `zh_mixed.wav` → loopback → 正式 worker）：6 finals / 53 partials；事件带 `sessionId/utteranceId/revision`；原文文本与阶段 B 相当。
- **英文真实环路**：5 finals / 39 partials；`Hello everyone…` 至 `Thank you for listening, and see you next time.` 全部成句。
- **C++ 事件探针**（`--realtime-probe --language zh --seconds 58` + `play_fixture.py`）：`REALTIME_PROBE_OK finals=7 partials=45`，退出码 0。
- **静音**：8s 会话无 partial/final；`session.stop` 正常返回 `{stopped:true, wasRunning:true}`，`[state] stopped` 在 5s 内到达。
- **重启/错误**：首次 `session.start→listening` 3.25s，停止后再次 start 到 listening 0.17s（模型常驻）；`session_busy`、`unsupported_language`、`audio_device_unavailable`、`model_unavailable` 均有明确错误；会话中 `shutdown` 干净退出 0。
- **10 分钟 loopback soak**：600s 完整运行，exit 0；期间系统有其他程序播放声（不是验收播放），产出 45 finals / 109 partials，同时覆盖持续事件流；RSS 模型加载后 ~696MB → ~742–744MB 后趋稳（240s 742.4 → 599s 742.7MB）。纯静音另以 8s 与 `phase_c_checks` 验证无字幕。详见 [docs/PHASE_C_VERIFICATION.md](docs/PHASE_C_VERIFICATION.md)。
- **自动化**：pytest **29 passed**、ctest **1/1**、build/smoke 通过。完整记录与原始数据 `.json` 见验收文档。

## 阶段 D 验收摘要（2026-12-20）

- **范围**：翻译后端（Ollama）+ 协议 + 会话集成 + 测试/探针；**未改 C++/QML**（UI 由用户自行改造）。
- **实现**：`translation.py`（`OllamaTranslator` 标准库 HTTP、`TranslationQueue` FIFO、LRU 去重、1 次重试、90s 超时、2s 停止宽限）；`translation.listModels`、`session.start.translation`、`translation.final/error`、`subtitle.final.language`；失败降级只显示原文，不阻塞识别。
- **自动化**：pytest **53 passed**（阶段 C 29 → +24）；`compileall` 通过；Ollama HTTP 行为用本地假 HTTP 服务单测，不依赖真实模型。
- **真实 `llama3.2:3b`**（文本级，假音频/假 ASR → 正式 SessionManager，不播放声音）：中→英、英→中各 3 句全部成功、顺序正确、会话正常停止；热态 service 77–125ms，端到端（含排队）79–280ms；`ollama stop` 后冷启动首句 service 2406ms；更早一次极端冷启动约 58s，默认超时已放宽至 90s。
- **故障路径**：模型不存在 → 3 条原文正常 + 3 条 `translation_model_not_found`；地址不可达 → `translation_unavailable`；未选模型 → 会话级 `translation_model_required`；会话均能正常停止，不进入 `session.error`。
- **正式 worker**：`translation.listModels` 真实子进程返回 18 个本机模型（含 `llama3.2:3b`）；静音会话带翻译配置启动/停止 `CONSOLE_OK`（0 finals / 0 translation，exit 0，RSS 峰值 693.8MB，无播放）。
- **未做**：真实音频环路+翻译（需 UI 接线后按耳机白名单另行验收）、`translation.retry`、会话内切换模型/目标、本地引擎、日/韩质量、翻译 UI。完整记录见 [docs/PHASE_D_VERIFICATION.md](docs/PHASE_D_VERIFICATION.md)。

## 框架回归验证（2026-12-19，阶段 C 后复跑）

| 检查 | 结果 |
|---|---|
| `.\scripts\build.ps1 -Preset dev -Fresh` | 通过，生成 `build\dev\STTSubtitles.exe` |
| `uv run pytest backend/tests -q` | 29 passed |
| `ctest --test-dir build\dev --output-on-failure` | 1/1 passed（`tst_jsonlineparser`） |
| `.\scripts\run.ps1 -Smoke` | 退出码 0，`SMOKE_OK protocol=1 worker=0.1.0 pong \| protocol 1 \| worker 0.1.0` |
| 正常开窗 → `CloseMainWindow()` | 窗口标题 `STT Subtitles`；退出码 0；残留 worker 进程 0；日志含 `worker ready` 与 `shutdown requested; exiting` |
| `.\scripts\run.ps1 --screenshot ...` | `SCREENSHOT_OK sidecar=ready`，生成 1100×720 截图 |
| QML 警告 | 开启 `QT_FORCE_STDERR_LOGGING=1` 后未见 QML 警告 |

以上回归为阶段 C 时点的记录；阶段 D 的测试与真实探针见上一节。QML 界面/悬浮窗/翻译 UI 尚未接入。

## 已知限制

- 正式 QML 界面/悬浮窗/翻译 UI/设置/安装包尚未实现；`WorkerClient` typed 桥接与后端已就绪，但 QML 开始/停止/设备/语言/翻译/字幕控件尚未绑定（QML 由用户改造中）；实时识别与翻译目前通过 sidecar + 无 UI 客户端/C++ 探针/探针脚本验收。
- 识别已选定 Whisper 并接入正式 sidecar；延迟/准确率仍主要基于小规模清晰 TTS 样音，真实噪声/会议素材未测。
- 多语言：你已选日语、韩语为优先扩展语言；需求与设计不限于中英；本轮仅实测中英，日/韩未测。
- 只验证了 dev 构建；`release` preset 已配置但本阶段未验收。
- 默认 Qt / VS / CMake / Ninja 路径是这台机器的布局；换机器请改 `CMakePresets.json` 或设上表环境变量。
- 正式 sidecar 已使用 faster-whisper、PyAudioWPatch、numpy、soxr；sherpa-onnx/jiwer/psutil 等阶段 B 实验依赖仍在同一 `pyproject.toml`。`data/models/` 约 2.1GB（不入库）；CUDA 运行库目前借用系统 Python 的 `torch\lib` DLL（临时方案，正式打包需解决）。CPU 回退未做实时速度验收。
- 测试音频安全：所有实验只允许使用 `扬声器 (2- Realtek(R) Audio)` 耳机端点，禁止向 EDIFIER M25 等其它设备播放；实验代码有精确白名单。
- `--screenshot` 固定等待 1.6 秒后抓取窗口，仅用于开发存档；`--smoke-test` 不加载 QML。
- `--realtime-probe` 是开发探针（只允许耳机端点、需外部播放），不是产品功能；PowerShell 下建议重定向 stdout 到文件读取完整输出（GUI 子系统控制台捕获不稳定）。
- 翻译后端限制：只翻 final；`auto` 目标只支持中↔英（日/韩等需显式目标）；目标/模型会话内固定；单队列串行，慢 Ollama 会积压（`latencyMs` 含排队、`serviceMs` 为实际耗时）；冷启动可能数秒到数十秒；不自动下载/启动 Ollama；错误消息为英文诊断文本；未做 `translation.retry`、本地引擎、日/韩真实质量与真实音频+翻译环路验收。
- 设备热插拔/自动跟随、术语提示词、partial 抖动优化、悬浮窗均在后续阶段。
- 独占全屏游戏、DRM/受保护内容不保证支持；首版不做全局热键、系统托盘、历史回看。

## 文档

- [REQUIREMENTS.md](docs/REQUIREMENTS.md)：修订后的需求基线与验收口径
- [ARCHITECTURE.md](docs/ARCHITECTURE.md)：当前框架、目标架构、边界与风险
- [IPC_PROTOCOL.md](docs/IPC_PROTOCOL.md)：JSON-lines 协议 v1（实时会话 + 翻译接口均已实现）
- [STT_ENGINE_COMPARISON.md](docs/STT_ENGINE_COMPARISON.md)：阶段 B 实测报告（含推荐与待决定项）
- [PHASE_C_VERIFICATION.md](docs/PHASE_C_VERIFICATION.md)：阶段 C 验收记录、命令、数据与已知问题
- [PHASE_D_VERIFICATION.md](docs/PHASE_D_VERIFICATION.md)：阶段 D 翻译后端验收记录、真实探针数据、故障路径与限制
- [UI_BRIDGE.md](docs/UI_BRIDGE.md)：`WorkerClient` 实时主流程 QML API（属性/方法/状态机/绑定示例）
- [ROADMAP.md](docs/ROADMAP.md)：阶段 B–F、语言路线与待决定事项
- [experiments/README.md](experiments/README.md)：阶段 B 实验代码、复现步骤与安全规则

UI 参考同机 `F:\TrashGo\TrashGo` 的结构思路（侧边栏 + 顶栏 + Loader 分页 + 统一 Theme token + 可复用控件/Toast），仅借鉴结构，不复制其代码或素材。**最终 UI 与配色由项目所有者决定**；当前 `qml/theme/Theme.qml` 只是中性灰阶占位。
