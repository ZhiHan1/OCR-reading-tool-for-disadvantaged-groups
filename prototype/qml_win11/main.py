"""Win11 Fluent QML 原型入口（验证用，不是产品代码）。

用法：py -3.14 prototype/qml_win11/main.py

与 prototype/qml_min 的差别只在「皮肤」：样式用 Qt 自带 FluentWinUI3，
窗口底层用 DWM Mica（dwmapi），配色/字体按 Windows 11 规范；
布局尺寸仍取 qt_web/web/css 里的值。
"""
from __future__ import annotations

import ctypes
import os
import sys
from ctypes import wintypes

# 关键一步：让 Qt 创建的 HWND 不带重定向位图（WS_EX_NOREDIRECTIONBITMAP）。
# 没有它，DWM 的 Mica 被白色重定向表面盖住，QQuickWindow 的透明区域看不见 Mica。
# 这个环境变量由设置 Qt 的 Windows 平台插件读取，必须在 QGuiApplication 之前设好。
os.environ.setdefault("QT_QPA_DISABLE_REDIRECTION_SURFACE", "1")

from PySide6.QtCore import QObject, QUrl, Qt, Slot          # noqa: E402
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPalette  # noqa: E402
from PySide6.QtQml import QQmlApplicationEngine             # noqa: E402
from PySide6.QtQuick import QQuickWindow                    # noqa: E402,F401
# ↑ 先于 QML 加载导入，否则 QML 的 Window 会被 PySide 包成基类 QWindow（没有 grabWindow）
from PySide6.QtQuickControls2 import QQuickStyle            # noqa: E402

BASE = os.path.dirname(os.path.abspath(__file__))
QML_MAIN = os.path.join(BASE, "qml", "Main.qml")

# Windows 11 规范：Segoe UI Variable 打头，中文回落到微软雅黑 UI
FONT_FAMILIES = ["Segoe UI Variable Text", "Segoe UI Variable", "Segoe UI",
                 "Microsoft YaHei UI", "Microsoft YaHei"]
DEFAULT_ACCENT = "#0078D4"

DWMWA_USE_IMMERSIVE_DARK_MODE = 20
DWMWA_SYSTEMBACKDROP_TYPE = 38
DWMWA_EXTENDED_FRAME_BOUNDS = 9
DWMSBT_NONE = 1
DWMSBT_MAINWINDOW = 2          # DWMSBT_MAINWINDOW = Mica

_dwm = ctypes.windll.dwmapi
_dwm.DwmSetWindowAttribute.argtypes = [wintypes.HWND, ctypes.c_uint, ctypes.c_void_p, ctypes.c_uint]
_dwm.DwmSetWindowAttribute.restype = ctypes.c_long
_dwm.DwmGetWindowAttribute.argtypes = [wintypes.HWND, ctypes.c_uint, ctypes.c_void_p, ctypes.c_uint]
_dwm.DwmGetWindowAttribute.restype = ctypes.c_long


# ------------------------------------------------------------
# 系统读取：深浅色 / 强调色
# ------------------------------------------------------------
def read_system_dark():
    """AppsUseLightTheme == 0 → 深色（跟随系统；读不到按深色）。"""
    import winreg
    try:
        k = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                           r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize")
        light, _ = winreg.QueryValueEx(k, "AppsUseLightTheme")
        return int(light) == 0
    except OSError:
        return True


def read_accent():
    """ColorizationColor 是 0xAARRGGBB；低 24 位即系统强调色（本机 0xC40078D4 → #0078D4）。"""
    import winreg
    try:
        k = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\DWM")
        val, _ = winreg.QueryValueEx(k, "ColorizationColor")
        return "#%06X" % (int(val) & 0xFFFFFF)
    except OSError:
        return DEFAULT_ACCENT


# ------------------------------------------------------------
# 调色板：给 FluentWinUI3 的 Button/Switch/ItemDelegate 用的 Qt 调色板
# （对应 WinUI 3 的 ControlFill / ControlStroke / TextFill 语义，深浅各一套）
# ------------------------------------------------------------
def _palette(dark, accent):
    p = QPalette()
    a = QColor(accent)
    if dark:
        p.setColor(QPalette.Window, QColor("#202020"))
        p.setColor(QPalette.WindowText, QColor("#FFFFFF"))
        p.setColor(QPalette.Base, QColor("#1C1C1C"))
        p.setColor(QPalette.AlternateBase, QColor("#2B2B2B"))
        p.setColor(QPalette.Text, QColor("#FFFFFF"))
        p.setColor(QPalette.ButtonText, QColor("#FFFFFF"))
        p.setColor(QPalette.Button, QColor("#353535"))
        p.setColor(QPalette.BrightText, QColor("#FFFFFF"))
        p.setColor(QPalette.Midlight, QColor(255, 255, 255, 0x18))   # 控件上沿描边
        p.setColor(QPalette.Dark, QColor(255, 255, 255, 0x24))        # 控件下沿描边
        p.setColor(QPalette.Mid, QColor("#3A3A3A"))
        p.setColor(QPalette.PlaceholderText, QColor(255, 255, 255, 0x88))
        p.setColor(QPalette.Link, QColor("#6CCBFF"))
        p.setColor(QPalette.ToolTipBase, QColor("#2B2B2B"))
        p.setColor(QPalette.ToolTipText, QColor("#FFFFFF"))
    else:
        p.setColor(QPalette.Window, QColor("#F3F3F3"))
        p.setColor(QPalette.WindowText, QColor("#1B1B1B"))
        p.setColor(QPalette.Base, QColor("#FFFFFF"))
        p.setColor(QPalette.AlternateBase, QColor("#FAFAFA"))
        p.setColor(QPalette.Text, QColor("#1B1B1B"))
        p.setColor(QPalette.ButtonText, QColor("#1B1B1B"))
        p.setColor(QPalette.Button, QColor("#FBFBFB"))
        p.setColor(QPalette.BrightText, QColor("#FFFFFF"))
        p.setColor(QPalette.Midlight, QColor(0, 0, 0, 0x1A))
        p.setColor(QPalette.Dark, QColor(0, 0, 0, 0x26))
        p.setColor(QPalette.Mid, QColor("#CBCBCB"))
        p.setColor(QPalette.PlaceholderText, QColor(0, 0, 0, 0x72))
        p.setColor(QPalette.Link, QColor("#005FB8"))
        p.setColor(QPalette.ToolTipBase, QColor("#FFFFFF"))
        p.setColor(QPalette.ToolTipText, QColor("#1B1B1B"))
    p.setColor(QPalette.Highlight, a)
    p.setColor(QPalette.HighlightedText, QColor("#FFFFFF"))
    p.setColor(QPalette.Accent, a)
    p.setColor(QPalette.Light, a)
    return p


