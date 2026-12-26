# QML 替换 HTML 前端的最小验证（KB-PERF-045）

2026-12-23 实测。目的：回答「不用 HTML/QWebEngine，换 QML 能不能省大量内存与代码」。
结论：**内存与启动大幅改善，代码量不减反增**；视觉约 75–85% 接近，无法逐像素复刻 CSS。

原型保留在 `prototype/qml_min/`（不复刻全部功能，只复刻首页 + 设置·主题两个画面）。

## 1. 启动

| 指标 | HTML 版 | QML 原型 | 倍数 |
| --- | --- | --- | --- |
| 窗口可见 | ~0.85–0.9 s（`window_init` 630–730 + `show` 130–163） | 首帧即完整内容 | — |
| 内容真正就绪 | **2082–2249 ms**（`loadFinished` 2028–2206 + 前端 boot） | **1083–1196 ms**（`first_frame`） | **约 1.9×** |

QML 三次：`first_frame` 1083.4 / 1196.1 / 1119.9 ms（中位 1119.9）。
构成：进程 + 解释器 + import 约 340 ms，`QQmlApplicationEngine.load()` 约 769 ms。

`engine_load` 769 ms 是 QML 运行时编译成本，可用 `pyside6-qmlcachegen` 预编译压下去（本次未做）。
若压到 200–300 ms，首帧可到约 600–700 ms，即 **约 3×**。

## 2. 内存（同一台机器、同一时段）

| 项 | HTML 版 | QML 原型 |
| --- | --- | --- |
| 主进程 WS | 381–407 MB | **204.9 MB** |
| 提交 | 481 MB | **179.8 MB** |
| 子进程 | `QtWebEngineProcess` 87–90 MB | **0 个** |
| 合计 WS | 约 471–494 MB | 约 205 MB（**-58%**） |

对照 `performance.md` §1 的稳态（主 304 WS / 436 提交 + 渲染 90 / 29）：量级一致，
本次数值偏高是因为截图期间已触发首帧合成。

## 3. 代码量：不降反增（关键发现）

原型为两个画面写了 **2,162 行**（QML 1,693 + Python 469，含 probe.py 与 baseline_html.py）：

| 文件 | 行数 |
| --- | --- |
| `qml/Main.qml`（外壳） | 719 |
| `qml/ThemePage.qml` | 287 |
| `qml/FuncCard.qml` | 238 |
| `qml/HomePage.qml` | 151 |
| `qml/Tokens.qml` | 111 |
| `qml/Btn.qml` / `Switch.qml` / `SectionHead.qml` | 91 / 50 / 46 |
| `main.py` / `probe.py` / `baseline_html.py` | 50 / 258 / 166 |

对照：`home.js` 160 行 + `renderTheme` 约 67 行。**QML 对同一画面约为 HTML+JS 的 3–4 倍啰嗦**。

线性外推全量移植：6 个页面 + 7 个设置页签 + 弹窗，约 **8,000–12,000 行 QML**。
可删的是 `qt_web/web/` 5,964 行 + `qt_web/api.py` 里 Web 协议专属部分（约 600–900 行），
合计约 6,900 行。**净变化约 +1,000 ~ +5,000 行**。

结论：「换 UI 省 50% 代码」这个方向不成立。

## 4. 视觉差异（诚实清单）

像的：布局骨架（侧边栏 / 顶栏 / grid-2 / grid-3 / 结果区 / 状态栏）、深色渐变底 + 青紫霓虹、
玻璃卡 `--glass` / `--line`、圆角 10/16/22、间距节奏、分区标题渐隐线、主题页签 pill、
外观模式两张卡（含 3 条预览条与选中描边）、毛玻璃开关、按钮四色调与禁用态、kbd 热键徽章。

不像的（按明显程度）：

