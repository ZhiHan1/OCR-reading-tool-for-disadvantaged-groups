"""实测 worker 主循环 tick 频率对**切分与帧记账**的影响（KB-PERF-035）。

**待决定**：主循环 `time.sleep(0.01)`（100 Hz）能否改成 `0.05`（20 Hz）？

**为什么必须测**：本项目历史上两次因 VAD/时序改动**丢字**。

**本脚本测什么**（只测真正决定丢不丢字的环节）：
- 用**真实 Silero VAD** + **真实 TurnDetector** + **真实帧队列记账**；
- 把 `_transcribe` 换成桩（识别结果不影响切分，省掉模型开销）；
- 用真实音频按**真实播放节奏**喂帧（1024 样本/块 @16k ≈ 64 ms）；
- 对比 100 Hz 与 20 Hz 下：
  1. 消费的帧数是否等于喂入的帧数（**丢帧检测**）；
  2. 切出的语音段边界是否**逐毫秒相同**；
  3. 首段提交延迟差多少。

**安全性推算**：tick 每次最多排空 8 块；20 Hz 时排空能力 160 块/秒，
远大于 8~16 块/秒的产出，因此理论上不会积压。
"""
from __future__ import annotations

import io
import queue
import sys
import threading
import time
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

from utils.env_limits import apply_runtime_limits  # noqa: E402

apply_runtime_limits()

import numpy as np  # noqa: E402

BLOCK = 1024
TAIL_SILENCE_S = 1.5


def load_audio(paths):
    parts = []
    sr = None
    for p in paths:
        with wave.open(str(p), 'rb') as w:
            sr = w.getframerate()
            data = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
        parts.append(data.astype(np.float32) / 32768.0)
        parts.append(np.zeros(int(0.4 * sr), dtype=np.float32))
    parts.append(np.zeros(int(TAIL_SILENCE_S * sr), dtype=np.float32))
    return np.concatenate(parts), sr


def run_once(interval, audio, sr):
    """喂真实音频、按 interval 跑 tick，返回切分与记账统计。"""
    from qt_web.voice_pipeline import VoicePipeline, AudioWindow
    from qt_web.voice_modes import TurnDetector, settings as mode_settings

    pipe = VoicePipeline(lambda kind, **data: None)
    # 用 Silero VAD（ONNX，不拉 torch）
    pipe.vad = pipe._build_vad()
    if pipe.vad is None:
        return {'error': 'VAD 构建失败'}

    # 固定参数：**不让它自动停下来**，否则后半段音频不会被处理，
    # 对比就失去意义。关注的是「同样的音频是否切出同样的段」。
    cfg_opts = {'mode': 'free', 'segment_silence_ms': 800,
                'turn_silence_ms': 999999, 'initial_silence_ms': 999999}

    pipe.mode = cfg_opts['mode']
    pipe.silence_ms = cfg_opts['segment_silence_ms']
    pipe.detector = TurnDetector(cfg_opts['mode'], cfg_opts['turn_silence_ms'],
                                 cfg_opts['initial_silence_ms'])
    pipe.frames = queue.Queue(maxsize=500)
    pipe.cache = {}
    pipe.window = AudioWindow()
    pipe.pending_start = None
    pipe.held = None
    pipe.processed_samples = 0
    pipe.output = []
    pipe.pending = 0
    pipe.ending = False
    pipe.stop_reason = ''
    pipe._last_text = None
    pipe.session = 1
    pipe.active = True
    pipe._transcribe = lambda a: f'{len(a)}'     # 桩：只回报长度

    class FakeCapture:
        overflow = False

        def silent_for(self, seconds):
            return False

        def stop(self):
            """被判「发言结束」时 stop() 会调它；桩里什么都不做。"""
            return None

    pipe.capture = FakeCapture()

    submitted = []
    orig_submit = pipe._submit

    def spy(start, end):
        submitted.append((start, end))
        return orig_submit(start, end)

    pipe._submit = spy

    fed_blocks = [0]
    feeder_done = threading.Event()

    def feeder():
        order = []
        n = len(audio)
        for i in range(0, n, BLOCK):
            blk = audio[i:i + BLOCK]
            if len(blk) < BLOCK:
                blk = np.pad(blk, (0, BLOCK - len(blk)))
            order.append(blk)
        for blk in order:
            pipe.frames.put_nowait(blk)
            fed_blocks[0] += 1
            time.sleep(BLOCK / sr)
        feeder_done.set()

    t_start = time.monotonic()
    th = threading.Thread(target=feeder, daemon=True)
    th.start()

    first_submit_t = [None]

    def mark_first():
        if submitted and first_submit_t[0] is None:
            first_submit_t[0] = time.monotonic() - t_start

    while not feeder_done.is_set() or not pipe.frames.empty():
        pipe.tick()
        mark_first()
        time.sleep(interval)
    for _ in range(max(3, int(0.8 / interval))):
        pipe.tick()
        mark_first()
        time.sleep(interval)

    return {
        'interval': interval,
        'fed': fed_blocks[0],
        'processed_samples': pipe.processed_samples,
        'expected_samples': fed_blocks[0] * BLOCK,
        'segments': submitted,
        'first_submit': first_submit_t[0],
        'queue_left': pipe.frames.qsize(),
        'overflow': pipe.capture.overflow,
    }


