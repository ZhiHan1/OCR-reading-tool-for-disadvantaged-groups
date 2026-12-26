"""探测 sherpa-onnx 官方 Paraformer 模型仓库（HF-Mirror）。

目的：确认能否拿到「Paraformer 的 ONNX 版本」，从而让 Paraformer 也
走 sherpa-onnx（去掉 PyTorch，内存大幅下降）。

**为什么不直接用现有的 model.pt**：sherpa-onnx 需要的是**已经导出并
量化好的 ONNX**，且配套 tokens.txt。现有目录里是 PyTorch 权重 +
FunASR 的 tokens.json，格式不同。
"""
from __future__ import annotations

import io
import json
import sys
import urllib.request

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

MIRROR = 'https://hf-mirror.com'
CANDIDATES = [
    'csukuangfj/sherpa-onnx-paraformer-zh-2024-03-09',
    'csukuangfj/sherpa-onnx-paraformer-zh-small-2024-03-09',
    'csukuangfj/sherpa-onnx-paraformer-zh-2023-09-14',
]


def list_files(repo: str):
    url = f'{MIRROR}/api/models/{repo}'
    try:
        req = urllib.request.Request(url, headers={'User-Agent': 'ocr-reader/1.0'})
        with urllib.request.urlopen(req, timeout=25) as r:
            data = json.loads(r.read().decode('utf-8'))
    except Exception as e:
        return None, f'{type(e).__name__}: {str(e)[:80]}'
    files = []
    for s in data.get('siblings', []) or []:
        name = s.get('rfilename')
        if name:
            files.append(name)
    return files, None


def main() -> int:
    for repo in CANDIDATES:
        print('=' * 70)
        print(repo)
        print('=' * 70)
        files, err = list_files(repo)
        if err:
            print('  查询失败:', err)
            continue
        wanted = [f for f in files
                  if f.endswith('.onnx') or 'tokens' in f.lower()]
        for f in sorted(wanted):
            print('  ', f)
        if not wanted:
            print('   （没有 onnx/tokens 文件）')
        print(f'   共 {len(files)} 个文件')
        print()
    return 0


if __name__ == '__main__':
    sys.exit(main())
