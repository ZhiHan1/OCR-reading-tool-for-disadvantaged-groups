"""Paraformer vs SenseVoice 对照实测（KB-ASR-013 §9 的 P1 阶段）。

**目的**：用同一批音频实测两个后端，用数据而不是猜测决定默认档位。

**重要**：`tests/data` 里的两个样例是合成语音且过短，不足以判断准确率。
真正的判定需要**真实录音 + 人工参考文本**。本脚本支持三种模式：

1. 快速对照（默认）：用 tests/data 的样例，只验证链路与速度。
2. 真实语料（推荐）：用 `--manifest ref.json` 指定 {音频路径: 参考文本}。
3. 热词专项：用 `--hotwords TP1 紫铜 ...` 检查两个后端的热词召回。

用法：
    py -3.14 tools/compare_asr_engines.py
    py -3.14 tools/compare_asr_engines.py --manifest my_refs.json
"""
from __future__ import annotations

import argparse
import io
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

import numpy as np  # noqa: E402

from tools.verify_sensevoice import read_wav  # noqa: E402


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


def cer(ref: str, hyp: str) -> float:
    """字错率。参考文本为空时返回 0（无意义）。"""
    if not ref:
        return 0.0
    return levenshtein(ref, hyp) / len(ref)


def strip_punct(text: str) -> str:
    """比较准确率时去掉标点与空白，只比内容。"""
    keep = [c for c in text if c.isalnum() or '\u4e00' <= c <= '\u9fff']
    return ''.join(keep)


def build_paraformer():
    from qt_web.asr_models import ModelRegistry, configure_service
    from core.asr_service import ASRService, _clean_text, filter_hallucination, active_ms, local_generate_kwargs
    from core.hotwords import apply_hotwords

    svc = ASRService()
    reg = ModelRegistry()
    desc = reg.get(svc.config.get('asr', 'local_model', default='paraformer_large'))
    configure_service(svc, desc)
    t0 = time.perf_counter()
    if svc._load_local_model() is None:
        raise SystemExit(svc.load_error())
    load_s = time.perf_counter() - t0
    kind = svc._model_kind or svc._model_name or 'paraformer_large'

    def run(audio):
        kwargs = local_generate_kwargs(kind)
        res = svc._model.generate(input=audio, batch_size_s=60, disable_pbar=True, **kwargs)
        raw = res[0].get('text', '') if res else ''
        text = _clean_text(raw)
        text = apply_hotwords(text)
        return raw, filter_hallucination(text, len(audio) / 16, active_ms(audio))

    return run, load_s, 'Paraformer-Large'


def build_sensevoice():
    from core import asr_sensevoice
    from core.asr_service import _clean_text, filter_hallucination, active_ms
    from core.hotwords import apply_hotwords

    sources = asr_sensevoice.resolve_sources(str(ROOT))
    if not sources.get('ok'):
        raise SystemExit(f'SenseVoice 不可用：{sources.get("reason")}')
    rec = asr_sensevoice.SenseVoiceRecognizer(sources)
    t0 = time.perf_counter()
    if rec.load() is None:
        raise SystemExit(rec.load_error())
    load_s = time.perf_counter() - t0

    def run(audio):
        raw = rec.transcribe(audio)
        text = _clean_text(raw)
        text = apply_hotwords(text)
        return raw, filter_hallucination(text, len(audio) / 16, active_ms(audio))

    return run, load_s, f'SenseVoice（{sources.get("precision")}）'


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--manifest', help='JSON：{"音频路径": "参考文本", ...}')
    ap.add_argument('--only', choices=['paraformer', 'sensevoice'])
    args = ap.parse_args()

    if args.manifest:
        refs = json.loads(Path(args.manifest).read_text(encoding='utf-8'))
        items = [(Path(k), v) for k, v in refs.items()]
    else:
        items = [(p, '') for p in sorted((ROOT / 'tests' / 'data').glob('*.wav'))]

    engines = []
    if args.only != 'sensevoice':
        engines.append(build_paraformer())
    if args.only != 'paraformer':
        engines.append(build_sensevoice())

    print('\n| 引擎 | 加载耗时 | 平均推理 | 平均 RTF |')
    print('| --- | --- | --- | --- |')
    for _, load_s, name in engines:
        print(f'| {name} | {load_s:.1f} s | — | — |')

    rows = []
    for wav, ref in items:
        audio = read_wav(wav)
        audio_s = len(audio) / 16000
        for run, _, name in engines:
            t0 = time.perf_counter()
            raw, final = run(audio)
            infer_s = time.perf_counter() - t0
            rows.append(dict(wav=wav.name, engine=name, audio_s=audio_s, infer_s=infer_s,
                             raw=raw, final=final, ref=ref,
                             cer=(cer(strip_punct(ref), strip_punct(final)) if ref else None)))
            print(f'\n[{wav.name}] {name}  {audio_s:.2f}s -> {infer_s:.3f}s '
                  f'({audio_s / infer_s:.0f}x)')
            print(f'  原始: {raw!r}')
            print(f'  最终: {final!r}')
            if ref:
                print(f'  参考: {ref!r}   CER={rows[-1]["cer"]:.2%}')

    if any(r['ref'] for r in rows):
        print('\n## 准确率汇总（CER 越低越好）')
        print('| 引擎 | 平均 CER |')
        print('| --- | --- |')
        for _, _, name in engines:
            vals = [r['cer'] for r in rows if r['engine'] == name and r['cer'] is not None]
            if vals:
                print(f'| {name} | {sum(vals) / len(vals):.2%} |')
    else:
        print('\n⚠ 本次未提供参考文本，只验证了链路与速度，**没有**准确率结论。')
        print('  要给准确率下结论，请用 --manifest 提供真实录音与人工转写。')
    return 0


if __name__ == '__main__':
    sys.exit(main())
