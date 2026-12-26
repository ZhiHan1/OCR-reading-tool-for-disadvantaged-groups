"""完整内存画像：应用 + 语音 worker 同时在线（KB-PERF-018）。

**用户反馈**：实际占用不止 300 多 MB，后台还拉起了别的东西。

已查明应用自身就有两块大头：
1. 主进程里的 **QtWebEngine（Chromium 浏览器引擎）**——界面是 QWebEngineView
2. 独立的 `QtWebEngineProcess.exe`（渲染/GPU 子进程）

本脚本测「应用启动 → 语音可用」的完整占用，并列出每一项。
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


def snapshot(root_pid: int) -> list[dict]:
    import psutil
    try:
        parent = psutil.Process(root_pid)
    except psutil.NoSuchProcess:
        return []
    rows = []
    for p in [parent] + parent.children(recursive=True):
        try:
            info = p.memory_info()
            rows.append({
                'pid': p.pid,
                'name': p.name(),
                'rss': info.rss / 1048576,
                'private': getattr(info, 'private', info.rss) / 1048576,
            })
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return rows


def classify(row: dict) -> str:
    n = row['name'].lower()
    if 'qtwebengineprocess' in n:
        return 'QtWebEngineProcess（网页渲染/GPU 子进程）'
    if 'python' in n:
        return '主程序（Python + PySide6 + QtWebEngine 浏览器引擎）'
    return row['name']


def main() -> int:
    import psutil

    log = ROOT / '.cache' / '_full_boot.log'
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open('w', encoding='utf-8', errors='replace') as fh:
        app = subprocess.Popen([sys.executable, 'web_entry.py'],
                               stdout=fh, stderr=subprocess.STDOUT, cwd=str(ROOT))
    worker_rows = []
    try:
        for _ in range(40):
            time.sleep(1)
            if len(snapshot(app.pid)) >= 2:
                break
        time.sleep(6)
        base_rows = snapshot(app.pid)

        # 语音 worker 是懒启动的。这里单独起一个加载了模型的 worker 来代表
        # 「用过一次语音后」的状态，再与主程序合计。
        print('启动语音 worker（加载 SenseVoice 模型）…', flush=True)
        WRAPPER = r'''
import sys
sys.path.insert(0, {root!r})
import core.config_manager as cm
_o = cm.reload_config
def _p():
    c = _o(); c.set("asr", "backend_engine", value="sensevoice"); return c
cm.reload_config = _p
import qt_web.voice_pipeline as vp
vp.reload_config = _p
from qt_web.voice_worker import main
main()
'''
        wpath = ROOT / '.cache' / '_full_worker.py'
        wpath.write_text(WRAPPER.format(root=str(ROOT)), encoding='utf-8')
        w = subprocess.Popen([sys.executable, '-u', str(wpath)],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, cwd=str(ROOT),
                             text=True, encoding='utf-8', errors='replace')
        model = {'id': 'paraformer_large', 'name': 'Paraformer-Large',
                 'path': str(ROOT / '模型' / '语音' / 'paraformer-large')}
        w.stdin.write(json.dumps({'command': 'load', 'session': 1, 'model': model},
                                 ensure_ascii=False) + '\n')
        w.stdin.flush()
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < 90:
            line = w.stdout.readline()
            if not line:
                break
            if line.strip().startswith('{') and '"model"' in line:
                break
        time.sleep(1)
        worker_rows = snapshot(w.pid)

    finally:
        for pid in (app.pid,):
            try:
                for c in psutil.Process(pid).children(recursive=True):
                    try:
                        c.kill()
                    except Exception:
                        pass
                psutil.Process(pid).kill()
            except Exception:
                pass
        try:
            for c in psutil.Process(w.pid).children(recursive=True):
                try:
                    c.kill()
                except Exception:
                    pass
            w.kill()
        except Exception:
            pass

    # 汇总
    print()
    print('=' * 84)
    print('完整内存画像')
    print('=' * 84)
    print(f'{"类型":<48} {"RSS":>9} {"私有":>9}')
    print('-' * 84)
    total_rss = total_priv = 0.0
    for r in sorted(base_rows, key=lambda x: -x['rss']):
        total_rss += r['rss']
        total_priv += r['private']
        print(f'{classify(r):<48} {r["rss"]:>7.0f}MB {r["private"]:>7.0f}MB')
    app_rss, app_priv = total_rss, total_priv

    if worker_rows:
        w_rss = sum(r['rss'] for r in worker_rows)
        w_priv = sum(r['private'] for r in worker_rows)
        print(f'{"语音 worker（模型已加载）":<48} {w_rss:>7.0f}MB {w_priv:>7.0f}MB')
        total_rss += w_rss
        total_priv += w_priv

    print('-' * 84)
    print(f'{"合计":<48} {total_rss:>7.0f}MB {total_priv:>7.0f}MB')
    print()
    print(f'应用自身（不含语音）: {app_rss:.0f} MB')
    if worker_rows:
        print(f'语音 worker:        {sum(r["rss"] for r in worker_rows):.0f} MB')
    return 0


if __name__ == '__main__':
    sys.exit(main())
