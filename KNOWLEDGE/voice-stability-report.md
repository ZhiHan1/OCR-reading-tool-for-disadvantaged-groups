# 语音识别稳定性回归排查报告（相对早期稳定版）

> 说明：§0–§4（含结论速览、证据与当时的修复建议）的代码行号与问题状态记录的是修复前状态；实际修复结果与最终生命周期口径见文末 §9。

- 排查日期：2026-12-24
- 性质：**只读排查**（未修改任何源码、配置或 baseline）
- Baseline：仓库内早期稳定版快照目录 `最原始的未修改未经简优化的稳定版。`
- 当前版本：工作区 `qt_qml/` 新界面栈（用户当前实际运行的是 QML 版 `qt_qml/main.py`，老 Web 版 `qt_web/main.py` 仍在仓库中）

---

## 0. 结论速览

| 优先级 | 问题 | 关键位置 | 直接后果 |
| --- | --- | --- | --- |
| **P0-1** | QML 版完全未接休眠唤醒链路（`PowerMonitor` / `nativeEvent` / `handle_system_resume` / 热键 resume / 置顶重申） | `qt_qml/main.py`、`qt_qml/shell.py`（全目录 0 命中）；对照 `qt_web/main.py:410-411,472,477,506-515` | 休眠唤醒后 PortAudio 设备表过期，录音采到纯静音；提示「未检测到说话」，只能重启软件恢复；常驻进程永不重建 |
| **P0-2** | QML 版完全不处理 `asr-delivery` 事件 | `Main.qml:74-102`、`VoicePage.qml:497-522`、`VoiceFloat.qml:117-125` 均无该分支；对照 `qt_web/web/js/pages/voice.js:161,429` | 自动输入失败/未选定目标/焦点切换，用户完全看不到原因，只看到「文字保留了」 |
| **P0-3** | `cursor_input.begin()` 收紧目标选择，不再回退 `last_external` | `qt_web/cursor_input.py:134-144`（修改自 baseline）；`_tick` 还拒绝未知输入控件 `:202-205` | 从本程序主窗口或语音页按钮开始录音时前台是本进程 → `target=None` → 自动输入必然被丢弃；叠加 P0-2 后无任何提示，体感就是「自动输入不稳定」 |
| **P1-1** | QML 悬浮窗未迁置顶守卫与 `ForegroundWatcher` | `VoiceFloat.qml:5-11`（注释自述未迁） | 被其他置顶窗口遮挡后无法自动恢复置顶；休眠唤醒后丢失置顶；点击录音受阻 |
| **P1-2** | 关闭主窗口时悬浮窗未隐藏，进程不退出且无法恢复主窗；`shutdown()` 收尾不完整 | `Main.qml:619-624`、`qt_qml/main.py:217`、`qt_qml/shell.py:378-410` | 只剩一个无法恢复主窗的悬浮窗；关窗时还会留下未取消的自动输入队列/剪贴板恢复计时 |
| **P1-3** | `clear_result` 把 `voice.session` 置 `None`，随后 `voice.close()` 抛 `TypeError` | `controllers/app_actions.py:152-163,717`；`qt_web/voice_session.py:83,325-326`；`Main.qml:114-118` 注释自述 | 老 Web 版清空后导入配置/恢复默认会炸；QML 只是绕开了该动作，后端缺陷仍在 |
| **P2-1** | `VoiceFloat.placeNearCorner()` 只取主屏尺寸 | `VoiceFloat.qml:89-102` | 多屏/副屏环境下悬浮窗可能定位到主屏而非鼠标所在屏 |
| **P2-2** | `_deliver_translation()` 手动模式用 `ok=bool(text)` 而非 `outcome.ok` | `qt_qml/shell.py:332-346` | 当前 `TranslationResult` 语义下暂等价，但弱化了结果契约，失败原因可能被吞成空文本 |
| **P2-3** | 旧控制器/死状态等冗余 | 见第 5、6 节 | 维护噪音、误导后续开发，且 `test_sleep_resume` 只守老 Web 主窗，是本次漏接线的守门缺口 |

**一句话结论**：baseline 与当前版本的语音核心链路（`core/asr_sensevoice.py`、`core/asr_vad.py`、`core/asr_paraformer_onnx.py`、`qt_web/voice_worker.py`、`qt_web/voice_pipeline.py`、`qt_web/voice_session.py`、`qt_web/asr_models.py`、`qt_web/hotkeys.py`、`qt_web/power_monitor.py`、`qt_web/window_topmost.py`）**逐字节相同**；稳定性下降来自 12 月 QML 新界面栈迁移时**漏接**了老 Web 主窗已有的休眠唤醒与自动输入反馈接线，以及 `cursor_input.begin()` 收紧后 QML 没有承接新的 `asr-delivery` 提示协议。

---

## 1. 排查方法与基线核对

### 1.1 基线对比

- 参考目录 `最原始的未修改未经简优化的稳定版。` 自带 `.git`，其 `HEAD` 与当前仓库同为 `2d9e1bd`，但工作树是较早快照；因此不能直接依赖 `git diff`，实际用**逐文件字节对比 + `difflib` 函数级对比**得到真实差异。
- 当前仓库工作树有大量未提交修改（`git status` 约 266 项），`qt_qml/`、`tests/test_qml_*`、`tools/probe_qml_gui.py`、`KNOWLEDGE/dual-ui-qml.md` 等为未跟踪文件。
- 语音核心文件在 baseline 与当前**完全一致**（见上），排除了 ASR 推理、VAD、模型管理、VAD/静音自检、热键引擎本体发生回归的可能。

### 1.2 已执行的只读探针

1. **`CursorInput` 行为探针**（临时假后端，不碰真实窗口/剪贴板）：
   - 前台为本进程 → `begin()` 后 `target=None`，发出事件 `{'type': 'asr-delivery', 'ok': False, 'text': '请先在目标应用点击输入光标，再开始录音；本次仍保留识别文字'}`。
   - 前台为外部窗口（pid ≠ 当前进程）→ `target=(300, 99999, 400)`；`submit('hello')` 正常写入。
2. **Qt offscreen 关闭顺序探针**：主窗口与悬浮窗都可见时关闭主窗口 → main `invisible`、float 仍 `visible`、`aboutToQuit=False`、`shell._closing=True`；再关 float 才退出。
3. **`VoiceSession` 空 session 探针**：`v.session = None; v.close()` → `TypeError: unsupported operand type(s) for +=: 'NoneType' and 'int'`（`voice_session.py:83` 的 `_discard()` 路径）。

