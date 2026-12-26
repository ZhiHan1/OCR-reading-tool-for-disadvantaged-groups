"""查 GUI 主进程到底加载了哪些重模块（KB-PERF-018）。

**用户怀疑**：实际占用不止 300 多 MB，后台还拉起了别的东西。

主进程实测 307 MB RSS / 455 MB 私有内存。检查它是否悄悄
import 了 torch / funasr 这类重量级依赖——那些会占几百 MB。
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
import json, sys, os, gc
root = sys.argv[1]
sys.path.insert(0, root)
import psutil
proc = psutil.Process()
mem = lambda: proc.memory_info().rss / 1048576

out = {"before": mem()}
import qt_web.main
gc.collect()
out["after_main"] = mem()

# 哪些重模块被加载了
heavy = ["torch", "funasr", "transformers", "onnxruntime", "sherpa_onnx",
         "numpy", "PySide6", "rapidocr", "llama_cpp", "cv2", "sounddevice",
         "yaml", "pandas", "scipy", "sklearn"]
loaded = {}
for name in heavy:
    loaded[name] = name in sys.modules

out["loaded"] = loaded
out["module_count"] = len(sys.modules)

# 找出占用最大的 15 个模块（按源码文件大小粗估，仅作参考）
sizes = []
for name, mod in list(sys.modules.items()):
    f = getattr(mod, "__file__", None)
    if not f:
        continue
    try:
        sz = os.path.getsize(f)
    except OSError:
        continue
    sizes.append((sz, name))
sizes.sort(reverse=True)
out["top_files"] = [(round(s / 1024), n) for s, n in sizes[:12]]

print(json.dumps(out, ensure_ascii=False))
'''


def main() -> int:
    script = ROOT / '.cache' / '_mod_probe.py'
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_text(CHILD, encoding='utf-8')

    p = subprocess.run([sys.executable, str(script), str(ROOT)],
                       capture_output=True, text=True, encoding='utf-8',
                       errors='replace', timeout=300, cwd=str(ROOT))
    data = None
    for line in reversed((p.stdout or '').splitlines()):
        if line.strip().startswith('{'):
            try:
                data = json.loads(line)
                break
            except json.JSONDecodeError:
                continue
    if not data:
        print('测量失败:')
        print((p.stderr or '')[-800:])
        return 1

    print('=' * 70)
    print('GUI 主进程：导入 qt_web.main 前后')
    print('=' * 70)
    print(f'  导入前 {data["before"]:6.0f} MB')
    print(f'  导入后 {data["after_main"]:6.0f} MB')
    print(f'  增量   {data["after_main"] - data["before"]:6.0f} MB')
    print(f'  已加载模块数: {data["module_count"]}')

    print()
    print('重模块是否被加载：')
    for name, ok in data['loaded'].items():
        mark = '✓ 已加载' if ok else '—'
        print(f'  {name:16s} {mark}')

    print()
    print('体积最大的已加载模块文件（KB）：')
    for kb, name in data['top_files']:
        print(f'  {kb:>8} KB  {name}')

    heavy_loaded = [n for n, ok in data['loaded'].items()
                    if ok and n in ('torch', 'funasr', 'transformers', 'llama_cpp')]
    print()
    if heavy_loaded:
        print(f'⚠ GUI 主进程加载了重量级依赖: {heavy_loaded} —— 这是「多出来的几百 MB」')
    else:
        print('✓ GUI 主进程没有加载 torch/funasr/transformers/llama_cpp')
    return 0


if __name__ == '__main__':
    sys.exit(main())
