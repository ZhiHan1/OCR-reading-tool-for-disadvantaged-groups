"""实测：ONNX 模型能否在进程内卸载并真正释放内存（KB-PERF-017）。

**为什么这个测试决定优化方向**：

KB-PERF-004 记录过「PyTorch 进程内卸载只回收约 125 MB」——
这是本项目选择「闲置就退进程」的原因。但那是 torch 的分配器行为。

**ONNX Runtime 可能不同**：如果 `del recognizer` 能真正把 298 MB 还给系统，
那么就有两条新优化路径：
1. **切换模型不必杀进程**（更快）
2. **闲置时释放模型但保留进程**（占用低 + 恢复快）

本脚本精确测量卸载前后的 RSS。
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
rss = lambda: proc.memory_info().rss / 1048576

import numpy as np
import sherpa_onnx as so
out = {"baseline": rss()}

model_dir = os.path.join(root, "模型", "语音", "sensevoice-onnx")

def load():
    return so.OfflineRecognizer.from_sense_voice(
        model=os.path.join(model_dir, "model.int8.onnx"),
        tokens=os.path.join(model_dir, "tokens.txt"),
        use_itn=True, language="auto", num_threads=2, provider="cpu", debug=False,
    )

rec = load()
out["loaded"] = rss()

# 先跑一次推理，让运行时分配完整
import wave
with wave.open(os.path.join(root, "tests", "data", "asr_zh_a.wav"), "rb") as w:
    frames = w.readframes(w.getnframes())
pcm = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
s = rec.create_stream(); s.accept_waveform(16000, pcm); rec.decode_stream(s)
_ = s.result.text
del s, pcm
gc.collect()
out["after_infer"] = rss()

# ① 单纯 del + gc
rec_ref = rec
del rec
gc.collect()
out["after_del"] = rss()

# ② 再显式调用 unload（如果支持）
try:
    rec_ref.unload()
except Exception:
    pass
del rec_ref
gc.collect()
out["after_unload"] = rss()

# ③ 尝试 malloc_trim 类操作（Windows 无此接口，用 SetProcessWorkingSetSize 挤内存）
try:
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.windll.kernel32
    handle = k32.GetCurrentProcess()
    k32.SetProcessWorkingSetSize(handle, ctypes.c_size_t(-1), ctypes.c_size_t(-1))
    gc.collect()
    out["after_trim"] = rss()
except Exception as e:
    out["after_trim"] = None

# ④ 再加载一次，看是否回到同一水位
rec2 = load()
gc.collect()
out["reloaded"] = rss()

print(json.dumps(out))
'''


def main() -> int:
    script = ROOT / '.cache' / '_unload_probe.py'
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_text(CHILD, encoding='utf-8')

    p = subprocess.run([sys.executable, str(script), str(ROOT)],
                       capture_output=True, text=True, encoding='utf-8',
                       errors='replace', timeout=300)
    data = None
    for line in reversed((p.stdout or '').splitlines()):
        if line.strip().startswith('{'):
            try:
                data = json.loads(line)
                break
            except json.JSONDecodeError:
                continue
    if not data:
        print('测量失败:')
        print((p.stderr or '')[-900:])
        return 1

    print('=' * 72)
    print('ONNX 模型进程内卸载实测')
    print('=' * 72)
    order = [
        ('baseline', '导入 numpy/sherpa_onnx 后'),
        ('loaded', '加载模型后'),
        ('after_infer', '跑完一次推理'),
        ('after_del', 'del recognizer + gc'),
        ('after_unload', '再调 unload() + gc'),
        ('after_trim', 'Windows 收缩工作集'),
        ('reloaded', '重新加载一次'),
    ]
    for key, label in order:
        val = data.get(key)
        if val is None:
            print(f'  {label:26s}: 不支持')
            continue
        print(f'  {label:26s}: {val:6.0f} MB')

    peak = data.get('after_infer', 0)
    freed = data.get('after_unload') or data.get('after_del') or peak
    base = data.get('baseline', 0)
    print()
    print(f'峰值 {peak:.0f} MB -> 卸载后 {freed:.0f} MB，实际释放 {peak - freed:.0f} MB')
    print(f'（基线 {base:.0f} MB，即理论下限）')

    reclaimed = peak - freed
    if reclaimed >= (peak - base) * 0.7:
        print('\n✓ ONNX 卸载能真正释放大部分内存 → 「卸载模型但保留进程」可行')
    else:
        print('\n✗ ONNX 卸载回收有限 → 仍需退进程，与 KB-PERF-004 的结论一致')
    return 0


if __name__ == '__main__':
    sys.exit(main())
