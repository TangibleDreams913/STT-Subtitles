# 阶段 B 报告 — 实时识别路线实测对比

> 日期：2026-12-19 · 状态：**阶段 B 完成**；后续：用户已选 Whisper 路线，阶段 C 已按该路线完成接入与验收（见 [PHASE_C_VERIFICATION.md](PHASE_C_VERIFICATION.md)）。本报告保留为当时的选型依据。
> 配套代码与复现步骤：[experiments/README.md](../experiments/README.md)
> 原始数据：`data/runs/summary.json`、`data/runs/*.json`（均在 `data/` 下，已 gitignore）

## 0. 结论摘要

**建议阶段 C 采用路线 A：faster-whisper `large-v3-turbo` + Silero VAD 分段/滚动 partial（GPU）。**

在本机、本轮的清晰 TTS 样音上：

| 指标（中文，模拟实时） | Whisper 路线 | sherpa-onnx multi2025 路线 |
|---|---|---|
| 中文 CER（越低越好） | **4.6%** | 20.0% |
| 英文 WER（中文样本不适用；英文样本 2.7% vs 13.7%） | **2.7%** | 13.7% |
| 稳定字幕完成延迟（均值） | **0.92 s** | 1.35 s |
| 首个可见 partial 延迟（相对首句开始） | **0.51 s** | 0.62 s |
| 计算耗时 RTF（处理时间/音频时长） | 0.23（GPU） | **0.06（CPU）** |
| 进程峰值内存 | 752 MB | **463 MB** |
| 是否需要 GPU | 是（模型约 1.75–1.9 GB 显存） | 否 |
| 多语言 | Whisper 多语言模型，覆盖日/韩等 | multi2025 支持 ar/en/id/ja/ru/th/vi/zh，**不含韩语**；需另配模型 |
| 连续重复 final | 0 | 0 |
| partial 更新次数 | **55** | 101 |

一句话：**Whisper 路线在准确率、稳定字幕延迟与多语言上明显更好，代价是占用 GPU（本机完全可承受）；sherpa 路线胜在纯 CPU、内存较低、计算更快，但本轮准确率差距较大（中文 CER 约 20%，英文 WER 13.7%），且首选多语言流式模型不含韩语。**  
若没有可用的 NVIDIA GPU，或只愿意使用 CPU，sherpa 是合理的降级路线；有 GPU 时建议用 Whisper。

> 注意：样本是清晰的 SAPI TTS（中文 47.3s、英文 35.2s），每条件只跑 1 次；不代表噪声、音乐、会议、口音或长时间运行。日/韩样本本轮未测。

## 1. 测试环境与安全约束

| 项 | 值 |
|---|---|
| 系统 | Windows 11 专业版 x64 |
| CPU / 内存 | AMD Ryzen 7 9800X3D（8 核 16 线程）/ 31.2 GB |
| GPU | NVIDIA GeForce RTX 5070 Ti 16GB，驱动 621.14 |
| Python | 项目 `.venv`，Python 3.12.8 |
| 抓音/播放 | `PyAudioWPatch 0.2.12.9`（WASAPI loopback + 同端点播放） |
| 音频格式 | 采集 48 kHz 立体声 float32 → `soxr` 重采样为 16 kHz 单声道 |

**音频测试安全（用户要求）**：从用户 2026-12-19 提醒起，所有播放与抓音只允许使用耳机端点 **`扬声器 (2- Realtek(R) Audio)`**（Windows 默认输出）。不得向 **EDIFIER M25** 或其他输出设备播放。`experiments/audio_common.py` 用精确端点名做硬白名单；`capture_probe.py --device 38`（EDIFIER M25）与 `--device 36`（Realtek Digital Output）已实测被拒绝（exit 3，不会打开流）。

> 诚实记录：在用户提醒之前，阶段 B 早期“非默认设备”验证曾向 EDIFIER M25 播放约 7 秒短样音（zh_01）；用户提醒后已立即放弃非默认设备测试，并加入精确白名单。**本报告及之后的所有实测（模拟、真实环回）均只使用 `2- Realtek(R) Audio` 耳机端点。**

其它环境事实：

