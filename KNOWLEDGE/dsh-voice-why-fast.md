# DSH 语音为什么「内存小、打开快」——逐条拆解

> 日期：2026-11-17。本文把 DSH 的做法和本项目的实测数据并列，
> 回答「它到底怎么做到的」。
>
> **本机实测数据**来源：`py -3.14 tools/measure_memory.py`

---

## 1. 一句话回答

**DSH 快和小，几乎全部来自「用 sherpa-onnx 跑 INT8 ONNX」，而不是什么特殊技巧。**

这条路线把三件最贵的东西一次性去掉了：PyTorch 运行时、FP32 权重、C++ 分词器链路。

---

## 2. 实测对比（本机，同一台 CPU）

| 指标 | Paraformer-Large（本项目原档） | SenseVoice INT8（DSH 用/本项目新档） | 倍数 |
|---|---|---|---|
| **加载模型** | **11.95 s** | **1.51 s** | **7.9×** 快 |
| **加载后 RSS** | **2261 MB** | **334 MB** | **6.8×** 小 |
| 模型文件 | 859 MB（`model.pt`） | 228 MB（`model.int8.onnx`） | 3.8× 小 |
| 推理速度 | 5~10× 实时 | 16~21× 实时 | 约 2× 快 |

> RSS 是进程工作集，含 Python + 运行时，等于任务管理器里看到的量。
> 测量在独立子进程里进行，与真实架构一致（语音跑在 worker 进程）。

---

## 3. 四层原因，按贡献排序

### 3.1 不加载 PyTorch（最大的一笔）

本项目原来的链路：

```
funasr → torch → (加载 libtorch 全家桶) → model.pt
```

`sensevoice` 的链路：

```
sherpa-onnx-node → onnxruntime → model.int8.onnx
```

**PyTorch 本身就占数百 MB**，而且它的分配器有缓存池，`del model` 也拿不回来
（这正是本项目 KB-PERF-004 记录的事实：进程内卸载只回收约 125 MB）。

DSH 完全不碰 torch，这一项就省掉了大头。

### 3.2 INT8 量化：权重 4 倍压缩

```json
"precision": "int8"   // 默认值
```

| | FP32 | INT8 |
|---|---|---|
| 模型文件 | 937 MB | 239 MB |
| 权重常驻 | 约 900 MB | 约 230 MB |

本项目 KB-ASR-008 实测过 Paraformer 的 INT8 量化（859 → 234 MB，精度 6/6 一致），
**结论是对的，但没接产品**——因为 Paraformer 走 ONNX 要自己重写
FBank + CIF + 后处理，工程量太大。

**DSH 的巧妙之处是：它没有硬碰这条路。**（见 3.3）

### 3.3 站在 sherpa-onnx 上，跳过特征工程这块硬骨头

这是本项目 KB-ASR-008 里最痛的段落：

> 「要走 ONNX 路线，必须自己补三样：FBank+LFR+CMVN 特征提取、
> CIF 后处理、词表还原。」

**sherpa-onnx 把这三样全封装好了**，它的 Python/Node 包直接提供：

```python
OfflineRecognizer.from_sense_voice(model=..., tokens=..., use_itn=True)
```

于是 DSH 的推理代码只有 **100 行左右**（`src/inference.ts`），
本项目的 `core/asr_sensevoice.py` 也不到 300 行。

**这是整个方案能成立的关键**：不是模型有多神，而是**有人替你把特征工程做完了**。

### 3.4 进程懒启动 + 空闲回收

```typescript
idleTimeoutMs: 300_000     // 5 分钟无请求就杀进程
threads: 2                 // 只给 2 线程
maxPending: 4              // 有界队列
```

DSH 的做法：

- **启用时不加载模型**，只检查缓存文件是否存在（几次 stat）；
- 第一次录音才 `spawn` 工作进程、`load` 模型；
- 空闲 5 分钟进程退出，内存完全还给系统；
- 模型文件仍在磁盘，下次唤醒**重新加载**（但只有 1.5 秒，用户无感）。

**「打开很快」的真相**：它打开时**什么都没加载**。
真正加载发生在你第一次按麦克风的时候，而那时 1.5 秒你感知不到。

---

## 4. 本项目已经抄到了什么

| DSH 做法 | 本项目状态 |
|---|---|
| INT8 ONNX 权重 228 MB | ✅ 已接入（`模型/语音/sensevoice-onnx/`） |
| sherpa-onnx 免特征工程 | ✅ 已接入（`core/asr_sensevoice.py`） |
| 不碰 PyTorch | ✅ SenseVoice 分支不走 funasr |
| 进程懒启动 | ✅ 语音本来就在独立 worker 进程 |
| 空闲退出 | ✅ 已有 `asr.idle_exit_seconds`（**默认值交给用户选**） |
| 2 线程限制 | ✅ `asr.sensevoice_threads`（默认 2） |
| 有界队列 | ⚠️ 部分（`jobs` maxsize=32） |
| 推理超时 | ❌ 未做（DSH 有 120s） |
| 音频大小上限 | ⚠️ 有常量，未真正拦截 |

---

## 5. 一项要澄清的事：DSH 的「打开快」不是白来的

它的取舍是：**每次冷启动都要重新加载模型**（因为没有常驻进程）。

| 场景 | DSH | 本项目（SenseVoice） |
|---|---|---|
| 首次使用 | 等下载 240 MB | 已就位，1.5 s |
| **冷启动后第一次说话** | **加载 1.5 s** | 加载 1.5 s |
| 5 分钟内再次说话 | 进程还在，0 s | 常驻，0 s |
| 超过 5 分钟没说话 | 已退出，下次 1.5 s | **取决于用户选的档位** |

**本项目其实更优**：`asr.idle_exit_seconds` 让用户自己决定
「宁可省内存频繁重载，还是宁可常驻省等待」。DSH 把这个选择写死了（5 分钟）。

---

## 6. 结论

> **DSH 并没有神奇的优化。它只是选对了技术栈：**
> **sherpa-onnx + SenseVoice INT8 ONNX，绕开了 PyTorch 和特征工程两座山。**

本项目现在的差距只剩：

1. **默认档已切到 SenseVoice** ✅（本次完成）
2. 推理超时、音频上限两条工程纪律 ⚠️（P0 里列过，还没做）

前三条（不碰 torch、INT8、sherpa 免特征工程）已经全部拿到，
实测 **334 MB / 1.51 s** 就是结果。

---

## 7. 复现

```powershell
py -3.14 tools\measure_memory.py --engine both     # 内存与加载耗时实测
py -3.14 tools\compare_asr_engines.py              # 识别速度对照
```
