# IPC 协议规范（v1）

> 更新：2026-12-19 · 状态：**阶段 C 实时会话接口已实现并通过测试/真实环路验收**。
> 阶段 D（翻译）的事件尚未实现，见 §10。协议版本仍为 `1`；新增方法/事件/字段均为向后兼容的增量。

## 1. 传输

- 通道：子进程的 **stdin**（C++ → worker）与 **stdout**（worker → C++）。
- 编码：UTF-8；**一行一个 JSON 对象**，以 `\n` 分隔（接收端也容忍 `\r\n`）。
- 空行与纯空白行被忽略。
- worker 的 **stdout 只允许出现协议帧**；日志与 traceback 全部写 stderr。C++ 将 stderr 按行转发为 `logLine`。
- 帧长度当前没有硬上限；只用于控制/结果/字幕事件，不传媒体或二进制。
- JSON 不允许 `NaN`/`Infinity`；文本默认不转义非 ASCII 字符。
- 写入是线程安全的（`JsonLineWriter` 内置锁）：请求响应来自 worker 主线程，字幕/状态事件来自会话线程；单帧字节不会交错。

## 2. 信封

### 请求（C++ → worker）

```json
{"id":"req-1","method":"ping","params":{}}
```

- `id`：**非空字符串**，客户端生成并在连接内唯一（`WorkerClient` 使用递增数字字符串）。
- `method`：非空字符串。
- `params`：JSON 对象，可省略（默认 `{}`）；不是对象则 `invalid_request`。未知额外字段忽略。

### 成功响应（worker → C++）

```json
{"id":"req-1","ok":true,"result":{"pong":true,"protocol":1,"workerVersion":"0.1.0"}}
```

### 失败响应（worker → C++）

```json
{"id":"req-1","ok":false,"error":{"code":"session_busy","message":"a realtime session is already running (s1)"}}
```

- 能识别 `id` 时回填同一个 id；无法识别时 `id` 为 `null`。
- `error.code` 是稳定字符串；`error.message` 面向诊断/显示；`error.details` 可选（当前未使用）。

### 事件（worker → C++，单向）

```json
{"event":"ready","data":{"protocol":1,"workerVersion":"0.1.0","pid":1234,"pythonVersion":"3.12.8"}}
```

- 事件与响应共用 stdout；事件可能穿插在响应之间。客户端按 `id` 匹配响应、按事件名/`sessionId`/`utteranceId` 处理事件，不能依赖帧的全局顺序。
- 唯一例外保证：**`session.start` 的成功响应一定先于该会话的任何事件**（worker 在写出响应后才启动会话线程）。

## 3. 启动握手

1. worker 启动后立即写 `ready` 事件。
2. 客户端校验 `data.protocol == 1` 且 `data.workerVersion` 存在；不匹配则 `failed`。
3. 通过 → 客户端 `ready`；交互模式随后自动 `ping`。

`ready.data`：`protocol`（int，1）、`workerVersion`（string）、`pid`（int）、`pythonVersion`（string）。

## 4. 已实现方法

### 4.1 `ping`

请求 `params`：`{}`。响应 `result`：`{"pong":true,"protocol":1,"workerVersion":"0.1.0"}`。
`WorkerClient::ping()` 超时 8 秒；成功触发 `pongReceived()` 并更新 `lastPong`。

### 4.2 `capabilities`

响应 `result`（当前实际输出）：

```json
{
  "protocol": 1,
  "workerVersion": "0.1.0",
  "pythonVersion": "3.12.8",
  "platform": "win32",
  "engines": {
    "asr": {
      "status": "available",
      "engine": "faster-whisper",
      "model": "large-v3-turbo",
      "defaultLanguage": "auto",
      "languages": [
        {"code": "auto", "label": "自动检测"},
        {"code": "zh", "label": "中文（普通话）"},
        {"code": "en", "label": "英语"},
        {"code": "ja", "label": "日语"},
        {"code": "ko", "label": "韩语"}
      ]
    },
    "translation": {
      "status": "planned",
      "engines": [
        {"id": "ollama", "label": "Ollama 大模型翻译", "status": "planned"},
        {"id": "local", "label": "本地引擎翻译（预留）", "status": "planned"}
      ]
    }
  }
}
```

说明：

- `languages` 是完整注册表（`auto, zh, en, ja, ko, es, fr, de, ru, pt, it, ar, hi`）；上面示例只截取了前几项。
- `asr.status == "available"` 表示识别引擎/会话接口已实现；模型文件缺失、GPU/CPU 加载失败等仍可能在 `session.start` 后以 `session.state error` 报告。
- 翻译仍为 `planned`（阶段 D）。

