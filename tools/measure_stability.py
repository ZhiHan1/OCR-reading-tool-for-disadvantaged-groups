"""内存稳定性追踪：确认反复识别不会持续增长。

**为什么需要**：DSH 的 worker 是长期存活的进程（`idleTimeoutMs` 到期才退出），
本项目语音进程同样常驻。如果每次识别都泄漏一点，跑一整天就会涨上去，
用户感知是「用久了变卡」。

本脚本模拟连续识别 N 次，同时记录：
- **RSS**：进程工作集（任务管理器里看到的量）。不回落可能只是
  allocator 缓存，属于正常；
- **Python 堆（tracemalloc）**：只有它持续增长才是真泄漏。
"""
from __future__ import annotations

import io
import sys
import time
import tracemalloc
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

import psutil  # noqa: E402


def heap_total() -> int:
    return sum(s.size for s in tracemalloc.take_snapshot().statistics('lineno'))


def main() -> int:
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument('-n', type=int, default=30, help='识别次数')
    ap.add_argument('--engine', choices=['sensevoice', 'paraformer'],
                    default='sensevoice')
    args = ap.parse_args()

    from tools.verify_sensevoice import read_wav
    audio = read_wav(ROOT / 'tests' / 'data' / 'asr_zh_a.wav')

    if args.engine == 'sensevoice':
        from core import asr_sensevoice
        src = asr_sensevoice.resolve_sources(str(ROOT))
        if not src.get('ok'):
            print('SenseVoice 不可用:', src.get('reason'))
            return 1
        rec = asr_sensevoice.SenseVoiceRecognizer(src)
        rec.load()
        run = rec.transcribe
    else:
        from core.asr_service import ASRService, local_generate_kwargs
        from qt_web.asr_models import ModelRegistry, configure_service
        svc = ASRService()
        configure_service(svc, ModelRegistry().get(
            svc.config.get('asr', 'local_model', default='paraformer_large')))
        svc._load_local_model()
        kind = svc._model_kind or 'paraformer_large'

        def run(a):
            r = svc._model.generate(input=a, batch_size_s=60, disable_pbar=True,
                                    **local_generate_kwargs(kind))
            return r[0].get('text', '') if r else ''

    proc = psutil.Process()
    print(f'{args.engine} 模型已加载，RSS={proc.memory_info().rss / 1048576:.0f} MB')

    # 预热：第一次调用会初始化运行时内部结构，不计入趋势
    run(audio)
    run(audio)

    tracemalloc.start()
    base_rss = proc.memory_info().rss
    base_heap = heap_total()

    marks = []
    t0 = time.perf_counter()
    for i in range(args.n):
        run(audio)
        if (i + 1) % max(1, args.n // 5) == 0:
            rss = proc.memory_info().rss
            heap = heap_total()
            marks.append((i + 1, rss, heap))
            print(f'  第 {i + 1:3d} 次  RSS={rss / 1048576:7.1f} MB  '
                  f'堆={heap / 1048576:6.2f} MB')
    elapsed = time.perf_counter() - t0
    snap = tracemalloc.take_snapshot()

    print()
    print(f'{args.n} 次识别耗时 {elapsed:.2f} s（平均 {elapsed / args.n * 1000:.0f} ms/次）')
    rss_growth = (marks[-1][1] - base_rss) / 1048576
    heap_growth = (marks[-1][2] - base_heap) / 1048576
    print(f'RSS 增长:      {rss_growth:+.1f} MB')
    print(f'Python 堆增长: {heap_growth:+.2f} MB')

    ok = True
    if heap_growth > 5:
        print(f'✗ Python 堆增长 {heap_growth:.1f} MB，可能存在泄漏')
        ok = False
    else:
        print('✓ Python 堆稳定（无泄漏）')

    print('\n堆占用前三：')
    for s in snap.statistics('lineno')[:3]:
        print(f'  {s.size / 1048576:6.2f} MB  {s.traceback}')
    tracemalloc.stop()

    print('\n结论:', 'PASS' if ok else 'FAIL')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
