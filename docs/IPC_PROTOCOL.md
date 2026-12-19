# IPC 协议规范（v1）

> 更新：2026-12-20 · 状态：**阶段 C 实时会话接口、阶段 D 翻译接口均已实现并通过测试/真实验收**。
> 协议版本仍为 `1`；新增方法/事件/字段均为向后兼容的增量。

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
      "status": "available",
      "defaultEngine": "ollama",
      "defaultUrl": "http://127.0.0.1:11434",
      "defaultTargetLanguage": "auto",
      "targetLanguages": [
        {"code": "auto", "label": "自动（中↔英）"},
        {"code": "zh", "label": "中文（普通话）"},
        {"code": "en", "label": "英语"},
        {"code": "ja", "label": "日语"},
        {"code": "ko", "label": "韩语"}
      ],
      "engines": [
        {"id": "ollama", "label": "Ollama 大模型翻译", "status": "available", "defaultUrl": "http://127.0.0.1:11434"},
        {"id": "local", "label": "本地引擎翻译（预留）", "status": "planned"}
      ]
    }
  }
}
```

说明：

- `languages` 是完整注册表（`auto, zh, en, ja, ko, es, fr, de, ru, pt, it, ar, hi`）；上面示例只截取了前几项。
- `asr.status == "available"` 表示识别引擎/会话接口已实现；模型文件缺失、GPU/CPU 加载失败等仍可能在 `session.start` 后以 `session.state error` 报告。
- `translation.status == "available"` 表示翻译接口/Ollama 适配已实现；Ollama 进程是否可达、已安装哪些模型属于运行期状态，查询 `translation.listModels`（§4.5）。Ollama 不可达或模型不存在不会让 `session.start` 失败，而是表现为 `translation.error` 事件（§5.5）。
- `targetLanguages` 是翻译目标注册表：`auto`（自动中↔英）加上完整识别语言列表（示例只截取前几项）。`defaultUrl` 可由环境变量 `STT_OLLAMA_URL` 或请求中的 `url` 覆盖。
- `local` 本地专用翻译引擎仍是预留占位（`planned`），当前唯一实现的翻译引擎是 `ollama`。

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
| `translation` | object | 可选；翻译配置。省略或 `enabled:false` → 不翻译；出现对象时默认 `enabled:true`。字段见下表 |

`translation` 对象字段（仅当 `enabled:true` 时校验其余字段）：

| 字段 | 类型 | 默认 | 说明 |
|---|---|---|---|
| `enabled` | bool | `true`（对象出现时） | `false` → 关闭翻译，不启动翻译线程 |
| `engine` | string | `"ollama"` | 当前唯一支持 `"ollama"`；其他值 `invalid_params` |
| `model` | string | `""` | Ollama 模型名（由 `translation.listModels` 获取）；可为空：会话仍正常启动，但会在 listening 后收到一条 `translation.error`（`utteranceId:null`, `translation_model_required`），之后不再尝试翻译 |
| `targetLanguage` | string | `"auto"` | 目标语言 code；`auto` 或语言注册表中的非 auto code；未知 code → `unsupported_language` |
| `url` | string | 环境变量 `STT_OLLAMA_URL` 或 `http://127.0.0.1:11434` | 可选 Ollama 基地址；必须为 http/https URL，否则 `invalid_params` |

- **翻译配置问题不拖垮识别**：Ollama 未启动、模型不存在、请求失败等都在会话运行期通过 `translation.error` 报告；`session.start` 仍成功、ASR 原文继续。只有配置结构/类型/engine/URL 非法或 target 未知才会同步失败。
- 翻译目标在**会话开始前**确定；同一会话内不可切换目标或模型（需要停止后重新 `session.start`）。

成功响应（**先于会话事件**）：

```json
{"accepted": true, "sessionId": "s1", "state": "starting"}
```

随后 worker 在会话线程里开始：发出 `session.state starting` → 加载模型/打开 loopback → `session.state listening` → 字幕事件……

同步失败（请求本身被拒绝，不会创建会话）：

