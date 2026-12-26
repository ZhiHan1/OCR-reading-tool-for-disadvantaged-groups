"""反向验证暖进程档与切换优化（KB-PERF-017）。

回退任一改动后，`tests.test_memory_tiers` 必须失败。
"""
import pathlib
import subprocess
import sys

SV = pathlib.Path('core/asr_sensevoice.py')
SESS = pathlib.Path('qt_web/voice_session.py')
API = pathlib.Path('qt_web/api.py')
ACTIONS = pathlib.Path('controllers/app_actions.py')
WORKER = pathlib.Path('qt_web/voice_worker.py')

CASES = [
    (SV, '① unload() 不再 gc（native 内存不归还）',
     '        # 必须显式回收：native 内存由对象析构释放，循环引用会拖住它。\n        gc.collect()',
     '        pass'),

    (SESS, '② release_model 改用 _discard（杀进程）',
     "            self._send('release')",
     "            self._discard(); return True\n            self._send('release')"),

    (ACTIONS, '③ 切换引擎改回 unload（杀进程）',
     'if not self.host.win.voice.release_model():',
     'if not self.host.win.voice.unload():'),

    (WORKER, '④ worker 不再调用 release_model',
     "                    if (idle_release and not model_released and pipeline.is_idle()\n"
     "                            and idle_for >= idle_release):\n"
     "                        pipeline.release_model()",
     "                    if False:\n"
     "                        pipeline.release_model()"),
]

TEST = 'tests.test_memory_tiers'


def run():
    out = subprocess.run([sys.executable, '-m', 'unittest', TEST, '-q'],
                         capture_output=True, text=True, encoding='utf-8', errors='replace')
    return out.returncode


def main():
    backups = {p: p.read_bytes() for p in {c[0] for c in CASES}}
    ok = True
    try:
        for path, label, old, new in CASES:
            text = backups[path].decode('utf-8')
            if old not in text:
                print(f'{label}: [跳过] 锚点未找到')
                ok = False
                continue
            path.write_bytes(text.replace(old, new, 1).encode('utf-8'))
            code = run()
            verdict = 'PASS（测试如预期失败）' if code != 0 else 'FAIL（回退后仍通过 = 守门无效）'
            if code == 0:
                ok = False
            print(f'{label}: {verdict}')
            path.write_bytes(backups[path])
    finally:
        for path, data in backups.items():
            path.write_bytes(data)
        print('源文件已还原。')
    code = run()
    print('还原后复测:', 'OK' if code == 0 else 'FAILED')
    return 0 if ok and code == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
