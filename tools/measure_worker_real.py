"""用**真实启动方式**测 worker 内存（KB-PERF-018）。

**上一轮测错了**：我的 wrapper 先 `import qt_web.voice_pipeline`（会 import numpy），
之后才走 worker 的 `apply_runtime_limits()`——太晚了，OpenBLAS 已经按
16 核预留了 500 MB 提交。

真实启动方式是 `python -m qt_web.voice_worker`，它在**文件开头**
（第 12-13 行）就调用 `apply_runtime_limits()`，早于任何 numpy 导入。

本脚本用真实入口测，结果才可信。
"""
from __future__ import annotations

import ctypes
import io
import json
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
        return (c.WorkingSetSize / 1048576, c.PagefileUsage / 1048576)
    finally:
        k32.CloseHandle(h)


def start_real_worker(env_extra: dict | None = None):
    """真实入口：python -m qt_web.voice_worker（会自动应用 BLAS 限制）。"""
    env = dict(os.environ)
    env['PYTHONIOENCODING'] = 'utf-8'
    env['PYTHONPATH'] = str(ROOT) + os.pathsep + env.get('PYTHONPATH', '')
    if env_extra:
        env.update({k: str(v) for k, v in env_extra.items()})
    return subprocess.Popen([sys.executable, '-u', '-m', 'qt_web.voice_worker'],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, cwd=str(ROOT),
                            text=True, encoding='utf-8', errors='replace', env=env)


def load_model(p, timeout=90) -> bool:
    model = {'id': 'paraformer_large', 'name': 'Paraformer-Large',
             'path': str(ROOT / '模型' / '语音' / 'paraformer-large')}
    p.stdin.write(json.dumps({'command': 'load', 'session': 1, 'model': model},
                             ensure_ascii=False) + '\n')
    p.stdin.flush()
    t0 = time.perf_counter()
    while time.perf_counter() - t0 < timeout:
        line = p.stdout.readline()
        if not line:
            return False
        if line.strip().startswith('{') and ('"model"' in line or '"error"' in line):
            return '"model"' in line
    return False


def main() -> int:
    cfg_env_blas = None
    try:
        import yaml
        d = yaml.safe_load((ROOT / 'config.yaml').read_text(encoding='utf-8')) or {}
        cfg_env_blas = (d.get('performance') or {}).get('blas_threads')
    except Exception:
        pass
    print(f'config.yaml performance.blas_threads = {cfg_env_blas}')
    print()

    print('=' * 78)
    print('真实 worker（python -m qt_web.voice_worker）内存')
    print('=' * 78)
    print(f'{"场景":<34} {"WS":>9} {"提交":>10}')
    print('-' * 78)

    scenarios = [
        ('真实启动（worker 自己限 BLAS）', None),
        ('强制 OCR_BLAS_THREADS=16（对照）', {'OCR_BLAS_THREADS': '16'}),
    ]
    for label, env_extra in scenarios:
        p = start_real_worker(env_extra)
        try:
            time.sleep(2.5)
            idle = mem_of(p.pid)
            ok = load_model(p)
            time.sleep(0.8)
            loaded = mem_of(p.pid)
            if idle:
                print(f'{label + " - 刚启动":<34} {idle[0]:>7.0f}MB {idle[1]:>8.0f}MB')
            if loaded and ok:
                print(f'{label + " - 模型已加载":<34} {loaded[0]:>7.0f}MB {loaded[1]:>8.0f}MB')
        finally:
            try:
                p.kill()
            except Exception:
                pass
            try:
                p.wait(timeout=5)
            except Exception:
                pass
            time.sleep(0.5)

    print()
    print('对照（上一轮错误测法，wrapper 先 import 了 numpy）: 345 / 803')
    return 0


if __name__ == '__main__':
    sys.exit(main())