| code | 条件 |
|---|---|
| `invalid_params` | `deviceIndex` 类型错 / `deviceName` 非字符串 / `translation` 结构、enabled、engine、model 或 url 非法 |
| `unsupported_language` | `language` 不在注册表，或 `translation.targetLanguage` 不在目标注册表 |
| `audio_device_unavailable` | 设备不存在、index/name 不匹配、无 loopback 设备 |
| `session_busy` | 已有一个活动会话（未停止/未出错结束） |
| `internal_error` | 设备枚举等内部错误 |

异步失败通过 `session.state error` 报告（见 §5）。同一 worker 同一时间只允许一个会话；会话正常停止或出错结束后可重新 `session.start`，会生成新的 `sessionId`（`s1`, `s2`, …）。

### 4.5 `translation.listModels`

查询本机 Ollama 已安装的模型。请求 `params`：

| 字段 | 类型 | 默认 | 说明 |
|---|---|---|---|
| `url` | string | 同 `session.start.translation.url` 默认值 | 可选 Ollama 基地址；必须为 http/https URL，否则 `invalid_params` |

**无论 Ollama 是否可达，均返回成功响应**；可达性在 `result.available` 与 `result.error` 中表达：

```json
{
  "available": true,
  "url": "http://127.0.0.1:11434",
  "models": [
    {"name": "llama3.2:3b", "sizeBytes": 1880000000, "modifiedAt": "2026-01-01T00:00:00Z"}
  ]
}
```

```json
{
  "available": false,
  "url": "http://127.0.0.1:11434",
  "models": [],
  "error": {"code": "translation_unavailable", "message": "cannot reach Ollama at http://127.0.0.1:11434: ..."}
}
```

- 模型列表来自 Ollama `GET /api/tags`；`sizeBytes` / `modifiedAt` 缺失或类型不符时为 `null`。模型按 Ollama 返回顺序保留。
- Ollama 不可达、超时、返回非法内容时 `available:false`，`error.code` 为 `translation_unavailable`、`translation_timeout` 或 `translation_failed`；不会让 worker 退出。
- 该请求可能包含 Ollama 连接/读取超时，客户端建议超时 ≥ 15 秒。

### 4.6 `session.stop`

请求 `params`：`{}`。

行为：设置停止信号并等待会话线程结束（最多约 5 秒）。会话线程会：
1. 中止音频抓取（回调队列有超时，静音时也能及时退出）；
2. 调用引擎 `finish()` 把尚未完成的语音段收尾为 `subtitle.final`（可能同时补发一个 `subtitle.partial`）；
3. 若启用了翻译：停止翻译队列。最多给**当前在途翻译**约 2 秒收尾；尚未开始排队的译文直接丢弃；若 2 秒后仍在等待 Ollama，则抑制其迟到结果（不会在 `stopped` 之后发出）；
4. 发出 `session.state stopped` 并退出。

成功响应：

```json
{"stopped": true, "wasRunning": true}
```

- 无活动会话时幂等成功：`{"stopped": true, "wasRunning": false}`。
- 若会话已因错误结束，也会清理并返回 `wasRunning: false`。
- `session.state stopped` 事件通常在响应之前到达（因为线程先退出，主线程后应答）；客户端需能接受两种先后顺序。
- 超过约 5 秒仍未停止 → 失败响应 `session_stop_timeout`；会话可能仍在收尾，客户端可稍后重试或 `shutdown`。