- `SoundCard 0.4.6` 可枚举 loopback 设备，但本机抓到的数据全为 0（向同一设备播放也不出声），已弃用并从依赖移除；改用 PyAudioWPatch 后默认与回环播放/采集均实测成功。
- `PyAudioWPatch` 的流在主线程创建，只在后台线程阻塞写入；如果另起线程创建新的 PyAudio 实例，本机曾出现 `0xC0000005`。该实现约束已写入代码与实验 README。
- **CUDA 运行库**：`.venv` 未安装 PyTorch；`experiments/cuda_bootstrap.py` 把系统 Python 已有 `torch\lib` 中的 cuBLAS/cuDNN DLL 目录加入当前进程搜索路径。实测 `ctranslate2` 可用 CUDA：模型加载约 1.6s；单独测量 GPU 占用从 3532 MiB 升到加载后 5281 MiB（+1749 MiB）、warm-up 后 5426 MiB（+1894 MiB）。正式打包时需单独解决运行库分发，不能假定用户系统装有 torch。
- `faster-whisper 1.2.1` 与 `av 19.1.0` 不兼容（`metadata_errors` 参数被移除）；已固定 `av>=15,<19`，实测 `av 18.1.1` 正常。

## 2. 模型与样音

### 2.1 模型（下载到 `data/models/`，约 2.1GB；未入库）

| 用途 | 模型 | 大小 | 来源 |
|---|---|---|---|
| 路线 A | `whisper-large-v3-turbo`（faster-whisper CT2 格式） | 1546.5 MB | `mobiuslabsgmbh/faster-whisper-large-v3-turbo` |
| 路线 B 主候选 | `sherpa-streaming-zipformer-multi-2025-02-10` | 323.6 MB | `csukuangfj/sherpa-onnx-streaming-zipformer-ar_en_id_ja_ru_th_vi_zh-2025-02-10` |
| 路线 B 旧候选（淘汰） | `sherpa-streaming-zipformer-bilingual-zh-en-2023-02-20` | 195.5 MB | `csukuangfj/sherpa-onnx-streaming-zipformer-bilingual-zh-en-2023-02-20` |

淘汰说明：旧 bilingual2023 在离线/流式中文测试中大量重复（例如“大大家好欢欢迎…”“实时实时字幕幕幕”），中文 CER **41.1%**，明显不可用；未把它作为 sherpa 的代表。正式对比使用 multi2025。multi2025 的模型卡只列出 ar/en/id/ja/ru/th/vi/zh 支持；**韩语**不在其中（有单独的韩语流式模型，但不是同一模型）。

### 2.2 样音

- 用本机 SAPI 语音：中文 `Microsoft Huihui Desktop`、英文 `Microsoft Zira Desktop`；48 kHz 单声道 PCM16，逐句合成，裁掉首尾静音后以 1.2s 间隔拼接。
- 中文 5 句，含英文技术词/数字（OpenAI、Qt 6.10、Windows、WASAPI loopback），总时长 **47.35 s**。
- 英文 4 句，总时长 **35.22 s**。
- 参考边界来自 TTS 逐句 WAV 的能量门限裁剪与固定间隔，用于延迟估计，精度约 ±0.1s。
- 所有素材在 `data/samples/`（gitignore）：`zh_mixed.wav`、`en.wav`、`fixtures.json`。

## 3. 引擎配置

### 3.1 路线 A — faster-whisper 准实时

- 模型 `large-v3-turbo`，CUDA `float16`；GPU 为 RTX 5070 Ti；启动 warm-up 不计入延迟。
- Silero VAD（faster-whisper 内置）：threshold 0.5、min_speech 250ms、min_silence 300ms、speech_pad 200ms；相邻 speech 片段间隔 <0.8s 合并为同一句。
- 端点：尾部静音 ≥0.55s（按 VAD 结果）触发 final；最长 12s 强制切分。
- partial：活动句每 0.55s 重新转写一次（`beam_size=1`）；final 用 `beam_size=5`。
- `condition_on_previous_text=False`、`without_timestamps=True`、`temperature=0.0`、`vad_filter=False`（VAD 由外层完成）。
- 推理在 GPU；VAD 与调度在 CPU。未做术语提示词或热词调优。

### 3.2 路线 B — sherpa-onnx 原生流式

