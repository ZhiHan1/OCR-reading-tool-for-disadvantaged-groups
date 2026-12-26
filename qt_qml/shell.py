"""QML 窗口壳：QML 前端需要的宿主对象（``api.win``）与后端接线。

`controllers/app_actions.py` 的 host 协议里，``host.win`` 是「界面窗口」：
动作层通过它拿 ``voice`` / ``cursor_input`` / 开关表，也通过它调
``apply_hotkeys`` / ``pause_hotkeys`` / ``show_voice_float``。

Web 版这个角色由 ``qt_web/main.py::WebMainWindow``（QMainWindow 子类）担任；
QML 版没有 QMainWindow，所以这里用一个纯 ``QObject`` 壳承担同样职责。
接线顺序、回调、翻译轮询、热键映射全部照搬 ``qt_web/main.py:397-725``，
差别只有三处（都是有意的）：

1. 推送直接走 ``QmlBridge.push(dict)``，不再拼 JSON 字符串；
2. 热键回调必须回到主线程再执行动作（HotkeyEngine 在后台线程调 callback，
   而 Web 版经 QWebChannel 自动排队），见 ``_hotkey_call``；
3. 不 ``os._exit``：主窗关闭只隐藏（保留麦克风悬浮窗），托盘提供「显示主窗口」
   /「退出软件」；只有显式退出才同步隐藏悬浮窗、卸载置顶守卫并并行收尾，
   随后由 Qt 退出流程结束进程（``qt_qml/main.py`` 的 ``main()``）。

语音悬浮窗（``VoiceFloatWindow``）：P3b 起由 QML 侧的
``qt_qml/qml/VoiceFloat.qml`` 承担。本壳负责把开关意图（``show_voice_float`` /
``hide_voice_float``）转成 ``{"type": "voice-float", "visible": bool}`` 推送，
窗口本身的生命周期在 QML 里；置顶守卫（``ForegroundWatcher`` / 唤醒重申）与
休眠唤醒（``PowerMonitor``）由本壳持有，与老 Web 版共用 ``qt_web`` 里的实现。
"""
from __future__ import annotations

import threading
import time

from PySide6.QtCore import (  # noqa: E402
    QCoreApplication,
    QEvent,
    QObject,
    Qt,
    QTimer,
    Signal,
    Slot,
)

from core.config_manager import get_config
from controllers.app_controller import AppController
from controllers.modes import ATTR_TO_MODE, queue_mode_default
from controllers.translation_manager import (
    MANUAL_MODE,
    STALE_DROP_MODES,
    TranslationManager,
)
from qt_ui.bridge import QtResultRouter, SignalBridge
from qt_ui.selector import QtRegionSelector
from qt_ui.selector_adapter import QtSelectorAdapter
from qt_web import window_topmost
from qt_web.cursor_input import CursorInput
from qt_web.hotkey_engine import HotkeyEngine
from qt_web.modes import enabled_map, queue_mode_map
from qt_web.power_monitor import PowerMonitor
from qt_web.voice_session import VoiceSession

#: 关闭链末段并行收尾的总预算（秒），与 ``qt_web/main.py:60`` 一致。
SHUTDOWN_PARALLEL_BUDGET = 2.5


def run_shutdown_steps(steps, budget=SHUTDOWN_PARALLEL_BUDGET):
    """并行执行关闭收尾步骤（逐字照搬 ``qt_web/main.py:63-89``）。

    不能 ``from qt_web.main import run_shutdown_steps``：那个模块顶层导入
    ``QtWebEngineWidgets``，会把 WebEngine 整个拉进 QML 进程
    （守门见 ``tests/test_ui_isolation.py``）。
    """
    started = time.monotonic()

    def _run(fn):
        try:
            fn()
        except Exception:
            pass

    threads = []
    for fn in steps:
        thread = threading.Thread(target=_run, args=(fn,), daemon=True)
        thread.start()
        threads.append(thread)
    deadline = started + budget
    for thread in threads:
        thread.join(max(0.0, deadline - time.monotonic()))
    return time.monotonic() - started


