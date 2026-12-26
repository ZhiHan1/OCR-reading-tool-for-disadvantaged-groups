"""Win11 QML 原型的测量脚本（启动耗时 / 内存 / 子进程 / Mica / 截图）。

父进程负责跑 3 次独立子进程（每次都是真正的冷启动），子进程测完写一个 JSON，
父进程汇总中位数并写 prototype/qml_win11/probe-result.json。

用法：
    py -3.14 prototype/qml_win11/probe.py

口径与 prototype/qml_min/probe.py 完全一致，只有三处不同：
- 截图用 PrintWindow(PW_RENDERFULLCONTENT) 按窗口 HWND 抓（不是抓全屏再裁剪），
  只有这样才能把 DWM 的 Mica 背景一起带出来（win32 抓窗口位图会漏掉 DWM 合成层，
  但 disable 重定向表面后 PrintWindow 返回的就是合成后的整窗）。
- 额外回读 DWMWA_SYSTEMBACKDROP_TYPE（38），Mica 生效时应为 2。
- 额外统计 QML 行数（qml_line_count）。
"""
from __future__ import annotations

import ctypes
import json
import os
import statistics
import subprocess
import sys
import time
from ctypes import wintypes

T0 = time.perf_counter()          # 子进程里模块导入的起点（仅供参考）

BASE = os.path.dirname(os.path.abspath(__file__))
RESULT_PATH = os.path.join(BASE, "probe-result.json")
RUNS = 3
SETTLE_MS = 700                   # 首帧后等布局稳定再量内存/截图

DWMWA_EXTENDED_FRAME_BOUNDS = 9
DWMWA_SYSTEMBACKDROP_TYPE = 38

user32 = ctypes.windll.user32
dwm = ctypes.windll.dwmapi
gdi32 = ctypes.windll.gdi32


# ============================================================
# 通用测量
# ============================================================
def _color_count(path, step=3):
    from PySide6.QtGui import QImage
    img = QImage(path)
    if img.isNull():
        return 0, [0, 0]
    colors = set()
    for y in range(0, img.height(), step):
        for x in range(0, img.width(), step):
            colors.add(img.pixel(x, y))
    return len(colors), [img.width(), img.height()]


def _mem():
    import psutil
    p = psutil.Process(os.getpid())
    info = p.memory_info()
    return {
        "ws_mb": info.rss / 1048576.0,
        "commit_mb": getattr(info, "private", info.rss) / 1048576.0,
    }


def _children():
    import psutil
    try:
        p = psutil.Process(os.getpid())
        kids = p.children(recursive=True)
    except Exception:
        return []
    out = []
    for c in kids:
        try:
            info = c.memory_info()
            out.append({
                "pid": c.pid,
                "name": c.name(),
                "ws_mb": round(info.rss / 1048576.0, 1),
                "commit_mb": round(getattr(info, "private", info.rss) / 1048576.0, 1),
            })
        except Exception:
            continue
    return out


def _pump(app, ms):
    from PySide6.QtCore import QEventLoop
    end = time.perf_counter() + ms / 1000.0
    while time.perf_counter() < end:
        app.processEvents(QEventLoop.AllEvents, 20)
        time.sleep(0.005)


class _BIH(ctypes.Structure):
    _fields_ = [("biSize", ctypes.c_uint32), ("biWidth", ctypes.c_int32), ("biHeight", ctypes.c_int32),
                ("biPlanes", ctypes.c_uint16), ("biBitCount", ctypes.c_uint16),
                ("biCompression", ctypes.c_uint32), ("biSizeImage", ctypes.c_uint32),
                ("biXPelsPerMeter", ctypes.c_int32), ("biYPelsPerMeter", ctypes.c_int32),
                ("biClrUsed", ctypes.c_uint32), ("biClrImportant", ctypes.c_uint32)]


class _BI(ctypes.Structure):
    _fields_ = [("bmiHeader", _BIH), ("bmiColors", ctypes.c_uint32 * 3)]


def _print_window(hwnd, path):
    """按 HWND PrintWindow(PW_RENDERFULLCONTENT) 抓整窗（含标题栏与 Mica 合成结果）。"""
    rc = wintypes.RECT()
    if dwm.DwmGetWindowAttribute(wintypes.HWND(hwnd), DWMWA_EXTENDED_FRAME_BOUNDS,
                                 ctypes.byref(rc), ctypes.sizeof(rc)) != 0:
        user32.GetWindowRect(hwnd, ctypes.byref(rc))
    w, h = rc.right - rc.left, rc.bottom - rc.top
    hdc = user32.GetWindowDC(hwnd)
    mem = gdi32.CreateCompatibleDC(hdc)
    bmp = gdi32.CreateCompatibleBitmap(hdc, w, h)
    gdi32.SelectObject(mem, bmp)
    ok = user32.PrintWindow(hwnd, mem, 2)   # PW_RENDERFULLCONTENT

    bi = _BI()
    bi.bmiHeader.biSize = ctypes.sizeof(_BIH)
    bi.bmiHeader.biWidth = w
    bi.bmiHeader.biHeight = -h
    bi.bmiHeader.biPlanes = 1
    bi.bmiHeader.biBitCount = 32
    buf = ctypes.create_string_buffer(w * h * 4)
    gdi32.GetDIBits(mem, bmp, 0, h, buf, ctypes.byref(bi), 0)

    from PySide6.QtGui import QImage
    img = QImage(buf, w, h, w * 4, QImage.Format_ARGB32).copy()
    img.save(path)
    gdi32.DeleteObject(bmp)
    gdi32.DeleteDC(mem)
    user32.ReleaseDC(hwnd, hdc)
    return ok, [img.width(), img.height()]


