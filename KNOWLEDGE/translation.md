# 翻译（TR）

> 域编号：`KB-TR-*`。核心文件：`core/gguf_translation_model.py`（本地 GGUF 后端）、
> `core/translation_service.py`（多后端统一入口）、`controllers/translation_manager.py`（队列与后台线程）。
> 本文只记录**实测结论**，每条都注明脚本与日期；未经实测的推测一律标「未验证」。

## 1. 当前架构

```
qt_web/api.py do_translate / 自动翻译
        ↓
controllers/translation_manager.py   请求队列 + 后台线程 + 结果队列
        ↓
core/translation_service.py          TranslationService：懒加载、闲置卸载、后端切换
        ↓
core/<backend>_translation_model.py  gguf / google / opus / custom_openai
```

后端注册是**延迟导入**的（`TranslationService.AVAILABLE_MODELS`），缺依赖只会打印
「XX模型不可用」，不影响启动。配置在 `config.yaml` 的 `translation` 段，
`model: gguf` 指向本地模型。

## 2. 本地模型与官方推荐参数（KB-TR-001）

模型：`HY-MT1.5-1.8B-Q6_K.gguf`（1406.5 MB），腾讯混元翻译模型 1.5 版 1.8B。

**官方推荐推理参数**（摘自 HY-MT1.5-1.8B-GGUF 的 README，2026-11-05 核对）：

```json
{ "top_k": 20, "top_p": 0.6, "repetition_penalty": 1.05, "temperature": 0.7 }
```

README 原文还有一句关键提示：

> Note that our model does **not have the default system_prompt**.

**产品目前这四项取值与官方一致**（`core/gguf_translation_model.py` 的 `translate()`），
不需要改。

## 3. 提示词模板（KB-TR-002）

官方给了 4 类模板（README 的 Prompts 节）：

| 模板 | 用途 | 产品是否在用 |
| --- | --- | --- |
| ZH⇄XX | 中英互译 | ✅ 用了基础版（措辞少一个「的」字） |
| XX⇄XX | 中英以外的方向（如日→英） | ❌ 一律套中文模板 |
| 术语干预 | `参考下面的翻译：{源词} 翻译成 {目标词}` | ❌ 未用 |
| 上下文翻译 | 提供上文信息 | ❌ 未用 |
| 格式化翻译 | 保留 `<sn>` 标签 | ❌ 未用 |

官方 ZH⇄XX 模板原文：

```
将以下文本翻译为{target_language}，注意只需要输出翻译后的结果，不要额外解释：

{source_text}
```

**实测：措辞差异不影响结果。** 见 §5 实验 3——单换行 / 空行 / 多一个「的」字 /
目标语言写英文名（`English`），四种输出完全一样。**不必为此改措辞。**

## 4. 已确认的实现缺陷（KB-TR-003）

### 4.1 `max_tokens` 会在 447 字左右截断（已实测，**已修复**）

```python
# core/gguf_translation_model.py translate()
max_tokens=min(256, max(32, len(text) * 2))
```

`min(256, ...)` 给了一个**硬上限**，长文本必被截断。实测（`tools/probe_translation_limits.py`，
2026-11-05，中→英）：

| 原文 | prompt tokens | `max_tokens` | 实际输出 | `finish_reason` |
| --- | --- | --- | --- | --- |
| 149 字 | 104 | 256 | 142 | `stop` ✅ |
| 298 字 | 191 | 256 | 132 | `stop` ✅ |
| **447 字** | 278 | **256** | **256** | **`length` ❌ 截断** |

给足输出空间后，同样的 447 字实际需要 **420 tokens**，比公式允许的多 64%。

**输出/原文 token 比实测**：

| 原文 | 输出 tokens | 比率 |
| --- | --- | --- |
| 447 字 | 420 | 0.94 |
| 745 字 | 564 | 0.76 |
| 1192 字 | 846 | 0.71 |

