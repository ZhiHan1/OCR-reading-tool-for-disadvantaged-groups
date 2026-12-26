"""实测 OCR 限线程后的内存与耗时（KB-PERF-026）。

KB-PERF-005 的结论是「4 线程是拐点：峰值 CPU/内存明显下降、单帧耗时几乎不变」，
但因为 `core/ocr_engine.py` 的条件写反（`!= "cpu"`），**这条优化从未在 CPU 上生效**。
修好后必须重新实测，确认收益真实存在。

用 Win32 GetProcessMemoryInfo 取真实 WS/commit（KB-PERF-007 的教训：
psutil 的 private 在 7.x 里等于 vms，会给出假数字）。
"""
from __future__ import annotations

import ctypes
import io
import os
import statistics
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
        ('PeakWorkingSetSize', ctypes.c_size_t), ('WorkingSetSize', ctypes.c_size_t),
        ('QuotaPeakPagedPoolUsage', ctypes.c_size_t), ('QuotaPagedPoolUsage', ctypes.c_size_t),
        ('QuotaPeakNonPagedPoolUsage', ctypes.c_size_t), ('QuotaNonPagedPoolUsage', ctypes.c_size_t),
        ('PagefileUsage', ctypes.c_size_t), ('PeakPagefileUsage', ctypes.c_size_t),
    ]


def mem(pid: int):
    k32 = ctypes.WinDLL('kernel32')
    psapi = ctypes.WinDLL('psapi')
    k32.OpenProcess.restype = wintypes.HANDLE
    h = k32.OpenProcess(0x1000, False, pid)
    if not h:
        return None
    try:
        c = PMC()
        c.cb = ctypes.sizeof(PMC)
        if not psapi.GetProcessMemoryInfo(h, ctypes.byref(c), c.cb):
            return None
        return {'ws': c.WorkingSetSize / 1048576,
                'commit': c.PagefileUsage / 1048576,
                'peak_ws': c.PeakWorkingSetSize / 1048576}
    finally:
        k32.CloseHandle(h)


CHILD = r'''
import json, sys, time
root = sys.argv[1]
threads = int(sys.argv[2])
sys.path.insert(0, root)

from core.config_manager import get_config
cfg = get_config()
cfg.set('ocr', 'device', value='cpu')
cfg.set('ocr', 'intra_op_num_threads', value=threads)

from core.ocr_engine import OCREngine
from PIL import Image, ImageDraw
import numpy as np

# 造一张有文字的图（不依赖外部素材）
img = Image.new('RGB', (900, 240), 'white')
d = ImageDraw.Draw(img)
for i, line in enumerate(['阅读理解测试文本第一行', '第二行内容用于压力测试', '第三行 more text here']):
    d.text((30, 30 + i * 60), line, fill='black')

eng = OCREngine()
t0 = time.perf_counter()
eng._get_ocr()                      # 加载模型
load_s = time.perf_counter() - t0

# 预热一次
eng.recognize(img)

times = []
for _ in range(6):
    t0 = time.perf_counter()
    eng.recognize(img)
    times.append((time.perf_counter() - t0) * 1000)

print(json.dumps({
    'threads': threads,
    'load_s': load_s,
    'median_ms': __import__('statistics').median(times),
    'text_len': len(eng.recognize(img) or ''),
}, ensure_ascii=False))
'''


def run_case(threads: int) -> dict:
    script = ROOT / '.cache' / '_ocr_threads_probe.py'
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_text(CHILD, encoding='utf-8')
    env = dict(os.environ, PYTHONIOENCODING='utf-8')
    p = subprocess.Popen([sys.executable, str(script), str(ROOT), str(threads)],
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         cwd=str(ROOT), text=True, encoding='utf-8',
                         errors='replace', env=env)
    import json
    import threading

    peak = {'ws': 0.0, 'commit': 0.0}

    def sampler():
        while p.poll() is None:
            m = mem(p.pid)
            if m:
                peak['ws'] = max(peak['ws'], m['ws'])
                peak['commit'] = max(peak['commit'], m['commit'])
            time.sleep(0.05)

    th = threading.Thread(target=sampler, daemon=True)
    th.start()
    out, err = p.communicate(timeout=600)
    data = None
    for line in reversed((out or '').splitlines()):
        if line.strip().startswith('{'):
            try:
                data = json.loads(line)
                break
            except json.JSONDecodeError:
                continue
    if data is None:
        return {'threads': threads, 'error': (err or '')[-300:]}
    data.update(peak)
    return data


def main() -> int:
    print('=' * 78)
    print('OCR 限线程实测（CPU 模式，真实 WS/commit）')
    print('=' * 78)
    print(f'{"线程数":>8} {"峰值WS":>10} {"峰值commit":>12} {"加载":>9} {"单帧中位":>10}')
    print('-' * 78)
    rows = []
    for threads in (4, 0):
        r = run_case(threads)
        if r.get('error'):
            print(f'{threads:>8} 失败: {r["error"][:50]}')
            continue
        rows.append(r)
        label = f'{threads}' if threads else '默认(-1)'
        print(f'{label:>8} {r["ws"]:>8.0f}MB {r["commit"]:>10.0f}MB '
              f'{r["load_s"]:>7.2f}s {r["median_ms"]:>8.1f}ms')

    print()
    print('=' * 78)
    if len(rows) == 2:
        a, b = rows[0], rows[1]      # a=4 线程, b=默认
        print(f'限 4 线程 vs 默认：')
        print(f'  峰值 WS:     {b["ws"]:.0f} → {a["ws"]:.0f} MB '
              f'（{"省" if a["ws"] < b["ws"] else "多"} {abs(b["ws"] - a["ws"]):.0f} MB）')
        print(f'  峰值 commit: {b["commit"]:.0f} → {a["commit"]:.0f} MB '
              f'（{"省" if a["commit"] < b["commit"] else "多"} {abs(b["commit"] - a["commit"]):.0f} MB）')
        print(f'  单帧耗时:    {b["median_ms"]:.1f} → {a["median_ms"]:.1f} ms '
              f'（{"快" if a["median_ms"] < b["median_ms"] else "慢"} '
              f'{abs(b["median_ms"] - a["median_ms"]):.1f} ms）')
        print()
        if a['ws'] < b['ws'] * 0.95:
            print('  ✓ 内存收益真实存在，值得保留该优化')
        else:
            print('  ⚠ 内存收益不明显（<5%），需确认是否值得限线程')
    else:
        print('  样本不足，无法对比')
    return 0


if __name__ == '__main__':
    sys.exit(main())
