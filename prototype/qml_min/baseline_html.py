"""HTML 版基线对照（只读，不改任何源文件）：截图 + 进程内存。

复用 tools/measure_app_processes.py 的 psutil 取法（memory_info().rss=工作集、
private=提交），进程树快照逻辑一致；截图走 Win32（EnumWindows + PrintWindow
PW_RENDERFULLCONTENT，Chromium 窗口可用）。

产物：prototype/qml_min/baseline-home.png
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import json
import os
import subprocess
import sys
import time

BASE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(BASE))          # 项目根
OUT = os.path.join(BASE, "baseline-home.png")
TITLE = "OCR 文字朗读工具"

user32 = ctypes.windll.user32
dwmapi = ctypes.windll.dwmapi
gdi32 = ctypes.windll.gdi32

PW_RENDERFULLCONTENT = 0x00000002


def find_hwnd():
    res = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)
    def cb(h, l):
        buf = ctypes.create_unicode_buffer(256)
        user32.GetWindowTextW(h, buf, 256)
        if buf.value == TITLE and user32.IsWindowVisible(h):
            # 排除悬浮麦克风等小窗：主窗口面积 > 400x300
            rc = wt.RECT()
            user32.GetWindowRect(h, ctypes.byref(rc))
            if (rc.right - rc.left) > 400 and (rc.bottom - rc.top) > 300:
                res.append(h)
        return True

    user32.EnumWindows(cb, 0)
    return res[0] if res else None


def window_rect(hwnd):
    rect = wt.RECT()
    DWMWA_EXTENDED_FRAME_BOUNDS = 9
    if dwmapi.DwmGetWindowAttribute(
            wt.HWND(hwnd), DWMWA_EXTENDED_FRAME_BOUNDS,
            ctypes.byref(rect), ctypes.sizeof(rect)) != 0:
        user32.GetWindowRect(hwnd, ctypes.byref(rect))
    return rect.left, rect.top, rect.right, rect.bottom


def print_window(hwnd, path):
    l, t, r, b = window_rect(hwnd)
    w, h = r - l, b - t
    hdc = user32.GetWindowDC(hwnd)
    mem = gdi32.CreateCompatibleDC(hdc)
    bmp = gdi32.CreateCompatibleBitmap(hdc, w, h)
    gdi32.SelectObject(mem, bmp)
    ok = user32.PrintWindow(hwnd, mem, PW_RENDERFULLCONTENT)
    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [("biSize", ctypes.c_uint32), ("biWidth", ctypes.c_int32),
                    ("biHeight", ctypes.c_int32), ("biPlanes", ctypes.c_uint16),
                    ("biBitCount", ctypes.c_uint16), ("biCompression", ctypes.c_uint32),
                    ("biSizeImage", ctypes.c_uint32), ("biXPelsPerMeter", ctypes.c_int32),
                    ("biYPelsPerMeter", ctypes.c_int32), ("biClrUsed", ctypes.c_uint32),
                    ("biClrImportant", ctypes.c_uint32)]
    class BITMAPINFO(ctypes.Structure):
        _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", ctypes.c_uint32 * 3)]
    bi = BITMAPINFO()
    bi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bi.bmiHeader.biWidth = w
    bi.bmiHeader.biHeight = -h          # top-down
    bi.bmiHeader.biPlanes = 1
    bi.bmiHeader.biBitCount = 32
    bi.bmiHeader.biCompression = 0      # BI_RGB
    buf = ctypes.create_string_buffer(w * h * 4)
    gdi32.GetDIBits(mem, bmp, 0, h, buf, ctypes.byref(bi), 0)

    # BGRA -> PNG（用 Qt）
    from PySide6.QtGui import QImage, QGuiApplication
    app = QGuiApplication.instance() or QGuiApplication(sys.argv)
    img = QImage(buf, w, h, w * 4, QImage.Format_ARGB32)
    img = img.copy()
    img.save(path)
    gdi32.DeleteObject(bmp)
    gdi32.DeleteDC(mem)
    user32.ReleaseDC(hwnd, hdc)
    return ok, (w, h)


def snapshot(pid):
    import psutil
    parent = psutil.Process(pid)
    rows = []
    for p in [parent] + parent.children(recursive=True):
        try:
            info = p.memory_info()
            rows.append({
                "pid": p.pid,
                "name": p.name(),
                "ws_mb": info.rss / 1048576.0,
                "commit_mb": getattr(info, "private", info.rss) / 1048576.0,
            })
        except Exception:
            continue
    return rows


def main():
    log = os.path.join(BASE, "_baseline-boot.log")
    with open(log, "w", encoding="utf-8", errors="replace") as fh:
        proc = subprocess.Popen([sys.executable, "web_entry.py"],
                                stdout=fh, stderr=subprocess.STDOUT, cwd=ROOT)

    hwnd = None
    for _ in range(60):
        time.sleep(1)
        hwnd = find_hwnd()
        if hwnd:
            break
    if not hwnd:
        print(json.dumps({"ok": False, "reason": "10s 内没找到主窗口"}, ensure_ascii=False))
        proc.kill()
        return 1

    time.sleep(6)           # 等 Chromium 完成渲染（对齐 §15.6 的 2.1s + 余量）
    ok, size = print_window(hwnd, OUT)
    rows = snapshot(proc.pid)
    total_ws = sum(r["ws_mb"] for r in rows)
    total_commit = sum(r["commit_mb"] for r in rows)

    try:
        for c in __import__("psutil").Process(proc.pid).children(recursive=True):
            try:
                c.kill()
            except Exception:
                pass
        proc.kill()
        proc.wait(timeout=10)
    except Exception:
        pass

    payload = json.dumps(out, ensure_ascii=False, indent=2)
    with open(os.path.join(BASE, "baseline-result.json"), "wb") as fh:
        fh.write(payload.encode("utf-8"))
    print(payload)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
