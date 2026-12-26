# 语音内存分档与切换优化（KB-PERF-017）

> 日期：2026-11-17。用户问：**「模型切换/加载速度没法提升吗？特别是后台占用。」**

---

## 1. 先看内存花在哪

`py -3.14 tools/measure_memory_breakdown.py` 逐层测量：

| 阶段 | 累计 RSS | 本层增量 |
|---|---|---|
| Python 解释器基线 | 18 MB | +18 MB |
| + numpy | 31 MB | +12 MB |
| + sherpa_onnx（含 onnxruntime） | 35 MB | **+5 MB** |
| **+ SenseVoice INT8 模型** | **333 MB** | **+298 MB** |
| + Silero VAD | 336 MB | +3 MB |
| + 第一次推理缓冲 | 344 MB | +8 MB |

**结论：344 MB 里 298 MB 是模型权重，占 87%。**

运行时（onnxruntime + numpy）只有 17 MB，Python 基线 18 MB——
**这两块已经小到没什么可优化的了**。

---

## 2. 那 298 MB 能不能压？

**不能。** 理由：

- 模型文件本身就是 INT8 的 230 MB（已是可用的最低精度量化）；
- 加载后 298 MB 是 1.3 倍，差额是 ONNX 的计算图表示与 arena，
  这是 onnxruntime 的固有开销；
- SenseVoice 没有 INT4 版本可用。

**想更小只能换更小的模型**，那就不是「同一个模型的优化」了。

---

## 3. 真正能优化的是「闲置时要不要一直占着」

用户可选的三个档位（本机实测）：

| 档位 | 闲置内存 | 恢复耗时 | 配置 |
|---|---|---|---|
| **常驻**（模型在内存） | 338 MB | **0.02 s** | `idle_exit_seconds: 0` |
| **暖进程**（进程在、模型卸载） | **60 MB** | 1.27 s | `idle_release_seconds: 60` |
| **退出进程**（现状默认） | **0 MB** | 2.00 s | `idle_exit_seconds: 300` |

### 3.1 新增的中间档：暖进程

这是本次新增的。以前只有「常驻」和「退进程」两端，
现在多了一个 **60 MB / 1.27 s** 的中间点：

- 比常驻省 278 MB，只慢 1.25 s；
- 比退进程快 0.73 s，只多占 60 MB。

配置键 `asr.idle_release_seconds`（0 = 不释放）：
设得比 `idle_exit_seconds` 短才有意义（先释放模型，再退进程）。

> 命名刻意避开了 `translation.idle_unload_seconds`——
> 那个键已经存在（翻译模型闲置卸载），asr 段复用同名会混淆。

### 3.2 关键技术事实（与 PyTorch 完全不同）

**K B-PERF-004 的结论是「PyTorch 进程内卸载只回收约 125 MB」**，
这是本项目一直选择「退进程」的原因。但 ONNX 不一样：

| 操作 | 结果 |
|---|---|
| `del recognizer` + `gc`（留了别名引用） | 342 MB **不动** |
| 删掉**所有**引用 + `gc.collect()` | **60 MB**（释放 282 MB） |
| 调 `unload()` | **不存在这个方法**（AttributeError） |

两个坑：
1. **`OfflineRecognizer` 没有 `unload()`**——第一次测试时我写了
   `try: rec.unload() except: pass`，AttributeError 被吞掉，
   真正释放内存的是后面的 `del + gc`，差点得出错误结论。
2. **残留一个别名引用就释放不了**。必须先删干净再 gc。

所以 `unload()` 的实现是「清引用 + 显式 `gc.collect()`」。

---

## 4. 切换模型也变快了

原来切引擎/换模型调用 `VoiceSession.unload()` → **杀掉整个进程**，
下次用要重新 spawn + 全量 import（约 2.0 s）。

改成 `release_model()`：给 worker 发 `release` 命令，
只卸载模型、进程留着。下次加载约 1.27 s。

**省约 0.7 秒，而且没有「进程凭空消失」的副作用**
（那个副作用需要重新 spawn + import 全部模块）。

---

## 5. 加载速度还剩什么可优化

拆开看冷启动的 1.86 s：

| 组成 | 耗时 | 可否优化 |
|---|---|---|
| Python 进程启动 + import | 0.6 s | 部分（已去掉 funasr，见 KB-PERF-016） |
| **ONNX 图构建 + 权重加载** | **1.27 s** | **否** |
| VAD 加载 | 0.03 s | 否 |

**那 1.27 s 是 onnxruntime 解析 ONNX protobuf + 建图的 CPU 工作**，
第二次加载（页缓存已热）仍是 1.27 s，说明不是磁盘瓶颈。

DSH 用 Node 加载同一份模型也是这个量级——**绕不开**。

> 如果 sherpa-onnx 暴露了 `save_optimized_model` 之类的接口，
> 还能再省一点。当前 Python API 没有暴露 session options，
> 所以做到这里为止。

---

## 6. 结论

| 问题 | 答案 |
|---|---|
| 后台占用能优化吗？ | **模型那 298 MB 压不下去**（INT8 已是极限）；但**闲置时占不占**可以由你选，新增 60 MB 的暖进程档 |
| 切换能变快吗？ | 能，**省约 0.7 s**（不再杀进程） |
| 加载还能更快吗？ | **1.27 s 是 ONNX 建图成本**，DSH 同样，绕不开。总耗时已从 11.75 s 降到 1.86 s |

---

## 7. 验证

```powershell
py -3.14 tools\measure_memory_breakdown.py   # 内存分层拆解
py -3.14 tools\measure_onnx_unload.py        # 卸载能否真正释放
py -3.14 tools\measure_warm_process.py       # 暖进程三档对比
py -3.14 tools\measure_footprint.py          # 各引擎占用与切换耗时
py -3.14 -m unittest tests.test_memory_tiers -v   # 13 项守门
```

其中 `test_release_model_frees_real_memory` 是真机验证：
加载后 RSS 必须明显上升，`release_model()` 后必须释放 >150 MB，
否则就是 native 内存没归还。
