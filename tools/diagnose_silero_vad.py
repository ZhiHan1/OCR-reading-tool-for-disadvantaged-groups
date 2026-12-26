"""诊断 Silero VAD 为什么不检出语音（KB-PERF-016）。

直接用原始 sherpa-onnx API 测试，排除适配器干扰。
"""
from __future__ import annotations

import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

import numpy as np

VAD_MODEL = ROOT / '模型' / '语音' / 'sensevoice-onnx' / 'silero_vad.onnx'


def make_audio(sr=16000, speech_sec=1.0, pad_sec=1.0, amp=0.3, freq=440):
    t = np.arange(int(sr * speech_sec)) / sr
    tone = (amp * np.sin(2 * np.pi * freq * t)).astype(np.float32)
    pad = np.zeros(int(sr * pad_sec), np.float32)
    return np.concatenate([pad, tone, pad])


def main() -> int:
    import sherpa_onnx as so

    if not VAD_MODEL.is_file():
        print('找不到 Silero VAD:', VAD_MODEL)
        return 1

    print('=== 原始 sherpa-onnx VoiceActivityDetector ===')
    sil = so.SileroVadModelConfig()
    sil.model = str(VAD_MODEL)
    sil.threshold = 0.5
    sil.min_silence_duration = 0.5
    sil.min_speech_duration = 0.25
    sil.max_speech_duration = 30
    sil.window_size = 512

    cfg = so.VadModelConfig()
    cfg.silero_vad = sil
    cfg.sample_rate = 16000
    cfg.num_threads = 2
    cfg.provider = 'cpu'
    cfg.debug = 0

    vad = so.VoiceActivityDetector(cfg, 32)

    audio = make_audio()
    print(f'测试音频: {len(audio)} 采样 ({len(audio) / 16000:.1f} s)，'
          f'中段 1 秒 440Hz 正弦 amp=0.3')

    # 按 512 送
    segs = []
    for i in range(0, len(audio), 512):
        vad.accept_waveform(audio[i:i + 512])
        while not vad.empty():
            seg = vad.front
            segs.append((seg.start, len(seg.samples)))
            vad.pop()
    vad.flush()
    while not vad.empty():
        seg = vad.front
        segs.append((seg.start, len(seg.samples)))
        vad.pop()

    print(f'检出段数: {len(segs)}')
    for start, length in segs:
        print(f'  start={start} ({start / 16000:.2f}s)  len={length} ({length / 16000:.2f}s)')

    if not segs:
        print()
        print('=== 未检出，尝试不同参数 ===')
        for thr in (0.3, 0.2, 0.1):
            s2 = so.SileroVadModelConfig()
            s2.model = str(VAD_MODEL)
            s2.threshold = thr
            s2.min_silence_duration = 0.5
            s2.min_speech_duration = 0.1
            s2.max_speech_duration = 30
            s2.window_size = 512
            c2 = so.VadModelConfig()
            c2.silero_vad = s2
            c2.sample_rate = 16000
            c2.num_threads = 2
            c2.provider = 'cpu'
            v2 = so.VoiceActivityDetector(c2, 32)
            n = 0
            for i in range(0, len(audio), 512):
                v2.accept_waveform(audio[i:i + 512])
                while not v2.empty():
                    v2.front
                    v2.pop()
                    n += 1
            v2.flush()
            while not v2.empty():
                v2.front
                v2.pop()
                n += 1
            print(f'  threshold={thr}: 检出 {n} 段')

        print()
        print('=== 用真实语音测试（tests/data）===')
        import wave
        with wave.open(str(ROOT / 'tests' / 'data' / 'asr_zh_a.wav'), 'rb') as w:
            rate = w.getframerate()
            frames = w.readframes(w.getnframes())
        real = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
        print(f'真实语音: {rate} Hz, {len(real) / rate:.2f} s')

        s3 = so.SileroVadModelConfig()
        s3.model = str(VAD_MODEL)
        s3.threshold = 0.5
        s3.min_silence_duration = 0.5
        s3.min_speech_duration = 0.25
        s3.max_speech_duration = 30
        s3.window_size = 512
        c3 = so.VadModelConfig()
        c3.silero_vad = s3
        c3.sample_rate = 16000
        c3.num_threads = 2
        c3.provider = 'cpu'
        v3 = so.VoiceActivityDetector(c3, 32)
        n3 = 0
        for i in range(0, len(real), 512):
            v3.accept_waveform(real[i:i + 512])
            while not v3.empty():
                seg = v3.front
                if n3 == 0:
                    print(f'  首段 start={seg.start} len={len(seg.samples)}')
                v3.pop()
                n3 += 1
        v3.flush()
        while not v3.empty():
            v3.front
            v3.pop()
            n3 += 1
        print(f'  真实语音检出 {n3} 段')

    return 0


if __name__ == '__main__':
    sys.exit(main())
