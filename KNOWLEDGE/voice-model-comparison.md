# 语音模型方案对比：DSH 语音输入 vs 本项目 ASR

> 域编号：`KB-ASR-013`。调研日期 **2026-11-16**。
> 本文回答一个问题：**DSH（DeepSeek-Harness）语音输入的模型方案，能不能接到本项目？**
>
> **性质声明**：第一节到第四节是**读过源码与文档后的事实陈述**；
> 第五节以后是**方案设计，未经本地实测**（实测计划见第九节）。
> 所有「会更快/更准」的判断都必须按 KB-GOT-005 的纪律实测后才能写进产品结论。

---

## 1. 结论先行

| 问题 | 答案 |
|---|---|
| DSH 用的什么模型？ | **SenseVoiceSmall ONNX（INT8）+ Silero VAD**，不是 Paraformer |
| 准确率高在哪？ | **不只是模型**；约一半来自 VAD/分段参数与录音整段策略 |
| 能接入本项目吗？ | **能**。sherpa-onnx 有官方 Python 包，本项目已装 onnxruntime |
| 最大障碍是什么？ | **热词能力会丢**（DSH 完全没有热词），而本项目 27 条材料牌号强依赖它 |
| 建议怎么做？ | **并存 + 分级**：SenseVoice 做快速档，Paraformer 保热词档，**热词层共用** |
| 改动量 | 新增约 350~450 行（`core/asr_sensevoice.py` + 配置 + UI 档位），`core/` 不改既有逻辑 |

**一句话**：模型可以照搬，但 DSH 那套「准」里有一半是**工程参数**，那部分比模型更便宜、更该先抄。

---

## 2. DSH 语音功能的完整技术栈（读源码得出）

### 2.1 五个包的分工

DSH 语音输入由一组 `@deepseek-ai/dsh-experimental-*` 包组成（版本均 `0.2.2-rc.3`）：

| 包 | 职责 |
|---|---|
| `dsh-experimental-speech-to-text` | Provider 注册表 `ctx.speechToText`，只做「选谁识别」，不含模型 |
| `dsh-experimental-speech-to-text-sensevoice` | **真正的识别实现**：SenseVoice ONNX + Silero VAD |
| `dsh-experimental-api-speech-to-text` | 浏览器 ↔ Host 的带认证传输 |
| `dsh-experimental-client-ui-voice-input` | 前端：录音、波形、麦克风选择、就绪状态 |
| `dsh-experimental-voice-input-bundle` | 把上面四个装在一起 |

**这个分层本身就是可抄的设计**：识别引擎是**可替换 Provider**，UI 与传输层不感知模型。

### 2.2 模型资产（`runtime/assets.json` 固定修订 + SHA-256）

| 资产 | 文件 | 体积 | 来源 |
|---|---|---|---|
| INT8 模型 | `model.int8.onnx` | **239,233,841 B（228 MB）** | sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17 |
| FP32 模型 | `model.onnx` | 937,617,178 B（894 MB） | 同上 |
| 词表 | `tokens.txt` | 315,894 B | 同上 |
| VAD | `silero_vad.onnx` | **1,807,522 B（1.7 MB）** | csukuangfj/vad |

- 固定到具体 commit（`2365bae…` / `fba88cd…`），下载后校验大小与 SHA-256。
- **支持 Hugging Face 与 HF-Mirror 双源**，用 HEAD 探测选快的那条，失败自动回退。
- 全部 sha256 见 `runtime/assets.json`，本项目可直接复用同一组校验值。

### 2.3 推理参数（`src/inference.ts`，逐条对照本项目的差异）

```js
featConfig:  { sampleRate: 16000, featureDim: 80 }
modelConfig: { senseVoice: { model, language: 'auto', useInverseTextNormalization: 1 },
               tokens, numThreads: 2, provider: 'cpu', debug: 0 }
Vad({ sileroVad: { model: vad, threshold: 0.5, minSilenceDuration: 0.5,
                   minSpeechDuration: 0.25, maxSpeechDuration: 30, windowSize: 512 },
      sampleRate: 16000, numThreads: 2 })
```

关键实现细节：

