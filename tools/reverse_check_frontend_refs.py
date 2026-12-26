"""反向验证：前端悬空引用检查（KB-PERF-033）。

目的：证明这套测试**确实能拦住**上一轮造成「翻译卡在翻译中」的那类 bug。
做法：把已经修好的两处引用改回悬空形式，测试必须失败。
"""
import pathlib
import subprocess
import sys

TR = pathlib.Path('qt_web/web/js/pages/translate.js')
SET = pathlib.Path('qt_web/web/js/pages/settings.js')

CASES = [
    (TR, '① 翻译页改回 CODES[...]（还原用户报的卡死 bug）',
     '            source: C.langCode(A.qs("#tr-source", root).value),\n'
     '            target: C.langCode(A.qs("#tr-target", root).value) || "zh",',
     '            source: CODES[A.qs("#tr-source", root).value] || "auto",\n'
     '            target: CODES[A.qs("#tr-target", root).value] || "zh",'),

    (SET, '② 设置页改回 LANG_CODES[...]（改语言静默失效）',
     '          value:C.langCode(el.value) || item[2],',
     '          value:LANG_CODES[el.value] || item[2],'),
]

TEST = 'tests.test_frontend_refs'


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