def _mica_readback(hwnd):
    out = ctypes.c_int(-1)
    hr = dwm.DwmGetWindowAttribute(wintypes.HWND(hwnd), DWMWA_SYSTEMBACKDROP_TYPE,
                                   ctypes.byref(out), ctypes.sizeof(out))
    return out.value if hr == 0 else None


def _qml_line_count():
    total = 0
    qdir = os.path.join(BASE, "qml")
    for name in sorted(os.listdir(qdir)):
        if name.endswith(".qml") or name == "qmldir":
            with open(os.path.join(qdir, name), encoding="utf-8") as fh:
                total += len(fh.read().splitlines())
    for name in ("main.py",):
        with open(os.path.join(BASE, name), encoding="utf-8") as fh:
            total += len(fh.read().splitlines())
    return total


# ============================================================
# 子进程：真跑一次 QML 窗口
# ============================================================
def run_child(out_path):
    """在独立进程里量一次，结果写 out_path。"""
    from PySide6.QtGui import QGuiApplication

    sys.path.insert(0, BASE)
    from main import load_window, make_app   # noqa: E402

    module_t0 = T0

    app = make_app()
    app_ready = time.perf_counter()

    t_load0 = time.perf_counter()
    engine, win = load_window()
    engine_load_ms = (time.perf_counter() - t_load0) * 1000.0

    state = {"first_frame": None}

    def on_swapped():
        if state["first_frame"] is None:
            state["first_frame"] = time.perf_counter()

    win.frameSwapped.connect(on_swapped)

    # 泵事件直到第一帧出现
    from PySide6.QtCore import QEventLoop
    deadline = time.perf_counter() + 6.0
    while state["first_frame"] is None and time.perf_counter() < deadline:
        app.processEvents(QEventLoop.AllEvents, 30)
        time.sleep(0.003)

    _pump(app, SETTLE_MS)

    mem = _mem()
    kids = _children()

    hwnd = int(win.winId())
    mica = _mica_readback(hwnd)

    shot_home = os.path.join(BASE, "_shot-home-%d.png" % os.getpid())
    ok1, home_size = _print_window(hwnd, shot_home)
    home_colors, _ = _color_count(shot_home)

    # 切到 设置 · 主题
    win.setProperty("page", "settings")
    win.setProperty("settingsTab", "theme")
    _pump(app, 450)

    shot_theme = os.path.join(BASE, "_shot-theme-%d.png" % os.getpid())
    ok2, theme_size = _print_window(hwnd, shot_theme)
    theme_colors, _ = _color_count(shot_theme)

    # 切到浅色模式：两张页面再各抓一张（用户要求深浅都要验证）
    win.setProperty("page", "home")
    win.setProperty("settingsTab", "theme")
    win.setThemeDark(False)
    _pump(app, 600)
    shot_home_light = os.path.join(BASE, "_shot-home-light-%d.png" % os.getpid())
    ok3, home_light_size = _print_window(hwnd, shot_home_light)
    home_light_colors, _ = _color_count(shot_home_light)

    win.setProperty("page", "settings")
    win.setProperty("settingsTab", "theme")
    _pump(app, 450)
    shot_theme_light = os.path.join(BASE, "_shot-theme-light-%d.png" % os.getpid())
    ok4, theme_light_size = _print_window(hwnd, shot_theme_light)
    theme_light_colors, _ = _color_count(shot_theme_light)

    dpr = win.devicePixelRatio() if hasattr(win, "devicePixelRatio") else 1.0

    payload = {
        "ok": True,
        "module_t0": module_t0,
        "app_ready": app_ready,
        "first_frame": state["first_frame"],
        "engine_load_ms": engine_load_ms,
        "ws_mb": mem["ws_mb"],
        "commit_mb": mem["commit_mb"],
        "children": kids,
        "window": [win.width(), win.height()],
        "dpr": dpr,
        "mica_readback": mica,
        "printwindow_ok": [bool(ok1), bool(ok2), bool(ok3), bool(ok4)],
        "shot_home": {"path": shot_home, "colors": home_colors, "size": home_size},
        "shot_theme": {"path": shot_theme, "colors": theme_colors, "size": theme_size},
        "shot_home_light": {"path": shot_home_light, "colors": home_light_colors, "size": home_light_size},
        "shot_theme_light": {"path": shot_theme_light, "colors": theme_light_colors, "size": theme_light_size},
        "qml_line_count": _qml_line_count(),
    }
    payload = json.dumps(payload, ensure_ascii=False)
    with open(out_path, "wb") as fh:
        fh.write(payload.encode("utf-8"))
    return 0


