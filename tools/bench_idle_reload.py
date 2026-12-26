"""实测 voice worker 配置热重载的读盘次数与耗时（KB-PERF-032）。

**原实现**：每 5 秒调两次
    _idle_exit_seconds(reload=True)     → reload_config() 读盘+解析
    _idle_release_seconds(reload=True)  → reload_config() 再读一遍
等于**每 5 秒解析两遍同一份 YAML**。

**新实现**：一次 `_reload_idle_settings()` + `config.yaml` mtime 短路
（文件没改就不解析）。

本脚本用计数器证明读盘次数从 2 降到 0（稳态）。
"""
from __future__ import annotations

import io
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

from utils.env_limits import apply_runtime_limits  # noqa: E402

apply_runtime_limits()


def count_reloads(func, times=1):
    """统计 func 执行期间 reload_config 被调用的次数与耗时。"""
    import core.config_manager as cm

    calls = {'n': 0}
    orig = cm.reload_config

    def wrapper(*a, **k):
        calls['n'] += 1
        return orig(*a, **k)

    cm.reload_config = wrapper
    try:
        t0 = time.perf_counter()
        for _ in range(times):
            func()
        elapsed = (time.perf_counter() - t0) * 1000
    finally:
        cm.reload_config = orig
    return calls['n'], elapsed


def main() -> int:
    from qt_web import voice_worker as vw
    from core.config_manager import get_config

    print('=' * 74)
    print('配置热重载读盘次数（模拟 20 次 5 秒轮询）')
    print('=' * 74)

    # 原实现路径：两次独立 reload
    def old_way():
        a = vw._idle_exit_seconds(reload=True, fallback=300)
        b = vw._idle_release_seconds(reload=True, fallback=0)
        return a, b

    # 新实现：合并 + mtime 短路
    vw._IDLE_MTIME = None
    def new_way():
        return vw._reload_idle_settings()

    n_old, t_old = count_reloads(old_way, 20)
    # 先跑一次让 mtime 缓存就位（模拟稳态）
    new_way()
    n_new, t_new = count_reloads(new_way, 20)

    cfg = get_config()
    print(f'  idle_exit_seconds    = {cfg.get("asr", "idle_exit_seconds", default=300)}')
    print(f'  idle_release_seconds = {cfg.get("asr", "idle_release_seconds", default=0)}')
    print()
    print(f'  原实现: 20 轮 → reload_config 调用 {n_old} 次，耗时 {t_old:7.2f} ms')
    print(f'  新实现: 20 轮 → reload_config 调用 {n_new} 次，耗时 {t_new:7.2f} ms')
    print()

    # 正确性：两版取到的值必须一致
    a_old = old_way()
    a_new = new_way()
    print(f'  取值一致性: 原 {a_old} / 新 {a_new} → '
          f'{"✓ 一致" if a_old == a_new else "✗ 不一致"}')
    print()
    print('=' * 74)
    ok = True
    if a_old != a_new:
        print('  ✗ 行为不等价')
        ok = False
    if n_new >= n_old:
        print(f'  ⚠ 读盘次数没有下降（{n_old} → {n_new}）')
    else:
        print(f'  ✓ 读盘次数下降：{n_old} → {n_new}'
              f'（省 {(n_old - n_new) / n_old * 100:.0f}%）')
    if t_new < t_old:
        print(f'  ✓ 耗时下降：{t_old:.2f} → {t_new:.2f} ms')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())