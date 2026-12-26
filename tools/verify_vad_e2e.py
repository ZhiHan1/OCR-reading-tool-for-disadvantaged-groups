"""端到端验证：Silero VAD 替换后会不会丢字（KB-PERF-016）。

**这是本次改动最大的风险**：VAD 是分段核心，换掉它可能导致丢字/重复。

做法：构造一个接近真实的 VoicePipeline（只替换麦克风与 UI 回调），
把整段真实语音按 512 块喂给 **真实的 `feed()`**，
走完整的 VAD → 分段 → 识别 → 后处理链路。
"""
from __future__ import annotations

import io
import queue
import sys
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

import numpy as np  # noqa: E402


def read_wav(path: Path):
    with wave.open(str(path), 'rb') as w:
        rate, ch = w.getframerate(), w.getnchannels()
        frames = w.readframes(w.getnframes())
    pcm = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
    if ch > 1:
        pcm = pcm.reshape(-1, ch).mean(axis=1)
    if rate != 16000:
        n = int(round(len(pcm) * 16000 / rate))
        pcm = np.interp(np.linspace(0, len(pcm) - 1, n),
                        np.arange(len(pcm)), pcm).astype(np.float32)
    return pcm


def run(audio: np.ndarray, engine: str):
    from core.asr_service import ASRService
    from qt_web.voice_modes import TurnDetector
    from qt_web.voice_pipeline import AudioWindow, VoicePipeline

    cfg = __import__('core.config_manager', fromlist=['get_config']).get_config()
    cfg.set('asr', 'backend_engine', value=engine)

    sent = []
    p = VoicePipeline(lambda kind, **data: sent.append((kind, data.get('text', ''))))
    p.asr.config = cfg
    p.session = 1
    p.silence_ms = 800
    p.mode = 'manual'
    p.detector = TurnDetector('manual', 3000, 15000)
    p.window = AudioWindow()
    p.pending_start = None
    p.held = None
    p.processed_samples = 0
    p.cache = {}
    p.pending = 0
    p.output = []

    # 引擎 + VAD
    # ⚠️ 必须先设置 backend：真实路径由 prepare() 设置，
    # 这里直接调 _prepare_* 会绕过它，导致 _build_vad / _transcribe 走错分支。
    p.backend = engine
    if engine == 'sensevoice':
        p._prepare_sensevoice()
    elif engine == 'paraformer_onnx':
        p._prepare_paraformer_onnx()
    else:
        p.asr._load_local_model()
    p.vad = p._build_vad()

    # 真实 feed()，按 512 块
    for i in range(0, len(audio), 512):
        chunk = audio[i:i + 512]
        if chunk.size:
            p.feed(chunk)
    # 结束：真实 stop() 会做 final flush
    p.feed(np.zeros(512, np.float32), final=True)

    # 全部完成后把识别任务跑完，收集文字
    texts = []
    while True:
        try:
            _sid, seg = p.jobs.get_nowait()
        except queue.Empty:
            break
        texts.append(p._transcribe(seg))
    return texts


def main() -> int:
    wavs = sorted((ROOT / 'tests' / 'data').glob('*.wav'))
    corpus = ROOT / '.cache' / 'tts_corpus'
    if corpus.is_dir():
        wavs += sorted(corpus.glob('zh_0[1-5].wav'))

    print('=' * 80)
    print('Silero VAD（sherpa-onnx）端到端：分段 → 识别 → 后处理')
    print('=' * 80)

    ok = True
    for wav in wavs:
        audio = read_wav(wav)
        print(f'\n--- {wav.name}  {len(audio) / 16000:.2f} s ---')
        try:
            texts = run(audio, 'sensevoice')
        except Exception as e:  # noqa: BLE001
            import traceback
            print(f'  异常: {type(e).__name__}: {e}')
            traceback.print_exc()
            ok = False
            continue
        joined = ''.join(t for t in texts if t)
        print(f'  分段 {len(texts)} 段')
        for t in texts:
            print(f'    -> {t!r}')
        print(f'  合并: {joined!r}')
        if not joined:
            print('    ✗ 没有识别出任何文字')
            ok = False

    print()
    print('=' * 80)
    print('结论:', 'PASS' if ok else 'FAIL')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
