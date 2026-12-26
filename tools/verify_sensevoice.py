"""SenseVoice 端到端验证（KB-ASR-015）。

用本项目真实的音频 + 真实模型跑一遍，对照 Paraformer，
输出可直接写进知识库的实测数据。

用法：
    py -3.14 tools/verify_sensevoice.py                 # 默认用 tests/data 的样例
    py -3.14 tools/verify_sensevoice.py a.wav b.wav     # 指定音频
"""
from __future__ import annotations

import sys
import time
import wave
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core import asr_sensevoice  # noqa: E402
from core.asr_service import _clean_text, active_ms, filter_hallucination  # noqa: E402
from core.hotwords import apply_hotwords  # noqa: E402


def read_wav(path: Path):
    with wave.open(str(path), 'rb') as w:
        rate, channels, width = w.getframerate(), w.getnchannels(), w.getsampwidth()
        frames = w.readframes(w.getnframes())
    if width != 2:
        raise SystemExit(f'{path}: 只支持 16-bit WAV')
    pcm = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
    if channels > 1:
        pcm = pcm.reshape(-1, channels).mean(axis=1)
    if rate != 16000:
        # 线性插值重采样（仅用于验证，产品链路由 sounddevice 直接采 16k）
        n = int(round(len(pcm) * 16000 / rate))
        pcm = np.interp(np.linspace(0, len(pcm) - 1, n), np.arange(len(pcm)), pcm).astype(np.float32)
    return pcm


def postprocess(raw: str, audio) -> str:
    """与 qt_web/voice_pipeline.py 完全相同的后处理顺序。"""
    text = _clean_text(raw)
    text = apply_hotwords(text)
    return filter_hallucination(text, len(audio) / 16, active_ms(audio))


def main() -> int:
    sources = asr_sensevoice.resolve_sources(str(ROOT))
    print(f'模型来源: {sources.get("source")}  目录: {sources.get("directory")}')
    if not sources.get('ok'):
        print(f'不可用: {sources.get("reason")}')
        return 1
    print(f'精度: {sources.get("precision")}  '
          f'体积: {sources.get("bytes", 0) / 1048576:.1f} MB')

    t0 = time.perf_counter()
    rec = asr_sensevoice.SenseVoiceRecognizer(sources)
    if rec.load() is None:
        print(f'加载失败: {rec.load_error()}')
        return 1
    load_s = time.perf_counter() - t0
    print(f'加载耗时: {load_s:.2f} s')

    args = sys.argv[1:]
    if args:
        wavs = [Path(a) for a in args]
    else:
        wavs = sorted((ROOT / 'tests' / 'data').glob('*.wav'))
    if not wavs:
        print('没有可用的测试音频')
        return 1

    print('\n' + '=' * 72)
    for wav in wavs:
        audio = read_wav(wav)
        t0 = time.perf_counter()
        raw = rec.transcribe(audio)
        infer_s = time.perf_counter() - t0
        final = postprocess(raw, audio)
        rtf = (len(audio) / 16000) / infer_s if infer_s > 0 else 0
        print(f'\n[{wav.name}]  {len(audio) / 16000:.2f} s 音频  推理 {infer_s:.3f} s  '
              f'{rtf:.0f}x 实时')
        print(f'  原始: {raw!r}')
        print(f'  后处理: {final!r}')

    print('\n' + '=' * 72)
    print('说明：「后处理」列才是用户看到的最终文字，')
    print('     热词、标点、幻觉过滤三条链路与 Paraformer 路径完全共用。')
    return 0


if __name__ == '__main__':
    sys.exit(main())
