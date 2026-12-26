"""排查：谁把 config.yaml 的 backend_engine 改回去了（KB-GOT-018）。

**背景**：把 config.yaml 设为 `sensevoice` 后，跑完一批测试，
发现又变回 `funasr`。用户设置被莫名覆盖是严重问题，必须定位。

做法：设成 sensevoice → 逐段运行可疑操作 → 每步后检查文件值。
"""
from __future__ import annotations

import io
import pathlib
import subprocess
import sys
import time

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

ROOT = pathlib.Path(__file__).resolve().parent.parent
CFG = ROOT / 'config.yaml'


def read_engine() -> str:
    import yaml
    try:
        d = yaml.safe_load(CFG.read_text(encoding='utf-8'))
        return str((d or {}).get('asr', {}).get('backend_engine'))
    except Exception as e:  # noqa: BLE001
        return f'<读取失败 {e}>'


def set_engine(value: str) -> None:
    import yaml
    s = CFG.read_bytes().decode('utf-8')
    import re
    # 保持原有写法，只替换值
    s2 = re.sub(r'(  backend_engine: )\S+', r'\g<1>' + value, s, count=1)
    CFG.write_bytes(s2.encode('utf-8'))


def mtime() -> str:
    return time.strftime('%H:%M:%S', time.localtime(CFG.stat().st_mtime))


def step(label: str, code: str) -> bool:
    before = read_engine()
    mt_before = mtime()
    t0 = time.time()
    p = subprocess.run([sys.executable, '-c', code], capture_output=True,
                       text=True, encoding='utf-8', errors='replace',
                       cwd=str(ROOT), timeout=300)
    after = read_engine()
    mt_after = mtime()
    changed = (before != after) or (mt_before != mt_after)
    flag = '⚠ 文件被改写' if changed else 'OK 未改动'
    print(f'  {label:44s} {flag}  ({after}, mtime {mt_after}, {time.time() - t0:.1f}s)')
    if changed and p.stderr.strip():
        err = [ln for ln in p.stderr.splitlines() if ln.strip()][-2:]
        for ln in err:
            print(f'       {ln[:110]}')
    return not changed


def main() -> int:
    set_engine('sensevoice')
    print(f'初始设置: backend_engine = {read_engine()} (mtime {mtime()})')
    print()

    cases = [
        ('import core.config_manager', 'import core.config_manager'),
        ('get_config()', 'from core.config_manager import get_config; get_config()'),
        ('reload_config()', 'from core.config_manager import reload_config; reload_config()'),
        ('导入 voice_pipeline', 'import qt_web.voice_pipeline'),
        ('导入 voice_worker', 'import qt_web.voice_worker'),
        ('导入 qt_web.main', 'import qt_web.main'),
        ('导入 qt_web.api', 'import qt_web.api'),
        ('run tests.test_vad_selection',
         'import unittest; unittest.main(module=None, argv=["x","tests.test_vad_selection","-q"], exit=False)'),
        ('run tests.test_paraformer_onnx',
         'import unittest; unittest.main(module=None, argv=["x","tests.test_paraformer_onnx","-q"], exit=False)'),
        ('run tests.test_default_engine',
         'import unittest; unittest.main(module=None, argv=["x","tests.test_default_engine","-q"], exit=False)'),
    ]

    all_ok = True
    for label, code in cases:
        all_ok = step(label, code) and all_ok

    print()
    print('最终: backend_engine =', read_engine())
    if not all_ok:
        print('\n有操作改写了 config.yaml —— 需要定位到具体调用点。')
    else:
        print('\n以上操作均未改写 config.yaml。')
    return 0 if all_ok else 1


if __name__ == '__main__':
    sys.exit(main())
