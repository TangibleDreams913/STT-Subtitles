# STT Subtitles

Windows 本地**实时系统音频悬浮字幕**工具（开发中）。

> **方向已于 2026-12-19 修订**：本项目的目标是——实时抓取电脑正在播放的声音，在本机做语音识别，并在置顶悬浮窗中显示字幕；首版包含实时中英双语字幕，语言架构支持扩展到中英之外。此前“把文件批量转成可编辑/可导出字幕”的路线**暂缓**，相关框架代码保留。
>
> **当前状态：阶段 0「框架」、阶段 A「需求基线」、阶段 B「抓音与双引擎实测对比」已完成；等待你选定引擎后再进入阶段 C。正式产品里的实时抓音、识别、翻译、悬浮窗仍未实现。**
> 需求基线见 [docs/REQUIREMENTS.md](docs/REQUIREMENTS.md)，路线图见 [docs/ROADMAP.md](docs/ROADMAP.md)，实测报告见 [docs/STT_ENGINE_COMPARISON.md](docs/STT_ENGINE_COMPARISON.md)。

![阶段 0 的中性 QML 窗口](docs/screenshots/framework-shell.png)

*上图仍是阶段 0 的框架占位窗口，不是最终界面；正式 UI 与配色由项目所有者决定。*

## 目标（修订后）

- **声音**：用 WASAPI loopback 抓取系统播放声音；默认输出设备 + 设置里可选择其他输出设备；不抓麦克风
- **识别**：本地实时识别；识别语言可设为“自动”或手动指定，**语言不限于中英**（首版先验收中↔英；你已选日语、韩语为优先扩展语言，其他待定）
- **翻译**：首版就做实时中英双语字幕；翻译目标可切换（英文 / 中文 / 关闭，后续扩展更多语言）；原文先出、译文随后
- **翻译引擎**：先接本地 Ollama 大模型；本地专用引擎保留接口与置灰入口
- **悬浮窗**：置顶、无边框、半透明、可拖动；锁定后点击穿透；字号、位置、透明度、背景、显示行数可调
- **控制窗口**：开始/停止、设备、识别语言、翻译设置、外观、状态与延迟
- **场景**：浏览器视频、网课/会议、本地播放器（窗口化或全屏无边框）；不保证独占全屏游戏
- **隐私**：系统音频只在本机处理；默认不使用云端

实时识别路线（faster-whisper 准实时 vs sherpa-onnx 原生流式）先做小规模实测对比，再按数据选型；准确率/延迟取舍也看实测。

## 现在能做什么

可运行的产品代码仍只有阶段 0 的框架（阶段 B 的成果是 `experiments/` 下的实验脚本与报告，不是正式功能）：

- 启动原生 Qt 6/QML 窗口（1100×720，最小 900×600），显示中性占位内容与 sidecar 连接状态
- 自动拉起项目 `.venv` 里的 Python sidecar，完成 `ready` 握手与 `ping`/`pong` 往返
- 界面显示 sidecar 状态、worker 版本、协议版本与最近一次 pong；失败时显示错误文本
- 关窗时干净关闭 sidecar（应答 `shutdown` 后退出，有超时与强杀兜底）
- 开发用 `--smoke-test`（无窗口真实握手）与 `--screenshot <path>`（骨架截图）
- 自动化测试：pytest 8 项、Qt Test 1 项

**还没有**：WASAPI loopback 抓音、VAD、实时识别、Ollama 翻译、悬浮字幕窗、控制/设置界面、设置持久化、安装包。

此前文件工作流的“拖拽上传、批量队列、字幕编辑、SRT/VTT 导出、历史记录”也不在当前版本中（暂缓）。

## 技术栈

| 层 | 当前 | 计划 |
|---|---|---|
| 桌面外壳与界面 | C++20 + Qt 6.10.2（Qt Quick / QML；Qt Quick Controls 2） | 悬浮窗（无边框/置顶/点击穿透）+ 控制/设置窗口；QtMultimedia 已安装，当前未使用 |
| 构建 | CMake 3.30.5 + Ninja 1.12.1 + MSVC 2022 x64 | 安装包（阶段 F） |
| Python sidecar | Python 3.12 + uv；目前仅标准库，开发依赖 pytest/hatchling | WASAPI loopback 抓音、实时识别、翻译、会话管理 |
| 通信 | `QProcess` + stdin/stdout 按行 UTF-8 JSON（协议 v1） | 实时会话/字幕/翻译事件（阶段 C 冻结） |
| 识别 | 阶段 B 已安装实验依赖并下载模型到 `data/models/`（gitignore） | 阶段 B 实测完成：推荐 faster-whisper `large-v3-turbo` + VAD；sherpa-onnx 流式作为 CPU 备选；待你最终选型 |
| 翻译 | 未实现 | 先接本机 Ollama；本地专用引擎预留 |

