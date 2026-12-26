# 内存优化：移植 DSH worker 的资源纪律（KB-ASR-020）

> 日期：2026-11-17。用户诉求：**「内存优化很重要，DSH 使用的方法直接挪过来用」**。

---

## 1. 先量后改：实测数据

改之前先测，避免拍脑袋优化。

### 1.1 两个引擎的真实占用

`py -3.14 tools/measure_memory.py --engine both`

| 引擎 | 加载 | 加载后 RSS | 相对基线 |
|---|---|---|---|
| **SenseVoice INT8** | **1.51 s** | **334 MB** | +315 MB |
| Paraformer-Large | 11.95 s | **2261 MB** | +2243 MB |

**差距 6.8 倍内存、7.9 倍加载时间**——这是「换引擎」带来的，
不是任何调参能做到的。

### 1.2 有没有泄漏？

`py -3.14 tools/measure_stability.py -n 30`

```
模型已加载，RSS=336 MB
第 6/12/18/24/30 次  RSS=346.7 MB  堆=0.00 MB   ← 全程不变
30 次识别耗时 4.82 s（平均 161 ms/次）
RSS 增长: +0.1 MB
Python 堆增长: +0.00 MB
```

**结论：没有泄漏。** 常驻进程反复识别是稳定的，
所以优化重点不是「修泄漏」，而是「补 DSH 的资源纪律」。

### 1.3 线程数是不是内存杠杆？——不是

`py -3.14 tools/measure_threads.py`

| 线程 | 加载 | 加载后 RSS | 跑完 RSS | 单次推理 |
|---|---|---|---|---|
| 1 | 1.40 s | 337 MB | 346 MB | 224 ms |
| 2 | 1.43 s | 337 MB | 346 MB | 135 ms |
| 4 | 1.40 s | 337 MB | 347 MB | 96 ms |

**线程数对内存几乎无影响（346→347 MB），对速度影响明显（224→96 ms）。**

> 这条很重要：**DSH 的 `threads: 2` 不是内存优化，是保守取值**。
> 不能照抄成「调线程省内存」——那是错的。本项目默认保持 2（可配到 16）。

---

## 2. 实际改了什麼

### 2.1 超长音频拒绝（对齐 DSH `maxAudioBytes`）

DSH 用 `maxAudioBytes: 4 MB`；本项目用**时长**表达更直观：

```python
MAX_AUDIO_SECONDS = 60   # 16 kHz float32 ≈ 3.8 MB
```

- 比 VAD 的 30 秒切段宽松，**正常情况永远碰不到**；
- 触发说明上游异常（VAD 长时间没给边界）；
- 一段 10 分钟音频会一次性吃掉上百 MB 临时内存，**拒绝比硬算安全**；
- 静默返回空字符串（上层当作「本段没文字」），不打断整轮听写。

### 2.2 推理耗时监控（对齐 DSH `inferenceTimeoutMs`）

```python
MAX_INFER_SECONDS = 120   # 与 DSH 一致
```

⚠️ **诚实说明**：sherpa-onnx 的 `decode_stream` 是**同步阻塞**的，
Python 侧无法真正中断。所以这个值用于**记录异常**，不是「到点掐断」。

真正的中断手段是上层看门狗（`qt_web/voice_session.py` 的 120 s 超时），
那条已经有。

### 2.3 显式释放大对象

```python
finally:
    del stream     # 持有解码中间态（CTC 帧级 logits）
    del x          # 整段 float32（30 秒 ≈ 2 MB）
```

放在 `finally` 是为了**异常路径也释放**。
虽然 Python 有引用计数，函数返回后也会回收，但显式释放让大对象
在返回那一刻就可回收，而不是等帧退出——常驻进程里差别是可累积的。

**stream 刻意不复用**：它持有解码中间态，复用会让它一直驻留。
新建后随手丢弃，GC 立即回收。

### 2.4 线程数保持 2（可配）

实测证明线程数不是内存杠杆，所以**保持 DSH 的 2**，不调高。
用户可在 `asr.sensevoice_threads` 改（范围 1~16）。

---

## 3. 没照抄的部分，及理由

