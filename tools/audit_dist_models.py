"""盘点打包后产物里「不在 模型/ 之外」的大文件（KB-PERF-019）。

**用户问**：打包后为什么还有 300 多 MB？是不是有别的模型没放在 `模型/` 里？
（OCR 识别模型不算）

这里扫描 `dist/` 下打包产物的 `_internal/`，列出所有大文件，
并区分：模型权重 / Chromium 资源 / Python 运行时 DLL / 其它。
"""
from __future__ import annotations

import io
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

MODEL_EXT = {'.onnx', '.pt', '.pth', '.gguf', '.safetensors', '.tflite',
             '.mnn', '.pdmodel', '.pdiparams', '.npz', '.h5'}
# Chromium 的资源：.pak / V8 快照 .bin / ICU
CHROME_HINT = ('qtwebengine', 'qt6webengine', 'resources', 'locales',
               'icudtl', 'v8_context_snapshot', 'snapshot_blob', '.pak')


def find_dist() -> list[Path]:
    cands = []
    for p in (ROOT / 'dist').glob('*/'):
        if p.is_dir():
            cands.append(p)
    cands.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return cands


def classify(rel: Path) -> str:
    low = str(rel).lower()
    ext = rel.suffix.lower()
    if ext in MODEL_EXT:
        return '模型权重'
    if any(h in low for h in CHROME_HINT):
        return 'Chromium/Qt 资源'
    if ext in ('.dll', '.pyd'):
        if 'nvidia' in low or low.startswith(('cublas', 'cudnn', 'cufft', 'curand',
                                              'nvrtc', 'torch_', 'c10', 'cudart')):
            return 'CUDA/NVIDIA 运行库'
        if low.startswith('qt6') or 'pyside6' in low:
            return 'Qt DLL'
        if 'torch' in low or low.startswith(('_c10', 'c10')):
            return 'torch 运行库'
        return 'Python/第三方 DLL'
    if ext in ('.pyd', '.so'):
        return 'Python 扩展'
    if ext in ('.pyc', '.py'):
        return 'Python 源码/字节码'
    return '其它'


def main() -> int:
    dists = find_dist()
    if not dists:
        print('没有 dist/ 目录，先打包：py -3.14 build_web.py')
        return 1

    target = dists[0]
    print(f'最新产物: {target}')
    internal = target / '_internal'
    base = internal if internal.is_dir() else target
    print(f'扫描目录: {base}')
    print()

    rows = []
    total = 0
    for f in base.rglob('*'):
        try:
            if not f.is_file():
                continue
            size = f.stat().st_size
        except OSError:
            continue
        total += size
        if size >= 3 * 1048576:
            rows.append((size / 1048576, f.relative_to(base)))

    print(f'产物合计 {total / 1048576:.0f} MB，其中 >=3MB 的文件 {len(rows)} 个')
    print()

    groups: dict[str, list] = defaultdict(list)
    for mb, rel in rows:
        groups[classify(rel)].append((mb, rel))

    order = ['模型权重', 'Chromium/Qt 资源', 'CUDA/NVIDIA 运行库', 'torch 运行库',
             'Qt DLL', 'Python/第三方 DLL', 'Python 扩展', 'Python 源码/字节码', '其它']
    print('=' * 88)
    print('按类别汇总')
    print('=' * 88)
    grand = 0
    for key in order:
        items = groups.get(key) or []
        if not items:
            continue
        sub = sum(mb for mb, _ in items)
        grand += sub
        print(f'{key:<22} {sub:>9.1f} MB  ({len(items)} 个)')
    print('-' * 88)
    print(f'{"合计":<22} {grand:>9.1f} MB')

    for key in order:
        items = groups.get(key) or []
        if not items:
            continue
        print()
        print('=' * 88)
        print(f'{key}（{len(items)} 个，前 25）')
        print('=' * 88)
        for mb, rel in sorted(items, reverse=True)[:25]:
            print(f'  {mb:8.1f} MB  {rel}')
        if len(items) > 25:
            print(f'  ... 另有 {len(items) - 25} 个')

    print()
    print('=' * 88)
    print('模型权重是否放在 模型/ 之外？')
    print('=' * 88)
    models = groups.get('模型权重') or []
    if not models:
        print('  产物内没有模型权重文件（说明权重确实外置了）')
    else:
        for mb, rel in sorted(models, reverse=True):
            inside = '模型' in str(rel) or 'models' in str(rel).lower()
            print(f'  {mb:8.1f} MB  {rel}  '
                  f'{"（在模型目录内）" if inside else "← 在模型目录之外！"}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
