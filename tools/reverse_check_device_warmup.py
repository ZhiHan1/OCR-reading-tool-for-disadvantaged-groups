"""反向验证：设备探测异步化（KB-PERF-031）。"""
import pathlib
import subprocess
import sys

DM = pathlib.Path('core/device_manager.py')
API = pathlib.Path('qt_web/api.py')
ACTIONS = pathlib.Path('controllers/app_actions.py')
JS = pathlib.Path('qt_web/web/js/pages/settings.js')

CASES = [
    (DM, '① cached_selectable_devices 改成触发 probe（阻塞回来）',
     '    cache = _probe_cache\n'
     '    if cache is None:\n'
     '        return None',
     '    cache = probe_devices()\n'
     '    if cache is None:\n'
     '        return None'),

    (ACTIONS, '② _build_state 改回同步探测',
     '            cached = device_manager.cached_selectable_devices()',
     '            cached = device_manager.list_selectable_devices()'),

    (API, '③ 启动时不再预热',
     '        _later(1500, self._warm_devices_async)',
     '        pass  # 预热已移除'),

    (API, '④ 预热不推事件',
     "                _later(0, lambda: self._push(\n"
     "                    {'type': 'ocr-devices', 'devices': payload}))",
     "                pass"),

    (JS, '⑤ 前端不订阅 ocr-devices',
     "    A.bridge.on('ocr-devices', function (msg) {",
     "    A.bridge.on('ocr-devices-REMOVED', function (msg) {"),
]

TEST = 'tests.test_device_warmup'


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