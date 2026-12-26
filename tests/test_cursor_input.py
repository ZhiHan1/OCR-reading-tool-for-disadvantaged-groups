"""自动输入（语音结果整段交给外部光标）的目标窗口守门测试。

**修的两个问题**

1. **从本程序内启动录音时目标窗回退到上一次的外部窗口**
   ``begin()`` 过去是 ``observe()`` 之后直接 ``target = last_external``。
   但 ``observe()`` 只在前台是**外部进程**时更新 ``last_external``：按住悬浮
   麦克风说话时本进程就是前台，于是 target 停在旧应用/旧输入框，识别文字
   被 Ctrl+V 送进了上一次的目标窗口。

   修法：只认「当前前台 = 外部进程」；前台是本进程时 ``target = None``，
   并提示用户先点目标输入光标（不再回退旧窗口）。

2. **目标输入框未知（hwndFocus 为 None）时仍然写入**
   ``_tick()`` 过去是 ``if self.target[2] and current[2] != self.target[2]``，
   ``target[2]`` 为 ``None`` 时整段校验被跳过 → 可能写进同窗口的另一个输入框。
   修法：``not self.target[2]`` 时直接丢弃本段并报告。

另守 ``cancel_pending()``：用户手动复制/清空结果时，丢弃尚未发送的自动
输入并停掉剪贴板恢复计时（P2 的 ``do_copy_text`` 依赖这个无参接口）。

运行：py -3.14 -m unittest tests.test_cursor_input -v
"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

os.environ.setdefault("QT_QPA_PLATFORM", "windows")


def _ensure_app():
    """拿到一个 Qt 应用实例；已有就复用（别把 QApplication 挤成 QCoreApplication）。"""
    from PySide6.QtCore import QCoreApplication

    app = QCoreApplication.instance()
    if app is not None:
        return app
    try:
        from PySide6.QtWidgets import QApplication

        return QApplication([])
    except Exception:  # 无显示环境下退一步，QTimer 仍可用
        return QCoreApplication([])


class _TimerStub:
    """替身 QTimer：只关心 stop() 有没有被调到。"""

    def __init__(self):
        self.stops = 0

    def stop(self):
        self.stops += 1


class FakeBackend:
    """可注入的输入后端：记录调用，current() 返回值可控。

    ``target``/``current()`` 的元组约定与真实后端一致：``(hwnd, pid, hwndFocus)``。
    """

    def __init__(self, current=None, alive_hwnds=(5,)):
        self.current_value = current
        self.alive_hwnds = set(alive_hwnds)
        self.writes = []
        self.activations = []
        self.keys = False
        self.keep_clipboard = False
        self._restore_timer = _TimerStub()
        self._clipboard_original = '原始剪贴板'
        self._clipboard_sequence = 1234

    def current(self):
        return self.current_value

    def alive(self, target):
        return bool(target) and target[0] in self.alive_hwnds

    def activate(self, target):
        self.activations.append(target)
        return True

    def keys_down(self):
        return self.keys

    def write(self, text):
        self.writes.append(text)


class CursorInputTargetTest(unittest.TestCase):
    """目标窗口必须来自「当前外部前台」，且焦点未知时不许写入。"""

    @classmethod
    def setUpClass(cls):
        cls.app = _ensure_app()

    def setUp(self):
        # 保住 CursorInput 的引用：它没有 parent，测试方法返回后会被 GC，
        # 子 QTimer 也随之销毁，cleanup 里再 stop() 就会撞「already deleted」。
        self._instances = []

    def _make(self, backend):
        from qt_web.cursor_input import CursorInput

        ci = CursorInput(backend=backend)
        self._instances.append(ci)
        # __init__ 会起一个 80ms 常驻定时器，测试里只手动 _tick，先停掉。
        ci.timer.stop()
        self.addCleanup(ci.timer.stop)
        return ci

    def _statuses(self, ci):
        seen = []
        ci.status.connect(seen.append)
        return seen

    # ---- 用例 ----

    def test_begin_ignores_stale_external_when_own_process_foreground(self):
        """本进程是前台时不能回退到上一次的外部窗口（会写进旧应用）。"""
        backend = FakeBackend(current=(1, os.getpid(), 2))
        ci = self._make(backend)
        ci.last_external = (99, 1234, 567)  # 上一次的外部窗口
        seen = self._statuses(ci)

        ci.begin('s', True)

        self.assertIsNone(ci.target, '前台是本进程时必须把 target 置空，不能沿用 last_external')
        self.assertTrue(seen, '没选定目标时必须给用户一个提示')
        self.assertFalse(seen[-1]['ok'], '提示必须是 ok=False')

    def test_begin_uses_current_external_window(self):
        """前台是外部窗口时，target 就是当前窗口（含 hwndFocus）。"""
        backend = FakeBackend(current=(5, 4321, 6))
        ci = self._make(backend)
        seen = self._statuses(ci)

        ci.begin('s', True)

        self.assertEqual(ci.target, (5, 4321, 6))
        self.assertEqual(seen, [], '选定了活着的目标窗口，不该报警')

    def test_tick_refuses_write_when_target_focus_unknown(self):
        """目标输入控件未知（hwndFocus=None）时必须丢弃本段，不许写。"""
        backend = FakeBackend(current=(5, 4321, None))
        ci = self._make(backend)
        seen = self._statuses(ci)
        ci.begin('s', True)
        self.assertEqual(ci.target, (5, 4321, None))

        ci.submit('不要写出去', 's')
        ci.next_send = 0
        ci._tick()

        self.assertEqual(backend.writes, [], 'hwndFocus 未知时不许写，可能串到同窗口别的输入框')
        self.assertTrue(seen)
        self.assertFalse(seen[-1]['ok'])

    def test_tick_writes_when_target_and_focus_match(self):
        """目标窗口与焦点都一致时才真正发送。"""
        backend = FakeBackend(current=(5, 4321, 6))
        ci = self._make(backend)
        seen = self._statuses(ci)
        ci.begin('s', True)

        ci.submit('你好', 's')

        self.assertEqual(backend.writes, ['你好'])
        self.assertTrue(seen and seen[-1]['ok'])

    def test_tick_drops_when_target_never_selected(self):
        """从本程序内开始录音（target=None）时，待发送文字只能丢弃并提示。"""
        backend = FakeBackend(current=(1, os.getpid(), 2))
        ci = self._make(backend)
        seen = self._statuses(ci)
        ci.begin('s', True)

        ci.submit('不该写出去', 's')
        ci.next_send = 0
        ci._tick()

        self.assertEqual(backend.writes, [], 'target 为空时不许猜测目标窗口')
        self.assertEqual(len(ci.queue), 0, '无法投递的条目必须出队，不能卡住后续输入')
        self.assertFalse(seen[-1]['ok'])

    def test_cancel_pending_clears_queue_and_stops_restore_timer(self):
        """cancel_pending：清队列 + 停恢复计时 + 清剪贴板快照。"""
        backend = FakeBackend(current=(5, 4321, 6))
        ci = self._make(backend)
        ci.begin('s', True)
        ci.queue.append(dict(text='待发送', deadline=0.0, restore=False))

        ci.cancel_pending()

        self.assertEqual(len(ci.queue), 0, '尚未发送的自动输入必须丢弃')
        self.assertEqual(backend._restore_timer.stops, 1, '剪贴板恢复计时必须停掉')
        self.assertIsNone(backend._clipboard_original)
        self.assertIsNone(backend._clipboard_sequence)

    def test_cancel_pending_tolerates_backend_without_clipboard_state(self):
        """P2 可能传入不含剪贴板字段的替身后端，接口不能因此抛异常。"""
        backend = FakeBackend(current=(5, 4321, 6))
        for name in ('_restore_timer', '_clipboard_original', '_clipboard_sequence'):
            delattr(backend, name)
        ci = self._make(backend)
        ci.queue.append(dict(text='待发送', deadline=0.0, restore=False))

        ci.cancel_pending()

        self.assertEqual(len(ci.queue), 0)


if __name__ == '__main__':
    unittest.main(verbosity=2)
