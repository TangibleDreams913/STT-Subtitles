# UI ↔ 后端桥接（`WorkerClient` 实时主流程）

> 2026-12-20 · 阶段 E 的 C++ 桥接部分。**QML 由用户自行修改**；本文档只描述已实现的 `worker` 对象 API 与绑定方式。
> 相关：[IPC_PROTOCOL.md](IPC_PROTOCOL.md) · [PHASE_D_VERIFICATION.md](PHASE_D_VERIFICATION.md) · [ARCHITECTURE.md](ARCHITECTURE.md)

## 1. 结论与边界

- QML 里一直可用的 `worker` 对象（`WorkerClient`）现在直接提供**类型化的实时 API**；不需要新 context property，也不需要在 QML 里拼 JSON/解析事件。
- 后端仍通过 `WorkerClient` 的通用请求/事件层调用 sidecar：`capabilities`、`audio.listDevices`、`translation.listModels`、`session.start/stop`、`subtitle.*`、`translation.*`。
- 当前范围是**实时主流程**：设备、识别语言、翻译开关+目标、Ollama 模型、开始/停止、partial/final/译文列表、错误展示。
- 未包含（后续）：设置持久化、历史记录、悬浮窗、重试翻译（`translation.retry`）、会话内切换模型/目标、翻译/悬浮窗联动。
- **QML 文件本轮未改**；视觉/控件由用户实现。下面只是绑定示例。

## 2. 属性

### 2.1 选项列表与选择

所有行号属性都可写（`row` 即对应列表的下标）；`-1` 表示未选择。列表来自 sidecar，由桥接在 `ready` 后自动拉取。

| 属性 | 类型 | 说明 |
|---|---|---|
| `devices` | list | `audio.listDevices` 结果：`{index, name, isDefault, sampleRate, channels}`；`index` 是后端 `deviceIndex` |
| `selectedDeviceRow` | int | 当前设备在 `devices` 中的行；初始为默认输出对应行（无默认时第 0 行；无设备 `-1`） |
| `languages` | list | 识别语言：`{code, label}`；来自 `capabilities.engines.asr.languages` |
| `selectedLanguageRow` | int | 当前识别语言行；初始为 `auto` |
| `translationTargets` | list | 翻译目标：`{code, label}`；来自 `capabilities.engines.translation.targetLanguages`（含 `auto`） |
| `selectedTranslationTargetRow` | int | 当前翻译目标行；初始为 `auto` |
| `translationEnabled` | bool | 是否带翻译启动会话；默认 `false` |
| `translationModels` | list | Ollama 已装模型：`{name, sizeBytes, modifiedAt}`；来自 `translation.listModels` |
| `selectedTranslationModelRow` | int | 当前模型行；**初始 `-1`，不自动选模型**（首次由用户选）；列表刷新后按模型名保留 |
| `translationModelsAvailable` | bool | Ollama 是否可达；`false` 时 `translationModels` 为空 |
| `translationModelsError` | string | Ollama 不可用/列模型失败时的诊断文本；可用时为空 |

### 2.2 会话状态

| 属性 | 类型 | 说明 |
|---|---|---|
| `sessionState` | string | `idle`（无会话）/`starting`/`listening`/`stopping`/`error` |
| `isRunning` | bool | `starting` / `listening` / `stopping` 为 true |
| `canStart` | bool | sidecar ready + `sessionState` 为 `idle`/`error` + 有有效设备；用于「开始字幕」按钮 |
| `canStop` | bool | sidecar ready + `sessionState` 为 `starting`/`listening`；用于「停止字幕」按钮 |
| `sessionErrorCode` | string | 会话级错误 code（如 `session_busy`、`model_unavailable`、`audio_device_unavailable`、`sidecar_unavailable`） |
| `sessionErrorMessage` | string | 会话级错误诊断文本 |
| `lastError` | string | 既有属性：传输层/请求失败的最后错误（与 `sessionError*` 互补） |

状态变化：

```text
idle → starting → listening → stopping → idle
  ↑                  ↓
  └──── error ←──────┘（启动失败、会话中错误、sidecar 中断）
```

- `startSession()` 成功发出请求后即进入 `starting`；收到 `session.state listening` 后 `listening`。
- `session.state error` 或 `session.start` 请求失败 → `error`，`sessionErrorCode/Message` 有值；此时 `canStart` 仍为 true，可重新开始。
- `stopSession()` 后进入 `stopping`；收到 `stopped` → `idle`（已有字幕保留）。
- sidecar 中断而会话仍在运行时 → `error (sidecar_unavailable)`。
- 新一轮 `startSession()` 会清空 `captions`、`partialText`、`sessionError*`、`translationError*`。

