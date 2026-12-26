# 语音首次加载慢的真正原因（KB-PERF-016）

> 日期：2026-11-17。用户反馈：**「模型每次第一次加载都特别慢，DSH 不会。」**
> 用户当时把 `idle_exit_seconds` 设为 60 秒，专门用来测试重载。

---

## 1. 答案先说

> ⚠️ **重要修正（2026-11-17，见 KB-PERF-022）**：本章的「1.86 s」只覆盖了
> **`start`（准备模型 + VAD + 开麦克风）**，**没有覆盖「第一次真正识别」**。
> 实测发现 `apply_hotwords()` 里有 `from funasr.utils... import`，
> 会触发 funasr 包 `__init__` 递归导入 → **torch**，
> 导致首次识别另需 **约 9.4 秒**、内存到 1.5 GB 量级。
> 该问题已修复（改按路径加载），修复后首次识别 **0.35 s**。
> 下文测量方法与结论在「start 阶段」范围内仍然有效。

**慢的不是模型，是 VAD。**

`VoicePipeline.start()` 原来无论选什么引擎，都要
`from funasr import AutoModel` 加载 FSMN-VAD 做停顿分段。而

| 导入项 | 耗时 |
|---|---|
| `import numpy` | 206 ms |
| `import sherpa_onnx` | 501 ms |
| `import sounddevice` | 378 ms |
| **`import funasr`（含 torch）** | **10 537 ms** |
| `import torch` 单独 | 2 412 ms |

**`import funasr` 要 10.5 秒。** 于是「SenseVoice 模型 1.4 秒就绪」
这个成果被完全抵消。

### 修复前后（真实 start 命令，含 VAD）

| 引擎 | 修复前 | 修复后 |
|---|---|---|
| **SenseVoice** | **11.75 s** | **1.86 s** |
| Paraformer-ONNX | 11.79 s | ~2.0 s |
| Paraformer+PyTorch | 11.49 s | 11.5 s（不变，它本来就要 torch） |

---

## 2. 为什么 DSH 不会

DSH 的语音 worker 是 **Node 子进程**，链路是：

```
Node 进程启动 (~50ms)
  → require('sherpa-onnx-node')      // 编译好的 .node binding
  → 加载 ONNX 模型 (~1.3s)
  → 起 HTTP server
```

**它从头到尾不 import torch、不 import funasr**，
Silero VAD 也在同一个 `sherpa-onnx` 运行时里。

实测对比（同一份 ONNX 模型）：

| | 导入 | 模型加载 | 合计 |
|---|---|---|---|
| Python (sherpa-onnx) | 35 ms | 1344 ms | **1.51 s** |
| Node (sherpa-onnx-node) | ~50 ms | 同一份模型，同样约 1.3 s | ~1.4 s |

**结论：模型加载那 1.3 秒两边都一样，绕不开。
差距全在「有没有把一个 10.5 秒的 funasr 拽进来」。**

---

## 3. 修法：ONNX 档改用 Silero VAD

`core/asr_vad.py` 把 sherpa-onnx 的 `VoiceActivityDetector`
包装成 FSMN-VAD 的调用形态（`generate()` 同名同参数），
这样 `feed()` 一行不用改。

```python
# qt_web/voice_pipeline.py::_build_vad
if self.backend in ('sensevoice', 'paraformer_onnx'):
    → Silero VAD（sherpa-onnx，无 torch）
else:
    → FSMN-VAD（funasr）   # 回退路径保留
```

**funasr 档仍用 FSMN-VAD**——那条链路本来就要 torch，换不换都一样慢，
没必要给它增加风险。

---

## 4. 途中踩的两个 bug（都真会导致丢字）

这两个不是测试问题，是**真实的丢字 bug**，必须记下来。

### 4.1 `seg.start` 是绝对索引，不能再加偏移

```python
# 错
start = int(seg.start) + self._fed
```

实测：3.41 秒音频（54560 采样）得到 `seg.start=2144, len=52128`，
`2144 + 52128 = 54272 ≤ 54560`——**不越界，说明 start 已经是绝对的**。

加了 `self._fed` 后区间整体右移，`_submit` 里
`min(end, self.window.end)` 被截断，剩下不足 3200 采样 →
`if len(audio) < 3200: return` → **整段被静默丢弃**。

### 4.2 延迟输出型 VAD 不能提前裁窗口

`feed()` 末尾原来无条件：

```python
retain = self.pending_start if self.pending_start is not None \
         else self.processed_samples - 32000
self.window.trim(max(0, retain))
```

**FSMN-VAD 是流式增量的**：说话一开始就给出起点，
`pending_start` 及时指向「还没识别的最早位置」，裁掉更早的安全。

**Silero VAD 是延迟输出的**：要等到检测到足够静音（整段结束）
才吐出完整段。在那之前 `pending_start` 一直是 `None`，
于是每块都按「只留最后 2 秒」裁——等段落真的到来，
它的起点音频**已经被裁掉**，提交给识别的是残缺音频。

**修法**：给延迟型 VAD 打标记，`feed()` 据此不做提前裁剪。

```python
class SileroVadAdapter:
    DELAYED_OUTPUT = True     # 告诉 feed() 别提前裁
```

代价：整轮音频留在内存（60 秒 × 16k × 4B ≈ 3.8 MB），可接受。

---

## 5. 验证

```powershell
py -3.14 tools\measure_coldstart.py            # 各依赖导入耗时
py -3.14 tools\measure_worker_boot2.py         # 三档冷启动
py -3.14 tools\measure_start_cost.py           # 真实 start（含 VAD）
py -3.14 tools\verify_idle_reload.py           # 闲置退出后重载
py -3.14 tools\verify_vad_e2e.py               # 端到端不丢字（7 段音频）
py -3.14 -m unittest tests.test_vad_selection -v   # 17 项守门
py -3.14 tools\reverse_check_vad.py            # 3 项反向验证
```

`verify_vad_e2e.py` 是最有说服力的一个：7 段真实/合成中文音频，
走完整 `feed()` 链路，**全部正确识别，零丢字**。

---

## 6. 关于 idle_exit 的取舍（用户实测场景）

用户把 `idle_exit_seconds` 设为 60 秒观察重载。实测：

| 引擎 | 首次冷启动 | 进程内再次 | 闲置 60s 被杀后重载 |
|---|---|---|---|
| Paraformer+PyTorch | 11.37 s | 0.02 s | **11.35 s** |
| SenseVoice | 1.86 s | 0.02 s | **1.76 s** |

**只要进程被 idle_exit 杀掉，就必须重新加载模型**——这个 1.3 秒
绕不开（DSH 也一样）。区别只在总成本：

- 11.35 s 明显疼 → 用户自然会调大 idle_exit；
- 1.76 s 基本无感 → 60 秒档位也能接受。

所以**根因是修复 VAD，不是调 idle_exit**。把 11 秒压到 1.8 秒之后，
「要不要常驻」这个问题的重要性大幅下降。

---

## 7. 测试素材的坑

Silero 是**专门针对语音训练的**模型。用 440 Hz 纯正弦测试时
`threshold=0.5` 下检出 **0 段**——一开始误以为是适配器坏了，
实际是**正弦不是语音**，VAD 判断正确。

调试到 `threshold=0.2` 才会勉强响应正弦，但那是错的方向。

**正确做法：用真实语音测。** 现已加守门测试
`test_music_tone_not_detected` 反向确认「纯音调不应被当成语音」。
