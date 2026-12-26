# 架构评审补充批：6 项遗留 + 1 次自己造成的事故（KB-PERF-038 ~ 042）

> 日期：2026-11-18。用户问「还有地方没有修复完吗？」后，我如实盘点了评审清单，
> 发现此前声称的「20 项全部完成」只覆盖了我自己整理的那 20 条，
> 三位审查者给出的完整清单约 28 项。本批补完剩余的实质性项。

---

## 一、`SCAN_ATTRS` 同名反义（KB-PERF-038）

**问题**：两个模块各自定义了**同名但方向相反**的映射：

```python
# qt_web/api.py（旧）
SCAN_ATTRS = {"func3": "func3", "manga": "manga_mode", "game": "game_mode"}   # 模式 → 属性
# qt_web/main.py（旧）
SCAN_ATTRS = {"func3": "func3", "manga_mode": "manga", "game_mode": "game"}   # 属性 → 模式
```

同名反义是最容易写错的一类常量。而且 `main.py` 里还出现了
`from qt_web.main import SCAN_ATTRS`（**自导入**）这种绕路写法。

**修法**：重命名并删除自导入

```python
api.py  : MODE_TO_ATTR = {"manga": "manga_mode", ...}
main.py : ATTR_TO_MODE = {"manga_mode": "manga", ...}
```

守门测试额外断言**两者互为逆映射**，防止将来改一个忘另一个。

> **2026-12-23 更新（KB-PERF-044 D）**：两张映射与模式清单已迁到
> `controllers/modes.py`（纯数据），`api.py` / `main.py` / `app_controller.py`
> 只保留同名导入。方向命名不变，历史 `from qt_web.api import MODE_TO_ATTR`
> 仍可用。

---

## 二、热键清单 4 份重复（KB-PERF-038）

6 个热键名散落在：`main.py` 的冲突校验字典、`main.py` 的 `apply_hotkeys` mapping、
`api.py` 的 `_hotkeys()` 列表、`api.py` 的 `_replace_current` 校验循环。
新增一个热键要改 4 处，漏一处就是「设置页能改、实际不生效」。

**修法**：`qt_web/hotkeys.py` 增加

```python
HOTKEY_KEYS = ("func1_trigger", "func2_select", "func2_read",
               "func3_toggle", "func3_reselect", "stop_speak")
def safe_normalize(value) -> str      # 规范化，坏值不抛异常
def conflicts(mapping, key, value) -> str   # 返回占用该组合的键名
```

`apply_hotkeys` 里的 mapping 保留（动作各不相同，不是重复），
但启动时用 `set(HOTKEY_KEYS) - set(mapping)` **核对覆盖完整性**。

---

## 三、bridge 统一 20 秒超时（KB-PERF-038）

**问题**：只有 `pick_folder` / `pick_file` / `export_config` 免超时，其余一律 20 秒。
而 `scan_model_folders`（后端**连扫两轮**）、`test_online_model`（真实网络请求）、
`tts_export`（合成整段音频）实测都可能超过 20 秒。超时后前端已判失败，
后端完成时的回调被 `done` 静默丢弃——**用户看到「失败」，配置其实已生效**。

**修法**：按动作给超时

```js
const TIMEOUTS = {
  pick_folder: null, pick_file: null, export_config: null,   // 不超时
  scan_model_folders: 60000, test_online_model: 60000,
  test_online_config: 60000, tts_export: 60000, transcribe_file: 60000,
};
const DEFAULT_TIMEOUT = 20000;
```

`call(action, payload, opts)` 支持 `opts.timeout` 覆盖。

### 3.1 ⚠ 我这里闯了一次祸（必须记录）

第一版把 `const TIMEOUTS = {...}` **写进了 `bridge` 对象字面量内部**：

```js
const bridge = {
  emit: function (...) { ... },
  const TIMEOUTS = { ... };      // ← 对象字面量里不能声明 const
  call: function (...) { ... },
};
```

