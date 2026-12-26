"""QML 传输层 ``qt_qml/bridge.py::QmlBridge`` 守门测试（P2）。

测的都是 `AppActions` 的 host 协议与跨线程队列语义，不启动 QML 窗口：

1. 动作白名单 = ``AppActions.ACTION_NAMES``，未知动作明确报错；
2. ``call`` 的返回值归一化（``None`` → ``{'ok': True}``、非 dict 包成 dict、
   异常变 ``{'ok': False, 'error': ...}``）；
3. ``state`` 缓存：只有 ``STATE_EVENTS`` 里的推送 / 动作调用才失效并 emit；
4. 构造时不访问 host 的 ``app`` / ``config``（最小实例可构造）；
5. 非主线程调用 ``push`` 走 QueuedConnection 回到主线程，且事件原样递给 QML。

运行：py -3.14 -m unittest tests.test_qml_bridge -v
"""
import contextlib
import io
import os
import sys
import threading
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


def _ensure_app():
    from PySide6.QtCore import QCoreApplication

    app = QCoreApplication.instance()
    if app is not None:
        return app
    try:
        from PySide6.QtWidgets import QApplication

        return QApplication([])
    except Exception:
        return QCoreApplication([])


class _FakeActions:
    """替身动作层：用来精确控制返回值与 snapshot 调用次数。"""

    def __init__(self):
        self.snapshot_calls = 0
        self.calls = []

    def snapshot(self):
        self.snapshot_calls += 1
        return {"theme": "dark", "enabled": {}}

    def state(self, p):
        return {"ok": True, "state": self.snapshot()}

    def clear_result(self, p):
        self.calls.append(("clear_result", p))
        return None

    def copy_text(self, p):
        return 42

    def stop_speak(self, p):
        raise RuntimeError("炸了")


class _Host:
    """最小 host：只需要 ``win``（bridge 的 host 协议会转发给它）。"""

    def __init__(self):
        self.app = None
        self.config = None
        self.translation_manager = None
        self.window = None


class BridgeCallTest(unittest.TestCase):
    def setUp(self):
        self.app = _ensure_app()
        from qt_qml.bridge import QmlBridge

        self.QmlBridge = QmlBridge
        self.host = _Host()
        self.actions = _FakeActions()
        self.bridge = QmlBridge(self.host, actions=self.actions)

    def test_construction_does_not_touch_host_config(self):
        """构造只保存 host 引用：host 属性一碰就炸也必须能建出来。"""

        class _Exploding:
            """违反 host 协议的最小替身：属性一访问就 AssertionError。

            不继承 ``_Host``（否则 ``__init__`` 里给 ``app`` 赋值会撞上
            无 setter 的 property），也不定义 ``__init__``。
            """

            @property
            def app(self):
                raise AssertionError("构造时不得访问 host.app")

            @property
            def config(self):
                raise AssertionError("构造时不得访问 host.config")

            @property
            def translation_manager(self):
                raise AssertionError("构造时不得访问 host.translation_manager")

        bridge = self.QmlBridge(_Exploding(), actions=self.actions)
        self.assertIsNotNone(bridge)
        # 反面确认：替身属性确实是炸的，不然本用例等于没测。
        with self.assertRaises(AssertionError):
            _Exploding().app

    def test_action_names_is_single_source(self):
        from controllers.app_actions import AppActions

        self.assertEqual(self.QmlBridge.ACTION_NAMES, AppActions.ACTION_NAMES)
        self.assertEqual(len(self.QmlBridge.ACTION_NAMES), 54)

    def test_unknown_action_reports_error(self):
        result = self.bridge.call("no_such_action", {})
        self.assertEqual(result, {"ok": False, "error": "未知动作: no_such_action"})

    def test_none_result_becomes_ok(self):
        self.assertEqual(self.bridge.call("clear_result", {"a": 1}), {"ok": True})
        self.assertEqual(self.actions.calls, [("clear_result", {"a": 1})])

    def test_non_dict_result_is_wrapped(self):
        self.assertEqual(self.bridge.call("copy_text", {}), {"ok": True, "value": 42})

    def test_exception_becomes_error_dict(self):
        # bridge 会把异常 traceback 打到 stderr，测试里吞掉避免噪声
        with contextlib.redirect_stderr(io.StringIO()):
            result = self.bridge.call("stop_speak", {})
        self.assertFalse(result["ok"])
        self.assertIn("炸了", result["error"])

    def test_non_dict_payload_is_normalized(self):
        self.bridge.call("clear_result", None)
        self.assertEqual(self.actions.calls[-1], ("clear_result", {}))


