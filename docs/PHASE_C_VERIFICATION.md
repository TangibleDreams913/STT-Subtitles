# 阶段 C 验收记录 — 实时核心管线

> 日期：2026-12-19 · 状态：**阶段 C 完成**（翻译/UI/安装包留待 D/E/F）
> 识别引擎：Whisper 路线（用户选定）· 需求见 [REQUIREMENTS.md](REQUIREMENTS.md) · 协议见 [IPC_PROTOCOL.md](IPC_PROTOCOL.md)
> 原始数据在 `data/runs/`（gitignore）；验收命令见 [experiments/README.md](../experiments/README.md)

## 1. 结论

阶段 C 把阶段 B 验证过的“系统播放声 → loopback → 16k → VAD/Whisper → partial/final”接入了**正式 sidecar**，并冻结/实现了协议与单会话管理。全部验收项通过：

- 中文、英文真实环路（耳机播放 → WASAPI loopback → 正式 worker）均产出 final 字幕；
- C++ 探针通过正式 `WorkerClient` 收到会话/字幕事件并干净退出；
- 静音不产生字幕，且不阻塞停止；单会话/重启/错误路径正确；
- 现有 pytest 29 项、ctest 1/1、build/smoke 通过；
- 10 分钟静音 loopback soak 完成（数据见 §4.4）。

**未变**：阶段 C 期间 QML 仍是中性占位、未接实时会话；随后按用户要求做了 UI 试验（仿 TrashGo 的侧边栏 + 顶部栏 + Loader 占位页，见 README），仍未接实时会话。翻译、悬浮窗/正式控制窗口、设置持久化、安装包尚未实现。

## 2. 环境与安全

- Windows 11 专业版 x64；Ryzen 7 9800X3D（8C/16T）；31.2GB RAM；RTX 5070 Ti 16GB（驱动 621.14）。
- 项目 `.venv` Python 3.12.8；模型 `data/models/whisper-large-v3-turbo`（约 1.55GB）。
- 全部出声验收只使用耳机端点 **`扬声器 (2- Realtek(R) Audio)`**（worker 通过 callbacks 抓 loopback index 39；验收播放走对应输出 index 29）。
- **未向 EDIFIER M25 或任何其他输出设备播放**；`realtime_console.py`/`play_fixture.py`/C++ `--realtime-probe` 全部使用精确名称白名单，其他设备会被拒绝。阶段 B 早期的一次 7 秒误播已记录在 [STT_ENGINE_COMPARISON.md](STT_ENGINE_COMPARISON.md) §1。
- 本阶段真实耳机播放：中文控制台 47s、英文控制台 35s、C++ 探针中文 47s，合计约 2 分钟；其余为静音/注入测试（不出声）。

## 3. 本阶段改动

### 3.1 新增正式 sidecar 模块

- `backend/stt_worker/audio.py`：PyAudioWPatch WASAPI loopback 枚举/选择/采集；回调 + 有界队列；`read_chunk(timeout=0.25)` 在静音时返回 None；48k→16k 单声道；仅输入（不播放）。
- `backend/stt_worker/asr_whisper.py`：`WhisperRuntime`（懒加载、GPU→CPU 回退、VAD、转写、预热）与 `WhisperStreamEngine`（utteranceId `u1…`、revision、VAD 分段、partial/final、停止时 finish 收尾）。
- `backend/stt_worker/session.py`：`RealtimeSession` 线程/状态/错误分类/资源释放；`SessionManager` 单会话锁、创建、停止、超时。
- `backend/stt_worker/languages.py`：13 项语言注册表（auto/zh/en/ja/ko/es/fr/de/ru/pt/it/ar/hi），校验与展示用 label。
- `backend/stt_worker/cuda_runtime.py`：开发期定位 CUDA DLL（`STT_CUDA_LIB_DIR` → 系统 Python 的 `torch\lib`），只改当前进程 DLL 搜索路径。

### 3.2 修改