- `multi2025` 流式 Zipformer transducer：encoder int8、joiner int8、decoder fp32；4 线程 CPU（`provider="cpu"`，未使用 GPU）。
- 端点规则：`rule1_min_trailing_silence=2.4s`、`rule2_min_trailing_silence=0.7s`、`rule3_min_utterance_length=20s`。
- 100ms 分块喂入；partial 来自流式解码的当前结果；端点触发 final 后重置流。
- 模型加载约 2.8s；warm-up 0.01–0.03s。

两条路线都接收 100ms / 16 kHz 单声道 float32 分块；均只输出 `partial` 与 `final` 文本事件。

## 4. 指标定义

- **模拟实时**：将同一 fixture 以 100ms 步长按真实时钟喂入引擎（不播放声音）；`t=0` 为开始喂入。用于稳定的引擎延迟对比。
- **真实环路**：通过耳机播放同一 fixture，用 WASAPI loopback 采回 16 kHz 单声道再喂给同一引擎；`t=0` 为开始向耳机写入音频的时刻（实际可闻时刻还有约 0.1s 输出缓冲延迟，未单独校正）。用于验证“系统播放声 → 抓音 → 识别”的端到端链路；只对中文做了真实环路。
- **final 完成延迟**：把每个 final 用去标点/小写文本的 `partial_ratio ≥ 50` 匹配到参考句；每个参考句取“最后匹配到的 final”的时间减去参考句结束时间；长句被拆成多个 final 时取最后一个。均值/中位/p95/min/max 都以参考句为单位。
- **首个可见延迟**：第一个 partial 时间 − 第一句参考起始时间。
- **准确率**：把全部 final 按顺序拼接，与参考全文比较；中文按字符 CER（去空白/标点，NFKC 小写），英文按词 WER（去标点、小写）。
- **稳定性指标**：final 段数、partial 更新次数、连续重复 final 数、归一化后的输出/参考长度比。
- **资源**：`busy_seconds` 为 `feed`/`finish` 调用累计耗时；`compute_rtf = busy / 音频时长`。CPU% 为运行期间进程 CPU 时间 / 墙钟时间 ×100（全核可超过 100%，这里是全进程平均）；RSS 为采样峰值；GPU 为 `nvidia-smi` 整卡占用采样（包含机器上其它进程）。

## 5. 实测结果

### 5.1 主表

| 语言 / 来源 | 引擎 | 准确率 | 首个可见延迟 | final 延迟均值 / 中位 / p95 / max | finals | partials | 计算 RTF | 峰值 RSS |
|---|---|---:|---:|---|---:|---:|---:|---:|
| 中文 / 模拟 | Whisper | **CER 4.6%** | **0.51s** | **0.92 / 0.91 / 0.95 / 1.01s** | 6 | 55 | 0.231 | 752 MB |
| 中文 / 真实环回 | Whisper | **CER 2.3%** | **0.56s** | **0.95 / 0.94 / 0.99 / 1.00s** | 6 | 53 | 0.231 | 772 MB |
| 英文 / 模拟 | Whisper | **WER 2.7%** | **0.53s** | **0.88 / 0.89 / 0.89 / 0.94s** | 5 | 40 | 0.214 | 749 MB |
| 中文 / 模拟 | sherpa multi2025 | CER 20.0% | 0.62s | 1.35 / 1.37 / 1.38 / 1.51s | 8 | 101 | 0.061 | 463 MB |
| 中文 / 真实环回 | sherpa multi2025 | CER 18.3% | 0.78s | 1.37 / 1.37 / 1.47 / 1.58s | 8 | 99 | 0.069 | 486 MB |
| 英文 / 模拟 | sherpa multi2025 | WER 13.7% | 0.62s | 1.32 / 1.32 / 1.32 / 1.62s | 5 | 75 | 0.065 | 460 MB |

淘汰候选（中文 / 模拟）：sherpa `bilingual2023` — CER **41.1%**，final 延迟均值 0.95s，8 finals / 101 partials，RTF 0.032，RSS 297 MB；输出含大量重复，不纳入推荐。

### 5.2 延迟

