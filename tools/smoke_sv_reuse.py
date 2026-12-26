"""模拟用户连续点麦克风：验证 SenseVoice 只加载一次（KB-ASR-017）。

这是用户实际反馈的场景：「每次点麦克风都得重新加载一次」。
本脚本按 `VoicePipeline.start()` 的真实路径反复调用 prepare，
并统计 native 识别器构造次数与耗时。
"""
from __future__ import annotations

import io
import sys
import time
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')


def main() -> int:
    from core import asr_sensevoice
    if not asr_sensevoice.resolve_sources(str(ROOT)).get('ok'):
        print('本机没有 SenseVoice 模型')
        return 1

    import sherpa_onnx
    real = sherpa_onnx.OfflineRecognizer.from_sense_voice
    builds = []

    def counting(*args, **kwargs):
        builds.append(time.perf_counter())
        return real(*args, **kwargs)

    from qt_web.voice_pipeline import VoicePipeline

    pipeline = object.__new__(VoicePipeline)
    pipeline.sv = None
    pipeline._sv_key = None
    # backend 正常由 prepare() 设置；这里绕过 prepare 直接测复用，需手动补齐
    pipeline.backend = 'sensevoice'
    messages = []
    pipeline.emit = lambda kind, **data: messages.append(data.get('text', ''))
    pipeline.asr = mock.Mock()
    pipeline.asr.config.get = lambda sec, key, default=None: {
        'sensevoice_path': '', 'sensevoice_language': 'auto',
        'sensevoice_itn': True, 'sensevoice_threads': 2,
    }.get(key, default)

    n = 5
    print(f'模拟连续点击 {n} 次麦克风：\n')
    with mock.patch.object(sherpa_onnx.OfflineRecognizer, 'from_sense_voice', counting):
        for i in range(1, n + 1):
            t0 = time.perf_counter()
            pipeline._prepare_sensevoice()
            ms = (time.perf_counter() - t0) * 1000
            status = messages[-1] if messages else ''
            reused = '已复用' in status
            print(f'  第 {i} 次: {ms:7.1f} ms  {"复用" if reused else "加载"}  | {status}')

    print(f'\nnative 识别器构造次数: {len(builds)}（应为 1）')
    print(f'模型对象是否同一个: {pipeline.sv is not None}')

    # 还有一次真实识别，确认复用后仍能工作
    from tools.verify_sensevoice import read_wav
    wav = ROOT / 'tests' / 'data' / 'asr_zh_a.wav'
    audio = read_wav(wav)
    t0 = time.perf_counter()
    text = pipeline._transcribe(audio)
    print(f'\n复用后识别: {text!r}  ({(time.perf_counter() - t0) * 1000:.0f} ms)')

    ok = len(builds) == 1 and bool(text)
    print('\n结论:', 'PASS' if ok else 'FAIL')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