```js
// 每段独立建 stream，解码后取 text，多段用空格 join
const stream = recognizer.createStream()
stream.acceptWaveform({ sampleRate: 16000, samples: speech })
recognizer.decode(stream)
texts.push(recognizer.getResult(stream).text.trim())
```

**首字补偿**（与本项目 KB-ASR-003 同一问题的不同解法）：

```js
// Silero 冷启动时检测器迟报起点，把丢掉的起音从录音里补回来
const onsetPadding = Math.round(config.vadOnsetPaddingSeconds * 16000)   // 0.3 秒
const from = Math.max(0, segment.start - onsetPadding)
// 把 [from, segment.start) 这段重新拼到语音段前面
```

> ⚠️ **这是重要发现**：DSH 和本项目都在跟「VAD 起点偏晚吞首字」搏斗，
> 而且**独立地**收敛到同一个数字：**300 ms**。
> 本项目 `PREROLL_MS = 300`（`qt_web/voice_pipeline.py`），
> DSH `vadOnsetPaddingSeconds: 0.3`（`src/config.ts`）。
> 这不是巧合，它说明 300 ms 是这类 VAD 的硬件/算法级固有延迟，可以当作经验常数用。

### 2.4 后处理：DSH **几乎没有**

这是全篇最关键的一条。

```js
return { text: texts.filter(Boolean).join(' ').trim(), ... }
```

**全部后处理就这一行**。DSH 没有：

| 能力 | DSH | 本项目 |
|---|---|---|
| 标点恢复 | 无独立标点模型 | ✅ ct-punc（20.4 MB） |
| 逆文本规整 ITN | 仅靠模型内 `useInverseTextNormalization: 1` | 部分（Paraformer + ct-punc） |
| 热词 / 上下文注入 | ❌ **完全没有** | ✅ L1 文本层 + 个人词库学习 |
| 幻觉过滤 | ❌ 无（`minSpeechSeconds: 0.25` 让 VAD 兜底） | ✅ 6 条规则 |
| 空格/牌号合并 | ❌ 无 | ✅ `_clean_text` + `_SPACED_ALNUM_RE` |

**所以「DSH 准确率高」这件事必须拆开看**：
如果你觉得 DSH 识别得准，那多半是
**① 模型本身（SenseVoice 对中文长音频 CER 更低）+ ② 整段录音不切碎 + ③ Silero VAD × 30 秒长段**，
而**不是**因为后处理——DSH 的后处理比本项目薄得多。

反过来，本项目在**标点、热词、幻觉**上确实更强。**两边各有短板，是互补而非替代关系。**

### 2.5 传输与生命周期（值得抄的工程约束）

| 机制 | DSH 做法 | 本项目现状 |
|---|---|---|
| 进程模型 | 托管 Node 子进程，**串行**推理 | Python 子进程，串行识别线程 |
| 通信 | 本地回环 HTTP + Bearer token（32 字节随机，`timingSafeEqual` 比较） | **stdin/stdout 逐行 JSON** |
| 空闲回收 | `idleTimeoutMs: 300000`（5 分钟）后杀进程 | `asr.idle_exit_seconds: 300` |
| 音频上限 | `maxAudioBytes: 4 MB` | 无显式上限 |
| 超时 | 准备 3600 s / 推理 120 s 分级 | 无显式超时 |
| 取消 | 终止工作进程并等进程组退出 | 会话编号丢弃迟到结果 |
| 录音前校验 | WAV 头 + 长度校验，失败**不污染已加载进程** | 无 |

> **本项目不需要抄 HTTP 传输层**。stdin/stdout 逐行 JSON 更简单、无端口占用与认证问题，
> 而且已经稳定（见 KB-ASR-001）。**要抄的是「音频上限 / 分级超时 / 输入校验不污染进程」这三条纪律。**

### 2.6 前端录音（`src/client/audio.ts`）

```js
getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true,
                        deviceId: { exact: deviceId } }, video: false })
// → MediaRecorder → decodeAudioData → OfflineAudioContext(1, N, 16000) 重采样
// → encodeWave() 生成 16k 单声道 PCM16 WAV
```