**结论**：`len(text) * 2` 本身不算低估，问题在于 `min(256, ...)` 这个封顶。

**✅ 2026-11-05 已修复**：改为 `_max_tokens_for(prompt)`，按**真实 token 数**计算：

```python
prompt_tokens = len(self.model.tokenize(prompt.encode("utf-8")))
wanted = max(64, min(1024, prompt_tokens * 2))   # 余量按 token 数给 2 倍
return max(32, min(wanted, n_ctx - prompt_tokens - 8))  # 不超出上下文
```

真机验证（同一 Q6_K、888 字原文、prompt 563 tokens）：

| 实现 | max_tokens | 实出 | finish_reason | 译文末尾 |
| --- | --- | --- | --- | --- |
| 旧 | 256 | 256 | **`length` ❌** | `...no less than`（截断） |
| 新 | 1024 | 502 | **`stop` ✅** | `...not less than 101%.`（完整） |

> ⚠️ **踩坑**：`Llama.n_ctx` 是**方法**（`n_ctx()`），不是属性。第一版写成
> `int(getattr(model, "n_ctx", 2048))` 直接抛 `TypeError`，而单元测试用假对象
> 恰好把 `n_ctx` 写成属性，**测过了但真机必崩**。`tests/test_backend_refactor.py`
> 现在同时覆盖「方法」与「属性」两种形态。

注：296 字这类中等长度文本新旧两种都给 `stop`（实出 243 token），
**要 800 字以上才能复现旧缺陷**——这也是它一直没被发现的原因。

### 4.2 `n_ctx=2048` 的余量在缩小（已实测）

| 原文 | prompt tokens | 输出 tokens | 合计 | 2048 是否够 |
| --- | --- | --- | --- | --- |
| 447 字 | 278 | 420 | 698 | ✅ |
| 745 字 | 452 | 564 | 1016 | ✅ |
| 1192 字 | 713 | 846 | 1559 | ✅（仅剩 489） |

约 **1600 字**就会逼近上限。OCR 全屏长文档可能超过，届时 llama.cpp 会报错或空输出。
模型训练长度是 262144，`n_ctx` 调大的代价是 KV cache 内存（CPU 推理下主要是内存）。

### 4.3 日→英方向用了错误的中文模板

`translate()` 不管语言方向，一律发中文模板。官方要求 ZH⇄XX 之外的方向用英文模板
（`Translate the following segment into {target}, without additional explanation.`）。
**未做 A/B，影响程度未验证。**

### 4.4 `n_gpu_layers=0` 是硬编码，注释会误导

```python
n_gpu_layers=0,  # CPU模式，如果有GPU可以设置为-1
```

这句注释让人以为「有 GPU 就能用」，实际情况见 §7。翻译模块**没有**任何 GPU 配置项。

## 5. 准确度实验：提示词格式 vs 采样（KB-TR-004）

脚本：`tools/bench_translation_quality.py`（2026-11-05，14 句，5 组配置，同一 Q6_K 模型）。

| 组 | 配置 | 总耗时 | 截断 |
| --- | --- | --- | --- |
| **A** | **原始文本 + 无 BOS + 0.7 采样（产品当前行为）** | 38.0 s | 0/13 |
| B | 套对话模板（`apply_chat_template`）+ 0.7 | 41.1 s | 0/13 |
| C | 套对话模板 + 贪心（温度 0） | 36.1 s | 0/13 |
| D | 原始文本 + 贪心 | 34.9 s | 0/13 |
| E | 套对话模板 + 温度 0.2 | 39.6 s | 0/13 |

**逐句一致率（相对 A）**：B 0/13、C 0/13、D 8/13、E 0/13。

### 5.1 反直觉结论：套对话模板会让质量**下降**

模型自带 `tokenizer.chat_template`（596 字符，`hunyuan-dense` 架构，
BOS token id 120000）。直觉上「按训练格式喂」应该更好，但实测：