### 4.7 `shutdown`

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
{"event":"subtitle.final","data":{"sessionId":"s1","utteranceId":"u1","text":"大家好，欢迎来到今天的科技节目。","language":"zh"}}
```

- 每个 `utteranceId` 最多一个 final；替代同 id 的所有 partial；可能没有先前的 partial（极短片段）。
- 同一 `sessionId` 内 `utteranceId` 单调递增；final 之后同一句不会再有 partial；下一句使用新的 id。
- 正常 `session.stop` 时，未完成的当前句会被收尾为 final（见 §4.6）；会话因错误结束时未完成 partial 直接丢弃，不发 final。
- 可选 `language`：识别引擎检测到的源语言 code（小写，如 `"zh"`、`"en"`；来自 Whisper `info.language`）。识别语言为 `auto` 时，翻译的自动目标判定依赖此字段；若引擎/测试替身未提供则省略，翻译回退使用会话的 `language`（若会话也是 `auto`，则源语言记为 `auto`）。

### 5.4 `translation.final`

稳定 final 字幕的译文；只在启用翻译且翻译成功时发出。

```json
{"event":"translation.final","data":{"sessionId":"s1","utteranceId":"u1","sourceLanguage":"zh","targetLanguage":"en","text":"Hello everyone, welcome to today's technology program.","engine":"ollama","model":"llama3.2:3b","cached":false,"latencyMs":79,"queueWaitMs":0,"serviceMs":79}}
```

| 字段 | 说明 |
|---|---|
| `sessionId`, `utteranceId` | 关联到同 id 的 `subtitle.final`；每个 final 最多一条成功译文（重复内容命中缓存时也发一条，`cached:true`） |
| `sourceLanguage` | 该句的源语言 code（优先 `subtitle.final.language`，否则会话 `language`；都可能为 `auto`） |
| `targetLanguage` | 实际目标语言 code（`auto` 已解析为 `en`/`zh`，不会是 `auto`） |
| `text` | 译文纯文本；已去除首尾空白与整体包裹的成对引号，换行折叠为空格 |
| `engine`, `model` | 翻译引擎与模型（当前 `ollama` + 配置的模型名） |
| `cached` | 是否命中本会话去重缓存；命中时不调用 Ollama |
| `latencyMs` | **端到端**延迟：从 final 入队到译文发出（含排队与模型冷启动） |
| `queueWaitMs` | 从入队到翻译 worker 开始处理该句的排队时间 |
| `serviceMs` | 本句在 worker 中实际耗时：含 Ollama 请求、重试等待与响应解析；不含前面队列的等待 |

规则：

- **只翻译 final**，不为 partial 产生译文；原文 `subtitle.final` 总是先于同句 `translation.final` 发出。
- 单会话内翻译 worker 为 **FIFO 串行队列**：按 final 顺序处理；慢/失败不会阻塞采集与 ASR，也不会改变原文事件顺序。
- `targetLanguage:"auto"`：源为 `zh` → 目标 `en`；源为 `en` → 目标 `zh`；其它源语言（如 `ja`/`ko`）需要显式目标，否则该句发 `translation.error (translation_target_required)`。显式目标等于源语言时该句跳过翻译（不发事件）。
- **去重缓存**：会话内 LRU（上限 256）；key = `engine + model + sourceLanguage + targetLanguage + text`。重复句子命中时直接发 `translation.final`，`cached:true`、`serviceMs` 接近 0。
- 首次调用 Ollama 可能包含模型冷加载（本机实测曾出现约 58 秒的首次冷启动，`ollama stop` 后重新加载约 2.5 秒）；默认单次请求超时 90 秒。热态 `llama3.2:3b` 实测服务耗时约 77–125ms。
- 停止会话时尚未开始的排队译文丢弃；在途请求最多等约 2 秒，超时后其结果被抑制，不会在 `session.state stopped` 之后到达（见 §4.6）。

### 5.5 `translation.error`

翻译失败或配置不可用时的**非致命**通知；不会让 `session.state` 变成 `error`，原文与后续字幕继续。

```json
{"event":"translation.error","data":{"sessionId":"s1","utteranceId":"u1","code":"translation_unavailable","message":"cannot reach Ollama at http://127.0.0.1:11434: ...","retryable":true}}
```

| 字段 | 说明 |
|---|---|
| `sessionId` | 会话 id |
| `utteranceId` | 出错的 final id；会话级错误（例如未选模型）为 `null` |
| `code` | 稳定错误码（下表） |
| `message` | 诊断/显示文本（可能包含本地 URL 或 Ollama 返回信息） |
| `retryable` | 该错误按设计是否可重试；当前 worker 会自动对可重试错误重试 1 次（共 2 次尝试，间隔约 0.25s），仍失败才发本事件 |

`code` 取值：

| code | 含义 | 触发 |
|---|---|---|
| `translation_model_required` | 启用翻译但没有选模型 | 会话级一次（`utteranceId:null`）；之后该会话不再尝试翻译、原文正常 |
| `translation_target_required` | 自动目标无法确定 | `targetLanguage:auto` 且源语言既非 `zh` 也非 `en`；按句报错，`retryable:false` |
| `translation_unavailable` | Ollama 不可达 / 5xx | 连接失败、HTTP 5xx；`retryable:true` |
| `translation_timeout` | Ollama 请求超时 | 单次请求超过 90s；`retryable:true` |
| `translation_model_not_found` | 模型不存在 | Ollama HTTP 404；`retryable:false`，不重试 |
| `translation_failed` | 其他翻译失败 | HTTP 4xx、非法 JSON、缺少 `message.content`、空译文、意外异常等；`retryable:true`（会再试 1 次） |

说明：

- 在候选重试期间或会话正在停止时不发最终错误；停止后抑制迟到事件。
- 重试是"同一句同一模型"的即时重试，不是跨会话的重新翻译；未来控制窗口的"重新翻译"可在阶段 E 再设计（当前未实现 `translation.retry`）。
- 当前错误消息包含英文诊断文本；UI 可优先按 `code` 做本地化展示。

### 5.6 示例时间线（真实会话，简化）

```text
C→W {"id":"1","method":"audio.listDevices","params":{}}
W→C {"id":"1","ok":true,"result":{...}}
C→W {"id":"2","method":"session.start","params":{"deviceIndex":39,"deviceName":"扬声器 (2- Realtek(R) Audio)","language":"zh","translation":{"enabled":true,"engine":"ollama","model":"llama3.2:3b","targetLanguage":"auto"}}}
W→C {"id":"2","ok":true,"result":{"accepted":true,"sessionId":"s1","state":"starting"}}
W→C {"event":"session.state","data":{"sessionId":"s1","state":"starting","detail":"loading model and audio"}}
W→C {"event":"session.state","data":{"sessionId":"s1","state":"listening","device":"扬声器 (2- Realtek(R) Audio)","language":"zh","asrDevice":"cuda"}}
W→C {"event":"subtitle.partial","data":{"sessionId":"s1","utteranceId":"u1","revision":1,"text":"大家"}}
W→C {"event":"subtitle.partial","data":{"sessionId":"s1","utteranceId":"u1","revision":2,"text":"大家好,欢迎来到今天的科技节目"}}
W→C {"event":"subtitle.final","data":{"sessionId":"s1","utteranceId":"u1","text":"大家好,欢迎来到今天的科技节目","language":"zh"}}
W→C {"event":"translation.final","data":{"sessionId":"s1","utteranceId":"u1","sourceLanguage":"zh","targetLanguage":"en","text":"Hello everyone, and welcome to today's technology program.","engine":"ollama","model":"llama3.2:3b","cached":false,"latencyMs":79,"queueWaitMs":0,"serviceMs":79}}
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
| `invalid_params` | 方法级参数类型/内容不合法（含 `translation` 结构/字段、`url` 非法） |
| `unsupported_language` | `session.start.language` 不在语言注册表，或 `translation.targetLanguage` 不在目标注册表 |
| `audio_device_unavailable` | `session.start` 指定设备不可用/不匹配 |
| `session_busy` | 已有活动会话 |
| `session_stop_timeout` | `session.stop` 超过约 5 秒未完成 |
| `internal_error` | 未预期内部错误（详情见 worker stderr；响应不泄露 traceback） |