- 浏览器原生重采样到 16 kHz，**录音整段一次提交**，不做流式。
- 设备断开/页面隐藏/失去焦点都会取消录音并释放轨道。
- `deviceId: { exact }` —— **明确指定设备时不静默回退**，与本项目 KB-ASR-011 的取舍一致。

---

## 3. 逐项对比总表

### 3.1 模型与推理

| 维度 | 本项目（现状） | DSH | 谁更好 |
|---|---|---|---|
| 模型 | Paraformer-Large（225.1 M 参数） | SenseVoiceSmall ONNX INT8 | DSH 更快、中文 CER 更低 |
| 原权重体积 | **859 MB**（`model.pt`） | 228 MB（INT8） / 894 MB（FP32） | DSH |
| 运行时 | FunASR + PyTorch 2.15（CPU） | sherpa-onnx 1.13.8 + ONNX Runtime | **DSH 明显轻** |
| 实测内存 | **1.7~2 GB 常驻**（KB-PERF-004） | README 称「INT8 约 239 MB 磁盘」，内存未公布 | DSH（推测） |
| 推理耗时 | 0.07~0.18 s / 4~15 s 音频（KB-ASR-008） | README：CPU 约 **17.2× 实时** | 接近 |
| 解码方式 | CIF（需 `us_cif_peak` 那套，坑多） | CTC 贪心（极简） | DSH |
| 中英混读 | 需 `@@` 合并（已处理） | `▁` 前缀转空格 | 持平 |
| 中文路径坑 | ❌ 无（Paraformer 不用 BPE） | ✅ 有（sentencepiece 路径问题） | **本项目** |

> **体积对照的真相**：本项目 859 MB FP32 vs DSH 228 MB INT8。
> 本项目**自己实测过** Quantize 到 INT8 是 234.1 MB（KB-ASR-008 §8.1），
> 所以「DSH 更小」本质是**INT8 量化的功劳，不是模型的功劳**。
> 真正的差异在于：**本项目量化需要自己重写 FBank+CIF+后处理全链路，DSH 用 sherpa-onnx 免掉了这些。**

### 3.2 分段与 VAD

| 维度 | 本项目 | DSH | 评注 |
|---|---|---|---|
| VAD 模型 | FSMN-VAD（1.7 MB） | Silero VAD ONNX（1.7 MB） | 体积巧合相同 |
| 分段粒度 | 800 ms 静音即切段，**边录边识别** | **整段录音**后统一切 | 本项目交互更即时 |
| 最长短语音 | 无显式（VAD 决定） | `minSpeechSeconds: 0.25` | DSH 有下限，抑制碎段 |
| 单段上限 | 无（30 s 强制切） | `maxSpeechDuration: 30` | 一致 |
| 首字补偿 | `PREROLL_MS = 300` | `vadOnsetPaddingSeconds = 0.3` | **两边都是 300 ms** |
| 识别模式 | `manual` / `realtime` / `auto` 三档 | 只有「录完再转」一档 | **本项目丰富得多** |
| 长段策略 | 超 30 s 强制切但**不结束整轮** | 30 s 硬上限 | 本项目更适合长发言 |

> **DSH 的 `realtime` 缺失，其实是它「准」的一个隐藏原因**：
> 不分段就没有「切在半句上」导致的上下文丢失。本项目 `realtime` 模式为了即时性牺牲了一点准确率，
> 这是**有意识的取舍**，不是缺陷。`manual` / `auto` 模式已经接近 DSH 的整段策略。

### 3.3 后处理（本项目全面领先）

| 能力 | 本项目 | DSH | 结论 |
|---|---|---|---|
| 标点恢复 | ct-punc 外挂模型 | ❌ 无 | **本项目明显更好** |
| 热词（模糊拼音） | ✅ 阈值 0.80，实测 26/26 召回 | ❌ 无 | **本项目独有的核心资产** |
| 热词（显式映射） | ✅ `欧拉玛=Ollama` | ❌ 无 | 同上 |
| 个人词库学习 | ✅ 候选池 + 用户确认 | ❌ 无 | 同上 |
| 牌号合并 | ✅ `T P 1` → `TP1` | ❌ 无 | 同上 |
| 幻觉过滤 | ✅ 6 条规则 + `active_ms` | ❌ 无 | **本项目明显更好** |
| 英文 `@@`/`▁` 合并 | ✅ | 部分（`▁`→空格） | 持平 |
| ITN 数字规整 | ct-punc 部分覆盖 | 模型内开关 | DSH 略好 |

