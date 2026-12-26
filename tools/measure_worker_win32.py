"""用 Win32 口径测 voice worker 的真实 WS / 提交（KB-PERF-018）。

**为什么要测**：之前用 `psutil.memory_info().private` 得出「810 MB」是错的——
KB-PERF-007 已记录 psutil 7.x 上 `private` 等于 `vms`（虚拟地址空间）。
这里改用与 `tools/mem_report.py` 相同的 Win32 `GetProcessMemoryInfo`。
"""
from __future__ import annotations

import ctypes
import io
import json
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
        return {'ws': c.WorkingSetSize / 1048576,
                'commit': c.PagefileUsage / 1048576,
                'peak_ws': c.PeakWorkingSetSize / 1048576}
    finally:
        k32.CloseHandle(h)


WRAPPER = r'''
import sys
root = {root!r}
sys.path.insert(0, root)
import core.config_manager as cm
_o = cm.reload_config
def _p():
    c = _o(); c.set("asr", "backend_engine", value={engine!r}); return c
cm.reload_config = _p
import qt_web.voice_pipeline as vp
vp.reload_config = _p
from qt_web.voice_worker import main
main()
'''


def measure(engine: str, skip_load: bool = False) -> dict:
    wpath = ROOT / '.cache' / f'_w_{engine}_{int(skip_load)}.py'
    wpath.parent.mkdir(parents=True, exist_ok=True)
    wpath.write_text(WRAPPER.format(root=str(ROOT), engine=engine), encoding='utf-8')

    p = subprocess.Popen([sys.executable, '-u', str(wpath)],
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.DEVNULL, cwd=str(ROOT),
                         text=True, encoding='utf-8', errors='replace')
    try:
        time.sleep(1.2)
        idle = mem_of(p.pid)
        loaded = None
        if not skip_load:
            model = {'id': 'paraformer_large', 'name': 'Paraformer-Large',
                     'path': str(ROOT / '模型' / '语音' / 'paraformer-large')}
            p.stdin.write(json.dumps({'command': 'load', 'session': 1, 'model': model},
                                     ensure_ascii=False) + '\n')
            p.stdin.flush()
            t0 = time.perf_counter()
            while time.perf_counter() - t0 < 90:
                line = p.stdout.readline()
                if not line:
                    break
                if line.strip().startswith('{') and '"model"' in line:
                    break
            time.sleep(1.0)
            loaded = mem_of(p.pid)
            # 发 release，看能降多少
            p.stdin.write(json.dumps({'command': 'release', 'session': 1}) + '\n')
            p.stdin.flush()
            time.sleep(1.5)
            released = mem_of(p.pid)
        else:
            released = None
        return {'idle': idle, 'loaded': loaded, 'released': released}
    finally:
        try:
            p.kill()
        except Exception:
            pass


def fmt(d):
    if not d:
        return '—'
    return f'{d["ws"]:.0f} / {d["commit"]:.0f}'


def main() -> int:
    print('=' * 84)
    print('voice worker 真实内存（WS / 提交，Win32 GetProcessMemoryInfo）')
    print('=' * 84)
    print(f'{"引擎":<18} {"刚启动":>14} {"模型已加载":>14} {"release 后":>14}')
    print('-' * 84)
    for engine, label in (('sensevoice', 'SenseVoice'),
                          ('paraformer_onnx', 'Paraformer-ONNX'),
                          ('funasr', 'Paraformer+PyTorch')):
        r = measure(engine)
        print(f'{label:<18} {fmt(r["idle"]):>14} {fmt(r["loaded"]):>14} '
              f'{fmt(r["released"]):>14}')

    print()
    print('格式：工作集 WS MB / 提交 MB')
    print()
    print('对照：应用自身（主进程 + 渲染进程）实测 389 MB WS / 464 MB 提交')
    return 0


if __name__ == '__main__':
    sys.exit(main())