# ============================================================
# 父进程：跑 3 次 + 汇总
# ============================================================
def _qt_env():
    from PySide6 import __version__ as pyside_version
    from PySide6.QtCore import qVersion
    import PySide6
    return {
        "pyside6": pyside_version,
        "qt": qVersion(),
        "python": sys.version.split()[0],
        "pyside_path": os.path.dirname(PySide6.__file__),
    }


def main():
    runs = []
    errors = []

    for i in range(RUNS):
        out_path = os.path.join(BASE, "_run-%d.json" % i)
        t_spawn = time.perf_counter()
        proc = subprocess.run(
            [sys.executable, os.path.abspath(__file__), "--child", out_path],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        if proc.returncode != 0 or not os.path.exists(out_path):
            errors.append({
                "run": i + 1,
                "returncode": proc.returncode,
                "stdout": proc.stdout[-2000:],
                "stderr": proc.stderr[-4000:],
            })
            continue

        with open(out_path, encoding="utf-8") as fh:
            child = json.load(fh)

        run = {
            "run": i + 1,
            "process_start_ms": (child["app_ready"] - t_spawn) * 1000.0,
            "engine_load_ms": child["engine_load_ms"],
            "first_frame_ms": ((child["first_frame"] - t_spawn) * 1000.0
                               if child["first_frame"] else None),
            "gui_ws_mb": child["ws_mb"],
            "gui_commit_mb": child["commit_mb"],
            "child_procs": child["children"],
            "window": child["window"],
            "dpr": child["dpr"],
            "mica_readback": child["mica_readback"],
            "printwindow_ok": child["printwindow_ok"],
            "shot_home": child["shot_home"],
            "shot_theme": child["shot_theme"],
            "shot_home_light": child["shot_home_light"],
            "shot_theme_light": child["shot_theme_light"],
            "qml_line_count": child["qml_line_count"],
        }
        runs.append(run)

        # 第一次的截图留成正式产物（深浅各两张）
        if len(runs) == 1:
            import shutil
            shutil.copyfile(child["shot_home"]["path"], os.path.join(BASE, "shot-home.png"))
            shutil.copyfile(child["shot_theme"]["path"], os.path.join(BASE, "shot-theme.png"))
            shutil.copyfile(child["shot_home_light"]["path"], os.path.join(BASE, "shot-home-light.png"))
            shutil.copyfile(child["shot_theme_light"]["path"], os.path.join(BASE, "shot-theme-light.png"))
            run["shot_home"]["saved_as"] = "shot-home.png"
            run["shot_theme"]["saved_as"] = "shot-theme.png"
            run["shot_home_light"]["saved_as"] = "shot-home-light.png"
            run["shot_theme_light"]["saved_as"] = "shot-theme-light.png"

    def med(key):
        vals = [r[key] for r in runs if r.get(key) is not None]
        return round(statistics.median(vals), 1) if vals else None

    result = {
        "env": _qt_env(),
        "config": {
            "window": "1100x680（Main.qml，与 qt_web/main.py 的 desired_w/h 一致）",
            "minimum": "860x560",
            "runs": RUNS,
            "settle_ms": SETTLE_MS,
            "backdrop": "DWMWA_SYSTEMBACKDROP_TYPE=2（Mica），QT_QPA_DISABLE_REDIRECTION_SURFACE=1",
            "style": "FluentWinUI3",
        },
        "runs": runs,
        "median": {
            "process_start_ms": med("process_start_ms"),
            "engine_load_ms": med("engine_load_ms"),
            "first_frame_ms": med("first_frame_ms"),
            "gui_ws_mb": med("gui_ws_mb"),
            "gui_commit_mb": med("gui_commit_mb"),
            "child_proc_count": statistics.median([len(r["child_procs"]) for r in runs]) if runs else None,
            "mica_readback": med("mica_readback"),
            "qml_line_count": runs[0]["qml_line_count"] if runs else None,
        },
        "errors": errors,
    }

    payload = json.dumps(result, ensure_ascii=False, indent=2)
    with open(RESULT_PATH, "wb") as fh:
        fh.write(payload.encode("utf-8"))

    # 清理中间产物
    for name in os.listdir(BASE):
        if name.startswith("_run-") or name.startswith("_shot-"):
            os.remove(os.path.join(BASE, name))

    print(payload)
    return 0 if runs else 1


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "--child":
        sys.exit(run_child(sys.argv[2]))
    sys.exit(main())