**这张表是本报告的答案核心**：
**如果照着 DSH 抄，你会丢掉标点、热词、幻觉过滤这三块。**
而热词里那 27 条材料牌号（`TP1`、`QSn6.5-0.1`、`BFe10-1-1`）是**业务刚需**，
`config.yaml` 里那 300+ 条词表就是为此存在的。

### 3.4 工程健壮性

| 维度 | 本项目 | DSH |
|---|---|---|
| 休眠唤醒恢复 | ✅ 三层防护（KB-ASR-012），含 `WM_POWERBROADCAST` | ❌ 无对应机制（浏览器侧靠 OS 重连） |
| 麦克风选择 | ✅ 只列在线设备（Core Audio `GetState`） | ✅ 浏览器 `deviceId` + 可靠性处理 |
| 麦克风底噪自检 | ✅ 5 秒 < -60 dBFS 报可操作错误 | ❌ 无 |
| 缓冲溢出保护 | ✅ 主动停止，避免丢字 | 有界队列 + `maxPending: 4` |
| 音频大小上限 | ❌ 无 | ✅ 4 MB |
| 分级超时 | ❌ 无 | ✅ 准备/推理分开 |
| 输入校验 | ❌ 无（坏输入会进推理） | ✅ WAV 头校验，失败不污染进程 |
| 离线可用 | ✅ 完全离线 | ✅ 完全离线（模型首次需下载） |

---

## 4. 为什么 DSH 的识别「感觉更准」——四个真实来源

按贡献大小排序，**只有第一条与模型有关**：

1. **模型世代（SenseVoice vs Paraformer）**
   官方 benchmark 中文长音频 CER：SenseVoice-Small **7.81%** vs Paraformer-Large **10.18%**
   （KB-ASR-007 §9.4 已记录此数据，来源 FunASR 官方）。这是实打实的差距。

2. **整段录音、不做流式切分**
   DSH 录完整段再切，每段都由 Silero 完整判过；本项目 `realtime` 模式边录边出字，
   切点误差会直接变成漏字。**这一条用户感知极强。**

3. **Silero VAD 与 SenseVoice 同源生态**
   sherpa-onnx 里两者是配套验证过的组合，`minSpeechDuration: 0.25` 天然抑制碎段与幻觉。
   本项目 FSMN-VAD 与 Paraformer 是 FunASR 组合，也是配套的——**这条其实持平**。

4. **使用场景差异**
   DSH 是「说一句话，转成文字填到输入框」；本项目是「长时间连续听写」。
   短语音场景本身错误率就低。**这一条被严重低估。**

> ⚠️ 第 4 条特别值得你自己验证：**如果你觉得 DSH 准，是否主要因为你说的是短句？**
> 建议实测时用**同一批音频、同一批句子**（`tests/data/asr_zh_a.wav` / `asr_zh_b.wav` 已有），
> 否则对比没有意义。

---

## 5. 能接入本项目吗：技术可行性

### 5.1 关键前提：sherpa-onnx 有官方 Python 包 ✅

```powershell
py -3.14 -m pip index versions sherpa-onnx
# Available versions: 2.0.1, 2.0.0, 1.13.8, ... （1.13.8 与 DSH 同版本）
```

**这条决定了整个方案的性质**：DSH 的推理逻辑可以**几乎逐行翻译成 Python**，
不需要自己实现 FBank / LFR / CMVN / CIF / 词表还原（那正是 KB-ASR-008 里最贵的部分）。

对照 KB-ASR-008 §8.2 的痛苦：

> 「要走 ONNX 路线，必须自己补三样：FBank+LFR+CMVN 特征提取、CIF 后处理、词表还原。」

**sherpa-onnx 把这三种全部封装好了。** DSH 的 `inference.ts` 之所以只有 100 行，
原因就在这里——它站在 sherpa-onnx 之上，而不是直接怼 ONNX。

