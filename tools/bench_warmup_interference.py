"""验证：启动期预热是否拖慢启动（KB-PERF-031 的副作用）。

**怀疑**：`_warm_devices_async()` 在 `__init__` 里立刻起线程，
线程里 `import onnxruntime`（约 245 ms）会持 **Python 导入锁**，
而主线程此时正在导入 Qt/建立界面——导入锁会让主线程排队等待。

如果不能证明它无害，就必须把预热推迟到窗口显示之后。

做法：起真实应用，记录 window_init_ms，对比「立即预热」与「延迟预热」。
由于改代码测两轮成本高，这里先测「纯导入干扰」这一机制是否成立。
"""
from __future__ import annotations

import io
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

# 主线程模拟「加载界面」时被另一线程 import onnxruntime 干扰的程度
CHILD = r'''
import json, sys, threading, time
root, mode = sys.argv[1], sys.argv[2]
sys.path.insert(0, root)

def heavy_import():
    import onnxruntime  # noqa: F401

if mode == "with_thread":
    th = threading.Thread(target=heavy_import, daemon=True)
    th.start()

# 主线程做一件「依赖导入锁」的工作：导入 PySide6 的一串模块
t0 = time.perf_counter()
import PySide6.QtCore
import PySide6.QtGui
import PySide6.QtWidgets
import PySide6.QtWebChannel
import PySide6.QtWebEngineWidgets
t_main = time.perf_counter() - t0

if mode == "with_thread":
    th.join(timeout=30)

print(json.dumps({"mode": mode, "main_import_s": t_main}))
'''


def run(mode: str) -> dict:
    script = ROOT / '.cache' / '_gcil_probe.py'
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_text(CHILD, encoding='utf-8')
    p = subprocess.run([sys.executable, str(script), str(ROOT), mode],
                       capture_output=True, text=True, encoding='utf-8',
                       errors='replace', cwd=str(ROOT), timeout=180)
    for line in reversed((p.stdout or '').splitlines()):
        if line.strip().startswith('{'):
            try:
                return json.loads(line)
            except json.JSONDecodeError:
                continue
    return {'mode': mode, 'error': (p.stderr or '')[-300:]}


def main() -> int:
    import statistics

    print('=' * 74)
    print('启动期后台 import onnxruntime 对主线程导入的干扰')
    print('=' * 74)
    base, with_th = [], []
    for _ in range(3):
        r1 = run('alone')
        r2 = run('with_thread')
        if 'error' in r1 or 'error' in r2:
            print('探针失败:', r1.get('error') or r2.get('error'))
            return 1
        base.append(r1['main_import_s'])
        with_th.append(r2['main_import_s'])

    b = statistics.median(base) * 1000
    w = statistics.median(with_th) * 1000
    print(f'  主线程单独导入 Qt 栈:        {b:7.0f} ms')
    print(f'  同时后台 import onnxruntime: {w:7.0f} ms')
    print(f'  干扰: {w - b:+.0f} ms ({(w / b - 1) * 100:+.1f}%)')
    print()
    print('=' * 74)
    if w - b > 100:
        print('  结论：后台重导入**明显拖慢主线程**——预热必须推迟到窗口显示之后')
        return 0
    print('  结论：干扰不明显，但为稳妥仍建议延迟到窗口显示后再预热')
    return 0


if __name__ == '__main__':
    sys.exit(main())