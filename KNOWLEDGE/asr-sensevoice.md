# SenseVoice 接入实施记录（KB-ASR-015 / KB-ASR-016）

> 日期：**2026-11-16/17**。配套 `voice-model-comparison.md`（KB-ASR-013，方案评估）。
> 本文记录**已实施**的内容与**本机实测数据**。

---

## 1. 已完成

| 项 | 状态 | 位置 |
|---|---|---|
| SenseVoice INT8 模型 | ✅ 已就位（230 MB） | `模型/语音/sensevoice-onnx/` |
| sherpa-onnx 运行时 | ✅ 1.13.8 | `requirements.txt` |
| 识别器封装 | ✅ | `core/asr_sensevoice.py` |
| 模型定位（不重复下载） | ✅ | `core/asr_model_locator.py` |
| 流水线双后端分派 | ✅ | `qt_web/voice_pipeline.py` |
| 配置项与校验 | ✅ | `core/config_manager.py`、`defaults.yaml` |
| UI 引擎选择 | ✅ | `qt_web/web/js/pages/voice.js` |
| 状态下发 | ✅ | `qt_web/api.py`（`backend_engine` / `sensevoice_ready`） |
| 守门测试（10 项） | ✅ | `tests/test_sensevoice_backend.py` |
| 反向验证（4 项） | ✅ | `tools/reverse_check_sensevoice.py` |

---

## 2. 本机实测数据（2026-11-16，CPU）

### 2.1 加载与推理

| 指标 | Paraformer-Large | SenseVoice INT8 | 倍数 |
|---|---|---|---|
| 模型体积 | 859 MB（`model.pt`） | **230 MB** | 3.7× 小 |
| **加载耗时** | **13.9 s** | **1.5 s** | **9.3× 快** |
| 推理（3.46 s 音频） | 0.745 s（5×） | 0.211 s（16×） | 约 2× |
| 推理（3.41 s 音频） | 0.357 s（10×） | 0.159 s（21×） | 约 2× |

> **加载耗时是本次最大的实际收益。**
> 此前 Paraformer 冷启动 11~14 s 是用户可感知的痛点（KB-ASR-006），
> 也是「闲置退出」必须折中的原因——退出省内存，但回来要等 14 秒。
> SenseVoice 把这笔账直接抹掉了：1.5 秒，退出后再回来几乎无感。

### 2.2 识别结果一致性

| 用例 | Paraformer | SenseVoice | 结论 |
|---|---|---|---|
| asr_zh_a.wav | 你好，今天天气很不错。 | 你好，今天天气很不错。 | 一致 |
| asr_zh_b.wav | 打开设置页面并保存配置。 | 打开设置页面并保存配置。 | 一致 |

**两者都自带标点**。SenseVoice 靠 `use_itn=True` 的逆文本规整直接产出标点，
**不需要**外挂 ct-punc——这修正了 KB-ASR-009 §8.10 里
「ONNX 侧没有标点」的判断：那是**裸 ONNX 链路**的结论，
走 sherpa-onnx 的 `use_itn` 就有标点。

> ⚠️ **这两条样例是合成语音，只有 2 句，不足以给准确率下结论。**
> 准确率对比必须用真实录音 + 人工转写，见 §5。

---

## 3. 关键实现决策（附理由）

### 3.1 模型不再重复下载（KB-ASR-016）

**用户的原始质疑**：「我用着的软件里不是已经有这个模型了吗？」

**事实**：DSH 把同一份 `sensevoice-onnx` 下载在自己私有的用户目录
（`%USERPROFILE%\.dsh\speech-to-text\sensevoice\models\`），本项目按约定放在
`模型/语音/`，两者不共享搜索路径，但**资产完全相同**
（固定修订 + SHA-256 校验一致）。

**做法**（按用户要求：直接复制，不用引用）：

```
tools/download_sensevoice.py 的获取顺序：
  1. 目标目录已完整 → 什么都不做
  2. 本机有别的软件下好的同款副本 → 复制（仍做 SHA-256 校验）
  3. 都没有 → 默认**不联网**，提示加 --allow-download
```

**为什么不引用**：引用会让本项目依赖 DSH 的目录，用户一旦在 DSH 里
清理语音模型，本项目就失效。复制后模型随项目走，可备份、可迁移。

运行期 `resolve_sources()` **只认本项目目录与显式配置**
（守门测试 `test_resolve_is_not_hardcoded_to_dsh` 守着这一条）。

### 3.2 后处理两条链路完全共用

`sherpa-onnx` 只会把音频变成文字。**热词、幻觉过滤、牌号空格合并
这三项本项目资产在两条链路上必须一致生效**，否则切引擎会悄悄丢功能。

实现：`VoicePipeline._transcribe()` 是唯一入口，顺序固定为

```
原始文字 → _clean_text → apply_hotwords → filter_hallucination
```

顺序不可换（KB-ASR-010 坑 1：先纠错则热词全部漏掉）。
守门测试 `test_postprocess_order_clean_then_hotword_then_filter` 守住它。

### 3.3 引擎开关与模型选择分离

- `asr.backend_engine`：`funasr`（默认）| `sensevoice`
- `asr.local_model`：原有 Paraformer 模型 id，**不受引擎开关影响**

切回 `funasr` 时仍记得用户原先选的模型。

### 3.4 缺模型时**不静默降级**

`sensevoice` 选了但模型缺失 → 抛可操作的错误（含下载命令），
绝不在用户不知情时偷偷跑回 Paraformer。

### 3.5 模型常驻复用（KB-ASR-017）

**踩过的坑**：初版 `_prepare_sensevoice()` 每次调用都新建
`SenseVoiceRecognizer`，导致「已加载就复用」永远失效 →
用户反馈「每次点麦克风都重新加载一次」。

**修法**：缓存 + 参数指纹挂在 `VoicePipeline` 上：

```python
key = (sources['model'], sources['tokens'], language, use_itn, threads)
if self.sv is not None and self._sv_key == key and self.sv.is_loaded():
    return                                   # 复用
