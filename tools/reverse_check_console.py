"""反向验证控制台输出纪律（KB-GOT-016）。

回退修复后，`tests.test_console_output` 必须失败。
约定：try/finally 还原（KB-GOT-015）。
"""
import pathlib
import subprocess
import sys

BASE = pathlib.Path('controllers/base_controller.py')
SCAN = pathlib.Path('controllers/scan_mode_controller.py')
TRANS = pathlib.Path('controllers/translation_manager.py')

CASES = [
    (BASE, '① 决策恢复用 print 输出',
     '            logger.debug("[%s控制器] 翻译未启用，朗读原文", self.LABEL)',
     '            print(f"[{self.LABEL}控制器] 翻译未启用，朗读原文")'),

    (SCAN, '② 扫描结果恢复成历史摘要',
     '        print(f"[{self.LABEL}] 扫描结果: {text}", flush=True)',
     '        print(f"[{self.LABEL}] {self.history.get_history_summary()}")'),

    (TRANS, '③ 去掉译文输出',
     '            print(f"[翻译] 结果: {result}", flush=True)\n',
     ''),
]

TEST = 'tests.test_console_output'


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
