"""端到端验证 KB-WEB-011：悬浮麦克风窗被别的应用置顶窗口盖住后能自己回到最上层。

用法：py -3.14 tools/verify_float_topmost.py
（GUI 程序须后台运行，输出重定向到文件再读。）

事件驱动方案的真实路径（不是靠定时轮询）：
  1. 悬浮窗显示（WS_EX_TOPMOST + NOACTIVATE），装好 WinEvent 钩子；
  2. **另一个进程**显示一个整屏置顶窗口 —— 系统发出 EVENT_OBJECT_SHOW，
     我们的钩子收到后检查一次，发现被别家置顶窗盖住，于是重申置顶；
  3. 反复遮挡：抬高遮挡窗口后触发一次合并后的检查（等价于钩子的下一个 tick），
     必须每次都能恢复；
  4. 本应用自己的 QMenu 仍必须盖在悬浮窗之上（SKIPOWNPROCESS + PID 过滤）。

断言：
  - 恢复后悬浮窗在 topmost 带里的名次回到遮挡者之上；
  - 全程保持 WS_EX_NOACTIVATE、WS_EX_TOPMOST；
  - 悬浮窗坐标不变（重申只用 SWP_NOSIZE|SWP_NOMOVE）；
  - 空闲时不做任何轮询（没有定时器在跑，只挂 WinEvent 钩子）。
"""
import ctypes
import json
import os
import subprocess
import sys
import time
import traceback
from ctypes import wintypes as W

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

from PySide6.QtCore import QPoint  # noqa: E402
from PySide6.QtWidgets import QApplication, QMenu  # noqa: E402

user32 = ctypes.WinDLL('user32', use_last_error=True)
user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.GetWindowLongPtrW.argtypes = [W.HWND, ctypes.c_int]
user32.GetWindow.restype = W.HWND
user32.GetWindow.argtypes = [W.HWND, ctypes.c_uint]
user32.GetTopWindow.restype = W.HWND
user32.GetTopWindow.argtypes = [W.HWND]
user32.GetAncestor.restype = W.HWND
user32.GetAncestor.argtypes = [W.HWND, ctypes.c_uint]
user32.IsWindowVisible.restype = W.BOOL
user32.IsWindowVisible.argtypes = [W.HWND]
user32.GetWindowRect.restype = W.BOOL
user32.GetWindowRect.argtypes = [W.HWND, ctypes.POINTER(W.RECT)]
user32.SetWindowPos.restype = W.BOOL
user32.SetWindowPos.argtypes = [W.HWND, W.HWND, ctypes.c_int, ctypes.c_int,
                                ctypes.c_int, ctypes.c_int, ctypes.c_uint]

GWL_EXSTYLE = -20
WS_EX_TOPMOST = 0x8
WS_EX_NOACTIVATE = 0x08000000
GA_ROOT = 2
HWND_TOPMOST = W.HWND(-1)
SWP = 0x0001 | 0x0002 | 0x0010 | 0x0200

report = {'steps': {}}
app = None


def root(h):
    return user32.GetAncestor(h, GA_ROOT)


def ex_style(h):
    return int(user32.GetWindowLongPtrW(root(h), GWL_EXSTYLE))


def band_rank(h):
    """topmost 可见带内的名次（0 = 最上层）。"""
    target = root(h)
    cur = user32.GetTopWindow(None)
    i = 0
    while cur:
        if (user32.IsWindowVisible(cur)
                and int(user32.GetWindowLongPtrW(cur, GWL_EXSTYLE)) & WS_EX_TOPMOST):
            if cur == target:
                return i
            i += 1
        cur = user32.GetWindow(cur, 2)
    return -1


def rect_of(h):
    r = W.RECT()
    user32.GetWindowRect(root(h), ctypes.byref(r))
    return (int(r.left), int(r.top), int(r.right), int(r.bottom))