### 1.3 环境限制

- 无法在本机执行真实休眠/唤醒与真实麦克风录音；`logs/` 为空，没有用户故障时间线。
- 因此本轮结论基于 **baseline 差分 + 静态接线检查 + 轻量可执行探针**，代码级证据充分，但建议后续按第 7 节计划做真机验证（含 `PostMessageW` 模拟 `WM_POWERBROADCAST`）。

---

## 2. 语音识别稳定性下降的根因（按影响排序）

### P0-1 QML 版休眠唤醒链路整体缺失（最可能的「休眠后识别不出字 / 要等一段时间」根因）

**证据：**

- 对 `qt_qml/` 全目录（`.py` / `.qml` / `.js`）检索以下关键词，命中数均为 **0**：
  `PowerMonitor`、`nativeEvent`、`WM_POWERBROADCAST`、`handle_system_resume`、`ForegroundWatcher`、`_reassert_float_topmost`、`asr-delivery`、`SystemTray`、`tray`。
- 老 Web 主窗的完整接线位于 `qt_web/main.py`：
  - `:410` `self.power_monitor = PowerMonitor(self)`
  - `:411` `self.power_monitor.resumed.connect(self.voice.handle_system_resume)`
  - `:472` `self.power_monitor.resumed.connect(self.hotkey_engine.handle_system_resume)`
  - `:477` `self.power_monitor.resumed.connect(self._reassert_float_topmost)`
  - `:506-515` `nativeEvent()` 接收 `WM_POWERBROADCAST` 并转发给 `PowerMonitor`
- QML 主窗 `Main.qml:8` 是 `ApplicationWindow`，没有 `nativeEvent`；`qt_qml/main.py::load_window()`（`:226-256`）也没有安装任何原生事件过滤器或创建 `PowerMonitor`。
- `KNOWLEDGE/asr.md` §7.2（KB-ASR-012）明确记录了该问题的机理与三层防护：
  1. PortAudio 只在导入 `sounddevice` 时调用一次 `Pa_Initialize()`，设备表从此固化；Windows 休眠会卸载/复位音频驱动，唤醒后端点重新枚举。
  2. 录音流 `InputStream.start()` 能成功，但采到的是**纯静音**；VAD 15 秒后判定「未检测到说话，已暂停」，提示里看不到真实原因。
  3. 唯一可靠恢复是**重启语音工作进程**（独立进程重启即重新 `Pa_Initialize()`）。
- `qt_web/voice_pipeline.py` 的静音自检（连续 5 秒 < -60 dBFS）只能报可操作错误，**不能自愈**；没有 `PowerMonitor` 时，`VoiceSession._needs_reconnect` 永远不会被置位。
- 用户当前 `config.yaml` 中 `asr.idle_exit_seconds=0`（常驻，不自动退出）。baseline 文档第 7.2 节也指出：常驻模式下工作进程不会因为闲置退出而自然重建，唤醒后若没有唤醒重连，就会一直失效直到重启软件或切换模型触发 `session += 1`。
- 这正好解释「休眠唤醒后可能识别不出文字、需等一段时间」：唤醒后首次按住说话采到静音，等 15 秒超时；重试或做某些触发重建的操作后才恢复。

**修复建议（不改 ASR 核心）：**

1. 在 `qt_qml/main.py` 安装原生事件过滤器（推荐 `QAbstractNativeEventFilter`，因为 `ApplicationWindow` / `QQuickWindow` 无法在 Python 侧简单 override `nativeEvent`），在 `make_app()` 后 `installNativeEventFilter()`，只过滤 `WM_POWERBROADCAST`（`0x0218`），取出 `wParam` 的 `PBT_APMRESUME*` 代码（`0x0012` / `0x0004` / `0x0013`）并复用 `qt_web/power_monitor.py` 的节流逻辑（注意 `PowerMonitor.message` 的 `VoidPtr` 真值陷阱与 3 秒节流、`time.monotonic()` 计时，见 `KNOWLEDGE/asr.md` §7.2 实现要点与 `tests/test_sleep_resume.py`）。
   - 备选方案：在 `PowerMonitor` 中增加一个接收 `(wParam, lParam)` 的槽，由原生事件过滤器直接调用；这样老 Web 版的 `PowerMonitor.nativeEvent` 与新 QML 入口共用同一套节流与消息常量。
2. 在 `QmlWindowShell` 构造/启动阶段（`qt_qml/shell.py:82-160` 一带）接上：
   - `power_monitor.resumed.connect(self.voice.handle_system_resume)`
   - `power_monitor.resumed.connect(self.hotkey_engine.handle_system_resume)`（热键引擎已有 `handle_system_resume`，见 `tests/test_hotkey_topmost.py:405`）
   - `power_monitor.resumed.connect(悬浮窗置顶重申 / 显示)`（见 P1-1）
   - 若未来有 `ForegroundWatcher` 或托盘，也在 resumed 里恢复。
3. 建议把 `PowerMonitor` 实例挂在 shell（或由 main 注入），并在 `shutdown()` 中断开/停止，避免退出阶段回调。
4. 守门测试（见第 4 节）：新增 QML 唤醒接线测试，并用 `PostMessageW` 向主窗口发 `WM_POWERBROADCAST` 做集成验证。

---

### P0-2 QML 版丢弃 `asr-delivery` 事件，自动输入失败无提示

**证据：**

- `qt_web/cursor_input.py:173-174`：
  `self.status.emit(dict(type='asr-delivery', ok=ok, text=text))`
- 事件经 `QmlWindowShell` 接入 `cursor_input.status -> self._api.push`（`qt_qml/shell.py:153`），所以 **QML 确实收到了 `asr-delivery` 推送**，但没有任何页面消费：
  - `Main.qml:74-102` 只处理 `result` / `status` / `theme` / `translate-result` / `voice-float`；
  - `VoicePage.qml:497-522` 只处理 `asr-state` / `asr-result` / `asr-devices` / `model-folders-changed`；
  - `VoiceFloat.qml:117-125` 只处理 `asr-state`。
- 全 QML 目录检索 `asr-delivery` 为 0 命中。
- 老 Web 版有提示位：`qt_web/web/js/pages/voice.js:161,429`（`#asr-delivery-status`），会显示成功/失败原因。

