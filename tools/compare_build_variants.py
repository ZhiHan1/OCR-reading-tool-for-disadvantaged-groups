"""对比完整版与 CPU 精简版的体积（KB-PERF-020）。

打包完成后运行：列出 dist/ 下最近两次产物，按体积与关键构件对比。
"""
from __future__ import annotations

import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')


def size_of(p: Path) -> int:
    if p.is_file():
        return p.stat().st_size
    if p.is_dir():
        return sum(f.stat().st_size for f in p.rglob('*') if f.is_file())
    return 0


def inspect(build: Path) -> dict:
    app = build / 'OCR_Reader_Web'
    if not app.is_dir():
        subs = [p for p in build.iterdir() if p.is_dir()]
        app = subs[0] if subs else build
    internal = app / '_internal'
    return {
        'name': build.name,
        'app': app,
        'program': sum(f.stat().st_size for f in app.rglob('*') if f.is_file()),
        'gpu_runtime': size_of(internal / 'gpu_runtime'),
        'cuda_ep': size_of(internal / 'onnxruntime' / 'capi'
                           / 'onnxruntime_providers_cuda.dll'),
        'manifest': (app / 'gpu-runtime-manifest.json').is_file(),
    }


def main() -> int:
    dist = ROOT / 'dist'
    builds = sorted((p for p in dist.iterdir() if p.is_dir()),
                    key=lambda p: p.stat().st_mtime, reverse=True)
    if len(builds) < 2:
        print('至少需要两次产物才能对比；当前:',
              [b.name for b in builds] or '无')
        return 1

    rows = [inspect(b) for b in builds[:4]]
    print('=' * 88)
    print('产物对比（含外置模型，所以「程序体积」才是关键）')
    print('=' * 88)
    print(f'{"产物":<34} {"程序体积":>12} {"gpu_runtime":>13} {"CUDA EP":>11} {"清单":>6}')
    print('-' * 88)
    for r in rows:
        print(f'{r["name"]:<34} {r["program"] / 1024 ** 3:>9.2f} GiB '
              f'{r["gpu_runtime"] / 1048576:>10.0f} MB '
              f'{r["cuda_ep"] / 1048576:>8.0f} MB {"有" if r["manifest"] else "无":>6}')

    # 找一对完整/CPU
    full = next((r for r in rows if not r['name'].endswith('-cpu')), None)
    cpu = next((r for r in rows if r['name'].endswith('-cpu')), None)
    if full and cpu:
        saved = full['program'] - cpu['program']
        print()
        print(f'CPU 版相比完整版节省: {saved / 1024 ** 3:.2f} GiB '
              f'（{saved / 1048576:.0f} MB）')
        expect = (full['gpu_runtime'] + full['cuda_ep'] - cpu['gpu_runtime']
                  - cpu['cuda_ep']) / 1048576
        print(f'其中 CUDA 构件差值: {expect:.0f} MB')
        ok = cpu['gpu_runtime'] == 0 and cpu['cuda_ep'] == 0 and not cpu['manifest']
        print('CPU 版 CUDA 构件已清空:', '✓' if ok else '✗')
        return 0 if ok else 1
    print()
    print('还没凑齐「完整版 + CPU 版」各一份，无法对比。')
    return 0


if __name__ == '__main__':
    sys.exit(main())
