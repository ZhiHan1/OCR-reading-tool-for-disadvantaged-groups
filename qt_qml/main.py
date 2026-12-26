"""OCR 文字朗读工具 —— Windows 11 Fluent（Qt Quick / QML）界面入口。

用法：
    py -3.14 -m qt_qml.main
    py -3.14 qt_qml/main.py

与 Web 版（``qt_web.main``）并列的第二套壳：后端、动作层、配置完全共用
（``controllers/app_actions.py``），这里只负责窗口、系统桥与 QML 加载。
**不导入 QtWebEngine / QtWebChannel**（守门见 ``tests/test_ui_isolation.py``）。

Mica / 深浅色 / 调色板代码迁自 ``prototype/qml_win11/main.py``（原型只读保留）。
"""
from __future__ import annotations

import ctypes
import os
import sys
from ctypes import wintypes

# 保证以 ``py -3.14 qt_qml/main.py`` 方式直接运行也能 import 项目根目录的包
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# 关键一步：让 Qt 创建的 HWND 不带重定向位图（WS_EX_NOREDIRECTIONBITMAP）。
# 没有它，DWM 的 Mica 被白色重定向表面盖住，QQuickWindow 的透明区域看不见 Mica。
# 这个环境变量由 Qt 的 Windows 平台插件读取，必须在 QApplication 之前设好。
os.environ.setdefault("QT_QPA_DISABLE_REDIRECTION_SURFACE", "1")

from PySide6.QtCore import (                                  # noqa: E402
    QAbstractNativeEventFilter,
    QObject,
    Qt,
    QUrl,
    Slot,
)
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPalette  # noqa: E402
from PySide6.QtQml import QQmlApplicationEngine                   # noqa: E402
from PySide6.QtQuick import QQuickWindow                          # noqa: E402,F401
# ↑ 先于 QML 加载导入，否则 QML 的 Window 会被 PySide 包成基类 QWindow（没有 grabWindow）
from PySide6.QtQuickControls2 import QQuickStyle                  # noqa: E402
from PySide6.QtWidgets import QApplication                        # noqa: E402

from qt_qml.bridge import QmlBridge                               # noqa: E402
from qt_qml.shell import QmlWindowShell                           # noqa: E402

BASE = os.path.dirname(os.path.abspath(__file__))
QML_MAIN = os.path.join(BASE, "qml", "Main.qml")

# Windows 11 规范：Segoe UI Variable 打头，中文回落到微软雅黑 UI
FONT_FAMILIES = ["Segoe UI Variable Text", "Segoe UI Variable", "Segoe UI",
                 "Microsoft YaHei UI", "Microsoft YaHei"]
DEFAULT_ACCENT = "#0078D4"
LIGHT_ACCENT = "#005FB8"


def install_font_substitutions():
    """QML 的 font.family 只设单一字体，Qt 对缺失的 CJK 字形会回落到宋体；
    显式把 Segoe UI Variable 系列替换到微软雅黑 UI，拉丁仍用 Segoe。"""
    for family in ("Segoe UI Variable Text", "Segoe UI Variable Display", "Segoe UI Variable"):
        QFont.insertSubstitutions(family, ["Microsoft YaHei UI", "Microsoft YaHei"])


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
    if not dark and accent.lower() == DEFAULT_ACCENT.lower():
        accent = LIGHT_ACCENT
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