### 5.2 环境体检（本机实测）

| 项 | 状态 |
|---|---|
| Python | 3.14 |
| `onnxruntime` | ✅ 1.24.1 已装 |
| `funasr` | ✅ 1.4.19 已装 |
| `torch` | ✅ 2.15.0+cpu 已装 |
| `pypinyin` + `rapidfuzz` | ✅ 已装（热词依赖可用） |
| `sherpa-onnx` | ❌ 未装，`pip install sherpa-onnx==1.13.8` 即可 |
| SenseVoice 模型 | ❌ 本地没有，需下载 228 MB + 1.7 MB VAD + 0.3 MB 词表 |

**依赖冲突风险评估：低。**
sherpa-onnx 自带 ONNX Runtime 绑定，与 `onnxruntime` 1.24.1 是两个独立包，
不共享 `.dll`，不会互相覆盖。唯一要注意的是**打包时要保证它的原生 `.pyd`/`.dll` 被 PyInstaller 收进去**。

### 5.3 许可证

| 组件 | 许可 | 对 GPL v3 项目的影响 |
|---|---|---|
| DSH 语音包源码 | **MIT** | ✅ 兼容，可自由参考与移植（保留版权声明） |
| sherpa-onnx | Apache-2.0 | ✅ 兼容 |
| SenseVoiceSmall 权重 | 需在使用前确认 ModelScope/HF 上的具体条款 | ⚠️ **待确认**（社区普遍作为模型使用，但发布前应核对） |
| Silero VAD | MIT（onnx 权重见 csukuangfj/vad 仓库） | ⚠️ 待核对 |

> ⚠️ **注意**：本项目是 **GPL v3**。MIT/Apache-2.0 组件可以并入 GPL v3 项目（单向兼容），
> 但**移植 DSH 代码时必须保留其 MIT 版权声明**，并在 `KNOWLEDGE/` 中注明来源。
> 模型权重是**数据而非代码**，通常不受 copyleft 约束，但商业发布前应单独确认条款。

---

## 6. 会丢什么：把风险说透

如果**直接用 SenseVoice 替换 Paraformer**，会丢三样东西：

| 丢失项 | 严重度 | 说明 |
|---|---|---|
| **热词纠错** | 🔴 **高** | 300+ 条词表、27 条材料牌号、个人词库学习全部失效。业务刚需 |
| **标点恢复** | 🟠 中 | ct-punc 是 Paraformer 配套的，SenseVoice 侧需另配或依赖 ITN |
| **幻觉过滤** | 🟠 中 | 本项目的 6 条规则**是可以复用的**，不属于模型绑定 |

**但第一项有解**：`core/hotwords.py` 是**纯文本层**实现（拼音 + rapidfuzz），
**与模型完全解耦**——它只吃字符串，不碰权重。见 KB-ASR-010：

> 「只作用于**已清理过的纯文本**，不碰模型、不换权重、不增加推理耗时。」

**所以唯一真正绑定的只有标点。** 这意味着**热词层可以共用，不需要重写**。

---

## 7. 推荐方案：并存 + 分级（不是替换）

### 7.1 为什么不替换

| 理由 | 依据 |
|---|---|
| 热词是刚需，替换等于砍功能 | `config.yaml` 300+ 条词表 |
| 两个模型体积都不小，但**磁盘够用**（本地已有 867 MB + 20 MB） | 实测 |
| SenseVoice 失败时**必须有兜底**，否则识别不可用 | 稳定性纪律 |
| 两种场景取向不同：短句听写 vs 长文口述 | §4 第 4 条 |

### 7.2 方案结构

```
                     ┌──────────────────────────────────┐
  麦克风 → LiveCapture│  qt_web/voice_pipeline.py         │
                     │  ├─ FSMN-VAD 分段（保持不变）       │
                     │  └─ 按配置选识别器                  │
                     └──────────────┬───────────────────┘
                                    │
              ┌─────────────────────┴─────────────────────┐
              ▼                                           ▼
   ┌──────────────────────┐                  ┌────────────────────────┐
   │ 现有：Paraformer      │                  │ 新增：SenseVoice       │
   │ FunASR + PyTorch      │                  │ sherpa-onnx + ORT      │
   │ ✅ 热词 ✅ 标点        │                  │ ✅ 快 ✅ 省内存         │
   │ 🐢 1.7~2 GB 内存      │                  │ ❌ 无热词（需外挂）     │
   └──────────────────────┘                  └────────────────────────┘
                                    │
                                    ▼
                    ┌──────────────────────────────────┐
                    │ 共用后处理（core/ 不变）           │
                    │ _clean_text → apply_hotwords     │
                    │ → filter_hallucination           │
                    └──────────────────────────────────┘
```