class StateCacheTest(unittest.TestCase):
    def setUp(self):
        self.app = _ensure_app()
        from qt_qml.bridge import QmlBridge

        self.QmlBridge = QmlBridge
        self.actions = _FakeActions()
        self.bridge = QmlBridge(_Host(), actions=self.actions)

    def test_state_is_cached_until_invalidated(self):
        first = self.bridge.state
        second = self.bridge.state
        self.assertIs(first, second)
        self.assertEqual(self.actions.snapshot_calls, 1)

    def test_call_invalidates_and_emits_state_changed(self):
        self.bridge.state
        seen = []
        self.bridge.stateChanged.connect(lambda: seen.append(1))
        self.bridge.call("clear_result", {})
        self.assertEqual(len(seen), 1)
        self.bridge.state
        self.assertEqual(self.actions.snapshot_calls, 2)

    def test_only_state_events_invalidate_on_push(self):
        self.bridge.state
        seen = []
        self.bridge.stateChanged.connect(lambda: seen.append(1))
        self.bridge.push({"type": "status", "text": "x", "kind": ""})
        self.bridge.push({"type": "result", "text": "x", "status": "", "append": False})
        self.assertEqual(seen, [])
        self.bridge.push({"type": "theme", "theme": "light", "frost": True})
        self.assertEqual(len(seen), 1)

    def test_event_payload_is_forwarded_as_is(self):
        got = []
        self.bridge.event.connect(lambda msg: got.append(msg))
        msg = {"type": "result", "text": "你好", "status": "", "append": True}
        self.bridge.push(dict(msg))
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0].get("type"), "result")
        self.assertEqual(got[0].get("text"), "你好")
        self.assertNotIn("json", got[0])

    def test_push_from_worker_thread_is_queued_to_main(self):
        got = []
        main_thread = threading.current_thread()
        seen_threads = []

        def on_event(msg):
            seen_threads.append(threading.current_thread())
            got.append(msg)

        self.bridge.event.connect(on_event)
        worker = threading.Thread(target=lambda: self.bridge.push({"type": "status", "text": "hi"}))
        worker.start()
        worker.join()
        # worker 线程的请求必须排队，不能在 worker 里同步进 QML
        self.assertEqual(got, [])
        self.app.processEvents()
        self.assertEqual(len(got), 1)
        self.assertIs(seen_threads[0], main_thread)


class HostProtocolTest(unittest.TestCase):
    """host 协议转发：win/app/config 都回到 shell，剪贴板写入有回读校验。"""

    def setUp(self):
        self.app = _ensure_app()
        from qt_qml.bridge import QmlBridge

        self.QmlBridge = QmlBridge
        self.bridge = QmlBridge(_Host(), actions=_FakeActions())

    def test_host_attributes_forward_to_shell(self):
        host = _Host()
        host.app = object()
        host.config = object()
        host.translation_manager = object()
        bridge = self.QmlBridge(host, actions=_FakeActions())
        self.assertIs(bridge.app, host.app)
        self.assertIs(bridge.config, host.config)
        self.assertIs(bridge.translation_manager, host.translation_manager)
        self.assertIs(bridge.win, host)

    def test_write_clipboard_readback_mismatch_reports_failure(self):
        from unittest import mock

        class FakeClipboard:
            def setText(self, text):
                pass

            def text(self):
                return "其他程序写入"

        with mock.patch("PySide6.QtGui.QGuiApplication.clipboard", return_value=FakeClipboard()):
            ok, error = self.bridge.write_clipboard("要写的文字")
        self.assertFalse(ok)
        self.assertIn("剪贴板写入失败", error)

    def test_write_clipboard_normalizes_crlf_readback(self):
        from unittest import mock

        class FakeClipboard:
            def __init__(self):
                self.stored = ""

            def setText(self, text):
                self.stored = text.replace("\n", "\r\n")

            def text(self):
                return self.stored

        with mock.patch("PySide6.QtGui.QGuiApplication.clipboard", return_value=FakeClipboard()):
            ok, error = self.bridge.write_clipboard("第一行\n第二行")
        self.assertTrue(ok)
        self.assertEqual(error, "")


if __name__ == "__main__":
    unittest.main()
