"""实测：SenseVoice 与 Paraformer 各自的内存占用与加载耗时。

**目的**：用数据回答「DSH 为什么内存小、打开快」，
并确认本项目切成 SenseVoice 后实际拿到了多少收益。

测量方式：
- 在**独立子进程**里加载模型（与真实架构一致：语音跑在 worker 进程）；
- 用 psutil 读该进程的 RSS（工作集），这是用户真正在任务管理器里看到的量；
- 分三段采样：导入前 / 导入后 / 模型加载后。
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


CHILD = r'''
import json, sys, time, os
engine = sys.argv[1]
sys.path.insert(0, sys.argv[2])
import psutil

def rss_mb():
    return psutil.Process(os.getpid()).memory_info().rss / 1048576

out = {"engine": engine}
out["baseline_mb"] = rss_mb()

t0 = time.perf_counter()
if engine == "sensevoice":
    from core import asr_sensevoice
    src = asr_sensevoice.resolve_sources(sys.argv[2])
    if not src.get("ok"):
        out["error"] = src.get("reason"); print(json.dumps(out)); sys.exit(0)
    out["import_s"] = time.perf_counter() - t0
    out["after_import_mb"] = rss_mb()
    t1 = time.perf_counter()
    rec = asr_sensevoice.SenseVoiceRecognizer(src)
    ok = rec.load() is not None
    out["load_s"] = time.perf_counter() - t1
    out["loaded"] = ok
    if not ok:
        out["error"] = rec.load_error()
else:
    from core.asr_service import ASRService
    from qt_web.asr_models import configure_service, ModelRegistry
    out["import_s"] = time.perf_counter() - t0
    out["after_import_mb"] = rss_mb()
    t1 = time.perf_counter()
    svc = ASRService()
    reg = ModelRegistry()
    desc = reg.get(svc.config.get("asr", "local_model", default="paraformer_large"))
    configure_service(svc, desc)
    ok = svc._load_local_model() is not None
    out["load_s"] = time.perf_counter() - t1
    out["loaded"] = ok
    if not ok:
        out["error"] = svc.load_error()

out["after_load_mb"] = rss_mb()
print(json.dumps(out))
'''


def run_child(engine: str) -> dict:
    script = ROOT / '.cache' / '_mem_probe.py'
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_text(CHILD, encoding='utf-8')
    proc = subprocess.run([sys.executable, str(script), engine, str(ROOT)],
                          capture_output=True, text=True, encoding='utf-8', errors='replace')
    for line in reversed((proc.stdout or '').splitlines()):
        line = line.strip()
        if line.startswith('{'):
            try:
                return json.loads(line)
            except json.JSONDecodeError:
                continue
    return {'engine': engine, 'error': (proc.stderr or '无输出')[-400:]}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--engine', choices=['sensevoice', 'paraformer', 'both'], default='both')
    args = ap.parse_args()

    engines = ['sensevoice', 'paraformer'] if args.engine == 'both' else [args.engine]
    rows = []
    for e in engines:
        print(f'正在测量 {e} …', flush=True)
        rows.append(run_child(e))

    print()
    print('| 引擎 | 导入耗时 | 加载模型 | 加载后 RSS | 相比基线增加 |')
    print('| --- | --- | --- | --- | --- |')
    for r in rows:
        if r.get('error') and not r.get('loaded'):
            print(f'| {r["engine"]} | — | — | 失败: {str(r["error"])[:60]} | — |')
            continue
        inc = r['after_load_mb'] - r['baseline_mb']
        print(f'| {r["engine"]} | {r.get("import_s", 0):.1f} s | {r.get("load_s", 0):.2f} s '
              f'| {r.get("after_load_mb", 0):.0f} MB | +{inc:.0f} MB |')

    print()
    print('说明：RSS 含 Python + numpy/onnxruntime 运行时，是任务管理器里看到的量。')
    return 0


if __name__ == '__main__':
    sys.exit(main())