class PowerNativeEventFilter(QAbstractNativeEventFilter):
    """把 Qt 原生事件转给 ``PowerMonitor``（QML 主窗没有 ``nativeEvent`` 可 override）。

    QML 的根对象是 ``ApplicationWindow`` / ``QQuickWindow``，Python 侧不能像
    ``QMainWindow`` 那样直接重写 ``nativeEvent``；在 ``QApplication`` 上装一个
    ``QAbstractNativeEventFilter`` 才能收到 ``WM_POWERBROADCAST``。消息解析、
    ``VoidPtr`` 真值陷阱、3 秒节流与 ``time.monotonic()`` 全部复用
    ``qt_web.power_monitor.PowerMonitor``，老 Web 版与 QML 版共用同一套逻辑。
    """

    def __init__(self, monitor):
        super().__init__()
        self._monitor = monitor

    def nativeEventFilter(self, event_type, message):
        try:
            handled, _ = self._monitor.handle_native_event(event_type, message)
        except Exception:  # noqa: BLE001 - 原生回调里不能让异常打断 Qt 事件循环
            return False
        return bool(handled)


def install_power_filter(shell):
    """在 QApplication 上安装休眠唤醒过滤器，并让窗口壳持有引用。"""
    app = QApplication.instance()
    if app is None:
        return None
    event_filter = PowerNativeEventFilter(shell.power_monitor)
    app.installNativeEventFilter(event_filter)
    shell.attach_power_filter(event_filter)
    return event_filter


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
    """FluentWinUI3 样式 + Segoe UI Variable 字体 + QApplication（QtWidgets）。"""
    QQuickStyle.setStyle("FluentWinUI3")
    app = QApplication(argv if argv is not None else sys.argv)
    app.setApplicationName("OCR 文字朗读工具")
    # 关闭主窗只隐藏到托盘（保留悬浮窗）；只有托盘「退出软件」才 app.quit()。
    app.setQuitOnLastWindowClosed(False)
    install_font_substitutions()
    font = QFont()
    font.setFamilies(FONT_FAMILIES)
    font.setPixelSize(13)
    app.setFont(font)
    return app


def load_window(engine=None, shell=None):
    """构建窗口壳与桥，加载 Main.qml，返回 ``(engine, window)``。

    生命周期：``bridge`` / ``system`` / ``shell`` 都 ``setParent(engine)``，
    否则 ``setContextProperty`` 不接管所有权，函数返回后 QML 里的 ``api`` /
    ``system`` 会静默失效（原型阶段踩过的坑，见 prototype main.py:205-208）。
    """
    engine = engine or QQmlApplicationEngine()
    shell = shell or QmlWindowShell()
    shell.setParent(engine)

    bridge = QmlBridge(shell)
    bridge.setParent(engine)
    shell.attach_api(bridge)
    # QML 主窗没有 nativeEvent：用 QApplication 的原生事件过滤器接 WM_POWERBROADCAST。
    install_power_filter(shell)

    system = SystemBridge()
    system.setParent(engine)

    engine.rootContext().setContextProperty("api", bridge)
    engine.rootContext().setContextProperty("system", system)
    engine.load(QUrl.fromLocalFile(QML_MAIN))
    roots = engine.rootObjects()
    if not roots:
        raise RuntimeError("Main.qml 加载失败（rootObjects 为空）")
    win = roots[0]

    system.attach(win)
    shell.attach_window(win)
    # 关闭主窗只隐藏（保留悬浮窗）；显式退出走 shell.quit_app()，这里只做兜底清理。
    # 注意不要把 QQuickWindow.closing（QQuickCloseEvent*）直接连到 Python 槽：
    # PySide6 无法转换该指针类型；QML 侧 onClosing 已经负责隐藏/放行。
    app = QApplication.instance()
    if app is not None:
        app.aboutToQuit.connect(shell.shutdown)
    shell.translation_manager.start_worker()
    return engine, win


def main():
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    # 必须早于 numpy/scipy 导入：限制 OpenBLAS 线程缓冲（详见 utils/env_limits.py）
    from utils.env_limits import apply_runtime_limits

    apply_runtime_limits()
    # 首次启动建目录/配置（与 qt_web/bootstrap.py 同一个 initialize，不碰 Qt）
    from qt_web.bootstrap import initialize

    initialize()

    app = make_app()
    engine, win = load_window()
    if not engine.rootObjects():
        return 2
    win.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