阶段 B 已实际验证：`PyAudioWPatch` 可对耳机端点完成 WASAPI loopback 采集与同端点播放；`faster-whisper`（`large-v3-turbo`，CUDA float16）与 `sherpa-onnx`（流式 Zipformer，CPU）两条路线都跑通了中文真实环路（耳机播放 → 抓音 → 识别）。详见 [实测报告](docs/STT_ENGINE_COMPARISON.md)。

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
│     └─ WorkerClient.*      QProcess 管理、请求 id/超时、事件、状态属性
├─ qml/
│  ├─ Main.qml               中性骨架窗口（占位；阶段 E 改为控制/设置窗口）
│  └─ theme/Theme.qml        中性主题 token 占位（等你定配色）
├─ backend/
│  ├─ stt_worker/
│  │  ├─ __init__.py         版本号
│  │  ├─ __main__.py         python -m stt_worker 入口
│  │  ├─ protocol.py         帧编码、请求校验、错误码
│  │  └─ worker.py           方法分发与主循环（ping / capabilities / shutdown）
│  └─ tests/test_protocol.py 真实子进程协议集成测试（8 项）
├─ experiments/              阶段 B：抓音探针、TTS 样音生成、双引擎脚本、评测（详见其 README）
├─ tests/
│  ├─ CMakeLists.txt
│  └─ tst_jsonlineparser.cpp Qt Test（5 个用例）
├─ scripts/
│  ├─ build.ps1              加载 VS 开发环境 → CMake configure → Ninja 构建
│  └─ run.ps1                加 Qt DLL 搜索路径、设 STT_WORKER_PYTHON、启动程序
├─ docs/
│  ├─ REQUIREMENTS.md        需求基线（实时悬浮字幕，多语言可扩展）
│  ├─ ARCHITECTURE.md        当前框架 + 目标架构、边界、后续落点
│  ├─ IPC_PROTOCOL.md        JSON-lines 协议 v1 + 实时消息方向草案
│  ├─ STT_ENGINE_COMPARISON.md  阶段 B 实测报告（推荐 Whisper 路线，待你选型）
│  ├─ ROADMAP.md             阶段与待你决定的事项
│  └─ screenshots/framework-shell.png
├─ .venv/                    Python sidecar 虚拟环境（不入库，由 uv sync 创建）
└─ build/                    CMake 构建产物（不入库）
```

`experiments/` 与 `data/models/`、`data/samples/`、`data/runs/` 已存在；后三者被 gitignore。阶段 C 将新增 sidecar 的音频/识别/会话模块；阶段 E 将新增 `qml/Overlay.qml` 等；尚未创建。

## 环境要求

当前只在 **Windows 11 x64 + 上述工具链版本** 下验证过。默认路径（可用环境变量覆盖，见下表）：

| 组件 | 默认位置 / 版本 |
|---|---|
| Qt | `F:\Qt\6.10.2\msvc2022_64`（Qt Creator 20.0.1 在 `F:\Qt\Tools\QtCreator`） |
| CMake / Ninja | `F:\Qt\Tools\CMake_64\bin\cmake.exe`（3.30.5）、`F:\Qt\Tools\Ninja\ninja.exe`（1.12.1） |
| MSVC | VS 2022 Community，`...\VC\Auxiliary\Build\vcvars64.bat` |
| Python / uv | Python 3.12.8、uv 在 PATH 中 |
| 其他（计划） | ffmpeg 9 已在 PATH；Ollama 已运行并提供本机模型；NVIDIA RTX 5070 Ti 16GB |

环境变量覆盖：`QT_PREFIX`、`VS_DEV_CMD`、`QT_CMAKE`、`QT_NINJA_DIR`（构建）；`STT_WORKER_PYTHON`（指定 sidecar 的 python.exe）、`STT_WORKER_LOG_LEVEL`（默认 `INFO`，可设 `DEBUG`）。

## 快速开始（PowerShell）

```powershell
cd "E:\STT Subtitles"
uv sync                              # 创建 .venv，仅安装 pytest/hatchling 等小依赖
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
- **阶段 B 推荐 Whisper 路线**（准确率、final 延迟与多语言更好）；sherpa 胜在纯 CPU、内存低，但本轮准确率差距较大。**你尚未选型**，阶段 C 暂未开始。
- 样本是清晰 SAPI TTS（中文 47.3s / 英文 35.2s），单次运行；不代表噪声、会议、口音或长时间稳定性。
- 完整方法、配置、误差、淘汰候选与风险见 [docs/STT_ENGINE_COMPARISON.md](docs/STT_ENGINE_COMPARISON.md)；复现见 [experiments/README.md](experiments/README.md)。

