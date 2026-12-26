# 前端重复实现收敛（KB-PERF-030）

> 日期：2026-11-18。架构评审发现，本轮已实施。

---

## 一、三处**真实**重复

### 1.1 `toast` / `alert`（app.js）

两段约 **90% 相同**的代码，只有三处差异：

| | `toast(text, ok)` | `alert(text)` |
|---|---|---|
| 颜色 | 绿 / 红（按 `ok`） | 固定红 |
| 停留 | 2.2 s | **12 s**（模型缺失提示要让用户看清路径） |
| 换行 | 无 | **`max-width:420px` + `pre-wrap` + `break-all`** |

差一点就各写一遍——**改样式时必须记得改两处，漏一处就不一致**。

**修法**：合并为 `showToast(text, opts)`，两个公开函数只负责传参：

```js
function showToast(text, opts) {
  opts = opts || {};
  ...
  const color = opts.color || (opts.ok === false ? "var(--ink-rose)" : "var(--ink-green)");
  item.style.cssText = (opts.wrap ? TOAST_WRAP_STYLE : "") + TOAST_BASE_STYLE + "color:" + color + ";";
  ...
  }, opts.duration || 2200);
}
function toast(text, ok) { showToast(text, { ok: ok }); }
function alert(text) { showToast(text, { duration: 12000, wrap: true, color: "var(--ink-rose)" }); }
```

**`A.toast = toast` 保留**，调用方不需要改任何一处。
`wrap` 分支额外带了 `padding:12px 16px`（alert 原版内边距略大），保证外观不变。

### 1.2 `setStatus`（translate.js 与 tts.js）

两处**逐字相同**：

```js
function setStatus(text, kind) {
  if (!status) return;
  status.textContent = text;
  status.style.color =
    kind === "err" ? "var(--ink-rose)" : kind === "ok" ? "var(--ink-green)" : "";
}
```

`settings.js` 还有 **6 处**内联 `msg.style.color = "var(--ink-green)"` 等价写法。

**修法**：`ui/components.js` 新增

```js
const STATUS_COLORS = { ok: "var(--ink-green)", err: "var(--ink-rose)" };

function paintStatus(el, text, kind) {
  if (!el) return;
  el.textContent = text == null ? "" : String(text);
  el.style.color = STATUS_COLORS[kind] || "";
}
```

页面改为一行委托；settings.js 的内联上色全部改走 `C.paintStatus`。

### 1.3 语言码表（translate.js `CODES` vs settings.js `LANG_CODES`）

同一张表的两份副本：

```js
// translate.js
const CODES = { 自动检测: "auto", 英语: "en", 中文: "zh", ... };
function nameOf(code) { ... }

// settings.js
const LANG_CODES = { 自动检测: "auto", 英语: "en", 中文: "zh", ... };
function langName(code) { ... }
```

两处都得跟着后端 `core/language_utils.py` 的 `LANG_NAMES` 一起改，
**漏改一处就会出现「设置页能选、翻译页不认」这类漂移**。

**修法**：放到 `ui/components.js`——它本来就持有 `LANGS`（显示名列表），
把代码映射放同一处，**显示名与代码同源**：

```js
const LANG_CODES = { 自动检测: "auto", 英语: "en", ... };
function langName(code) { ... }   // code → 显示名（未知回退"自动检测"）
function langCode(name) { ... }   // 显示名 → code（未知回退 auto）
```

translate.js / settings.js 各改成一行引用。

---

## 二、被排除的「假重复」（没动）

| 位置 | 为什么不算重复 |
|---|---|
| voice.js `setTalkStatus(text, recording)` | 还要切换按钮 `recording` class，语义不同 |
| settings.js `setText(sel, text)` | 按**选择器**取元素、无 `kind` 概念，语义不同 |

**判断标准**：只有「同样输入 → 同样输出 → 同样副作用」才算重复。
名字像不等于实现像。

---

## 三、守门测试与反向验证

`tests/test_frontend_dedupe.py`（15 项）+ `tools/reverse_check_frontend_dedupe.py`（6 项，全 PASS）。

覆盖：toast 只有一个容器创建点、`showToast` 存在、两个包装函数都委托、
alert 保留 12 s 与换行、`A.toast` 公开接口不变、`paintStatus` 存在且导出、
两个页面都用共享实现、页面里不再有重复三元/内联上色、
`LANG_CODES` 只定义一次、两个页面不再自带副本、语言表覆盖后端全部语言、
`langOptions` 未被改坏。

### 3.1 又一次前缀假阳性（第 18 次）

`test_defined_once` 最初写 `src.count('const LANG_CODES') == 1`。
反向验证时把定义改名成 `const LANG_CODES_DISABLED = {`，
**字符串仍含该前缀**，`count` 依然是 1 → 测试照样通过。

改用**词边界**正则：

```python
hits = re.findall(r'\bconst LANG_CODES\b', src)
```

`\b` 在 `S` 与 `_` 之间不成立（`_` 是单词字符），所以 `LANG_CODES_DISABLED` 不会误匹配。

> 累计 18 次。前缀匹配是这类假阳性的最大来源——
> **凡是断言"某标识符存在"，一律加词边界或用 AST。**

---

## 四、验证结果

- 428 项测试通过（新增 15 项）
- 前端渲染 PASS（`<div> 开: 26  关: 26  差值: 0`）
- **GUI 冒烟 6 个页面全部 `ok`**（改动面涉及 4 个 JS 文件，这一步不能省：
  JS 语法错误会导致整页渲染失败）
- `?v=` 24 处统一 bump 到 `20261118b`

---

## 五、进度

架构评审 20 项，已修 **16 项**。剩余 4 项：

> 2026-12-23 复核：以下条目均已落地或有意保留。本文 §一 的三处重复（toast/alert、`paintStatus`、`LANG_CODES`）已收敛（KB-PERF-030，`app.js:30,62-70`、`components.js:240,275-284`）；前端 `<option>` 构建 4 处有意不做（`refactor-batch.md` §七）。

| 项 | 前置条件 |
|---|---|
| 设置页切页签重建 1~7 个 pane + 订阅累积 | 已修（KB-PERF-034，`qt_web/web/js/pages/settings.js:1370,1392-1398`） |
| 语音 worker 100 Hz 空转 + 每 5 秒两次 `reload_config` | 已修（KB-PERF-032/035，`qt_web/voice_worker.py:100-104,112-153`；活动期 100 Hz 有意保留） |
| 主线程 `join` 最长 1.5 s | 扫描线程 join 已 1.5→0.5 s（KB-PERF-036，`controllers/scan_mode_controller.py:272,314`）；`qt_web/voice_session.py:89` 的 `waitForFinished(1500)` 有意保留 |
| `device_manager` 同步跑 `nvidia-smi` | 主线程路径已绕开（KB-PERF-031，`qt_web/api.py:115-134,1250-1264`，`core/device_manager.py:278-295`） |
| CSS 模糊层 / `no-frost` 覆盖不全 | 已修（KB-PERF-037，`tokens.css:205`、`pages.css:11`、`panels.css:147-148`、`light-overrides.css:43`） |