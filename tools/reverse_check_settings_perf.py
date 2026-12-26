"""反向验证：设置页写盘与主线程阻塞（KB-PERF-023）。

回退任一修复后，`tests.test_settings_perf` 必须失败。
"""
import pathlib
import subprocess
import sys

JS = pathlib.Path('qt_web/web/js/pages/settings.js')
ACTIONS = pathlib.Path('controllers/app_actions.py')

DEBOUNCED = """    // input：连续输入/拖动 → 防抖，只有停下来才落盘
    A.on(el, 'input', function () {
      if (timer !== null) clearTimeout(timer);
      timer = setTimeout(flush, INPUT_DEBOUNCE_MS);
    });"""
NO_DEBOUNCE = """    A.on(el, 'input', flush);"""

CASES = [
    (JS, '① 去掉 input 防抖（回到每像素写盘）', DEBOUNCED, NO_DEBOUNCE),

    (ACTIONS, '② 测试连接改回同步调用',
     "        return self._start_online_test(providers[name])",
     "        return self._test_provider(providers[name])"),

    (ACTIONS, '③ _test_provider 重新改写全局 config',
     "            model = CustomOpenAITranslationModel(",
     "            self.host.config.set(\"translation\", \"model\", value=\"custom_openai\")\n"
     "            model = CustomOpenAITranslationModel("),

    (JS, '④ 前端不再订阅结果事件',
     "    A.bridge.on('online-test-result', function (msg) {",
     "    A.bridge.on('online-test-result-REMOVED', function (msg) {"),
]

TEST = 'tests.test_settings_perf'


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
