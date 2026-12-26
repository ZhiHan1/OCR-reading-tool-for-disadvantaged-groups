# QML 原型 · 保留旧版排版 + Windows 11 / Fluent 视觉（P0 验证）

> 验证用原型，不是产品代码。目录 `prototype/qml_win11/`，不参与 `build_web.py` / `OCR_Reader_Web.spec`。

## 这次在验证什么

前一轮（`prototype/qml_min/`）照抄了旧的「深蓝紫 + 光球 + 霓虹」观感，结论是代码量反而增加。
本轮按照用户最终要求：**排版方式、信息架构沿用现有 Web 版（`qt_web/web/`），视觉规范整体换成 Windows 11 / Fluent**。
只做「首页」和「设置 · 主题」两页，其余导航项可点但只显示占位文案。

## 怎么跑

```powershell
$env:PYTHONIOENCODING='utf-8'
py -3.14 prototype\qml_win11\main.py     # 直接看窗口（QQuickStyle=FluentWinUI3 + DWM Mica）
py -3.14 prototype\qml_win11\probe.py    # 3 次冷启动测量 + 深浅色截图 → probe-result.json
```

`probe.py` 会自己拉起 3 个独立子进程，跑完自动退出，覆盖写 `probe-result.json` 与 4 张截图。

## 实测结果（本机 Qt 6.12.0 / PySide6 6.12.0 / 窗口 1100×680 / DPR 1.25）

| 指标 | 复刻版 `qml_min` | **本次 Win11 Fluent 版** | 现状 HTML（`performance.md` §15.6） |
| --- | --- | --- | --- |
| 首帧 / 内容就绪 | 1,119.9 ms（中位） | **1,048.7 ms**（989.2 / 1,170.8 / 1,048.7） | 2,082–2,249 ms |
| 内存合计 WS | 204.9 MB | **193.5 MB**（193.5 / 192.5 / 198.7） | 471–494 MB（含渲染进程） |
| 提交内存 | 179.8 MB | **143.9 MB** | 481 MB |
| 子进程数 | 0 | **0** | 1（`QtWebEngineProcess` 87–90 MB） |
| 原型代码量（qml + main.py，不含 probe） | 1,743 行 | **1,622 行**（-121，≈ -6.9%） | — |

Mica 回读：`DwmGetWindowAttribute(hwnd, 38) == 2`，3 次都是 2。

截图（颜色种类 > 50 一律有效；浅色因纯白 Mica 底、色种少是正常的）：

| 文件 | 大小 | 色种 |
| --- | --- | --- |
| `shot-home.png`（深色） | 1377×889 | 4,333 / 4,376 / 4,329 |
| `shot-theme.png`（深色） | 1377×889 | 1,871 / 1,335 / 2,365 |
| `shot-home-light.png`（浅色） | 1377×889 | 661 / 1,115 / 1,015 |
| `shot-theme-light.png`（浅色） | 1377×889 | 421 / 628 / 629 |

深浅色都测了：`Main.qml` 的 `setThemeDark(v)` 给 probe 用，走同一条 `Theme.setDark → Connections → system.applyAppTheme` 路径。

## 文件清单（行数）

| 文件 | 行数 | 说明 |
| --- | --- | --- |
| `main.py` | 228 | 入口 + `SystemBridge`（系统深浅色/强调色、DWM Mica、Qt 调色板） |
| `qml/Main.qml` | 485 | 外壳：侧边栏 222 / 顶栏 / 内容 Flickable / 结果区 / 状态栏；`ApplicationWindow` 透明底 |
| `qml/ThemePage.qml` | 227 | 设置 · 主题（页签行 + 外观模式 + 窗口效果） |
| `qml/FuncCard.qml` | 183 | 功能卡（图标 44 / 名称+描述 / 徽章 / 按钮行 / 热键） |
| `qml/HomePage.qml` | 121 | 首页：分区标题 + grid-2 + grid-3，文案抄 `home.js` 的 `META` |
| `qml/ThemeModeCard.qml` | 98 | 外观模式选择小卡（带 3 条预览条） |
| `qml/Theme.qml` | 71 | 单例调色板：WinUI 3 语义色深浅两套 + 圆角 4/8 |
| `qml/NavItem.qml` | 63 | 导航项（选中态淡填充 + 左侧 3px 强调色条） |
| `qml/Btn.qml` | 65 | 包装 `FluentWinUI3` 的 Button（按内容宽度，禁用态不走强调色） |
| `qml/SectionHead.qml` | 47 | 分区标题 + 副标题 + 细线 |
| `qml/IconBtn.qml` | 33 | 结果区 28×28 图标按钮 |
| `qml/qmldir` | 1 | `singleton Theme 1.0 Theme.qml` |
| **合计（qml + main.py）** | **1,622** | 与 `probe-result.json` 的 `qml_line_count` 一致 |
| `probe.py` | 373 | 测量脚本（口径同 `qml_min/probe.py`） |

## 哪些是 Win11 规范，哪些是保留旧版

**Win11 / Fluent 规范（新写的部分）**

