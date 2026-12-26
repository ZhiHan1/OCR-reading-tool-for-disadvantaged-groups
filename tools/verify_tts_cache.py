"""验证 TTS 音频缓存的双重上限（KB-PERF-039）。

**原问题**：缓存只按**条数**淘汰（默认 128 条）。一条长句的 MP3 可达数百 KB,
128 条就是几十 MB 常驻；而 `stop()` 与切到本机合成都**不清缓存**。

**改动**：
1. 增加字节上界 `tts.cache_max_mb`（默认 24 MB）；
2. `set_backend("sapi")` 时清空（在线语音的缓存对本机合成无用）。

本脚本直接驱动 `_cache_put` 验证两个上限都生效，且 LRU 顺序正确。
"""
from __future__ import annotations

import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

from utils.env_limits import apply_runtime_limits  # noqa: E402

apply_runtime_limits()


def new_manager():
    from core.tts import TTSManager

    return TTSManager()


def main() -> int:
    m = new_manager()
    print('=' * 74)
    print('TTS 音频缓存上限验证')
    print('=' * 74)
    print(f"  条数上限 cache_max      = {m._cache_max}")
    print(f"  字节上限 cache_max_mb   = {m._cache_max_bytes / 1048576:.0f} MB")
    print()

    ok = True

    # 1) 条数上限
    m._cache_clear()
    for i in range(m._cache_max + 20):
        m._cache_put(('k', i), b'x' * 100)
    n = len(m._audio_cache)
    print(f'  塞 {m._cache_max + 20} 条小音频 → 实际保留 {n} 条')
    if n > m._cache_max:
        print('  ✗ 条数上限失效')
        ok = False
    else:
        print('  ✓ 条数上限生效')

    # 2) 字节上限：塞入超过上限的大音频
    m._cache_clear()
    SIZE = 2 * 1024 * 1024          # 每块 2 MB
    chunk = b'y' * SIZE
    count = int(m._cache_max_bytes // SIZE) + 5
    for i in range(count):
        m._cache_put(('big', i), chunk)
    total_mb = m._cache_bytes / 1048576
    print(f'  塞 {count} 块 × 2 MB → 实际占用 {total_mb:.1f} MB，保留 {len(m._audio_cache)} 条')
    if m._cache_bytes > m._cache_max_bytes:
        print('  ✗ 字节上限失效')
        ok = False
    else:
        print('  ✓ 字节上限生效（未超过配置上界）')

    # 3) 记账一致性：累加值与实际内容一致
    actual = sum(len(v) for v in m._audio_cache.values())
    print(f'  记账 {m._cache_bytes} 字节 vs 实际 {actual} 字节')
    if actual != m._cache_bytes:
        print('  ✗ 记账与实际不一致（会逐渐漂移）')
        ok = False
    else:
        print('  ✓ 记账一致')

    # 4) LRU：最近写入的应该还在
    m._cache_clear()
    for i in range(m._cache_max + 5):
        m._cache_put(('lru', i), b'z' * 10)
    last = ('lru', m._cache_max + 4)
    print(f'  最近一条是否保留: {last in m._audio_cache}')
    if last not in m._audio_cache:
        print('  ✗ LRU 把最新的淘汰了')
        ok = False
    else:
        print('  ✓ LRU 顺序正确')

    # 5) 清空
    m._cache_clear()
    print(f'  清空后: 条数 {len(m._audio_cache)}, 记账 {m._cache_bytes}')
    if m._audio_cache or m._cache_bytes:
        print('  ✗ 清空不彻底')
        ok = False
    else:
        print('  ✓ 清空彻底')

    print()
    print('=' * 74)
    print('  结论：' + ('全部通过' if ok else '存在失败项'))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())