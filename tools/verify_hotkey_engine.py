"""端到端验证 KB-HK-001：真实钩子 + 存活探针 + 失效重装 + 暂停/恢复。

用法：py -3.14 tools/verify_hotkey_engine.py
（GUI 程序须后台运行，PowerShell 管道会截断，输出请重定向到文件再读。）

验证项：
  A. 真实按键事件（keyboard.send 注入，走同一条 LL 钩子）能触发 F2 与 ctrl+F1；
  B. 注入式探针（F24）被钩子内部吞掉，且不会触发任何热键；
  C. 钩子被系统**静默摘除**后（手动 Unhook，不通知 Python），探针超时触发重装，
     重装后热键重新可用 —— 这就是「长时间未用 / 休眠唤醒后快捷键失灵」的修法；
  D. 暂停（录制按键）后热键不触发；恢复后立刻可用，且幽灵修饰键已被清掉；
  E. 退出时钩子真的被卸载、钩子线程真的退出（否则残留死钩子会让每次按键卡 5 秒）。
"""
import ctypes
import json
import os
import sys
import time
import traceback

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

from PySide6.QtWidgets import QApplication  # noqa: E402

report = {'steps': {}}
fired = []
app = None          # QApplication，wait_until 里必须 pump 它的事件循环


def run(name, fn):
    try:
        report['steps'][name] = {'ok': True, 'value': fn()}
    except Exception:  # noqa: BLE001
        report['steps'][name] = {'ok': False, 'error': traceback.format_exc()}


def wait_until(predicate, timeout=3.0, interval=0.02):
    """等待条件成立；必须 pump Qt 事件，否则 QTimer（探针/守卫）根本不跑。"""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        app.processEvents()          # 让 HotkeyEngine 的 QTimer 有机会触发
        time.sleep(interval)
    return predicate()


def main():
    global app
    app = QApplication([])          # 引擎里的 QTimer 需要 QApplication
    from qt_web.hotkey_engine import HotkeyEngine
    import keyboard as kb

    engine = HotkeyEngine()

    def bind():
        engine.bind({
            'func1_trigger': ('f2', lambda: fired.append('f2')),
            'func2_select': ('ctrl+f1', lambda: fired.append('ctrl+f1')),
        })
        return {'bound': engine.bound_count, 'hook_installed': bool(engine._hook)}

    run('bind', bind)

    # ---- A：普通键与组合键都能触发 ----
    def hotkeys_fire():
        fired.clear()
        kb.send('f2')
        single = wait_until(lambda: 'f2' in fired, 2.0)
        fired.clear()
        kb.press('ctrl')
        time.sleep(0.05)
        kb.send('f1')
        time.sleep(0.12)
        kb.release('ctrl')
        combo = wait_until(lambda: 'ctrl+f1' in fired, 2.0)
        return {'single': single, 'combo': combo, 'fired': list(fired)}

    run('A_hotkeys_fire', hotkeys_fire)

    # ---- B：探针被吞掉、不触发热键 ----
    def probe_swallowed():
        before = engine._probe_seen
        fired.clear()
        engine._probe_sent = 0.0
        sent = engine._send_probe()
        seen = wait_until(lambda: engine._probe_seen > before, 2.0)
        return {'sent_events': sent, 'seen_by_hook': seen,
                'hotkeys_fired': list(fired)}

    run('B_probe_swallowed', probe_swallowed)

    # ---- C：模拟系统静默摘钩 → 探针超时后自动重装 ----
    def recover_after_silent_unhook():
        ctypes.windll.user32.UnhookWindowsHookEx(ctypes.c_void_p(engine._hook))
        before = engine._restarts
        # 必须持续模拟「用户还在操作」：KB-HK-002 的空闲闸门在用户离开后会停发
        # 探针（这是修熄屏 Bug 的核心），不制造输入的话这里永远等不到重装。
        deadline = time.monotonic() + 8.0
        restarted = False
        while time.monotonic() < deadline:
            kb.send('f23')           # 无害按键：让闸门保持开启（F24 是探针，不能用）
            app.processEvents()
            if engine._restarts > before and engine._hook is not None:
                restarted = True
                break
            time.sleep(0.1)
        fired.clear()
        kb.send('f2')
        works = wait_until(lambda: 'f2' in fired, 2.0)
        return {'restarted': restarted, 'hotkey_works_after': works,
                'restarts': engine._restarts}

    run('C_reinstall_after_silent_unhook', recover_after_silent_unhook)

    # ---- D：暂停 / 恢复 + 幽灵按键 ----
    def pause_resume():
        engine.clear()
        fired.clear()
        kb.send('f2')
        time.sleep(0.2)
        silent_when_paused = not fired
        # 灌一个「幽灵 ctrl」：等价于休眠期间丢掉 keyup 的残留
        engine.matcher.feed('down', 0x11, 29)
        engine.bind({'func1_trigger': ('f2', lambda: fired.append('f2'))})
        fired.clear()
        kb.send('f2')
        works = wait_until(lambda: 'f2' in fired, 2.0)
        return {'silent_when_paused': silent_when_paused,
                'works_after_resume': works}

    run('D_pause_resume', pause_resume)

    # ---- E：退出清理 ----
    def stop():
        engine.stop()
        return {'hook': engine._hook,
                'thread_alive': bool(engine._hook_thread
                                     and engine._hook_thread.is_alive()),
                'bound': engine.bound_count}

    run('stop', stop)

    checks = {
        'bind': lambda v: v['bound'] == 2 and v['hook_installed'],
        'A_hotkeys_fire': lambda v: v['single'] and v['combo'],
        'B_probe_swallowed': lambda v: v['seen_by_hook'] and not v['hotkeys_fired'],
        'C_reinstall_after_silent_unhook':
            lambda v: v['restarted'] and v['hotkey_works_after'],
        'D_pause_resume': lambda v: v['silent_when_paused'] and v['works_after_resume'],
        'stop': lambda v: v['hook'] is None and not v['thread_alive'],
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