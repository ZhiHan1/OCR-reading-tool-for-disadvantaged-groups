"""量化「第一次点麦克风要等多久」（KB-PERF-016）。

**之前测错了什么**：`tools/verify_sensevoice.py` 只测 `rec.load()`
（约 1.4 秒），但用户实际等待的是**整个 worker 子进程冷启动**：
Python 解释器启动 + import numpy/sherpa_onnx + 模型加载 + VAD 加载。

本脚本测三段：
1. Python 启动到可以执行代码（`python -c pass`）
2. 导入依赖（numpy / sherpa_onnx / funasr / torch）
3. 模型加载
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


def run_child(code: str, timeout: int = 180) -> tuple[float, str]:
    t0 = time.perf_counter()
    p = subprocess.run([sys.executable, '-c', code], capture_output=True,
                       text=True, encoding='utf-8', errors='replace', cwd=str(ROOT),
                       timeout=timeout)
    return time.perf_counter() - t0, (p.stdout or '') + (p.stderr or '')


def main() -> int:
    print('=' * 70)
    print('Python 进程冷启动时间（含解释器初始化）')
    print('=' * 70)
    for i in range(3):
        sec, _ = run_child('pass')
        print(f'  第 {i + 1} 次 `python -c pass`: {sec * 1000:.0f} ms')

    print()
    print('=' * 70)
    print('各依赖的导入耗时（每项独立进程，冷启动）')
    print('=' * 70)
    imports = [
        ('numpy', 'import numpy'),
        ('sherpa_onnx', 'import sherpa_onnx'),
        ('sounddevice', 'import sounddevice'),
        ('funasr（含 torch）', 'import funasr'),
        ('torch', 'import torch'),
    ]
    base, _ = run_child('pass')
    for name, stmt in imports:
        sec, out = run_child(stmt)
        if 'Traceback' in out or 'Error' in out[:200]:
            print(f'  {name:22s}: 不可用')
            continue
        print(f'  {name:22s}: {sec * 1000:6.0f} ms  （净增 {(sec - base) * 1000:.0f} ms）')

    print()
    print('=' * 70)
    print('语音 worker 真实冷启动 → 模型就绪（用户实际等待）')
    print('=' * 70)

    CHILD = r'''
import json, sys, time, os
sys.path.insert(0, sys.argv[1] if len(sys.argv) > 1 else ".")
t_start = time.perf_counter()
import numpy as np
from core import asr_sensevoice
src = asr_sensevoice.resolve_sources(".")
rec = asr_sensevoice.SenseVoiceRecognizer(src)
ok = rec.load() is not None
print(json.dumps({"ok": ok, "total_s": time.perf_counter() - t_start}))
'''
    script = ROOT / '.cache' / '_coldstart.py'
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_text(CHILD, encoding='utf-8')

    for engine in ('sensevoice', 'paraformer_onnx'):
        t0 = time.perf_counter()
        p = subprocess.run([sys.executable, str(script), str(ROOT)],
                           capture_output=True, text=True, encoding='utf-8',
                           errors='replace', cwd=str(ROOT))
        wall = time.perf_counter() - t0
        data = None
        for line in (p.stdout or '').splitlines():
            if line.strip().startswith('{'):
                data = json.loads(line)
        inner = f'{data["total_s"]:.2f} s' if data else '失败'
        print(f'  {engine:18s}: 内部 {inner} / 墙钟 {wall:.2f} s')

    print()
    print('说明：墙钟包含 Python 解释器启动 + 进程创建，是用户按麦克风后')
    print('     真正要等的时间；内部那段只是「导入后到模型就绪」。')
    return 0


if __name__ == '__main__':
    sys.exit(main())