self.sv = SenseVoiceRecognizer(...); self._sv_key = key
```

指纹必须含语言/ITN/线程：只比路径会导致「改了语言仍按旧语言识别」。

**实测**（连续点 5 次麦克风）：第 1 次 1366 ms 加载，第 2~5 次 **0.2~0.5 ms** 复用，
native 构造次数 1（修复前 5）。

生命周期确认：`VoicePipeline` 在 `voice_worker.py` 的 `main()` 里
**只创建一次**（循环外），所以缓存能跨录音、跨多次 `start` 存活。

---

## 4. sherpa-onnx Python API 的三个坑

Node 版和 Python 版 API 不一样，照抄 DSH 的 TypeScript 会全部失败。

| 坑 | Node 版（DSH） | Python 版（本项目） |
|---|---|---|
| 构建识别器 | `new OfflineRecognizer(config)` | **`OfflineRecognizer.from_sense_voice(...)`** 工厂方法 |
| VAD 类名 | `Vad` | **`VoiceActivityDetector`** |
| VAD 构造 | `new Vad(config, seconds)` | `VoiceActivityDetector(config, buffer_size_in_seconds=...)` |

报错原文：`OfflineRecognizer() takes no arguments` —— 说明是 pybind11
工厂模式，不是构造配置对象。

**其它要点**：
- `stream.accept_waveform(rate, samples)` 接受 float32 numpy 数组；
- `stream.result.text` 取文字（`stream.result` 是对象，不是字符串）；
- VAD 逐段取用：`vad.front.samples` → `vad.pop()`，配 `vad.empty()`。

---

## 5. 下一步：准确率还需要真实验证

**当前没有准确率结论**，只有速度与一致性结论。要下结论必须：

```powershell
# 准备参考文本（真实录音 + 人工转写）
# refs.json: {"D:/录音/1.wav": "今天天气不错", ...}
py -3.14 tools/compare_asr_engines.py --manifest refs.json
```

**判定门槛**（沿用 KB-ASR-013 §9）：

- 热词召回（27 条材料牌号）≥ Paraformer 的 90%
- CER 不劣于 Paraformer

**达标的收益**：把 SenseVoice 设为默认档后，
- 启动/闲置恢复从 14 秒降到 1.5 秒；
- 内存从 1.7~2 GB 降到约 230 MB 权重 + ONNX Runtime 开销。

**未达标则**：SenseVoice 只做「轻量档」，默认仍是 Paraformer。

---

## 6. 测试与复现

```powershell
# 守门测试（10 项）
py -3.14 -m unittest tests.test_sensevoice_backend -v

# 反向验证：回退修复后测试必须失败（4 项）
py -3.14 tools\reverse_check_sensevoice.py

# 端到端（真实模型 + 真实流水线）
py -3.14 tools\verify_sensevoice.py
py -3.14 tools\smoke_voice_pipeline_sensevoice.py

# 两引擎对照
py -3.14 tools\compare_asr_engines.py

# 模型状态（不联网）
py -3.14 tools\download_sensevoice.py --check
```

---

## 7. 体积与打包注意

| 项 | 体积 |
|---|---|
| `model.int8.onnx` | 228.2 MB |
| `tokens.txt` | 0.3 MB |
| `silero_vad.onnx` | 1.7 MB |
| `sherpa-onnx` + `sherpa-onnx-core` wheel | 约 17 MB |
| **合计新增** | **约 247 MB** |

- 模型按 KB-GOT-012 **外置**，不进安装包、不入库（`.gitignore` 已覆盖 `模型/语音/*/`）。
- `sherpa-onnx` 的原生 `.pyd`/`.dll` 需要 PyInstaller 收进去；
  打包后必须跑 `py -3.14 build_web.py` 自检，并实机验证「切到 SenseVoice 能识别」。
- **不要**同时常驻两个后端：切换引擎时 `unload()` 会先放掉旧的。

---

## 8. 引用

- 方案评估与逐项对比：`voice-model-comparison.md`（KB-ASR-013）
- DSH 源码：`@deepseek-ai/dsh-experimental-speech-to-text-sensevoice` 0.2.2-rc.3
- sherpa-onnx：1.13.8，Apache-2.0
- 模型：`csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17` @ `2365bae`
