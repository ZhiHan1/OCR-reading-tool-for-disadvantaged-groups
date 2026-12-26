"""反向验证：worker 降频 / join 超时 / CSS 毛玻璃覆盖（KB-PERF-035/036/037）。"""
import pathlib
import subprocess
import sys

VW = pathlib.Path('qt_web/voice_worker.py')
SC = pathlib.Path('controllers/scan_mode_controller.py')
VS = pathlib.Path('qt_web/voice_session.py')
PAGES = pathlib.Path('qt_web/web/css/pages.css')
PANELS = pathlib.Path('qt_web/web/css/panels.css')
LIGHT = pathlib.Path('qt_web/web/css/light-overrides.css')

CASES = [
    (VW, '① 录音中也降频（会碰 VAD 时序）',
     'ACTIVE_TICK_SECONDS = 0.01   # 录音中：100 Hz，与历史行为完全一致',
     'ACTIVE_TICK_SECONDS = 0.05   # 录音中：100 Hz，与历史行为完全一致'),

    (VW, '② 主循环写死 0.01（空闲不降频）',
     '                time.sleep(IDLE_TICK_SECONDS if not pipeline.active\n'
     '                           else ACTIVE_TICK_SECONDS)',
     '                time.sleep(0.01)'),

    (SC, '③ join 超时改回 1.5s',
     'self._wait_for_thread_stop(timeout=0.5)',
     'self._wait_for_thread_stop(timeout=1.5)'),

    (VS, '④ 缩短语音子进程等待（会导致双进程采集）',
     'if not p.waitForFinished(1500)',
     'if not p.waitForFinished(300)'),

    (PAGES, '⑤ modal-mask 改回写死 blur(6px)',
     '  backdrop-filter: blur(var(--gb)); -webkit-backdrop-filter: blur(var(--gb));',
     '  backdrop-filter: blur(6px); -webkit-backdrop-filter: blur(6px);'),

    (PANELS, '⑥ config-footer 改回写死 blur(10px)',
     '  backdrop-filter: blur(var(--gb));\n  -webkit-backdrop-filter: blur(var(--gb));',
     '  backdrop-filter: blur(10px);'),

    (LIGHT, '⑦ 恢复死规则 .talk-btn',
     '  html[data-theme="light"] #talk-btn.recording {',
     '  html[data-theme="light"] .talk-btn {'),
]

TEST = 'tests.test_worker_join_frost'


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