### 6.2 会话终态 `session.state.error.code`

`model_unavailable`、`audio_device_unavailable`、`audio_capture_failed`、`internal_error`。

### 6.3 翻译事件 `translation.error.code`

见 §5.5：`translation_model_required`、`translation_target_required`、`translation_unavailable`、`translation_timeout`、`translation_model_not_found`、`translation_failed`。这些不是请求失败响应的 `error.code`，也不会出现在 `session.state.error` 中。

### 6.4 客户端侧错误（不是 worker 返回的 code）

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
- **翻译不阻塞识别**：final 先写出再入翻译队列；翻译在独立 FIFO 线程中串行执行，Ollama 慢/不可达时原文与后续字幕不受影响。`translation.final` 必晚于同句 `subtitle.final`；成功译文按 final 顺序到达（失败句可能有 `translation.error` 而不发译文）。
- **翻译配置与故障**：`translation` 省略/`enabled:false` → 不启动翻译线程、不产生任何 translation 事件。启用翻译但模型为空 → listening 后一条会话级 `translation.error (translation_model_required)`（`utteranceId:null`），之后不再尝试。Ollama 不可达/模型不存在/请求失败 → 逐句 `translation.error`，`session.state` 仍为 listening；自动目标仅支持中↔英，其他源语言需显式目标。
- **翻译停止语义**：`session.stop` 先收尾 final 并入队，再停止翻译队列：最多给当前在途请求约 2 秒；排队未开始的丢弃；晚到结果被抑制，保证 `session.state stopped` 之后不会再有该会话的 translation 事件。总停止预算仍为约 5 秒。
- **stdin EOF**：worker 结束主循环并退出 0；活动会话线程是 daemon，随进程结束。正式关闭请用 `shutdown` 以完成收尾。
- **线程**：worker 主线程负责读请求；会话线程负责抓音+Whisper 推理；启用翻译时每会话另有一个 FIFO 翻译线程（`stt-translation-<sessionId>`，daemon）；没有第二套 PyAudio 实例并发（播放只存在于实验/验收脚本的独立进程中）。Ollama 请求是标准库 `urllib`，不引入新的 Python 依赖。
- **测试音频安全**：生产代码不硬编码设备；实验/验收脚本只允许 `扬声器 (2- Realtek(R) Audio)` 耳机端点，`play_fixture.py` 与 `realtime_console.py` 使用精确白名单；C++ 的 `--realtime-probe` 也仅接受该端点。

