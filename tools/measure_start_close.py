"""S5/Q5（KB-PERF-043）：启动总耗时与关闭链实测（真实窗口，隐藏不显示）。

测量口径
--------
启动（子进程内，`T0` 在脚本第一行）：
  - `import_main_ms`        `from qt_web.main import WebMainWindow` 之前的所有 import
  - `window_init_ms`        `WebMainWindow()` 构造
  - `show_ms`               `win.show()`
  - `load_finished_ms`      进程启动 → `view.loadFinished(True)`
  - `frontend_ready_ms`     进程启动 → `window.APP.nav` 就绪（QWebChannel 打通）
  - `first_push_ms`         进程启动 → 第一次 `WebApi._push`（后端→前端首个推送）

关闭（同一进程，前端就绪后调 `win._on_quit()`）：
  - `close_total_ms`        `_on_quit()` 墙钟（到 `os._exit` 前一刻）
  - `close_steps_ms`         各步耗时（含并行三段的各自耗时）

用法：`py -3.14 tools/measure_start_close.py [--runs N] [--child]`
父进程负责串行跑子进程（默认 2 次）、汇总并写 `.cache/start_close_measure.json`。
`config.yaml` 会在关闭时被 `config.save()` 重写，父进程在每次子进程结束后按字节还原。
"""
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "config.yaml"
CACHE = ROOT / ".cache"
MARKER = "__MEASURE__"


def _child() -> int:
    t0 = time.perf_counter()
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    sys.path.insert(0, str(ROOT))
    os.chdir(ROOT)

    from utils.env_limits import apply_runtime_limits

    apply_runtime_limits()
    from qt_web.bootstrap import initialize

    initialize()

    from PySide6.QtWidgets import QApplication

    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    import_ms = round((time.perf_counter() - t0) * 1000, 1)

    from qt_web.api import WebApi

    first_push = {}
    real_push = WebApi._push

    def _push_probe(self, msg):
        if "t" not in first_push:
            first_push["t"] = round((time.perf_counter() - t0) * 1000, 1)
            first_push["type"] = (msg or {}).get("type")
        return real_push(self, msg)

    WebApi._push = _push_probe

    from qt_web.main import WebMainWindow

    result = {"import_main_ms": import_ms}

    t = time.perf_counter()
    win = WebMainWindow()
    result["window_init_ms"] = round((time.perf_counter() - t) * 1000, 1)

    loaded = {}
    win.view.loadFinished.connect(lambda ok: loaded.setdefault("ok", bool(ok)))

    t = time.perf_counter()
    win.show()
    result["show_ms"] = round((time.perf_counter() - t) * 1000, 1)

    def pump_until(predicate, timeout):
        deadline = time.time() + timeout
        while time.time() < deadline:
            app.processEvents()
            if predicate():
                return True
            time.sleep(0.01)
        app.processEvents()
        return predicate()

    if not pump_until(lambda: "ok" in loaded, 60.0):
        result["error"] = "loadFinished timeout"
        print(MARKER + json.dumps(result, ensure_ascii=False), flush=True)
        os._exit(1)
    result["load_finished_ms"] = round((time.perf_counter() - t0) * 1000, 1)
    result["load_ok"] = loaded["ok"]

    ready = {}
    JS = ("JSON.stringify({nav:!!(window.APP&&window.APP.nav),"
          "content:!!document.querySelector('#content')})")

    def frontend_ready():
        box = {}

        def cb(value):
            box["v"] = value

        win.view.page().runJavaScript(JS, 0, cb)
        deadline = time.time() + 5
        while "v" not in box and time.time() < deadline:
            app.processEvents()
            time.sleep(0.01)
        try:
            got = json.loads(box.get("v") or "{}")
        except Exception:
            got = {}
        ready.update(got)
        return bool(got.get("nav"))

    if not pump_until(frontend_ready, 30.0):
        result["error"] = "frontend not ready"
        print(MARKER + json.dumps(result, ensure_ascii=False), flush=True)
        os._exit(1)
    result["frontend_ready_ms"] = round((time.perf_counter() - t0) * 1000, 1)
    # 再转一轮事件循环，让定时推送（_later(0,…)）先落地
    pump_until(lambda: False, 0.4)
    result["first_push_ms"] = first_push.get("t")
    result["first_push_type"] = first_push.get("type")

    # ---- 关闭链 ----
    steps = {}

    def timed(obj, name, label=None):
        fn = getattr(obj, name)
        key = label or name

        def wrapper(*args, **kwargs):
            begin = time.perf_counter()
            try:
                return fn(*args, **kwargs)
            finally:
                steps[key] = round((time.perf_counter() - begin) * 1000, 2)

        setattr(obj, name, wrapper)

    timed(win.voice, "close", "voice.close")
    timed(win.config, "save", "config.save")
    timed(win, "pause_hotkeys", "pause_hotkeys")
    timed(win.hotkey_engine, "stop", "hotkey_engine.stop")
    timed(win.voice_float, "stop_topmost_guard", "stop_topmost_guard")
    timed(win.translation_manager, "stop_worker", "stop_worker")
    timed(win.app, "shutdown", "app.shutdown")
    timed(win.tray, "stop", "tray.stop")

    real_exit = os._exit
    close_start = {}

    def _fake_exit(code):
        result["close_total_ms"] = round(
            (time.perf_counter() - close_start["t"]) * 1000, 2)
        result["close_steps_ms"] = dict(steps)
        result["close_exit_code"] = code
        print(MARKER + json.dumps(result, ensure_ascii=False), flush=True)
        real_exit(code)

    os._exit = _fake_exit
    close_start["t"] = time.perf_counter()
    win._on_quit()
    return 0


