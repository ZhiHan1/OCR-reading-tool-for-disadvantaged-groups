"""QML 原型入口（验证用，不是产品代码）。

用法：py -3.14 prototype/qml_min/main.py
"""
import os
import sys

from PySide6.QtCore import QUrl
from PySide6.QtGui import QFont, QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickWindow   # noqa: F401  先于 QML 加载导入，
# 否则 QML 的 Window 会被 PySide 包成基类 QWindow（没有 grabWindow）

BASE = os.path.dirname(os.path.abspath(__file__))
QML_MAIN = os.path.join(BASE, "qml", "Main.qml")

# layout.css / tokens.css：body { font-family: "Microsoft YaHei", ... }
FONT_FAMILIES = ["Microsoft YaHei", "Microsoft YaHei UI", "Segoe UI"]


def make_app(argv=None):
    """创建 QGuiApplication 并装上与 Web 版一致的字体栈。"""
    app = QGuiApplication(argv if argv is not None else sys.argv)
    font = QFont()
    font.setFamilies(FONT_FAMILIES)
    font.setPointSizeF(9.75)      # 13px
    app.setFont(font)
    return app


def load_window(engine=None):
    """加载 Main.qml，返回 (engine, window)。"""
    engine = engine or QQmlApplicationEngine()
    engine.load(QUrl.fromLocalFile(QML_MAIN))
    roots = engine.rootObjects()
    if not roots:
        raise RuntimeError("Main.qml 加载失败（rootObjects 为空）")
    return engine, roots[0]


def main():
    app = make_app()
    engine, _win = load_window()
    if not engine.rootObjects():
        return 2
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
