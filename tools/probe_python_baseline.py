"""查 Python 进程为什么基线就提交 500 MB（KB-PERF-018）。

实测：voice worker **刚启动、没加载任何模型**时，
工作集只有 43 MB，但**提交量已 507 MB**。这才是「其他东西」的大头。

逐个测不同导入组合的提交量，定位是谁在预留。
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


CASES = [
    ('裸 Python（什么都不导入）', 'import time; time.sleep(20)'),
    ('import numpy', 'import numpy, time; time.sleep(20)'),
    ('import sounddevice', 'import sounddevice, time; time.sleep(20)'),
    ('import sherpa_onnx', 'import sherpa_onnx, time; time.sleep(20)'),
    ('import yaml', 'import yaml, time; time.sleep(20)'),
    ('import PIL', 'import PIL.Image as I, time; time.sleep(20)'),
    ('worker 的导入链（不加载模型）',
     'import sys; sys.path.insert(0, r"%ROOT%"); '
     'import qt_web.voice_pipeline; import time; time.sleep(20)'),
    ('只 import funasr', 'import funasr, time; time.sleep(20)'),
    ('import torch', 'import torch, time; time.sleep(20)'),
]


def main() -> int:
    print('=' * 76)
    print('不同导入组合的 (WS, 提交) —— 进程静置 2 秒后采样')
    print('=' * 76)
    print(f'{"场景":<34} {"WS":>9} {"提交":>10}')
    print('-' * 76)
    for label, code in CASES:
        code = code.replace('%ROOT%', str(ROOT))
        try:
            p = subprocess.Popen([sys.executable, '-c', code],
                                 stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, cwd=str(ROOT))
        except Exception as e:  # noqa: BLE001
            print(f'{label:<34} 启动失败: {e}')
            continue
        try:
            time.sleep(2.0)
            m = mem_of(p.pid)
            if m is None:
                print(f'{label:<34} {"—":>9} {"—":>10}')
            else:
                print(f'{label:<34} {m[0]:>7.0f}MB {m[1]:>8.0f}MB')
        finally:
            try:
                p.kill()
            except Exception:
                pass
            try:
                p.wait(timeout=5)
            except Exception:
                pass
    print()
    print('说明：WS = 任务管理器「内存」列；提交 = 「提交大小」。')
    print('提交远大于 WS 说明进程**预留**了大量虚拟内存但没真正使用。')
    return 0


if __name__ == '__main__':
    sys.exit(main())
