"""QML 侧传输层：把 ``AppActions`` 暴露成 QML 能直接用的一个对象。

与 ``qt_web/api.py`` 的分工相同（动作只有一份），但**没有 Web 专属协议**：

- ``state`` 是只读属性（``QVariantMap``），QML 直接读 ``api.state.enabled.func1``；
- ``call(action, payload)`` 同步返回 ``dict``，不做 JSON 编解码；
- ``event(msg)`` 把后端推送的 dict **原样**交给 QML，不包装 ``"type"`` 字符串协议。

host 协议（``controllers/app_actions.py:32-55``）由本类实现：
``app`` / ``config`` / ``translation_manager`` / ``win`` 转发到窗口壳
``QmlWindowShell``，``push`` / ``later`` / 文件对话框 / 剪贴板等在这里落地。
动作层的 host 就是本对象（``AppActions(self, ...)``），所以
``self.host.win`` 拿到的是窗口壳、``self.host.push`` 直接进 QML。

状态缓存（``_state_cache``）
----------------------------
``snapshot()`` 里有两次高开销枚举：SAPI 语音列表与本地模型扫描。
QML 的 ``state`` 绑定会在每次 ``stateChanged`` 时重读，所以这里缓存一份：

- 推送里只有 ``STATE_EVENTS`` 这些类型会改变状态，其余（``status`` /
  ``result`` / ``tts-progress`` …）只转发事件，不触发重读；
- ``call`` 完成后一律失效（动作可能改了配置或控制器状态）；
- ``stateChanged.emit()`` 之前先失效，保证 QML 读到的是新值。
"""
from __future__ import annotations

import traceback

from PySide6.QtCore import (
    Property,
    QCoreApplication,
    QObject,
    QThread,
    Qt,
    QTimer,
    Signal,
    Slot,
)

from controllers.app_actions import AppActions

#: 会改变 ``snapshot()`` 字段的推送类型；其余推送只转发，不触发状态重读。
#: 清单来自 ``AppActions`` 里全部 ``host.push`` 调用点 + 窗口壳的接线。
STATE_EVENTS = frozenset(
    {
        "theme",
        "asr-devices",
        "asr-state",
        "enabled-changed",
        "config-replaced",
        "config-current",
        "model-folders-changed",
        "scan-state",
        "region-changed",
        "ocr-devices",
    }
)


