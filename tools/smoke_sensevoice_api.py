"""sherpa-onnx Python API 冒烟：确认最小调用链（不进产品）。

用途：在接入 `core/asr_sensevoice.py` 之前，先把 API 语义钉死。
用法：py -3.14 tools/smoke_sensevoice_api.py <模型目录>
"""
from __future__ import annotations

import sys
import wave
from pathlib import Path

import numpy as np
import sherpa_onnx


def read_wav(path: Path):
    with wave.open(str(path), 'rb') as w:
        rate = w.getframerate()
        channels = w.getnchannels()
        width = w.getsampwidth()
        frames = w.readframes(w.getnframes())
    if width != 2:
        raise SystemExit(f'只支持 16-bit WAV，当前 {width * 8}-bit')
    pcm = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
    if channels > 1:
        pcm = pcm.reshape(-1, channels).mean(axis=1)
    return rate, pcm


def main() -> int:
    if len(sys.argv) < 2:
        print('用法: py -3.14 tools/smoke_sensevoice_api.py <模型目录>')
        return 2
    model_dir = Path(sys.argv[1])
    model = model_dir / 'model.int8.onnx'
    if not model.is_file():
        model = model_dir / 'model.onnx'
    tokens = model_dir / 'tokens.txt'
    vad_path = model_dir / 'silero_vad.onnx'
    for p in (model, tokens, vad_path):
        print(f'{"OK " if p.is_file() else "缺失"} {p}')

    # ---- 1) 离线识别器 ----
    sv = sherpa_onnx.OfflineSenseVoiceModelConfig()
    sv.model = str(model)
    sv.language = 'auto'
    sv.use_itn = True

    mc = sherpa_onnx.OfflineModelConfig()
    mc.sense_voice = sv
    mc.tokens = str(tokens)
    mc.num_threads = 2
    mc.provider = 'cpu'
    mc.debug = 0

    rc = sherpa_onnx.OfflineRecognizerConfig()
    rc.model_config = mc
    rc.hotwords_file = ''
    recognizer = sherpa_onnx.OfflineRecognizer(rc)
    print('识别器已加载')

    # ---- 2) VAD ----
    sil = sherpa_onnx.SileroVadModelConfig()
    sil.model = str(vad_path)
    sil.threshold = 0.5
    sil.min_silence_duration = 0.5
    sil.min_speech_duration = 0.25
    sil.max_speech_duration = 30
    sil.window_size = 512

    vc = sherpa_onnx.VadModelConfig()
    vc.silero_vad = sil
    vc.sample_rate = 16000
    vc.num_threads = 2
    vc.provider = 'cpu'
    vc.debug = 0
    vad = sherpa_onnx.VoiceActivityDetector(vc, buffer_size_in_seconds=32)
    print('VAD 已加载')

    # ---- 3) 端到端 ----
    wav = Path('tests/data/asr_zh_a.wav')
    if not wav.is_file():
        print(f'测试音频不存在: {wav}')
        return 1
    rate, samples = read_wav(wav)
    print(f'音频: {wav}  {rate} Hz  {len(samples) / rate:.2f} s')

    # 整段直接识别（对照 DSH 的“整段策略”）
    stream = recognizer.create_stream()
    stream.accept_waveform(rate, samples)
    recognizer.decode_stream(stream)
    print(f'\n[整段识别] {stream.result.text!r}')

    # VAD 分段识别
    vad.accept_waveform(samples)
    vad.flush()
    texts = []
    while not vad.empty():
        seg = vad.front
        s = recognizer.create_stream()
        s.accept_waveform(rate, np.array(seg.samples, dtype=np.float32))
        recognizer.decode_stream(s)
        texts.append(s.result.text.strip())
        vad.pop()
    print(f'[VAD 分段] {seg_count(texts)} 段: {texts}')
    print(f'[VAD 合并] {" ".join(t for t in texts if t)!r}')
    return 0


def seg_count(items) -> int:
    return len(items)


if __name__ == '__main__':
    sys.exit(main())