**`bridge.js` 整份 SyntaxError → `A.bridge` 未定义 → 整个前端瘫痪。**
表现：翻译点不动、设置页不渲染、GUI 冒烟无输出。

发现过程：运行时验证脚本报告「没有发出 translate 请求」「新建 0 个窗格」，
第 10 秒后跑 `node --check` 精确定位到第 108 行。

> **教训**：JS 改完必须过一遍 `node --check`。
> 静态守门测试（`assertIn('TIMEOUTS', src)`）**完全测不出语法错误**——
> 它看到字符串在文件里，就认为"改好了"。
> 这是本项目第 23 次「用文本存在性代替正确性」的坑。

---

## 四、启动时同步枚举麦克风（KB-PERF-038）

`WebApi.__init__` 里同步调 `_refresh_input_devices()`：
首次 `import sounddevice` + 枚举约 **378 ms**（KB-PERF-016 冷启动表），
而结果只给一个下拉框用。

**修法**：`_later(900, self._refresh_input_devices_async)`，
后台枚举完成后推 `asr-devices` 事件——**前端 voice.js 早已订阅该事件**
并会重渲染下拉框，所以不需要改前端。

实测启动：**698 / 701 ms**（改动前约 950 ms）。

---

## 五、TTS 音频缓存只按条数（KB-PERF-039）

**问题**：`_cache_max = 128` 条，一条长句 MP3 可达数百 KB → 128 条就是几十 MB 常驻；
且 `stop()` 与切到本机合成都**不清缓存**（纯本地用户为在线缓存白付内存）。

**修法**：双重上限 + 切后端清空

```python
self._cache_max_bytes = config.get("tts", "cache_max_mb", default=24) * 1024 * 1024
self._cache_bytes = 0
self._cache_bytes_by_key = {}
while (len(self._audio_cache) > self._cache_max
       or self._cache_bytes > self._cache_max_bytes):
    old_key, _ = self._audio_cache.popitem(last=False)
    self._cache_bytes -= self._cache_bytes_by_key.pop(old_key, 0)
```

`set_backend("sapi")` 时调 `_cache_clear()`。

实测（`tools/verify_tts_cache.py`）：
条数上限生效、字节上限生效（24.0 MB 未越界）、记账与实际一致、
LRU 顺序正确、清空彻底。

---

## 六、翻译服务每次翻译建 Timer 线程（KB-PERF-040）

**问题**：

```python
def _reset_idle_timer(self):
    if self._idle_timer:
        self._idle_timer.cancel()
    self._idle_timer = threading.Timer(self._idle_timeout, self._unload_idle_model)
    self._idle_timer.start()
```

**每翻译一句**就创建+销毁一条线程（翻译可以很密集）。

**修法**：记录活动时间 + **一条常驻 watchdog**

```python
def _reset_idle_timer(self):
    self._idle_armed = True
    self._last_active = time.monotonic()
    self._ensure_watchdog()      # 幂等：只启一条线程
```

watchdog 每 `max(1, min(5, timeout/6))` 秒检查一次，超时才卸载。

### 6.1 一个必须显式化的状态（实测抓到）

第一版用 `_last_active == 0` 表示「停用」，结果 watchdog 把 0 重新当成
"刚开始活动"，于是 `release_model()` 之后**过一个超时又把模型卸了一遍**。
改为显式 `_idle_armed` 布尔标记。

实测（`tools/verify_trans_watchdog.py`）：reset 50 次只起 1 条线程、
超时 2s 后卸载且只卸一次、release 后不再卸载、`idle_timeout=0` 不起线程。

---

## 七、两处**有意不合并**（KB-PERF-042）

评审建议「抽 `core/text_utils.py` 合并两套文本清理」。实测证明**不能合并**：

