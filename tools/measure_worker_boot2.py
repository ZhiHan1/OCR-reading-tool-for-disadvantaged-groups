"""准确测量 worker 冷启动：patch 掉 reload_config 的覆盖（KB-PERF-016）。

**上次测错的原因**：`voice_pipeline.prepare()` 第一句就是
`self.asr.config = reload_config()`，会从磁盘重读配置，
把测试脚本在内存里 `set()` 的值覆盖掉——于是三个"引擎"其实都跑了
config.yaml 里的 funasr，测出来都是 11 秒。

本次正确做法：把 `reload_config` 打补丁，让它返回的配置里
带上我们想要的 `backend_engine`，真正走到对应分支。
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
import sys, json
root = {root!r}
engine = {engine!r}
sys.path.insert(0, root)

# patch reload_config：让 prepare() 里的 reload 也带上目标引擎
import core.config_manager as cm
_orig_reload = cm.reload_config
def _patched_reload():
    cfg = _orig_reload()
    cfg.set("asr", "backend_engine", value=engine)
    return cfg
cm.reload_config = _patched_reload

# voice_pipeline 里是 `from core.config_manager import reload_config`，
# 已经绑定了原函数，必须一起替换
import qt_web.voice_pipeline as vp
vp.reload_config = _patched_reload

from qt_web.voice_worker import main
main()
'''

MODEL_MSG = {'id': 'paraformer_large', 'name': 'Paraformer-Large',
             'path': 'placeholder'}


def measure(engine: str, label: str) -> dict:
    wrapper = ROOT / '.cache' / f'_wb_{engine}.py'
    wrapper.parent.mkdir(parents=True, exist_ok=True)
    wrapper.write_text(WRAPPER.format(root=str(ROOT), engine=engine), encoding='utf-8')

    msg = dict(MODEL_MSG, path=str(ROOT / '模型' / '语音' / 'paraformer-large'))
    cmd = json.dumps({'command': 'load', 'session': 1, 'model': msg},
                     ensure_ascii=False) + '\n'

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
            if m.get('type') in ('model', 'error'):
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
                          ('paraformer_onnx', 'Paraformer ONNX'),
                          ('funasr', 'Paraformer + PyTorch')):
        print(f'测量 {label} …', flush=True)
        r = measure(engine, label)
        rows.append(r)
        print(f'   就绪 {r["ready"] or 0:.2f}s')
        for el, kind, text in r['events']:
            print(f'     {el:6.2f}s [{kind}] {text[:70]}')
        print()

    print('=' * 74)
    print('| 引擎 | 冷启动 → 模型就绪（用户实际等待） |')
    print('| --- | --- |')
    for r in rows:
        rd = f'**{r["ready"]:.2f} s**' if r['ready'] else '失败'
        print(f'| {r["label"]} | {rd} |')
    return 0


if __name__ == '__main__':
    sys.exit(main())
