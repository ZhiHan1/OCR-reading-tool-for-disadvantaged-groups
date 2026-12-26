"""反向验证 P3（自绘 tooltip 机制 + 说明文字迁移）。

串行逐条破坏一处契约，确认守门测试（以及 Escape 那条的真实 GUI 探针）
会如预期失败，再在 finally 里还原并核对字节完全一致（KB-GOT-013/015/018）。

运行：py -3.14 tools/reverse_check_tooltip.py
"""
import io
import subprocess
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

ROOT = Path(__file__).resolve().parents[1]
COMPONENTS = ROOT / 'qt_web/web/js/ui/components.js'
APP = ROOT / 'qt_web/web/js/app.js'
SETTINGS = ROOT / 'qt_web/web/js/pages/settings.js'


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
        [sys.executable, 'tools/probe_tooltip.py'],
        cwd=str(ROOT), capture_output=True, text=True,
        encoding='utf-8', errors='replace',
    )
    return out.returncode, (out.stdout or '') + (out.stderr or '')


# 每条：(文件, 标签, 原文片段, 替换片段, 要跑的 unittest, 是否也跑 GUI 探针)
TRIALS = [
    (
        COMPONENTS,
        '① components.js 去掉 Escape 隐藏分支',
        '      if (e.key === "Escape") hideTip();\n',
        '      /* 反向验证：去掉 Escape 隐藏 */\n',
        ('tests.test_tooltip',),
        True,
    ),
    (
        APP,
        '② app.js 去掉 bindTips 启动调用',
        '    A.components.bindTips();\n',
        '    /* 反向验证：不挂 tooltip 委托 */\n',
        ('tests.test_tooltip',),
        False,
    ),
    (
        SETTINGS,
        '③ settings.js OCR 翻译集成改回常显 .subsec-hint 并去掉 ⓘ',
        '      C.subsec("🔗", "OCR 翻译集成 " + C.info("设置各功能识别出的文字是否自动翻译", "OCR 翻译集成说明"), integRows)\n',
        '      C.subsec("🔗", "OCR 翻译集成", integRows, "设置各功能识别出的文字是否自动翻译")\n',
        ('tests.test_tooltip',),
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
    code, _ = run_unittest('tests.test_tooltip')
    print(f'还原后复测: {"OK" if code == 0 else "FAILED"}')
    return 0 if ok and code == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
