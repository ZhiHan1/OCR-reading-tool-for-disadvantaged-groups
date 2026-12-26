"""真机验证：框选朗读拿到的是「框选期间」的画面，不是松手后重截的（KB-SEL-007）。

不弹真实遮罩窗口（自动化环境无法点鼠标），而是模拟两个关键点：
1. `_grab_result_image()` 能从遮罩原图里正确裁出选区；
2. `capture_and_select()` 优先返回那张图，且**不**调用 `capture_region`。

第 2 点是核心：只要 `capture_region` 被调用，说明还在用「松手后重截」的旧行为。
"""
from __future__ import annotations

import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

from PySide6.QtGui import QColor, QImage, QPainter, QPixmap  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402


def make_shot(w, h, color):
    img = QImage(w, h, QImage.Format_ARGB32)
    img.fill(QColor(*color))
    return QPixmap.fromImage(img)


class FakeShade:
    """模拟一块屏的遮罩：持有原图与物理原点。"""

    def __init__(self, shot, origin):
        self._shot = shot
        self._phys_origin = origin


def main() -> int:
    app = QApplication.instance() or QApplication([])  # noqa: F841

    from qt_ui.selector import QtRegionSelector

    class Bare(QtRegionSelector):
        """绕过 QObject 构造：只测纯方法 _grab_result_image。"""

        def __init__(self):
            pass

    ok = True
    print('=' * 66)
    print('测试 1：从遮罩原图裁出选区（单屏）')
    print('=' * 66)
    sel = Bare()
    # 左上角 (100,200) 的 800x600 屏，整屏红色
    sel._shades = [FakeShade(make_shot(800, 600, (255, 0, 0)), (100, 200))]

    # 选区物理 bbox = (150, 250) - (350, 450)，即相对屏 (50,50) 开始 200x200
    region = (150, 250, 350, 450)
    pil = sel._grab_result_image(region)
    if pil is None:
        print('✗ 裁图返回 None')
        return 1
    print(f'  裁出尺寸: {pil.size}  期望 (200, 200)')
    print(f'  左上像素: {pil.getpixel((0, 0))}  期望 (255, 0, 0, 255)')
    if pil.size != (200, 200):
        print('✗ 尺寸不符')
        ok = False
    elif pil.getpixel((0, 0))[:3] != (255, 0, 0):
        print('✗ 颜色不符')
        ok = False
    else:
        print('  ✓ 尺寸与颜色都正确')

    print()
    print('=' * 66)
    print('测试 2：选区跨屏时取不到（应返回 None，由调用方回退）')
    print('=' * 66)
    sel2 = Bare()
    sel2._shades = [FakeShade(make_shot(800, 600, (0, 255, 0)), (0, 0))]
    out = sel2._grab_result_image((900, 100, 1100, 300))  # 超出该屏
    print(f'  返回: {"None（正确）" if out is None else out.size}')
    if out is not None:
        print('✗ 跨屏选区不该在本屏裁出来')
        ok = False

    print()
    print('=' * 66)
    print('测试 3：capture_and_select 优先用框选画面，不重截')
    print('=' * 66)
    from core.screenshot_service import ScreenshotService

    captured_frame = make_shot(200, 200, (0, 0, 255))
    # 转成 PIL 模拟已经裁好的图
    from qt_ui.selector import _qpixmap_to_pil
    frame_pil = _qpixmap_to_pil(captured_frame)

    class FakeSelector:
        def __init__(self):
            self.taken = False

        def select(self):
            return (10, 20, 210, 220)

        def take_capture(self):
            self.taken = True
            return frame_pil

    svc = ScreenshotService()
    svc.selector = FakeSelector()
    live_called = []
    svc.capture_region = lambda r: live_called.append(r) or None

    region, image = svc.capture_and_select()
    print(f'  区域: {region}')
    print(f'  取到 take_capture: {svc.selector.taken}')
    print(f'  调用了实时截图: {bool(live_called)}（应为 False）')
    print(f'  返回图像: {"有" if image is not None else "无"}')

    if not svc.selector.taken:
        print('✗ 没有复用框选画面')
        ok = False
    if live_called:
        print('✗ 仍在松手后重截——正是本 bug 的原状')
        ok = False
    if image is None:
        print('✗ 没有返回图像')
        ok = False
    if ok:
        print('  ✓ 复用了框选期间的画面，没有重新截屏')

    print()
    print('=' * 66)
    print('测试 4：选择器不支持 take_capture 时回退实时截图')
    print('=' * 66)

    class LegacySelector:
        def select(self):
            return (0, 0, 100, 100)

    svc2 = ScreenshotService()
    svc2.selector = LegacySelector()
    called = []
    svc2.capture_region = lambda r: called.append(r) or 'LIVE_IMAGE'

    r2, img2 = svc2.capture_and_select()
    print(f'  返回: {r2} / {img2}')
    if img2 != 'LIVE_IMAGE':
        print('✗ 回退失败')
        ok = False
    else:
        print('  ✓ 老选择器仍能工作（回退到实时截图）')

    print()
    print('结论:', 'PASS' if ok else 'FAIL')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
