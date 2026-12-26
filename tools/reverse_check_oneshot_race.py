"""反向验证：一次性识别竞态与假成功返回（KB-PERF-025）。

回退任一修复后，`tests.test_oneshot_race` 必须失败。
"""
import pathlib
import subprocess
import sys

ACTIONS = pathlib.Path('controllers/app_actions.py')

CASES = [
    ('① func1 改回裸起线程（竞态回来）',
     "        self._run_one_shot(\n"
     "            'func1',\n"
     "            lambda: self.host.app.func1.execute(\n"
     "                interrupt_mode=not self.host.win.queue_mode(\"func1\")),\n"
     "            \"WebFunc1\",\n"
     "        )",
     "        threading.Thread(target=lambda: self.host.app.func1.execute(\n"
     "            interrupt_mode=not self.host.win.queue_mode(\"func1\")),\n"
     "            daemon=True, name=\"WebFunc1\").start()"),

    ('② 不再在 finally 里释放占位',
     "            finally:\n"
     "                self._release_one_shot(mode)",
     "            finally:\n"
     "                pass"),

    ('③ open_folder 恢复假成功',
     '        if not os.path.isdir(path):\n'
     '            return {"ok": False, "error": f"目录不存在：{path}"}',
     '        if not os.path.isdir(path):\n'
     '            return {"ok": True}'),

    ('④ toggle_scan 恢复无条件 ok',
     '            if not controller.is_running:\n'
     '                self._push_regions()\n'
     '                self._push_running()\n'
     '                return {"ok": False, "cancelled": True,\n'
     '                        "error": "未选择区域，已取消启动"}',
     '            pass'),

    ('⑤ clear_result 恢复空实现',
     '        try:\n'
     '            self.host.win.voice.session = None\n'
     '        except Exception:  # noqa: BLE001\n'
     '            pass\n'
     '        return {"ok": True}',
     '        return {"ok": True}'),
]

TEST = 'tests.test_oneshot_race'


def run():
    out = subprocess.run([sys.executable, '-m', 'unittest', TEST, '-q'],
                         capture_output=True, text=True, encoding='utf-8', errors='replace')
    return out.returncode


def main():
    original = ACTIONS.read_bytes()
    ok = True
    try:
        for label, old, new in CASES:
            text = original.decode('utf-8')
            if old not in text:
                print(f'{label}: [跳过] 锚点未找到')
                ok = False
                continue
            ACTIONS.write_bytes(text.replace(old, new, 1).encode('utf-8'))
            code = run()
            verdict = 'PASS（测试如预期失败）' if code != 0 else 'FAIL（回退后仍通过 = 守门无效）'
            if code == 0:
                ok = False
            print(f'{label}: {verdict}')
            ACTIONS.write_bytes(original)
    finally:
        ACTIONS.write_bytes(original)
        print('源文件已还原。')
    code = run()
    print('还原后复测:', 'OK' if code == 0 else 'FAILED')
    return 0 if ok and code == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