### 4.3 `audio.listDevices`

请求 `params`：`{}`。
响应 `result`：

```json
{
  "devices": [
    {"index": 39, "name": "扬声器 (2- Realtek(R) Audio)", "isDefault": true, "sampleRate": 48000, "channels": 2},
    {"index": 38, "name": "扬声器 (EDIFIER M25)", "isDefault": false, "sampleRate": 48000, "channels": 2}
  ],
  "defaultIndex": 39
}
```

- 仅列出 **WASAPI loopback 输入端点**（系统播放声），不含麦克风。
- `index` 是 worker 本次运行内的 PyAudio 设备索引，不是稳定 ID；设备变化/重启后可能不同。界面应同时保存/传递 `name`。
- `defaultIndex` 是 Windows 默认播放输出对应 loopback 的 index；无默认时为 `null`；`devices` 为空时返回空数组。
- 枚举失败（PyAudio 异常）→ `internal_error`。

### 4.4 `session.start`

请求 `params`（全部可省略）：

| 字段 | 类型 | 说明 |
|---|---|---|
| `deviceIndex` | int（不能是 bool） | loopback 设备 index；省略时用默认 loopback |
| `deviceName` | string | 设备显示名；与 `deviceIndex` 同时提供时必须匹配；仅给 name 时按精确名查找 |
| `language` | string | 识别语言 code；默认 `"auto"`；必须在语言注册表中，否则 `unsupported_language` |

成功响应（**先于会话事件**）：

```json
{"accepted": true, "sessionId": "s1", "state": "starting"}
```

随后 worker 在会话线程里开始：发出 `session.state starting` → 加载模型/打开 loopback → `session.state listening` → 字幕事件……

同步失败（请求本身被拒绝，不会创建会话）：

| code | 条件 |
|---|---|
| `invalid_params` | `deviceIndex` 类型错 / `deviceName` 非字符串 |
| `unsupported_language` | `language` 不在注册表 |
| `audio_device_unavailable` | 设备不存在、index/name 不匹配、无 loopback 设备 |
| `session_busy` | 已有一个活动会话（未停止/未出错结束） |
| `internal_error` | 设备枚举等内部错误 |

异步失败通过 `session.state error` 报告（见 §5）。同一 worker 同一时间只允许一个会话；会话正常停止或出错结束后可重新 `session.start`，会生成新的 `sessionId`（`s1`, `s2`, …）。

### 4.5 `session.stop`

请求 `params`：`{}`。

行为：设置停止信号并等待会话线程结束（最多约 5 秒）。会话线程会：
1. 中止音频抓取（回调队列有超时，静音时也能及时退出）；
2. 调用引擎 `finish()` 把尚未完成的语音段收尾为 `subtitle.final`（可能同时补发一个 `subtitle.partial`）；
3. 发出 `session.state stopped` 并退出。

成功响应：

```json
{"stopped": true, "wasRunning": true}
```

- 无活动会话时幂等成功：`{"stopped": true, "wasRunning": false}`。
- 若会话已因错误结束，也会清理并返回 `wasRunning: false`。
- `session.state stopped` 事件通常在响应之前到达（因为线程先退出，主线程后应答）；客户端需能接受两种先后顺序。
- 超过约 5 秒仍未停止 → 失败响应 `session_stop_timeout`；会话可能仍在收尾，客户端可稍后重试或 `shutdown`。

### 4.6 `shutdown`

请求 `params`：`{}`。

行为：若存在活动会话，先停止并等待（同 `session.stop`，最多约 5 秒）；然后写响应 `{"stopping":true}` 并以退出码 0 结束 worker。停止阶段产生的 `subtitle.final`/`session.state stopped` 事件可能出现在最终响应之前。

## 5. 事件

### 5.1 `session.state`

```json
{"event":"session.state","data":{"sessionId":"s1","state":"listening","device":"扬声器 (2- Realtek(R) Audio)","language":"zh","asrDevice":"cuda"}}
```

| 字段 | 说明 |
|---|---|
| `sessionId` | 对应 `session.start` 返回的 id |
| `state` | `starting` / `listening` / `stopped` / `error` |
| `detail` | 可选，诊断文本（例如 starting 时 "loading model and audio"） |
| `error` | 仅 `error` 状态：`{code, message}` |
| `device`, `language`, `asrDevice` | 仅 `listening`：设备显示名、识别语言、实际识别设备（`"cuda"` 或 `"cpu"`） |

状态顺序：

