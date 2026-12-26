"""实测 onnxruntime 线程数对内存与速度的影响（KB-ASR-020）。

**背景**：DSH 默认 `threads: 2`。这既是 CPU 考虑，也影响内存——
ONNX Runtime 按线程分配 arena / 内存池，线程越多常驻内存越大。

用户的诉求是「内存优化很重要」，所以必须用数据决定默认值，
而不是照抄。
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

CHILD = r'''
import json, sys, time, os
threads = int(sys.argv[1])
sys.path.insert(0, sys.argv[2])
import psutil

from core import asr_sensevoice
from tools.verify_sensevoice import read_wav

proc = psutil.Process()
base = proc.memory_info().rss

src = asr_sensevoice.resolve_sources(sys.argv[2])
rec = asr_sensevoice.SenseVoiceRecognizer(src, threads=threads)
t0 = time.perf_counter()
ok = rec.load() is not None
load_s = time.perf_counter() - t0
if not ok:
    print(json.dumps({"threads": threads, "error": rec.load_error()}))
    sys.exit(0)

after_load = proc.memory_info().rss
audio = read_wav(os.path.join(sys.argv[2], "tests", "data", "asr_zh_a.wav"))
# 预热
rec.transcribe(audio)
# 计时 5 次
t0 = time.perf_counter()
for _ in range(5):
    rec.transcribe(audio)
per = (time.perf_counter() - t0) / 5
after_runs = proc.memory_info().rss

print(json.dumps({
    "threads": threads,
    "load_s": load_s,
    "base_mb": base / 1048576,
    "after_load_mb": after_load / 1048576,
    "after_runs_mb": after_runs / 1048576,
    "per_infer_ms": per * 1000,
}))
'''


def probe(threads: int) -> dict:
    script = ROOT / '.cache' / '_thread_probe.py'
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_text(CHILD, encoding='utf-8')
    p = subprocess.run([sys.executable, str(script), str(threads), str(ROOT)],
                       capture_output=True, text=True, encoding='utf-8', errors='replace')
    for line in reversed((p.stdout or '').splitlines()):
        line = line.strip()
        if line.startswith('{'):
            try:
                return json.loads(line)
            except json.JSONDecodeError:
                continue
    return {'threads': threads, 'error': (p.stderr or '无输出')[-300:]}


def main() -> int:
    cpu = __import__('os').cpu_count()
    print(f'本机 CPU 逻辑核心: {cpu}')
    print()

    results = []
    for n in (1, 2, 4):
        print(f'测量 threads={n} …', flush=True)
        results.append(probe(n))

    print()
    print('| 线程 | 加载 | 加载后 RSS | 跑完 RSS | 单次推理 |')
    print('| --- | --- | --- | --- | --- |')
    for r in results:
        if r.get('error'):
            print(f'| {r["threads"]} | 失败: {str(r["error"])[:50]} | — | — | — |')
            continue
        print(f'| {r["threads"]} | {r["load_s"]:.2f} s | {r["after_load_mb"]:.0f} MB '
              f'| {r["after_runs_mb"]:.0f} MB | {r["per_infer_ms"]:.0f} ms |')

    valid = [r for r in results if not r.get('error')]
    if len(valid) >= 2:
        print()
        best_mem = min(valid, key=lambda r: r['after_runs_mb'])
        best_spd = min(valid, key=lambda r: r['per_infer_ms'])
        print(f'内存最省: threads={best_mem["threads"]} '
              f'({best_mem["after_runs_mb"]:.0f} MB)')
        print(f'速度最快: threads={best_spd["threads"]} '
              f'({best_spd["per_infer_ms"]:.0f} ms/次)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