| 配置 | 中译英第 1 句 | 日译中第 12 句 |
| --- | --- | --- |
| A（原始文本） | `The oxygen content in the无氧铜杆 is controlled below 10 parts per million` | `请确认キャストロール的表面温度和冷却水流量` |
| B（套模板） | `The oxygen content in the无氧铜杆应控制在每百万份中不超过10份` | 同上 |
| C（套模板+贪心） | 同 B | 同上 |

B/C/E 组在中译英时**后半句直接没翻译**（中英混杂），A 组至少翻完了。

**原因**：官方 README 给的 llama.cpp 用法是
`llama-cli ... -p "Translate the following segment into Chinese, ..."`，
**直接把纯文本喂给 `-p`**，并没有走 chat template。聊天模板里带有
`<｜hy_User｜>` 这类控制标记，而这些标记是给多轮对话准备的；
官方又明确说「模型没有默认 system_prompt」。所以**纯文本直喂才是对的用法**。

> ⚠️ **不要**把 `self.model(prompt)` 改成 `create_chat_completion()`。这是本轮
> 最容易做错的「优化」，实测有害。

### 5.2 采样温度影响很小，但会引入不一致

A（0.7）与 D（贪心）有 8/13 一致。差异体现在用词上，例如日译中的「铜杆」：

- A：`无氧铜棒`　D：`无氧铜棒`　C：`无氧铜棒`

以及「铜精矿」的日译：

- A：`銅精鉱`（正确）　D：`銅鉱石`（不准确）

**结论：保持官方 0.7 即可**，换贪心没有稳定收益，反而在不同输入上各有胜负。

## 6. 术语错误清单（KB-TR-005，待处理）

以下错误**五组配置全部出现**，是模型的固定错误，采样/模板都救不了：

| 原文 | 错误输出 | 说明 |
| --- | --- | --- |
| 无氧铜**杆** | `the无氧铜杆`（中译英）/ `无氧铜棒`（日、中） | 中文原样残留 / 同义替换 |
| **镀锡**铜线 | `ニッケルメッキ`（镀**镍**） | **术语译错，危害最大** |
| cast roll | `キャストロール` | 日译中时片假名未转写，原样残留 |
| 铜**精矿** | `銅鉱石`（铜矿石） | 术语不准 |

**可用的修法**：官方「术语干预」模板

```
参考下面的翻译：
{source_term} 翻译成 {target_term}

将以下文本翻译为{target_language}，注意只需要输出翻译后的结果，不要额外解释：
{source_text}
```

项目已有 139 条铜材热词（`config.yaml` 的 `asr.hotwords`），可以复用为术语表。
**⚠️ 用户 2026-11-05 明确决定：专用名词准确度「暂时不用管」，此项挂起。**

## 7. GPU 加速：现状与可行路径（KB-TR-006，未实施）

### 7.1 现状：装的是纯 CPU 版，调用不了任何显卡

```python
from llama_cpp import llama_cpp as L
L.llama_supports_gpu_offload()  # → False
# lib/ 目录只有：ggml-base.dll, ggml-cpu.dll, ggml.dll, llama.dll, mtmd.dll
# 没有 ggml-cuda.dll / ggml-vulkan.dll
```

本机硬件（`Get-CimInstance Win32_VideoController` + `nvidia-smi`）：

| 设备 | 说明 |
| --- | --- |
| NVIDIA GeForce RTX 3060 Ti | 8192 MiB，驱动 610.88 |
| AMD Radeon 780M | 核显 |
| Parsec / Virtual Display Driver 等 | 虚拟显示器，与本问题无关 |

**结论：硬件有 RTX 3060 Ti，但当前 llama-cpp-python 一个都调不动。**

### 7.2 官方没有 CUDA 预编译包，只有 Vulkan（2026-11-05 核实）

