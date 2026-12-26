"""实测真实应用启动后的**全部进程**内存（KB-PERF-018）。

**用户反馈**：实际内存占用不止 300 多 MB，应该还拉起了别的东西。

之前的测量只测了 `qt_web.voice_worker` 一个子进程，
但用户看到的是任务管理器里的**整个应用**——
PySide6 + QWebEngine 会拉起多个进程（渲染进程、GPU 进程等）。

本脚本启动真实应用，枚举整棵进程树，逐个报告内存。
"""
from __future__ import annotations

import io
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')


def snapshot(pid: int) -> list[dict]:
    """枚举 pid 及其所有后代进程。"""
    try:
        import psutil
    except ImportError:
        return []
    try:
        parent = psutil.Process(pid)
    except psutil.NoSuchProcess:
        return []
    rows = []
    procs = [parent] + parent.children(recursive=True)
    for p in procs:
        try:
            info = p.memory_info()
            name = p.name()
            cmd = ' '.join(p.cmdline())[:110]
            rows.append({'pid': p.pid, 'name': name,
                         'rss': info.rss / 1048576,
                         'private': getattr(info, 'private', info.rss) / 1048576,
                         'cmd': cmd})
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return rows


def main() -> int:
    try:
        import psutil  # noqa: F401
    except ImportError:
        print('需要 psutil')
        return 1

    print('启动真实应用（web_entry.py）…', flush=True)
    log = ROOT / '.cache' / '_app_boot.log'
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open('w', encoding='utf-8', errors='replace') as fh:
        p = subprocess.Popen([sys.executable, 'web_entry.py'],
                             stdout=fh, stderr=subprocess.STDOUT,
                             cwd=str(ROOT))
    try:
        # 等窗口起来
        for _ in range(40):
            time.sleep(1)
            rows = snapshot(p.pid)
            if len(rows) >= 4:
                break
        time.sleep(6)      # 让 QWebEngine 各进程稳定下来
        rows = snapshot(p.pid)

        print()
        print('=' * 96)
        print('应用进程树（启动后约 10 秒，静置状态）')
        print('=' * 96)
        rows.sort(key=lambda r: -r['rss'])
        total = 0.0
        print(f'{"PID":>7} {"进程名":<32} {"RSS":>9} {"私有":>9}  命令')
        print('-' * 96)
        for r in rows:
            total += r['rss']
            print(f'{r["pid"]:>7} {r["name"][:32]:<32} '
                  f'{r["rss"]:>7.0f}MB {r["private"]:>7.0f}MB  {r["cmd"][:40]}')
        print('-' * 96)
        print(f'{"合计":>7} {"":<32} {total:>7.0f}MB')

        # 归类
        print()
        print('按类型归类：')
        by_type: dict[str, float] = {}
        for r in rows:
            n = r['name'].lower()
            if 'qtwebengineprocess' in n or 'qtwebengine' in n:
                key = 'QtWebEngine 子进程（网页渲染/GPU）'
            elif 'ocr_voiceworker' in n or 'voice_worker' in n:
                key = '语音 worker'
            elif 'python' in n:
                key = '主程序（Python/PySide6）'
            else:
                key = r['name']
            by_type[key] = by_type.get(key, 0.0) + r['rss']
        for k, v in sorted(by_type.items(), key=lambda x: -x[1]):
            print(f'  {k:<40} {v:>8.0f} MB')
        print()
        print(f'  {"总计":<40} {total:>8.0f} MB')

        print()
        print('日志尾部（看是否偷偷加载了什么）:')
        try:
            tail = log.read_text(encoding='utf-8', errors='replace').splitlines()[-15:]
            for ln in tail:
                print('  ', ln[:120])
        except OSError:
            pass
    finally:
        try:
            for child in psutil.Process(p.pid).children(recursive=True):
                try:
                    child.kill()
                except Exception:
                    pass
            p.kill()
            p.wait(timeout=10)
        except Exception:
            pass
    return 0


if __name__ == '__main__':
    sys.exit(main())