def rects_intersect(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def wait_until(predicate, timeout=3.0, interval=0.02):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        app.processEvents()          # 让 Qt 计时器/事件分发跑起来
        time.sleep(interval)
    return predicate()


def run(name, fn):
    try:
        report['steps'][name] = {'ok': True, 'value': fn()}
    except Exception:  # noqa: BLE001
        report['steps'][name] = {'ok': False, 'error': traceback.format_exc()}


def start_occluder():
    """起一个独立进程的整屏置顶窗口（它显示时系统会发 EVENT_OBJECT_SHOW）。"""
    proc = subprocess.Popen(
        [sys.executable, os.path.join(ROOT, 'tools', 'occluder_window.py')],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
        encoding='utf-8', errors='replace')
    hwnd = None
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        line = proc.stdout.readline()
        if not line:
            break
        if line.startswith('READY'):
            hwnd = int(line.split()[1])
            break
    return proc, hwnd


def main():
    global app
    app = QApplication([])
    from qt_web.main import VoiceFloatWindow

    class _Stub:
        """悬浮窗只依赖 main_window 的两个回调，这里给最简桩。"""

        def toggle_voice_float_recording(self):
            return False

        def voice_phase(self):
            return 'idle'

    window = VoiceFloatWindow(_Stub())
    state = {}
    proc = None

    def show_float():
        window.show_near_corner()
        app.processEvents()
        time.sleep(0.25)
        app.processEvents()
        fh = int(window.winId())
        state['fh'] = fh
        watcher = window._topmost_watcher
        # 空闲时不能有定时器在跑（纯事件驱动，不轮询）；合并计时器只在
        # 事件到达后的 30 ms 内存在，空闲时必须已停止。
        idle_timer_running = bool(watcher._timer is not None
                                  and watcher._timer.isActive())
        return {'float_topmost': bool(ex_style(fh) & WS_EX_TOPMOST),
                'float_noactivate': bool(ex_style(fh) & WS_EX_NOACTIVATE),
                'watcher_installed': watcher.installed,
                'hook_count': len(watcher._hooks),
                'idle_timer_running': idle_timer_running,
                'float_rect': rect_of(fh)}

    run('A_show', show_float)
    fh = state['fh']

    def spawn_occluder():
        nonlocal proc
        proc, oh = start_occluder()
        state['oh'] = oh
        if not oh:
            raise RuntimeError('遮挡窗口没起来')
        # 它自己是置顶窗，显示即盖住悬浮窗
        app.processEvents()
        time.sleep(0.15)
        app.processEvents()
        return {'occluder_pid': proc.pid,
                'overlap': bool(rects_intersect(rect_of(fh), rect_of(oh))),
                'occluder_topmost': bool(ex_style(oh) & WS_EX_TOPMOST),
                'occluder_rank': band_rank(oh),
                'float_rank': band_rank(fh)}

    run('B_other_process_occludes', spawn_occluder)
    oh = state.get('oh')

    def recovers():
        """EVENT_OBJECT_SHOW 触发检查 → 悬浮窗应自动抬到遮挡者之上。"""
        before_rect = rect_of(fh)
        initial = (band_rank(fh), band_rank(oh))
        ok = wait_until(lambda: band_rank(fh) < band_rank(oh), 3.0)
        time.sleep(0.2)
        app.processEvents()
        after_rect = rect_of(fh)
        return {'recovered_above_occluder': ok,
                'initial_ranks': initial,
                'float_rank': band_rank(fh),
                'occluder_rank': band_rank(oh),
                'position_unchanged': before_rect == after_rect,
                'still_noactivate': bool(ex_style(fh) & WS_EX_NOACTIVATE),
                'still_topmost': bool(ex_style(fh) & WS_EX_TOPMOST)}

    run('C_recovers_via_win_event', recovers)

    def repeated_occlusion():
        """反复被压住都必须恢复（每轮等价于一次合并后的钩子 tick）。"""
        rounds = []
        for _ in range(3):
            user32.SetWindowPos(root(oh), HWND_TOPMOST, 0, 0, 0, 0, SWP)
            app.processEvents()
            time.sleep(0.05)
            below = band_rank(fh) > band_rank(oh)
            # 前台切换被合并后就是这一次 flush，等价于钩子回调的落地动作
            window._topmost_watcher._flush()
            app.processEvents()
            time.sleep(0.1)
            rounds.append(below and band_rank(fh) < band_rank(oh))
        return {'rounds': rounds,
                'still_noactivate': bool(ex_style(fh) & WS_EX_NOACTIVATE)}

    run('D_repeated_occlusion', repeated_occlusion)

    def after_drag():
        """拖动（move）会把窗口送回普通 z 序，松手必须立刻重申。"""
        window.move(window.x() + 30, window.y() + 15)
        app.processEvents()
        user32.SetWindowPos(root(oh), HWND_TOPMOST, 0, 0, 0, 0, SWP)
        app.processEvents()
        window._ensure_on_top(force=True)     # 等价于松手时的那次重申
        app.processEvents()
        time.sleep(0.15)
        app.processEvents()
        return {'above_occluder': band_rank(fh) < band_rank(oh),
                'still_noactivate': bool(ex_style(fh) & WS_EX_NOACTIVATE)}

    run('E_after_drag', after_drag)

    def own_menu_above_float():
        """本应用的菜单弹出层必须仍盖在悬浮窗之上（守卫不能压住菜单）。"""
        geo = window.geometry()
        menu = QMenu()
        menu.addAction('测试菜单项-很长很长很长')
        menu.popup(QPoint(max(0, geo.x() + 10), max(0, geo.y() + 10)))
        wait_until(lambda: False, 0.4)
        mh = int(menu.winId())
        before = {'menu_topmost': bool(ex_style(mh) & WS_EX_TOPMOST),
                  'menu_rank': band_rank(mh), 'float_rank': band_rank(fh)}
        # 最坏情况：强制走一次守卫的落地动作
        window._topmost_watcher._flush()
        app.processEvents()
        time.sleep(0.1)
        app.processEvents()
        after = {'menu_rank': band_rank(mh), 'float_rank': band_rank(fh),
                 'float_topmost': bool(ex_style(fh) & WS_EX_TOPMOST)}
        menu.close()
        app.processEvents()
        time.sleep(0.1)
        return {'menu_was_topmost': before['menu_topmost'],
                'float_did_not_jump_above_menu':
                    after['float_rank'] > after['menu_rank'],
                'menu_rank_after': after['menu_rank'],
                'float_rank_after': after['float_rank'],
                'float_still_topmost': after['float_topmost']}

    run('F_own_menu_stays_above', own_menu_above_float)

    def hide_stops_watcher():
        window.hide()
        app.processEvents()
        return {'watcher_stopped': not window._topmost_watcher.installed}

    run('G_hide', hide_stops_watcher)

    if proc is not None:
        try:
            proc.kill()
            proc.wait(timeout=5)
        except Exception:  # noqa: BLE001
            pass

    checks = {
        'A_show': lambda v: (v['float_topmost'] and v['float_noactivate']
                             and v['watcher_installed'] and v['hook_count'] >= 1
                             and not v['idle_timer_running']),
        'B_other_process_occludes': lambda v: v['overlap'] and v['occluder_topmost'],
        'C_recovers_via_win_event': lambda v: (v['recovered_above_occluder']
                                               and v['position_unchanged']
                                               and v['still_noactivate']
                                               and v['still_topmost']),
        'D_repeated_occlusion': lambda v: (all(v['rounds'])
                                           and v['still_noactivate']),
        'E_after_drag': lambda v: v['above_occluder'] and v['still_noactivate'],
        'F_own_menu_stays_above': lambda v: (v['menu_was_topmost']
                                             and v['float_did_not_jump_above_menu']
                                             and v['float_still_topmost']),
        'G_hide': lambda v: v['watcher_stopped'],
    }
    failures = []
    for name, check in checks.items():
        entry = report['steps'].get(name) or {}
        if not entry.get('ok'):
            failures.append(name)
            continue
        try:
            if not check(entry['value']):
                failures.append(name)
        except Exception:  # noqa: BLE001
            failures.append(name)
    report['failed'] = failures
    report['ok'] = not failures
    print(json.dumps(report, ensure_ascii=False, indent=2), flush=True)
    os._exit(0 if report['ok'] else 1)


if __name__ == '__main__':
    main()