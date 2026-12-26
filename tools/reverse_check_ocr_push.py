"""反向验证：OCR 线程上限、推送记录上限、死信推送（KB-PERF-026/027）。"""
import pathlib
import subprocess
import sys

API = pathlib.Path('qt_web/api.py')
ACTIONS = pathlib.Path('controllers/app_actions.py')
OCR = pathlib.Path('core/ocr_engine.py')

CASES = [
    (OCR, '① 线程条件改回 != "cpu"（与注释相反）',
     '        if device_id == "cpu" and self.intra_op_num_threads > 0:',
     '        if device_id != "cpu" and self.intra_op_num_threads > 0:'),

    (API, '② _pushed 改回无界 list',
     '_pushed = collections.deque(maxlen=_PUSH_HISTORY_MAX)',
     '_pushed = []'),

    (ACTIONS, '③ 恢复死信 running 推送',
     '        flags = self._mode_flags("is_running", MODE_TO_ATTR)\n'
     '        for mode, running in flags.items():',
     '        flags = self._mode_flags("is_running", MODE_TO_ATTR)\n'
     '        self.host.push({"type": "running", **flags})\n'
     '        for mode, running in flags.items():'),

    (ACTIONS, '④ 恢复死信 regions 推送',
     '        flags = self._mode_flags("has_region")\n'
     '        for mode, has_region in flags.items():',
     '        flags = self._mode_flags("has_region")\n'
     '        self.host.push({"type": "regions", **flags})\n'
     '        for mode, has_region in flags.items():'),
]

TEST = 'tests.test_ocr_threads_and_push'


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