## 框架回归验证（2026-12-19，阶段 B 依赖更新后复跑）

| 检查 | 结果 |
|---|---|
| `.\scripts\build.ps1 -Preset dev -Fresh` | 通过，生成 `build\dev\STTSubtitles.exe` |
| `uv run pytest backend/tests -q` | 8 passed |
| `ctest --test-dir build\dev --output-on-failure` | 1/1 passed（`tst_jsonlineparser`） |
| `.\scripts\run.ps1 -Smoke` | 退出码 0，`SMOKE_OK protocol=1 worker=0.1.0 pong \| protocol 1 \| worker 0.1.0` |
| 正常开窗 → `CloseMainWindow()` | 窗口标题 `STT Subtitles`；退出码 0；残留 worker 进程 0；日志含 `worker ready` 与 `shutdown requested; exiting` |
| `.\scripts\run.ps1 --screenshot ...` | `SCREENSHOT_OK sidecar=ready`，生成 1100×720 截图 |
| QML 警告 | 开启 `QT_FORCE_STDERR_LOGGING=1` 后未见 QML 警告 |

以上回归针对的是**框架**；阶段 B 的实时实验见上。正式产品的实时抓音/识别/悬浮窗尚未接入。

## 已知限制

- 正式产品里的实时能力仍未实现：没有接入抓音、识别、翻译、悬浮窗、控制/设置界面；`experiments/` 只是证据代码。
- 识别引擎已由阶段 B 推荐 Whisper，但**等待你最终选型**；延迟/准确率仍只基于小规模 TTS 样音。
- 多语言：你已选日语、韩语为优先扩展语言；需求与设计不限于中英；本轮仅实测中英，日/韩未测。
- 只验证了 dev 构建；`release` preset 已配置但本阶段未验收。
- 默认 Qt / VS / CMake / Ninja 路径是这台机器的布局；换机器请改 `CMakePresets.json` 或设上表环境变量。
- 正式 sidecar 代码仍只用标准库；`.venv` 已为阶段 B 安装 faster-whisper、sherpa-onnx、PyAudioWPatch 等，并在 `data/models/` 下载约 2.1GB 模型（均不入库）。CUDA 运行库目前借用系统 Python 的 `torch\lib` DLL（临时方案，正式打包需解决）。
- 测试音频安全：所有实验只允许使用 `扬声器 (2- Realtek(R) Audio)` 耳机端点，禁止向 EDIFIER M25 等其它设备播放；实验代码有精确白名单。
- `--screenshot` 固定等待 1.6 秒后抓取窗口，仅用于开发存档；`--smoke-test` 不加载 QML。
- 独占全屏游戏、DRM/受保护内容不保证支持；首版不做全局热键、系统托盘、历史回看。

## 文档

- [REQUIREMENTS.md](docs/REQUIREMENTS.md)：修订后的需求基线与验收口径
- [ARCHITECTURE.md](docs/ARCHITECTURE.md)：当前框架、目标架构、边界与风险
- [IPC_PROTOCOL.md](docs/IPC_PROTOCOL.md)：JSON-lines 协议 v1 + 实时消息方向草案
- [STT_ENGINE_COMPARISON.md](docs/STT_ENGINE_COMPARISON.md)：阶段 B 实测报告（含推荐与待决定项）
- [ROADMAP.md](docs/ROADMAP.md)：阶段 B–F、语言路线与待决定事项
- [experiments/README.md](experiments/README.md)：阶段 B 实验代码、复现步骤与安全规则

UI 参考同机 `F:\TrashGo\TrashGo` 的结构思路（侧边栏 + 顶栏 + Loader 分页 + 统一 Theme token + 可复用控件/Toast），仅借鉴结构，不复制其代码或素材。**最终 UI 与配色由项目所有者决定**；当前 `qml/theme/Theme.qml` 只是中性灰阶占位。