| 来源 | 实际情况 |
| --- | --- |
| **PyPI** | `llama-cpp-python` 0.3.36 只有 **1 个文件** `llama_cpp_python-0.3.36.tar.gz`（源码包），无任何 Windows wheel |
| **GitHub Releases** | 逐版本只有 `-vulkan`、`-rocm72`、`-metal` 三种标签，**没有 `-cuda` 标签** |
| Windows 可用 | `v0.3.36-vulkan` → `llama_cpp_python-0.3.36-py3-none-win_amd64.whl` |

要点：

- Windows **没有官方 CUDA wheel**。想上 CUDA 只能自己从源码编译（需要 MSVC + CUDA Toolkit）。
- **Vulkan wheel 是 `py3-none-win_amd64`，不绑定 Python 版本**，本机 Python 3.14.8 可以直接装。
- 3060 Ti 和 780M 都支持 Vulkan，理论上都能跑。
- Vulkan 后端在 NVIDIA 卡上通常慢于 CUDA（社区经验值 60–80%，**无官方数据，未验证**）。

### 7.3 风险与前置条件

换 wheel 后需要同步处理：

1. `pyinstaller_hooks/hook-llama_cpp.py` 收集的是 `collect_dynamic_libs("llama_cpp")`，
   换包后 DLL 集合会变（多出 Vulkan 运行时），**打包产物必须重新验证**。
2. 翻译模块要新增 `n_gpu_layers` 配置（现在是硬编码 0），并加「后端不支持 GPU 时自动降级」。
3. 换包后须跑 `tools/bench_translation_quality.py` 确认输出与 CPU 版**逐字一致**
   （理论上相同，但 Vulkan 后端有浮点累加顺序差异，需实测）。
4. 本机已装 `nvidia-cuda-*` 系列（cu12 运行时），但那是 torch 的依赖，与 llama.cpp 无关。

**收益预期**：只提升速度，不提升准确度。翻译是「短输入、长输出」任务，
瓶颈在逐 token 生成（实测 1192 字需 69.1 s），换 GPU 确实能快数倍。

**⚠️ 用户 2026-11-05 明确决定：换 GPU 版「后续再说」，本轮不实施。**

## 8. 复现方法

```powershell
# 准确度：5 组配置 × 14 句（含长文本截断检查）
py -3.14 tools/bench_translation_quality.py --out bench.json

# 上限探测：max_tokens 截断点、n_ctx 溢出点、提示词格式变体
py -3.14 tools/probe_translation_limits.py

# 确认当前 llama-cpp-python 是否支持 GPU
py -3.14 -c "from llama_cpp import llama_cpp as L; print(L.llama_supports_gpu_offload())"
```

复测前请确认模型路径 `模型/翻译/HY-MT1.5-1.8B-Q6_K.gguf` 存在（1406.5 MB）。

## 9. 本地模型下拉出现「不存在的模型」（KB-TR-007，已修复）

**现象**（2026-11-15 用户报告）：设置 → 翻译 → 本地模型下拉里列出了打不开的模型。
启动日志同时有「模型路径失效，请重新导入」两条警告，但那两条照样显示在下拉里。

**根因**（`core/model_manager.py::_load_config`，自首个提交 `06a3445` 就存在）：

```python
if os.path.exists(abs_path):
    valid_models[model_id] = model_info
else:
    model_info['path'] = abs_path
    valid_models[model_id] = model_info   # ← 文件不存在也照样进列表
    print(f"警告：模型路径失效，请重新导入: {model_id}")
```

**失效记录为什么会「一直在那里不动」**（用户的关键一問）：

| 环节 | 实际行为 |
| --- | --- |
| 扫描时机 | 启动后 `_later(0, _scan_model_folders)` + `QTimer` 每 3 秒（语音/设置页）或 30 秒（其它页）。见 `qt_web/api.py:68-72` |
| 扫描做什么 | `ModelDiscovery.candidates()` 只**遍历目录找新的 gguf**，从不检查 `models_config.json` 里已有记录的文件是否还在 |
| 所以 | `scan()` 只能「加」，不能「删」。文件被删的记录没人清理，每次启动由 `_load_config` 原样读回 |