- `protocol.py`：新增错误码；`JsonLineWriter` 加锁（响应与多线程事件不交错）。
- `worker.py`：新增 `audio.listDevices`、`session.start`、`session.stop`；`capabilities.asr` 变为 available（含 languages/model/defaultLanguage）；会话线程仅在响应写出后启动（`take_after_response`）；`shutdown` 先停会话；支持依赖注入便于测试。
- `__main__.py`：降低 faster_whisper/huggingface_hub 等第三方 INFO 日志噪音。
- `src/main.cpp`：新增开发用 `--realtime-probe`（仅耳机端点；启动会话→打印事件→按时停止→`REALTIME_PROBE_OK`）；原有 smoke/QML/screenshot 路径不变。
- 测试：新增 `test_languages.py`(3)、`test_audio_devices.py`(3)、`test_session.py`(6)、`test_worker_realtime.py`(7)；`test_protocol.py` 从 8 增至 10（capabilities 更新 + audio.listDevices + session 参数校验）。

### 3.3 未改

- `qml/` 未改；QML 仍是中性壳。没有翻译代码、没有悬浮窗/设置 UI、没有安装包。
- 阶段 B 的 `experiments/` 脚本与报告保留；新增 `realtime_console.py`、`play_fixture.py`、`phase_c_checks.py` 作为验收工具。

## 4. 验收证据

### 4.1 自动化

| 检查 | 结果 |
|---|---|
| `uv run pytest backend/tests -q` | **29 passed**（protocol 10 / languages 3 / audio 3 / session 6 / worker realtime 7） |
| `ctest --test-dir build\dev --output-on-failure` | **1/1 passed**（`tst_jsonlineparser`） |
| `.\scripts\build.ps1 -Preset dev` | build OK（含 main.cpp 探针） |
| `.\scripts\run.ps1 -Smoke` | 退出码 0；`SMOKE_OK protocol=1 worker=0.1.0 …` |
| 正常开窗 → `CloseMainWindow()` | 标题 `STT Subtitles`；退出码 0（QML/主窗口未被阶段 C 改坏） |

### 4.2 真实环路（正式 sidecar）

**中文** — `realtime_console.py --language zh --play data/samples/zh_mixed.wav`：

```text
[console] worker ready; device=[39] 扬声器 (2- Realtek(R) Audio)
[state] listening device='扬声器 (2- Realtek(R) Audio)' language=zh asrDevice=cuda
[partial u=u1 r=1] 大家
...
[final u=u1] 大家好,欢迎来到今天的科技节目
[final u=2] 今天我们要聊的是人工智能和实时字幕。
[final u=3] 最近,OpenAI发布了许多新的语音模型,而QG6.10也带来了一些有趣的改进。
[final u=4] 当你在浏览器里观看视频或者参加一个在线会议的时候实时字幕可以帮你更快地理解内容
[final u=5] 我们测试了Windows上的WizAppi Lookback它不需要麦克风就可以直接捕获电脑正在播放的声音
[final u=6] 最后希望大家喜欢这期节目我们下次再见
[console] finals=6 partials=53 … exit=0
CONSOLE_OK
```

**英文** — `--language en --play data/samples/en.wav`：`finals=5 partials=39`，退出 0；终稿：

- `Hello everyone, and welcome to today's technology podcast.`
- `Today we are talking about artificial intelligence and real-time subtitles.`
- `Modern speech recognition models can run locally on a laptop GPU, which makes privacy friendly transcription possible.`
- `In this test, we capture the audio that is playing on the computer, transcribe it as it streams in, and show bilingual subtitles in a floating window`
- `Thank you for listening, and see you next time.`

原始事件：`data/runs/phase_c_console_zh_live.json`、`phase_c_console_en_live.json`（含每个 partial/final 的时间、文本、utteranceId/revision；gitignore）。

说明：与阶段 B 一样，Whisper 对 `WASAPI loopback`/`Qt 6.10` 等专有名词仍会误识；部分 partial 会先出现错字再被 final 纠正（如 “发布/發布”“予计/语音”），这是滚动重转的正常现象，阶段 E 需 UI 节流/只以 final 为稳定显示。

