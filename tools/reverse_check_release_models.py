# -*- coding: utf-8 -*-
"""反向验证：把「缺模型只记 deferred」改回「缺模型就判失败」，测试必须变红。

项目纪律（KB-GOT-005 / KB-GOT-013 / KB-GOT-015）：
  - 用 try/finally 保证还原；
  - 删 __pycache__（同秒 mtime 会复用坏字节码）。
"""
import pathlib
import shutil
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
VERIFY = ROOT / 'tools' / 'verify_web_release.py'

CASES = [
    (
        '① 缺模型直接判失败（回到修复前的行为）',
        '''    def model_check(name, value):
        if expect_models:
            checks[name] = value
        else:
            report['deferred_checks'][name] = value''',
        '''    def model_check(name, value):
        checks[name] = value''',
    ),
    (
        '② 带模型打包也不再要求模型齐全（--expect-models 失效）',
        "    expect_models = '--expect-models' in argv",
        '    expect_models = False',
    ),
]


def clear_pycache():
    for d in ROOT.rglob('__pycache__'):
        if any(part in ('dist', 'build', '.venv') for part in d.parts):
            continue
        shutil.rmtree(d, ignore_errors=True)


def run_tests():
    clear_pycache()
    out = subprocess.run(
        [sys.executable, '-m', 'unittest', 'tests.test_build_modes', '-q'],
        cwd=str(ROOT), capture_output=True, text=True,
        encoding='utf-8', errors='replace',
    )
    tail = [line for line in out.stderr.splitlines() if line.strip()][-1:] or ['']
    return out.returncode, tail[0]


def main():
    original = VERIFY.read_bytes()
    failures = 0
    try:
        for title, old, new in CASES:
            text = original.decode('utf-8')
            if old not in text:
                print(f'✗ {title}: 锚点没找到（源文件已变）')
                failures += 1
                continue
            VERIFY.write_bytes(text.replace(old, new, 1).encode('utf-8'))
            code, tail = run_tests()
            if code == 0:
                print(f'✗ {title}: FAIL（回退后测试仍然通过 = 守门无效） {tail}')
                failures += 1
            else:
                print(f'✓ {title}: PASS（测试如预期失败） {tail}')
    finally:
        VERIFY.write_bytes(original)
        clear_pycache()
    code, tail = run_tests()
    print('源文件已还原；还原后复测:', 'OK' if code == 0 else f'FAILED {tail}')
    return 0 if failures == 0 and code == 0 else 1


if __name__ == '__main__':
    sys.exit(main())