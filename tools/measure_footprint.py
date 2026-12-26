"""后台总占用与模型切换耗时（KB-PERF-017）。

回答用户两个问题：
1. **模型切换/加载速度能不能提升**
2. **后台占用能不能优化**

测量三项：
- GUI 主进程常驻内存（不含语音）
- 语音 worker 加载后的内存
- 空闲（未录音）时的内存
- 切换引擎的实际耗时（当前实现：杀进程 + 重启 + 加载）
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


def measure_idle_worker(engine: str) -> dict:
    """启动 worker 加载模型，然后空闲 3 秒看内存是否稳定。"""
    WRAPPER = r'''
import sys, json, time
root = {root!r}
engine = {engine!r}
sys.path.insert(0, root)
import core.config_manager as cm
_o = cm.reload_config
def _p():
    c = _o(); c.set("asr", "backend_engine", value=engine); return c
cm.reload_config = _p
import qt_web.voice_pipeline as vp
vp.reload_config = _p
from qt_web.voice_worker import main
main()
'''
    wrapper = ROOT / '.cache' / f'_idle_{engine}.py'
    wrapper.parent.mkdir(parents=True, exist_ok=True)
    wrapper.write_text(WRAPPER.format(root=str(ROOT), engine=engine), encoding='utf-8')

    model = {'id': 'paraformer_large', 'name': 'Paraformer-Large',
             'path': str(ROOT / '模型' / '语音' / 'paraformer-large')}
    cmd = json.dumps({'command': 'load', 'session': 1, 'model': model},
                     ensure_ascii=False) + '\n'

    t0 = time.perf_counter()
    p = subprocess.Popen([sys.executable, '-u', str(wrapper)],
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.DEVNULL, cwd=str(ROOT),
                         text=True, encoding='utf-8', errors='replace')
    ready = None
    try:
        p.stdin.write(cmd)
        p.stdin.flush()
        deadline = time.perf_counter() + 120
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
                ready = time.perf_counter() - t0
                break

        import psutil
        proc = psutil.Process(p.pid)
        time.sleep(2)
        idle_mem = proc.memory_info().rss / 1048576
    finally:
        p.kill()
        try:
            p.wait(timeout=5)
        except Exception:
            pass
    return {'engine': engine, 'ready_s': ready, 'idle_mb': idle_mem}


def measure_gui_memory() -> dict | None:
    """主 GUI 进程内存（不含语音 worker）。"""
    script = ROOT / '.cache' / '_gui_mem.py'
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_text(
        'import sys, gc\n'
        'sys.path.insert(0, r"' + str(ROOT) + '")\n'
        'import psutil\n'
        'p = psutil.Process()\n'
        'gc.collect()\n'
        'base = p.memory_info().rss / 1048576\n'
        'import qt_web.main\n'
        'gc.collect()\n'
        'after = p.memory_info().rss / 1048576\n'
        'import json\n'
        'print(json.dumps({"base": base, "after_import": after}))\n',
        encoding='utf-8')
    r = subprocess.run([sys.executable, str(script)], capture_output=True,
                       text=True, encoding='utf-8', errors='replace', cwd=str(ROOT))
    for line in reversed((r.stdout or '').splitlines()):
        if line.strip().startswith('{'):
            try:
                return json.loads(line)
            except json.JSONDecodeError:
                continue
    return None


def measure_switch_cost(from_engine: str, to_engine: str) -> float:
    """模拟切换引擎：当前实现是杀旧进程 + 起新进程 + 加载新模型。"""
    t0 = time.perf_counter()
    # 旧进程加载（模拟已在使用）
    measure_idle_worker(from_engine)
    # 切换：新进程加载
    r = measure_idle_worker(to_engine)
    return (r['ready_s'] or 0)


def main() -> int:
    print('=' * 74)
    print('一、后台内存占用')
    print('=' * 74)
    for engine, label in (('sensevoice', 'SenseVoice'),
                          ('paraformer_onnx', 'Paraformer-ONNX'),
                          ('funasr', 'Paraformer+PyTorch')):
        print(f'测量 {label} …', flush=True)
        r = measure_idle_worker(engine)
        print(f'  worker 加载后空闲占用: {r["idle_mb"]:.0f} MB   '
              f'（加载 {r["ready_s"]:.2f} s）')

    print()
    gui = measure_gui_memory()
    if gui:
        print(f'主 GUI 进程（导入后）: {gui["after_import"]:.0f} MB')

    print()
    print('=' * 74)
    print('二、引擎切换耗时（当前实现：杀进程 + 重启 + 加载）')
    print('=' * 74)
    t = measure_switch_cost('sensevoice', 'paraformer_onnx')
    print(f'  SenseVoice -> Paraformer-ONNX: {t:.2f} s')
    t = measure_switch_cost('paraformer_onnx', 'sensevoice')
    print(f'  Paraformer-ONNX -> SenseVoice: {t:.2f} s')
    return 0


if __name__ == '__main__':
    sys.exit(main())