### 2.3 字幕与译文

| 属性 | 类型 | 说明 |
|---|---|---|
| `partialText` | string | 当前进行中的识别文本；final 到达/停止/出错时清空；没有时为空串 |
| `captions` | list | 已完成字幕（final）列表，按到达顺序；每项字段见下 |
| `translationErrorCode` | string | 最近一次 `translation.error` 的 code（会话级或某句）；新一轮开始时清空 |
| `translationErrorMessage` | string | 最近一次翻译错误的诊断文本 |

`captions` 每项字段（QVariantMap，QML 用 `modelData.xxx`）：

| 字段 | 类型 | 说明 |
|---|---|---|
| `utteranceId` | string | 对应 `subtitle.final` 的 id（`u1`, `u2`…） |
| `text` | string | 原文 final |
| `language` | string | 该句源语言 code（来自 final.language；缺失时用当前识别语言） |
| `translation` | string | 译文；未翻译/失败时为空串 |
| `translated` | bool | 是否已有译文 |
| `targetLanguage` | string | 实际目标语言（`en`/`zh`…）；未翻译时为空串 |
| `cached` | bool | 是否命中翻译缓存 |
| `latencyMs` | int | 后端端到端翻译延迟（含排队与冷启动） |
| `translationError` | string | 该句翻译失败的诊断文本 |
| `translationErrorCode` | string | 该句翻译错误 code（如 `translation_model_not_found`、`translation_unavailable`） |

- partial 只更新 `partialText`，不进入 `captions`；final 到达后进入 `captions` 并清空 `partialText`。
- 翻译成功时更新同一 `utteranceId` 条目的 `translation/translated/...`；**原文不会等译文**。
- 翻译失败不会改变 `sessionState`，原文条目仍在，错误写入该条 `translationError*` 和全局 `translationError*`。
- 模型未选（`translationEnabled=true` 且 `selectedTranslationModelRow=-1`）时仍可启动：后端发会话级 `translation_model_required`，原文正常进入 `captions`，`translated=false`；这符合「未选模型只显示原文」。
- `captions` 最多保留本次会话的全部 final；`clearCaptions()` 可手动清空（不影响运行中的会话）或由下一次 `startSession()` 清空。

## 3. 方法

| 方法 | 返回 | 说明 |
|---|---|---|
| `refreshOptions()` | — | 重新请求 `capabilities` + `audio.listDevices` + `translation.listModels`（sidecar ready 时自动调用一次） |
| `refreshDevices()` | — | 仅刷新设备；保留当前设备对应行（按 index/name 匹配） |
| `refreshTranslationModels()` | — | 仅刷新 Ollama 模型；保留当前模型名对应行；Ollama 离线时 `available=false` + `translationModelsError` |
| `startSession()` | bool | 用当前选择组装 `session.start`（设备/语言/翻译开关/目标/模型）；不可开始时返回 false 且不发请求 |
| `stopSession()` | — | 请求停止当前会话；不可停止时为空操作 |
| `clearCaptions()` | — | 清空 `captions` 与 `partialText` |
| `start()` / `shutdown()` / `ping()` | 既有 | sidecar 生命周期/延迟（不变） |

翻译参数只在 `translationEnabled == true` 时发送：

```json
{
  "deviceIndex": 39,
  "deviceName": "扬声器 (2- Realtek(R) Audio)",
  "language": "zh",
  "translation": {
    "enabled": true,
    "engine": "ollama",
    "model": "llama3.2:3b",
    "targetLanguage": "auto"
  }
}
```

`translationEnabled == false` 时只发 `deviceIndex/deviceName/language`；不产生任何 translation 事件。  
`translationEnabled == true` 且没有模型行 → `model` 为空串；后端按「未选模型」处理。  
目标/模型只在启动时生效；中途切换需要 `stopSession()` 后重新 `startSession()`。

## 4. QML 绑定示例

以下片段是给你改 QML 用的参考；样式/布局由你决定，不必照抄。

选择控件（`ComboBox` 的 `currentIndex` 直接绑行号属性；`onActivated` 写回）：

```qml
ComboBox {
    model: worker.devices
    textRole: "name"
    currentIndex: worker.selectedDeviceRow
    enabled: !worker.isRunning
    onActivated: worker.selectedDeviceRow = index
}

ComboBox {
    model: worker.languages
    textRole: "label"
    currentIndex: worker.selectedLanguageRow
    enabled: !worker.isRunning
    onActivated: worker.selectedLanguageRow = index
}

Switch {
    checked: worker.translationEnabled
    enabled: !worker.isRunning
    onToggled: worker.translationEnabled = checked
}

ComboBox {
    model: worker.translationTargets
    textRole: "label"
    currentIndex: worker.selectedTranslationTargetRow
    enabled: !worker.isRunning && worker.translationEnabled
    onActivated: worker.selectedTranslationTargetRow = index
}

ComboBox {
    model: worker.translationModels
    textRole: "name"
    currentIndex: worker.selectedTranslationModelRow
    enabled: !worker.isRunning && worker.translationEnabled && worker.translationModelsAvailable
    onActivated: worker.selectedTranslationModelRow = index
}
```