### 4.3 静音、生命周期与错误

1. **静音 8s**：`phase_c_silent_8s.json` → `finals=0, partials=0`，`session.stop` 返回 `{stopped:true, wasRunning:true}`，`[state] stopped` 正常。
2. **无声检查** `uv run python experiments/phase_c_checks.py` 输出：

```text
PASS restart_and_busy: first_listen=3.25s second_listen=0.17s busy=session_busy exit=0
PASS shutdown_during_session: stopped cleanly, exit=0
PASS model_unavailable: error event delivered, worker stayed alive, exit=0
PHASE_C_CHECKS_OK
```

   说明：同一 worker 内首次 `session.start` 到 `listening` 约 3.25s（加载模型+warm-up）；停止后再次 start 仅 0.17s（模型常驻复用）；第二次 start 返回新的 `sessionId`。`session_busy` 在已有运行会话时拒绝新会话；`shutdown` 在会话运行中仍能停会话并干净退出 0；`STT_MODEL_DIR` 指向不存在目录时 `session.state error` 的 code 为 `model_unavailable`，worker 仍可 `ping`。
3. **参数/错误路径**（pytest 真实子进程/单元）：`unsupported_language`、`audio_device_unavailable`、`invalid_params`、`session_busy`、`session_stop_timeout`（单测）；超时后二次 stop 能加入并清理线程；错误会话结束后可创建新会话。
4. **会话中停止的收尾**：单测确认活动句的 `subtitle.final` 在 `session.state stopped` 之前发出；`session.start` 响应先于 `session.state starting/listening` 事件。

### 4.4 10 分钟静音 loopback soak

命令：

```powershell
uv run python experiments/realtime_console.py --language zh --seconds 600 `
    --out data/runs/phase_c_soak_600s.json