**影响：**

`begin()` 未选定目标、目标窗口关闭、焦点切换、未知输入控件、`write()` 抛错等所有自动输入异常，用户都看不到任何解释；结果区仍出现「[语音输入] …」和 `asr-result`，于是表现为「识别出来了但没自动输入 / 自动输入不稳定」。

**修复建议：**

- 在 `VoicePage.qml` 增加 `asr-delivery` 分支：更新卡 2 的投递状态文本（成功用 `ok` 色，失败用 `warning`/`danger` 色，并在失败时给出可操作提示，如「请先在目标应用点击输入光标，再开始录音；文字已保留在结果框」）。对应地，在 `VoiceFloat.qml` 也可将失败提示短暂写入 `hint`（保留现有 `asr-state` 覆盖逻辑，注意不要覆盖正在录音的状态文案，可只对 `ok=false` 且非录音中时提示）。
- 同步检查 `clearResult()` / 新一段录音开始时是否应清空上一次投递提示，避免旧错误常驻。
- 若改了 Web 前端 JS/CSS，记住 `qt_web/web/index.html` 的 24 处 `?v=` 需一起 bump（当前 `20261118g`）；只改 QML 不涉及该版本号。

---

### P0-3 `cursor_input.begin()` 收紧目标选择 + `_tick` 拒绝未知控件（自动输入「不稳定」的直接来源）

**证据（当前 vs baseline 的真实行为变更）：**

- baseline `qt_web/cursor_input.py::begin()` 是：
  `self.observe(); self.target = self.last_external`
  ——会回退到上一次的外部窗口（可能把文字粘进上一个应用/上一个输入框）。
- 当前实现（`qt_web/cursor_input.py:134-144`）：
  - `cur = self.observe()`
  - `self.target = cur if cur and cur[1] != os.getpid() else None`
  - 不再回退 `last_external`。
- `_tick()`（`:176-212`）新增：
  - `:183-186` `target is None` → 丢弃并报告「原输入窗口已关闭或未选定；文字已保留在识别结果中」；
  - `:202-205` `not self.target[2] or current[2] != self.target[2]` → 丢弃并报告「输入控件已切换（或目标控件未知）…」。
- 这两处有新守门测试 `tests/test_cursor_input.py:123-175`，属于**有意的安全修复**，不是应当回退的错误改动。

**为什么在 QML 版表现为「稳定性下降」：**

1. 从**主窗口语音页按钮**（`VoicePage.qml` 主按钮 `asr_start{source:'button'}`）开始录音时，本程序窗口就是前台 → `cur[1] == os.getpid()` → `target=None` → 自动输入必然被丢弃。
2. 从**悬浮窗**开始录音时，如果此刻前台是本程序（例如刚点过主窗口、或某些窗口激活行为下 `WindowDoesNotAcceptFocus` 未能保持外部前台），同样 `target=None`。
3. 即便从外部应用开始，如果目标输入控件 `hwndFocus` 为 `None`（部分应用/网页/自绘控件），`_tick` 直接拒绝写入。
4. 老 Web 版至少在页面显示 `#asr-delivery-status` 告知原因；QML 版因 P0-2 静默丢弃，用户只能看到「文字保留在结果中」，体感就是自动输入越来越不稳定。

**修复建议：**

- **不要回退** `begin()` / `_tick()` 的安全收紧；保留现有测试。
- 修复提示链路（P0-2），并在语音页按钮/悬浮窗旁把「自动输入需要先在目标应用点好光标」做成可见提示（`KNOWLEDGE/asr.md` KB-ASR-022 的目标选择规则已存在）。
- 若希望保留「从本程序启动也能自动输入」，应做显式确认或记录用户明确选择的目标，而不是静默回退 `last_external`；建议本轮不做行为回退，先补齐反馈与引导。
- 可补一条守门测试：QML `VoicePage.qml` 必须包含 `asr-delivery` 分支（类似 `tests/test_qml_pages.py:257` 对 `translate-result` 的检查）。

---

### P1-1 QML 悬浮窗未迁置顶守卫与 `ForegroundWatcher`

**证据：**

- `qt_qml/qml/VoiceFloat.qml:5-11` 注释明确写道：
  - 「置顶守卫（`qt_web/window_topmost.py` 的 WinEvent 钩子，KB-WEB-011）本阶段不迁，见报告里的差异说明」；
  - 「不用 QWidget 的 `WA_ShowWithoutActivating`，改由 `Qt.WindowDoesNotAcceptFocus` 保证点击不抢焦点」。
- `VoiceFloat.qml:21-22` 仅设置 `Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus`；`Qt.WindowStaysOnTopHint` 只是初始样式，其他 topmost 窗口（游戏浮层、播放器、部分工具窗）抢到 topmost 带头后，本窗会被压在下面（`tests/test_hotkey_topmost.py:16-17` 与 `KNOWLEDGE/gotchas.md` KB-WEB-011 已记录）。
- `qt_qml/shell.py` 无 `_reassert_float_topmost`、无 `ForegroundWatcher`、无 `PowerMonitor.resumed` 重申置顶；`show_voice_float()`（`:208-217`）只发 `voice-float` 事件，不检查置顶状态。
- 老 Web 版：`qt_web/main.py:190` 建 `ForegroundWatcher`、`:477` resumed 连接 `_reassert_float_topmost`（`:579`）、`:786` 退出时 `stop_topmost_guard()`。

**影响：**

悬浮窗可能被别的置顶窗盖住或唤醒/切换后沉底，用户找不到麦克风或点不到它；属于「语音输入不稳定」的另一条路径（不是识别本身，而是入口丢失）。另外 `WindowDoesNotAcceptFocus` 与 `WA_ShowWithoutActivating` 在 Windows 上的激活行为不等价，需要真机确认点击悬浮窗是否会把前台切到本进程（若会，则雪上加霜触发 P0-3 的 `target=None`）。

**修复建议：**

