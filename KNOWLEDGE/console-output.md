# 控制台输出纪律（KB-GOT-016）

> 用户反馈日期：2026-11-16。状态：**已修复**。

## 1. 用户原话

> `[功能1控制器] 翻译未启用`，每次扫描后台总是输出这个信息，这不对，
> 还有后台应该输出扫描出来的结果才对。
> 有翻译时，应该输出扫描出来的结果和翻译结果。

三条要求，逐条对应三个缺陷：

| # | 用户要求 | 缺陷 |
|---|---|---|
| 1 | 别再刷「翻译未启用」 | 决策过程用了 `print` |
| 2 | 输出扫描结果 | 打印的是「历史记录数量」而非识别文字 |
| 3 | 有翻译时输出扫描结果 + 译文 | 译文只进 UI，控制台没有 |

## 2. 缺陷 1：把内部决策当成用户输出

`BaseController._speak()` 每次触发都会走三条分支之一（E/KB-PERF-044 之后
`_speak_or_translate` 只委托给它，扫描模式也走这里）：

```python
if self._show_result(...):   logger.debug("翻译已启用，跳过原文朗读")
elif not self._should_read(): logger.debug("朗读开关已关闭，跳过原文朗读")
else:                         logger.debug("翻译未启用，朗读原文")   # ← 曾每帧都刷
```

扫描模式（func3 / 漫画 / 游戏）下这函数**每确认一句就调一次**，
控制台被这条信息淹没，真正的识别结果反而看不见。

**修法**：三条分支全部改为 `logger.debug`。

**判据**：「这次做了什么决定」是**内部推理**，不是事件。
内部推理一律 `logger.debug`（默认级别不输出）；
只有**结果**和**真实异常**才是用户该看的。

> 注意：同文件里「停止朗读失败」这类 `print` 是正确的——那是真实异常。
> 修正时**不能**一刀切把所有 `print` 换成 logger，
> 否则用户就看不到错误了。

## 3. 缺陷 2：打印的不是扫描结果

`ScanModeController._on_text()` 原来打印：

```python
print(f"[{self.LABEL}] {self.history.get_history_summary()}")
```

而 `get_history_summary()` 返回的是：

```
历史记录数量: 1/20
  1. 今天天气不错
```

用户要的是**识别到的文字**，看到的却是内部计数。

**修法**：

```python
print(f"[{self.LABEL}] 扫描结果: {text}", flush=True)
if new_part != text:
    print(f"[{self.LABEL}] 新增片段: {new_part}", flush=True)   # 字幕滚动时
```

**四个入口都要改**（漏一个就还会缺）：

| 控制器 | 位置 | 说明 |
|---|---|---|
| `ScanModeController` | `_on_text` | 漫画 / 游戏默认实现 |
| `Func3Controller` | `_speak` | 视频字幕 |
| `GameModeController` | `_speak_new` | 打字机模式 |
| `MangaController` | `_on_text` | 继承基类 |

**两个位置上的讲究**：

- `Func3Controller._speak`：打印必须放在 `dedup.should_skip()` **之后**，
  否则慢字幕会每帧重复刷屏；
- `GameModeController._speak_new`：打印必须在**稳定确认之后**，
  不能放在 `_on_text`——打字机逐字输出时每帧文本都在变。

## 4. 缺陷 3：译文没有控制台输出

译文只在 `TranslationManager._translate_and_queue()` 产生，
之后进 `result_queue` → `qt_web/main.py::_drain_translations()` → 前端。
**控制台从来没有输出过译文。**

**修法**：在译文产生的唯一位置打印：

```python
if result:
    print(f"[翻译] 结果: {result}", flush=True)
    self.result_queue.put(TranslationResult(result, mode, ok=True))
```

因为这是译文产生的**唯一出口**，不会重复打印。

## 5. 修复后的控制台

**翻译未启用**（用户反馈的场景）：

```
（无输出）
```

**扫描到文字**：

```
[功能3] 扫描结果: 今天天气不错
[功能3] 扫描结果: 我们去公园吧
```

**有翻译**：

```
[功能3] 扫描结果: 今天天气不错
[翻译] 结果: [译文] 今天天气不错
```

复现脚本：`py -3.14 tools\smoke_console_output.py`

## 6. 守门测试与两个假阳性教训

`tests/test_console_output.py`（12 项）。反向验证：`tools/reverse_check_console.py`（3 项）。

写这组测试时踩到**两个假阳性**，都值得记住：

**假阳性 1：判据过粗**

最初写「`auto_translate_if_enabled` 函数里有 `print` 就失败」，
但该函数里「未知模式」「停止朗读失败」两条 `print` 是**正确的**。
判据必须精确到**那一行文案**，不能按函数粒度扫。

**假阳性 2：`assertIn` 抓不住删除**

最初写 `assertIn('result', body)` 来验证「译文被打印了」。
但函数里遍地都是 `result`，**把那行 print 删掉测试照样通过**——
反向验证直接暴露了它（显示「FAIL（回退后仍通过 = 守门无效）」）。

正确做法是 AST 定位「参数是插值了 `result` 的 f-string 的 print 调用」：

```python
for arg in call.args:
    if isinstance(arg, ast.JoinedStr):
        if 'result' in {n.id for n in ast.walk(arg) if isinstance(n, ast.Name)}:
            found = True
```