class QmlBridge(QObject):
    """QML 的 ``api`` 对象：一个状态属性 + 一个同步调用入口 + 一个事件流。"""

    #: 状态快照变化（``state`` 属性的 notify 信号）
    stateChanged = Signal()
    #: 后端推送（dict 原样给 QML，不做 JSON 字符串）
    event = Signal("QVariantMap")

    #: 动作白名单 = 动作层唯一清单（``tests/test_actions_parity.py`` 守门）
    ACTION_NAMES = AppActions.ACTION_NAMES

    # 跨线程推送：显式 QueuedConnection，避免后台线程直接碰 QML 对象
    _pushSig = Signal(object)
    # 跨线程延后调用（``host.later``）：排队到主线程再交给 QTimer
    _laterSig = Signal(int, object)

    def __init__(self, host, actions=None, one_shot_guard=None):
        """``host`` 是窗口壳（``QmlWindowShell``），提供 ``app/config/...``。

        构造时**不访问** ``host.app`` / ``host.config``：动作层的最小实例
        与测试替身也要能直接构造本对象。
        """
        super().__init__()
        self._host = host
        self._actions = actions or AppActions(self, one_shot_guard=one_shot_guard)
        self._state_cache = None
        self._input_devices = []
        self._pushSig.connect(self._handle_push, Qt.QueuedConnection)
        self._laterSig.connect(self._handle_later, Qt.QueuedConnection)

    # ================= 状态 =================

    @Property("QVariantMap", notify=stateChanged)
    def state(self):
        """当前状态快照（缓存；失效后重新构造）。"""
        if self._state_cache is None:
            try:
                self._state_cache = self._actions.snapshot()
            except Exception:  # noqa: BLE001 - 状态构造失败不能让整个界面黑屏
                traceback.print_exc()
                return {}
        return self._state_cache

    def _invalidate(self):
        """让下一次 ``state`` 读取重新构造快照，并通知 QML。"""
        self._state_cache = None
        self.stateChanged.emit()

    # ================= 动作 =================

    @Slot(str, "QVariantMap", result="QVariantMap")
    def call(self, action, payload=None):
        """同步执行一个动作，返回 ``dict``。

        - 未知动作返回 ``{'ok': False, 'error': '未知动作: xxx'}``（不静默成功）；
        - 动作返回 ``None`` 时补成 ``{'ok': True}``；
        - 非 dict 返回值包成 ``{'ok': True, 'value': ...}``，QML 侧永远拿到字典。
        """
        name = str(action or "")
        if name not in self.ACTION_NAMES:
            return {"ok": False, "error": f"未知动作: {name}"}
        data = payload if isinstance(payload, dict) else {}
        try:
            result = getattr(self._actions, name)(data)
        except Exception as exc:  # noqa: BLE001 - 动作异常转成 QML 可读的错误
            traceback.print_exc()
            return {"ok": False, "error": str(exc)}
        if result is None:
            result = {"ok": True}
        elif not isinstance(result, dict):
            result = {"ok": True, "value": result}
        self._invalidate()
        return result

    def translation_usable(self, mode=""):
        """翻译链路是否可用（``QtResultRouter`` 的兜底钩子）。"""
        return self._actions.translation_usable(mode)

    # ================= 推送 =================

    def push(self, msg):
        """后端推送入口（动作层与窗口壳都会调用）。"""
        data = msg if isinstance(msg, dict) else {"type": "message", "value": msg}
        if self._in_main_thread():
            self._handle_push(data)
        else:
            self._pushSig.emit(dict(data))

    @Slot(object)
    def _handle_push(self, msg):
        data = msg if isinstance(msg, dict) else {"type": "message", "value": msg}
        if data.get("type") in STATE_EVENTS:
            self._invalidate()
        self.event.emit(data)

    def later(self, ms, fn):
        """延后调用（动作层的 ``host.later``）。"""
        self._laterSig.emit(int(ms), fn)

    @Slot(int, object)
    def _handle_later(self, ms, fn):
        QTimer.singleShot(int(ms), fn)

    @staticmethod
    def _in_main_thread():
        app = QCoreApplication.instance()
        if app is None:
            return True
        return QThread.currentThread() is app.thread()

    # ================= host 协议：转发到窗口壳 =================

    @property
    def app(self):
        return self._host.app

    @property
    def config(self):
        return self._host.config

    @property
    def translation_manager(self):
        return self._host.translation_manager

    @property
    def win(self):
        """动作层要的 ``host.win``：窗口壳本身。"""
        return self._host

    @property
    def window(self):
        """真实窗口（``QQuickWindow``），还没挂上时为 ``None``。"""
        return self._host.window

    def focus_main(self):
        """把焦点还给主窗口（原生对话框关闭后调用）。"""
        win = self._host.window
        if win is None:
            return
        try:
            win.requestActivate()
        except Exception as exc:  # noqa: BLE001
            print(f"[QML] 恢复窗口焦点失败: {exc}")

    def pick_folder(self, title, directory):
        from PySide6.QtWidgets import QFileDialog

        return QFileDialog.getExistingDirectory(None, title, directory)

    def pick_file(self, title, filt):
        from PySide6.QtWidgets import QFileDialog

        path, _ = QFileDialog.getOpenFileName(None, title, "", filt)
        return path

    def save_text_file(self, text, default_name, title):
        from PySide6.QtWidgets import QFileDialog

        path, _ = QFileDialog.getSaveFileName(
            None, title, default_name, "文本文件 (*.txt);;所有文件 (*)"
        )
        if not path:
            return ""
        with open(path, "wb") as fh:
            fh.write(str(text).encode("utf-8"))
        return path

    def pick_save_path(self, title, default_path, filt):
        from PySide6.QtWidgets import QFileDialog

        path, _ = QFileDialog.getSaveFileName(None, title, default_path, filt)
        return path or ""

    def write_clipboard(self, text):
        """写剪贴板并回读校验（逐字复用 ``qt_web/api.py:462-478``）。"""
        try:
            from PySide6.QtGui import QGuiApplication

            clipboard = QGuiApplication.clipboard()
            clipboard.setText(text)

            # 回读校验：剪贴板被其他程序占用/锁住时 setText 不一定抛异常，
            # 内容却没写进去。比较前统一换行（Windows 剪贴板会把 \n 变 \r\n）。
            def _norm(s):
                return str(s or "").replace("\r\n", "\n")

            if _norm(text) != _norm(clipboard.text()):
                return False, "剪贴板写入失败（可能被其他程序占用）"
            return True, ""
        except Exception as e:  # noqa: BLE001
            print(f"[剪贴板] 复制失败: {e}")
            return False, str(e)

    def refresh_input_devices(self):
        """同步枚举麦克风（与 ``qt_web/api.py:146-155`` 等价）。"""
        try:
            from core.audio_capture import input_devices

            self._input_devices = input_devices()
        except Exception as exc:  # noqa: BLE001
            print(f"[麦克风] 设备列表加载失败: {exc}")
            self._input_devices = []
        return self._input_devices

    @property
    def input_devices(self):
        return self._input_devices
