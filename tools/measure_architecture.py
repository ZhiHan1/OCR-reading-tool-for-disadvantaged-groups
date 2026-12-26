"""架构评审用：测启动各阶段耗时与线程/进程画像（KB-ARC-007）。

**为什么测这个**：架构优化最容易踩的坑是「凭感觉改」。
启动慢到底是 Python 导入、Qt 初始化、还是后端装配？必须分段测出来。

测量：
1. 关键模块的导入耗时（逐个独立进程测冷启动）
2. 真实应用启动到窗口可见的分段耗时
3. 启动后常驻的线程与进程数量
"""
from __future__ import annotations

import io
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

IMPORTS = [
    ('PySide6.QtCore', 'import PySide6.QtCore'),
    ('PySide6.QtWidgets', 'import PySide6.QtWidgets'),
    ('PySide6.QtWebEngineWidgets', 'import PySide6.QtWebEngineWidgets'),
    ('numpy', 'import numpy'),
    ('yaml', 'import yaml'),
    ('core.config_manager', 'import core.config_manager'),
    ('core.ocr_engine', 'import core.ocr_engine'),
    ('core.tts', 'import core.tts'),
    ('core.translation_service', 'import core.translation_service'),
    ('utils.env_limits', 'import utils.env_limits'),
    ('qt_web.api', 'import qt_web.api'),
    ('qt_web.main', 'import qt_web.main'),
]


def time_import(stmt: str) -> float | None:
    code = (
        'import time, sys\n'
        f'sys.path.insert(0, {str(ROOT)!r})\n'
        'from utils.env_limits import apply_runtime_limits\n'
        'apply_runtime_limits()\n'
        't0 = time.perf_counter()\n'
        f'{stmt}\n'
        'print(time.perf_counter() - t0)\n'
    )
    p = subprocess.run([sys.executable, '-c', code], capture_output=True,
                       text=True, encoding='utf-8', errors='replace',
                       cwd=str(ROOT), timeout=300)
    for line in reversed((p.stdout or '').splitlines()):
        try:
            return float(line.strip())
        except ValueError:
            continue
    return None


def baseline() -> float | None:
    code = (
        'import time, sys\n'
        f'sys.path.insert(0, {str(ROOT)!r})\n'
        't0 = time.perf_counter()\n'
        'print(time.perf_counter() - t0)\n'
    )
    t0 = time.perf_counter()
    p = subprocess.run([sys.executable, '-c', code], capture_output=True,
                       text=True, cwd=str(ROOT), timeout=120)
    return time.perf_counter() - t0


def main() -> int:
    print('=' * 74)
    print('一、导入耗时（各自独立冷启动进程，含解释器启动）')
    print('=' * 74)
    print(f'{"模块":<32} {"耗时":>10} {"净增":>10}')
    print('-' * 74)
    prev = 0.0
    rows = []
    for label, stmt in IMPORTS:
        sec = time_import(stmt)
        if sec is None:
            print(f'{label:<32} {"失败":>10}')
            continue
        rows.append((label, sec))
        print(f'{label:<32} {sec * 1000:>8.0f} ms {sec * 1000 - prev * 1000:>+9.0f} ms')
        prev = sec

    print()
    print('=' * 74)
    print('二、真实应用启动 + 线程/进程画像')
    print('=' * 74)
    log = ROOT / '.cache' / '_arch_boot.log'
    log.parent.mkdir(parents=True, exist_ok=True)
    t0 = time.perf_counter()
    with log.open('w', encoding='utf-8', errors='replace') as fh:
        app = subprocess.Popen([sys.executable, 'web_entry.py'],
                               stdout=fh, stderr=subprocess.STDOUT, cwd=str(ROOT))
    try:
        import psutil
        proc = psutil.Process(app.pid)
        first_threads = None
        for _ in range(40):
            time.sleep(1)
            if proc.is_running() and len(proc.threads()) > 3:
                first_threads = time.perf_counter() - t0
                break
        time.sleep(5)
        elapsed = time.perf_counter() - t0
        threads = proc.threads()
        print(f'  启动到主进程多线程（Qt 起来）约 {first_threads:.2f} s' if first_threads
              else '  未能判定 Qt 起来的时间')
        print(f'  {elapsed:.1f} 秒后：主进程线程数 {len(threads)}')
        for th in threads:
            print(f'    tid={th.id}')
        kids = proc.children(recursive=True)
        print(f'  子进程 {len(kids)} 个：')
        for c in kids:
            try:
                print(f'    {c.name()} pid={c.pid} '
                      f'{c.memory_info().rss / 1048576:.0f} MB')
            except Exception:
                print(f'    pid={c.pid}（已退出）')
    finally:
        try:
            for c in psutil.Process(app.pid).children(recursive=True):
                try:
                    c.kill()
                except Exception:
                    pass
            app.kill()
        except Exception:
            pass

    print()
    print('日志尾部：')
    try:
        tail = log.read_text(encoding='utf-8', errors='replace').splitlines()[-20:]
        for ln in tail:
            print('  ', ln[:120])
    except OSError:
        pass
    return 0


if __name__ == '__main__':
    sys.exit(main())