- 在 QML 侧为悬浮窗实现轻量置顶守卫：可复用 `qt_web/window_topmost.py` 的纯函数（`is_occluded` / `topmost_action` / `ensure_visible_on_top`），通过 Qt 定时器或 `ForegroundWatcher` 触发；获取悬浮窗 HWND 可用 `voiceFloat.winId()`（`QQuickWindow` 在显示后有效）。
- 或至少先接：`show_voice_float` 时 `raise_topmost`、`PowerMonitor.resumed` 时重申置顶、关闭/隐藏时停止钩子，保证主路径可用。
- 真机验证点击悬浮窗后前台进程是否仍为外部应用；若 `WindowDoesNotAcceptFocus` 导致误激活，需要在 Windows 侧通过 `WM_MOUSEACTIVATE` / `WS_EX_NOACTIVATE` 处理（或用 `Qt.WindowTransparentForInput` 不可取，会点不到），并补探针。
- 更新 `KNOWLEDGE/dual-ui-qml.md` §8 与 `VoiceFloat.qml` 注释，避免「报告里的差异说明」继续指向不存在的说明。

---

### P1-2 关闭生命周期回归：主窗关后悬浮窗残留、进程不退出；`shutdown()` 收尾不完整

**证据：**

- `qt_qml/main.py:217`：`app.setQuitOnLastWindowClosed(True)`；QML 版**没有托盘**（全目录 `SystemTray` 0 命中）。
- `Main.qml:621-624`：`VoiceFloat { id: voiceFloat; visible: win.floatWanted }`。`win.floatWanted` 由 `api.state.asr.floating_window === true` 在 `syncFromState()`（`:64-65`）里置真；用户配置 `floating_window: true`，所以悬浮窗默认可见。
- `qt_qml/main.py:254`：`win.closing.connect(shell.shutdown)`。`shutdown()` 置 `_closing=True` 并停掉翻译轮询、`cursor_input.timer.stop()` + `cancel()`、`voice.close()`、停热键、停 worker，但**没有隐藏悬浮窗**，也没有把 `floatWanted` 置 `false`。
- 已运行 offscreen 探针确认：关闭主窗后 main invisible、float 仍 visible、`aboutToQuit=False`、`_closing=True`；只有再关悬浮窗进程才退出。由于主窗已关闭且没有托盘/重新打开入口，用户只剩一个无法恢复主窗的悬浮窗（只能再次点它或任务管理器结束）。
- `qt_qml/shell.py:15-16` 注释写「不建托盘、不 `os._exit`：关窗即退出」，与实际行为不一致。
- 对比老 Web `_on_quit()`（`qt_web/main.py:750-799`）：有 `cursor_input.timer.stop()` + `cancel()`、`voice.close()`、`config.save()`、`pause_hotkeys`、`hotkey_engine.stop()`、`_kb.unhook_all()`、`voice_float.stop_topmost_guard()`、`tray.stop` 并行收尾。QML `shutdown()`（`qt_qml/shell.py:378-410`）缺：
  - `cursor_input.cancel_pending()`（Web 版 `cancel_pending` 由 `copy_text` 等调用，但退出时 `cancel()` 只清队列/target/session，**不会停 `_restore_timer` 与清剪贴板快照**；`shutdown` 只 `timer.stop()`，若 `cursor_input.timer` 与 `_restore_timer` 不是同一个计时器，可能残留剪贴板恢复计划）；
  - `config.save()`（配置写入大多即时保存，但退出前保存一次更安全，尤其设置项有节流/延后写的情况）；
  - `hotkey_engine.stop()` 已调用；`keyboard` 库在当前 `hotkeys.py` 中不再 import，`_kb.unhook_all()` 风险相对低，但若后续恢复 `keyboard` 用法需补；
  - 无托盘/置顶守卫清理（因为没建）。
- `shutdown()` 里 `self.voice.close()` 包在 `try/except` 中；若之前 `clear_result` 把 session 置 `None`，异常会被吞掉，但语音进程可能没被杀干净。

**修复建议：**

- 关闭主窗时（`shutdown()` 或 `Main.qml` 的 `onClosing`）把 `floatWanted = false` / 隐藏悬浮窗，确保 `quitOnLastWindowClosed` 真正退出；或若产品希望关闭主窗保留悬浮窗，则需要托盘/重新打开主窗入口，并让 `shutdown()` 不在此时执行（两者选一，不能现在这样半吊子）。
- `shutdown()` 补 `cursor_input.cancel_pending()`、`config.save()`，并与 `qt_web/main.py::_on_quit` 对齐；可把两边收尾步骤抽到公共函数避免再次分叉（见第 6 节）。
- 注意 `qt_qml/main.py::main()` 退出后的兜底：当前没有 `os._exit(0)`，注释说由 Qt 退出流程结束进程；若有非 Qt 后台线程，需确认进程能真正退出（老 Web 因 QWebEngine/keyboard 需要 `os._exit(0)`，QML 无 QWebEngine，风险较低但建议验证）。

---

### P1-3 `clear_result` 破坏 `VoiceSession.session`，`voice.close()` 抛 `TypeError`（后端口径缺陷）

**证据：**

- `controllers/app_actions.py:152-163`（从 baseline `qt_web/api.py:297-308` 原样迁来）：
  ```python
  try:
      self.host.win.voice.session = None
  except Exception:
      pass
  return {"ok": True}
  ```
- `qt_web/voice_session.py:83,163,192` 多处 `self.session += 1`；`:325-326` `def close(self): self._discard()`；`_discard()` 第一件事就是 `self.session += 1`（探针已复现 `TypeError`）。
- `controllers/app_actions.py:696-717` `_replace_current()` 在导入配置/恢复默认替换配置后会调 `self.host.win.voice.close()`。
- `Main.qml:114-118` 注释已经承认这个坑：
  > 只清本页结果区：后端 clear_result 目前会把 voice.session 置成 None，之后导入配置 / 恢复默认时 voice.close() 的 session += 1 会抛 TypeError。
- QML 的 `clearResult()` 绕开了后端动作；但老 Web 的 `qt_web/web/js/ui/result.js:47` 仍调用 `clear_result`，Web 版用户清空结果后再导入配置/恢复默认就会触发。

**修复建议：**

- 修正 `clear_result`：不要动 `voice.session`（它是录音会话编号，不是结果文本）；若确实要清后端结果文本，应清对应控制器/结果缓存字段。若坚持维持现状，至少 `VoiceSession.close()` 防御 `None`（`self.session = (self.session or 0) + 1` 或统一 `_next_session()` helper），但这只是兜底，不应替代修 `clear_result`。
- 补守门测试：`test_clear_result_does_not_break_voice_close`（或允许 `clear_result` 后 `voice.close()` 不抛异常）+ 反向验证（回退修复后失败）。
- QML `Main.qml` 注释同步更新。

---

### P2-1 悬浮窗多屏定位