```

结果（`data/runs/phase_c_soak_600s.json`）：

| 项 | 值 |
|---|---|
| 运行时长 | 600 s（完整结束） |
| 退出码 / error | **0 / 无** |
| finals / partials | **45 / 109** |
| 状态事件 | `stopped` at t=600.1s；`session.stop` 返回 `wasRunning:true` |
| RSS 采样数 | 279（约每 2s） |
| RSS：启动后（模型未载） | 37.4 MB |
| RSS：模型载入后（t≈0.5s） | 695.9 MB |
| RSS：t≈240s / 356s / 599s | 742.4 / 742.6 / 742.7 MB |
| RSS 峰值 | **744.1 MB** |
| 60s 后 RSS 范围 / 均值 | 723.9–744.1 MB / 740.3 MB |

**重要说明**：本次 soak 运行期间，系统中**有其他程序的音频播放**（不是本验收脚本播放；按用户要求本脚本自身不播放任何声音），所以 worker 实际收到了音频并产出 45 finals / 109 partials——这次并非纯静音 soak，但也因此同时验证了持续真实音频下的事件流、会话与内存表现。**字幕文本不纳入本验收记录，不引用其内容。** 纯静音无字幕由 8s 静音测试（`finals=0, partials=0`）与 `phase_c_checks` 覆盖。

内存判断：模型加载后 RSS 约 696MB，前几分钟因缓存/VAD 等升至约 742MB，之后在 240s→599s 基本持平（742.4→742.7MB），未观察到持续增长；峰值 744.1MB。此为单进程树的 RSS（launcher + Python），不含 GPU 显存；阶段 B 测得 Whisper 显存增量约 1.89GB。

### 4.5 C++ 事件通路（`--realtime-probe`）

执行方式：用 `Start-Process` 启动 `build\dev\STTSubtitles.exe --realtime-probe --language zh --seconds 58` 并把 stdout/stderr 重定向到文件；轮询 stdout 出现 `state=listening` 后执行 `experiments/play_fixture.py --fixture zh`（只在耳机端点播放）；等待探针退出。  
结果：退出码 **0**；输出包含：

```text
[probe] using device [39] 扬声器 (2- Realtek(R) Audio)
[probe] session.start sessionId=s1
[probe] state=listening
...
[final u=1] 大家好,欢迎来到今天的科技节目
...
[probe] stopping session
[probe] state=stopped
REALTIME_PROBE_OK finals=7 partials=45
```

原始 stdout/stderr 见 `data/runs/phase_c_probe_zh_live.txt` / `.stderr.txt`（gitignore）。  
注意：PowerShell 对 GUI 子系统程序直接管道捕获可能截断输出；用 `Start-Process -RedirectStandardOutput` 已验证可靠。静音 5s 的同类探针也返回 0、`finals=0, partials=0`。

## 5. 过程中发现并修复的问题

1. **模型在 listening 之后才加载**：初版 engine factory 未调用 `ensure_loaded`，导致 `asrDevice` 为空，且空会话停止时 `finish()` 才触发模型加载，超过 5s → `session_stop_timeout`。修复：`_create_whisper_engine` 在开启采集前加载/预热模型。
2. **静音时阻塞 read 卡住停止**：PyAudioWPatch 阻塞 `read` 在系统完全无音频播放时可能长时间等待。改为 PortAudio 回调 + 有界队列；`read_chunk(timeout=0.25)` 超时返回 None；会话循环继续检查 stop_event。静音 8s 与 10 分钟 soak 验证。
3. **RSS 统计对象错误**：`.venv\Scripts\python.exe` 是启动器，仅统计它得到 ~4MB；改为统计进程树（启动器 + 实际 Python 子进程），soak 峰值约数百 MB。
4. **日志噪音**：faster-whisper 的 INFO 处理日志过多；调高第三方 logger 级别到 WARNING。
5. **事件早于响应风险**：`session.start` 由会话线程发事件、主线程写响应，可能乱序；引入 `take_after_response` 保证响应先写出再启动线程，并用测试/真实日志验证。

## 6. 已知限制（阶段 C 结束时）

- QML/主窗口未接实时会话；没有开始/停止按钮、设备/语言选择、悬浮窗、翻译、设置持久化、安装包。
- 仅实现 Whisper 路线；sherpa 适配未进入正式 sidecar（实验代码保留）。
- 仅测试清晰 TTS 的中英文；未测噪声/音乐/会议、日/韩（无本机 SAPI 语音）、多说话人、口音。
- CPU 回退路径（`STT_ASR_DEVICE=cpu`）可加载但本轮未做实时速度/质量验收；默认仍依赖 CUDA DLL；开发期借用系统 `torch\lib`。
- 设备热插拔、默认设备自动跟随、设备索引漂移后的自动恢复未实现（错误会明确上报）；同一时间一个会话。
- `session.stop` 最多等 5s；模型加载期间 stop 会等加载结束（若 CPU 回退特别慢，可能超时）。
- partial 更新较密（约 1 次/秒）；稳定显示、节流/淡入等 UX 留到阶段 E。
- `--realtime-probe` 是开发工具；PowerShell 直接管道读取 GUI 输出不稳定，验收用文件重定向。

## 7. 复现与产物

```powershell
$env:PYTHONIOENCODING = "utf-8"
uv run pytest backend/tests -q
uv run python experiments/phase_c_checks.py
uv run python experiments/realtime_console.py --language zh --seconds 8
uv run python experiments/realtime_console.py --language zh --play data\samples\zh_mixed.wav --out data\runs\phase_c_console_zh_live.json
uv run python experiments/realtime_console.py --language en --play data\samples\en.wav --out data\runs\phase_c_console_en_live.json
uv run python experiments/realtime_console.py --language zh --seconds 600 --out data\runs\phase_c_soak_600s.json
```

C++ 探针步骤见 §4.5 与 [experiments/README.md](../experiments/README.md)。原始数据都在 `data/runs/`（gitignore）：

- `phase_c_silent_8s.json`、`phase_c_console_zh_live.json`、`phase_c_console_en_live.json`
- `phase_c_probe_zh_live.txt`、`phase_c_probe_zh_live.stderr.txt`
- `phase_c_soak_600s.json`
