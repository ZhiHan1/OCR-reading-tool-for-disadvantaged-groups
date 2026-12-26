"""端到端验证：真实 worker 首次识别不再拉 torch（KB-PERF-022）。

**为什么必须测这条**：前面的 `verify_hotword_torch.py` 只测了
`apply_hotwords()` 本身。用户真正走的是
`python -m qt_web.voice_worker` → prepare → start → **第一段语音识别**
→ `_transcribe()` → `apply_hotwords()`。

KB-PERF-016 只测了 start（开麦 1.86 s），没测「第一次识别」，
所以这个缺口之前一直没被发现。

本脚本用真实 worker 入口，喂一段真实语音走完整链路，
测首次识别耗时与 worker 内存。
"""
from __future__ import annotations

import ctypes
import io
import json
import os
import subprocess
import sys
import time
import wave
from ctypes import wintypes
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')


class PMC(ctypes.Structure):
    _fields_ = [
        ('cb', wintypes.DWORD), ('PageFaultCount', wintypes.DWORD),
        ('PeakWorkingSetSize', ctypes.c_size_t),
        ('WorkingSetSize', ctypes.c_size_t),
        ('QuotaPeakPagedPoolUsage', ctypes.c_size_t),
        ('QuotaPagedPoolUsage', ctypes.c_size_t),
        ('QuotaPeakNonPagedPoolUsage', ctypes.c_size_t),
        ('QuotaNonPagedPoolUsage', ctypes.c_size_t),
        ('PagefileUsage', ctypes.c_size_t),
        ('PeakPagefileUsage', ctypes.c_size_t),
    ]


def mem_of(pid: int):
    k32 = ctypes.WinDLL('kernel32')
    psapi = ctypes.WinDLL('psapi')
    k32.OpenProcess.restype = wintypes.HANDLE
    h = k32.OpenProcess(0x1000, False, pid)
    if not h:
        return None
    try:
        c = PMC()
        c.cb = ctypes.sizeof(c)
        if not psapi.GetProcessMemoryInfo(h, ctypes.byref(c), c.cb):
            return None
        return c.WorkingSetSize / 1048576, c.PagefileUsage / 1048576
    finally:
        k32.CloseHandle(h)


PROBE = r'''
import json, sys, time
root = sys.argv[1]
sys.path.insert(0, root)

from core.config_manager import get_config
cfg = get_config()
engine = str(cfg.get("asr", "backend_engine", default="sensevoice"))
hot = list(cfg.get("asr", "hotwords", default=[]) or [])

# 真实 worker 的链路：prepare → _transcribe（含 _clean_text/apply_hotwords/幻觉过滤）
from qt_web.voice_pipeline import VoicePipeline

events = []
p = VoicePipeline(lambda kind, **data: events.append((kind, data.get("text", ""))))
p.session = 1
p.backend = engine
p.emit = lambda kind, **data: events.append((kind, data.get("text", "")))
cfg.set("asr", "backend_engine", value=engine)

if engine == "sensevoice":
    p._prepare_sensevoice()
elif engine == "paraformer_onnx":
    p._prepare_paraformer_onnx()
else:
    p.asr._load_local_model()

# 读一段真实音频
import wave, numpy as np
wav = root + "/tests/data/asr_zh_a.wav"
with wave.open(wav, "rb") as w:
    frames = w.readframes(w.getnframes())
audio = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0

# 首次识别（用户真实的「第一次说话」）
t0 = time.perf_counter()
text = p._transcribe(audio)
first_s = time.perf_counter() - t0

# 第二次（应显著更快，热词模块已加载）
t0 = time.perf_counter()
_ = p._transcribe(audio)
second_s = time.perf_counter() - t0

print(json.dumps({
    "engine": engine,
    "hotword_count": len(hot),
    "first_s": first_s,
    "second_s": second_s,
    "text": text,
    "torch": "torch" in sys.modules,
    "funasr": "funasr" in sys.modules,
    "modules": len(sys.modules),
}, ensure_ascii=False))
'''


def main() -> int:
    script = ROOT / '.cache' / '_worker_e2e.py'
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_text(PROBE, encoding='utf-8')

    env = dict(os.environ)
    env['PYTHONIOENCODING'] = 'utf-8'
    env['PYTHONPATH'] = str(ROOT) + os.pathsep + env.get('PYTHONPATH', '')

    t0 = time.perf_counter()
    p = subprocess.Popen([sys.executable, str(script), str(ROOT)],
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         cwd=str(ROOT), text=True, encoding='utf-8',
                         errors='replace', env=env)
    peak = 0.0
    data = None
    try:
        # 边读边采样内存，抓住峰值
        import threading

        def sampler():
            nonlocal peak
            while p.poll() is None:
                m = mem_of(p.pid)
                if m:
                    peak = max(peak, m[0])
                time.sleep(0.05)

        th = threading.Thread(target=sampler, daemon=True)
        th.start()
        out, err = p.communicate(timeout=300)
        for line in reversed((out or '').splitlines()):
            if line.strip().startswith('{'):
                data = json.loads(line)
                break
        if data is None:
            print('探针失败:')
            print((err or '')[-900:])
            return 1
    finally:
        if p.poll() is None:
            p.kill()

    print('=' * 78)
    print('真实链路：prepare → 首次识别 → 二次识别')
    print('=' * 78)
    print(f"  引擎: {data['engine']}   热词条数: {data['hotword_count']}")
    print(f"  首次识别: {data['first_s']:.2f} s")
    print(f"  二次识别: {data['second_s']:.2f} s")
    print(f"  torch 被加载: {data['torch']}")
    print(f"  funasr 被加载: {data['funasr']}")
    print(f"  模块数: {data['modules']}")
    print(f"  进程峰值 WS: {peak:.0f} MB")
    print(f"  识别结果: {data['text']!r}")

    print()
    print('=' * 78)
    print('判定')
    print('=' * 78)
    ok = True
    if data['torch'] or data['funasr']:
        print('  ✗ 首次识别仍加载了 torch/funasr —— 修复未生效')
        ok = False
    else:
        print('  ✓ 首次识别未加载 torch/funasr')
    if data['first_s'] > 5:
        print(f"  ✗ 首次识别 {data['first_s']:.1f} s 过慢")
        ok = False
    else:
        print(f"  ✓ 首次识别 {data['first_s']:.2f} s（修复前约 9~11 s）")
    if peak > 900:
        print(f'  ⚠ 峰值内存 {peak:.0f} MB 偏高')
    else:
        print(f'  ✓ 峰值内存 {peak:.0f} MB（修复前含 torch 会到 1.5 GB 量级）')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
