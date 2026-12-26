"""验证翻译服务空闲 watchdog（KB-PERF-040）。

**原问题**：`_reset_idle_timer()` 每翻译一句就 `threading.Timer(...).start()`，
翻译密集时频繁创建/销毁线程。

**改动**：改为「记录最后活动时间 + 一条常驻 watchdog 每 5 秒检查」。

本脚本验证：
1. 多次 `_reset_idle_timer()` 只启动 **1 条**线程（幂等）；
2. 模型在空闲超时后被卸载；
3. `release_model()` 之后 watchdog 不会重复卸载（时间戳归零）；
4. `_idle_timeout = 0` 时不启动线程（不自动卸载）。
"""
from __future__ import annotations

import io
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

from utils.env_limits import apply_runtime_limits  # noqa: E402

apply_runtime_limits()


def make_service(idle_timeout: int):
    from core.translation_service import TranslationService

    svc = TranslationService()
    svc._idle_timeout = idle_timeout
    return svc


class FakeModel:
    def __init__(self):
        self.unloaded = 0

    def unload(self):
        self.unloaded += 1


def watchdog_count():
    return sum(1 for t in threading.enumerate()
               if t.name == 'TransIdleWatchdog' and t.is_alive())


def main() -> int:
    print('=' * 74)
    print('翻译服务空闲 watchdog 验证')
    print('=' * 74)
    ok = True

    # 1) 幂等：多次 reset 只起一条线程
    svc = make_service(idle_timeout=60)
    before = watchdog_count()
    for _ in range(50):
        svc._reset_idle_timer()
    time.sleep(0.2)
    after = watchdog_count()
    print(f'  调用 reset 50 次 → watchdog 线程 {before} → {after} 条')
    if after - before != 1:
        print('  ✗ 线程数不为 1（幂等失效）')
        ok = False
    else:
        print('  ✓ 只启动 1 条常驻线程（原实现会建 50 个 Timer）')
    svc.shutdown_watchdog()

    # 2) 超时后真的卸载
    svc2 = make_service(idle_timeout=2)
    model = FakeModel()
    svc2.current_model = model
    svc2._idle_armed = True
    svc2._last_active = time.monotonic()
    svc2._ensure_watchdog()
    t0 = time.monotonic()
    while model.unloaded == 0 and time.monotonic() - t0 < 8:
        time.sleep(0.1)
    elapsed = time.monotonic() - t0
    print(f'  超时 2s → 实际 {elapsed:.1f}s 后卸载 {model.unloaded} 次')
    if model.unloaded != 1:
        print('  ✗ 未按预期卸载（应为 1 次）')
        ok = False
    else:
        print('  ✓ 空闲超时后卸载且只卸一次')
    svc2.shutdown_watchdog()

    # 3) release 之后不再重复卸载
    svc3 = make_service(idle_timeout=1)
    m3 = FakeModel()
    svc3.current_model = m3
    svc3._idle_armed = True
    svc3._last_active = time.monotonic()
    svc3._ensure_watchdog()
    # 模拟 release_model()：解除武装（KB-PERF-040 新增的显式标记）
    svc3._idle_armed = False
    svc3._last_active = 0.0
    time.sleep(2.5)
    print(f'  release 后等待 2.5s → 卸载 {m3.unloaded} 次（应为 0）')
    if m3.unloaded != 0:
        print('  ✗ release 之后 watchdog 又卸载了一次')
        ok = False
    else:
        print('  ✓ release 后不再重复卸载')
    svc3.shutdown_watchdog()

    # 4) idle_timeout=0 不起线程
    svc4 = make_service(idle_timeout=0)
    n_before = watchdog_count()
    svc4._reset_idle_timer()
    time.sleep(0.2)
    n_after = watchdog_count()
    print(f'  idle_timeout=0 → 线程 {n_before} → {n_after} 条（不应增加）')
    if n_after > n_before:
        print('  ✗ 不自动卸载时仍起了线程')
        ok = False
    else:
        print('  ✓ 不自动卸载时不启动线程')

    time.sleep(0.2)
    print()
    print('=' * 74)
    print('  结论：' + ('全部通过' if ok else '存在失败项'))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())