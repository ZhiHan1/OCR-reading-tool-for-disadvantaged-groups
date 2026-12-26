"""核对打包产物：构建时间、是否含新模型、各子目录体积（KB-PERF-019 续）。

**用户问**：打包后除了模型文件，为什么还有 300 多 MB？是不是有别的模型没放在
模型文件夹里？（OCR 识别模型不算）

上一轮已确认「模型权重全在 模型/ 或 models/ 内」。本脚本补充：
1. 产物构建时间是否早于本次改动
2. 新接入的 sensevoice-onnx / paraformer-onnx 是否在产物里
3. 按子目录拆分体积，看 300+ MB 具体落在哪个目录
"""
from __future__ import annotations

import io
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')


def main() -> int:
    dist_root = ROOT / 'dist'
    if not dist_root.is_dir():
        print('没有 dist/')
        return 1
    builds = sorted((p for p in dist_root.iterdir() if p.is_dir()),
                    key=lambda p: p.stat().st_mtime, reverse=True)
    if not builds:
        print('dist/ 下没有产物目录')
        return 1

    target = builds[0]
    mt = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(target.stat().st_mtime))
    print('=' * 84)
    print(f'最新产物: {target.name}')
    print(f'构建时间: {mt}')
    print('=' * 84)

    app = target / 'OCR_Reader_Web'
    if not app.is_dir():
        # 找一层
        subs = [p for p in target.iterdir() if p.is_dir()]
        app = subs[0] if subs else target

    # 1) 新模型是否在产物里
    print()
    print('一、本次新接入的两个模型是否已打进产物')
    for name in ('sensevoice-onnx', 'paraformer-onnx'):
        hits = list(app.rglob(name))
        print(f'  {name:<20} {"✓ 存在: " + str(hits[0].relative_to(app)) if hits else "✗ 不存在（产物早于本次改动）"}')

    # 2) 顶层子目录体积
    print()
    print('二、产物内顶层子目录体积')
    items = []
    for p in app.iterdir():
        if p.is_dir():
            size = sum(f.stat().st_size for f in p.rglob('*')
                       if f.is_file())
        else:
            size = p.stat().st_size
        items.append((size, p.name, p.is_dir()))
    items.sort(reverse=True)
    total = sum(s for s, _, _ in items)
    print(f'{"名称":<28} {"体积":>10}  类型')
    print('-' * 60)
    for size, name, isdir in items:
        print(f'{name:<28} {size / 1048576:>8.0f} MB  {"目录" if isdir else "文件"}')
    print('-' * 60)
    print(f'{"合计":<28} {total / 1048576:>8.0f} MB')

    # 3) 300+ MB 量级落在哪
    print()
    print('三、「300 多 MB」量级的候选（单目录 250~400 MB）')
    found = False
    for size, name, isdir in items:
        mb = size / 1048576
        if isdir and 250 <= mb <= 400:
            print(f'  {name}: {mb:.0f} MB')
            found = True
    if not found:
        print('  没有单目录落在该区间；300+ MB 是多项相加（见下）')

    # 4) gpu_runtime 明细
    gp = app / '_internal' / 'gpu_runtime'
    if gp.is_dir():
        print()
        print('四、_internal/gpu_runtime 明细（CUDA 运行库）')
        rows = sorted(((f.stat().st_size / 1048576, f.name)
                       for f in gp.rglob('*') if f.is_file()), reverse=True)
        for mb, name in rows:
            print(f'  {mb:8.1f} MB  {name}')
        print(f'  合计 {sum(m for m, _ in rows):.0f} MB')
    return 0


if __name__ == '__main__':
    sys.exit(main())
