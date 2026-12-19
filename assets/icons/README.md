# 图标资源（`assets/icons/`）

应用 SVG 图标的唯一存放位置。规则只有一条：**文件名（去掉 `.svg`）= `Icon.name` = `qrc:/icons/<name>.svg` 的最后一段**。没有映射表，调用方直接写语义名。

## 当前文件

| 文件 | `Icon.name` | 当前使用位置 | 备注 |
|---|---|---|---|
| `subtitle.svg` | `subtitle` | 侧栏「实时字幕」、LivePage 标题/图标、设置行「悬浮字幕」 | 「悬浮字幕」目前复用此图标 |
| `history.svg` | `history` | 侧栏「历史记录」、HistoryPage 标题、HistoryPage 空态大图标 | |
| `settings.svg` | `settings` | 侧栏「设置」、SettingsPage 标题、设置行「翻译引擎」 | 「翻译引擎」目前复用此图标 |
| `voiceprint.svg` | `voiceprint` | 设置行「声音来源」 | |
| `language.svg` | `language` | 设置行「识别语言」 | |
| `translate.svg` | `translate` | 设置行「实时翻译」 | |
| `appearance.svg` | `appearance` | 设置行「字幕外观」 | |
| `fallback.svg` | `fallback` | `Icon.name` 默认值 / 兜底 | 不在列表里的图标名不会自动回退；需要时显式用 `name: "fallback"` |

## 用法（`qml/components/Icon.qml`）

```qml
Icon {
    name: "subtitle"
    color: root.theme.navIconActive
    width: 23
    height: 23
}
```

- `name`：对应 `assets/icons/<name>.svg`；默认 `"fallback"`。
- `color`：经 `ColorOverlay` 统一染色。
- `width` / `height`：默认 26×26，调用方按需覆盖；`Image.sourceSize` 跟随尺寸，SVG 缩放不糊。
- 实现：`Image` + `Qt5Compat.GraphicalEffects` 的 `ColorOverlay`；CMake 已链接 `Qt6::Svg` 与 `Qt6::Core5Compat`。
- QML 中不写注释。

## 新增图标

1. 把 SVG 放到 `assets/icons/<name>.svg`（小写英文、语义名、平铺）。
2. 在 `CMakeLists.txt` 的 `qt_add_resources(STTSubtitles "app_icons" ... FILES ...)` 中加上该文件。
3. 调用方写 `Icon { name: "<name>" }`；不需要改映射表，也不需要改 `Icon.qml`。

当前缺口：设置行「翻译引擎」「悬浮字幕」分别复用了 `settings`、`subtitle`。如果想要独立图标，加 `engine.svg`、`overlay.svg`，再改 `qml/pages/SettingsPage.qml` 中对应两条 model 的 `name`。

## 图标要求

- SVG、透明背景、单色；`ColorOverlay` 会整体染色，多色/渐变/阴影会被染成一片。
- 当前这批图标为 `viewBox="0 0 1024 1024"` 的实心路径，`Icon` 依靠 `sourceSize` 缩放；后续新图标只要单色、比例正常即可。
- 同一套风格、线宽/体量大致一致；显示尺寸约 23–38px。
- 第三方图标请保留来源与许可信息；需要时补 `assets/icons/LICENSE.md`。

## 目录约定

```text
assets/icons/
├─ README.md
├─ appearance.svg
├─ fallback.svg
├─ history.svg
├─ language.svg
├─ settings.svg
├─ subtitle.svg
├─ translate.svg
└─ voiceprint.svg
```

插画/空态大图（如果以后脱离图标体系）再另建 `assets/illustrations/`；本目录只放图标。