- 字体：`Segoe UI Variable Text/Display`（回落到 Segoe UI → Microsoft YaHei UI），正文 12–13px、标题 DemiBold；图标用 `Segoe Fluent Icons` 字形，无 emoji。
- 圆角：卡片/顶层容器 8，按钮/徽章/键帽/输入类控件 4（`Theme.rCard` / `Theme.rCtrl`）。
- 材质：Mica（DWM `DWMWA_SYSTEMBACKDROP_TYPE=2`）作窗口底；内容区与侧边栏叠 `LayerFillColorDefault` 语义半透明层；卡片用 `CardBackgroundFillColorDefault` + 1px 描边。**没有任何自绘模糊、光球、霓虹、阴影。**
- 深浅色：跟随系统 `AppsUseLightTheme`；强调色取 `ColorizationColor`（本机 `#0078D4`）；标题栏深浅色随主题。
- 控件：`QQuickStyle.setStyle("FluentWinUI3")`，按钮/开关/滚动条直接用风格自带实现。
- 配色：WinUI 3 语义色近似值（TextFill / ControlFill / ControlStroke / SystemFill 状态色），无荧光色。

**保留旧版排版（尺寸/结构抄 `layout.css` / `components.css` / `pages.css`）**

- 侧边栏 222 + 外边距 14；brand 40 图标 + 名称 + 副标；导航分组「识别 / 处理 / 系统」顺序一致；底部「引擎运行中」胶囊。
- 顶栏：标题 25px + 描述 + 右上主题切换按钮。
- 首页：两个分区标题（文案逐字抄 `home.js`）→ grid-2（功能1、功能2）→ grid-3（功能3、漫画、游戏）；卡片内部结构、`META` 文案、按钮文案与可用状态、热键 `F7/F9/F4` 全照旧。
- 结果区：「识别结果」+「所有功能共用」+ 两个图标按钮 + 占位文案；底部状态栏「就绪」+「停止朗读」。
- 设置·主题：7 个页签横排 + 「外观模式」（深色/亮色两张小卡）+ 「窗口效果」（毛玻璃开关 + 一行说明，文案逐字抄 `settings.js`，包含原句里的"光球"——源文案未改，见下）。

## 已知问题 / 与旧版的差异

1. **grid-3 标题换行**：和 Web 版在 1100px 宽度下一致（卡片内宽 ≈ 221，徽章占 65，标题列 ≈ 88），属于保留排版的结果，不是 bug。
2. **主题页说明文案仍写「模糊底层的光球与背景」**：逐字照抄 `settings.js` 的原文。旧 Web UI 有光球层，原文正确、**不动**；只有新 Win11 版没有光球，做正式 `qt_qml` 时把这一句改成描述 Mica 即可（一行文案，`qt_web` 不受影响）。
3. **只做两页**：其余页面只见导航占位；设置只有「主题」页签。
4. **Mica 需要 Win11 build ≥ 22621**：更老系统会退回纯色底（`Theme.backdropOn=false` 分支已留）。
5. **`FluentWinUI3` 许可**：随 PySide6 分发，目录内无独立 LICENSE 文件，商用前需核实（待验证）。
6. **Qt Quick 的 Fluent 控件与 Web 的 100% 一致做不到**：禁用态、渐变描边由风格决定，已按 Win11 语义做过修正（`Btn.qml` 的 `highlighted: tone === "primary" && enabled`）。

## 踩过的坑（已修，值得记）

- `FluentWinUI3` 的 Button 背景在 `Config` 里写死 `minWidth: 98`，2 个汉字的按钮三连会把卡片撑破 → `Btn.qml` 按 contentItem 宽度算 `implicitWidth`。
- `FuncCard` 标题列在 `RowLayout` 里不会收缩到 88px，会把徽章顶出卡片 → 给文字列/文本加 `Layout.minimumWidth: 0` + `Layout.preferredWidth: 1`，卡片加 `clip: true`。
- `FluentWinUI3` 的 `ButtonBackground` 对 `highlighted` 无视 `enabled` 一直画强调色，禁用按钮变"亮蓝但点不动" → `highlighted: tone === "primary" && enabled`。
- `setContextProperty` 不接管 QObject 所有权：`SystemBridge` 是 `load_window` 里的局部变量时，返回后就被回收，QML 里 `system.applyAppTheme()` 静默失效（按钮点了只变 QML 颜色，Qt 调色板 / 标题栏不变）→ `bridge.setParent(engine)`。
- 抓窗口截图必须按 HWND 用 `PrintWindow(PW_RENDERFULLCONTENT)`；抓全屏再裁会抓到别的窗口。
- 深色测试完必须再测浅色：浅色第一次抓出来按钮全黑，就是上面 `SystemBridge` 被回收导致的（Qt 调色板没切）。

## 与 `qml_min` 原型对比的意义

- 代码量从 1,743 降到 1,622（qml + main.py，不含 probe）：**少的主要是自绘视觉**（`Tokens.qml` 111 行、`Main.qml` 的光球/渐变/玻璃层、`FuncCard` 的色晕、自造 `Switch.qml` 等）。
- 启动 / 内存与 `qml_min` 同一量级（同技术栈决定）：仍在 ~1.0–1.1 s 首帧、~190–200 MB WS。
- 线性外推全量 6 页 + 7 设置页签：约 3,500–5,500 行（相对现有 Web 前端 5,964 行 + Web 适配层，净变化约 -1,400 ~ -3,400 行，详见 `KNOWLEDGE/dual-ui-qml.md`）。

## 变更记录

- 2026-12-23 初版：保留排版的 Win11 Fluent 原型；修布局溢出/按钮禁用态/桥生命周期三个问题；补浅色两次截图；实测数据见上。