- **Whisper**：最终字幕平均在参考句结束后 **0.88–0.95s** 出现（真实环回 0.95s）；p95 ≤ 1.0s；首句后 0.51–0.56s 就有第一个 partial。
- **sherpa multi2025**：最终字幕平均 **1.32–1.37s**；p95 ≤ 1.47s；第一个 partial 在 0.62–0.78s。
- 两条路线都在建议目标内（稳定字幕 ≤3s、partial 理想 ≤1.5s）；Whisper 的 final 快约 0.4s，partial 首显略早。
- 实际字幕出现时间由 UI 决定：需要等事件到达 + 渲染；本轮未包含悬浮窗渲染延迟。真实环回的 `t=0` 还包含约 0.1s 播放缓冲误差。

### 5.3 准确率与典型错误

- **Whisper 中文**：
  - 模拟：CER 4.6%；真实环回：2.3%。整体文本正确、有标点。
  - 典型错误：`WASAPI loopback` → `WizApple Lookback`（模拟）/`WizAppi Lookback`（真实）；`Qt 6.10` → `QG6.10` / `QT6.10`；`更快地` → `更快的`；部分长句 final 缺标点。
  - 第一句被 VAD 切成 2 个 final（“大家好，欢迎来到今天的科技节目” / “今天我们要聊的是人工智能和实时字幕”），完成时间取第二个；这是预期的分段行为。
- **Whisper 英文**：WER 2.7%；基本正确（`real-time`、`privacy friendly` 等差异/标点不计或很小），没有明显漏词；个别 final 结尾缺句点。
- **sherpa multi2025 中文**：
  - 模拟 CER 20.0%，真实环回 18.3%。
  - 典型错误：开头幻觉“所以”；`OpenAI` 漏掉（“海发布…”）；`Qt 6.10` → `Q六十一零` / `QP六一零`；`Windows` → `温度上的` / `温州上的`；`它` → `他`；`WASAPI loopback` 完全未识别。输出无标点、全角/半角混用。
  - 句子被切得更碎（8 个 final；如“最近”单独成段）。
- **sherpa multi2025 英文**：WER 13.7%；全大写、无标点；`streams in` → `REAMS IN`；其余大部分词正确。
- **sherpa bilingual2023**：中文大量重复，CER 41.1%，淘汰。

### 5.4 稳定性 / 抖动

- 两条路线均未出现连续完全重复的 final；Whisper 输出长度比接近 1.0（中文 1.011/1.006，英文 1.000），sherpa 中文约 0.86–0.87（主因漏词）。
- partial 更新：Whisper 40–55 次（约 1 次/秒以内），sherpa 75–101 次（约 2 次/秒）；sherpa 的 intermediate 文本变化更频繁，实际悬浮窗上可能更容易出现跳字/闪动。Whisper 也有 progressive revision（例如最早出现“大家”，随后补全），后续 UI 需做节流/淡入或只显示稳定行。
- 单次运行约 35–49s；未做 10 分钟 soak、内存泄漏与长时间设备切换测试（阶段 C/E 验证）。

### 5.5 资源占用

| 项目 | Whisper | sherpa multi2025 |
|---|---|---|
| 模型加载 + warm-up | 1.75–2.03s + 0.61–0.66s | 2.73–2.80s + 0.01–0.03s |
| 计算 RTF（busy/音频） | 0.214–0.231 | 0.061–0.069 |
| 进程平均 CPU（全核百分比） | 1.6–2.1% | 9.0–9.2% |
| 进程峰值 RSS | 748–772 MB | 460–486 MB |
| GPU 显存 | 模型+预热增量约 **1.89 GB**；整卡运行期间 5.4–5.6 GB（含其它程序） | 无 GPU 计算；整卡 3.5–3.7 GB（其它程序） |

- 若机器没有可用的 WDDM/CUDA 环境，Whisper 的 `large-v3-turbo` 需要回退 CPU（本轮未测 CPU 下速度；预计明显慢于实时，可能需换较小模型或 sherpa 路线）。这是选择 Whisper 路线时需要接受的依赖风险。
- `1.89 GB` 的 Whisper 显存占用在 16GB 卡上与本地 Ollama 翻译模型共存问题：后续阶段需考虑 Ollama 空闲卸载或顺序使用；本轮未测试翻译并发。

