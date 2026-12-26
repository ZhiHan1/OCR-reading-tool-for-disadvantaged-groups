"""辅助进程：显示一个「别的应用的置顶窗口」，用来遮挡悬浮麦克风窗。

用法：py -3.14 tools/occluder_window.py [--fullscreen]
就绪后向 stdout 打印 `READY <hwnd>`，然后一直跑事件循环，直到被父进程杀掉。

为什么必须是**独立进程**（KB-WEB-011）
----------------------------------------
`qt_web/window_topmost.py` 刻意放行**同进程**的置顶窗口：本应用的
`QMenu`/`QComboBox` 下拉/QToolTip 在 Windows 上同样是
`WS_EX_TOPMOST | WS_EX_TOOLWINDOW`，语义是「临时盖住一切」，悬浮按钮
不能把它们压住（否则菜单点不到）。所以用同进程窗口模拟「别的应用遮挡」
是无效场景——守卫会正确地忽略它。这里的独立进程才是真实用户现场。

坐标说明
--------
默认铺满**本进程看到的整块屏幕**（逻辑坐标由本进程自己算），避免父进程
把物理像素当逻辑坐标传进来——在 125% 缩放下那会让窗口飞到屏幕外
（本机实测 DPR=1.25，踩过一次）。
"""
import sys

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QWidget


def main():
    app = QApplication([])
    win = QWidget(None, Qt.Tool | Qt.FramelessWindowHint
                  | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus)
    win.setAttribute(Qt.WA_ShowWithoutActivating, True)
    win.setStyleSheet('background:#c0392b;')
    screen = app.primaryScreen()
    geo = screen.geometry() if screen is not None else None
    if geo is not None:
        win.setGeometry(geo)
    win.show()
    win.raise_()
    print(f'READY {int(win.winId())}', flush=True)
    return app.exec()


if __name__ == '__main__':
    sys.exit(main())