**修法**（三处，缺一不可）：

1. `_load_config()`：文件不存在 → **不加入** `valid_models`，只打印「已移除失效记录」。
2. `_load_config()` 末尾：有记录被剔除就 `self._save_config()` **写回磁盘**。
   不写回的话下次启动又从旧配置读回来，警告每启动一次刷一遍。
3. `get_all_models()` / `get_active_model()`：再兜一次 `os.path.exists` 过滤。
   运行期间文件被删、或配置被外部改写时，下拉同样不能出现幽灵条目。

`active_model` 指向失效文件时，已有的「活动模型不存在，重置为 None」分支会自动清空，
**这一步很关键**：`qt_web/api.py::translation_usable()` 只要看到某个模型 `is_active`
就认为「翻译可用」，失效模型留在活动位上会让翻译静默失败（既不显原文也不显译文）。

**文件回来了怎么办**：不用慌。用户确认采用「扫描时直接删记录」，
所以记录可以放心删；文件重新出现在 `模型/翻译/` 里时，`scan()` 会在稳定两轮后
重新登记（代价是用户自定义的显示名会丢，这是有意的取舍）。

**守门测试**：`tests/test_model_manager_invalid.py`（7 项，不依赖真实权重）。
反向验证三组全部捕获：① 失效记录进 `valid_models` ② 不写回磁盘 ③
`get_all_models` 不兜底。

> ⚠️ 写这类测试时**两个补丁必须同时生效**：`ModelManager.__init__` 不暴露
> `models_dir`，而 `ModelDiscovery` 是在 `__init__` 里构造的。只补丁其中一个，
> 测试会直接改写用户的真实 `models/local/models_config.json`
> （本次确实发生过，往真实配置里塞了一条指向临时目录的 ghost 记录，已清理）。
> 另外 `ModelDiscovery` 的 `base` 必须是**投放目录的父级**，设成投放目录自身会让
> `store_path()` 退化成裸文件名、与 `path_key()` 的绝对路径永不相等，
> `scan()` 永远不登记——那是脚手架假失败。

## 10. 清理失效记录引出的「打包后翻译失效」（KB-TR-008）

修完 §9 之后，安装目录（`C:\Users\<用户>\APP\OCR_Reader_Web`）出现新故障：
**GGUF 就在 `模型/翻译/`，翻译却完全不可用**。现场配置：

```json
{ "models": {}, "active_model": null, "active_model_path": null }
```

而 `模型/翻译/HY-MT1.5-1.8B-Q6_K.gguf`（1.4 GB）真实存在。

两条**独立**成因，都让 `translation_usable()` 返回 `False`，后果是自动翻译
静默失效——既不显示原文也不显示译文。这不是「翻译报错」，用户侧只看到
「识别到了但没反应」，极难自查。

| # | 成因 | 为什么以前没暴露 |
| --- | --- | --- |
| 1 | `scan()` 新增模型后**从不设置 `active_model`** | 以前失效记录一直留在列表里，`active_model` 恰好被保住 |
| 2 | 记录表为空时，启动**不做首次发现** | 首次运行的用户也要等两轮定时器（约 6 秒）才有模型 |

成因 1 是 §9 的修复**暴露**出来的：清理失效记录后活动模型被重置为 `None`，
而 `scan()` 只负责「登记」不负责「启用」，于是列表里永远有一个没人启用的模型。
`add_model()` 本来就有「第一个模型自动启用」的约定，`scan()` 缺少对应逻辑。

**修法**：

1. `scan()`：新增模型后若 `self.active_model` 为空，自动启用 `added[0]`
   （并写回磁盘），与 `add_model()` 对齐。
