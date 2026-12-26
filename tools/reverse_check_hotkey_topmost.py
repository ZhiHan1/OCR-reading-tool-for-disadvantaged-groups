"""反向验证：把 KB-HK-001 / KB-WEB-011 的修复逐个回退，确认守门测试会失败。

用法：py -3.14 tools/reverse_check_hotkey_topmost.py
约定（KB-GOT-015）：必须 try/finally 还原源文件，中途崩溃也不能留下坏状态；
（KB-GOT-013）：改写源文件后必须清 __pycache__，否则同秒 mtime 会复用坏字节码。
"""
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
MAIN = ROOT / 'qt_web/main.py'
ENGINE = ROOT / 'qt_web/hotkey_engine.py'

# (标签, 文件, 原文锚点, 回退成)
CASES = [
    (
        '① 热键回退成 keyboard.add_hotkey（不可重装、无存活检测）',
        MAIN,
        '        self.hotkey_engine.bind(bindings)',
        '        self._hotkey_hooks = []\n'
        '        import keyboard as _kb\n'
        '        for name, (value, fn) in bindings.items():\n'
        '            self._hotkey_hooks.append(_kb.add_hotkey(value, fn))',
    ),
    (
        '② 去掉唤醒后重建键盘钩子',
        MAIN,
        '        self.power_monitor.resumed.connect(self.hotkey_engine.handle_system_resume)\n',
        '',
    ),
    (
        '③ 探针不再被钩子吞掉（F24 会漏到任何程序）',
        ENGINE,
        '''                if is_probe_event(vk, injected):
                    self._probe_seen = time.monotonic()
                    return 1                    # 吞掉探针，别让任何程序收到 F24''',
        '''                if is_probe_event(vk, injected):
                    self._probe_seen = time.monotonic()''',
    ),
    (
        '④ 探针无响应后不重装钩子',
        ENGINE,
        "                self._reinstall(f'存活探针无响应（第 {self._misses} 次）')",
        '                pass',
    ),
    (
        '⑤ 重装/恢复时不清空幽灵按键',
        ENGINE,
        '        self._pressed_vks.clear()',
        '        pass',
    ),
    (
        '⑥ 退出时不卸载钩子（留下死钩子，每次按键卡 5 秒）',
        MAIN,
        '            self.hotkey_engine.stop()',
        '            pass',
    ),
    (
        '⑦ 悬浮窗不装事件钩子（只剩初始 WindowStaysOnTopHint）',
        MAIN,
        '        self._topmost_watcher.start()',
        '        pass',
    ),
    (
        '⑧ 置顶判定误把普通窗口当成遮挡（会不停抢 z 序）',
        ROOT / 'qt_web/window_topmost.py',
        '        if not visible or not topmost:\n            continue',
        '        if not visible:\n            continue',
    ),
    (
        '⑨ 置顶判定把本应用自己的菜单当成遮挡（菜单点不到）',
        ROOT / 'qt_web/window_topmost.py',
        '        if own_pid is not None and pid is not None and pid == own_pid:\n'
        '            continue    # 本进程的弹出层：应当盖在悬浮窗之上',
        '        pass',
    ),
    (
        '⑩ 钩子不再 SKIPOWNPROCESS（自家菜单会触发放大 z 序）',
        ROOT / 'qt_web/window_topmost.py',
        '                WINEVENT_OUTOFCONTEXT | WINEVENT_SKIPOWNPROCESS)',
        '                WINEVENT_OUTOFCONTEXT)',
    ),
    (
        '⑪ 前台事件回调里直接做重活（拖慢系统事件分发）',
        ROOT / 'qt_web/window_topmost.py',
        "            if self._timer is not None:\n"
        "                self._timer.start()      # 重新计时即合并突发事件",
        "            self._on_change()",
    ),
    (
        '⑫ 退出时不卸载 WinEvent 钩子',
        MAIN,
        '            self.voice_float.stop_topmost_guard()',
        '            pass',
    ),
    (
        '⑬ 唤醒/换屏后不重申置顶',
        MAIN,
        '        self.power_monitor.resumed.connect(self._reassert_float_topmost)\n',
        '',
    ),
    (
        '⑭ 用户离开后仍不停发探针（屏幕到点不熄）',
        ENGINE,
        '''        if self._gate.quiet:
            if not active:
                # 安静态：不发探针，让 Windows 正常累计空闲 → 到点熄屏/休眠
                return''',
        '''        if self._gate.quiet:
            if not active:
                # 安静态：不发探针，让 Windows 正常累计空闲 → 到点熄屏/休眠
                pass''',
    ),
]


def clean_cache(path: pathlib.Path):
    cache = path.parent / '__pycache__'
    if cache.is_dir():
        for pyc in cache.glob(path.stem + '*.pyc'):
            pyc.unlink(missing_ok=True)


def run_tests():
    out = subprocess.run(
        [sys.executable, '-m', 'unittest', 'tests.test_hotkey_topmost', '-q'],
        cwd=str(ROOT), capture_output=True, text=True,
        encoding='utf-8', errors='replace')
    return out.returncode, (out.stderr or '') + (out.stdout or '')


def main():
    originals = {p: p.read_bytes() for p in {c[1] for c in CASES}}
    ok = True
    try:
        for label, path, old, new in CASES:
            text = path.read_text(encoding='utf-8')
            if old not in text:
                print(f'{label}: [跳过] 锚点未找到（代码已变动，需更新本脚本）')
                ok = False
                continue
            path.write_bytes(text.replace(old, new, 1).encode('utf-8'))
            clean_cache(path)
            code, output = run_tests()
            tail = [ln for ln in output.splitlines()
                    if ln.startswith(('Ran ', 'OK', 'FAILED'))]
            verdict = ('PASS（测试如预期失败）' if code != 0
                       else 'FAIL（回退后测试仍然通过 = 守门无效）')
            if code == 0:
                ok = False
            print(f'{label}: {verdict}  {" | ".join(tail)}')
            path.write_bytes(originals[path])
            clean_cache(path)
    finally:
        for path, raw in originals.items():
            path.write_bytes(raw)
            clean_cache(path)
        print('源文件已还原。')
    code, output = run_tests()
    print('还原后复测:', 'OK' if code == 0 else 'FAILED')
    return 0 if ok and code == 0 else 1


if __name__ == '__main__':
    sys.exit(main())