- `VoiceFloat.qml:90-102` 用 `Screen.desktopAvailableWidth/Height`（主屏）计算右下角，没有使用当前鼠标所在屏或主窗口所在屏；多屏场景下可能出现在主屏。建议用 `Window.screen` 或按主窗口 `screen` 定位，并在 `onScreenChanged` 时仅首次定位可重算；补 offscreen/多屏探针成本较高，至少加代码审查项。

### P2-2 手动翻译结果判定弱化

- `qt_qml/shell.py:335-346` 手动模式用 `ok: bool(text)` 与 `outcome.error` 拼接；自动模式（`:347`）则正确判断 `outcome.ok`。
- 当前 `TranslationResult` 语义下 `text` 为空基本等价失败，但若后端以后能返回 `ok=True, text=''` 或 `ok=False, text='部分内容'`，语义会漂移。建议改为 `ok=outcome.ok`（或同时要求 `outcome.ok and bool(text)` 并保留 `outcome.error`）。

---

## 3. 其他已核对项（未发现回归）

- `defaults.yaml`：相对 baseline 仅新增 `translation.max_lag_seconds: 6.0` 与注释/测试文本中文化，不影响语音稳定性。
- `qt_web/web/js/pages/voice.js`、`settings.js`、`components.js`：差异主要是自绘 tooltip、复制反馈、引擎选项等 UI 改进；`asr-delivery`、状态更新、自动输入触发逻辑仍在。JS 全量函数扫描 145 个函数，仅 `keys.js:150 restore` 为未使用局部函数（见第 5 节）。
- `qt_web/api.py`：主要把动作抽到 `controllers/app_actions.py`；`WebApi.do_xxx` 变为薄转发。`test_actions_parity.py` 守门动作清单一致。
- `qt_web/voice_pipeline.py` / `voice_worker.py` / `asr_*`：与 baseline 相同；`SILENCE_CHECK_SECONDS` 与进程结构未变。
- QML 事件分发覆盖核对：
  - `Main.qml`：`result` / `status` / `theme` / `translate-result` / `voice-float`；
  - `VoicePage.qml`：`asr-state` / `asr-result` / `asr-devices` / `model-folders-changed`；
  - `TranslatePage.qml`：`translate-result`；
  - `TtsPage.qml`：`tts-progress` / `tts-export-done`；
  - `SettingsTransTab.qml`：`model-folders-changed` / `online-test-result`；
  - `VoiceFloat.qml`：`asr-state`；
  - `scan-state` / `region-changed` / `enabled-changed` / `config-replaced` / `config-current` / `ocr-devices` 没有页面直接 `onEvent` 分支，但 `qt_qml/bridge.py:44-57` 的 `STATE_EVENTS` 包含它们，收到后会使 `state` 缓存失效并触发 `stateChanged`，各页均绑定 `api.state`（HomePage / SettingsFuncTab / SettingsHotkeyTab / SettingsRecogTab / SettingsTransTab / SettingsVoiceTab / ThemePage / TranslatePage / TtsPage / VoicePage / Main），因此属于**间接刷新、已覆盖**；无直接断链。
  - 唯 `asr-delivery` 不在 `STATE_EVENTS`，也不被任何页面处理 → 确认 P0-2。

---

## 4. 修复与优化建议（分批与验证）

### 4.1 第一批（P0，直接恢复语音稳定性）

| 项 | 文件 | 改法 | 守门测试 | 反向验证 |
| --- | --- | --- | --- | --- |
| QML 接入休眠唤醒 | `qt_qml/main.py`、`qt_qml/shell.py`（可复用 `qt_web/power_monitor.py`） | 安装 `QAbstractNativeEventFilter` 监听 `WM_POWERBROADCAST`；`PowerMonitor.resumed` 接 `voice.handle_system_resume`、`hotkey_engine.handle_system_resume`、悬浮窗置顶重申；`shutdown` 断开 | 新增 `test_qml_power_wiring`：断言 QML 入口存在过滤器、shell 连接三路 resumed；集成测试用 `PostMessageW` 发送 `WM_POWERBROADCAST`(0x0218) + `PBT_APMRESUMEAUTOMATIC`(0x0012) 验证 `voice._needs_reconnect` 或 session 变化 | 注释/删除该接线后测试失败，恢复后通过且源码字节一致 |
| QML 显示 `asr-delivery` | `VoicePage.qml`、`VoiceFloat.qml`（可选 `Main.qml` 状态栏） | `VoicePage` 新增 `asr-delivery` 分支与状态文本；失败提示清晰可操作；`VoiceFloat` 非录音中时短暂提示 | 在 `tests/test_qml_pages.py` 增补 `test_voice_page_handles_asr_delivery`；探针模拟 push `asr-delivery` 断言 QML 文本变化 | 删分支后测试失败 |
| 自动输入反馈引导 | `VoicePage.qml`/`VoiceFloat.qml` 文案 | 录音开始前/页面上提醒需要在目标应用选定光标；不改 `cursor_input` 安全逻辑 | 文案/行为测试可放 `test_qml_pages.py` | — |

### 4.2 第二批（P1，自动输入与悬浮窗/生命周期）

| 项 | 文件 | 改法 | 守门测试 |
| --- | --- | --- | --- |
| 悬浮窗置顶守卫 | `qt_qml/shell.py` / `VoiceFloat.qml`（复用 `qt_web/window_topmost.py`） | 显示时与 resumed 时重申置顶；接 `ForegroundWatcher` 或至少定时/激活检查；真机验证 `WindowDoesNotAcceptFocus` 是否保持外部前台 | 参考 `tests/test_hotkey_topmost.py` 的纯函数测试；QML 侧可加 HWND/可见性探针 |
| 关闭生命周期 | `qt_qml/shell.py`、`Main.qml`、`qt_qml/main.py` | 关闭主窗时隐藏悬浮窗（或补托盘 + 恢复入口，二选一）；`shutdown` 补 `cancel_pending()`、`config.save()`，与 Web `_on_quit` 对齐 | 现有 offscreen 关闭探针脚本化：关主窗后 `aboutToQuit=True`/float 不可见；反向验证 |
| `clear_result` 修复 | `controllers/app_actions.py`、`qt_web/voice_session.py` | `clear_result` 不再改 `voice.session`；`close()` 对 `None` 防御（兜底）；更新 `Main.qml` 注释 | `test_clear_result_then_close`（或 `test_clear_result_does_not_break_voice_close`）；反向验证 |