| DSH 做法 | 本项目 | 理由 |
|---|---|---|
| worker 进程 + HTTP + Bearer token | 沿用 stdin/stdout 行协议 | 本项目协议已稳定（KB-ASR-001），**换成 HTTP 只会增加端口与认证风险**，对内存无收益 |
| `idleTimeoutMs: 300_000` 写死 5 分钟 | `asr.idle_exit_seconds` 六档用户选 | **用户明确要求**：内存紧张/宽裕是使用场景问题 |
| `maxPending: 4` | `jobs` maxsize=32 | 本项目分段更频繁，4 太小会误报「识别跟不上」 |
| Silero VAD 内置分段 | FSMN-VAD（`voice_pipeline`） | 已有成熟实现，双 VAD 会双重切句 |

> **判断标准**：只搬「对内存有实际收益」的，不为了对齐而对齐。

---

## 4. 最终成绩

### 4.1 SenseVoice 档

| 指标 | 切换前（Paraformer） | 切换后（SenseVoice） |
|---|---|---|
| 加载 | 11.95 s | **1.36~1.51 s** |
| 常驻 RSS | 2261 MB | **334~347 MB** |
| 单次识别 | 357~745 ms | **135~161 ms** |
| 30 次后增长 | — | **+0.1 MB**（无泄漏） |
| 识别正确性 | 两例句一致 | 一致 |

### 4.2 Paraformer 也做了优化（KB-PERF-015）

用户要求「Paraformer 也要优化内存」。做法：让它也走 sherpa-onnx
（`OfflineRecognizer.from_paraformer`），去掉 PyTorch，
`model.pt` 859 MB → **INT8 ONNX 216.8 MB**。

`py -3.14 tools/compare_paraformer_variants.py` 实测：

| 指标 | FunASR + PyTorch | sherpa-onnx INT8 | 改善 |
|---|---|---|---|
| 加载 | 11.96 s | **1.89 s** | 6.3× |
| 常驻 RSS | 1426 MB | **322 MB** | **4.4×** |
| 单次推理 | 311 ms | **108 ms** | 2.9× |

**代价：丢标点。**

原链路外挂 `ct-punc`（FunASR 版，20 MB，依赖 torch）。走 ONNX 后补标点
需要 sherpa-onnx 的标点模型，实测：

| 配置 | 常驻 RSS |
|---|---|
| Paraformer ONNX（无标点） | 322 MB |
| + 标点模型（294 MB） | **626 MB** |

**626 MB 比 SenseVoice 的 335 MB 差得多，而 SenseVoice 自带标点。**
所以 `paraformer_onnx` 档**不内置标点**，并在 UI 上写明。

### 4.3 三档总览（用户可选）

| 档位 | 内存 | 加载 | 标点 | 适用 |
|---|---|---|---|---|
| `sensevoice`（默认） | 335 MB | 1.4 s | ✅ 自带 | 绝大多数场景 |
| `paraformer_onnx` | **322 MB** | 1.9 s | ❌ | 内存极紧张、不需要标点 |
| `funasr` | 1426 MB | 12 s | ✅ ct-punc | 需要完整标点且内存充裕 |

---

## 5. 复现

```powershell
py -3.14 tools\measure_memory.py --engine both      # 两引擎内存对照
py -3.14 tools\measure_stability.py -n 30           # 泄漏检测
py -3.14 tools\measure_threads.py                   # 线程数影响
py -3.14 -m unittest tests.test_memory_limits -v    # 10 项守门
py -3.14 tools\reverse_check_memory.py              # 4 项反向验证
```

---

## 6. 测试上的第三次同类假阳性

`test_transcribe_has_finally_release` 最初写：

```python
self.assertIn('finally', body)
self.assertIn('del', body)      # ← 假阳性
```

把 `finally` 块整个改成 `pass` 后，函数体里别处仍有 `del`，
测试照样通过。反向验证直接显示「回退后仍通过 = 守门无效」。

改成定位 `ast.Try` 的 `finalbody` 节点：

```python
for sub in ast.walk(node):
    if isinstance(sub, ast.Try) and sub.finalbody:
        finals = '\n'.join(ast.unparse(n) for n in sub.finalbody)
        self.assertIn('del stream', finals)
```

> **这是本仓库第四次遇到同类问题**（KB-GOT-016/017、KB-SEL-007 各一次）。
> 规律已经很清楚：**`assertIn` 验证「某段代码存在」几乎必然是假阳性**，
> 必须用 AST 定位到具体节点。
