# STT Subtitles

本地桌面语音转字幕工具（Windows）。目标是把视频/音频在**本机**转成可编辑、可翻译、可导出的字幕，支持中英互译字幕。

> **当前状态：阶段 1「框架」完成，还不是可用的转字幕产品。**
> 现在只有：可构建的 Qt 6/QML 桌面壳、与 Python sidecar 的真实握手桥、协议测试与烟测、中性主题占位。
> 识别、翻译、任务队列、字幕编辑、导出和安装包都**尚未实现**。下一阶段先做 ASR 内核，见 [docs/ROADMAP.md](docs/ROADMAP.md)。

![框架阶段的中性 QML 窗口](docs/screenshots/framework-shell.png)

## 现在能做什么

- 启动原生 Qt 6/QML 窗口（1100×720，最小 900×600）
- 自动拉起项目 `.venv` 里的 Python sidecar，完成 `ready` 握手与 `ping`/`pong` 往返
- 界面显示 sidecar 状态、worker 版本、协议版本与最近一次 pong；失败时显示错误文本
- 关窗时干净关闭 sidecar（应答 `shutdown` 后退出，有超时与强杀兜底）
- 开发用 `--smoke-test`（无窗口真实握手）与 `--screenshot <path>`（骨架截图）
- 自动化测试：pytest 8 项、Qt Test 1 项

**还没有**：拖拽上传、ffmpeg 音轨提取、faster-whisper 识别、Ollama/本地引擎翻译、字幕编辑、SRT/VTT/TXT 导出、历史记录、正式 UI 与配色、安装包。

## 技术栈

| 层 | 选型 |
|---|---|
| 桌面外壳与界面 | C++20 + Qt 6.10.2（Qt Quick / QML；Qt Quick Controls 2；QtMultimedia 已安装，等预览阶段再接入） |
| 构建 | CMake 3.30.5 + Ninja 1.12.1 + MSVC 2022 x64（VS Community 2022） |
| Python sidecar | Python 3.12 + uv；本阶段只有标准库，开发依赖 pytest / hatchling |
| 通信 | `QProcess` + stdin/stdout 按行 UTF-8 JSON（协议 v1） |
| 计划中的内核 | faster-whisper（`large-v3-turbo`）、ffmpeg、Ollama（本地大模型翻译）；本地引擎翻译先预留接口 |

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
│  ├─ Main.qml               中性骨架窗口（占位，不是最终 UI）
│  └─ theme/Theme.qml        中性主题 token 占位（等你定配色）
├─ backend/
│  ├─ stt_worker/
│  │  ├─ __init__.py         版本号
│  │  ├─ __main__.py         python -m stt_worker 入口
│  │  ├─ protocol.py         帧编码、请求校验、错误码
│  │  └─ worker.py           方法分发与主循环（ping / capabilities / shutdown）
│  └─ tests/test_protocol.py 真实子进程协议集成测试（8 项）
├─ tests/
│  ├─ CMakeLists.txt
│  └─ tst_jsonlineparser.cpp Qt Test（5 个用例）
├─ scripts/
│  ├─ build.ps1              加载 VS 开发环境 → CMake configure → Ninja 构建
│  └─ run.ps1                加 Qt DLL 搜索路径、设 STT_WORKER_PYTHON、启动程序
├─ docs/
│  ├─ ARCHITECTURE.md        边界、职责、进程模型、后续落点
│  ├─ IPC_PROTOCOL.md        JSON-lines 协议 v1 规范
│  ├─ ROADMAP.md             后续阶段与待你决定的事项
│  └─ screenshots/framework-shell.png
├─ .venv/                    Python sidecar 虚拟环境（不入库，由 uv sync 创建）
└─ build/                    CMake 构建产物（不入库）
```

## 环境要求

当前只在 **Windows 11 x64 + 上述工具链版本** 下验证过。默认路径（可用环境变量覆盖，见下表）：

| 组件 | 默认位置 / 版本 |
|---|---|
| Qt | `F:\Qt\6.10.2\msvc2022_64`（Qt Creator 20.0.1 在 `F:\Qt\Tools\QtCreator`） |
| CMake / Ninja | `F:\Qt\Tools\CMake_64\bin\cmake.exe`（3.30.5）、`F:\Qt\Tools\Ninja\ninja.exe`（1.12.1） |
| MSVC | VS 2022 Community，`...\VC\Auxiliary\Build\vcvars64.bat` |
| Python / uv | Python 3.12.8、uv 在 PATH 中 |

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

## 最近一次验证（2026-12-19，阶段 1 收尾）

| 检查 | 结果 |
|---|---|
| `.\scripts\build.ps1 -Preset dev -Fresh` | 通过，生成 `build\dev\STTSubtitles.exe` |
| `uv run pytest backend/tests -q` | 8 passed |
| `ctest --test-dir build\dev --output-on-failure` | 1/1 passed（`tst_jsonlineparser`） |
| `.\scripts\run.ps1 -Smoke` | 退出码 0，`SMOKE_OK protocol=1 worker=0.1.0 pong \| protocol 1 \| worker 0.1.0` |
| 正常开窗 → `CloseMainWindow()` | 窗口标题 `STT Subtitles`；退出码 0；残留 worker 进程 0；日志含 `worker ready` 与 `shutdown requested; exiting` |
| `.\scripts\run.ps1 --screenshot ...` | `SCREENSHOT_OK sidecar=ready`，生成 1100×720 截图 |
| QML 警告 | 开启 `QT_FORCE_STDERR_LOGGING=1` 后未见 QML 警告 |

## 已知限制

- 只是框架：**没有**任何语音识别、翻译、字幕编辑、媒体预览、导出或安装包功能。
- 只验证了 dev 构建；`release` preset 已配置但本阶段未验收。
- 默认 Qt / VS / CMake / Ninja 路径是这台机器的布局；换机器请改 `CMakePresets.json` 或设上表环境变量。
- sidecar 目前只用标准库，尚未安装 faster-whisper、CUDA 运行库、httpx 等；也未下载任何模型。
- `--screenshot` 固定等待 1.6 秒后抓取窗口，仅用于开发存档，不是产品功能。
- `--smoke-test` 使用真实的 QGuiApplication 与 sidecar，但不加载 QML；交互窗口另由上面的开窗/关窗验证覆盖。
- 本阶段没有数据持久化目录与用户数据；后续计划放在 `%LOCALAPPDATA%\STT Subtitles\`（待确认）。

## 文档

- [ARCHITECTURE.md](docs/ARCHITECTURE.md)：组件边界、进程模型、目录职责、后续落点
- [IPC_PROTOCOL.md](docs/IPC_PROTOCOL.md)：JSON-lines 协议 v1
- [ROADMAP.md](docs/ROADMAP.md)：后续阶段、交付顺序与仍需你决定的开放问题

UI 参考了同机 `F:\TrashGo\TrashGo` 的设计思路（侧边栏 + 顶栏 + Loader 分页 + 统一 Theme token + 可复用控件/Toast），仅借鉴结构，没有复制其代码或素材。**最终 UI 与配色由项目所有者决定**；当前 `qml/theme/Theme.qml` 只是中性灰阶占位。
