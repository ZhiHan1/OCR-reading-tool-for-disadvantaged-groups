# 截图与多屏框选（SEL）

> 域编号：`KB-SEL-*`。核心文件：`qt_ui/selector.py`、`qt_ui/selector_adapter.py`、
> `utils/screenshot.py`、`core/screenshot_service.py`。

## 1. 为什么不直接用系统截图

框选需要：暗化遮罩、框内聚光灯、实时尺寸提示、Esc/右键取消。
系统截图 API 都没有，必须自绘一份全屏遮罩。

## 2. 坐标语义：物理像素 + bbox（KB-SEL-001）

**唯一约定**：截图区域一律是 **Windows 物理像素** 的 `(x1, y1, x2, y2)`。

```python
# utils/screenshot.py
def grab_region(region):
    """region: (x1, y1, x2, y2)"""
    return ImageGrab.grab(bbox=region, all_screens=True).convert("RGB")
```

- 与 `PIL.ImageGrab` 的 `bbox` 语义完全一致，**不是** `(x, y, w, h)`。
- 所有调用方（`func1/2/3`、漫画、游戏、翻译）都把该元组原样传给 `grab_region`。
- 负坐标合法：副屏在主屏左侧时 `x1` 可以是负数。
- 修改任何选区相关代码前，先确认自己是「物理」还是「逻辑」，二者不可混用。

## 3. 后端线程 → 主线程的调度（KB-SEL-002）

框选会被**后台扫描线程**调用（功能3/漫画/游戏的 `_scan_loop` 里 `select_region()`），
而 Qt 控件只能在主线程创建。中间层是 `QtSelectorAdapter`：

```
后台线程                        主线程
select()
  ├─ QThread.currentThread() == app.thread() ?
  │     是 → 直接调 selector.select()          （同步）
  └─ 否 → 设置 _result=None
          emit _do_select  ───────────────▶ _run_select()
                                              selector.select()  ← 阻塞式局部事件循环
          event.wait() 阻塞                   用户框完返回 bbox
          等待结果        ◀─────────────── emit _finished(result)
          返回 result
```

实现要点：

- 适配器对上层暴露与旧 tkinter 版一致的 `select() -> Optional[bbox]`，
  所以 `ScreenshotService` 与全部控制器都不需要改动。
- 「已在主线程」必须走同步分支：跨线程信号从主线程发出时是**直接调用**，
  会当场阻塞调用线程，形成自锁。
- 超时/取消/异常统一返回 `None`，上层按「用户取消」处理。

## 4. 多屏遮罩：每屏一窗（KB-SEL-003）

### 4.1 为什么不能用一个大窗口铺满虚拟桌面

Qt6 下 `showFullScreen()` 会设置 `_NET_WM_STATE_FULLSCREEN`，把窗口限制在单块屏上；
即使绕过窗口管理器，窗口 geometry 也会被按「窗口主要所在屏的 DPR」重新解释。
实测：请求 `setGeometry(-1920, 0, 3456, 960)`，实际落成 `(-2160, 0, 2160, 600)`
——遮罩根本没有铺满屏幕，用户看到的就是「画面局部放大」。

### 4.2 现行方案

```
for screen in QGuiApplication.screens():
    shade = _ScreenShade(screen, selector)   # 每块屏一个独立顶层窗口
    shade.show()                             # 先让窗口落到该屏
for shade in shades:
    shade.resolve_physical_origin()          # 再查真实物理原点
    shade.capture(dim_factor)                # 最后逐屏抓图
```

- 每个遮罩窗口：`FramelessWindowHint | WindowStaysOnTopHint | Tool`，
  `geometry = screen.geometry()`（单屏范围内 Qt 几何是可靠的）。
- 底图：`screen.grabWindow(0)` **不带坐标**抓整屏，pixmap 的 DPR 等于该屏 DPR，
  绘制 1:1 无缩放。带坐标参数时高 DPI 下返回尺寸会与请求不一致，所以不用。
- 这是 Qt 官方推荐用法，也是业界截图工具（flameshot，PR #4535「Qt6 多屏 + 混合 DPI」）
  的做法：**per-monitor grab + native 像素坐标合成**。

### 4.3 与业界做法对照

| 要点 | flameshot | 本项目 |
| --- | --- | --- |
| 每屏一个遮罩 | ✅ | ✅ `_ScreenShade` |
| 逐屏抓图 | ✅ | ✅ `grabWindow(0)` |
| 物理坐标 | native 像素 | ✅ Win32 `GetCursorPos` |
| 单一全屏窗口 | ❌ 明确不可行 | ❌ 已废弃 |

