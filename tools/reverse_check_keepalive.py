"""反向验证：把 KB-ASR-014 的修复回退掉，确认守门测试会失败。

用法：py -3.14 tools/reverse_check_keepalive.py
约定（KB-GOT-015）：必须 try/finally 还原源文件，中途崩溃也不能留下坏状态。
"""
import pathlib
import subprocess
import sys

TARGET = pathlib.Path('qt_web/voice_session.py')

CASES = [
    (
        '① 恢复「空闲唤醒无条件杀进程」',
        "        else:\n            self.text = '系统已唤醒，下次开始录音前会自动重连麦克风'",
        "        else:\n            self._discard()\n            self.text = '系统已唤醒，麦克风已重新连接'",
    ),
    (
        '② 恢复「补做重连时杀进程」',
        '        self._resume_pending = False\n        self._needs_reconnect = True\n'
        "        self.text = '系统已唤醒，下次开始录音前会自动重连麦克风'",
        '        self._resume_pending = False\n        self._needs_reconnect = True\n'
        '        self._discard()',
    ),
    (
        '③ start() 不再消费唤醒标记',
        "        if getattr(self, '_needs_reconnect', False):\n"
        '            self._needs_reconnect = False\n'
        '            if not self._discard():\n'
        '                return dict(ok=False, error=self.text)\n',
        '        pass\n',
    ),
    (
        '④ _read 恢复统一 session 拦截',
        '            self._receive_voice_event(msg)',
        '            if msg.get("session") != self.session:\n'
        '                continue\n'
        '            self._receive_voice_event(msg)',
    ),
]


def run_tests():
    out = subprocess.run(
        [sys.executable, '-m', 'unittest', 'tests.test_keepalive_restart', '-q'],
        capture_output=True, text=True, encoding='utf-8', errors='replace')
    return out.returncode, (out.stderr or '') + (out.stdout or '')


def main():
    original = TARGET.read_bytes()
    ok = True
    try:
        for label, old, new in CASES:
            text = original.decode('utf-8')
            if old not in text:
                print(f'{label}: [跳过] 锚点未找到（代码已变动，需更新本脚本）')
                ok = False
                continue
            TARGET.write_bytes(text.replace(old, new, 1).encode('utf-8'))
            code, output = run_tests()
            tail = [ln for ln in output.splitlines() if ln.startswith(('Ran ', 'OK', 'FAILED'))]
            verdict = 'PASS（测试如预期失败）' if code != 0 else 'FAIL（回退后测试仍然通过 = 守门无效）'
            if code == 0:
                ok = False
            print(f'{label}: {verdict}  {" | ".join(tail)}')
    finally:
        TARGET.write_bytes(original)          # KB-GOT-015：必须还原
        print('源文件已还原。')
    code, output = run_tests()
    print('还原后复测:', 'OK' if code == 0 else 'FAILED')
    return 0 if ok and code == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
