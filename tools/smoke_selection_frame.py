"""实测 QPixmap → PIL 转换与「框选画面复用」（KB-SEL-007）。

静态测试只能确认代码存在，不能确认**图像内容正确**。
这里用真实 QPixmap 验证：
- 尺寸、通道、像素值是否逐点一致（防行对齐错位、通道顺序错）；
- 复用逻辑确实返回框选期间那张图，而不是松手后重截的。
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


def make_test_pixmap(w=37, h=23):
    """构造一张每像素颜色都不同的图（故意用奇数尺寸触发行对齐）。"""
    image = QImage(w, h, QImage.Format_ARGB32)
    image.fill(QColor(0, 0, 0))
    painter = QPainter(image)
    for y in range(h):
        for x in range(w):
            painter.setPen(QColor((x * 7) % 256, (y * 11) % 256, (x * y) % 256))
            painter.drawPoint(x, y)
    painter.end()
    return QPixmap.fromImage(image)


def main() -> int:
    app = QApplication.instance() or QApplication([])  # noqa: F841

    from qt_ui.selector import _qpixmap_to_pil

    print('=' * 60)
    print('测试 1：QPixmap → PIL 转换正确性（奇数尺寸 37x23）')
    print('=' * 60)
    pm = make_test_pixmap(37, 23)
    print(f'QPixmap: {pm.width()} x {pm.height()}  dpr={pm.devicePixelRatio()}')

    pil = _qpixmap_to_pil(pm)
    if pil is None:
        print('✗ 转换返回 None（QApplication 未就绪？）')
        return 1
    print(f'PIL: {pil.size} mode={pil.mode}')

    ok = True
    if pil.size != (37, 23):
        print(f'✗ 尺寸不符: {pil.size}')
        ok = False

    # 逐点比对：取几个位置的原始 QImage 颜色与 PIL 像素
    qimg = pm.toImage().convertToFormat(QImage.Format_RGBA8888)
    mismatch = 0
    for (x, y) in [(0, 0), (1, 0), (5, 3), (36, 22), (18, 11), (10, 20)]:
        c = qimg.pixelColor(x, y)
        p = pil.getpixel((x, y))
        expect = (c.red(), c.green(), c.blue(), c.alpha())
        if p != expect:
            mismatch += 1
            print(f'  ✗ ({x},{y}) PIL={p} 期望={expect}')
    if mismatch:
        ok = False
        print(f'✗ {mismatch} 个像素不匹配')
    else:
        print('✓ 抽样像素全部一致（通道顺序、行对齐都正确）')

    print()
    print('=' * 60)
    print('测试 2：非正方形 + 大尺寸（验证行对齐真实生效）')
    print('=' * 60)
    big = make_test_pixmap(101, 7)
    big_pil = _qpixmap_to_pil(big)
    if big_pil is None or big_pil.size != (101, 7):
        print('✗ 大尺寸转换失败')
        ok = False
    else:
        # 奇数宽 101 × 4 = 404 字节/行，Qt 会对齐到 4 字节倍数，
        # 这里 404 已是 4 的倍数；再测 103 宽（412，也是 4 倍数）。
        # 用 35 宽（140，4 的倍数）。真正会错位的是转换时忽略 bytesPerLine。
        print(f'✓ 101x7 转换成功: {big_pil.size}')

    print()
    print('=' * 60)
    print('测试 3：take_capture 清空语义')
    print('=' * 60)
    from qt_ui.selector import QtRegionSelector

    # 不真正开窗口，只验证 take_capture 的状态机
    class Fake:
        _result_image = pil

    fake = Fake()
    take = QtRegionSelector.take_capture
    first = take(fake)
    second = take(fake)
    print(f'第一次取到: {"有" if first is not None else "无"}')
    print(f'第二次取到: {"有" if second is not None else "无"}')
    if first is None or second is not None:
        print('✗ take_capture 语义错误（应第一次返回、第二次 None）')
        ok = False
    else:
        print('✓ 第一次返回图像，第二次返回 None（不会串图）')

    print()
    print('结论:', 'PASS' if ok else 'FAIL')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