### 4.3 第三批（P2，正确性与体验）

- `VoiceFloat.qml` 多屏定位；`shell.py::_deliver_translation` 用 `outcome.ok`；更新 `KNOWLEDGE/dual-ui-qml.md` §8 与 QML 注释。
- 前端改动若涉及 `qt_web/web/js/**` 或 CSS：同步 bump `qt_web/web/index.html` 24 处 `?v=`（当前 `20261118g`）。

### 4.4 现有测试的守门缺口（为什么这次迁移没被发现）

- `tests/test_sleep_resume.py::test_main_window_listens_for_power_events`（`:135-139`）只断言 `qt_web/main.py` 源码里有 `PowerMonitor` 与 `handle_system_resume`，**没有检查第二界面栈 `qt_qml/`**。
- `tests/test_qml_pages.py` 46 项覆盖页面存在、动作白名单、`translate-result`、`tts-progress`、`asr-state`/`asr-result` 等，但**没有**：`asr-delivery`、休眠唤醒接线、置顶守卫、关闭生命周期、`clear_result` 后 `voice.close()`。
- `tests/test_actions_parity.py` 守动作清单，但 `asr-delivery` 是**事件**不是动作，不在白名单守门范围，容易漏。
- 建议新增一条“事件协议对称性”测试：对比 `qt_web/web/js/**` 监听的 bridge 事件与 QML 各页面 `onEvent` 处理分支（至少列出已知必须字段），防止再漏。

---

## 5. 死代码 / 未调用代码清单

说明：以当前工作区运行时代码（`core/`、`controllers/`、`qt_web/`、`qt_qml/`、`qt_ui/`、`utils/`）为范围，排除 baseline 目录、`.cache/`、`prototype/`、`dist/`、`build/`、`__pycache__/`；同时检查 `tests/`、`tools/` 引用，以区分“完全无引用”与“仅测试/工具使用”。

### 5.1 高置信死代码（运行时不调用）

| 位置 | 符号 | 证据 | 建议 |
| --- | --- | --- | --- |
| `qt_web/api.py:49` + `qt_web/main.py:399` | `_CURRENT_APP` | 只在 main 里赋值，`api.py` 无任何读取点（注释说供 `WebApi._mode_flags` 读，但 `_mode_flags` 已迁到 `controllers/app_actions.py` 且不走该全局） | 删除赋值与全局，或若不删至少更新注释 |
| `qt_web/cursor_input.py:117,131` | `last_external` | `begin()` 收紧后运行时不读取；仅 `observe()` 赋值、`tests/test_cursor_input.py:127,132` 写入验证；注释仍提及 | 可删（同步改测试为构造当前前台外部窗口）；若保留作为诊断字段需注释说明仅观察用 |
| `controllers/voice_input_controller.py` 整套 | `VoiceInputController` 及 `recording_owner` / `start_recording` / `stop_and_recognize` 等 | 只有定义与 `controllers/app_controller.py:139-144 _make_voice_input` 的延迟 import、`qt_ui/bridge.py:53` 注释；`app_controller.py:9,33` 自述 `voice_input` / `asr_service` 在 GUI 进程基本用不上，`qt_web/main.py:554` 明确不构造 | 建议删除或明确移到 `legacy/`；若保留需标 deprecated |
| `controllers/app_controller.py:33,89-90,139-144` | `_make_asr_service` / `asr_service` / `voice_input` / `_make_voice_input` | 运行时无访问；`_make_asr_service` 仅被 `voice_input` 间接引用 | 随旧控制器一起清理 |
| `qt_ui/bridge.py:37,71-73` | `state_changed` 信号 + `emit_state_changed()` | 仅定义；全仓库无 emit 调用与 connect | 删除（`qt_ui/bridge.py` 仅剩 OCR 结果转发实际使用） |
| `core/asr_sensevoice.py:292` | `transcribe_segments` | 仅定义，无调用/测试 | 删除或补测试确认是否对外 API |
| `controllers/translation_controller.py:35-37` | `get_current_model` | 仅定义，无调用 | 删除 |
| `controllers/translation_manager.py:148` | `get_model_key` | 仅定义，无调用 | 删除 |
| `core/hotword_learning.py:337` | `_pinyin_key` | 仅定义；`.cache/cleanup_backup` 有旧调用不算当前调用 | 删除 |
| `core/language_utils.py:23` | `language_display_name` | 全仓库仅定义（`LANG_DISPLAY_NAMES` 等其它函数仍被使用，勿整文件删） | 删除该函数或确认外部插件/文档是否承诺 |
| `core/config_manager.py:261` | `save_config` | 仅定义，运行时统一走 `config.save()` | 删除或标注兼容层 |
| `core/translation_service.py:87-101` | `_register_backends` | 已被 S4 `ensure_backend` 取代；仅 `tests/test_packaging_hiddenimports.py:12` 注释提到历史名字，无调用 | 删除，并把测试注释改为 `ensure_backend`/`_BACKENDS` 动态导入说明 |
| `qt_qml/main.py:204-206` | `SystemBridge.micaReadback` | 仅定义；探针 `probe_qml_gui.py` 自己用 ctypes 读回，未调用该槽 | 删除，或让探针改用该槽并保留（二选一） |
| `qt_qml/qml/Main.qml:125-128` | `setThemeDark(v)` | 仅定义；当前 QML/探针未调用，仅 `prototype/qml_win11` 有同名原型 | 删除或改由探针调用并补测试 |
| `qt_web/web/js/core/keys.js:150-153` | `restore()` 局部函数 | 仅定义，作用域内无调用（其它处直接写 `cap.textContent = oldText`） | 删除 |
| `core/asr_model_locator.py` | 整模块 | 运行时代码无 import；仅 `tools/download_sensevoice.py`、`tools/reverse_check_sensevoice.py`、`tests/test_sensevoice_backend.py` 使用 | 非主链路工具依赖，可保留但标注为工具模块；若追求精简可把测试/工具所需函数内联或移入 tools |

### 5.2 仅测试/文档引用的能力（谨慎判定）

