# IPC 协议规范（v1）

> 状态：已实现并通过测试，适用于当前框架的 `ping` / `capabilities` / `shutdown`。
> 标注为「计划」的请求/事件尚未实现，不构成当前契约。
>
> 2026-12-19 方向修订：v1 控制通道继续作为桌面桥的基础；**实时抓音、字幕与翻译相关的消息将在阶段 C 先写规范再实现**。当前仓库里还没有这些方法/事件，方向性草案见 §9。

## 1. 传输

- 通道：子进程的 **stdin**（C++ → worker）与 **stdout**（worker → C++）。
- 编码：UTF-8；**一行一个 JSON 对象**，以 `\n` 分隔（接收端也容忍 `\r\n`）。
- 空行与纯空白行被忽略。
- worker 的 **stdout 只允许出现协议帧**；日志与 traceback 全部写 stderr。C++ 将 stderr 按行转发为 `logLine`。
- 当前帧长度没有硬上限；仅用于控制/结果数据，不传媒体或二进制。后续如引入大结果，再评估限制或分块。
- JSON 数字不允许 `NaN`/`Infinity`；文本默认不转义非 ASCII 字符。

## 2. 信封

### 请求（C++ → worker）

```json
{"id":"req-1","method":"ping","params":{}}
```

- `id`：**非空字符串**，由客户端生成并在连接内唯一（`WorkerClient` 使用递增数字字符串）。用于关联响应。
- `method`：非空字符串。
- `params`：JSON 对象，可省略（默认 `{}`）；不是对象则视为 `invalid_request`。
- 未知的额外字段被忽略。

### 成功响应（worker → C++）

```json
{"id":"req-1","ok":true,"result":{"pong":true,"protocol":1,"workerVersion":"0.1.0"}}
```

### 失败响应（worker → C++）

```json
{"id":"req-1","ok":false,"error":{"code":"unknown_method","message":"unknown method: foo"}}
```

- 若能识别请求的 `id`，回填同一个 id；无法识别时 `id` 为 `null`。
- `error.code` 是稳定字符串；`error.message` 面向诊断/显示；`error.details` 可选（当前未使用）。

### 事件（worker → C++，单向）

```json
{"event":"ready","data":{"protocol":1,"workerVersion":"0.1.0","pid":1234,"pythonVersion":"3.12.8"}}
```

- 当前只有启动时的 `ready` 事件。其余 `event` 会通过 `eventReceived(name, data)` 交给上层，当前没有上层处理器。
- **计划约定**（未实现）：实时会话事件使用 `session.*` / `subtitle.*` / `translation.*` 等事件名，并带会话/片段标识；可能穿插在响应之间。客户端必须按标识关联，不能依赖帧顺序。具体消息在阶段 C 冻结。

## 3. 启动握手

1. worker 进程启动后，在读取任何请求前立即写出一条 `ready` 事件。
2. 客户端校验 `data.protocol == 1` 且 `data.workerVersion` 存在。
3. 校验失败 → 客户端状态 `failed`；协议版本不匹配时由客户端拒绝连接。
4. 校验通过 → 客户端状态 `ready`；交互模式随后自动发送 `ping`。

`ready.data` 字段：

| 字段 | 类型 | 说明 |
|---|---|---|
| `protocol` | int | 当前为 `1` |
| `workerVersion` | string | 当前为 `"0.1.0"` |
| `pid` | int | worker 的 OS 进程号 |
| `pythonVersion` | string | 例如 `"3.12.8"` |

## 4. 已实现方法

所有方法的 `params` 当前都不被使用（传 `{}` 即可；其他对象字段会被忽略）。

### `ping`

请求：`{"id":"p1","method":"ping","params":{}}`

响应 `result`：

```json
{"pong":true,"protocol":1,"workerVersion":"0.1.0"}
```

客户端在 `sidecarState == "ready"` 后调用；成功会触发 `pongReceived()` 并把 `lastPong` 更新为
`pong | protocol 1 | worker 0.1.0`。`ping()` 超时为 8 秒。

### `capabilities`

请求：`{"id":"c1","method":"capabilities","params":{}}`

响应 `result`（当前实际输出）：