2. `ModelManager.__init__`：`self.models` 为空时立刻连扫两轮。
   `ModelDiscovery` 要求文件稳定两轮才登记，连扫两轮即可当场登记，
   不用等定时器。
3. 「重新扫描」按钮：`do_scan_model_folders()` 同步连扫两轮，并在响应体里
   带回 `models` 与 `count`，前端据此就地刷新下拉。

**守门测试**：`tests/test_translation_recovery.py`（5 项）。反向验证三组全部捕获。

> ⚠️ 排查这类问题的顺序：先看 `models_config.json` 里的 `models` 和
> `active_model`，再看 GGUF 文件在不在。两者不一致就是这里的问题，
> 不要去翻 `gguf_translation_model.py`。

## 11. 翻译设置页的模型操作区（KB-TR-009）

2026-11-15 用户要求调整，现状：

| 按钮 | 位置 | 说明 |
| --- | --- | --- |
| ➕ 添加模型 | 第一位 | 用文件对话框把外部 GGUF 登记进来 |
| ❌ 禁用 | 第二位 | 只有选中的是当前活动模型才可点 |
| 📂 打开翻译模型文件夹 | 第三位 | `open_model_folder{kind:'translation'}` |
| 🔄 重新扫描 | 第四位 | 同步连扫两轮，带回 `models`/`count` |

**「移除记录」按钮已删除**（用户要求）。失效记录现在由启动时的扫描自动清理，
不需要手动移除。后端 `do_remove_local_model` 保留未删（老前端可能仍在调用），
但前端不再暴露入口。

> ⚠️ 删按钮时必须把对应的 `A.on(A.qs("#local-delete", root), …)` **整段删掉**。
> `A.qs` 拿到 `null` 后 `A.on` 会抛异常，把它后面的绑定（添加模型、禁用）
> 全部吞掉——这正是 KB-WEB-009 记录过的「`#local-hint` 拿到 null 吞掉整段刷新」。

**「重新扫描」曾经点了没效果**，两个因素叠加：

1. `ModelDiscovery` 要求文件稳定两轮才登记，只扫一轮必然返回空；
2. 推送按签名去重（`_model_scan_snapshot`），列表没变就不发事件。

前端又只 `call` 不处理响应，于是**连提示都没有**。现在后端连扫两轮 + 带回
结果，前端显示「✅ 扫描完成，共 N 个本地模型」或「⚠️ 没有找到 GGUF 文件」。

守门测试：`tests/test_translation_model_panel.py`（8 项）。
真实 GUI 探针：`tools/probe_translation_settings.py`（9 项，全 PASS）。

> ⚠️ 探针要断言设置页的翻译区域，**必须先点 `.tab[data-tab="trans"]`**。
> 设置页是子页签懒渲染，不切标签 DOM 里根本没有 `#local-model` / `#translation-scan-folder`，
> 所有元素断言都会「全部不存在」——那是探针漏了切页，不是按钮没渲染。

**变更记录**：2026-11-05 新建。记录提示词/采样 A/B 实测（套对话模板有害）、
`max_tokens` 在 447 字截断、`n_ctx=2048` 余量约 1600 字、
llama-cpp-python 无官方 CUDA wheel、本机为纯 CPU 版。
2026-11-15 补 §9（KB-TR-007）失效模型记录清理。
2026-11-15 补 §10（KB-TR-008）打包版翻译失效的两条成因、§11（KB-TR-009）模型操作区调整。


## 12. 实时字幕的滞后上界（KB-TR-010）

**现象**（2026-12-22 用户反馈）：改成 FIFO 顺序翻译后，实时扫描「很容易在翻译时卡住，
很多内容没朗读」；并补充「短语句对话很快，第一句还没翻译完，后面两句就上来了」。

**实测成本**（本机真实 GGUF + 真实 SAPI，`tts.rate=6`，见 `probe_rates.py` /
`probe_tts_short.py`）：

