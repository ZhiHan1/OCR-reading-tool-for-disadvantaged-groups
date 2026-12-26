"""最严格验证：设 sensevoice → 跑完整测试套件 → 检查是否被改写（KB-GOT-018）。

上一轮逐项排查都没发现改写点，但现象确实出现过一次。
用「完整测试套件 + 真实 worker 启动」重放，确认能否复现。
"""
from __future__ import annotations

import io
import pathlib
import re
import subprocess
import sys
import time

import yaml

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

ROOT = pathlib.Path(__file__).resolve().parent.parent
CFG = ROOT / 'config.yaml'


def state() -> tuple:
    raw = CFG.read_bytes()
    s = raw.decode('utf-8')
    m = re.search(r'  backend_engine:\s*(\S+)', s)
    return (m.group(1) if m else '?'), CFG.stat().st_mtime


def set_engine(value: str) -> None:
    s = CFG.read_bytes().decode('utf-8')
    s2 = re.sub(r'(  backend_engine: )\S+', r'\g<1>' + value, s, count=1)
    CFG.write_bytes(s2.encode('utf-8'))


def run(label: str, args: list) -> bool:
    eng0, mt0 = state()
    t0 = time.time()
    p = subprocess.run(args, capture_output=True, text=True, encoding='utf-8',
                       errors='replace', cwd=str(ROOT), timeout=1800)
    eng1, mt1 = state()
    changed = (eng0 != eng1) or (mt0 != mt1)
    print(f'{label:42s} {"⚠ 被改写" if changed else "OK"}  '
          f'({eng0}->{eng1}, {time.time() - t0:.0f}s)')
    if changed:
        print('   最后几行 stderr:')
        for ln in [x for x in (p.stderr or '').splitlines() if x.strip()][-5:]:
            print('     ', ln[:120])
    return not changed


def main() -> int:
    set_engine('sensevoice')
    print(f'初始: {state()[0]}')
    print()

    ok = True
    ok = run('完整单元测试套件',
             [sys.executable, '-m', 'unittest', 'discover', '-s', 'tests']) and ok
    ok = run('verify_vad_e2e（真实 feed 链路）',
             [sys.executable, 'tools/verify_vad_e2e.py']) and ok
    ok = run('verify_idle_reload（真实 worker 启动×4）',
             [sys.executable, 'tools/verify_idle_reload.py']) and ok
    ok = run('measure_worker_boot2（三档 worker）',
             [sys.executable, 'tools/measure_worker_boot2.py']) and ok

    print()
    final = state()[0]
    print(f'最终: {final}')
    if final != 'sensevoice':
        print('\n✗ 被改回，需要继续定位')
        return 1
    print('\n✓ 全部操作后仍保持 sensevoice —— 用户设置不会被测试/工具覆盖')
    return 0


if __name__ == '__main__':
    sys.exit(main())
