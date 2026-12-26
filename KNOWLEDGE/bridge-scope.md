# bridge 加固、监听泄漏与合并重绘（KB-PERF-024）

> 日期：2026-11-17。架构评审发现，本轮已实施。

---

## 一、bridge 的三个缺陷

`qt_web/web/js/core/bridge.js`

### 1.1 `on()` 返回 bridge 而不是退订函数

```js
// 修复前
on: function (evt, fn) {
  ...
  if (activeScope) activeScope.push(off);
  return bridge;          // ← 调用方拿不到 off，无法单独退订
}
```

只能靠页面作用域整体释放；局部退订无路可走。

**修法**：`return off;`。已确认全仓没有 `bridge.on(...).xxx` 的链式调用，改动安全。

### 1.2 `activeScope` 是单变量 → 第二次 beginScope 让第一个作用域孤儿化

```js
// 修复前
let activeScope = null;
beginScope: function () {
  const scope = [];
  activeScope = scope;        // ← 覆盖写
  return function () { ...; if (activeScope === scope) activeScope = null; };
}
```

第二次 `beginScope()` 把 `activeScope` 指向新作用域，**第一次的订阅再也无法被释放**。

**修法**：改成作用域**栈**：

```js
const scopeStack = [];
function currentScope() {
  return scopeStack.length ? scopeStack[scopeStack.length - 1] : null;
}
```

释放时按 `indexOf` + `splice` 从栈里摘掉自己（而不是只判断「我是不是栈顶」）。

### 1.3 `emit()` 遍历活数组 + `off()` 用 splice → 跳过 handler

```js
// 修复前
emit: function (evt, payload) {
  const list = handlers[evt] || [];
  for (let i = 0; i < list.length; i++) { list[i](payload); }   // ← 活数组
}
```

若某个 handler 在回调里触发退订（**典型场景**：回调里调 `router.refresh()`
→ `disposeCurrent()` → 释放本页订阅），后面的 handler 会**被跳过一格**。

**修法**：遍历快照 `const snapshot = list.slice();`。

---

## 二、`window` / `document` 上的监听不受作用域管辖

`A.bridge.beginScope()` 只收集 **`bridge.on`** 的退订函数；
而 `A.on()` 只是裸 `addEventListener`，**注册不进作用域**。

语音页因此泄漏：

```js
// 修复前（每进一次语音页就多一份，且闭包扣着整页 DOM）
A.on(window, 'blur', stopRec);
A.on(document, 'visibilitychange', function () { if (document.hidden) stopRec(); });
```

后果不只是内存：**一次 blur 会触发多次 `stopRec`**。

**修法**：
1. `bridge` 暴露 `registerCleanup(off)`，把「登记退订」这条通道开放给 DOM 层；
2. `dom.js` 新增 `A.onScoped(node, ev, fn, options)`，在 `addEventListener`
   的同时把 `removeEventListener` 压进当前页面作用域；
3. 语音页这两处改用 `A.onScoped`。

附带收益：`home.js` 里为绕开同一问题手写的幂等守卫 `root.dataset.homeBound`
将来可以收敛掉（本轮未动）。

---

## 三、首页一次点击 = 7 次整页重建

**后端**一个动作会连发多条推送：

```python
def _push_regions(self):
    self._push({"type": "regions", **flags})                      # 无人消费
    for mode, has_region in flags.items():
        self._push({"type": "region-changed", ...})               # 4 条
```

一次「启动」= 4 条 `region-changed` + 3 条 `scan-state`（+ 2 条死信）。

**前端**每条都整页重建：

```js
A.bridge.on("region-changed", function (msg) {
  A.state.regions[msg.mode] = !!msg.has_region;
  if (A.router.current() === "home") A.router.refresh();   // ← 每条一次
});
```

每次 `refresh()` = `innerHTML` 重建全部卡片 + `bindCommon` + `sidebar.setActive`
（含多次布局读取）+ `nav.page()` IPC。**一次点击 7 遍。**

**修法**：`router.requestRefresh()` 用 `requestAnimationFrame` 合并同一帧的请求：

```js
requestRefresh: function () {
  if (refreshPending) return;
  refreshPending = true;
  const run = function () {
    refreshPending = false;
    if (A.router.current()) A.router.refresh();
  };
  if (typeof requestAnimationFrame === "function") requestAnimationFrame(run);
  else setTimeout(run, 16);
}
```

语义与 `refresh()` 完全一致，只是延后到帧边界。`app.js` 三处改为 `requestRefresh()`。

---

## 四、验证与其局限（重要，必须说清）

### 4.1 已验证

- `tests/test_bridge_scope.py`（12 项静态守门）：作用域是栈 / `on()` 返回 off /
  `emit` 遍历快照 / `onScoped` 存在且登记 cleanup / 语音页用 `onScoped` /
  `requestRefresh` 用 rAF + pending / `app.js` 三处不再裸 refresh。
- `tools/reverse_check_bridge_scope.py`（6 项，全部 PASS）。
- 全量 377 项测试通过、GUI 冒烟 8 项 `ok`。

### 4.2 **未能验证的部分（如实说明）**

我写了一个 Node 探针想实测「一次操作触发几次重绘」，**结果是无效的**：

```
实测: 0 次  ← 不是「合并生效」，而是路径根本没跑
```

原因：`router.js` 内部用自己的闭包变量 `current`（从未 `go()` 过则为 `null`），
`requestRefresh` 里 `if (A.router.current())` 直接短路。
**0 次说明探针没有执行目标路径**，不能作为「合并生效」的证据。

该探针已删除。**结论**：

- 静态守门 + 反向验证**能**证明「代码按预期结构存在、回退后测试失败」；
- **不能**证明运行时行为（实测重绘次数、监听是否真的回收）。

**要真正验证这两条，必须真机测**：

```powershell
py -3.14 web_entry.py
# 1) 首页点一次「启动」，用 Qt 开发者工具或 F12 观察是否只有一次重绘
# 2) 反复进出「语音输入」页 10 次，在控制台执行
#      getEventListeners ? getEventListeners(window) : 'devtools only'
#    或埋点统计 window 上 blur 监听数量是否恒为 1
```

> **教训**：探针「通过」但数字不对（这里是 0 而不是预期的 1）时，
> 第一反应应该是「探针没跑到目标路径」，而不是「优化生效了」。
> **0 次和 1 次都不是 7 次，但只有 1 次能证明合并有效。**

---

## 五、版本号

改了 `bridge.js` / `dom.js` / `router.js` / `app.js` / `voice.js` →
`index.html` 24 处 `?v=` 统一 bump：`20261117d` → **`20261117e`**。

---

## 六、本批之后仍未做的

| 项 | 状态 |
|---|---|
| 一次性 OCR 每次点击新建线程（竞态） | 未做，需引入单线程池 |
| 错误处理不一致（3 处「假成功」） | 未做 |
| 设置页切页签重建 1~7 个 pane + 订阅累积 | 未做，风险中等，需按 KB-WEB-009 回归 |
| `groupRows` 排序里反复 `getBoundingClientRect` | 未做 |
| CSS 模糊层 / `no-frost` 覆盖不全 | **先测后改** |
| `_pushed` 无界增长 + 2 条死信推送 | 未做 |
| 前端重复实现约 120~150 行 | 未做 |