def _parent(runs: int) -> int:
    backup = CONFIG.read_bytes() if CONFIG.exists() else None
    samples = []
    for index in range(runs):
        proc = subprocess.run(
            [sys.executable, str(Path(__file__).resolve()), "--child"],
            cwd=str(ROOT), capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=300,
        )
        line = next((ln for ln in proc.stdout.splitlines()
                     if ln.startswith(MARKER)), None)
        if line is None:
            print(f"run {index + 1}: 未拿到测量结果", file=sys.stderr)
            print((proc.stdout or "")[-2000:], file=sys.stderr)
            print((proc.stderr or "")[-2000:], file=sys.stderr)
            samples.append({"error": f"no marker (exit {proc.returncode})"})
        else:
            samples.append(json.loads(line[len(MARKER):]))
        if backup is not None and CONFIG.read_bytes() != backup:
            CONFIG.write_bytes(backup)

    keys = ("import_main_ms", "window_init_ms", "show_ms", "load_finished_ms",
            "frontend_ready_ms", "first_push_ms", "close_total_ms")
    summary = {key: [s.get(key) for s in samples] for key in keys}
    summary["close_steps_ms"] = [s.get("close_steps_ms") for s in samples]
    summary["samples"] = samples
    CACHE.mkdir(exist_ok=True)
    (CACHE / "start_close_measure.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    print("| 测量项 | 样本（ms） |")
    print("| --- | --- |")
    for key in keys:
        print(f"| {key} | {summary[key]} |")
    for index, sample in enumerate(summary["close_steps_ms"], 1):
        print(f"| close_steps_ms #{index} | {sample} |")
    print(f"\n原始结果：.cache/start_close_measure.json")
    if backup is not None:
        print(f"config.yaml restored: {CONFIG.read_bytes() == backup}")
    return 0


if __name__ == "__main__":
    if "--child" in sys.argv:
        shutil.rmtree(ROOT / "qt_web" / "__pycache__", ignore_errors=True)
        sys.exit(_child())
    count = 2
    if "--runs" in sys.argv:
        count = max(1, int(sys.argv[sys.argv.index("--runs") + 1]))
    sys.exit(_parent(count))