## 5. 物理原点的获取（KB-SEL-004）

**核心事实**：Qt6 的 `QScreen::geometry()` 是**混合坐标**——
原点是 native（物理）像素，尺寸是逻辑像素（physical / dpr）。

```
主屏   geometry (0,0,1536,960)      dpr 1.25  物理 0..1920
副屏   geometry (-1920,0,960,600)   dpr 2.00  物理 -1920..0
```

因此 **「逻辑原点 × DPR = 物理原点」是错的**：副屏会算成 -3840，实际是 -1920。
正确做法是拿窗口句柄问 Win32：

```python
hmon = user32.MonitorFromWindow(int(self.winId()), MONITOR_DEFAULTTONEAREST)
user32.GetMonitorInfoW(hmon, byref(info))
self._phys_origin = (info.rcMonitor.left, info.rcMonitor.top)
```

查询时机：窗口 `show()` **之后**（此时才真正落到目标屏），抓图之前。
拿不到时退回「逻辑原点」兜底，但本地实测永远能拿到。

局部↔物理换算（仅用于绘制与兜底）：

```python
phys_x = phys_origin[0] + round(local_x * dpr)
local_x = round((phys_x - phys_origin[0]) / dpr)
```

## 6. 事件循环收尾顺序（KB-SEL-005）

```python
loop = QEventLoop(self); self._selection_loop = loop
loop.exec()                 # 阻塞到用户松开鼠标 / 右键 / Esc
self._selection_loop = None
self._close_shades()        # 循环退出后才销毁窗口
return self._result

def _stop_loop(self):
    if loop.isRunning(): loop.quit()   # ① 先退出循环
    self._hide_shades()                # ② 再隐藏窗口
```

**先关窗会出事**：鼠标松开事件由最后一个遮罩窗口派发，在其处理途中 `close()`
+ `deleteLater()` 会拆掉局部事件循环，`select()` 提前返回 `None`，
表现为「框完没反应」。

## 7. 踩坑记录与验证方法（KB-SEL-006）

### 7.1 已经踩过的坑

| 现象 | 根因 | 修法 |
| --- | --- | --- |
| 多屏画面局部放大 | 单窗口铺虚拟桌面，geometry 被重解释 | 每屏一窗 |
| 副屏坐标整体偏移 | 逻辑原点 × DPR 推算物理原点 | Win32 查真值 |
| 框选后毫无反应 | 缺少 `QApplication` 导入，`select()` 抛 `NameError` 被适配器吞成 `None` | 补导入 + 入口守门测试 |
| 框选后返回 None | 先关窗再退事件循环 | 调换顺序 |
| 测试全绿但实机失败 | 测试直接调 `on_press/on_release`，绕过了 `select()` 入口 | 测试必须调真实入口 |
| 新 QML 界面框选「完全没有遮罩」 | `QT_QPA_DISABLE_REDIRECTION_SURFACE=1` 让遮罩窗口带 `WS_EX_NOREDIRECTIONBITMAP`，QWidget 光栅内容无处上屏 | 建窗瞬间摘掉该变量再还原（KB-SEL-007） |

### 7.2 验证方法

**结构测试**（`tests/test_selector.py`，8 例：6 例真实调用 `select()` + 2 例守住 KB-SEL-007）

- 入口能返回 bbox；反向拖动归一化；
- 副屏（负坐标 + 不同 DPR）；取消返回 None；3px 误触取消；结束后无残留窗口；
- 建遮罩原生窗口那一刻环境变量必须缺席、建完必须还原；遮罩 HWND 不得带
  `WS_EX_NOREDIRECTIONBITMAP`（反向验证：去掉修复调用应 2 项 FAIL）。

**坐标注入式实机验证**

- 用户同时使用电脑时 `SetCursorPos` 不可靠 → monkeypatch
  `qt_ui.selector._physical_cursor_pos` 注入物理坐标。
- 对比「遮罩抓到的画面」与 `grab_region(bbox)`：跨屏时**按每块屏取交集分别比对**，
  再按面积加权，否则跨屏用例会因基准图只覆盖一半而误判。
- 显示器可能开了 HDR：Qt `grabWindow` 与 PIL `ImageGrab` 存在稳定色彩差异（MAD≈20），
  所以比较用**去均值相关系数**，阈值 0.85，不要用逐像素绝对差。

**反向验证**：把 `QApplication` 导入回退，早期 6 个用例中应有 4 个 FAIL——证明测试有效。
KB-SEL-007 的两项守门测试同样做过反向验证：移除修复调用后 2 项 FAIL
（`AssertionError: 2097152 != 0 : 遮罩窗口带了 WS_EX_NOREDIRECTIONBITMAP（ex=0x00200088）`）。

