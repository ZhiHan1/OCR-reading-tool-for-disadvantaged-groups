"""验证 OpenBLAS 线程数对提交内存的影响（KB-PERF-018）。

**发现**：`import numpy` 单独就让进程提交 500 MB（WS 只有 27 MB）。
可疑对象是 OpenBLAS（`libscipy_openblas64_*.dll`）——
它按 CPU 核数分配线程缓冲，16 核机器上预留量很大。

本脚本对比不同 `OPENBLAS_NUM_THREADS` / `OMP_NUM_THREADS` 下的提交量。
"""
from __future__ import annotations

import ctypes
import io
import os
import subprocess
import sys
import time
from ctypes import wintypes
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')


class PMC(ctypes.Structure):
    _fields_ = [
        ('cb', wintypes.DWORD), ('PageFaultCount', wintypes.DWORD),
        ('PeakWorkingSetSize', ctypes.c_size_t),
        ('WorkingSetSize', ctypes.c_size_t),
        ('QuotaPeakPagedPoolUsage', ctypes.c_size_t),
        ('QuotaPagedPoolUsage', ctypes.c_size_t),
        ('QuotaPeakNonPagedPoolUsage', ctypes.c_size_t),
        ('QuotaNonPagedPoolUsage', ctypes.c_size_t),
        ('PagefileUsage', ctypes.c_size_t),
        ('PeakPagefileUsage', ctypes.c_size_t),
    ]


def mem_of(pid: int):
    k32 = ctypes.WinDLL('kernel32')
    psapi = ctypes.WinDLL('psapi')
    k32.OpenProcess.restype = wintypes.HANDLE
    h = k32.OpenProcess(0x1000, False, pid)
    if not h:
        return None
    try:
        c = PMC()
        c.cb = ctypes.sizeof(c)
        if not psapi.GetProcessMemoryInfo(h, ctypes.byref(c), c.cb):
            return None
        return c.WorkingSetSize / 1048576, c.PagefileUsage / 1048576
    finally:
        k32.CloseHandle(h)


def run(code: str, env_extra: dict):
    env = dict(os.environ)
    env.update({k: str(v) for k, v in env_extra.items()})
    p = subprocess.Popen([sys.executable, '-c', code],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         cwd=str(ROOT), env=env)
    try:
        time.sleep(2.2)
        return mem_of(p.pid)
    finally:
        try:
            p.kill()
        except Exception:
            pass
        try:
            p.wait(timeout=5)
        except Exception:
            pass


CODE = 'import numpy, time; time.sleep(20)'

CASES = [
    ('默认（不设环境变量）', {}),
    ('OPENBLAS_NUM_THREADS=1', {'OPENBLAS_NUM_THREADS': '1'}),
    ('OPENBLAS_NUM_THREADS=2', {'OPENBLAS_NUM_THREADS': '2'}),
    ('OPENBLAS_NUM_THREADS=4', {'OPENBLAS_NUM_THREADS': '4'}),
    ('OMP_NUM_THREADS=1', {'OMP_NUM_THREADS': '1'}),
    ('OPENBLAS=1 + OMP=1', {'OPENBLAS_NUM_THREADS': '1', 'OMP_NUM_THREADS': '1'}),
    ('MKL_NUM_THREADS=1', {'MKL_NUM_THREADS': '1'}),
]


def main() -> int:
    cpu = os.cpu_count()
    print(f'本机 CPU 逻辑核心: {cpu}')
    print()
    print('=' * 70)
    print('import numpy 后的内存（不同线程设置）')
    print('=' * 70)
    print(f'{"场景":<28} {"WS":>9} {"提交":>10}')
    print('-' * 70)
    rows = []
    for label, env in CASES:
        m = run(CODE, env)
        if m is None:
            print(f'{label:<28} {"—":>9} {"—":>10}')
            continue
        rows.append((label, m[0], m[1]))
        print(f'{label:<28} {m[0]:>7.0f}MB {m[1]:>8.0f}MB')

    if rows:
        base = rows[0]
        print()
        print('与默认相比（提交量）：')
        for label, ws, commit in rows[1:]:
            print(f'  {label:<28} {commit - base[2]:+.0f} MB')
    return 0


if __name__ == '__main__':
    sys.exit(main())
