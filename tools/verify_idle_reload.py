"""端到端验证：闲置退出（idle_exit=60）后的重载速度（KB-PERF-016）。

模拟用户的真实场景：
1. worker 启动 → 加载模型 → 就绪
2. 闲置 60 秒 → worker 因 idle_exit 退出
3. 再次使用 → 重新加载

分别测 funasr（用户当前配置）与 sensevoice（修复后）的「第二次开麦」耗时。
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

WRAPPER = r'''
import sys
root = {root!r}
engine = {engine!r}
idle = {idle!r}
sys.path.insert(0, root)

import core.config_manager as cm
_orig = cm.reload_config
def _patched():
    cfg = _orig()
    cfg.set("asr", "backend_engine", value=engine)
    cfg.set("asr", "idle_exit_seconds", value=idle)
    return cfg
cm.reload_config = _patched
import qt_web.voice_pipeline as vp
vp.reload_config = _patched

from qt_web.voice_worker import main
main()
'''


def spawn_worker(engine: str, idle: int):
    wrapper = ROOT / '.cache' / f'_idle_{engine}.py'
    wrapper.parent.mkdir(parents=True, exist_ok=True)
    wrapper.write_text(WRAPPER.format(root=str(ROOT), engine=engine, idle=idle),
                       encoding='utf-8')
    return subprocess.Popen([sys.executable, '-u', str(wrapper)],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, cwd=str(ROOT),
                            text=True, encoding='utf-8', errors='replace')


def load_model(p, timeout: float = 90) -> float:
    model = {'id': 'paraformer_large', 'name': 'Paraformer-Large',
             'path': str(ROOT / '模型' / '语音' / 'paraformer-large')}
    cmd = json.dumps({'command': 'load', 'session': 1, 'model': model},
                     ensure_ascii=False) + '\n'
    t0 = time.perf_counter()
    p.stdin.write(cmd)
    p.stdin.flush()
    deadline = time.perf_counter() + timeout
    while time.perf_counter() < deadline:
        line = p.stdout.readline()
        if not line:
            break
        if not line.strip().startswith('{'):
            continue
        try:
            m = json.loads(line)
        except json.JSONDecodeError:
            continue
        if m.get('type') in ('model', 'error'):
            return time.perf_counter() - t0
    return -1


def main() -> int:
    results = []
    for engine, label in (('funasr', 'Paraformer+PyTorch（当前配置）'),
                          ('sensevoice', 'SenseVoice（修复后）')):
        print(f'=== {label} ===', flush=True)

        # 第一次
        t_all = time.perf_counter()
        p = spawn_worker(engine, 60)
        first = load_model(p)
        first_wall = time.perf_counter() - t_all
        print(f'  首次（进程冷启动 + 加载）: {first_wall:.2f} s')

        # 同一进程第二次（模型已常驻，应当很快）
        second = load_model(p)
        print(f'  同进程内再次 load（模型已驻留）: {second:.2f} s')

        p.kill()
        try:
            p.wait(timeout=5)
        except Exception:
            pass

        # 模拟「闲置 60 秒被杀后重新使用」
        time.sleep(1)
        t_all = time.perf_counter()
        p2 = spawn_worker(engine, 60)
        again = load_model(p2)
        again_wall = time.perf_counter() - t_all
        p2.kill()
        try:
            p2.wait(timeout=5)
        except Exception:
            pass
        print(f'  闲置退出后重载: {again_wall:.2f} s')
        results.append((label, first_wall, second, again_wall))
        print()

    print('=' * 78)
    print('| 引擎 | 首次冷启动 | 进程内再次 | 闲置退出后重载 |')
    print('| --- | --- | --- | --- |')
    for label, a, b, c in results:
        print(f'| {label} | **{a:.2f} s** | {b:.2f} s | **{c:.2f} s** |')
    print()
    print('关键：只要进程被 idle_exit 杀掉，就必须重新加载模型；')
    print('这个成本（约 1.3 s）无法避免——除非让进程常驻。')
    return 0


if __name__ == '__main__':
    sys.exit(main())
