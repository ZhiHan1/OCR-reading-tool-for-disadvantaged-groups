"""选区入口回归测试（多屏 / 混合 DPI）。

背景：qt_ui/selector.py 曾因缺少 ``QApplication`` 导入，``select()`` 一进到
激活窗口那行就抛 NameError，被 QtSelectorAdapter 吞掉后返回 None——界面上
表现为「框选完没有任何反应」。之前的测试都手工构造遮罩窗口，绕过了
``select()`` 这个真实入口，所以没发现。本测试专门守入口。

运行：py -3.14 -m unittest tests.test_selector -v
"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

os.environ.setdefault("QT_QPA_PLATFORM", "windows")

from PySide6.QtCore import QEvent, QPointF, QTimer, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication


class SelectorEntryTest(unittest.TestCase):
    """必须真的调用 ``select()``，而不是直接驱动内部的 on_press/on_release。"""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)
        import qt_ui.selector as selmod

        cls.selmod = selmod
        cls._orig_cursor = selmod._physical_cursor_pos

    @classmethod
    def tearDownClass(cls):
        cls.selmod._physical_cursor_pos = cls._orig_cursor

    def _run_select(self, phys_a, phys_b):
        """跑一次真实 select()，期间用定时器模拟拖动。"""
        selmod = self.selmod
        sel = selmod.QtRegionSelector()
        state = {"pos": phys_a}
        selmod._physical_cursor_pos = lambda: state["pos"]
        got = {}

        def drag():
            shades = [w for w in QApplication.topLevelWidgets()
                      if type(w).__name__ == "_ScreenShade" and w.isVisible()]
            # 框选时必须真的把遮罩显示出来，否则用户看不到选区
            self.assertTrue(shades, "select() 没有显示任何遮罩窗口")
            state["pos"] = phys_a
            sel.on_press(QMouseEvent(QEvent.MouseButtonPress, QPointF(1, 1), QPointF(1, 1),
                                     Qt.LeftButton, Qt.LeftButton, Qt.NoModifier))
            state["pos"] = phys_b
            sel.on_move(QMouseEvent(QEvent.MouseMove, QPointF(1, 1), QPointF(1, 1),
                                    Qt.NoButton, Qt.LeftButton, Qt.NoModifier))
            sel.on_release(QMouseEvent(QEvent.MouseButtonRelease, QPointF(1, 1), QPointF(1, 1),
                                       Qt.LeftButton, Qt.NoButton, Qt.NoModifier))

        QTimer.singleShot(120, drag)
        # 兜底：万一卡住，3 秒后强退局部循环
        QTimer.singleShot(3000, lambda: sel.cancel())
        got["value"] = sel.select()   # ← 真实入口，任何异常都会让测试失败
        return got["value"]

    # ---- 用例 ----

    def test_select_entry_returns_bbox(self):
        """select() 本身必须能跑通并返回 bbox（修复 NameError 的守门用例）。"""
        result = self._run_select((100, 100), (400, 350))
        self.assertEqual(result, (100, 100, 400, 350))

    def test_select_normalizes_reverse_drag(self):
        """从右下往左上拖，也要返回左上-右下顺序的 bbox。"""
        result = self._run_select((400, 350), (100, 100))
        self.assertEqual(result, (100, 100, 400, 350))

    def test_select_on_secondary_screen(self):
        """在副屏（负坐标、不同 DPR）上框选，坐标必须原样返回。"""
        from PySide6.QtGui import QGuiApplication

        primary = QGuiApplication.primaryScreen()
        others = [s for s in QGuiApplication.screens() if s is not primary]
        if not others:
            self.skipTest("只有一块屏，跳过副屏用例")
        # 取该屏物理区域中间的一小块
        screen = others[0]
        dpr = screen.devicePixelRatio() or 1.0
        origin_x = int(screen.geometry().x())
        origin_y = int(screen.geometry().y())
        w = int(screen.geometry().width() * dpr)
        h = int(screen.geometry().height() * dpr)
        a = (origin_x + w // 4, origin_y + h // 4)
        b = (origin_x + w // 2, origin_y + h // 2)
        result = self._run_select(a, b)
        self.assertEqual(result, (a[0], a[1], b[0], b[1]))

    def test_select_cancel_returns_none(self):
        """右键/过小拖动 = 取消，返回 None（而不是抛出）。"""
        sel = self.selmod.QtRegionSelector()
        self.selmod._physical_cursor_pos = lambda: (100, 100)
        QTimer.singleShot(120, sel.cancel)
        QTimer.singleShot(3000, lambda: sel.cancel())
        self.assertIsNone(sel.select())

    def test_tiny_drag_is_cancelled(self):
        """3px 的误触应视为取消。"""
        result = self._run_select((100, 100), (103, 103))
        self.assertIsNone(result)

    def test_shades_cleaned_up(self):
        """框选结束后不能残留遮罩窗口。"""
        self._run_select((100, 100), (400, 350))
        # 让 deleteLater 有机会执行
        for _ in range(5):
            self.app.processEvents()
        left = [w for w in QApplication.topLevelWidgets()
                if type(w).__name__ == "_ScreenShade" and w.isVisible()]
        self.assertEqual(left, [], "框选结束后仍有可见遮罩窗口")


class RedirectionSurfaceTest(unittest.TestCase):
    """守住「遮罩必须是带 DWM 重定向表面的普通窗口」。

    背景（2026-12-24 实测）：``qt_qml/main.py:26`` 为 DWM Mica 设了
    ``QT_QPA_DISABLE_REDIRECTION_SURFACE=1``，Qt 会给进程内**每个**顶层窗口套上
    ``WS_EX_NOREDIRECTIONBITMAP``。带该样式位的窗口没有重定向表面，QWidget 的
    QPainter 光栅内容无处呈现——现象是「框选能收鼠标、坐标也对、paintEvent 照跑，
    但屏幕上完全没有暗化」。且该样式位只能在建窗时决定，建完再用
    ``SetWindowLongPtr`` 清除会被 Windows 拒绝（ERROR_INVALID_PARAMETER 87）。

    所以 ``_ScreenShade`` 必须在建原生窗口的瞬间摘掉该变量，建完立刻还原。
    """

    ENV = "QT_QPA_DISABLE_REDIRECTION_SURFACE"
    NOREDIR = 0x00200000

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        import qt_ui.selector as selmod

        cls.selmod = selmod

    def setUp(self):
        self._prev = os.environ.get(self.ENV)
        os.environ[self.ENV] = "1"   # 模拟 Mica 版应用（qt_qml/main.py:26）

    def tearDown(self):
        if self._prev is None:
            os.environ.pop(self.ENV, None)
        else:
            os.environ[self.ENV] = self._prev

    def _make_shade(self):
        return self.selmod._ScreenShade(self.app.primaryScreen(),
                                        self.selmod.QtRegionSelector())

    def test_env_removed_while_creating_native_window(self):
        """建窗那一刻环境变量必须是「缺席」，建完必须原样还原。"""
        shade_cls = self.selmod._ScreenShade
        orig_winid = shade_cls.winId
        seen = {}

        def spy(inner_self):
            seen["env"] = os.environ.get(self.ENV, "<absent>")
            return orig_winid(inner_self)

        shade_cls.winId = spy
        try:
            w = self._make_shade()
        finally:
            shade_cls.winId = orig_winid
            w.deleteLater()
        after = os.environ.get(self.ENV)
        self.assertEqual(seen.get("env"), "<absent>",
                         "创建遮罩原生窗口时未摘掉 %s（遮罩会画不上屏）" % self.ENV)
        self.assertEqual(after, "1",
                         "创建遮罩后未还原 %s（之后创建的窗口会丢 Mica）" % self.ENV)

    def test_shade_hwnd_has_no_noredirection_style(self):
        """真窗口层面：遮罩 HWND 的扩展样式不能带 WS_EX_NOREDIRECTIONBITMAP。"""
        import ctypes

        w = self._make_shade()
        try:
            hwnd = int(w.winId())
        finally:
            w.deleteLater()
        ex = ctypes.windll.user32.GetWindowLongW(hwnd, -20) & 0xFFFFFFFF
        self.assertEqual(ex & self.NOREDIR, 0,
                         "遮罩窗口带了 WS_EX_NOREDIRECTIONBITMAP（ex=0x%08X）" % ex)


if __name__ == "__main__":
    unittest.main(verbosity=2)