1. **卡片色调晕染弱**：HTML 整张卡片有 tone 色洗（功能2 绿、漫画琥珀、游戏玫红），QML 只在角上有微光。
2. **文字偏暗偏细**：Chromium 用 synthetic bold，Qt 走 Microsoft YaHei 的 DemiBold，笔画更细、亮度更低。
3. **emoji 字形**：Chromium 走 Segoe UI Emoji 彩色字形，QML 部分回退成单色。
4. **无阴影 / 无 hover**：`box-shadow`、主按钮外发光、hover 变色、按下缩放全缺。
5. **光球是渐变近似**：CSS `blur(60px/46px)` 换成更长的渐变尾巴，亮度分布略不同。
6. **毛玻璃语义不同**：CSS 是逐面板 `backdrop-filter`；QML 用整窗 ShaderEffectSource + MultiEffect，
   面板互相重叠时不会「穿透」。当前背景是柔渐变，肉眼看不出。
7. **无噪点层**（`body::after` SVG 噪点，opacity 0.045）。
8. **无滚动条**：1100×680 恰好放下，更小窗口会裁切。

## 5. QML 落地会遇到的坑（已踩过）

- `Repeater { model: 祖父级 property }` 会 `ReferenceError` 且**静默不创建 delegate**（界面空白、无异常）。
  必须写成 `model: outer.navModel`；调试期用 `qInstallMessageHandler` 才看得到告警。
- `ShapePath` 不显式关 stroke 会在渐变圆外画一圈细环。
- `Text` 不接受小数 `pixelSize`（12.5px 这类常用字号）→ 用 `font.pointSize = px * 0.75`。
- PySide6 里不先 `import QQuickWindow`，QML 的 Window 会被包成基类 `QWindow`，没有 `grabWindow()`。
- `MultiEffect`（QtQuick.Effects）在 Qt 6.12 可用，但只能整窗模糊，做不了逐面板 backdrop。

## 6. 采纳与否的判据

| 目标 | 换 QML 能否达成 |
| --- | --- |
| 启动提速 2×（预编译后 3×） | 能 |
| 内存 -58% | 能 |
| 少一个渲染进程、包体去掉 `Qt6WebEngineCore` 194 MiB | 能 |
| 代码量 -50% | **不能**，实际约 +1,000 ~ +5,000 行 |
| 视觉逐像素一致 | **不能**，约 75–85% |

若「低配机 / 老旧设备上的启动与内存」是硬需求，换 QML 值得；
若「代码量」是硬需求，应放弃换 UI，改走 Chromium 启动调优（零视觉风险，实测可省 100–300 ms）。

## 7. Win11 Fluent 原型（保留旧版排版，P0 完成）· 2026-12-23

目录 `prototype/qml_win11/`，只做「首页 + 设置·主题」两页。排版/信息架构沿用 Web 版
（侧边栏 222 / 顶栏 / 分区标题 + grid-2 + grid-3 / 结果区 / 状态栏 / 7 页签），
视觉整体换成 Windows 11 / Fluent：
`QQuickStyle=FluentWinUI3` + DWM Mica（`DWMWA_SYSTEMBACKDROP_TYPE=2`）+ Segoe UI Variable
+ Segoe Fluent Icons 字形 + 圆角 4/8 + WinUI 3 语义色深浅两套 + 系统强调色（本机 `#0078D4`）。
**无自绘模糊 / 光球 / 霓虹 / 阴影。**

### 7.1 实测（Qt 6.12.0 / PySide6 6.12.0 / 1100×680 / DPR 1.25，3 次中位，口径同 `qml_min/probe.py`）

| 指标 | 复刻版 `qml_min` | **Win11 Fluent 版** | 现状 HTML（`performance.md` §15.6） |
| --- | --- | --- | --- |
| 首帧 / 内容就绪 | 1,119.9 ms | **1,048.7 ms**（989.2 / 1,170.8 / 1,048.7） | 2,082–2,249 ms |
| 内存 WS | 204.9 MB | **193.5 MB**（193.5 / 192.5 / 198.7） | 471–494 MB |
| 提交内存 | 179.8 MB | **143.9 MB** | 481 MB |
| 子进程 | 0 | **0** | 1（`QtWebEngineProcess` 87–90 MB） |
| 原型代码量（qml + main.py，不含 probe） | 1,743 行 | **1,622 行**（main.py 228 + qml 1,394；-121，≈ -6.9%） | — |

