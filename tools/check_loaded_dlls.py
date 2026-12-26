"""列出主进程加载的大体积 DLL，确认「其他东西」是什么（KB-PERF-018）。

KB-PERF-007 记录：默认 D3D11/NVIDIA 渲染下，主进程里
**NVIDIA 驱动 DLL 占 232.7 MB**。本脚本在真实运行的应用上核对这一点。
"""
from __future__ import annotations

import ctypes
import io
import subprocess
import sys
import time
from ctypes import wintypes
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

PROCESS_QUERY_INFORMATION = 0x0400
PROCESS_VM_READ = 0x0010
LIST_MODULES_ALL = 0x03


class MODULEINFO(ctypes.Structure):
    _fields_ = [
        ('lpBaseOfDll', ctypes.c_void_p),
        ('SizeOfImage', wintypes.DWORD),
        ('EntryPoint', ctypes.c_void_p),
    ]


def modules_of(pid: int) -> list[tuple[int, str]]:
    k32 = ctypes.WinDLL('kernel32', use_last_error=True)
    psapi = ctypes.WinDLL('psapi', use_last_error=True)
    k32.OpenProcess.restype = wintypes.HANDLE
    # 显式声明签名：HMODULE 在 64 位下是 8 字节，
    # 不声明时会按 int 处理，导致 "int too long to convert"。
    psapi.EnumProcessModulesEx.argtypes = [
        wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD), wintypes.DWORD]
    psapi.GetModuleBaseNameW.argtypes = [
        wintypes.HANDLE, ctypes.c_void_p, ctypes.c_wchar_p, wintypes.DWORD]
    psapi.GetModuleInformation.argtypes = [
        wintypes.HANDLE, ctypes.c_void_p, ctypes.POINTER(MODULEINFO), wintypes.DWORD]

    h = k32.OpenProcess(PROCESS_QUERY_INFORMATION | PROCESS_VM_READ, False, pid)
    if not h:
        return []
    out = []
    try:
        needed = wintypes.DWORD()
        psapi.EnumProcessModulesEx(h, None, 0, ctypes.byref(needed), LIST_MODULES_ALL)
        count = needed.value // ctypes.sizeof(ctypes.c_void_p)
        if count <= 0:
            return []
        arr = (ctypes.c_void_p * count)()
        if not psapi.EnumProcessModulesEx(h, arr, ctypes.sizeof(arr),
                                          ctypes.byref(needed), LIST_MODULES_ALL):
            return []
        for i in range(needed.value // ctypes.sizeof(ctypes.c_void_p)):
            hmod = arr[i]
            buf = ctypes.create_unicode_buffer(1024)
            if not psapi.GetModuleBaseNameW(h, hmod, buf, 1024):
                continue
            info = MODULEINFO()
            size = 0
            if psapi.GetModuleInformation(h, hmod, ctypes.byref(info),
                                          ctypes.sizeof(info)):
                size = info.SizeOfImage
            out.append((size, buf.value))
    finally:
        k32.CloseHandle(h)
    return out


def main() -> int:
    log = ROOT / '.cache' / '_dll_boot.log'
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open('w', encoding='utf-8', errors='replace') as fh:
        app = subprocess.Popen([sys.executable, 'web_entry.py'],
                               stdout=fh, stderr=subprocess.STDOUT, cwd=str(ROOT))
    try:
        time.sleep(15)
        mods = modules_of(app.pid)
        if not mods:
            print('无法枚举模块（可能需要更高权限）')
            return 1

        total = sum(s for s, _ in mods)
        mods.sort(reverse=True)

        print('=' * 78)
        print(f'主进程加载的模块：共 {len(mods)} 个，映像合计 {total / 1048576:.0f} MB')
        print('=' * 78)
        print('体积最大的 20 个：')
        for size, name in mods[:20]:
            print(f'  {size / 1048576:7.1f} MB  {name}')

        print()
        groups = {
            'NVIDIA 驱动': lambda n: n.lower().startswith(('nv', 'nvcuda', 'nvgpu',
                                                           'd3dcompiler', 'detoured')),
            'Qt / PySide6': lambda n: n.lower().startswith('qt6'),
            'Windows 系统': lambda n: n.lower().startswith(('kernel', 'ntdll', 'user32',
                                                            'gdi', 'msvcrt', 'ucrtbase',
                                                            'api-ms', 'sechost', 'advapi',
                                                            'combase', 'ole32', 'shell32',
                                                            'rpcrt4', 'ws2_32', 'winmm',
                                                            'dbghelp', 'd3d', 'dxgi',
                                                            'opengl', 'vcruntime')),
        }
        print('按来源归类（映像大小）：')
        seen = set()
        for label, pred in groups.items():
            picked = [(s, n) for s, n in mods if pred(n)]
            if not picked:
                continue
            sub = sum(s for s, _ in picked)
            seen.update(n for _, n in picked)
            print(f'  {label:<14} {sub / 1048576:7.1f} MB  ({len(picked)} 个)')
            if label == 'NVIDIA 驱动':
                for s, n in sorted(picked, reverse=True)[:6]:
                    print(f'      {s / 1048576:7.1f} MB  {n}')
        other = [(s, n) for s, n in mods if n not in seen]
        sub = sum(s for s, _ in other)
        print(f'  {"其它":<14} {sub / 1048576:7.1f} MB  ({len(other)} 个)')

        nv = sum(s for s, n in mods if groups['NVIDIA 驱动'](n))
        print()
        print(f'NVIDIA 相关映像合计: {nv / 1048576:.0f} MB')
        print('（KB-PERF-007 记录为 232.7 MB，可与本次对照）')
    finally:
        try:
            import psutil
            for c in psutil.Process(app.pid).children(recursive=True):
                try:
                    c.kill()
                except Exception:
                    pass
        except Exception:
            pass
        try:
            app.kill()
        except Exception:
            pass
    return 0


if __name__ == '__main__':
    sys.exit(main())