class QmlWindowShell(QObject):
    """QML 版的「主窗口」：持有后端与界面组件，供 ``api.win`` 使用。"""

    # 热键回调（后台线程）→ 主线程执行动作
    _callSig = Signal(str, object)

    def __init__(self, parent=None):
        super().__init__(parent)
        # ---------- 后端（与 qt_web/main.py:398-436 一致） ----------
        self.app = AppController()
        self.config = get_config()
        self.voice = VoiceSession(self)
        self.cursor_input = CursorInput(self)
        # S1（KB-PERF-043）：翻译服务给惰性工厂，首次真正翻译时才构造。
        self.translation_manager = TranslationManager(
            self.config,
            translation_service_factory=lambda: self.app.translation_service,
        )
        self.bridge = SignalBridge()
        self.router = QtResultRouter(self.config, self.translation_manager)
        self.bridge._router = self.router
        # 注入 Qt 选区（替换后端 tkinter selector）
        self.app.screenshot_service.selector = QtSelectorAdapter(lambda: QtRegionSelector())
        self._enabled = enabled_map(self.config)
        self._queue_mode = queue_mode_map(self.config)
        self._closing = False
        self._quitting = False
        self._window = None
        self._float_window = None
        self._power_filter = None
        self._tray = None
        self._tray_menu = None
        self._api = None
        self._voice_float_wanted = False
        self._hotkey_paused = False
        self._float_dragging = False

        # ---------- 翻译队列轮询（qt_web/main.py:486-489） ----------
        self._translation_timer = QTimer(self)
        self._translation_timer.setInterval(120)
        self._translation_timer.timeout.connect(self._drain_translations)

        # ---------- 快捷键（qt_web/main.py:468） ----------
        self.hotkey_engine = HotkeyEngine(self)
        self._callSig.connect(self._run_hotkey_action, Qt.QueuedConnection)

        # ---------- 休眠唤醒（KB-ASR-012；对齐 qt_web/main.py:410-411,472,477） ----------
        # QML 主窗是 ApplicationWindow，Python 侧不能 override nativeEvent；
        # qt_qml/main.py 在 QApplication 上装原生事件过滤器，把消息交给本实例。
        self.power_monitor = PowerMonitor(self)
        self.power_monitor.resumed.connect(self.voice.handle_system_resume)
        self.power_monitor.resumed.connect(self.hotkey_engine.handle_system_resume)
        self.power_monitor.resumed.connect(self._reassert_float_topmost)

        # ---------- 悬浮窗置顶（事件驱动，KB-WEB-011） ----------
        self._float_topmost_watcher = window_topmost.ForegroundWatcher(self._keep_float_on_top)
        self._install_screen_reassert()

    # ================= 接线 =================

    def attach_api(self, api):
        """接上 ``QmlBridge``：事件推送、结果路由、语音、翻译、热键。"""
        self._api = api
        self.bridge.status_updated.connect(self._push_status)
        self.router.result_to_display.connect(self._on_result_to_display)
        self.router.copy_requested.connect(self._copy_to_clipboard)
        # 翻译可用性兜底：开关开着但没有可用模型时，退回「显示 + 朗读原文」
        self.router.translation_available = api.translation_usable

        # 后端回调 → 信号（后端线程安全）
        self.app.func1.on_status_update = self.bridge.emit_status
        self.app.func1.on_result = self.bridge.emit_result
        self.app.func2.on_status_update = self.bridge.emit_status
        self.app.func2.on_result = self.bridge.emit_result
        self.app.func2.on_region_changed = lambda has: self._api.push(
            {"type": "region-changed", "mode": "func2", "has_region": bool(has)}
        )

        # 扫描三兄弟（func3 / 漫画 / 游戏）：不接 on_region_changed，
        # 它们的区域变化由动作层 `_push_regions()` 统一推送（与 web 一致）。
        for attr, mode in ATTR_TO_MODE.items():
            controller = getattr(self.app, attr, None)
            if controller is None:
                continue
            controller.on_status_update = self.bridge.emit_status
            controller.on_result = self.bridge.emit_result
            controller.on_state_changed = (
                lambda running, m=mode: self._api.push(
                    {"type": "scan-state", "mode": m, "running": bool(running)}
                )
            )

        # 语音输入（qt_web/main.py:444-446、557-568）
        self.voice.changed.connect(self._on_voice_session_state)
        self.voice.level.connect(self._on_voice_level)
        self.voice.result.connect(self._on_voice_result)
        self.cursor_input.status.connect(self._api.push)

        self._translation_timer.start()
        self.apply_hotkeys()

        # 配置里开着悬浮窗 → 启动后推一次（等价 ``qt_web/main.py:460-461``）。
        # 用 later(0) 而不是立即 push：此刻 Main.qml 还没加载，立即推送没人接收。
        if bool(self.config.get("asr", "floating_window", default=False)):
            self._voice_float_wanted = True
            self._api.later(0, self._notify_voice_float)

    def attach_power_filter(self, event_filter):
        """记下 QApplication 上安装的原生事件过滤器（关闭时卸载）。"""
        self._power_filter = event_filter

    def attach_window(self, win):
        """记下真实窗口（``focus_main`` / 探针要用），并接管悬浮窗置顶守卫。"""
        self._window = win
        try:
            float_win = win.findChild(QObject, "voiceFloat") if win is not None else None
        except Exception:  # noqa: BLE001
            float_win = None
        if float_win is not None:
            self.attach_float_window(float_win)
        self._setup_tray()

    def attach_float_window(self, win):
        """接上 QML 悬浮窗的显隐/拖动/屏幕变化，驱动事件驱动置顶守卫。"""
        self._float_window = win
        try:
            win.installEventFilter(self)
            win.visibleChanged.connect(self._on_float_visible_changed)
            win.screenChanged.connect(self._on_float_screen_changed)
        except Exception:  # noqa: BLE001
            pass
        try:
            if win.isVisible():
                self._on_float_visible_changed()
        except Exception:  # noqa: BLE001
            pass

    def _install_screen_reassert(self):
        """屏幕增删同样不会产生前台切换事件，但可能让悬浮窗落错屏/沉底。"""
        try:
            from PySide6.QtGui import QGuiApplication

            app = QGuiApplication.instance()
            if app is not None:
                app.screenAdded.connect(lambda _screen: self._reassert_float_topmost())
        except Exception:  # noqa: BLE001
            pass

    # ================= 托盘（关闭主窗保留悬浮窗；显式退出才收尾） =================

    def _setup_tray(self):
        """托盘入口：关闭主窗只隐藏，托盘负责「显示主窗口」与「退出软件」。"""
        try:
            from PySide6.QtGui import QIcon
            from PySide6.QtWidgets import QMenu, QSystemTrayIcon

            from utils.paths import resource_root

            if not QSystemTrayIcon.isSystemTrayAvailable():
                return
            tray = QSystemTrayIcon(self)
            icon_path = resource_root() / "Logo.ico"
            if icon_path.exists():
                tray.setIcon(QIcon(str(icon_path)))
            elif self._window is not None:
                tray.setIcon(self._window.windowIcon())
            menu = QMenu()
            show_action = menu.addAction("显示主窗口")
            show_action.triggered.connect(self.show_main_window)
            quit_action = menu.addAction("退出软件")
            quit_action.triggered.connect(self.quit_app)
            tray.setContextMenu(menu)
            tray.activated.connect(self._on_tray_activated)
            tray.setToolTip("OCR 文字朗读工具")
            tray.show()
            self._tray = tray
            self._tray_menu = menu
        except Exception as exc:  # noqa: BLE001
            print(f"[托盘] 创建失败: {exc}")

    def _on_tray_activated(self, reason):
        try:
            from PySide6.QtWidgets import QSystemTrayIcon

            if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
                self.show_main_window()
        except Exception:  # noqa: BLE001
            pass

    @Slot()
    def show_main_window(self):
        """托盘「显示主窗口」：恢复被隐藏的主窗口。"""
        win = self._window
        if win is None:
            return
        try:
            win.showNormal()
        except Exception:  # noqa: BLE001
            pass
        try:
            win.show()
            win.raise_()
            win.requestActivate()
        except Exception:  # noqa: BLE001
            pass

    @Slot()
    def quit_app(self):
        """托盘「退出软件」：只有显式退出才关闭悬浮窗并收尾。"""
        if self._closing:
            return
        self._quitting = True
        try:
            if self._window is not None:
                self._window.setProperty("allowClose", True)
                self._window.close()
        except Exception:  # noqa: BLE001
            pass
        self.shutdown()
        try:
            from PySide6.QtWidgets import QApplication

            app = QApplication.instance()
            if app is not None:
                app.quit()
        except Exception:  # noqa: BLE001
            pass

    @property
    def window(self):
        return self._window

    @property
    def api(self):
        return self._api

    # ================= 推送小工具 =================

    def _push_status(self, text, kind=""):
        self._api.push({"type": "status", "text": str(text), "kind": str(kind or "")})

    def _push_result(self, text, status="", append=False):
        self._api.push(
            {"type": "result", "text": str(text), "status": str(status or ""), "append": bool(append)}
        )

    # ================= 语音输入 =================

    def _on_voice_session_state(self, state):
        # VoiceSession.snapshot() 自带 type='asr-state'，原样转发即可。
        self._api.push(dict(state))
        if state["phase"] == "starting" and self.cursor_input.session != state["session"]:
            self.cursor_input.begin(
                state["session"], bool(self.config.get("asr", "auto_input", default=True))
            )
        elif self.cursor_input.session != state["session"]:
            self.cursor_input.cancel()

    def _voice_float_is_active(self):
        """悬浮窗是否需要实时电平：有显示意图或窗口当前可见。"""
        if self._closing or self._api is None:
            return False
        if self._voice_float_wanted:
            return True
        win = self._float_window
        try:
            return bool(win is not None and win.isVisible())
        except Exception:  # noqa: BLE001
            return False

    def _on_voice_level(self, level):
        """把真实麦克风电平（0..1）转成 ``asr-level`` 运行时事件给悬浮窗波形。

        与 ``voice-float`` 一样属于纯运行时事件：不进 ``snapshot()``、不触发
        ``QmlBridge`` 状态缓存失效，也不新增动作。悬浮窗未开启/已隐藏时不转发。
        """
        if not self._voice_float_is_active():
            return
        try:
            raw = float(level)
        except (TypeError, ValueError):
            return
        if raw != raw:  # NaN：没有有效电平，别夹成 1.0
            return
        value = max(0.0, min(1.0, raw))
        self._api.push({"type": "asr-level", "value": value})

    def _on_voice_result(self, text):
        # 与 qt_web/main.py:563-568 等价：先推专用结果框，再按开关整段粘贴。
        self.cursor_input.backend.keep_clipboard = bool(
            self.config.get("asr", "copy_to_clipboard", default=True)
        )
        self._api.push({"type": "asr-result", "text": str(text)})
        self._push_result(f"[语音输入] {text}", append=True)
        if self.config.get("asr", "auto_input", default=True):
            self.cursor_input.submit(text, self.voice.session)

    def show_voice_float(self):
        """动作层要的 ``show_voice_float``：置标志并推一条 ``voice-float``。

        等价于 ``qt_web/main.py:570-573``（``show_near_corner()``）——悬浮窗本体
        在 QML 侧（``qt_qml/qml/VoiceFloat.qml``），这里只负责通知它显示。
        """
        self._voice_float_wanted = True
        if self._api is not None:
            self._api.push({"type": "voice-float", "visible": True})
        return True

    def hide_voice_float(self):
        self._voice_float_wanted = False
        if self._api is not None:
            self._api.push({"type": "voice-float", "visible": False})
        return True

    def _notify_voice_float(self):
        """延迟推送悬浮窗意愿（attach_api 时 QML 还没加载，必须等事件循环起来）。"""
        if self._api is None or self._closing:
            return
        self._api.push({"type": "voice-float", "visible": bool(self._voice_float_wanted)})

    # ================= 悬浮窗置顶（KB-WEB-011） =================

    def _on_float_visible_changed(self):
        win = self._float_window
        if win is None:
            return
        try:
            visible = bool(win.isVisible())
        except Exception:  # noqa: BLE001
            visible = False
        if visible and not self._closing:
            self._float_topmost_watcher.start()
            self._ensure_float_on_top(force=True)
        else:
            self._float_dragging = False
            self._float_topmost_watcher.stop()

    def _on_float_screen_changed(self, _screen=None):
        if self._closing:
            return
        self._ensure_float_on_top(force=True)

    def _keep_float_on_top(self):
        """事件回调：被别的进程置顶窗盖住时才重申（事件已合并，这里很轻）。"""
        if self._closing or self._float_dragging:
            # 拖动中位置每秒变几十次，松手时另有一次强制重申。
            return
        win = self._float_window
        try:
            if win is None or not win.isVisible():
                return
        except Exception:  # noqa: BLE001
            return
        self._ensure_float_on_top()

    def _ensure_float_on_top(self, force=False):
        win = self._float_window
        if win is None:
            return
        try:
            hwnd = int(win.winId())
        except Exception:  # noqa: BLE001
            return
        if not hwnd:
            return
        if force:
            window_topmost.raise_topmost(hwnd)
            return
        action = window_topmost.ensure_visible_on_top(hwnd)
        if action in ("restyle", "raise"):
            print(f"[悬浮窗] 重新置顶（{action}）")

    @Slot()
    def _reassert_float_topmost(self):
        """唤醒/屏幕变化后强制重申悬浮窗置顶（不一定伴随前台切换事件）。"""
        try:
            if self._float_window is not None and self._float_window.isVisible():
                self._ensure_float_on_top(force=True)
        except Exception:  # noqa: BLE001
            pass

    def eventFilter(self, watched, event):
        """拖动悬浮窗松手后立刻重申置顶（与 Web 版 ``VoiceFloatWindow.eventFilter`` 等价）。"""
        if watched is self._float_window:
            try:
                kind = event.type()
                if kind == QEvent.MouseButtonPress:
                    self._float_dragging = True
                elif kind == QEvent.MouseButtonRelease:
                    self._float_dragging = False
                    self._ensure_float_on_top(force=True)
            except Exception:  # noqa: BLE001
                pass
        return super().eventFilter(watched, event)

    # ================= 前端访问器（动作层用） =================

    def enabled(self, mode):
        return bool(self._enabled.get(mode, True))

    def queue_mode(self, mode):
        return bool(self._queue_mode.get(mode, queue_mode_default(mode)))

    def set_mode_enabled(self, mode, enabled):
        self.config.set("ui", f"{mode}_enabled", value=bool(enabled))
        self.config.save()
        self._enabled[mode] = bool(enabled)

    def hotkey_conflict(self, key, value):
        """检查候选热键是否与其他项冲突，返回冲突的键名或 None。"""
        try:
            from qt_web.hotkeys import HOTKEY_KEYS, conflicts, normalize_hotkey

            target = normalize_hotkey(value) if str(value).strip() else ""
        except ValueError:
            return None
        if not target:
            return None
        current = {k: self.config.get("hotkeys", k, default="") for k in HOTKEY_KEYS}
        return conflicts(current, key, target) or None

    # ================= 快捷键 =================

    def apply_hotkeys(self):
        """按配置注册全局热键（先清理旧的）。"""
        self.pause_hotkeys(True, clear_only=True)
        self._hotkey_paused = False
        self.pause_hotkeys(False)

    def pause_hotkeys(self, paused, clear_only=False):
        """暂停/恢复全局热键（录制按键时暂停，避免触发功能）。"""
        from qt_web.hotkeys import HOTKEY_KEYS

        if paused:
            self._hotkey_paused = True
            self.hotkey_engine.clear()
            return
        if self._hotkey_paused is False and self.hotkey_engine.bound_count:
            return
        self._hotkey_paused = False

        mapping = {
            "func1_trigger": lambda: self._hotkey_call("trigger_func1"),
            "func2_select": lambda: self._hotkey_call("func2_select"),
            "func2_read": lambda: self._hotkey_call("func2_read"),
            "func3_toggle": lambda: self._hotkey_call("toggle_scan", {"mode": "func3"}),
            "func3_reselect": lambda: self._hotkey_call("reselect_scan", {"mode": "func3"}),
            "stop_speak": lambda: self._hotkey_call("stop_speak"),
        }
        missing = set(HOTKEY_KEYS) - set(mapping)
        if missing:
            print(f"[快捷键] 内部错误：以下热键没有绑定动作 {sorted(missing)}")
        bindings = {}
        for name, fn in mapping.items():
            value = str(self.config.get("hotkeys", name, default="")).strip()
            if not value or value.startswith("mouse:"):
                continue
            bindings[name] = (value, fn)
        self.hotkey_engine.bind(bindings)

    def _hotkey_call(self, action, payload=None):
        """热键回调（后台线程）→ 排队到主线程再执行动作。

        ``HotkeyEngine`` 的 dispatch 线程直接调用 callback；动作层会碰
        QML 对象、配置与控制器，必须在主线程跑（Web 版靠 QWebChannel 排队，
        这里没有那层，所以显式用 ``Qt.QueuedConnection``）。
        """
        self._callSig.emit(str(action), dict(payload or {}))

    @Slot(str, object)
    def _run_hotkey_action(self, action, payload):
        if self._closing or self._api is None:
            return
        result = self._api.call(action, payload or {})
        if isinstance(result, dict) and not result.get("ok", True):
            text = str(result.get("error") or "操作失败")
            self._push_status(text, "warn")

    # ================= 翻译队列轮询 =================

    def _drain_translations(self):
        if self._closing:
            return
        try:
            results = self.translation_manager.drain_results()
        except Exception:
            return
        if not results:
            return
        for outcome in results:
            # 单条结果出错不能让整轮失败（2026-12-23「翻译卡住」事故）
            try:
                self._deliver_translation(outcome)
            except Exception as e:  # noqa: BLE001
                print(f"[翻译] 推送结果失败（{getattr(outcome, 'mode', '?')}）: {e}")

    def _deliver_translation(self, outcome):
        """把一条翻译结果推给 QML，并按模式决定是否朗读（qt_web/main.py:699-725）。"""
        mode = outcome.mode
        if mode == MANUAL_MODE:
            text = outcome.text or ""
            ok = bool(outcome.ok) and bool(text)
            self._api.push(
                {
                    "type": "translate-result",
                    "ok": ok,
                    "text": text,
                    "error": "" if ok
                    else (outcome.error or "翻译失败：没有返回结果（请检查翻译模型是否可用）"),
                }
            )
            return
        if not outcome.ok:
            return
        self._push_result(f"翻译: {outcome.text}", append=True)
        self._push_status("自动翻译完成", "ok")
        if not self.config.get("translation", f"{mode}_enabled", default=False):
            return
        # 实时字幕（功能3）允许滞后太多就跳过；漫画/游戏顺序阅读，一句不丢。
        self.app.tts_service.speak(outcome.text, realtime=mode in STALE_DROP_MODES)

    # ================= Qt 槽 =================

    @Slot(str, str, bool)
    def _on_result_to_display(self, widget_attr, text, replace):
        # 语音输入有自己的结果框，单独推送，不要混进共用结果区
        if widget_attr == "voice_result_text":
            self._api.push({"type": "asr-result", "text": text})
            return
        self._push_result(text, append=not replace)

    @Slot(str)
    def _copy_to_clipboard(self, text):
        try:
            from PySide6.QtGui import QGuiApplication

            QGuiApplication.clipboard().setText(text)
        except Exception as e:  # noqa: BLE001
            print(f"[剪贴板] 复制失败: {e}")

    # ================= 关闭 =================

    @Slot()
    def shutdown(self):
        """幂等收尾：不 ``os._exit``，Qt 退出流程自己结束进程。

        只有显式退出（托盘「退出软件」/ 探针收尾）才走到这里：此时同步隐藏
        悬浮窗并卸载置顶守卫。关闭主窗本身只隐藏主窗（``Main.qml`` 的
        ``onClosing``），悬浮窗继续可用。收尾步骤对齐 ``qt_web/main.py::_on_quit``。
        """
        if self._closing:
            return
        self._closing = True
        try:
            if self._tray is not None:
                self._tray.hide()
        except Exception:
            pass
        try:
            if self._window is not None:
                self._window.setProperty("floatWanted", False)
        except Exception:
            pass
        try:
            if self._float_window is not None:
                self._float_window.setVisible(False)
        except Exception:
            pass
        try:
            self._float_topmost_watcher.stop()
        except Exception:
            pass
        try:
            self._translation_timer.stop()
        except Exception:
            pass
        try:
            self.cursor_input.timer.stop()
            self.cursor_input.cancel()
            self.cursor_input.cancel_pending()
        except Exception:
            pass
        try:
            self.voice.close()
        except Exception:
            pass
        try:
            self.config.save()
        except Exception:
            pass
        try:
            self.pause_hotkeys(True)
        except Exception:
            pass
        try:
            self.hotkey_engine.stop()
        except Exception:
            pass
        try:
            self.power_monitor.resumed.disconnect()
        except Exception:
            pass
        try:
            if self._power_filter is not None:
                app = QCoreApplication.instance()
                if app is not None:
                    app.removeNativeEventFilter(self._power_filter)
                self._power_filter = None
        except Exception:
            pass
        # Q4（KB-PERF-043）：两步互不依赖，并行等待，主线程最多等 2.5 s。
        run_shutdown_steps(
            (
                self.translation_manager.stop_worker,
                self.app.shutdown,
            )
        )