| 内容 | 翻译 | 朗读 | 单句总占用 |
| --- | --- | --- | --- |
| 短句 5 字符 | 0.27~0.35 s | 1.02 s（每句固定开销约 0.36 s） | 约 1.3 s |
| 长句 59 字符 | 1.09~1.14 s | 2.42~3.24 s | 约 4.0 s |
| 整段 373 字符（5 句） | 4.99 s | 约 20 s | 约 25 s |

字幕到达节奏由 `ocr.func3.scan_interval: 0.4` × `stable_frames: 2` 决定，
**最快 0.8 s 一句**；快对话实测可到 0.4~0.8 s 一句。超载比分别为约 1.6× / 5× / 30×。

**根因链**：

1. 处理速度结构性低于字幕速度——不是性能优化能补上的差额。
2. 旧版 `auto_translate_if_enabled()` 在队列为空时调 `tts.stop_current()`，每来一句
   新字幕就掐断上一句。副作用是**滞后被钳在 1 句以内**，但代价是截断 + 漏内容。
3. 改成 FIFO 后这个钳制点被删除，却**没有任何新的上界**：`request_queue` /
   `result_queue` 都无界，译文进 TTS 前不看时间戳 → 滞后单调增长（「卡住」）。
4. **滞后主要在播放端，不在翻译端**。`probe_bound2.py`（真实 GGUF + SAPI，6 句长
   字幕按 0.8 s 一句到达）实测：翻译侧滞后最大 2.3~3.2 s，但 6 句朗读需要约 17 s ——
   只钳翻译队列等于没修。
5. TTS 队列 `_SentenceQueue(maxsize=50)` 满了**静默丢最旧** → 长时间过载后开始
   「有些句子没读」。
6. 停止扫描既不清翻译队列也不停朗读（`do_toggle_scan` 停止分支原无
   `stop_current`）→ 停下后还在念几十秒前的字幕。

**已排除的方案：合并翻译**。实测 2 句合并 0.58 s vs 逐句 0.69 s（略好）、
3 句 1.07 s vs 1.04 s、6 句 2.37 s vs 2.08 s（更差）。每句固定开销只有约 0.28 s，
输出 token 才是主要成本，所以「积压后批量翻译」不是解法。

**修法**（用户 2026-12-22 选定「有界滞后，丢过期」）：一条预算
`translation.max_lag_seconds`（默认 6.0）同时管住两段队列。

- 两段都带 `enqueued_at`（`time.monotonic()`），取任务时判定是否过期。
- **翻译队列**（`controllers/translation_manager.py::_stale_age`）：模式属于
  `STALE_DROP_MODES = ("func3",)` + 队列里已有更新请求 + 超过预算，三条齐了才丢。
- **播放队列**（`core/tts.py::TTSManager._is_stale`）：`add(..., realtime=True)` +
  队列里还有更新的一句 + 超过预算，三条齐了才跳。
- 「后面还有更新的内容在等」这一条是**关键保护**：只剩这一句时（静态文档、最后一句
  字幕）再慢也必须读完，否则整段文字被拦腰截断——那正是上一轮「内容没朗读」的翻版。
- 漫画 / 游戏是顺序阅读的正文，漏一句就是丢内容：调用方不传 `realtime`，默认永不丢弃。
  调用点统一用 `mode in STALE_DROP_MODES` 判定，策略只有一处定义。
- `max_lag_seconds: 0` = 宁可滞后也全读（用户可选策略）。
- `reset_auto(mode)`：停止扫描 / 清区域时清该模式的自动请求与待播结果，并忘掉
  连续重复记录；**手动翻译与其它模式不受影响**。`qt_web/api.py` 的
  `do_toggle_scan` 停止分支与 `do_clear_scan` 调用它并 `stop_current()`。

**实测对照**（`probe_bound2.py`，2026-12-22，真实 GGUF + 真实 SAPI）：