**关键点：后处理层完全不动。** 这是本方案改动量小的根本原因。

### 7.3 两档定位

| 档位 | 模型 | 适用 | 取舍 |
|---|---|---|---|
| **快速档**（新增） | SenseVoice INT8 | 短句听写、内存紧张、旧机器 | 无标点（或 ITN 自带），热词靠文本层 |
| **精度档**（现状，保留默认） | Paraformer-Large | 长文口述、依赖标点与牌号 | 内存高，靠闲置退进程缓解 |

### 7.4 改动清单（估算）

| 文件 | 改动 | 行数估算 |
|---|---|---|
| `core/asr_sensevoice.py` | **新增**。封装 sherpa-onnx Recognizer + VAD + 模型准备 | ~200 |
| `core/asr_service.py` | 新增 `switch_model` 分支指向新后端（**最小兼容修改**） | ~20 |
| `qt_web/voice_pipeline.py` | `_recognize()` 里按档位分派；共用后处理 | ~15 |
| `qt_web/asr_models.py` | 注册 sensevoice 档位与本地目录探测 | ~30 |
| `qt_web/web/js/pages/voice.js` | 档位下拉 | ~10 |
| `config.yaml` / `defaults.yaml` | `asr.engine` + `asr.sensevoice_model_dir` | ~5 |
| `requirements.txt` | `sherpa-onnx==1.13.8` | ~1 |
| `tools/download_asr_models.py` | 下载 + SHA-256 校验 SenseVoice 三件套 | ~60 |
| `build_web.py` 打包 | 收 sherpa-onnx 原生库 | ~10 |
| **测试** | `tests/test_sensevoice_backend.py` + 反向验证 | ~120 |
| **合计** | | **≈ 470 行** |

**`core/` 的既有逻辑零改动**，符合 AGENTS.md「`core/` 只做最小兼容修改，不重构」。

---

## 8. 分阶段实施建议

| 阶段 | 内容 | 价值 | 风险 |
|---|---|---|---|
| **P0** | **先抄参数，不抄模型**：`minSpeechSeconds=0.25` 等效下限、音频 4 MB 上限、输入校验、分级超时 | 低成本提升，无新依赖 | 极低 |
| **P1** | 实测对比：同一批音频跑两模型，量化 CER/速度/内存 | **用数据回答「到底准多少」** | 低（纯测量） |
| **P2** | 接入 SenseVoice 作为**可选第二档**，后处理共用 | 内存与速度收益 | 中（新依赖 + 打包） |
| **P3** | 按实测结果决定默认档位 | — | — |

> **强烈建议先做 P1 再做 P2**。如果不实测就直接替换模型，等于用一个**未验证的假设**
> 换掉一个**已验证的资产**（热词 26/26 召回是实测过的）。
> 这也符合 AGENTS.md 的验证纪律。

### P0 的具体收益（不需要装任何东西）

| 措施 | 现状 | 建议值 | 依据 |
|---|---|---|---|
| 碎段下限 | 无 | 有声 < 250 ms 的段不送识别 | DSH `minSpeechSeconds: 0.25` |
| 音频上限 | 无 | 单次录音 ≤ 4 MB（约 2 分钟 @16k/16bit） | DSH `maxAudioBytes` |
| 推理超时 | 无 | 120 s 无结果视为失败并回收 | DSH `inferenceTimeoutMs` |
| 输入校验 | 无 | 长度/采样率校验先行，失败不影响已加载模型 | DSH `validateInput` |

