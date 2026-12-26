"""实测 device_manager 首次探测的真实阻塞耗时（KB-PERF-031）。

**第一次测量我测错了**：探针在 `probe_devices()` 之前就 `import onnxruntime` 了
（344 ms），于是 probe 复用了已导入的模块，只测到 63 ms。
必须**在全新进程里先调 probe_devices**，才能得到真实首次成本。

关键区别：
    进程内什么也不导入 → probe_devices() 自己去 import onnxruntime + 起 nvidia-smi
    进程内先 import onnxruntime → probe_devices() 只付 nvidia-smi 的钱

两次独立子进程对比，才能把「onnxruntime 导入」这笔账算清楚。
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

BASE = r'''
import json, sys, time
root = sys.argv[1]
mode = sys.argv[2]
sys.path.insert(0, root)

# 只做必要的路径准备，**不**碰 onnxruntime
out = {"mode": mode}

if mode == "probe_first":
    from core import device_manager
    device_manager._probe_cache = None
    t0 = time.perf_counter()
    info = device_manager.probe_devices()
    out["seconds"] = time.perf_counter() - t0
    out["gpu_count"] = len(info.get("gpus") or [])
    out["ort_loaded_after"] = "onnxruntime" in sys.modules
elif mode == "ort_first":
    t0 = time.perf_counter()
    import onnxruntime  # noqa: F401
    out["ort_seconds"] = time.perf_counter() - t0
    from core import device_manager
    device_manager._probe_cache = None
    t0 = time.perf_counter()
    device_manager.probe_devices()
    out["seconds"] = time.perf_counter() - t0
elif mode == "smi_only":
    from core.device_manager import _run_nvidia_smi
    t0 = time.perf_counter()
    _run_nvidia_smi("index,name,memory.total,driver_version")
    out["seconds"] = time.perf_counter() - t0

print(json.dumps(out, ensure_ascii=False))
'''


def run(mode: str) -> dict:
    script = ROOT / '.cache' / '_device_probe2.py'
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_text(BASE, encoding='utf-8')
    # 关键：清掉 PYTHONPATH 干扰，保持进程干净
    env = dict(__import__('os').environ)
    env.pop('PYTHONPATH', None)
    p = subprocess.run([sys.executable, str(script), str(ROOT), mode],
                       capture_output=True, text=True, encoding='utf-8',
                       errors='replace', cwd=str(ROOT), env=env, timeout=300)
    for line in reversed((p.stdout or '').splitlines()):
        if line.strip().startswith('{'):
            try:
                return json.loads(line)
            except json.JSONDecodeError:
                continue
    return {'mode': mode, 'error': (p.stderr or '')[-400:]}


def main() -> int:
    print('=' * 74)
    print('device_manager 首次探测真实耗时（干净进程）')
    print('=' * 74)

    a = run('probe_first')
    b = run('ort_first')
    c = run('smi_only')

    for name, r in (('probe_first', a), ('ort_first', b), ('smi_only', c)):
        if r.get('error'):
            print(f'  {name}: 失败 {r["error"][:60]}')

    print()
    print(f'  [进程内无 onnxruntime] probe_devices 首次: '
          f'{a.get("seconds", 0) * 1000:.0f} ms  (GPU {a.get("gpu_count", "?")} 块)')
    print(f'  [先 import ort]        ort 导入本身: '
          f'{b.get("ort_seconds", 0) * 1000:.0f} ms')
    print(f'  [先 import ort]        之后 probe: '
          f'{b.get("seconds", 0) * 1000:.0f} ms')
    print(f'  [只跑 nvidia-smi]      {c.get("seconds", 0) * 1000:.0f} ms')
    print()

    first = a.get('seconds', 0) * 1000
    print('=' * 74)
    print(f'  真实首次阻塞 ≈ {first:.0f} ms（在 Qt 主线程上就是页面卡这么久）')
    if first >= 200:
        print('  结论：**值得异步化**（≥200 ms 可被用户感知）')
        return 0
    print('  结论：不值得引入异步复杂度')
    return 2


if __name__ == '__main__':
    sys.exit(main())