# ------------------------------------------------------------
# DWM：Mica 背景 + 深色标题栏
# ------------------------------------------------------------
def _set_backdrop(hwnd, on):
    val = ctypes.c_int(DWMSBT_MAINWINDOW if on else DWMSBT_NONE)
    return _dwm.DwmSetWindowAttribute(wintypes.HWND(hwnd), DWMWA_SYSTEMBACKDROP_TYPE,
                                      ctypes.byref(val), ctypes.sizeof(val))


def _set_dark_mode(hwnd, dark):
    val = ctypes.c_int(1 if dark else 0)
    return _dwm.DwmSetWindowAttribute(wintypes.HWND(hwnd), DWMWA_USE_IMMERSIVE_DARK_MODE,
                                      ctypes.byref(val), ctypes.sizeof(val))


def read_backdrop(hwnd):
    """DwmGetWindowAttribute(hwnd, 38) 回读；Mica 生效时应为 2。"""
    out = ctypes.c_int(-1)
    hr = _dwm.DwmGetWindowAttribute(wintypes.HWND(hwnd), DWMWA_SYSTEMBACKDROP_TYPE,
                                    ctypes.byref(out), ctypes.sizeof(out))
    return out.value if hr == 0 else None


class SystemBridge(QObject):
    """暴露给 QML 的系统桥：主题切换、Mica 开关、回读。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._hwnd = None
        self.systemDark = read_system_dark()
        self.accent = read_accent()
        self.backdropOn = True
        self._app = None

    @Slot(object)
    def attach(self, win):
        self._hwnd = int(win.winId())
        self._app = QGuiApplication.instance()
        _set_backdrop(self._hwnd, self.backdropOn)
        _set_dark_mode(self._hwnd, self.systemDark)
        self.applyAppTheme(self.systemDark)

    @Slot(bool)
    def applyAppTheme(self, dark):
        """切换深/浅：Qt 调色板 + FluentWinUI3 的 colorScheme + 标题栏深色。"""
        app = QGuiApplication.instance()
        app.setPalette(_palette(dark, self.accent))
        try:
            app.styleHints().setColorScheme(Qt.ColorScheme.Dark if dark else Qt.ColorScheme.Light)
        except Exception:
            pass
        if self._hwnd:
            _set_dark_mode(self._hwnd, dark)

    @Slot(bool)
    def setBackdrop(self, on):
        """毛玻璃效果开关 → DWM Mica（2）↔ 纯色底（1）。"""
        self.backdropOn = bool(on)
        if self._hwnd:
            _set_backdrop(self._hwnd, self.backdropOn)

    @Slot(result=int)
    def micaReadback(self):
        return read_backdrop(self._hwnd) if self._hwnd else -1


# ------------------------------------------------------------
# 应用与窗口
# ------------------------------------------------------------
def make_app(argv=None):
    """FluentWinUI3 样式 + Segoe UI Variable 字体。"""
    QQuickStyle.setStyle("FluentWinUI3")
    app = QGuiApplication(argv if argv is not None else sys.argv)
    font = QFont()
    font.setFamilies(FONT_FAMILIES)
    font.setPixelSize(13)
    app.setFont(font)
    return app


def load_window(engine=None, bridge=None):
    """加载 Main.qml，挂上系统桥，开 Mica，返回 (engine, window)。"""
    engine = engine or QQmlApplicationEngine()
    bridge = bridge or SystemBridge()
    # 必须让 engine 持有桥的生命周期：setContextProperty 不接管 QObject 所有权，
    # 原来 bridge 只是局部变量，load_window 返回后就被回收，QML 里 system.applyAppTheme
    # 等调用全部静默失效（深浅色按钮点了只变 QML 颜色，Qt 调色板/标题栏不变）。
    bridge.setParent(engine)
    engine.rootContext().setContextProperty("system", bridge)
    engine.load(QUrl.fromLocalFile(QML_MAIN))
    roots = engine.rootObjects()
    if not roots:
        raise RuntimeError("Main.qml 加载失败（rootObjects 为空）")
    win = roots[0]
    bridge.attach(win)
    return engine, win


def main():
    app = make_app()
    engine, _win = load_window()
    if not engine.rootObjects():
        return 2
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())