# 默认引擎切到 SenseVoice（KB-ASR-018）

> 决策日期：2026-11-17。依据：**用户实际使用体验**。

---

## 1. 决策与依据

用户原话：

> SenseVoice 准确率还是挺高的。Paraformer 使用中有些语句还没有，
> SenseVoice 识别准确率高。

**依据优先级**：真实使用体验 > 基准测试数据。

这一点值得强调：`tests/data` 里的两个样例是合成语音，只有 2 句，
**无法判断准确率**。而用户在真实场景（材料牌号、日常语句）里对比后
认为 SenseVoice 更准，这比任何 benchmark 都可靠。

因此：`defaults.yaml` 的 `asr.backend_engine` 由 `funasr` 改为 **`sensevoice`**。

---

## 2. 这个改动带来的新风险

默认档从「可选功能」变成了「主路径」。一旦 SenseVoice 不可用，
**整个语音输入就不可用了**。触发场景都很现实：

| 场景 | 后果 |
|---|---|
| 换机器 / 重装系统 | 模型目录不存在 |
| 用户清理磁盘 | 240 MB 模型被删 |
| 未装 sherpa-onnx | import 失败 |
| 网络受限 | 模型一直缺 |

---

## 3. 回退保护（必须做）

`VoicePipeline._prepare_sensevoice()` 在检测到不可用时：

```
SenseVoice 不可用
   ├─ Paraformer 可用 → 自动回退，并 emit 明确提示（带原因）
   └─ Paraformer 也不可用 → 抛出可操作错误（含恢复命令）
```

**提示长这样**：

```
[preparing] SenseVoice 不可用（模型目录不存在），正在改用 Paraformer…
[model]     已回退：Paraformer（SenseVoice 不可用：模型目录不存在）
```

### 3.1 为什么不能静默降级

用户选了 SenseVoice 却在跑 Paraformer，如果一声不吭，
用户会以为「SenseVoice 也就这样」，或者根本不知道自己用的不是选的引擎。

**但也不能只有报错**：语音输入是核心功能，宁可让用户先用上
（Paraformer 那套原本就在、模型也在本地），也不要因为一个可修复的缺文件
而整块功能瘫痪。

**所以是「回退 + 大声告知」，不是「报错」也不是「静默」。**

### 3.2 回退后必须清理状态

```python
self.backend = 'funasr'
self.sv = None
self._sv_key = None      # ← 忘了这个，下次判断会错
```

---

## 4. 关于「常驻」的一条纠正

我起初想把 `idle_exit_seconds` 默认值也改成 0（常驻），
理由是 SenseVoice 加载只要 1.5 秒。

**用户当场否掉了这个想法**：

> 常驻不用写死，不是有设置，可以让用户自己修改吗？

**这个纠正是对的**。理由：

- 内存紧张的用户想要频繁释放 → 选 1/2/5 分钟；
- 内存充裕的用户想要常驻 → 选「常驻（不退出）」；
- 这是**使用场景问题，只有用户自己知道**。

界面「闲置退出」下拉本来就有六档（1/2/5/10/30 分钟 + 常驻），
产品不该替用户做这个决定。

**最终**：`defaults.yaml` 的 `idle_exit_seconds` 保持 **300**（原值不变）。

> 守门测试改成了 `test_idle_exit_stays_user_configurable`：
> 默认值只要落在合法档位即可，重点是**用户能改、界面不删这一档**。

---

## 5. 实测数据（支撑决策）

| 指标 | Paraformer-Large | SenseVoice INT8 |
|---|---|---|
| 加载 | 11.95 s | **1.51 s** |
| 加载后 RSS | 2261 MB | **334 MB** |

详见 `dsh-voice-why-fast.md`（KB-ASR-019）。

---

## 6. 验证

```powershell
py -3.14 -m unittest tests.test_default_engine -v        # 13 项
py -3.14 tools\reverse_check_default_engine.py           # 4 项反向验证
py -3.14 tools\smoke_fallback.py                         # 真机验证：藏起模型看回退
py -3.14 tools\measure_memory.py --engine both           # 内存实测
```

`smoke_fallback.py` 是本条最有说服力的验证——它**真的把模型目录改名**，
走完整 prepare 流程，确认回退、告知、以及回退后仍能识别，
最后在 `finally` 里恢复目录（KB-GOT-015）。

---

## 7. 用户仍可切回 Paraformer

设置页「语音输入 → 识别设置 → 识别引擎」下拉：

- `Paraformer-Large（精度档）`
- `SenseVoice（轻量档）`

引擎开关 `asr.backend_engine` 与模型选择 `asr.local_model` **互相独立**，
切回 funasr 时仍记得原来选的 Paraformer 模型。
