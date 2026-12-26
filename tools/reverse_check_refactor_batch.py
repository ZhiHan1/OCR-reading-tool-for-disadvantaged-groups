"""反向验证：本批 6 项修复（KB-PERF-038 ~ 041）。"""
import pathlib
import subprocess
import sys

API = pathlib.Path('qt_web/api.py')
ACTIONS = pathlib.Path('controllers/app_actions.py')
MAIN = pathlib.Path('qt_web/main.py')
HK = pathlib.Path('qt_web/hotkeys.py')
BR = pathlib.Path('qt_web/web/js/core/bridge.js')
TTS = pathlib.Path('core/tts.py')
TRANS = pathlib.Path('core/translation_service.py')

CASES = [
    (API, '① 恢复 api.py 的 SCAN_ATTRS 命名',
     'MODE_TO_ATTR = {"func3": "func3", "manga": "manga_mode", "game": "game_mode"}',
     'SCAN_ATTRS = {"func3": "func3", "manga": "manga_mode", "game": "game_mode"}'),

    (MAIN, '② 恢复 main.py 的 SCAN_ATTRS 命名',
     'ATTR_TO_MODE = {"func3": "func3", "manga_mode": "manga", "game_mode": "game"}',
     'SCAN_ATTRS = {"func3": "func3", "manga_mode": "manga", "game_mode": "game"}'),

    (HK, '③ 删掉共享热键清单',
     'HOTKEY_KEYS = (',
     'HOTKEY_KEYS_DISABLED = ('),

    (ACTIONS, '④ 动作层改回手写键名列表',
     '        return {k: self.host.config.get("hotkeys", k, default="") for k in HOTKEY_KEYS}',
     '        keys = ["func1_trigger"]\n'
     '        return {k: self.host.config.get("hotkeys", k, default="") for k in keys}'),

    (BR, '⑤ 选择器类动作恢复 20 秒超时',
     '      pick_folder: null,',
     '      pick_folder: 20000,'),

    (BR, '⑥ 慢动作恢复 20 秒（会误判失败）',
     '      scan_model_folders: 60000,',
     '      scan_model_folders: 20000,'),

    (API, '⑦ 启动时改回同步枚举麦克风',
     '        _later(900, self._refresh_input_devices_async)',
     '        self._refresh_input_devices()'),

    (TTS, '⑧ 去掉字节上界（只按条数淘汰）',
     '            while (len(self._audio_cache) > self._cache_max\n'
     '                   or self._cache_bytes > self._cache_max_bytes):',
     '            while len(self._audio_cache) > self._cache_max:'),

    (TTS, '⑨ 切本机合成时不清缓存',
     '            if backend != "edge":\n'
     '                self._cache_clear()',
     '            pass'),

    (TRANS, '⑩ 恢复每句新建 Timer 线程',
     '        self._idle_armed = True\n'
     '        self._last_active = time.monotonic()\n'
     '        self._ensure_watchdog()',
     '        self._idle_timer = threading.Timer(\n'
     '            self._idle_timeout, self._unload_idle_model)\n'
     '        self._idle_timer.daemon = True\n'
     '        self._idle_timer.start()'),
]

TEST = 'tests.test_refactor_batch'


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