> ⚠️ P0 的「碎段下限」**必须做反向验证**：把阈值改回 0 后，对应的守门测试必须失败。
> 并且要注意——它可能**误杀单字应答**（「好」「嗯」）。这需要实测确认，
> 与本项目「单字幻觉刻意不处理」（KB-ASR-004）是同一类权衡。

---

## 9. 实测计划（P1 具体怎么跑）

复用项目现有工具，不新起炉灶：

```powershell
# 1. 现有 Paraformer 基线（已有脚本）
py -3.14 tools/compare_onnx_native.py

# 2. 新增 SenseVoice 端到端
py -3.14 tools/verify_sensevoice_onnx.py

# 3. 对照语料：用 tests/data/asr_zh_a.wav / asr_zh_b.wav + 项目真实口述
```

**必测指标**（缺一不可）：

| 指标 | 怎么量 |
|---|---|
| 字准率 / CER | 同一批 20+ 句，人工转写做参考 |
| 热词召回 | 现有 27 条牌号，说一遍看命中多少（**这是决定成败的指标**） |
| 标点正确率 | 有无标点、位置是否合理 |
| 单段推理耗时 | 秒 |
| 峰值内存 | 任务管理器或 `psutil` |
| **首字丢失率** | 这决定 300 ms 预滚够不够 |

**判定门槛**（建议，可调）：

- SenseVoice 若要成为**默认档**：热词召回 ≥ Paraformer 的 90%，且 CER 不劣于 Paraformer。
- 若热词召回显著下降 → SenseVoice **只能做快速档**，默认档保持 Paraformer。

---

## 10. 风险与坑（预判，待实测确认）

| # | 风险 | 应对 |
|---|---|---|
| 1 | **热词召回下降** | 热词层是文本层，理论上持平；但 `_clean_text` 的牌号正则依赖 Paraformer 的「T P 1」输出形态，SenseVoice 输出形态不同，**需重新验证** |
| 2 | sherpa-onnx 打包体积/原生库缺失 | `build_web.py` 25 项自检里加一项；先验证 PyInstaller hook |
| 3 | 中文路径 | SenseVoice 的 sentencepiece 问题本项目已解决（`_ascii_bpe_path`）；sherpa-onnx 的 ONNX 加载是否同样受影响**待验证** |
| 4 | 冷启动耗时 | 本项目实测 FunASR 11~14 s（KB-ASR-006）；SenseVoice ONNX 应显著更快，**待测** |
| 5 | 双模型同时常驻内存 | **必须保证同时只加载一个**，切换即释放 |
| 6 | GPL 合规 | 保留 DSH MIT 声明，注明来源 |

---

## 11. 引用与出处

**DSH 侧（本机安装版 `0.2.2-rc.3`，源码在 `E:\DeepSeek_Harness\resources\app.asar` 内）**：

| 事实 | 文件 |
|---|---|
| 模型/SHA-256/双源 URL | `dsh-experimental-speech-to-text-sensevoice/runtime/assets.json` |
| 推理参数与首字补偿 | `.../src/inference.ts` |
| 配置默认值 | `.../src/config.ts` |
| 模型准备与校验 | `.../src/runtime.ts` |
| 回环 HTTP + token | `.../src/process-server.ts` |
| 前端录音与重采样 | `dsh-experimental-client-ui-voice-input/src/client/audio.ts` |
| 许可证（MIT） | `.../LICENSE` |

**本项目侧**：

- `KNOWLEDGE/asr.md`（KB-ASR-001~012）
- `core/asr_service.py`、`core/hotwords.py`
- `qt_web/voice_pipeline.py`

**外部数据**：SenseVoice / Paraformer CER 数据来自 FunASR 官方 benchmark，
已记录于 `KNOWLEDGE/asr.md` §9.4，**属外部口径，非本地实测**。

---

## 12. 一句话总结

> **DSH 的「准」= SenseVoice 模型（可抄）+ 整段录音策略（值得抄）+ 几乎没有后处理（不该抄）。**
>
> **本项目真正的资产是后处理层**（热词、标点、幻觉过滤、牌号合并），那部分比模型更值钱。
> 正确做法是**把 DSH 的模型接入为第二档，后处理层共用**，
> 而且**先做 P0 参数对齐 + P1 实测，再决定默认档位**。
