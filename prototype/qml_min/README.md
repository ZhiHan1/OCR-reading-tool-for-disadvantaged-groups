# QML 最小验证原型（prototype/qml_min）

目的：回答「把 HTML + QWebEngineView 换成 QML 原生界面值不值」。
这不是产品代码，只是两个画面（首页 / 设置·主题）的保真复刻 + 真实测量。

## 怎么跑

```powershell
py -3.14 prototype/qml_min/main.py      # 直接看界面
py -3.14 prototype/qml_min/probe.py     # 跑 3 次冷启动测量，输出 JSON + 截图
py -3.14 prototype/qml_min/baseline_html.py   # HTML 版基线（截图 + 进程内存，只读）
```

交互：点侧边栏「首页 / 设置」可切换两个画面；主题页的「毛玻璃效果」开关真的
会切换 MultiEffect 模糊（原型里唯一的可交互功能）。其余按钮只是画的。

## 测到什么

`probe.py` 父进程起 3 个独立子进程（真冷启动），每次测：

| 指标 | 定义 |
| --- | --- |
| `process_start_ms` | 进程创建 → `QGuiApplication` 构造完成（perf_counter/QPC 跨进程同基准） |
| `engine_load_ms` | `QQmlApplicationEngine.load()` 耗时 |
| `first_frame_ms` | 进程创建 → `QQuickWindow.frameSwapped` 第一次触发 |
| `gui_ws_mb` / `gui_commit_mb` | 本进程工作集 / 提交（psutil，与 tools/measure_app_processes.py 同 API） |
| `child_procs` | 子进程列表（QML 版为 0） |
| `screenshot` | `QQuickWindow.grabWindow()` → shot-home.png / shot-theme.png |

结果写在 `probe-result.json`（runs 数组 + median）。

HTML 版对照数字：

- 内存：`measure_app_processes.py`（RSS 381MB + QtWebEngineProcess 90MB ≈ 471MB）
  与 `baseline_html.py`（407MB + 87MB ≈ 494MB WS / 481MB 提交）。
- 启动耗时：`KNOWLEDGE/performance.md` §15.6（2026-12-23 实测，2 样本）：
  import 239/257ms → window_init 730/630ms → show 163/130ms → loadFinished
  2206/2028ms → 前端就绪 2249/2082ms。

## 和现在不一样的地方（诚实清单）

结构、尺寸、配色全部照抄 `qt_web/web/css/*.css` 与 `home.js` / `settings.js`，
但 QML 有几个 Qt 层面的硬限制，导致下面的差异：

1. **毛玻璃是"全局模糊"不是"逐面板采样"**。CSS `backdrop-filter` 是每个面板
   各自模糊它背后的像素；QML 没有等价 API，这里用一张整窗背景的
   `ShaderEffectSource + MultiEffect` 模糊铺底、面板保持半透明来近似。
   因为背景本来就是柔和渐变，肉眼看不出差别；但语义不同（面板之间如果
   相互重叠，模糊不会"穿透"中间面板）。
2. **面板/按钮没有阴影**。CSS `box-shadow: 0 18px 44px -18px rgba(0,0,0,.7)`
   没做（MultiEffect 的 shadow 可以做，但每张卡多一层 FBO，原型里省了）。
   深色背景下本来就几乎看不见，但 hover 抬起、主按钮的青色 glow 也都没有。
3. **没有 hover / :active / 过渡动画**。nav-pill 有滑动动画（QML Behavior），
   其余交互态（按钮 hover 变色、按下缩放、卡片上浮）全部缺失。
4. **渐变文字**（`.page-title .accent` 的 cyan→violet）用 MultiEffect 遮罩实现，
   等价，但多两层离屏纹理。
5. **噪点层没有**（body::after 的 SVG feTurbulence，opacity 0.045）。
6. **光球 blur(60px) / 卡片 glow blur(46px) 用渐变尾巴近似**。形状位置一致，
   但 CSS 的 blur 是高斯核，渐变是线性衰减——光球边缘的"亮度分布"略有差别。
7. **emoji 依赖 Windows 字体回退**。Chromium 用 Segoe UI Emoji 的彩色字形；
   Qt/DirectWrite 对部分 emoji（📋 ⚙️ ℹ️ 🗑️）回退成单色字形。
   侧边栏图标和按钮里的 emoji 观感比 Web 版"素"。
8. **内容区没有滚动条**（1100x680 下首页内容恰好塞满，没有溢出；更小窗口会裁切）。
9. **字号用 pt 换算**（QML Text 不接受小数 pixelSize），13px → 9.75pt，
   12.5px → 9.375pt，字重靠 Microsoft YaHei 的 DemiBold/ExtraBold 模拟，
   与 Chromium 的 synthetic bold 略有差别（QML 的更细）。

## 文件

| 文件 | 说明 |
| --- | --- |
| `main.py` | QGuiApplication + QQmlApplicationEngine，装字体栈 |
| `probe.py` | 测量（3 次子进程 + 汇总 + 截图有效性校验） |
| `baseline_html.py` | HTML 版基线（截图 + 进程内存，只读） |
| `qml/Main.qml` | 外壳：光球 / 侧边栏 / 顶栏 / 内容区 / 结果区 / 状态栏 |
| `qml/Tokens.qml` | singleton，tokens.css 的数值副本 |
| `qml/FuncCard.qml` `SectionHead.qml` `Btn.qml` `Switch.qml` | 组件 |
| `qml/HomePage.qml` `ThemePage.qml` | 两个画面 |

只用了 QtQuick / QtQuick.Shapes / QtQuick.Effects，没有 QtQuick.Controls。
