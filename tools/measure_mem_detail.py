"""查清 worker 的「私有内存 802 MB vs RSS 344 MB」差额（KB-PERF-018）。

**用户反馈**：实际占用不止 300 多 MB。

上一测发现 worker 提交量（private/commit）高达 802 MB，
而常驻物理内存（RSS）只有 344 MB。差 458 MB。

可能是：
1. onnxruntime 的 arena 分配器预留了大块地址空间；
2. 或 psutil 的 private 在 Windows 上统计口径不同。

本脚本同时报告 rss / vms / private / uss，判定哪个才代表真实占用。
"""
from __future__ import annotations

import io
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

CHILD = r'''
import json, sys, os, gc
root = sys.argv[1]
sys.path.insert(0, root)
import psutil
proc = psutil.Process()

def snap(label):
    info = proc.memory_info()
    full = proc.memory_full_info()
    return {
        "label": label,
        "rss": info.rss / 1048576,
        "vms": info.vms / 1048576,
        "private": getattr(info, "private", 0) / 1048576,
        "uss": getattr(full, "uss", 0) / 1048576,
        "pss": getattr(full, "pss", 0) / 1048576,
    }

out = []
import numpy as np
gc.collect(); out.append(snap("导入 numpy/sherpa 前"))
import sherpa_onnx as so
gc.collect(); out.append(snap("导入 sherpa_onnx 后"))

md = os.path.join(root, "模型", "语音", "sensevoice-onnx")
rec = so.OfflineRecognizer.from_sense_voice(
    model=os.path.join(md, "model.int8.onnx"),
    tokens=os.path.join(md, "tokens.txt"),
    use_itn=True, language="auto", num_threads=2, provider="cpu", debug=False)
gc.collect(); out.append(snap("加载模型后"))

import wave
with wave.open(os.path.join(root, "tests", "data", "asr_zh_a.wav"), "rb") as w:
    frames = w.readframes(w.getnframes())
pcm = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
s = rec.create_stream(); s.accept_waveform(16000, pcm); rec.decode_stream(s)
_ = s.result.text
del s, pcm
gc.collect(); out.append(snap("跑一次推理后"))

print(json.dumps(out))
'''


def main() -> int:
    script = ROOT / '.cache' / '_mem_detail.py'
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_text(CHILD, encoding='utf-8')

    p = subprocess.run([sys.executable, str(script), str(ROOT)],
                       capture_output=True, text=True, encoding='utf-8',
                       errors='replace', timeout=300, cwd=str(ROOT))
    data = None
    for line in reversed((p.stdout or '').splitlines()):
        if line.strip().startswith('['):
            try:
                data = json.loads(line)
                break
            except json.JSONDecodeError:
                continue
    if not data:
        print('失败:', (p.stderr or '')[-700:])
        return 1

    print('=' * 88)
    print('worker 内存各口径对比（MB）')
    print('=' * 88)
    print(f'{"阶段":<22} {"RSS":>9} {"VMS":>10} {"私有提交":>10} {"USS":>9}')
    print('-' * 88)
    for d in data:
        print(f'{d["label"]:<22} {d["rss"]:>9.0f} {d["vms"]:>10.0f} '
              f'{d["private"]:>10.0f} {d["uss"]:>9.0f}')

    last = data[-1]
    print()
    print(f'最终：RSS {last["rss"]:.0f} MB / 私有提交 {last["private"]:.0f} MB '
          f'/ USS {last["uss"]:.0f} MB / 虚拟 {last["vms"]:.0f} MB')
    print()
    print('口径说明：')
    print('  RSS     实际驻留物理内存（任务管理器「工作集」含共享部分）')
    print('  USS     独占物理内存（最接近「这个进程真的占了多少」）')
    print('  私有提交 Windows PagefileUsage，含已提交未驻留的页')
    print('  VMS     虚拟地址空间，含 onnxruntime 预留但没用到的部分')
    print()
    diff = last['private'] - last['rss']
    if diff > 100:
        print(f'⚠ 私有提交比 RSS 高 {diff:.0f} MB —— 这部分多为预留/未驻留，')
        print('  任务管理器的「内存」列通常显示工作集或私有工作集，可能更高。')
    return 0


if __name__ == '__main__':
    sys.exit(main())
