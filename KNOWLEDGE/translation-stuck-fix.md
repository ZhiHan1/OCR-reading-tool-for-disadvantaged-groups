# 翻译卡在「翻译中…」：重构留下的悬空引用（KB-PERF-033）

> 日期：2026-11-18。**用户报告的 bug，根因是我自己上一轮重构造成的。**

---

## 一、现象

用户报：**「翻译模型一直卡在正在翻译界面」**。

点「翻译」后状态永远停在「翻译中…」，不返回结果、不报错。

---

## 二、根因：把表搬走了，却没改引用

上一轮做前端重复实现收敛（KB-PERF-030）时，我把语言码表从
`translate.js` / `settings.js` 收敛到 `ui/components.js`：

```js
// 删除前（translate.js）
const CODES = { 自动检测: "auto", 英语: "en", ... };
```

**但漏改了引用它的地方**：

```js
// translate.js:85-86（残留）
source: CODES[A.qs("#tr-source", root).value] || "auto",
target: CODES[A.qs("#tr-target", root).value] || "zh",
```

于是点击「翻译」时：

```js
setStatus("翻译中…");          // ① 状态先设上了
A.bridge.call("translate", {
  source: CODES[...],          // ② ReferenceError: CODES is not defined
  ...
});
```

**② 抛异常 → `bridge.call` 从未执行 → 没有任何结果回来 → 状态永远停在「翻译中…」。**

### 2.1 还有第二处（同一次重构的另一个漏网之鱼）

```js
// settings.js:881（残留）
applySetting('set_config', { ..., value: LANG_CODES[el.value] || item[2] });
```

在设置页改语言时同样抛 `ReferenceError` → **改了没反应**（静默失效）。

---

## 三、为什么之前的测试没拦住

| 当时有的检查 | 为什么漏了 |
|---|---|
| `tests/test_frontend_dedupe.py` | 只断言「页面不再**本地定义**这张表」，**没断言引用还能解析** |
| `tools/smoke_gui.py` | 只检查六页**渲染成功**，**不点任何按钮** |

两类检查都停在「结构上"没有了"」这个层面，没有覆盖「用起来还能不能跑」。

---

## 四、修法

```js
// translate.js
source: C.langCode(A.qs("#tr-source", root).value),
target: C.langCode(A.qs("#tr-target", root).value) || "zh",

// settings.js
value: C.langCode(el.value) || item[2],
```

---

## 五、新增两类真正能拦住它的验证

### 5.1 静态：悬空引用扫描（`tests/test_frontend_refs.py`，8 项）

对每个「已搬到共享模块」的标识符（`CODES` / `LANG_CODES` / `LANGS`），
扫描**除定义文件外**的所有页面 JS，用正则（并**先剥掉注释**）找出裸引用：

```python
pattern = r'(?<![\w.])\b' + name + r'\b'   # 前面不是点号 → 是裸引用
```

`C.langCode(...)` / `A.components.LANGS` 这类带点号的访问是合法的，不会误报。

> 踩坑：第一版把 `ui/components.js` 也扫进去了，而那里正是**定义处**，
> 测试自己报自己。必须排除定义文件。

### 5.2 运行时：真实点击（`tools/verify_translate_click.py`）

真的起 QWebEngine、真的加载 `index.html`、**真的点 `#tr-go`**，
桩掉 `bridge.call` 记录请求，检查：

- 点了之后状态不能停在「翻译中…」
- 必须真的发出 `translate` 请求
- 结果要回填到输出框
- 页面不能有 JS 错误

修复后结果：

```
点击时状态: '翻译中…'
点击后状态: '翻译完成'
输出框内容: 'MOCK-TRANSLATED'
发出的请求: ['translate']
页面 JS 错误: []
```

### 5.3 反向验证：证明测试真能抓住原 bug

把修复回退成 `CODES[...]`，同一脚本立刻复现用户现象：

```
点击后状态: '翻译中…'                                    ← 卡死
发出的请求: []                                            ← 根本没发
JS 错误:    ['Uncaught ReferenceError: CODES is not defined']
```

**这才是有效的验证**——不是"改完看起来对"，而是"改前必定被抓到"。

---

## 六、教训

1. **重构搬移符号时，必须全量搜索引用，而不是只搬定义。**
   只搬定义 + 只测"定义没了"，等于给自己埋雷。
2. **结构测试 ≠ 功能测试**：断言"没有本地定义"和"功能还能跑"是两件事。
   涉及用户交互的页面，必须有**真实点击**级别的验证。
3. **GUI 冒烟只覆盖渲染**，覆盖不了任何点击逻辑。
   本项目的翻译、语音、设置按钮都走 `bridge.call`，都可能因同类错误静默失效。

---

## 七、给后续的检查清单

移动/重命名前端符号时：

```powershell
# 1) 改完先全仓搜引用（含注释干扰，人工确认）
Select-String -Path qt_web\web\js\**\*.js -Pattern '\bOLD_NAME\b'

# 2) 跑静态悬空引用检查
py -3.14 -m unittest tests.test_frontend_refs -v

# 3) 跑真实点击验证
py -3.14 tools\verify_translate_click.py

# 4) 反向验证（回退一处，确认测试会失败）
py -3.14 tools\reverse_check_frontend_refs.py
```

---

## 八、验证与版本

- 全量 **460 项测试通过**
- 真实点击验证通过（状态推进 / 请求发出 / 结果回填 / 无 JS 错误）
- GUI 冒烟通过（`window_init_ms` 842）
- 前端 24 处 `?v=` bump：`20261118c` → **`20261118d`**