- `core/hotword_learning.py:324 clear_candidates`：仅 `tests/test_hotword_learning.py:131` 调用；文档称底层能力保留。若产品不再有“清空候选词”入口，可考虑删除或保留为 API（建议留着并在文档标注）。
- `core/asr_model_locator.py` 的 `copy_from_dsh` / `report`：工具/诊断用途，非死代码但非运行时主链路。
- `qt_web/release_worker_check.py`：疑似运维/自检脚本，未在其中发现运行时 import；建议归类为 tools 而非运行时（需确认打包清单）。

### 5.3 已核对并纠正的假阳性（不是死代码）

- `qt_qml/bridge.py` 的 `pick_save_path` / `write_clipboard` / `refresh_input_devices`：是 `AppActions` host 协议方法，被动作层与测试/probe 调用，保留。
- `qt_qml/shell.py` 的 `queue_mode` / `hotkey_conflict`：被 `AppActions` 调用，保留。
- `controllers/app_controller.py` 的 `_make_*`：由懒属性动态调用（`_make_ocr_service` 等），不是死代码；但 `_make_voice_input`（旧 tkinter）与 `_make_asr_service` 属旧栈，见 5.1。
- 配置键 `tts.func1_queue_mode` / `func2_queue_mode`：运行时按 `f"{mode}_queue_mode"` 动态拼键，不是未使用配置。
- `controllers/app_actions.py` 的 `_release_one_shot` / `_page_volume` / `_tts_export_worker` / `_test_provider` / `_sensevoice_ready` 等：均有实际调用或测试覆盖，非死代码。

---

## 6. 冷余 / 冗余可优化部分

1. **Web 与 QML 双份后端接线**：
   - `run_shutdown_steps`、热键映射/冲突校验/`apply_hotkeys`/`pause_hotkeys`、翻译轮询 `_drain_translations` 与 `_deliver_translation`、`shutdown` 收尾步骤，在 `qt_web/main.py` 与 `qt_qml/shell.py` 各有一份。本次 P0-1/P1-2 就是双份实现漂移导致的漏接线。
   - 建议抽一个 Qt 无关的 `voice_runtime`/`app_wiring` 辅助层（或让 `qt_web/main.py` 与 `qt_qml/shell.py` 共用同一套绑定函数），至少把“resumed 要连哪几路”“shutdown 要收哪几步”做成表驱动函数，两边都调用，测试只测一份。
2. **置顶守卫重复投资**：`qt_web/window_topmost.py` 已有成熟纯函数与 `ForegroundWatcher`，QML 侧不要重新发明，直接复用；`VoiceFloat.qml` 注释与 `KNOWLEDGE/dual-ui-qml.md` §8 的“未迁”说明在接入后同步删除。
3. **`qt_web/api.py` 薄转发层与 `AppActions` 并存**：`WebApi.do_xxx` 现在基本是 `self._actions.xxx` 一行转发，保留它符合兼容/测试需要，但 `_CURRENT_APP`（5.1）与过期注释应清掉，避免后人误以为有读取方。
4. **`qt_qml/shell.py` 注释与行为不一致**：文件头“关窗即退出”与实际残留悬浮窗矛盾；`_deliver_translation` 手动模式 `ok=bool(text)` 可简化/对齐 `outcome.ok`。
5. **`VoiceSession.close()` 健壮性**：`session += 1` 假设 `session` 永远是 int；即使修掉 `clear_result`，也可抽出 `_next_session()` 统一防御，减少同类崩溃面。属于冷余加固而非根因修复。
6. **测试入口重复与守门偏向老 Web**：`test_sleep_resume.py`、`test_hotkey_topmost.py`、`test_qml_pages.py` 之间的覆盖存在“只守 Web 不守 QML / 只守动作不守事件”的缝隙，建议把“必须两边同时满足”的接线抽象成共享断言，避免后续第三个界面栈再漏。
7. **非运行时目录**：`.cache/cleanup_backup/`、`prototype/qml_win11/` 不仅含旧代码，还含同名函数（如 `_pinyin_key`、`micaReadback`、`setThemeDark`）会污染全仓库 grep 结果；建议扫描/打包明确排除（若 `build_web.py` 尚未排除，值得核对 spec），并避免把备份/原型代码当作引用证据。
8. **文档同步**：`KNOWLEDGE/asr.md` §7.2 已把 `PowerMonitor` 写在 `qt_web/power_monitor.py` 且描述为“主窗口 nativeEvent”，QML 接入后应把入口说明改为“Web 主窗 nativeEvent / QML 原生事件过滤器”共用；`KNOWLEDGE/dual-ui-qml.md` §8 的已知差异在修复后收敛。

---

## 7. 建议的验证计划（供批准修复后执行）

1. **单元/守门测试**：
   - 新增 QML 唤醒接线与 `PostMessageW(WM_POWERBROADCAST)` 测试；
   - 新增 QML `asr-delivery` 事件处理测试；
   - 新增关主窗后进程退出/悬浮窗隐藏测试（offscreen 探针脚本化）；
   - 新增 `clear_result` 后 `voice.close()` 不抛异常测试；
   - 保留并运行现有全量：`py -3.14 -m unittest discover -s tests -v`、`py -3.14 tools\smoke_gui.py`。
2. **反向验证**（按仓库纪律）：
   - 对每个新增守门测试，先回退修复确认测试失败，再恢复修复确认通过且源码字节一致（UTF-8 无 BOM + LF），最后清理 `__pycache__`。
3. **真机手测**：
   - 休眠 1 次以上唤醒，空闲时与录音中分别触发：应看到「系统已唤醒，下次开始录音前会自动重连麦克风」/「本次录音结束后将重连麦克风」，唤醒后首段录音正常识别；
   - 从主窗口按钮、从悬浮窗、从外部应用分别开始录音，验证 `asr-delivery` 提示与自动输入结果符合预期；
   - 打开其他置顶窗口遮挡悬浮窗，确认自动重新置顶；
   - 点击关闭主窗（悬浮窗开着），确认行为符合选定方案（退出或托盘可恢复）；
   - 清空结果后导入配置/恢复默认，确认无 `TypeError`。
4. **不修改 baseline**：所有修复只在当前工作区进行；不动 `最原始的未修改未经简优化的稳定版。` 与 `config.yaml`（除非用户明确要求）。

---

## 8. 关键文件索引