## 8. 客户端接口（`WorkerClient`）

方法：

- `Q_INVOKABLE void start()`：启动 worker；`starting`/`ready` 时为空操作；失败时置 `failed` 并带 `lastError`。
- `Q_INVOKABLE void shutdown()`：优雅关闭（发 `shutdown` 并等待进程退出，带超时兜底）；可重复调用。
- `Q_INVOKABLE QString ping()`：发送 ping，返回请求 id。
- `QString request(method, params = {}, timeoutMs = 10000)`：通用请求；`timeoutMs=0` 关闭超时。

属性：`sidecarState`（`stopped|starting|ready|failed`）、`lastPong`、`lastError`、`workerVersion`、`protocolVersion`。

信号：`sidecarStateChanged`、`lastPongChanged`、`lastErrorChanged`、`workerInfoChanged`、`ready`、`pongReceived`、`responseReceived(requestId, method, result)`、`requestFailed(requestId, code, message)`、`eventReceived(name, data)`、`errorOccurred(message)`、`logLine(line)`。

阶段 C/D 的实时与翻译能力通过通用 `request()`（`audio.listDevices` / `translation.listModels` / `session.start` / `session.stop`）与 `eventReceived`（`session.state` / `subtitle.partial` / `subtitle.final` / `translation.final` / `translation.error`）即可使用，**尚未新增 C++ typed 封装**；正式 UI/typed 封装在阶段 E。QML 的视觉与交互仍由用户负责，`WorkerClient` 当前 API 未因翻译而改动。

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
- 阶段 D 的翻译方法/事件/字段均为 v1 增量：旧客户端忽略不认识的字段即可；`subtitle.final.language` 为可选字段，旧客户端不依赖。阶段 D 不下载/启动 Ollama 模型，只使用本机已安装模型；`translation.listModels` 与 per-session `translation` 配置配合使用。

## 10. 计划中的后续扩展（未实现，不构成当前契约）

- **阶段 E UI**：`WorkerClient` 增加面向 QML 的 typed 属性/信号；当前不包含。
- **翻译后续**：`translation.retry`（按 utteranceId 重新翻译）、会话内动态切换模型/目标语言、本地专用翻译引擎实现、翻译质量/术语表与流式译文——均未实现；当前切换目标/模型需停止后重新 `session.start`。
- 多语言扩展：语言注册表可继续增加 code；本轮仅验收中英文；日/韩已列为优先扩展（尚未做样音质量验证）。
- 任何破坏性改动必须提升协议版本。
