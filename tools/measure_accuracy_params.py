"""实测：语言提示与 ITN 对识别结果的影响（KB-ASR-021）。

**背景**：用户要求「参照 DSH 的处理方式增加准度」。
DSH 的做法是默认 `language: auto`，但**每次请求都可覆盖**——
也就是说它把「选语言」当作准确率杠杆。

本脚本用项目内的样例音频实测：
- `language=auto` vs `zh`
- `use_itn=True` vs `False`

结论会决定本项目的默认值与是否需要在 UI 暴露。
"""
from __future__ import annotations

import io
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

COMBOS = [
    ('auto', True),
    ('auto', False),
    ('zh', True),
    ('zh', False),
    ('en', True),
]


def main() -> int:
    from core import asr_sensevoice
    from tools.verify_sensevoice import read_wav

    src = asr_sensevoice.resolve_sources(str(ROOT))
    if not src.get('ok'):
        print('SenseVoice 不可用:', src.get('reason'))
        return 1

    wavs = sorted((ROOT / 'tests' / 'data').glob('*.wav'))
    audios = [(w.name, read_wav(w)) for w in wavs]

    print('| 音频 | language | ITN | 识别结果 | 耗时 |')
    print('| --- | --- | --- | --- | --- |')

    results = {}
    for lang, itn in COMBOS:
        rec = asr_sensevoice.SenseVoiceRecognizer(src, language=lang, use_itn=itn)
        if rec.load() is None:
            print(f'加载失败: {rec.load_error()}')
            return 1
        for name, audio in audios:
            t0 = time.perf_counter()
            text = rec.transcribe(audio)
            ms = (time.perf_counter() - t0) * 1000
            results[(name, lang, itn)] = text
            print(f'| {name} | {lang} | {itn} | {text!r} | {ms:.0f} ms |')
        rec.unload()

    print()
    print('=== 差异分析 ===')
    for name, _ in audios:
        base = results.get((name, 'auto', True))
        print(f'\n{name}  基准(auto/ITN=True): {base!r}')
        for lang, itn in COMBOS:
            if (lang, itn) == ('auto', True):
                continue
            got = results.get((name, lang, itn))
            mark = '一致' if got == base else '**不同**'
            print(f'  {lang:5s}/ITN={str(itn):5s}: {got!r}  → {mark}')

    return 0


if __name__ == '__main__':
    sys.exit(main())
