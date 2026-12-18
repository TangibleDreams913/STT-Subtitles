# 架构说明（阶段 1：框架）

> 状态：框架阶段。本文同时描述“现在已经存在的”与“后续计划中的”内容，计划部分均明确标注。

## 1. 目标与边界

STT Subtitles 的最终目标是：在本机把视频/音频转成可编辑、可翻译、可导出的字幕（中英互译），以原生 Qt 6/QML 桌面应用交付，并带安装向导。

当前阶段只验证三件事：

1. Qt 6 + QML 桌面工程可以稳定构建、运行、关窗退出；
2. Python sidecar 可以被 C++ 可靠地拉起、握手、通信、关闭；
3. 工程边界与扩展点清晰，后续 ASR、翻译、任务队列、UI、安装包可以逐块接入。

当前**不包含**：媒体处理、模型加载、网络请求、数据库、正式 UI、安装包。

## 2. 关键决策

| 决策 | 选择 | 理由 / 备注 |
|---|---|---|
| 桌面技术 | C++ Qt 6 + QML（非 WebView、非 Electron） | 用户要求 QML 原生 Qt 页面；本机已有 Qt 6.10.2 MSVC 套件与 QtMultimedia |
| 重计算放在哪 | Python sidecar，项目专属 `.venv` | faster-whisper 生态在 Python；用户选了新建 `.venv`；避免为 C++ 另装 CUDA Toolkit |
| 进程间通信 | `QProcess` + stdin/stdout 按行 JSON | 无本地端口、无 HTTP 栈；行协议易测试、易调试；stdout 仅协议帧，日志走 stderr |
| 请求模型 | 客户端生成字符串 id；同步分发，按 id 关联应答 | 当前方法都很快（ping/capabilities）；后续长任务在 worker 内引入异步任务与事件，协议已留 event 通道 |
| 识别引擎（计划） | faster-whisper，默认 `large-v3-turbo` | 用户选定预下载；CUDA 运行库走 pip，GPU 不可用时回退 CPU 并明示实际设备 |
| 翻译（计划） | 先实现 Ollama 本地大模型翻译；本地引擎翻译预留接口与界面置灰入口 | 用户要求；Ollama 已在运行且已有多个可用模型；默认模型首次启动时由用户选择 |
| UI（计划） | 参考 TrashGo 的结构思路，但最终配色/布局由用户决定 | 当前只有中性占位 Theme token；不提前固化视觉风格 |

未采用的方案：Electron（过重）、pywebview/WebView（用户要原生 QML）、Python 本地 HTTP 服务（多一层端口/协议）、全 C++ whisper.cpp（本机无 `nvcc`，且用户选了 `.venv`）。

## 3. 组件与职责

```text
┌────────────────────────────────────────────────────────────┐
│ STTSubtitles.exe（C++20, Qt 6.10.2）                        │
│                                                            │
│  QML 层（qml/）                                             │
│   Main.qml ── binds ──► WorkerClient 的 Q_PROPERTY          │
│   Theme.qml（中性 token 占位）                               │
│                                                            │
│  C++ 层（src/）                                             │
│   main.cpp：启动 QML、参数（--smoke-test/--screenshot）、    │
│              ready 后 ping、aboutToQuit → shutdown          │
│   WorkerClient（QObject）：QProcess 生命周期、请求 id、超时、│
│                             事件、错误、状态属性、stderr 日志 │
│   JsonLineParser：字节流 → 完整行                            │
└──────────────────────────┬─────────────────────────────────┘
                           │ stdin/stdout：UTF-8 JSON，一行一帧
                           │ stderr：自由格式日志
┌──────────────────────────▼─────────────────────────────────┐
│ python.exe -u -m stt_worker（项目 .venv, Python 3.12）       │
│  __main__.py：stdio 配置、日志、异常兜底                     │
│  worker.py：Worker 分发器（ping / capabilities / shutdown）  │
│  protocol.py：帧格式、校验、错误码                           │
│  计划：ASR / 翻译引擎 / 任务管理（尚未实现）                  │
└────────────────────────────────────────────────────────────┘
```

