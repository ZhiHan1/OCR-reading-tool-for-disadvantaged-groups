"""拆解语音 worker 的 335 MB 到底花在哪（KB-PERF-017）。

**要回答的问题**：后台占用能不能再降？

做法：在同一个进程里分阶段测量 RSS，看增量落在哪一层：
1. Python 解释器基线
2. + numpy
3. + sherpa_onnx（含 onnxruntime）
4. + 模型权重（INT8 230 MB 文件）
5. + Silero VAD
6. + 第一次推理（运行时内部缓冲）
"""
from __future__ import annotations

import io
import json
import os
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

def rss():
    return proc.memory_info().rss / 1048576

out = {}
gc.collect()
out["1_python"] = rss()

import numpy as np
gc.collect()
out["2_numpy"] = rss()

import sherpa_onnx as so
gc.collect()
out["3_sherpa_onnx"] = rss()

model_dir = os.path.join(root, "模型", "语音", "sensevoice-onnx")
rec = so.OfflineRecognizer.from_sense_voice(
    model=os.path.join(model_dir, "model.int8.onnx"),
    tokens=os.path.join(model_dir, "tokens.txt"),
    use_itn=True, language="auto", num_threads=2, provider="cpu", debug=False,
)
gc.collect()
out["4_model"] = rss()

# VAD
sil = so.SileroVadModelConfig()
sil.model = os.path.join(model_dir, "silero_vad.onnx")
sil.threshold = 0.5
sil.min_silence_duration = 0.8
sil.min_speech_duration = 0.25
sil.max_speech_duration = 30
sil.window_size = 512
cfg = so.VadModelConfig()
cfg.silero_vad = sil
cfg.sample_rate = 16000
cfg.num_threads = 2
cfg.provider = "cpu"
vad = so.VoiceActivityDetector(cfg, 32)
gc.collect()
out["5_vad"] = rss()

# 第一次推理（分配运行时缓冲）
import wave
with wave.open(os.path.join(root, "tests", "data", "asr_zh_a.wav"), "rb") as w:
    frames = w.readframes(w.getnframes())
pcm = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
stream = rec.create_stream()
stream.accept_waveform(16000, pcm)
rec.decode_stream(stream)
_ = stream.result.text
del stream, pcm
gc.collect()
out["6_after_infer"] = rss()

print(json.dumps(out))
'''


def main() -> int:
    script = ROOT / '.cache' / '_mem_break.py'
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
        print((p.stderr or '')[-800:])
        return 1

    LABELS = [
        ('1_python', 'Python 解释器基线'),
        ('2_numpy', '+ numpy'),
        ('3_sherpa_onnx', '+ sherpa_onnx（含 onnxruntime）'),
        ('4_model', '+ SenseVoice INT8 模型'),
        ('5_vad', '+ Silero VAD'),
        ('6_after_infer', '+ 第一次推理缓冲'),
    ]

    print('=' * 72)
    print('语音 worker 内存分层拆解')
    print('=' * 72)
    print('| 阶段 | 累计 RSS | 本层增量 |')
    print('| --- | --- | --- |')
    prev = 0.0
    for key, label in LABELS:
        val = data.get(key)
        if val is None:
            continue
        print(f'| {label} | {val:.0f} MB | +{val - prev:.0f} MB |')
        prev = val

    print()
    total = data.get('6_after_infer', 0)
    model_cost = data.get('4_model', 0) - data.get('3_sherpa_onnx', 0)
    runtime_cost = data.get('3_sherpa_onnx', 0) - data.get('1_python', 0)
    print(f'总计 {total:.0f} MB，其中：')
    print(f'  模型权重       约 {model_cost:.0f} MB（文件 230 MB，无法再降）')
    print(f'  运行时(ORT+numpy) 约 {runtime_cost:.0f} MB')
    print(f'  Python 基线    约 {data.get("1_python", 0):.0f} MB')
    return 0


if __name__ == '__main__':
    sys.exit(main())
