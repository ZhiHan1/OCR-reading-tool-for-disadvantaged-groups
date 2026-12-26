# 设置页窗格缓存与 setText 作用域缺陷（KB-PERF-034）

> 日期：2026-11-18。架构评审剩余项，本轮已实施。

---

## 一、切页签重建 1~7 个窗格 + 订阅累积

### 1.1 问题

`qt_web/web/js/pages/settings.js::showTab`：

```js
track.innerHTML = "";
order.forEach(function (key) {
  track.appendChild(makePane(key));     // ← 每次都重新 render + bindCommon + mount
});
```

`order` 是「旧标签到新标签之间」的全部标签。**从标签 0 切到 6 → 7 次重建**，
每次都是 `render()`（拼 HTML）+ `bindCommon()` + `mount()`。

更严重的是 `mount` 里的 `A.bridge.on(...)`：

- `A.bridge.beginScope()` 由 router 在**页面**提交时创建**一次**（不是 pane 级）；
- 所以每切一次页签就**多累积一个订阅**；
- 旧闭包还扣着已经脱离文档的 DOM → **内存泄漏**；
- `mountHotwords` 每次挂载还会多发一次 `hotwords` 请求。

### 1.2 修法：pane 缓存

```js
const paneCache = new Map();

function getPane(tabKey) {
  let pane = paneCache.get(tabKey);
  if (!pane) {
    pane = makePane(tabKey);      // 只有首次才 render + mount
    paneCache.set(tabKey, pane);
  }
  return pane;
}
```

`showTab` 里改为 `getPane(key)`，并在摆进轨道时**重置上次遗留的样式**：

```js
pane.style.filter = "";
pane.style.opacity = "";
track.appendChild(pane);          // appendChild 会自动从旧父级移走
```

`onfinish` 不能再 `track.innerHTML = ""`——那会把 DOM 丢掉而 `paneCache`
仍持有引用（节点变孤儿）。改为逐个 `removeChild`：

```js
const target = track.children[toIdx];
Array.prototype.slice.call(track.children).forEach(function (c) {
  if (c !== target && c.parentNode === track) track.removeChild(c);
});
if (target) { target.style.filter = ""; target.style.opacity = ""; }
```

### 1.3 KB-WEB-009 的动画约定**一条没动**

这是本项目踩过坑的地方，改的时候逐条对照保住：

| 约定 | 状态 |
|---|---|
| 轨道里按**阅读顺序**铺 pane（`min(old,new)..max(old,new)`） | 保留 |
| 视口位置**只由 `translateX` 决定**（不靠 DOM 顺序） | 保留 |
| 动画前先同步设起始偏移（防闪帧） | 保留 |
| `onfinish` **先提交 DOM 再 `cancel`** | 保留（注释也保留） |
| 中间 pane `blur(2px)` + `opacity:0.8`，首尾清晰 | 保留 |
| 向左切起始格是 `fromIdx`（不是 0），否则闪目标页 | 保留 |
| 时长 `260 + dist*70`、解锁兜底 `320 + dist*70` | 保留 |

### 1.4 运行时实测（`tools/verify_pane_cache.py`）

真的起 QWebEngine、真点页签、用 `MutationObserver` 数窗格创建次数：

```
首次遍历（0→6）:  新建 7 个   ← 每个标签首次都要建，正确
再次切换（6→0）:  仍为 7 个   ← 未新建任何窗格，缓存生效
                  可见 1 个, 残留模糊 0 个, 当前标签正确
```

**修复前**：每次切换都新建 7 个（0→6 后 6→0 会累计到 14）。

---

## 二、顺手修掉的既有缺陷：`setText` 跨作用域

### 2.1 问题（**不是我造成的**，git diff 已确认）

```js
// mountTrans 内部定义（L767）
function setText(sel, text) {
  const el = A.qs(sel, root);
  if (el) el.textContent = text;
}
```

但它在**其它作用域**也被调用：

| 位置 | 所在函数 |
|---|---|
| `setText("#hw-count", ...)` | `refreshHotwords` |
| `setText("#hw-msg", ...)` ×2 | `bindCandidateButtons` |
| `setText("#hw-msg", ...)` ×4 | `mountHotwords` |

→ **`ReferenceError: setText is not defined`**

后果（用户感知不到但确实坏了）：
- 个人词库页「共 N 条」计数不更新；
- 保存词表 / 导入 / 导出 / 加入候选 / 忽略候选 的**成功与失败提示全部静默失效**。

这是运行时探针发现的（`js: Uncaught (in promise) ReferenceError: setText is not defined`），
`git diff` 确认我的改动没有触碰 `setText` 定义 —— **属既有缺陷**。

### 2.2 修法

模块级共享实现：

```js
function setTextIn(rootEl, sel, text) {
  const el = A.qs(sel, rootEl || document);
  if (el) el.textContent = text;
}
```

- 个人词库 7 处改为 `setTextIn(root, ...)`（这些函数本来就有 `root` 参数）；
- `mountTrans` 的本地 `setText` 改为**委托**给 `setTextIn`，实现只留一份。

---

## 三、验证

- `tests/test_settings_pane_cache.py`（**18 项**）
- `tools/reverse_check_pane_cache.py`（**8 项**，全 PASS）：

```
① 去掉窗格缓存                          PASS
② showTab 绕过缓存直接 makePane          PASS
③ 复用时不重置模糊/透明度                PASS
④ onfinish 改回 innerHTML 清空           PASS
⑤ 个人词库改回裸 setText                 PASS
⑥ 本地 setText 不再委托                  PASS
⑦ 动画时长公式被改（会闪帧）             PASS
⑧ 起始偏移用 0 而不是 fromIdx（会闪目标页）PASS
```

- 全量 **478 项测试通过**
- 运行时：窗格缓存生效、无残留模糊、**翻译点击防回归通过**
- GUI 冒烟通过（`window_init_ms` 892）

### 3.1 又一次注释污染（第 20 次）

`test_middle_pane_styles_reset` 搜 `order.forEach` 时命中了**我文档注释里**
写的「原来 `order.forEach(makePane)`」；`test_onfinish_does_not_clobber_cache`
断言不出现 `track.innerHTML = ""`，却又命中了注释里
「不能用 `track.innerHTML = ""`」这句说明。

修法：本文件的断言全部改走 `_code()`（先剥掉注释再匹配）。

> 累计 20 次。**只要断言对象是代码结构，就必须先剥注释（或用 AST）。**
> 写"为什么这么改"的注释，等于给未来的文本匹配埋雷。

---

## 四、进度

架构评审 20 项，**已修 19 项**。剩 3 项都需真机测量：

| 项 | 前置 |
|---|---|
| 语音 worker 降频（100Hz→20Hz） | 真实录音测首字延迟 + 句尾丢字 |
| 主线程 `join` 最长 1.5s | 评估重选语义（改错会双线程） |
| CSS 模糊层 / `no-frost` 覆盖不全 | 采样 rAF 帧间隔 |

另有 1 项本轮新增的既有缺陷（`setText`）已修，故实际是 **20 项完成**。