- `mica_readback = DwmGetWindowAttribute(hwnd, 38) = 2`（3 次全部 2）。
- 深浅色都测：`Main.qml` 的 `setThemeDark(v)` 走同一条 `Theme.setDark → Connections → system.applyAppTheme`；
  `shot-home.png` / `shot-theme.png`（深）、`shot-home-light.png` / `shot-theme-light.png`（浅），
  色种均 > 50（深 4,329–4,376 / 1,335–2,365；浅 421–1,115，纯白底色少属正常）。
- 截图用 `PrintWindow(HWND, PW_RENDERFULLCONTENT)`，按窗口 HWND 抓，一次成功。
- 详细文件清单与逐项对照见 `prototype/qml_win11/README.md`。

### 7.2 三个实现坑（已修）

1. `FluentWinUI3` Button 背景 `Config` 写死 `minWidth: 98`：三连小按钮撑破卡片 → 按 contentItem 算 `implicitWidth`。
2. `RowLayout` 里标题列不收缩，徽章被顶出卡片 → `Layout.minimumWidth: 0` + `Layout.preferredWidth: 1` + 卡片 `clip: true`。
3. `FluentWinUI3` 的 `ButtonBackground` 对 `highlighted` 无视 `enabled` 一律画强调色 → `highlighted: tone === "primary" && enabled`。
4. **`setContextProperty` 不接管 QObject 所有权**：`SystemBridge` 若只是 `load_window` 的局部变量，返回即被回收，
   QML 里 `system.applyAppTheme()` 静默失效（按钮点了只变 QML 颜色、Qt 调色板/标题栏不变，浅色测试按钮全黑）
   → `bridge.setParent(engine)`。这一条对正式 `qt_qml/bridge.py` **同样适用**（必须给 bridge 定 parent 或 global 引用）。

### 7.3 结论

- 代码量较复刻版降约 6.9%（1,743 → 1,622，口径：全部 qml + main.py，不含各自 probe），主要省掉 `Tokens.qml`(111)、光球/渐变/玻璃层、自绘 Switch、卡片色晕。
- 启动与内存同技术栈量级：首帧 ~1.05 s、WS ~193.5 MB、0 子进程。
- 全量落地见 `KNOWLEDGE/dual-ui-qml.md`（KB-PERF-046）：预计 3,500–5,500 行，净减约 1,400–3,400 行。
- 未决：`FluentWinUI3` 许可待核实；Mica 需 Win11 build ≥ 22621；主题页「光球」文案照抄源文未改——旧 Web UI 原文准确不动，正式 `qt_qml` 只改新 UI 这一句。
- 正式落点（2026-12-23 P2）：原型组件已迁入 `qt_qml/`（`main.py` + `bridge.py` + `shell.py` + `qml/**`，可改副本），`prototype/qml_win11/` **保留作对照，不再修改**；新 UI 的主题页文案已改为 Mica 描述，旧 Web UI 原文未动。

## 变更记录

- 2026-12-23 首次记录：最小验证实测（启动 / 内存 / 代码量 / 视觉差异），KB-PERF-045。
- 2026-12-23 补充：Windows 11 设计规范的落地条件实测——QtWidgets 内置 `windows11` 风格、
  Qt Quick Controls 内置 `FluentWinUI3` 风格（PySide6 6.12 自带，目录内无独立 LICENSE 文件，
  许可条款**待验证**）；本机 build 26300 → Mica/Acrylic 可用（`DWMWA_SYSTEMBACKDROP_TYPE=38`）；
  Segoe UI Variable 与 Segoe Fluent Icons 字体在位。
  Win11 规范不改启动/内存量级（由技术栈决定），增量收益在：代码量（标准控件替代自绘）、
  无障碍（屏幕阅读器/高对比度/键盘导航随标准控件到位）、主题系统可整删（跟随系统深浅色与强调色）。

- 2026-12-23 补充第 7 节：Win11 Fluent 原型（保留排版）实测与四个实现坑（含 `SystemBridge` 生命周期坑）。
- 2026-12-23 P2：原型组件迁入正式目录 `qt_qml/`（`main.py`/`bridge.py`/`shell.py` + `qml/**`），
  原型目录保留作对照且不再修改；新 UI 首页与设置·主题已接真实 `AppActions`。
