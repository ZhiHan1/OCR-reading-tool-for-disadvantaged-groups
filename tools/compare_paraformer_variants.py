"""对照实测：Paraformer 三档的内存与速度（KB-PERF-015）。

三档：
1. **FunASR + PyTorch**（现状）：859 MB model.pt，加载 11.95 s，RSS 2261 MB
2. **sherpa-onnx INT8 ONNX**（新增）：216.8 MB，应大幅降低
3. SenseVoice INT8（参照）：334 MB / 1.5 s

同时在每个引擎上验证识别结果是否一致。
"""
from __future__ import annotations

import io
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

CHILD = r'''
import json, sys, time, os
engine = sys.argv[1]
root = sys.argv[2]
sys.path.insert(0, root)
import psutil

proc = psutil.Process()
base = proc.memory_info().rss
wav = os.path.join(root, "tests", "data", "asr_zh_a.wav")
wav2 = os.path.join(root, "tests", "data", "asr_zh_b.wav")

def read_wav(p):
    import wave, numpy as np
    with wave.open(p, "rb") as w:
        rate, ch = w.getframerate(), w.getnchannels()
        frames = w.readframes(w.getnframes())
    pcm = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
    if ch > 1: pcm = pcm.reshape(-1, ch).mean(axis=1)
    return pcm

a1, a2 = read_wav(wav), read_wav(wav2)
out = {"engine": engine, "base_mb": base / 1048576}

t0 = time.perf_counter()
if engine == "paraformer_onnx":
    from core import asr_paraformer_onnx as mod
    info = mod.probe(os.path.join(root, "模型", "语音", "paraformer-onnx"))
    if not info.get("ok"):
        out["error"] = info.get("reason"); print(json.dumps(out)); sys.exit(0)
    rec = mod.ParaformerOnnxRecognizer(info)
    ok = rec.load() is not None
    run = rec.transcribe
elif engine == "paraformer_funasr":
    from core.asr_service import ASRService, local_generate_kwargs
    from qt_web.asr_models import configure_service, ModelRegistry
    svc = ASRService()
    configure_service(svc, ModelRegistry().get(
        svc.config.get("asr", "local_model", default="paraformer_large")))
    ok = svc._load_local_model() is not None
    kind = svc._model_kind or "paraformer_large"
    def run(x):
        r = svc._model.generate(input=x, batch_size_s=60, disable_pbar=True,
                                **local_generate_kwargs(kind))
        return r[0].get("text", "") if r else ""
elif engine == "sensevoice":
    from core import asr_sensevoice as mod
    src = mod.resolve_sources(root)
    if not src.get("ok"):
        out["error"] = src.get("reason"); print(json.dumps(out)); sys.exit(0)
    rec = mod.SenseVoiceRecognizer(src)
    ok = rec.load() is not None
    run = rec.transcribe
else:
    out["error"] = "unknown engine"; print(json.dumps(out)); sys.exit(0)

out["load_s"] = time.perf_counter() - t0
out["loaded"] = ok
if not ok:
    out["error"] = "load failed"; print(json.dumps(out)); sys.exit(0)

out["after_load_mb"] = proc.memory_info().rss / 1048576

t0 = time.perf_counter()
t1 = run(a1)
d1 = time.perf_counter() - t0
t0 = time.perf_counter()
t2 = run(a2)
d2 = time.perf_counter() - t0
out["text1"] = t1
out["text2"] = t2
out["infer_ms"] = (d1 + d2) / 2 * 1000
out["after_run_mb"] = proc.memory_info().rss / 1048576
print(json.dumps(out, ensure_ascii=False))
'''


def probe(engine: str) -> dict:
    script = ROOT / '.cache' / '_pf_probe.py'
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_text(CHILD, encoding='utf-8')
    p = subprocess.run([sys.executable, str(script), engine, str(ROOT)],
                       capture_output=True, text=True, encoding='utf-8', errors='replace')
    for line in reversed((p.stdout or '').splitlines()):
        line = line.strip()
        if line.startswith('{'):
            try:
                return json.loads(line)
            except json.JSONDecodeError:
                continue
    return {'engine': engine, 'error': (p.stderr or '无输出')[-400:]}


def main() -> int:
    engines = ['paraformer_funasr', 'paraformer_onnx', 'sensevoice']
    rows = []
    for e in engines:
        print(f'测量 {e} …', flush=True)
        rows.append(probe(e))

    print()
    print('| 引擎 | 加载 | 加载后 RSS | 单次推理 | 内存Δ |')
    print('| --- | --- | --- | --- | --- |')
    for r in rows:
        if r.get('error') and not r.get('loaded'):
            print(f'| {r["engine"]} | — | 失败: {str(r["error"])[:50]} | — | — |')
            continue
        print(f'| {r["engine"]} | {r.get("load_s", 0):.2f} s '
              f'| {r.get("after_load_mb", 0):.0f} MB '
              f'| {r.get("infer_ms", 0):.0f} ms '
              f'| +{r.get("after_load_mb", 0) - r.get("base_mb", 0):.0f} MB |')

    print()
    print('=== 识别结果对照 ===')
    for r in rows:
        if r.get('text1'):
            print(f'{r["engine"]:22s}')
            print(f'   句1: {r["text1"]!r}')
            print(f'   句2: {r["text2"]!r}')

    texts = {r['engine']: (r.get('text1'), r.get('text2'))
             for r in rows if r.get('text1')}
    if len(texts) >= 2:
        vals = list(texts.values())
        if all(v == vals[0] for v in vals):
            print('\n✓ 三个引擎识别结果完全一致')
        else:
            print('\n⚠ 识别结果存在差异（见上）')
    return 0


if __name__ == '__main__':
    sys.exit(main())
