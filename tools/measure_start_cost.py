"""量化：真实录音（start 命令）到底等多久（KB-PERF-016）。

**发现**：`VoicePipeline.start()` 无论 `backend_engine` 是什么，
都会 `from funasr import AutoModel` 加载 FSMN-VAD 做分段。
`import funasr` 实测 **10.5 秒**（含 torch）。

于是「SenseVoice 只要 1.4 秒」这个收益被 VAD 完全抵消——
用户第一次真正录音时仍要等十几秒。

本脚本用真实 `start` 命令测量，并对比「只 prepare」与「含 VAD」的差距。
"""
from __future__ import annotations

import io
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

WRAPPER = r'''
import sys
root = {root!r}
engine = {engine!r}
sys.path.insert(0, root)

import core.config_manager as cm
_orig = cm.reload_config
def _patched():
    cfg = _orig()
    cfg.set("asr", "backend_engine", value=engine)
    return cfg
cm.reload_config = _patched
import qt_web.voice_pipeline as vp
vp.reload_config = _patched

from qt_web.voice_worker import main
main()
'''


def measure(engine: str, label: str, command: str) -> dict:
    wrapper = ROOT / '.cache' / f'_st_{engine}.py'
    wrapper.parent.mkdir(parents=True, exist_ok=True)
    wrapper.write_text(WRAPPER.format(root=str(ROOT), engine=engine), encoding='utf-8')

    model = {'id': 'paraformer_large', 'name': 'Paraformer-Large',
             'path': str(ROOT / '模型' / '语音' / 'paraformer-large')}
    payload = {'command': command, 'session': 1, 'model': model}
    if command == 'start':
        payload['options'] = {'mode': 'manual', 'segment_silence_ms': 800,
                              'turn_silence_ms': 3000, 'initial_silence_ms': 15000}
    cmd = json.dumps(payload, ensure_ascii=False) + '\n'

    t0 = time.perf_counter()
    p = subprocess.Popen([sys.executable, '-u', str(wrapper)],
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.DEVNULL, cwd=str(ROOT),
                         text=True, encoding='utf-8', errors='replace')
    events = []
    ready = None
    try:
        p.stdin.write(cmd)
        p.stdin.flush()
        deadline = time.perf_counter() + 120
        while time.perf_counter() < deadline:
            line = p.stdout.readline()
            if not line:
                break
            line = line.strip()
            if not line.startswith('{'):
                continue
            try:
                m = json.loads(line)
            except json.JSONDecodeError:
                continue
            el = time.perf_counter() - t0
            events.append((round(el, 2), m.get('type'), m.get('text', '')))
            # start 完成标志：recording（麦克风已开）或 error
            if m.get('type') in ('recording', 'error'):
                ready = el
                break
    finally:
        p.kill()
        try:
            p.wait(timeout=5)
        except Exception:
            pass
    return {'label': label, 'ready': ready, 'events': events}


def main() -> int:
    rows = []
    for engine, label in (('sensevoice', 'SenseVoice'),
                          ('funasr', 'Paraformer+PyTorch')):
        print(f'=== {label}：只 prepare(load) ===', flush=True)
        r1 = measure(engine, label, 'load')
        print(f'    {r1["ready"] or 0:.2f}s')
        print(f'=== {label}：真实 start（含 VAD）===', flush=True)
        r2 = measure(engine, label, 'start')
        print(f'    {r2["ready"] or 0:.2f}s')
        for el, kind, text in r2['events']:
            print(f'      {el:6.2f}s [{kind}] {text[:60]}')
        rows.append((label, r1['ready'], r2['ready']))
        print()

    print('=' * 74)
    print('| 引擎 | 只加载模型 | 真实 start（含 VAD） | VAD 额外耗时 |')
    print('| --- | --- | --- | --- |')
    for label, a, b in rows:
        a_s = f'{a:.2f} s' if a else '—'
        b_s = f'{b:.2f} s' if b else '—'
        d = f'+{b - a:.2f} s' if (a and b) else '—'
        print(f'| {label} | {a_s} | **{b_s}** | {d} |')
    return 0


if __name__ == '__main__':
    sys.exit(main())