def main() -> int:
    audio, sr = load_audio([ROOT / 'tests/data/asr_zh_a.wav'])
    print('=' * 80)
    print(f'音频: tests/data/asr_zh_a.wav + 静音, 总长 {len(audio) / sr:.1f}s, {sr}Hz')
    print(f'块大小 {BLOCK} 样本 = {BLOCK / sr * 1000:.0f} ms')
    print('=' * 80)

    results = []
    for interval in (0.01, 0.05):
        r = run_once(interval, audio, sr)
        results.append(r)
        if r.get('error'):
            print(r['error'])
            return 1
        print(f"\n间隔 {interval * 1000:.0f} ms ({1 / interval:.0f} Hz):")
        print(f"  喂入 {r['fed']} 块 = {r['expected_samples']} 样本, "
              f"已处理 {r['processed_samples']} 样本")
        print(f"  切出语音段 {len(r['segments'])} 段: {r['segments']}")
        print(f"  队列残留 {r['queue_left']} 块, 溢出 {r['overflow']}")
        if r['first_submit'] is not None:
            print(f"  首段提交延迟 {r['first_submit']:.3f} s")

    print()
    print('=' * 80)
    a, b = results[0], results[1]
    ok = True

    # 1) 不丢帧：tick() 会**故意保留最后一个块**（self.held）留到 stop 时提交，
    #    所以未调用 stop() 时已处理样本 = 喂入 - 恰好 1 块。两种频率都必须一致。
    for r, label in ((a, '100Hz'), (b, '20Hz')):
        expected_processed = r['expected_samples'] - BLOCK
        if r['processed_samples'] != expected_processed:
            print(f"  ✗ {label} 处理样本 {r['processed_samples']} "
                  f"≠ 预期 {expected_processed}（除 held 块外有丢帧！）")
            ok = False
    if ok:
        print('  ✓ 两种频率都处理了全部帧（仅按设计保留 1 块 held）')

    if b['queue_left'] > 0:
        print(f"  ✗ 20 Hz 末尾仍有 {b['queue_left']} 块积压")
        ok = False
    else:
        print('  ✓ 20 Hz 末尾无积压')

    # 2) 切分边界一致
    if a['segments'] == b['segments']:
        print(f'  ✓ 语音段边界逐毫秒相同（{len(a["segments"])} 段）')
    else:
        print(f"  ✗ 切分不同:")
        print(f"    100Hz: {a['segments']}")
        print(f"     20Hz: {b['segments']}")
        ok = False

    # 3) 延迟
    if a['first_submit'] and b['first_submit']:
        d = b['first_submit'] - a['first_submit']
        print(f'  首段提交延迟差: {d * 1000:+.0f} ms')
        if d > 0.2:
            print('  ⚠ 延迟增加 >200ms')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())