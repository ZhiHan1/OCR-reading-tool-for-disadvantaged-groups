"""测试降低应用自身内存的 Chromium 参数（KB-PERF-018）。

**背景**：应用自身 387 MB（主进程 301 + 渲染进程 86），其中
Qt6WebEngineCore 映像 196 MB、NVIDIA 驱动 DLL 236 MB。

KB-PERF-007 已测过渲染后端切换（WARP / --disable-gpu / opengl），
结论是默认 D3D11 最优。但**没有测过限制 V8 堆、减少渲染进程**这类参数。

本脚本对比几组低风险参数对 WS / 提交的影响，以及是否影响页面加载。
"""
from __future__ import annotations

import io
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

CASES = [
    ('默认', {}),
    ('V8 堆限 64MB',
     {'QTWEBENGINE_CHROMIUM_FLAGS': '--js-flags=--max-old-space-size=64'}),
    ('限制渲染进程数=1',
     {'QTWEBENGINE_CHROMIUM_FLAGS': '--renderer-process-limit=1'}),
    ('关后台网络+扩展',
     {'QTWEBENGINE_CHROMIUM_FLAGS':
      '--disable-background-networking --disable-extensions '
      '--disable-component-update --disable-sync'}),
    ('组合（V8+进程数+后台）',
     {'QTWEBENGINE_CHROMIUM_FLAGS':
      '--js-flags=--max-old-space-size=64 --renderer-process-limit=1 '
      '--disable-background-networking --disable-extensions '
      '--disable-component-update --disable-sync'}),
]


def mem_of(pid: int):
    """用 Win32 GetProcessMemoryInfo 取 (WS, 提交) MB。"""
    import ctypes
    from ctypes import wintypes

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
    k32 = ctypes.WinDLL('kernel32')
    psapi = ctypes.WinDLL('psapi')
    k32.OpenProcess.restype = wintypes.HANDLE
    h = k32.OpenProcess(0x1000, False, pid)
    if not h:
        return None, None
    try:
        c = PMC()
        c.cb = ctypes.sizeof(c)
        if not psapi.GetProcessMemoryInfo(h, ctypes.byref(c), c.cb):
            return None, None
        return c.WorkingSetSize / 1048576, c.PagefileUsage / 1048576
    finally:
        k32.CloseHandle(h)


def run_case(label: str, env_extra: dict) -> dict:
    import psutil

    env = dict(os.environ)
    env.update(env_extra)
    env['PYTHONIOENCODING'] = 'utf-8'
    log = ROOT / '.cache' / f'_flags_{abs(hash(label)) % 9999}.log'
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open('w', encoding='utf-8', errors='replace') as fh:
        p = subprocess.Popen([sys.executable, 'web_entry.py'],
                             stdout=fh, stderr=subprocess.STDOUT,
                             cwd=str(ROOT), env=env)
    try:
        time.sleep(16)
        ws, commit = mem_of(p.pid)
        kids = []
        try:
            for c in psutil.Process(p.pid).children(recursive=True):
                w, cm = mem_of(c.pid)
                if w:
                    kids.append((c.name(), w, cm))
        except Exception:
            pass
        total_ws = (ws or 0) + sum(w for _, w, _ in kids)
        total_commit = (commit or 0) + sum(cm for _, _, cm in kids)
        # 页面是否正常加载
        ok = 'load_finished' not in log.read_text(encoding='utf-8', errors='replace')
        return {'label': label, 'ws': ws, 'commit': commit,
                'kids': len(kids), 'total_ws': total_ws,
                'total_commit': total_commit, 'log': log}
    finally:
        try:
            for c in psutil.Process(p.pid).children(recursive=True):
                try:
                    c.kill()
                except Exception:
                    pass
        except Exception:
            pass
        try:
            p.kill()
        except Exception:
            pass
        time.sleep(1)


def main() -> int:
    results = []
    for label, extra in CASES:
        print(f'测量「{label}」…', flush=True)
        results.append(run_case(label, extra))

    print()
    print('=' * 86)
    print('| 参数方案 | 主进程 WS | 子进程 WS | 合计 WS | 合计提交 | 子进程数 |')
    print('| --- | --- | --- | --- | --- | --- |')
    base = results[0]
    for r in results:
        kid_ws = r['total_ws'] - (r['ws'] or 0)
        print(f'| {r["label"]} | {r["ws"] or 0:.0f} MB | {kid_ws:.0f} MB '
              f'| **{r["total_ws"]:.0f} MB** | {r["total_commit"]:.0f} MB | {r["kids"]} |')

    print()
    print('与默认相比：')
    for r in results[1:]:
        dws = r['total_ws'] - base['total_ws']
        dc = r['total_commit'] - base['total_commit']
        verdict = '省' if dws < -10 else ('增' if dws > 10 else '基本持平')
        print(f'  {r["label"]:<26} WS {dws:+.0f} MB, 提交 {dc:+.0f} MB  ({verdict})')
    return 0


if __name__ == '__main__':
    sys.exit(main())