### 5.6 多语言含义

- 用户要求识别与翻译目标都可切换，且计划不只中英（优先日语、韩语）。
- Whisper 是单一多语言模型：日/韩与中英使用同一模型（本轮未实测日/韩质量，仅依据模型能力）。
- sherpa multi2025 覆盖 ar/en/id/ja/ru/th/vi/zh，但没有韩语；若走 sherpa 且要支持韩语，需要额外切换/加载韩语模型，且中文/英文之外的准确率需分别验证。
- 因此从“多语言可扩展”角度，Whisper 路线也更简单；若最终选 sherpa，建议把日、韩作为后续独立模型验证项。

## 6. 推荐与决策

**推荐：阶段 C 以 Whisper 路线为默认引擎**（faster-whisper `large-v3-turbo`，GPU，Silero VAD 分段 + 滚动 partial）。

理由：
1. 本轮准确率明显更高：中文 CER 约 2–5%，英文 WER 2.7%，对比 sherpa 18–20% / 13.7%。
2. 稳定字幕更快：约 0.9s vs 1.3–1.4s；首个 partial 也更早（0.51–0.56s vs 0.62–0.78s）。
3. 输出有标点、断句更自然；sherpa 全大写无标点、更多碎片与幻觉。
4. 单一多语言模型更符合用户的多语言计划（含日语、韩语）。
5. 本机 RTX 5070 Ti 16GB 足够，模型加载约 2s；GPU 约 1.9GB 显存、进程约 0.75GB 内存可接受。

需要接受的代价：GPU 依赖、CUDA 运行库分发（打包阶段）、与 Ollama 翻译并存时显存需管理、纯 CPU 回退性能未验证。

**sherpa 路线的合理使用场景**：无可用 GPU、必须纯 CPU、或显存/功耗受限，并愿意接受较低准确率；也可在后续实现中作为 Whisper 不可用时的降级路径（需要额外接入工作）。若你希望本轮先以资源占用优先，也可选 sherpa；但请把上面的准确率差异纳入决定。

**后续可调优点（未在本轮实现）**：
- 为 Whisper 提供通用中文技术内容提示词或术语/热词机制，改善 `WASAPI loopback`、`Qt 6.10` 等专有名词（注意 prompt 也可能引入幻觉，需单独评估）。
- UI 侧对 partial 更新节流/合并；只对 final 做翻译；长句拆成适中字幕行。
- 真实噪声/音乐/会议素材、日语/韩语样音、10 分钟以上稳定性、Ollama 翻译并发的显存与延迟测试。

## 7. 待你决定

> 后续进展：用户已选择 **Whisper 路线**；阶段 C 已完成。以下保留为阶段 B 结束时的待决记录。

1. **阶段 C 默认引擎**：Whisper（推荐）还是 sherpa multi2025？（也可以选择“Whisper 默认 + 后续评估 sherpa 降级”。）
2. 是否接受阶段 B 的样本与结论仍属小规模（中英各一条 TTS）：阶段 C 是否先用更多真实场景素材补测再定最终默认值？
3. 多语言验收顺序：你已选日语、韩语优先；是否在阶段 C/D 先补日/韩样音验证？
4. 其余未变：UI/配色待你定；本地引擎翻译预留；Ollama 翻译在阶段 D；打包在阶段 F。

## 8. 复现

完整命令、依赖说明与注意事项见 [experiments/README.md](../experiments/README.md)。

简短版：

```powershell
powershell -ExecutionPolicy Bypass -File .\experiments\make_tts_samples.ps1
uv run python experiments/build_fixtures.py
uv run python experiments/download_models.py
uv run python experiments/capture_probe.py --list
uv run python experiments/run_engine.py --engine whisper --fixture zh --source sim
uv run python experiments/run_engine.py --engine sherpa --fixture zh --source sim --sherpa-model multi2025
uv run python experiments/run_engine.py --engine whisper --fixture zh --source live   # 只走耳机端点
uv run python experiments/run_engine.py --engine sherpa --fixture zh --source live --sherpa-model multi2025
uv run python experiments/evaluate.py
```

原始逐事件日志（每个 partial/final 的时间与文本）保存在 `data/runs/`；`summary.json` 是本报告数值的来源。