### 7.3 相关配置

```yaml
selector:
  dim_factor: 0.3            # 遮罩暗化程度
  spotlight_brightness: 1.0  # 框内亮度还原
  selection_color: '#FFD400'
  selection_width: 2
  show_info: false           # 是否绘制尺寸提示
```

## 8. 只在新 QML 界面里遮罩不上屏（KB-SEL-007）

### 8.1 现象

新 QML 界面（`py -3.14 -m qt_qml.main`）点「功能1·触发」框选：鼠标能拖、Esc 能取消、
`select()` 返回的坐标完全正确，`paintEvent` 也在跑——但**屏幕上一点暗化都没有**。
同一个 `qt_ui/selector.py` 在 Web 版界面里表现正常。

### 8.2 根因（实测，Qt 6.12 / Win11 / 1920×1200 @125%）

`qt_qml/main.py:26` 为了让 DWM Mica 不被白色重定向表面盖住，设了

```python
os.environ.setdefault("QT_QPA_DISABLE_REDIRECTION_SURFACE", "1")
```

Qt 的 windows 平台插件会因此给**该进程内每一个顶层窗口**加上
`WS_EX_NOREDIRECTIONBITMAP`（实测 exstyle `0x00200088`）。这个样式位的语义是
「本窗口不需要 DWM 重定向表面」——只有 DirectComposition（`QQuickWindow`）能在
没有它的情况下呈现内容。而遮罩是 **QWidget + QPainter 光栅绘制 +
`WA_OpaquePaintEvent`**，它的像素只能通过重定向表面上屏，于是：

| 环节 | 表现 |
| --- | --- |
| 窗口创建 | 成功，`IsWindowVisible=True`、`cloaked=0` |
| 鼠标事件 | 正常到达遮罩 |
| `paintEvent` | 正常执行 |
| `select()` | 返回正确物理 bbox |
| 屏幕像素 | **完全不变** |

### 8.3 为什么不能"事后修正"

- 窗口创建后用 `SetWindowLongPtr(hwnd, GWL_EXSTYLE, ex & ~0x00200000)` **被 Windows
  拒绝**：返回 0，`GetLastError()=87`（`ERROR_INVALID_PARAMETER`）。同一窗口上清除
  `WS_EX_TOOLWINDOW` 却能成功，所以不是权限或参数类型问题——该样式位确实只能在
  建窗时决定。
- 直接删掉环境变量也不行：主窗口失去重定向表面后，Mica 被白色表面盖住，QML 变成
  **白底白字**（实测截图 `p23_main.png`）。

### 8.4 现行修法

Qt 在**每次建窗时各读一次**该环境变量（实测：摘掉后新建的窗口 `ex=0x00000088`，
恢复后新建的又是 `0x00200088`），所以在建遮罩窗口的那一瞬间临时摘掉、建完立刻还原：

```python
# qt_ui/selector.py
_REDIRECTION_ENV = "QT_QPA_DISABLE_REDIRECTION_SURFACE"

def _create_native_window_without_redirection_flag(widget) -> None:
    prev = os.environ.pop(_REDIRECTION_ENV, None)
    try:
        widget.setAttribute(Qt.WA_NativeWindow, True)
        widget.winId()          # 触发真实 HWND 创建
    finally:
        if prev is not None:
            os.environ[_REDIRECTION_ENV] = prev
```

`_ScreenShade.__init__` 在设完窗口属性后立即调用它。结果：

- 遮罩窗口 `ex=0x00000088`（普通窗口，正常上屏）；主窗口仍是 `0x00200100`
  （含样式位、`backdrop` 回读 2），Mica 不受影响；
- Web 版没有设该环境变量，`pop` 返回 `None`，行为完全不变。

### 8.5 这条坑的一般教训

> **进程级的环境变量会污染另一条渲染路径。**
> 「功能全对但视觉全无」时，先量像素（`ImageGrab` 取一块区域算 luma），
> 不要相信 `paintEvent` 计数——给 `paintEvent` 打桩本身就会改变绘制时序，
> 之前所有基于计数的对照实验结论都因此作废。

定位数据（同一台机器，同一段脚本，只看 luma）：

| 环境 | 基准 luma | 遮罩期间 luma |
| --- | --- | --- |
| 纯 `QApplication`，无 env | 211.0 | **62.1** |
| `QApplication` + QML 普通窗口，无 env | 211.7 | **62.2** |
| `make_app()` + `Main.qml`（env=1） | 211.2 | **212.3** |
| 纯 `QApplication` + 仅设 env | 211.9 | **211.0** |