开始/停止按钮（一个按钮切换或两个按钮均可）：

```qml
Button {
    text: worker.canStop ? "停止字幕" : "开始字幕"
    enabled: worker.canStop || worker.canStart
    onClicked: {
        if (worker.canStop)
            worker.stopSession()
        else
            worker.startSession()
    }
}
```

状态/错误提示：

```qml
Text {
    text: {
        if (worker.sessionErrorMessage.length > 0) return worker.sessionErrorMessage
        if (worker.translationErrorMessage.length > 0) return worker.translationErrorMessage
        if (worker.translationModelsError.length > 0) return worker.translationModelsError
        if (worker.sidecarState !== "ready") return "语音识别服务未就绪"
        return ""
    }
    visible: text.length > 0
}
```

字幕列表（原文 + 译文）：

```qml
ListView {
    model: worker.captions
    clip: true
    delegate: Column {
        width: ListView.view.width
        spacing: 4
        Text {
            width: parent.width
            text: modelData.text
            wrapMode: Text.Wrap
        }
        Text {
            width: parent.width
            visible: modelData.translated || modelData.translationError.length > 0
            text: modelData.translated ? modelData.translation : "译文暂不可用"
            wrapMode: Text.Wrap
        }
    }
}

Text {
    visible: worker.partialText.length > 0
    text: worker.partialText
    wrapMode: Text.Wrap
}
```

可选的刷新/清空按钮：

```qml
Button {
    text: "刷新设备"
    enabled: !worker.isRunning
    onClicked: worker.refreshDevices()
}
Button {
    text: "刷新模型"
    enabled: !worker.isRunning
    onClicked: worker.refreshTranslationModels()
}
Button {
    text: "清空字幕"
    onClicked: worker.clearCaptions()
}
```

## 5. 需要你改的 QML 位置（建议）

你正在改 QML，我不代改；建议按现有页面落点：

1. **`qml/pages/LivePage.qml`**
   - 左卡/预览卡中加入：设备 `ComboBox`、识别语言 `ComboBox`、翻译 `Switch`、目标 `ComboBox`、Ollama 模型 `ComboBox`（可放在左卡或设置页；放哪里由你定）、开始/停止按钮。
   - 右卡「字幕预览」区域：把静态占位换成 `worker.partialText` + `worker.captions` 的 `ListView`（原文/译文）；无内容时仍可保留你的空态设计。
   - 顶部状态 pill 可继续用 `worker.sidecarState`，或改成绑定 `worker.sessionState`/错误提示。
2. **`qml/pages/SettingsPage.qml`**（如你希望设置项集中在设置页）
   - 把「声音来源 / 识别语言 / 实时翻译 / 翻译引擎」等静态「即将开放」行换成上面的选择控件；外观/悬浮字幕仍可保持静态。
   - 注意：设置页与 LivePage 共用同一个 `worker` 选择；两处显示同一属性即可，不需要额外同步。
3. **`qml/Main.qml`**
   - 侧栏底部状态当前绑定 `worker.sidecarState`；可保留，或补充 `worker.sessionState` 的「聆听中」等用户向状态（可选）。

不需要改 `WorkerClient` 调用之外的 C++；`worker` 已注入 QML 根上下文。若你希望某个控件用不同属性名/信号，告诉我就行，我改桥接而不是让你绕。

## 6. 验证

- `ctest --test-dir build\dev --output-on-failure`：`tst_jsonlineparser` + `tst_workerclient_realtime`（6 个场景：选项加载、开始参数/字幕流程、翻译失败与未选模型、请求失败重试/会话错误、刷新设备与过期事件、模型不可用）。
- 可选真实 sidecar 选项加载：设置 `STT_LIVE_BRIDGE_TEST=1` 后运行 `tst_workerclient_live`（只拉 capabilities/设备/Ollama 模型，不启动会话、不播放声音；默认 ctest 下跳过）。
- 真实端到端（你接好 QML 后）：构建 → 开启窗口 → 选择耳机端点/语言/翻译 → 开始 → 查看原文/译文 → 停止；首次出声验收需用户同意并只允许 `扬声器 (2- Realtek(R) Audio)`。