### C++ / QML 侧

- **`src/main.cpp`**
  - 创建 `QGuiApplication`、设置应用名与版本。
  - `--smoke-test`：无窗口握手烟测（ready → ping → pong → shutdown）。
  - 正常模式：加载 QML 模块 `SttSubtitles` 的 `Main`，把 `WorkerClient` 作为上下文属性 `worker` 暴露给 QML；ready 后自动 `ping()`；`aboutToQuit` 时调用 `shutdown()`。
  - `--screenshot <path>`：开发辅助，等待 1.6 秒后 `QQuickWindow::grabWindow()` 保存 PNG 并关窗。
- **`src/worker/WorkerClient.*`**
  - 启动参数：`<venv>\Scripts\python.exe -u -m stt_worker`。
  - 解释器解析顺序：`STT_WORKER_PYTHON`（设置了就必须存在）→ 从 exe 所在目录向上最多 6 层找 `.venv/Scripts/python.exe`，再找 `python/python.exe`（为未来打包布局预留）。
  - 自动为源码运行补 `PYTHONPATH=<项目>/backend`；设置 `PYTHONUTF8=1`、`PYTHONIOENCODING=utf-8`、`PYTHONUNBUFFERED=1`、默认 `STT_WORKER_LOG_LEVEL=INFO`。
  - 状态：`stopped` → `starting` → `ready`；失败为 `failed`。`sidecarState` 等属性通过 `NOTIFY` 驱动 QML 绑定。
  - 通用 `request(method, params, timeoutMs)`：默认超时 10 秒；`ping()` 为 8 秒；`timeoutMs=0` 表示不限时（为后续长任务预留）。
  - 请求超时/写入失败/进程意外退出 → `requestFailed(id, code, message)`；侧车 stderr 按行 → `logLine`；传输/协议问题 → `errorOccurred`。
  - `shutdown()`：写入 `shutdown` 请求 → 关闭写通道 → 等 2 秒 → `terminate()` 等 1 秒 → `kill()` 等 0.5 秒；设计为可重复调用。
- **`src/worker/JsonLineParser.*`**
  - 不假设数据块对齐：任意切片都能正确拼行；处理 LF/CRLF、跳过空行与纯空白行；保留 UTF-8 字节。
- **`qml/Main.qml`、`qml/theme/Theme.qml`**
  - 只是中性骨架。`Theme.qml` 是普通 `QtObject` 实例（不是全局单例），`Main.qml` 以 `property Theme theme: Theme {}` 持有；后续页面可沿用 TrashGo 的“传入 theme”模式。

### Python sidecar

- 只写标准库；入口 `python -m stt_worker`。
- **stdout 的每一行都必须是协议帧**；任何诊断都去 stderr。
- 当前方法：`ping`、`capabilities`、`shutdown`。`capabilities` 把 ASR 与翻译标为 `planned`，并列出翻译引擎占位 `ollama` / `local`。
- 主循环同步、顺序处理请求；空行忽略；任何单请求异常都被转成错误响应，不会杀死进程。
- README 的“技术栈”中计划依赖（faster-whisper、CUDA 运行库、httpx 等）**尚未安装**。

## 4. 进程与生命周期

```text
主程序启动
  → 解析参数（--smoke-test ? 直接走无窗口握手并退出）
  → 加载 QML（失败 → 退出码非 0）
  → worker.start()  (状态 starting)
  → Python 输出 {"event":"ready",...}
  → 状态 ready；交互模式自动 ping()
  → {"id":..,"ok":true,"result":{"pong":true,...}}
  → lastPong 更新；QML 显示
  → 用户关窗 → aboutToQuit → WorkerClient::shutdown()
      → 发送 shutdown；等待 worker 退出；超时则 terminate/kill
  → app.exec() 返回；进程退出
```

细节：