```text
starting → listening → stopped            （正常停止）
starting → listening → error               （运行中音频/内部错误）
starting → error                           （模型加载/音频打开失败）
starting → stopped                         （加载期间就收到停止）
```

`error.code` 取值：`model_unavailable`（模型文件缺失或 GPU/CPU 均加载失败）、`audio_device_unavailable`（打开 loopback 失败）、`audio_capture_failed`（抓取读取/格式错误）、`internal_error`。错误是终态；之后不会再有同一会话的 `stopped`。

### 5.2 `subtitle.partial`

```json
{"event":"subtitle.partial","data":{"sessionId":"s1","utteranceId":"u1","revision":3,"text":"大家好,欢迎来到今天的科技"}}
```

- 同一句话的 partial 共享 `utteranceId`（会话内 `u1`, `u2`, …）；`revision` 从 1 递增，仅在文本变化时发新事件。
- partial 是进行中的候选结果，可能被后续修订替换；**不得用于翻译**（阶段 D 仅翻译 final）。

### 5.3 `subtitle.final`

```json
{"event":"subtitle.final","data":{"sessionId":"s1","utteranceId":"u1","text":"大家好，欢迎来到今天的科技节目。"}}
```

- 每个 `utteranceId` 最多一个 final；替代同 id 的所有 partial；可能没有先前的 partial（极短片段）。
- 同一 `sessionId` 内 `utteranceId` 单调递增；final 之后同一句不会再有 partial；下一句使用新的 id。
- 正常 `session.stop` 时，未完成的当前句会被收尾为 final（见 §4.5）；会话因错误结束时未完成 partial 直接丢弃，不发 final。

### 5.4 示例时间线（真实会话，简化）

```text
C→W {"id":"1","method":"audio.listDevices","params":{}}
W→C {"id":"1","ok":true,"result":{...}}
C→W {"id":"2","method":"session.start","params":{"deviceIndex":39,"deviceName":"扬声器 (2- Realtek(R) Audio)","language":"zh"}}
W→C {"id":"2","ok":true,"result":{"accepted":true,"sessionId":"s1","state":"starting"}}
W→C {"event":"session.state","data":{"sessionId":"s1","state":"starting","detail":"loading model and audio"}}
W→C {"event":"session.state","data":{"sessionId":"s1","state":"listening","device":"扬声器 (2- Realtek(R) Audio)","language":"zh","asrDevice":"cuda"}}
W→C {"event":"subtitle.partial","data":{"sessionId":"s1","utteranceId":"u1","revision":1,"text":"大家"}}
W→C {"event":"subtitle.partial","data":{"sessionId":"s1","utteranceId":"u1","revision":2,"text":"大家好,欢迎来到今天的科技节目"}}
W→C {"event":"subtitle.final","data":{"sessionId":"s1","utteranceId":"u1","text":"大家好,欢迎来到今天的科技节目"}}
...
C→W {"id":"3","method":"session.stop","params":{}}
W→C {"event":"session.state","data":{"sessionId":"s1","state":"stopped"}}
W→C {"id":"3","ok":true,"result":{"stopped":true,"wasRunning":true}}
C→W {"id":"4","method":"shutdown","params":{}}
W→C {"id":"4","ok":true,"result":{"stopping":true}}
```

## 6. 错误码

### 6.1 请求失败 `error.code`

| code | 触发条件 |
|---|---|
| `invalid_json` | 行不是 UTF-8 或不是合法 JSON；帧被丢弃，worker 继续 |
| `invalid_request` | 顶层不是对象；`id` 不是非空字符串；`method` 不是非空字符串；`params` 不是对象 |
| `unknown_method` | 方法未实现 |
| `invalid_params` | 方法级参数类型/内容不合法 |
| `unsupported_language` | `session.start.language` 不在语言注册表 |
| `audio_device_unavailable` | `session.start` 指定设备不可用/不匹配 |
| `session_busy` | 已有活动会话 |
| `session_stop_timeout` | `session.stop` 超过约 5 秒未完成 |
| `internal_error` | 未预期内部错误（详情见 worker stderr；响应不泄露 traceback） |

### 6.2 会话终态 `session.state.error.code`

`model_unavailable`、`audio_device_unavailable`、`audio_capture_failed`、`internal_error`。

### 6.3 客户端侧错误（不是 worker 返回的 code）

| 来源 | code |
|---|---|
| 请求超时 | `timeout` |
| 写入失败 | `write_failed` |
| 进程退出 | `sidecar_exited` |
| ping 应答非法 | `protocol_error` |

## 7. 行为规则

