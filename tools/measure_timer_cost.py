"""量化两个常驻定时器的真实开销（KB-ARC-007）。

**已发现**：
1. `qt_web/cursor_input.py` — 80ms 定时器无条件常驻，每次 `_tick()` 先做
   3~4 次 Win32 调用（GetForegroundWindow / GetWindowThreadProcessId /
   GetGUIThreadInfo）才判断队列为空。
2. `qt_web/api.py::_scan_model_folders` — 每 3 秒调 `registry.scan()` +
   `ModelManager.scan()`，都是文件系统遍历。

本脚本实测这两项的单次成本，用来判断值不值得优化。
"""
from __future__ import annotations

import io
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')


def bench(fn, n: int = 20):
    """跑 n 次，返回 (中位数 ms, 最小 ms)。"""
    times = []
    for _ in range(n):
        t0 = time.perf_counter()
        try:
            fn()
        except Exception as e:  # noqa: BLE001
            return None, f'{type(e).__name__}: {str(e)[:80]}'
        times.append((time.perf_counter() - t0) * 1000)
    return statistics.median(times), min(times)


def main() -> int:
    print('=' * 76)
    print('常驻定时器单次成本实测')
    print('=' * 76)

    # ---- 1. CursorInput 的 observe() ----
    print('\n[1] CursorInput.observe()（80ms 定时器每轮都调）')
    try:
        from PySide6.QtWidgets import QApplication

        app = QApplication.instance() or QApplication([])  # noqa: F841
        from qt_web.cursor_input import CursorInput

        ci = CursorInput()
        ci.timer.stop()          # 停掉自动 tick，只测单次
        med, mn = bench(ci.observe, 50)
        if med is None:
            print(f'    失败: {mn}')
        else:
            print(f'    单次 {med:.3f} ms（最快 {mn:.3f} ms）')
            print(f'    × 12.5 次/秒 = {med * 12.5:.2f} ms/秒 CPU 时间')
            print(f'    空闲 1 小时 ≈ {med * 12.5 * 3600 / 1000:.1f} 秒 CPU')
            print(f'  → 队列为空时其实不需要 observe()')
    except Exception as e:  # noqa: BLE001
        print(f'    无法测（{type(e).__name__}: {e}）')

    # ---- 2. 模型目录扫描 ----
    print('\n[2] 模型目录扫描（api.py 每 3000ms 一次）')
    from core.config_manager import get_config
    from core.model_manager import ModelManager
    from qt_web.asr_models import ModelRegistry

    reg = ModelRegistry()
    # ModelManager 的参数是**目录字符串**，不是 Config（第一次写错踩过）
    mm = ModelManager()

    med, mn = bench(lambda: reg.scan(), 15)
    if med is None:
        print(f'    registry.scan() 失败: {mn}')
    else:
        print(f'    registry.scan()     单次 {med:.2f} ms（最快 {mn:.2f} ms）')

    med2, mn2 = bench(mm.scan, 15)
    if med2 is None:
        print(f'    ModelManager.scan() 失败: {mn2}')
    else:
        print(f'    ModelManager.scan() 单次 {med2:.2f} ms（最快 {mn2:.2f} ms）')
    if med is not None and med2 is not None:
        total = med + med2
        print(f'    合计每轮 ≈ {total:.1f} ms，每 3 秒一次')
        print(f'    空闲 1 小时 ≈ {total * 1200 / 1000:.1f} 秒 CPU')

    print()
    print('=' * 76)
    print('结论标准：单次 <1ms 可忽略；>5ms 且无变化时仍重复，值得优化。')
    print('=' * 76)
    return 0


if __name__ == '__main__':
    sys.exit(main())
