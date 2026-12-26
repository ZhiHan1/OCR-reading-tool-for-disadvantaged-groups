"""反向验证：history_manager 去 NumPy、groupRows 单次布局（KB-PERF-028/029）。"""
import pathlib
import subprocess
import sys

HM = pathlib.Path('core/history_manager.py')
RT = pathlib.Path('qt_web/web/js/router.js')

MEASURED_SORT = """    const measured = items.map(function (el) {
      return { el: el, top: el.getBoundingClientRect().top };
    });
    measured.sort(function (a, b) {
      return a.top - b.top;
    });"""

OLD_SORT = """    const sorted = items.slice().sort(function (a, b) {
      return a.getBoundingClientRect().top - b.getBoundingClientRect().top;
    });"""

CASES = [
    (HM, '① 恢复 numpy 导入',
     'from typing import List, Optional',
     'from typing import List, Optional\nimport numpy as np'),

    (HM, '② 恢复 _text_hashes 数组',
     '        self.max_history = max_history\n'
     '        self.history: List[TextHistory] = []',
     '        self.max_history = max_history\n'
     '        self.history: List[TextHistory] = []\n'
     '        self._text_hashes = np.array([], dtype=np.int64)'),

    (HM, '③ 把 is_duplicate 改回哈希数组比较（且哈希由调用方伪造即可失败）',
     '        for item in self.history:\n'
     '            if item.text == text:\n'
     '                return True\n'
     '        return False',
     '        return False'),

    (HM, '④ 恢复裸 except',
     '    n = 0\n'
     '    for x, y in zip(a, b):',
     '    try:\n'
     '        n = 0\n'
     '        for x, y in zip(a, b):\n'
     '            pass\n'
     '    except:\n'
     '        n = 0\n'
     '    for x, y in zip(a, b):'),

    (RT, '⑤ groupRows 改回比较器里读布局',
     MEASURED_SORT,
     OLD_SORT),
]

TEST = 'tests.test_history_and_layout'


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