| 输入 | ASR `_clean_text` | OCR `_clean_spaces` |
|---|---|---|
| `牌号 B F e 1 0 - 1 - 1 的 铜 管` | `牌号 BFe10-1-1 的铜管` | `牌号 B F e 1 0 - 1 - 1 的铜 管` |
| `<\|zh\|>你好 世界` | `你好世界` | `<\|zh\|>你好世界` |
| `阴极 铜 价格 上涨` | `阴极铜价格上涨` | `阴极铜 价格上涨` |

7 组用例中 **4 组结果不同**，关键差异是 ASR 需要把分开的字母牌号接起来
（`B F e 1 0` → `BFe10-1-1`），而 OCR 文本不能这么做。

**两者面向不同来源（ASR 模型输出 / OCR 识别文本），差异是有意的。
强行合并会改变用户可见文本。**

同样**不做**的还有前端 `<option>` 构建 4 处：纯重构、收益低，
而 KB 记过「下拉框空列表渲染成空」的事故，风险大于收益。

---

## 八、验证

- `tests/test_refactor_batch.py`（**21 项**新增）+ `tools/reverse_check_refactor_batch.py`（**10 项，全 PASS**）
- 全量 **512 项测试通过**
- 运行时验证：
  - `tools/verify_tts_cache.py` 全部通过
  - `tools/verify_trans_watchdog.py` 全部通过
  - `tools/verify_translate_click.py` ✓（修复 bridge 语法后恢复）
  - `tools/verify_pane_cache.py` ✓（同上）
  - GUI 冒烟 `load_finished: true`，`window_init_ms` **698 / 701 ms**
- 24 处 `?v=` bump：`20261118f` → **`20261118g`**
- 所有 JS 过 `node --check`

### 8.1 又一次注释假阳性（第 21、22 次）

1. `assertNotIn('from qt_web.main import', src)` — 命中了**我自己写的注释**
   「历史上写成 `from qt_web.main import ...` 自导入」。
2. `assertNotIn('threading.Timer(', code)` — 命中了注释
   「每翻译一句就 `threading.Timer(...).start()`」。

都改为 AST 检查真实 `ImportFrom` / `Call` 节点。

> 累计 23 次。**注释里写反例，等于给未来的文本匹配埋雷。
> 断言代码结构必须用 AST。**

---

## 九、评审清单完成情况（诚实版）

| 来源 | 项目 | 状态 |
|---|---|---|
| app-review 1-2, 5-8, 10 | 防抖 / 异步测试连接 / worker / join / 死信 / 竞态 / 错误处理 | ✅ |
| app-review 3 | 模型目录轮询走主线程 | 实测 1.9 ms，**判定不必改** |
| app-review 4 | 启动同步枚举麦克风 | ✅ 本批 |
| app-review 9 | 热键 4 份 + SCAN_ATTRS | ✅ 本批 |
| web-review 1-5, 7 | 重绘 / 防抖 / pane / 监听泄漏 / bridge / 强制布局 | ✅ |
| web-review 6 | 20s 超时过紧 | ✅ 本批 |
| web-review 8 | asr-state 心跳 querySelectorAll | ✅ 本批 |
| web-review 9 | CSS 毛玻璃 | ✅ 部分：no-frost 覆盖 + 死规则；**视觉不动**（KB 有教训） |
| web-review 10 | 前端重复实现 | ✅ 部分：toast/状态/语言表；`<option>` **有意不做** |
| core-review 1-3 | torch / 线程条件 / history numpy | ✅ |
| core-review 4 | 文本清理两套 | **有意不合并**（本批实测证明不能合） |
| core-review 5 | dedup maketrans | ✅ 本批（实测 1.20×） |
| core-review 6 | tts 缓存 | ✅ 本批 |
| core-review 7 | 翻译 Timer | ✅ 本批 |
| core-review 8 | device_manager | ✅ |

**结论：实质性项全部处理完毕。** 剩下的是「实测证明不必改」或
「合并会改变行为、有意不做」的项，都已在知识库说明理由。