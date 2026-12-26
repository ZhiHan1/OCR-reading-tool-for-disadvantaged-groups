"""验证热词对 SenseVoice 输出的纠正效果（KB-ASR-021）。

**背景**：用合成语料实测发现 SenseVoice 有几类稳定错误：
- `TP1` → `GPE` / `g p e`
- `智谱清言` → `质朴清盐`
- `阴极铜` → `因极铜`
- `漆包线` → `细胞线`

这些正是**热词层该救的**，而 DSH 的语音**完全没有热词**——
这是本项目相对 DSH 的优势，必须验证在 SenseVoice 上同样有效。

本脚本对比：原始识别 → 加热词后。
"""
from __future__ import annotations

import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

# 用例与语料编号对应（语料由 build_corpus_and_measure.py 生成，见其 SENTENCES）
#
# 两类目标：
# - 模糊纠错：读音相近、用字不同（`因极铜` → `阴极铜`），靠拼音自动匹配；
# - 显式映射：声母不同音（`细胞线` → `漆包线`，xi vs qi）或纯字母（`GPE`→`TP1`），
#   拼音层无法判断，**必须**写成 `错=对`。这是 KB-ASR-010 设计意图，不是缺陷。
CASES = [
    (6, '用 TP1 紫铜做样品，注意退火温度。',
     ['TP1'], 'GPE=TP1'),
    (10, '热词表里要加上昆仑万象和智谱清言。',
     ['昆仑万象', '智谱清言'], '质朴清盐=智谱清言'),
    (11, '阴极铜的纯度要求是百分之九十九点九九。',
     ['阴极铜'], None),
    (12, '漆包线的绕包工艺需要严格控制张力。',
     ['漆包线'], '细胞线=漆包线'),
    (7, '这批电解铜的价格比上周涨了不少。',
     ['电解铜'], None),
]


def levenshtein(a: str, b: str) -> int:
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def strip_punct(t: str) -> str:
    return ''.join(c for c in t if c.isalnum() or '\u4e00' <= c <= '\u9fff')


def main() -> int:
    from core import asr_sensevoice
    from core.asr_service import _clean_text
    from core.config_manager import get_config
    from core.hotwords import apply_hotwords, reload_hotwords

    # 注意：不能 `from tools.build_corpus_and_measure import read_wav`——
    # 那个模块在 import 时就重定向了 sys.stdout，会把这里的 stdout 关掉
    # （ValueError: I/O operation on closed file）。这里就地实现读 WAV。
    import numpy as np
    import wave

    def read_wav(path):
        with wave.open(str(path), 'rb') as w:
            rate, ch, width = w.getframerate(), w.getnchannels(), w.getsampwidth()
            frames = w.readframes(w.getnframes())
        pcm = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
        if ch > 1:
            pcm = pcm.reshape(-1, ch).mean(axis=1)
        if rate != 16000:
            n = int(round(len(pcm) * 16000 / rate))
            pcm = np.interp(np.linspace(0, len(pcm) - 1, n),
                            np.arange(len(pcm)), pcm).astype(np.float32)
        return pcm

    src = asr_sensevoice.resolve_sources(str(ROOT))
    if not src.get('ok'):
        print('SenseVoice 不可用:', src.get('reason'))
        return 1

    # 把测试热词临时并入配置（只影响本进程内存，不写盘）
    cfg = get_config()
    existing = list(cfg.get('asr', 'hotwords', default=[]) or [])
    extra = [w for _idx, _ref, words, _m in CASES for w in words]
    explicit = [m for _idx, _ref, _w, m in CASES if m]
    merged = existing + [w for w in extra if w not in existing]
    merged += [m for m in explicit if m not in merged]
    cfg.set('asr', 'hotwords', value=merged)
    reload_hotwords()
    print(f'已加载热词 {len(merged)} 条（含本测试临时并入的 {len(extra)} 条）')
    print()

    rec = asr_sensevoice.SenseVoiceRecognizer(src, language='auto', use_itn=True)
    rec.load()

    corpus = ROOT / '.cache' / 'tts_corpus'
    if not corpus.is_dir():
        print('找不到语料，请先运行 tools/build_corpus_and_measure.py')
        return 1

    print('| # | 参考 | 原始识别 | 加热词后 | 改善 |')
    print('| --- | --- | --- | --- | --- |')
    total_before = total_after = total_len = 0
    for idx, ref, _words, _m in CASES:
        wav = corpus / f'zh_{idx:02d}.wav'
        if not wav.is_file():
            continue
        audio = read_wav(wav)
        raw = rec.transcribe(audio)
        cleaned = _clean_text(raw)
        fixed = apply_hotwords(cleaned)

        r = strip_punct(ref)
        eb = levenshtein(r, strip_punct(raw))
        ea = levenshtein(r, strip_punct(fixed))
        total_before += eb
        total_after += ea
        total_len += len(r)
        mark = '→' if ea < eb else ('=' if ea == eb else '✗变差')
        print(f'| {idx} | {ref} | {raw} | {fixed} | {eb}→{ea} {mark} |')

    print()
    if total_len:
        print(f'CER 前: {total_before / total_len:.2%}（{total_before}/{total_len}）')
        print(f'CER 后: {total_after / total_len:.2%}（{total_after}/{total_len}）')

    # 还原配置（不写盘，但恢复内存状态）
    cfg.set('asr', 'hotwords', value=existing)
    reload_hotwords()
    return 0


if __name__ == '__main__':
    sys.exit(main())
