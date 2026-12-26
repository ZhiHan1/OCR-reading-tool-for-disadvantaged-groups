"""QML 最小原型的测量脚本（启动耗时 / 内存 / 子进程 / 截图）。

父进程负责跑 3 次独立子进程（每次都是真正的冷启动），子进程测完写一个 JSON，
父进程汇总中位数并写 prototype/qml_min/probe-result.json。

用法：
    py -3.14 prototype/qml_min/probe.py

设计要点：
- `process_start_ms`：父进程 Popen 之前的 perf_counter 与子进程 `QGuiApplication`
  构造完成的 perf_counter 相减。Windows 上 perf_counter 走 QPC，是系统级单调时钟，
  跨进程共享同一基准，所以这个差值是真实的「进程创建 → 应用对象就绪」。
- `first_frame_ms`：监听 QQuickWindow.frameSwapped 第一次触发，同样按上面的基准换算。
- 内存：psutil.Process().memory_info()，rss = 工作集（WS），private = 提交（PrivateUsage），
  与 tools/measure_app_processes.py 用的是同一套 API。
"""
from __future__ import annotations

import json
import os
import statistics
import subprocess
import sys
import time

T0 = time.perf_counter()          # 子进程里模块导入的起点（仅供参考）

BASE = os.path.dirname(os.path.abspath(__file__))
RESULT_PATH = os.path.join(BASE, "probe-result.json")
RUNS = 3
SETTLE_MS = 700                   # 首帧后等布局稳定再量内存/截图


# ============================================================
# 子进程：真跑一次 QML 窗口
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


def run_child(out_path):
    """在独立进程里量一次，结果写 out_path。"""
    from PySide6.QtCore import Qt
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

    shot_home = os.path.join(BASE, "_shot-home-%d.png" % os.getpid())
    img = win.grabWindow()
    img.save(shot_home)
    home_colors, home_size = _color_count(shot_home)

    # 切到 设置 · 主题
    win.setProperty("page", "settings")
    _pump(app, 450)

    shot_theme = os.path.join(BASE, "_shot-theme-%d.png" % os.getpid())
    img2 = win.grabWindow()
    img2.save(shot_theme)
    theme_colors, theme_size = _color_count(shot_theme)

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
        "shot_home": {"path": shot_home, "colors": home_colors, "size": home_size},
        "shot_theme": {"path": shot_theme, "colors": theme_colors, "size": theme_size},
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
            "shot_home": child["shot_home"],
            "shot_theme": child["shot_theme"],
        }
        runs.append(run)

        # 第一次的截图留成正式产物
        if len(runs) == 1:
            import shutil
            shutil.copyfile(child["shot_home"]["path"], os.path.join(BASE, "shot-home.png"))
            shutil.copyfile(child["shot_theme"]["path"], os.path.join(BASE, "shot-theme.png"))
            run["shot_home"]["saved_as"] = "shot-home.png"
            run["shot_theme"]["saved_as"] = "shot-theme.png"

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
            "frost": "ShaderEffectSource + MultiEffect(blurMax=64, blur=0.34 ≈ 22px)",
        },
        "runs": runs,
        "median": {
            "process_start_ms": med("process_start_ms"),
            "engine_load_ms": med("engine_load_ms"),
            "first_frame_ms": med("first_frame_ms"),
            "gui_ws_mb": med("gui_ws_mb"),
            "gui_commit_mb": med("gui_commit_mb"),
            "child_proc_count": statistics.median([len(r["child_procs"]) for r in runs]) if runs else None,
        },
        "errors": errors,
    }

    payload = json.dumps(result, ensure_ascii=False, indent=2)
    with open(RESULT_PATH, "wb") as fh:
        fh.write(payload.encode("utf-8"))

    print(payload)
    return 0 if runs else 1


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "--child":
        sys.exit(run_child(sys.argv[2]))
    sys.exit(main())