- **单会话**：同一 worker 同时最多一个实时会话。
- **模型加载**：首次会话在会话线程中加载 `large-v3-turbo`（开发目录 `data/models/whisper-large-v3-turbo`，可用 `STT_MODEL_DIR` 覆盖）；成功后常驻，后续会话复用（实测第二次 start 到 listening 约 0.17s，首次约 3.25s）。GPU 加载失败会尝试 CPU int8 回退；`session.state listening.asrDevice` 报告实际设备。
- **静音**：WASAPI loopback 在无音频播放时可能不产生数据包。采集用回调填充有界队列，`read_chunk` 0.25s 超时返回 `None`；会话继续循环检查停止信号，所以**静音不会卡住 stop/shutdown，也不会产生字幕**。
- **事件顺序**：同一会话内状态/字幕事件按发生顺序写出；final 在 stopped 之前；session.start 响应在会话事件之前。跨会话事件不会混淆（都带 `sessionId`）。
- **stdin EOF**：worker 结束主循环并退出 0；活动会话线程是 daemon，随进程结束。正式关闭请用 `shutdown` 以完成收尾。
- **线程**：worker 主线程负责读请求；会话线程负责抓音+Whisper 推理；没有第二套 PyAudio 实例并发（播放只存在于实验/验收脚本的独立进程中）。
- **测试音频安全**：生产代码不硬编码设备；实验/验收脚本只允许 `扬声器 (2- Realtek(R) Audio)` 耳机端点，`play_fixture.py` 与 `realtime_console.py` 使用精确白名单；C++ 的 `--realtime-probe` 也仅接受该端点。

## 8. 客户端接口（`WorkerClient`）

方法：

- `Q_INVOKABLE void start()`：启动 worker；`starting`/`ready` 时为空操作；失败时置 `failed` 并带 `lastError`。
- `Q_INVOKABLE void shutdown()`：优雅关闭（发 `shutdown` 并等待进程退出，带超时兜底）；可重复调用。
- `Q_INVOKABLE QString ping()`：发送 ping，返回请求 id。
- `QString request(method, params = {}, timeoutMs = 10000)`：通用请求；`timeoutMs=0` 关闭超时。

属性：`sidecarState`（`stopped|starting|ready|failed`）、`lastPong`、`lastError`、`workerVersion`、`protocolVersion`。

信号：`sidecarStateChanged`、`lastPongChanged`、`lastErrorChanged`、`workerInfoChanged`、`ready`、`pongReceived`、`responseReceived(requestId, method, result)`、`requestFailed(requestId, code, message)`、`eventReceived(name, data)`、`errorOccurred(message)`、`logLine(line)`。

阶段 C 中实时能力通过通用 `request()`（`audio.listDevices` / `session.start` / `session.stop`）与 `eventReceived`（`session.state` / `subtitle.partial` / `subtitle.final`）已验证，无需改 QML；正式 UI/typed 封装在阶段 E。

开发用 C++ 探针（非产品 GUI 功能）：

```powershell
.\scripts\run.ps1 --realtime-probe --language zh --seconds 58
```

它只允许耳机端点 `扬声器 (2- Realtek(R) Audio)`；启动 worker → 列设备 → 启动会话 → 打印事件 → 指定秒数后停止 → 退出；退出码 0 且最后打印 `REALTIME_PROBE_OK finals=… partials=…`。音频播放由 `experiments/play_fixture.py` 另行驱动（同样只走耳机）。

## 9. 兼容性与演进

- 新增可选字段、新方法、新事件：v1 内向后兼容。
- 改现有字段语义、改 id 类型、改握手格式：必须提升 `PROTOCOL_VERSION` 并在客户端拒绝旧版。
- 当前没有独立的能力协商步骤：`ready.protocol` 即版本；`capabilities` 用于 UI/诊断判断引擎与语言可用性。
- 阶段 C 只使用已下载的 Whisper 模型，不自动下载模型；模型缺失 → `session.state error (model_unavailable)`。

## 10. 计划中的后续扩展（未实现，不构成当前契约）

- **阶段 D 翻译**：计划为 final 字幕提供译文事件（如 `translation.final`，按 `utteranceId` 关联），支持目标语言切换 / 关闭、Ollama 模型选择、错误与重试；同时可能扩展 `capabilities.translation` 与 Ollama 模型列表方法。具体字段在阶段 D 冻结前再写入本节。
- **阶段 E UI**：`WorkerClient` 增加面向 QML 的 typed 属性/信号；当前不包含。
- 多语言扩展：语言注册表可继续增加 code；本轮仅验收中英文；日/韩已列为优先扩展（尚未做样音质量验证）。
- 任何破坏性改动必须提升协议版本。