- `qt_qml/main.py`（应用入口、`setQuitOnLastWindowClosed(True)`、`load_window`、`SystemBridge`）
- `qt_qml/shell.py`（`QmlWindowShell`：语音/热键/翻译/关闭收尾）
- `qt_qml/bridge.py`（`STATE_EVENTS`、`QmlBridge` 事件转发）
- `qt_qml/qml/Main.qml`（主窗事件分发、悬浮窗可见性、`clearResult` 注释）
- `qt_qml/qml/VoicePage.qml`（`asr-*` 事件、按住说话）
- `qt_qml/qml/VoiceFloat.qml`（悬浮窗、置顶标志、定位、`WindowDoesNotAcceptFocus`）
- `qt_web/main.py`（老 Web 完整接线基准：PowerMonitor、nativeEvent、ForegroundWatcher、托盘、`_on_quit`）
- `qt_web/power_monitor.py`、`qt_web/window_topmost.py`、`qt_web/voice_session.py`、`qt_web/cursor_input.py`
- `controllers/app_actions.py`（动作层：`clear_result`、`_replace_current`）
- `KNOWLEDGE/asr.md` §7.2（KB-ASR-012）、KB-ASR-022；`KNOWLEDGE/dual-ui-qml.md` §8；`KNOWLEDGE/gotchas.md`（KB-WEB-011）
- `tests/test_sleep_resume.py`、`tests/test_keepalive_restart.py`、`tests/test_cursor_input.py`、`tests/test_hotkey_topmost.py`、`tests/test_qml_pages.py`、`tests/test_qml_lifecycle.py`、`tests/test_actions_parity.py`

---

## 9. 修复实施结果（2026-12-24）

> 用户补充口径：关闭主窗时不退出软件、也不关闭麦克风悬浮窗；只有托盘「退出软件」才隐藏悬浮窗并退出。

| 项 | 实施 | 守门 |
| --- | --- | --- |
| P0-1 | `qt_qml/main.py` 新增 `PowerNativeEventFilter` / `install_power_filter`（`load_window` 安装、`shutdown` 卸载）；`qt_qml/shell.py` 构造 `PowerMonitor`，`resumed` 连接 `voice.handle_system_resume`、`hotkey_engine.handle_system_resume`、`_reassert_float_topmost` | `tests/test_sleep_resume.py::QmlPowerWiringTest` 3 项（含 `PostMessageW` 实测）；`tests/test_qml_lifecycle.py` 真加载断言 `_power_filter` 已安装 |
| P0-2 | `VoicePage.qml` 分发 `asr-delivery` → `applyDelivery`（`deliveryMsg/deliveryOk/deliveryKind` + 卡 2 可见 `Text`）；`VoiceFloat.qml` 非录音时把 `shortDeliveryHint` 写入 `hint` | `test_qml_pages` 的 VoicePage/VoiceFloat 事件断言；`test_qml_lifecycle` 推送 `asr-delivery` 断言两处可见 |
| P0-3 | 保留 `cursor_input` 的安全收紧；`VoicePage.beginDeliveryHint` 在 `modeStart` / `startHold` 成功后显示「目标应用在前台并点好输入光标」引导，状态栏补 `warn` 配色 | `test_qml_pages::test_voice_page_surfaces_auto_input_guidance` |
| P1-1 | `shell.py` 持有 `ForegroundWatcher`，`attach_float_window` 接 `visibleChanged` / `screenChanged` 与 `eventFilter`；显示时启动、隐藏时停止；唤醒 / 屏幕变化 / 拖动松手重申置顶；`shutdown` 停止 | `test_qml_pages::test_shell_wires_float_topmost_guard`；`test_qml_lifecycle` 断言 watcher 启停 |
| P1-2 | `Main.qml` 新增 `allowClose` / `onClosing`：关闭主窗只隐藏到托盘；`main.py` 设 `setQuitOnLastWindowClosed(False)`，不把 `QQuickWindow.closing` 直连 Python 槽（PySide6 不能转换 `QQuickCloseEvent*`），`aboutToQuit` 兜底 `shutdown`；`shell.py` 用 `QSystemTrayIcon` 提供「显示主窗口 / 退出软件」，`quit_app` 置 `allowClose` 后 `shutdown` + `app.quit`；`shutdown` 补隐藏悬浮窗、`cancel_pending`、`config.save`、卸载置顶守卫与唤醒过滤器 | `test_qml_pages::test_main_close_hides_and_keeps_float_until_quit`；`test_qml_lifecycle` 真关闭主窗断言主窗隐藏、悬浮窗仍可见、`show_main_window` 恢复、`quit_app` / `shutdown` 后隐藏并卸载钩子 |
| P1-3 | `controllers/app_actions.py::clear_result` 不再碰 `voice.session`，只 `cancel_pending`；`qt_web/voice_session.py` 新增 `_next_session()` 防御 `None` 并替换三处 `session += 1`；`Main.qml` `clearResult` 注释同步 | `test_actions_parity::ClearResultSessionSafetyTest`；`test_keepalive_restart::SessionCounterDefenseTest` |
| P2-1 | `VoiceFloat.qml` 新增 `anchorScreen`，`placeNearCorner` 优先用它（`desktopAvailableWidth/Height` + `virtualX/Y`）；`Main.qml` 传 `anchorScreen: win.screen`；`onScreenChanged` 未定位时重摆 | `test_qml_pages::test_voice_float_uses_anchor_screen_for_multiscreen` |
| P2-2 | `shell.py::_deliver_translation` 手动模式 `ok = bool(outcome.ok) and bool(text)`，`error` 用 `outcome.error` 兜底 | `test_qml_pages::test_manual_translation_uses_outcome_ok` |

**验证**：全量 `py -3.14 -m unittest discover -s tests -v` **840 项 OK（skipped=1）**；
`py -3.14 tools/smoke_gui.py` **`ok:true`**；`py -3.14 tools/probe_qml_gui.py`
**`QML_PROBE_OK`**（22 张截图、`qt_messages=[]`、`clear_result_action ok:true`）；另用
真实 Windows 窗口（临时配置）向 QML 主窗 `PostMessageW(0x0218, 0x0012, 0)` 实测
`voice._needs_reconnect=True` 且提示切到「系统已唤醒，下次开始录音前会自动重连麦克风」，
并验证关主窗保留悬浮窗、`quit_app()` 后隐藏悬浮窗并卸载置顶钩子；15 组反向验证
（逐项回退修复 → 对应守门测试 FAIL → 恢复源码字节一致并复跑 PASS）全部通过。
测试/探针均使用临时 `Config`，未写入仓库 `config.yaml`；未修改 baseline 目录，
未执行 `git add/commit`。
