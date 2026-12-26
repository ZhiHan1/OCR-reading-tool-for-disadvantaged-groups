# 热词链路把 torch 拖进 ONNX 路径（KB-PERF-022）

> 日期：2026-11-17。由 `/core-review` 子代理在架构评审中发现，本人独立复现并修复。

---

## 1. 问题：一条 import 抵消了 9.8 秒的优化成果

`core/hotwords.py` 里有两处**包内导入**：

```python
# 旧代码（_build 与 _similar_head 各一处）
from funasr.utils.postprocess_hotwords import build_postprocess_hotword_matcher
from funasr.utils.postprocess_hotwords import _to_pinyin_key
```

而 `apply_hotwords()` 的调用点在：

```python
# qt_web/voice_pipeline.py::_transcribe()
text = _clean_text(raw)
text = apply_hotwords(text)          # ← 三档引擎共用这一行
return filter_hallucination(...)
```

**三档共用**意味着：即使用户选的是 SenseVoice / Paraformer-ONNX
（设计目标就是「完全不碰 torch」），**第一次真正识别时仍会把 funasr + torch 拉回来**。

### 1.1 根因不在那个文件

`funasr/utils/postprocess_hotwords.py` 本身很轻：只 `import os/re/dataclasses/typing`，
`pypinyin`/`rapidfuzz` 还是函数内懒导入。

**慢的是 `funasr/__init__.py`**——里面有 `import_submodules(__name__)`，
任何 `from funasr.xxx import` 都会先执行包 `__init__`，递归导入整个包 → torch。

### 1.2 实测（本机 Python 3.14，2026-11-17）

| 方式 | 耗时 | torch | funasr | 模块数 | RSS |
|---|---|---|---|---|---|
| `from funasr.utils.postprocess_hotwords import ...` | **9.41 s** | ✓ | ✓ | 4470 | 515 MB |
| `spec_from_file_location` 按路径加载同一文件 | **0.03 s** | ✗ | ✗ | 102 | 74 MB |

**差 313 倍、模块数差 44 倍。**

### 1.3 真实链路端到端（`tools/verify_worker_e2e.py`）

| 指标 | 修复前 | 修复后 |
|---|---|---|
| 首次识别 | **9~11 s** | **0.35 s** |
| 二次识别 | — | 0.15 s |
| torch/funasr 加载 | ✓ / ✓ | **✗ / ✗** |
| 进程峰值 WS | 1.5 GB 量级 | **406 MB** |

识别结果不变：`'你好，今天天气很不错。'`

---

## 2. 为什么之前没发现（重要）

KB-PERF-016 把 SenseVoice 冷启动从 **11.75 s 压到 1.86 s**，
但那个测量**只覆盖了 `start`（准备模型 + VAD + 开麦克风）**，
**没有覆盖「第一次真正识别」**。

`_transcribe()` 只在有语音段时才会被调用，所以：

- 测 start → 1.86 s（看不到问题）
- 用户说第一句话 → 触发 hotwords → +9.4 s（用户实际感受）

**教训：性能测量必须覆盖「用户完整动作」，不能只测到「准备就绪」。**

---

## 3. 修法：按路径加载，绕过包 `__init__`

```python
def _load_matcher_module():
    """按文件路径加载 funasr 的热词匹配模块，绕过包的 __init__。"""
    import importlib.util
    import site
    from pathlib import Path

    for base in site.getsitepackages():
        target = Path(base) / "funasr" / "utils" / "postprocess_hotwords.py"
        if not target.is_file():
            continue
        spec = importlib.util.spec_from_file_location(
            "_ocr_hotword_matcher", str(target))
        if spec is None or spec.loader is None:
            continue
        module = importlib.util.module_from_spec(spec)
        sys.modules.setdefault("_ocr_hotword_matcher", module)
        spec.loader.exec_module(module)
        return module
    return None
```

配套：`_MATCHER_MODULE` / `_MATCHER_TRIED` 双标志做**懒加载 + 只尝试一次**
（避免每次识别都 stat 目录），`_build()` 与 `_similar_head()` 都改用 `getattr(module, ...)`。

### 3.1 等价性已验证

按路径加载与包内导入**匹配结果完全一致**：
四句测试文本（`用纸朴青言…`、`这批因极铜…`、`细胞线…`、`用GPE…`）
逐句比对 `apply_text()` 输出与命中项，完全相同。

---

## 4. 守门测试

`tests/test_hotword_no_torch.py`（11 项）：

| 测试 | 守住什么 |
|---|---|
| `test_torch_not_loaded` | `apply_hotwords` 后 `sys.modules` 不得有 torch |
| `test_funasr_not_loaded` | 同上，funasr |
| `test_first_call_is_fast` | 首次调用 < 3 s（修复前 9.38 s） |
| `test_module_count_reasonable` | 模块数 < 1500（4470 = torch 全家桶） |
| `test_no_funasr_import_in_hotwords` | **AST** 检查无 `funasr.*` 导入 |
| `test_uses_by_path_loader` | 必须用 `spec_from_file_location` |
| `test_loader_is_lazy_and_cached` | 必须懒加载且只尝试一次 |
| `test_matcher_builds` / `test_explicit_mapping_still_applies` / `test_pinyin_key_available` | 功能没坏 |

反向验证 `tools/reverse_check_hotword_torch.py`（3 项，全部 PASS）。

### 4.1 又一次同类假阳性（第 8 次）

`test_no_funasr_import_in_hotwords` 最初按行匹配 `startswith('from funasr')`，
结果命中了**我在文档字符串里写的反例**：

```
从 funasr.utils.postprocess_hotwords import ...      9.41 s  torch✓ ...
```

测试自己失败。改用 **AST 检查真实 Import/ImportFrom 节点**才可靠。

> **本项目第 8 次踩「用文本匹配验证代码存在/不存在」的坑。**
> 规则再确认一次：**验证代码结构必须用 AST；文本匹配只配用于断言“某字符串出现在用户可见输出里”**。

---

## 5. 复现

```powershell
py -3.14 tools\verify_hotword_torch.py      # 单点：apply_hotwords 是否拉 torch
py -3.14 tools\verify_hotword_bypass.py     # 对比包内导入 vs 按路径加载
py -3.14 tools\verify_worker_e2e.py         # 真实链路：prepare → 首次识别
py -3.14 -m unittest tests.test_hotword_no_torch -v
py -3.14 tools\reverse_check_hotword_torch.py
```

---

## 6. 对既有结论的修正

| 文档 | 原结论 | 修正 |
|---|---|---|
| KB-PERF-016 | SenseVoice 首次加载 11.75 s → **1.86 s** | 1.86 s 只是 **start**；**首次识别另需约 9.4 s**（本条修复后降到 0.35 s） |
| KB-ASR-020 | worker 常驻 334~347 MB | 那是**未识别过**的状态；识别一次后因 torch 会到 1.5 GB 量级 |
| perf-memory-tiers | 暖进程档 60 MB | 前提是**没被 torch 污染**；否则 `release_model` 降不到 60 MB（torch 进程内卸载无效，KB-PERF-004） |

**修复后这些数字才真正成立。**