> **教训**：`assertIn` 验证「某段代码存在」时，只要匹配串短、
> 且符号在函数里高频出现，就一定是假阳性。
> **写完守门测试必须反向验证**——这一步抓出了本组测试里的两个无效断言。

## 7. 同类问题的排查清单

以后再看到「控制台信息不对」，先问三个问题：

1. 这条信息是**结果**还是**决策过程**？决策 → `logger.debug`。
2. 打印的变量**是不是用户真正想看的东西**？（`get_history_summary` vs `text`）
3. 这个位置是**唯一出口**吗？不是的话会不会重复打印？

---

# 二、`[配置] 已加载配置文件` 每 5 秒刷一次（KB-GOT-017）

> 用户反馈：2026-11-16。状态：**已修复**。

## 8. 症状与根因

> `[配置] 已加载配置文件: ...config.yaml` 为什么会**一直**有这个提示？

`Config._load_config()` 在成功读盘后 `print` 一行。问题在于这个函数的
调用频率远比想象的高：

| 调用方 | 频率 |
|---|---|
| `qt_web/voice_worker.py::_idle_exit_seconds(reload=True)` | **每 5 秒一次** |
| `qt_web/voice_pipeline.py::prepare()` | 每次点麦克风 |

只要语音进程活着，第一项就**永远在刷**。这不是「偶尔多一行」，是持续噪声。

**为什么参数是 5 秒**：`IDLE_REFRESH_SECONDS = 5.0` 是 KB-ASR-006 的设计——
用户在设置页改「闲置退出」下拉后无需重启语音进程即可生效。
这个设计本身是对的，**错的是成功路径的输出方式**。

## 9. 修法，以及一个反向的坑

| 路径 | 处理 | 理由 |
|---|---|---|
| 成功加载 | `logger.debug` | 正常状态，不是事件 |
| 文件不存在 | **保留 `print`** | 用户必须知道 |
| YAML 写坏 | **保留 `print`** | 用户必须知道 |
| 内容无效（非 dict） | **保留 `print`** | 用户必须知道 |

**这里有一个反向的坑**：修刷屏时容易一刀切把所有 `print` 换成 `logger`，
那样用户就再也看不到「配置文件写坏了」这种**必须动手修**的错误。
所以守门测试必须**双向**验证：

- 成功路径 → 不能有 print；
- 失败路径 → **必须仍有 print**。

`tools/reverse_check_config_output.py` 三个用例正好覆盖这两个方向（②③ 就是
「把失败路径也降成 logger」的反向检查）。

## 10. 守门测试与第三次假阳性

`tests/test_config_output.py`（10 项）。写的过程中又踩到两个假阳性：

**假阳性 A：按关键词扫，误伤 logger**
最初写 `for line: if '已加载' in line: fail()`，
结果 `logger.debug("[配置] 已加载配置文件: %s", ...)` 那行也含「已加载」，
**修复后反而报错**。
→ 判据必须精确到 `print` 调用节点，不能扫文本。

**假阳性 B：`assertIn('配置文件不存在', body)` 抓不住降级**
文案换成 `logger.debug` 后文字还在，测试照样通过——
反向验证显示「FAIL（回退后仍通过 = 守门无效）」。
→ 必须断言「存在一个 print 调用，其参数含该文案」。

```python
def _print_calls(self):
    ...  # 收集 _load_config 里所有 print 调用
assertTrue(any('配置文件不存在' in c for c in self._print_calls()))
```

**这是本系列第三次遇到同一类假阳性**（前两次见 §6）。归纳成一条规则：

> **凡是用字符串匹配验证「某段代码存在/不存在」的测试，写完必须做反向验证。**
> 匹配串越短、符号在函数里出现越频繁，假阳性概率越高。

## 11. 修复后的实测

```
反复 reload 10 次，输出: ''          ← 完全静默

不存在的配置路径:
  [配置] 配置文件不存在: ...不存在的配置.yaml   ← 失败照常可见
```

## 12. 高频路径上的 print 审计

修完后复查了 `voice_worker` 每 5 秒调用链上的全部 `print`，
只剩三种**真实异常**，均保留：

`core/config_manager.py::_load_config` 的「文件不存在 / 内容无效 / 加载失败」。

> 以后新增后台循环（扫描、轮询、热重载）时，默认契约是**静默成功**：
> 循环里的正常状态一律不输出，只有错误和用户可见结果才 print。

## 13. 变更记录

- **2026-12-23（KB-PERF-044 A）**：`result_queue` 元素由 `(result, mode)` 元组
  改为 `TranslationResult(text, mode, ok, error)`（`controllers/translation_manager.py:27`）。
  失败不再用 `("", mode)` 空串占位，改用 `ok=False` + `error` 显式表达；
  §4 的示例代码已同步。控制台输出本身（`[翻译] 结果: ...` / `[翻译] 模型无响应`）
  未变。
- **2026-12-23（KB-PERF-044 E）**：三条决策从 `_speak_or_translate` 搬到
  `BaseController._speak`（扫描模式 / 一次性朗读的唯一朗读出口），
  `_speak_or_translate` 只委托；§2 示例已同步。
  `Func3Controller._speak`（去重 + 打印 + 朗读）改名 `_speak_confirmed`，
  控制台输出位置不变（去重之后打印扫描结果）。
