"""测量「暖进程」方案：模型卸载后重新加载要多久（KB-PERF-017）。

**为什么测这个**：实测 `OfflineRecognizer.unload()` 能把 344 MB 释放到 60 MB，
而 `del + gc` 释放不了。如果「卸载模型但保留进程」后重新加载明显快于
「杀进程重启」，就能多出一个中间档位：

| 档位 | 闲置内存 | 恢复耗时 |
|---|---|---|
| 常驻（模型在内存） | 345 MB | 0.02 s |
| **暖进程（进程在、模型卸载）** | **60 MB** | **?** |
| 退出进程（现状） | 0 MB | 2.0 s |

本脚本测中间档的 `?`，决定它是否值得做。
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
import json, sys, os, gc, time
root = sys.argv[1]
sys.path.insert(0, root)
import psutil
proc = psutil.Process()
rss = lambda: proc.memory_info().rss / 1048576

import numpy as np
import sherpa_onnx as so
import wave

model_dir = os.path.join(root, "模型", "语音", "sensevoice-onnx")
with wave.open(os.path.join(root, "tests", "data", "asr_zh_a.wav"), "rb") as w:
    frames = w.readframes(w.getnframes())
pcm = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0

def load():
    return so.OfflineRecognizer.from_sense_voice(
        model=os.path.join(model_dir, "model.int8.onnx"),
        tokens=os.path.join(model_dir, "tokens.txt"),
        use_itn=True, language="auto", num_threads=2, provider="cpu", debug=False)

def infer(rec):
    s = rec.create_stream()
    s.accept_waveform(16000, pcm)
    rec.decode_stream(s)
    return s.result.text

out = {}
gc.collect(); out["base_mb"] = rss()

# 第一次加载（冷）
t0 = time.perf_counter()
rec = load()
out["load1_s"] = time.perf_counter() - t0
out["load1_mb"] = rss()
infer(rec)
out["after_infer_mb"] = rss()

# 卸载：ONNX Runtime 的 Python 封装没有 unload() 方法，
# 但对象析构时会释放 native 内存——前提是**所有引用都删掉**再 gc。
# （第一次测试时我留了 rec_ref 别名，导致峰值 342MB 不降，
#  误以为「卸载无效」，实际是引用没清干净。）
t0 = time.perf_counter()
del rec
gc.collect()
out["unload_s"] = time.perf_counter() - t0
out["unloaded_mb"] = rss()

# 第二次加载（同一进程内，OS 页缓存已热）
t0 = time.perf_counter()
rec2 = load()
out["load2_s"] = time.perf_counter() - t0
out["load2_mb"] = rss()

# 第二次卸载 + 第三次加载（确认可重复）
del rec2
gc.collect()
out["unloaded2_mb"] = rss()
t0 = time.perf_counter()
rec3 = load()
out["load3_s"] = time.perf_counter() - t0
out["load3_mb"] = rss()
text = infer(rec3)
out["text"] = text

print(json.dumps(out, ensure_ascii=False))
'''


def main() -> int:
    script = ROOT / '.cache' / '_warm_probe.py'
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
    print('暖进程方案：卸载后同进程重新加载')
    print('=' * 72)
    print(f'  基线（导入后）        {data["base_mb"]:6.0f} MB')
    print(f'  第 1 次加载           {data["load1_s"]:6.2f} s   -> {data["load1_mb"]:.0f} MB')
    print(f'  跑一次推理            {"":6s}      -> {data["after_infer_mb"]:.0f} MB')
    print(f'  卸载                  {data["unload_s"]:6.2f} s   -> {data["unloaded_mb"]:.0f} MB')
    print(f'  第 2 次加载           {data["load2_s"]:6.2f} s   -> {data["load2_mb"]:.0f} MB')
    print(f'  再卸载                {"":6s}      -> {data["unloaded2_mb"]:.0f} MB')
    print(f'  第 3 次加载           {data["load3_s"]:6.2f} s   -> {data["load3_mb"]:.0f} MB')
    print(f'  识别结果              {data["text"]!r}')

    print()
    print('=' * 72)
    print('三档对比')
    print('=' * 72)
    cold = 2.0   # 实测：杀进程重启 + 加载 ≈ 1.86~2.03 s
    warm = data['load2_s']
    hot = 0.02
    print(f'| 档位 | 闲置内存 | 恢复耗时 |')
    print(f'| --- | --- | --- |')
    print(f'| 常驻（模型在内存） | {data["load2_mb"]:.0f} MB | {hot:.2f} s |')
    print(f'| 暖进程（进程在、模型卸载） | {data["unloaded_mb"]:.0f} MB | {warm:.2f} s |')
    print(f'| 退出进程（现状） | 0 MB | {cold:.2f} s |')
    print()
    gain = cold - warm
    if gain > 0.3:
        print(f'✓ 暖进程比退进程快 {gain:.2f} s，且只多占 {data["unloaded_mb"]:.0f} MB —— 值得做')
    else:
        print(f'✗ 暖进程只快 {gain:.2f} s，收益不足，不建议为此增加复杂度')

    # 可重复性
    if data['load2_mb'] > data['after_infer_mb'] * 1.1:
        print('\n⚠ 注意：反复卸载/加载后内存偏高，可能存在累积，需要再验证')
    return 0


if __name__ == '__main__':
    sys.exit(main())