```json
{
  "protocol": 1,
  "workerVersion": "0.1.0",
  "pythonVersion": "3.12.8",
  "platform": "win32",
  "engines": {
    "asr": {"status": "planned", "engine": "faster-whisper"},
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

说明：`status: "planned"` 表示尚未实现；后续实现后改为 `available`（或等价值）前需更新本文档。这个接口是给 UI 显示“引擎是否就绪/能力清单”的预告，当前 QML 尚未使用。

### `shutdown`

请求：`{"id":"s1","method":"shutdown","params":{}}`

响应 `result`：`{"stopping":true}`。响应写出后 worker 结束主循环并以退出码 0 退出。

`WorkerClient::shutdown()` 不关联这个 id（此时请求表已清空）；关闭阶段收到该响应会被忽略，不会报“未知 id”。关闭请始终走 `WorkerClient::shutdown()`；不要用通用 `request("shutdown")` 代替，否则 worker 随后的退出会被当作意外退出（`sidecar_exited` / `failed`）。

## 5. 错误码

| `code` | 触发条件 | 是否可恢复 |
|---|---|---|
| `invalid_json` | 行不是 UTF-8 或不是合法 JSON | 是；该帧被丢弃，worker 继续 |
| `invalid_request` | 顶层不是对象；`id` 不是非空字符串；`method` 不是非空字符串；`params` 不是对象 | 是 |
| `unknown_method` | `method` 不在已实现表中 | 是 |
| `invalid_params` | 方法级参数不合法（保留，当前方法未使用） | 是 |
| `internal_error` | 方法处理抛出未预期异常；详情只写 stderr，响应不泄露 traceback | 是（理论上，worker 不退出） |

客户端侧错误（不是 worker 返回的 `error.code`）：

| 来源 | code | 说明 |
|---|---|---|
| 请求超时 | `timeout` | `ping()` 8 秒、通用 `request()` 默认 10 秒；`timeoutMs=0` 关闭超时 |
| 写入失败 | `write_failed` | 请求未能完整写入子进程 stdin |
| 进程退出 | `sidecar_exited` | 请求未完成时 worker 退出 |
| ping 应答非法 | `protocol_error` | `pong` 不为 true 或协议版本不符 |

错误消息不会导致 `WorkerClient` 崩溃；`sidecarState` 仅在无法继续（进程起不来/意外退出/协议不匹配）时变为 `failed`。

## 6. 行为规则

- **顺序**：当前 worker 同步处理请求，响应顺序与请求顺序一致；客户端仍必须按 `id` 匹配。
- **空行**：忽略（不产生响应）。
- **未知方法**：返回 `unknown_method`，连接保持可用。
- **异常**：任何请求处理器异常都只影响该请求；`internal_error`。
- **生命周期**：
  - stdin 关闭（EOF）→ worker 正常结束，退出码 0。
  - `shutdown` → 先写成功响应，再退出，退出码 0。
  - `KeyboardInterrupt` → 退出码 0。
  - 写出时对端已关闭（`BrokenPipeError`）→ 退出码 0。
  - 进程被强杀（C++ `terminate()`/`kill()`）→ 非 0 退出码，由 C++ 处理为 `failed`/`stopped`。
- **stderr**：格式为 `%(asctime)s %(levelname)s [stt_worker] %(message)s`；级别由 `STT_WORKER_LOG_LEVEL` 控制（默认 `INFO`）。C++ 逐行发出 `logLine`。
- **超时与保活**：当前无心跳；`ping` 作为按需连通性检查。后续长任务需要独立的事件与取消机制，不依赖 ping。

## 7. 客户端接口（`WorkerClient`）

方法：

- `Q_INVOKABLE void start()`：启动 worker；`starting`/`ready` 时为空操作；失败时置 `failed` 并带 `lastError`。
- `Q_INVOKABLE void shutdown()`：优雅关闭，带超时兜底；可重复调用。
- `Q_INVOKABLE QString ping()`：发送 ping，返回请求 id（失败时为空串并产生错误）。
- `QString request(method, params = {}, timeoutMs = 10000)`：通用请求。

属性：`sidecarState`（`stopped|starting|ready|failed`）、`lastPong`、`lastError`、`workerVersion`、`protocolVersion`。

信号：`sidecarStateChanged`、`lastPongChanged`、`lastErrorChanged`、`workerInfoChanged`、`ready`、`pongReceived`、`responseReceived(requestId, method, result)`、`requestFailed(requestId, code, message)`、`eventReceived(name, data)`、`errorOccurred(message)`、`logLine(line)`。

QML 仅使用 `worker.sidecarState`、`worker.lastError`、`worker.lastPong`、`worker.workerVersion`、`worker.protocolVersion`。

## 8. 兼容性与演进

- 增加可选字段、增加新方法/新事件：向后兼容（v1 内允许）。
- 改现有字段语义、改 id 类型、改握手格式：必须提升 `PROTOCOL_VERSION` 并拒绝旧版本。
- 下一个计划阶段（阶段 C）会新增实时音频会话、字幕与翻译事件；实现时先补齐本规范的“计划”部分，再写代码与测试。
- 当前没有能力协商步骤：`ready` 中的 `protocol` 即版本；`capabilities` 可用于未来 UI 判断引擎是否可用。

## 9. 计划中的实时消息（方向草案，未冻结、未实现）

> 以下是阶段 C 的设计输入，**不是当前契约**；字段名/语义以阶段 C 冻结后的文档与代码为准。方向已修订为“系统音频 → 实时识别 → 悬浮字幕”，原“ASR 文件/进度/取消”草案不再适用。

- 设备：`audio.listDevices` → 返回输出设备列表、默认设备、loopback 可用性。
- 会话：`session.start`（设备、识别语言、翻译目标等）→ 立即应答；随后发事件；`session.stop` 结束会话并释放资源。可评估 `session.pause/resume`。
- 字幕事件：`subtitle.partial` / `subtitle.final`，含片段 id、文本、起止时间（若可得）、语言/修订信息。
- 翻译事件：按 final 片段 id 关联的译文；或合并进字幕事件。需支持目标语言切换与失败状态。
- 状态/诊断：`session.state`、`session.error`、延迟/资源统计等。
- 事件与现有同步响应共用同一个 stdout 写通道；实现时需要对写入做串行化，并保证事件不阻塞音频/识别主路径。
