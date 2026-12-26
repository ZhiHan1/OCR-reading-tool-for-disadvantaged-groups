"""测量：S2 钩子就绪耗时 / Q1 钩子停止耗时 / Q3 翻译 worker 停止耗时 / Q4 托盘停止耗时。

只读运行（真实 Win32 钩子、真实线程），不改任何源文件，结果写 .cache/close_measure.json。
"""
import ctypes
import json
import os
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

from qt_web.hotkey_engine import HotkeyEngine  # noqa: E402

out = {}

# ---- S2: _install_hook ready.wait 真实耗时 ---------------------------------
ready_events = []
orig_wait = threading.Event.wait


class _ProbeEngine(HotkeyEngine):
    def __init__(self):
        pass


def measure_hook():
    from ctypes import wintypes

    engine = _ProbeEngine()
    engine._stopping = False
    engine._hook_thread = None
    engine._hook_thread_id = 0
    engine._hook = None
    engine._hook_proc = None
    engine._timer = None
    t0 = time.perf_counter()
    engine._install_hook()
    init_ms = (time.perf_counter() - t0) * 1000
    # 等钩子就绪（_install_hook 内部就 wait 了，这里测的是总耗时）
    t1 = time.perf_counter()
    engine._stop_hook()
    stop_ms = (time.perf_counter() - t1) * 1000
    return {"install_ms": round(init_ms, 2), "stop_ms": round(stop_ms, 2),
            "hook_installed": engine._hook_thread is None}


try:
    samples = [measure_hook() for _ in range(3)]
    out["S2_hook_install_ms"] = [s["install_ms"] for s in samples]
    out["Q1_hook_stop_ms"] = [s["stop_ms"] for s in samples]
except Exception as e:  # noqa: BLE001
    out["hook_error"] = repr(e)

# ---- Q3/Q4b: stop_worker 唤醒耗时 ------------------------------------------
try:
    from controllers.translation_manager import TranslationManager

    class _Cfg:
        def get(self, *a, **k):
            return k.get("default")

    tm = TranslationManager(_Cfg(), tts_service=None, translation_service=object())
    tm.start_worker()
    time.sleep(0.05)
    t0 = time.perf_counter()
    tm.stop_worker()
    out["Q4b_stop_worker_ms"] = round((time.perf_counter() - t0) * 1000, 2)
    out["Q4b_worker_alive"] = bool(tm._worker_thread and tm._worker_thread.is_alive())
except Exception as e:  # noqa: BLE001
    out["stop_worker_error"] = repr(e)

# ---- Q4: 托盘停止耗时（真实 pystray） ---------------------------------------
try:
    from utils.system_tray import SystemTray

    tray = SystemTray("measure-close", on_quit=lambda: None, on_show=lambda: None)
    tray.start()
    time.sleep(0.6)
    t0 = time.perf_counter()
    tray.stop()
    out["Q4_tray_stop_ms"] = round((time.perf_counter() - t0) * 1000, 2)
    out["Q4_tray_alive"] = bool(getattr(tray, "tray_thread", None)
                               and tray.tray_thread.is_alive())
except Exception as e:  # noqa: BLE001
    out["tray_error"] = repr(e)

cache = ROOT / ".cache"
cache.mkdir(exist_ok=True)
(cache / "close_measure.json").write_text(
    json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps(out, ensure_ascii=False, indent=2))