- `WorkerClient` 在交互模式与 `--smoke-test` 都由 `main` 创建；QML 不直接创建 worker。
- Windows 上 `.venv\Scripts\python.exe` 可能再拉起一个真实 Python 子进程；实测关窗后进程列表中 `stt_worker` 相关 python 进程为 0。后续做强杀/取消时应注意进程树。
- 关窗关闭是同步的，最多阻塞约 3.5 秒；当前可接受，后续若任务运行中关闭，应演进为可控取消。
- 交互模式与烟测都会把 worker 的 stderr 日志转发到应用 stderr（前缀 `[worker]` / `[bridge]`）。

## 5. 目录与依赖方向

- `src/`（C++）只依赖 Qt 与自己的头文件；不内嵌 Python 头文件。
- `qml/` 通过上下文属性 `worker` 读取 C++ 的 `Q_PROPERTY`，不直接接触进程或文件系统。
- `backend/` 不依赖 Qt，可被 pytest 单独测试。
- `tests/` 是 C++ 测试；`backend/tests/` 是 Python 测试。两边都通过真实进程/协议验证边界。
- 依赖方向：`qml → C++ bridge → Python worker`；反向只有异步信号（状态、事件、日志）。

## 6. 后续落点（计划，尚未实现）

### 6.1 ASR 内核

- 依赖：`faster-whisper`、CUDA 运行库（pip 的 cuBLAS/cuDNN）、`httpx`（或标准库 HTTP）等，仍放 sidecar。
- `large-v3-turbo` 预下载并设为默认（用户已选）；模型缓存位置待定（倾向 `%LOCALAPPDATA%\STT Subtitles\models` 或项目 `data/models`，实现前再确认）。
- ffmpeg 负责探测与提取 16 kHz 单声道音频；Python worker 负责模型、进度、取消。
- 协议上新增 ASR 请求、进度事件（带 `requestId`）与取消方法；具体规范在下一阶段冻结前写入 `IPC_PROTOCOL.md`。
- GPU 自动探测，失败回退 CPU，并在 UI 明示实际设备。

### 6.2 任务队列 / 持久化 / 翻译

- 任务所有权、SQLite 或 JSON 持久化、重启恢复等需在下一阶段设计并确认；当前没有数据目录与持久化。
- 翻译：先实现 Ollama；本地引擎（Argos / NLLB / opus-mt 等）由用户后续选择；界面保留置灰入口。
- 导出：SRT / VTT / TXT，原文、译文、双语形态；时间轴保持不变。

### 6.3 UI

- 用户将决定 UI 与配色。参考 TrashGo 的思路：`ApplicationWindow` + 侧边栏 + 顶栏 + `Loader` 分页 + `Theme.qml` token + 可复用控件 + Toast；而不是照搬其配色或素材。
- 当前 `Theme.qml` 的 token 名称可随设计演进；届时再建立正式页面（队列、字幕编辑、预览、翻译控制、导出、设置、历史）。

### 6.4 打包与安装

- 用户选择了“需要安装包（安装向导）”。本机尚未发现 Inno Setup / NSIS / WiX；到打包阶段再向用户申请安装 Inno Setup（或用户指定其他工具）。
- 需要处理：Qt 依赖部署（windeployqt / Qt 6 CMake deployment API）、Python 运行时与 sidecar 依赖的打包、模型与数据的放置、卸载清理；具体方案到该阶段再定。

## 7. 已知风险 / 待确认

1. **UI 与配色未定**——当前仅占位，不应被当作设计基线。
2. **本地翻译引擎选型未定**——只预留了引擎 id `local` 与置灰入口。
3. **Python + Qt 打包体积与复杂度**——CUDA 运行库、模型、嵌入 Python 都会增大安装包；到打包阶段评估是否把模型作为可选下载。
4. **CUDA 兼容性**——RTX 5070 Ti + CTranslate2 的 cuBLAS/cuDNN 组合需在 ASR 阶段实测；必须有 CPU 回退。
5. **默认路径硬编码在预设与脚本中**——换机器需改 `CMakePresets.json` 或环境变量。
6. **跨平台**——未设计、未验证；当前只面向本机 Windows。
