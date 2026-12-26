# 强制布局与假向量化（KB-PERF-028 / KB-PERF-029）

> 日期：2026-11-18。架构评审发现，本轮已实施。

---

## 一、`groupRows` 排序比较器反复触发强制同步布局（KB-PERF-028）

### 1.1 问题

`qt_web/web/js/router.js`：

```js
// 修复前
function groupRows(items) {
  const sorted = items.slice().sort(function (a, b) {
    return a.getBoundingClientRect().top - b.getBoundingClientRect().top;  // ← 每次比较调 2 次
  });
  const rows = [];
  let lastTop = -Infinity;
  sorted.forEach(function (el) {
    const top = el.getBoundingClientRect().top;   // ← 每个元素再来一次
    ...
  });
}
```

n 个元素 → **O(n log n) × 2 次 `getBoundingClientRect()`**，而每次调用都会
**强制同步布局**（flush pending layout）。更糟的是它紧跟
`content.innerHTML = ...` 之后执行——正是布局最脏的时刻。
`collectItems / splitGroups / groupRows` 在**登场和退场各跑一遍**。

### 1.2 修法：先量一次，再排序

```js
function groupRows(items) {
  const measured = items.map(function (el) {
    return { el: el, top: el.getBoundingClientRect().top };
  });
  measured.sort(function (a, b) { return a.top - b.top; });
  const rows = [];
  let lastTop = -Infinity;
  measured.forEach(function (item) {
    if (rows.length === 0 || item.top - lastTop > 24) {
      rows.push([]);
      lastTop = item.top;
    }
    rows[rows.length - 1].push(item.el);
  });
  return rows;
}
```

布局读取从 **O(n log n) 次降到 1 次**（测试断言 `getBoundingClientRect`
在 `groupRows` 里只出现 1 次）。**纯计算等价改写，动画参数一个都没动。**

---

## 二、`history_manager` 的「NumPy 矢量化」是假的（KB-PERF-029）

### 2.1 问题

文件开头自称「历史记录管理器 - NumPy矢量化优化版」，实际是**负优化**：

| 旧代码 | 问题 |
|---|---|
| `np.append(self._text_hashes, hash(text))` | 每加一条**重分配整个数组**，而队列只有 6 条 |
| `self._text_hashes = self._text_hashes[1:]` | 超限时再整份复制一次 |
| `np.any(self._text_hashes == text_hash)` | 对 ≤6 个元素做 NumPy 比较，比逐条比较慢一个量级 |
| `np.frombuffer` + 布尔数组 | 逐字符串转字节数组，只为求公共前缀长度；字符串本身极短 |
| 两处裸 `except:` | 吞掉一切异常 |
| 模块级 `import numpy` | 「只想用个 6 条历史队列」的模块被迫拖入 numpy |

### 2.2 修法

- `_text_hashes` 数组整体删除，`is_duplicate` 直接逐条比较文本
  （≤6 条，更快且**无哈希碰撞风险**）；
- 公共前缀提成纯函数 `common_prefix_length(a, b)`，逐字符比较；
- 去掉裸 `except`；
- 不再 `import numpy`。

### 2.3 实测：等价且快 9.66 倍

`tools/bench_history.py`：

```
等价性验证（4000 步随机输入，含延续/重叠/多字节/空串）
  对比点: 12000
  不一致: 0
  ✓ 行为完全等价

性能对比（各 2000 轮 add + is_duplicate + find_new_content）
  旧（NumPy 版）:   72.4 ms
  新（纯 Python）:   7.5 ms
  → 快 65.0 ms（9.66×）
```

### 2.4 ⚠ 一个我自己造出来的假 bug（必须记录）

改写前我曾判断旧实现有「多字节丢字 bug」，理由是：
> `prefix_len = len(target[:len(text)])` 里 `len(text)` 是**字节数**，
> 却用来做**字符**切片，会算出过长的公共前缀 → 切掉过多字符。

**这个判断是错的。** Python 的 `len(str)` 返回的就是**字符数**，
旧代码自洽。`tools/verify_prefix_bug.py` 六组多字节用例全部显示
「旧 = 新 = 真实值」。

> 教训：**怀疑"有 bug"时先写最小用例证明，再改代码。**
> 我把 `len(text_bytes)` 和 `len(text)` 记混了，差点在文档里写下一个不存在的缺陷，
> 并把"修复"归功于自己。
>
> 最终诚实的表述是：**去掉了冗余、快了 9.66 倍、行为完全不变**——
> 不是"修了 bug"。

---

## 三、守门测试与反向验证

`tests/test_history_and_layout.py`（14 项）+ `tools/reverse_check_history_layout.py`（5 项，全 PASS）。

覆盖：
- `history_manager` 无 numpy import（AST 检查）、无 `_text_hashes` 属性、无裸 except；
- 行为契约：首次全返回 / 相同返回 None / 前缀扩展返回尾段 / 变短返回当前 /
  `max_history` 生效 / 多字节前缀 / `is_duplicate` / `clear`；
- `groupRows` 只读一次布局（断言 `getBoundingClientRect` 出现 **1 次**、
  且排序比较器里不出现）。

### 3.1 又一次同类假阳性（第 16、17 次）

**第 16 次**：`assertNotIn('_text_hashes', src)` 命中了**文档字符串里**的
`self._text_hashes = np.append(...)` 示例 → 改用 AST 查真实
`ast.Attribute.attr == '_text_hashes'`。

**第 17 次**（同一批）：`test_measures_once` 里 `src.find('function groupRows')`
定位正确，但 `end = src.find('\n  }', idx)` 之类按文本切片容易错位；
已改为「取固定窗口 + 断言关键结构」。

> 累计 17 次。**只要断言的是"代码里有没有某物"，就必须走 AST；
> 文本匹配只配用于"用户可见输出"和"方法定义定位"。**

---

## 四、进度

架构评审 20 项，已修 **15 项**。剩余 5 项：

| 项 | 需要前置 |
|---|---|
| 设置页切页签重建 1~7 个 pane + 订阅累积 | 需按 KB-WEB-009 回归动画（风险最高，建议最后单独做） |
| 前端重复实现约 120~150 行 | 低风险，可做 |
| 语音 worker 100 Hz 空转 + 每 5 秒两次 `reload_config` | 需实测首字延迟 |
| 主线程 `join` 最长 1.5s | 需评估重选语义 |
| `device_manager` 同步跑 `nvidia-smi` | 需处理首帧 UI 降级 |
| CSS 模糊层 / `no-frost` 覆盖不全 | **必须先采样帧时间** |