| 策略 | 播放侧跳过 | 开口 | 播放侧最大等待 |
| --- | --- | --- | --- |
| `max_lag=6`（新默认） | 1 / 6 | 5 / 6 | **5.37 s**（≤ 预算） |
| `max_lag=0`（全读） | 0 / 6 | 6 / 6 | 8.41 s（越积越远） |

两种策略下「最后一句」都开口了——最新内容永不丢这一条在真实链路上成立。

**守门测试**：`tests/test_func3_scan_stability.py` 的
`TranslationLagBoundTest`（6 项，翻译侧）与 `TTSRealtimeLagBoundTest`（4 项，播放侧）。
反向验证共 21 项（⑭~㉑ 为本次新增），含「取消 no-newer 保护」「把漫画/游戏纳入丢弃」
「取消播放端跳过」三组关键反转。

**事故复盘（2026-12-23）**：`STALE_DROP_MODES` 最初写成 `TranslationManager` 的
**类属性**，而 `qt_web/main.py`、`qt_ui/bridge.py` 是用
`from controllers.translation_manager import STALE_DROP_MODES` 导入的 →
`_drain_translations()` 每轮都抛 `ImportError`，且异常发生在 `drain_results()`
**之后**，这一轮取出的结果（含手动翻译）全部丢失，界面一直停在「翻译中」。

三条结论，已写进代码与测试：

1. 跨层共享的常量一律**模块级**定义（`TranslationManager` 内部直接引用模块常量）。
2. UI 层的这类导入放**模块顶部**：导入时立刻暴露，而不是每帧轮询时才炸。
3. `_drain_translations()` 逐条 `try/except` 投递（`_deliver_translation`）：
   结果已经从队列取出，单条失败不能连累其余。

守门测试：`TranslationDeliveryTest`（6 项）。反向验证 ㉒（把常量收回类里）与
㉓（去掉逐条保护）都会让测试失败。本次事故合计反向验证 23 项。

## 13. 翻译结果的结构化（KB-PERF-044 A）

**旧约定的问题**：`drain_results()` 返回 `List[Tuple[str, str]]`，手动翻译失败时
`_report_manual_failure()` 往队列里塞 `("", mode)`。调用方唯一能用的判据是
「文本为空」，而空串本身也可以是合法的空译文——失败与空结果挤在同一个字段里，
界面要等下次改前端时才知道为什么「正在翻译…」停不下来。

**现在**：`controllers/translation_manager.py:27` 的 `TranslationResult(NamedTuple)`：

```python
class TranslationResult(NamedTuple):
    text: str
    mode: str
    ok: bool = True
    error: str = ""
```

- `_translate_and_queue` 成功分支入队 `TranslationResult(result, mode, ok=True)`；
- `_report_manual_failure(mode, error="")` 入队 `ok=False` + 可显示的失败原因；
- 自动翻译失败**不入队**（同一帧反复失败会刷屏），所以 `ok=False` 实际只来自手动翻译；
- `reset_auto` 的下标写法 `result[1]` 同步改成 `result.mode`。

**对外无需改动**：`qt_web/api.py:1406` `push_translate_result(text, error="")` 输出的
`{"type": "translate-result", "ok": bool(text), "text", "error"}` 字段不变，
`qt_web/web/js/pages/translate.js:104-110` 已在读 `msg.ok/text/error`，前端也没改。
`ok=bool(text)` 与 `outcome.ok` 在本链路上等价：`_translate_and_queue` 只在
`if result:` 为真时入队成功结果，失败一律空文本。

**守门测试**：`TranslationManagerTest.test_manual_failure_is_explicit_not_inferred_from_empty_text`、
`test_successful_translation_is_marked_ok`，以及 `TranslationDeliveryTest` 的
`test_manual_failure_reaches_the_page_with_the_reason`、
`test_failed_auto_result_is_not_spoken`。反向验证：把失败重新塞回 `("", mode)` 占位，
前两条必须变红。
