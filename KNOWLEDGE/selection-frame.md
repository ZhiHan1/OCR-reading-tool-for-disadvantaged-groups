# 框选朗读识别到「下一帧」（KB-SEL-007）

> 用户反馈：2026-11-16。状态：**已修复**。
> 功能范围：**功能1（框选朗读）**，一次性触发，不是扫描模式。

## 1. 症状

> 扫描的不是当前存在的图片，而是下一帧的图片。
> 例如扫描下拉框时，点选结束后会跳到下一帧（下拉框收起），所以没法选中。

关键特征：**用户框选时看到的内容，和识别出来的内容不一致**，
差值正好是「操作下拉框所需的时间」。

## 2. 根因：截图时机比用户操作晚了一拍

功能1 调用链：

```
Func1Controller.execute()
  → ScreenshotService.capture_and_select()
      → select_region()          # 阻塞到用户松手
      → capture_region(region)   # ← 松手之后才实时截屏
```

而选择器 `QtRegionSelector.select()` 在**进入框选时**就已经抓了整屏：

```python
for shade in self._shades:
    shade.capture(self._cfg["dim_factor"])   # QScreen.grabWindow(0)
```

也就是说，**用户框选时看到的那张图早就存在了**（存在 `shade._shot`），
但 `capture_and_select()` 没有用它，而是在用户松手后**又截了一次**。

两次截图之差 = 用户操作耗时。于是：

- 下拉框、弹出菜单、tooltip 在松手瞬间已经消失 → **永远选不中**；
- 用户框的是展开的内容，识别到的却是收起后的画面。

## 3. 修法：复用框选期间那张图

保证「**看到什么就识别什么**」。

```
select()  ── 进入框选时 grabWindow(0) → shade._shot
   ↓
_finish() ── 松手瞬间从 shade._shot 裁出选区 → self._result_image
   ↓                                    （必须在 _close_shades() 之前）
take_capture() ── 取走图像并清空
   ↓
capture_and_select() ── 优先用框选画面；不支持时才回退实时截图
```

**三个实现要点**：

1. **必须在 `_close_shades()` 之前裁图**——遮罩一销毁，原图就没了。
2. **`take_capture()` 取走即清空**——否则上一轮的图会串到下一轮。
3. **必须保留回退路径**——选择器没实现 `take_capture` 时，
   仍走实时截图，保证老实现不被破坏（守门测试守这条）。

### 3.1 QPixmap → PIL 的两个坑

`_qpixmap_to_pil()` 走 `QImage` 内存直接构造，**不落盘、不依赖额外库**：

| 坑 | 处理 |
|---|---|
| 每行可能有对齐填充（`bytesPerLine != width*4`） | 逐行重排去掉 padding，否则图像斜切 |
| `constBits()` 返回 memoryview | 统一 `.tobytes()` |

实测（`tools/smoke_selection_frame.py`）：37x23 奇数尺寸图逐点比对，
**通道顺序（RGBA）与行对齐都正确**。

### 3.2 适配器有两条路径，都要管

`QtSelectorAdapter` 支持主线程直接跑与后台线程调度两种模式，
**两条都要把图像带回来**：

```python
# 主线程
self._last_image = take() if callable(take) else None
# 后台线程（经 _SelectorBridge）
self._bridge._image = take() if callable(take) else None
...
self._last_image = self._bridge._image
```

只改一条是半成品——后台线程那条恰好是扫描类功能（功能3/漫画/游戏）用的。
守门测试因此断言「至少 2 处调用 `take_capture`」。

## 4. 与 KB-GOT-018 的区别（别混淆）

| | 本 bug（KB-SEL-007） | 扫描节拍（KB-GOT-018） |
|---|---|---|
| 功能 | **功能1** 框选朗读 | 功能3 / 漫画 / 游戏 |
| 触发 | 用户点一次，一次性 | 后台循环 |
| 原因 | 松手后**重新截图** | 定时循环**节拍漏掉瞬态** |
| 修法 | 复用框选期间的图 | 提高捕捉频率 / 环形缓冲 |

> 排查时先确认是哪个功能，两者的修法完全不同。
> 曾经因为看错功能，给扫描模式写了帧缓冲，对功能1 完全无用（已回退）。

## 5. 验证

```powershell
py -3.14 -m unittest tests.test_selection_frame -v      # 13 项
py -3.14 tools\reverse_check_selection_frame.py          # 5 项反向验证
py -3.14 tools\smoke_selection_frame.py                  # QPixmap→PIL 逐点比对
py -3.14 tools\smoke_selection_frame_flow.py             # 全链路（含回退）
```

**全链路验证的核心断言**：

```
取到 take_capture: True
调用了实时截图: False        ← 只要这里是 True，就还是本 bug 的原状
```

## 6. 测试过程中的三个假阳性

这组测试又踩了 `assertIn` 的老坑，**全部由反向验证抓出**：

| # | 错误写法 | 为什么假阳性 |
|---|---|---|
| 1 | `assertIn('_image', source)` | 把赋值改成 `None` 后符号还在 |
| 2 | 只检查 `ast.Name` 赋值目标 | 实际是 `self._image`（`ast.Attribute`），漏判 |
| 3 | 只断言「存在一处 take_capture」 | 适配器有两条路径，删一条还剩一条 |

归纳：**验证「某段代码存在」必须用 AST 定位到具体赋值/调用节点，
并且要考虑「有几处」**，不能只判断符号出现过。

> 这是本仓库反复出现的同一类错误，已记入 KB-GOT-016 / KB-GOT-017。
> **写完守门测试必须反向验证**，否则你得到的是一组看起来全绿、实际没守住任何东西的测试。

## 7. 多屏的已知边界

`_grab_result_image()` 只处理「选区完全落在单块屏内」的情况；
跨屏选区会返回 `None`，由 `capture_and_select()` 回退到实时截图。

这与原实现的行为一致（原实现也是实时截），**跨屏场景未变差**。
若后续要支持跨屏选区复用，需要按屏拼接多块 `_shot`。
