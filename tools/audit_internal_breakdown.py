"""拆解打包产物 _internal 的 3247 MB（KB-PERF-020）。

**用户问**：打包后除了模型，还有 3 个多 G。是不是有别的模型没放对地方？
另外 OCR 有必要用 GPU 吗？没必要的话 CUDA 可以移除。

本脚本按子目录拆 _internal，并标出「能否移除」。
"""
from __future__ import annotations

import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

# 能否移除的判断（依据 KB-PERF-011 / KB-PERF-013 的既有结论）
NOTES = {
    'gpu_runtime': 'CUDA 运行库 —— 移除则 OCR 从 GPU 退回 CPU（实测慢 3~5 倍）',
    'torch': 'funasr 硬依赖（922 个模块）—— 只有保留 funasr 档才需要',
    'PySide6': 'Qt/Chromium 界面必需',
    'onnxruntime': 'OCR 推理后端；其中 providers_cuda.dll 属 GPU 部分',
    'cv2': 'OpenCV —— rapidocr 预处理依赖',
    'numpy': '数值库必需',
    'scipy': 'funasr 依赖（signal 处理）',
    'transformers': '若只走本地模型可能不需要',
    'jieba': '分词（文本修正）',
    'PIL': 'Pillow 图像处理必需',
    'python314.dll': '解释器',
}


def main() -> int:
    dist_root = ROOT / 'dist'
    builds = sorted((p for p in dist_root.iterdir() if p.is_dir()),
                    key=lambda p: p.stat().st_mtime, reverse=True) if dist_root.is_dir() else []
    if not builds:
        print('没有 dist/')
        return 1
    app = builds[0] / 'OCR_Reader_Web'
    internal = app / '_internal'
    if not internal.is_dir():
        print('找不到 _internal:', internal)
        return 1

    items = []
    for p in internal.iterdir():
        try:
            if p.is_dir():
                size = sum(f.stat().st_size for f in p.rglob('*') if f.is_file())
            else:
                size = p.stat().st_size
        except OSError:
            continue
        items.append((size, p.name, p.is_dir()))
    items.sort(reverse=True)
    total = sum(s for s, _, _ in items)

    print('=' * 92)
    print(f'_internal 按子目录拆解  合计 {total / 1048576:.0f} MB')
    print('=' * 92)
    print(f'{"名称":<26} {"体积":>10} {"占比":>7}  说明')
    print('-' * 92)
    for size, name, isdir in items:
        if size < 3 * 1048576:
            continue
        mb = size / 1048576
        note = NOTES.get(name, '')
        print(f'{name:<26} {mb:>8.1f} MB {mb * 1048576 / total * 100:>6.1f}%  {note}')

    small = sum(s for s, _, _ in items if s < 3 * 1048576)
    print(f'{"（<3MB 的零碎项合计）":<26} {small / 1048576:>8.1f} MB')

    # 可选的裁剪分析
    print()
    print('=' * 92)
    print('可裁剪项分析')
    print('=' * 92)
    gpu = next((s for s, n, _ in items if n == 'gpu_runtime'), 0)
    torch = next((s for s, n, _ in items if n == 'torch'), 0)
    ort = next((s for s, n, _ in items if n == 'onnxruntime'), 0)
    print(f'  gpu_runtime        {gpu / 1048576:8.1f} MB  '
          f'→ 移除后 OCR 改 CPU（实测 3~5 倍慢）')
    print(f'  torch              {torch / 1048576:8.1f} MB  '
          f'→ 只在放弃 funasr 档时可移除')
    print(f'  onnxruntime（含CUDA EP）{ort / 1048576:8.1f} MB  '
          f'→ cuda provider 可随 gpu_runtime 一起去')

    cuda_ep = internal / 'onnxruntime' / 'capi' / 'onnxruntime_providers_cuda.dll'
    if cuda_ep.is_file():
        print(f'    其中 {cuda_ep.name}: {cuda_ep.stat().st_size / 1048576:.1f} MB')

    cuda_ep_bytes = cuda_ep.stat().st_size if cuda_ep.is_file() else 0
    only_cuda_mb = (gpu + cuda_ep_bytes) / 1048576
    # 注意：gpu/torch 单位是**字节**，paraformer-large 859 是 **MB**，不能直接相加。
    no_torch_mb = only_cuda_mb + torch / 1048576 + 859
    print(f'  仅去 CUDA（保留 torch/funasr）：省 {only_cuda_mb:.0f} MB')
    print(f'  去 CUDA + 去 torch + 去 paraformer-large 权重：'
          f'省约 {no_torch_mb / 1024:.2f} GB（但失去 funasr 档与离线兜底）')
    return 0


if __name__ == '__main__':
    sys.exit(main())
