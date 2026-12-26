"""反向验证 P2（语音结果框选区/复制反馈 + do_copy_text + ?v=）。

串行逐条破坏一处契约，确认守门测试（以及选区那条的真实 GUI 探针）
会如预期失败，再在 finally 里还原并核对字节完全一致（KB-GOT-013/015/018）。

运行：py -3.14 tools/reverse_check_voice_result.py
"""
import io
import subprocess
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

ROOT = Path(__file__).resolve().parents[1]
VOICE = ROOT / 'qt_web/web/js/pages/voice.js'
API = ROOT / 'qt_web/api.py'
ACTIONS = ROOT / 'controllers/app_actions.py'
INDEX = ROOT / 'qt_web/web/index.html'


def clear_pyc(path: Path):
    cache = path.parent / '__pycache__'
    if not cache.is_dir():
        return
    for pyc in cache.glob(path.stem + '*.pyc'):
        pyc.unlink(missing_ok=True)


def run_unittest(*modules):
    out = subprocess.run(
        [sys.executable, '-m', 'unittest', *modules, '-q'],
        cwd=str(ROOT), capture_output=True, text=True,
        encoding='utf-8', errors='replace',
    )
    return out.returncode, (out.stdout or '') + (out.stderr or '')


def run_probe():
    out = subprocess.run(
        [sys.executable, 'tools/probe_voice_result.py'],
        cwd=str(ROOT), capture_output=True, text=True,
        encoding='utf-8', errors='replace',
    )
    return out.returncode, (out.stdout or '') + (out.stderr or '')


# 每条：(文件, 标签, 原文片段, 替换片段, 要跑的 unittest, 是否也跑 GUI 探针)
TRIALS = [
    (
        VOICE,
        '① voice.js 去掉选区恢复 setSelectionRange',
        '        if (focused) {\n'
        '          output.setSelectionRange(selStart, selEnd);\n'
        '        }\n',
        '        /* 反向验证：删除选区恢复 */\n',
        ('tests.test_voice_caret_copy',),
        True,
    ),
    (
        VOICE,
        '② voice.js 去掉复制 .catch（失败只走成功分支）',
        '        }).catch(function (err) {\n'
        '          const msg = String((err && err.message) || err);\n',
        '        }).then(null, function (err) {\n'
        '          const msg = String((err && err.message) || err);\n',
        ('tests.test_voice_caret_copy',),
        False,
    ),
    (
        API,
        '③ api.py 去掉剪贴板回读校验',
        '            if _norm(text) != _norm(clipboard.text()):\n'
        '                return False, "剪贴板写入失败（可能被其他程序占用）"\n',
        '            pass  # 反向验证：去掉回读校验\n',
        ('tests.test_copy_text_api',),
        False,
    ),
    (
        ACTIONS,
        '④ app_actions.py 去掉 cancel_pending 调用',
        '                ci.cancel_pending()\n',
        '                pass  # 反向验证：不取消自动输入\n',
        ('tests.test_copy_text_api',),
        False,
    ),
    (
        INDEX,
        '⑤ index.html 24 处 ?v= 回退到 20261118g',
        '?v=20261223b',
        '?v=20261118g',
        ('tests.test_voice_caret_copy',),
        False,
    ),
]


def run_trial(path, label, old, new, modules, with_probe):
    orig = path.read_bytes()
    text = orig.decode('utf-8')
    if old not in text:
        print(f'{label}: [跳过] 锚点未找到')
        return False
    caught = False
    detail = []
    try:
        path.write_bytes(text.replace(old, new).encode('utf-8'))
        clear_pyc(path)
        code, out = run_unittest(*modules)
        detail.append(f'unittest rc={code}')
        if code != 0:
            caught = True
        if with_probe:
            prc, pout = run_probe()
            detail.append(f'probe rc={prc}')
            if prc != 0:
                caught = True
            else:
                print('  [WARN] 探针未失败，尾部输出：')
                print('\n'.join('    ' + x for x in pout.splitlines()[-8:]))
        if not caught:
            tail = '\n'.join('    ' + x for x in out.splitlines()[-8:])
            print('  [WARN] 测试未失败，尾部输出：\n' + tail)
    finally:
        path.write_bytes(orig)
        clear_pyc(path)
    restored = path.read_bytes() == orig
    same = path.read_bytes().decode('utf-8') == text
    verdict = 'FAILED (caught)' if caught else '!! NOT CAUGHT !!'
    print(f'{label}: {verdict} ({", ".join(detail)})')
    print(f'    restored: {restored}  identical: {same}')
    return caught and restored and same


def main():
    ok = True
    for path, label, old, new, modules, with_probe in TRIALS:
        ok = run_trial(path, label, old, new, modules, with_probe) and ok
    code, _ = run_unittest(
        'tests.test_copy_text_api',
        'tests.test_voice_caret_copy',
        'tests.test_voice_output_readonly',
    )
    print(f'还原后复测: {"OK" if code == 0 else "FAILED"}')
    return 0 if ok and code == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
