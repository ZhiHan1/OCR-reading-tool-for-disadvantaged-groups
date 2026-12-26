"""线程归因：153 个线程是谁建出来的（KB-ARC-007）。

**发现**：应用启动 6 秒后主进程有 153 个线程。对一个屏幕辅助工具来说这个数字
很反常，必须查清来源——线程过多会带来调度开销、栈内存（每线程默认保留 1MB）
和调试困难。

做法：在独立进程里逐个阶段导入组件，每一步后统计线程数增量，
把线程归属到具体依赖上。
"""
from __future__ import annotations

import io
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

# 每一步：(标签, 要执行的代码)
STEPS = [
    ('基线（仅解释器）', 'pass'),
    ('+ numpy（OpenBLAS 限 4）', 'import numpy'),
    ('+ onnxruntime', 'import onnxruntime'),
    ('+ rapidocr 引擎', 'import onnxruntime; from rapidocr import RapidOCR'),
    ('+ OpenBLAS 不限（对照）', 'import numpy'),
    ('+ PySide6.QtCore', 'import PySide6.QtCore'),
    ('+ QtWidgets', 'import PySide6.QtCore, PySide6.QtWidgets'),
    ('+ QtWebEngine', 'import PySide6.QtCore, PySide6.QtWidgets, PySide6.QtWebEngineWidgets'),
    ('+ torch', 'import torch'),
    ('+ funasr', 'import funasr'),
]

CHILD = r'''
import os, sys, threading, time
root = sys.argv[1]
label = sys.argv[2]
code = sys.argv[3]
limit = sys.argv[4] == '1'
sys.path.insert(0, root)
if limit:
    from utils.env_limits import apply_runtime_limits
    apply_runtime_limits()

import psutil
proc = psutil.Process()
before = len(proc.threads())
t0 = time.perf_counter()
try:
    exec(code, {'__name__': '__main__'})
except Exception as e:
    print(f'ERR|{type(e).__name__}: {e}')
    sys.exit(0)
import_s = time.perf_counter() - t0
time.sleep(0.8)
after = len(proc.threads())
print(f'OK|{before}|{after}|{import_s}')
'''


def run_step(label: str, code: str, limit: bool = True) -> dict | None:
    script = ROOT / '.cache' / '_thread_probe.py'
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_text(CHILD, encoding='utf-8')
    p = subprocess.run([sys.executable, str(script), str(ROOT), label, code,
                        '1' if limit else '0'],
                       capture_output=True, text=True, encoding='utf-8',
                       errors='replace', cwd=str(ROOT), timeout=300)
    out = (p.stdout or '').strip().splitlines()
    if out and out[-1].startswith('OK|'):
        _, b, a, s = out[-1].split('|')
        return {'label': label, 'before': int(b), 'after': int(a), 'sec': float(s)}
    err = next((ln for ln in out if ln.startswith('ERR|')), None)
    print(f'  {label}: {err or "无输出"}')
    return None


def main() -> int:
    print('=' * 78)
    print('线程归因（每步独立进程，静置 0.8 s 后统计）')
    print('=' * 78)
    print(f'{"阶段":<30} {"导入后线程":>10} {"该步增量":>10} {"导入耗时":>10}')
    print('-' * 78)
    prev_after = None
    for label, code in STEPS:
        r = run_step(label, code, limit='对照' not in label)
        if r is None:
            continue
        delta = '' if prev_after is None else f'{r["after"] - prev_after:+d}'
        print(f'{r["label"]:<30} {r["after"]:>10} {delta:>10} {r["sec"] * 1000:>8.0f} ms')
        prev_after = r['after']

    print()
    print('说明：')
    print('  - 每行是**独立进程**里的累计线程数，不是增量累加到同一进程。')
    print('  - QtWebEngine 的线程在真正创建 QWebEngineView 时才会大量出现，')
    print('    上表只统计 import 阶段，真实值见 tools/measure_architecture.py。')
    return 0


if __name__ == '__main__':
    sys.exit(main())
