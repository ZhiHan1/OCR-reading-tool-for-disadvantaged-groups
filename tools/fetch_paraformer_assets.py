"""获取 Paraformer ONNX 资产的确切大小与 SHA-256（KB-PERF-015）。

**为什么需要**：`tools/download_sensevoice.py` 的资产清单必须写死
size + sha256 才能做完整性校验。Paraformer 的 ONNX 是别人托管的，
不能凭记忆填，必须实测取回。

做法：HEAD 拿 Content-Length，再下载到临时文件算 sha256（只算一次）。
"""
from __future__ import annotations

import hashlib
import io
import json
import sys
import urllib.request

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

MIRROR = 'https://hf-mirror.com'
BASE = ('/csukuangfj/sherpa-onnx-paraformer-zh-2024-03-09'
        '/resolve/main/')
FILES = ['model.int8.onnx', 'model.onnx', 'tokens.txt']


def head_size(url: str) -> int:
    req = urllib.request.Request(url, method='HEAD',
                                 headers={'User-Agent': 'ocr-reader/1.0'})
    with urllib.request.urlopen(req, timeout=30) as r:
        return int(r.headers.get('Content-Length') or 0)


def sha256_of(url: str) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    req = urllib.request.Request(url, headers={'User-Agent': 'ocr-reader/1.0'})
    with urllib.request.urlopen(req, timeout=120) as r:
        while True:
            chunk = r.read(1 << 20)
            if not chunk:
                break
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


def main() -> int:
    api = f'{MIRROR}/api/models/csukuangfj/sherpa-onnx-paraformer-zh-2024-03-09'
    req = urllib.request.Request(api, headers={'User-Agent': 'ocr-reader/1.0'})
    with urllib.request.urlopen(req, timeout=30) as r:
        info = json.loads(r.read().decode('utf-8'))
    sha = info.get('sha')
    print(f'仓库最新提交: {sha}')
    print()

    out = {}
    for name in FILES:
        url = f'{MIRROR}{BASE.replace("/main/", "/" + (sha or "main") + "/")}{name}'
        try:
            size = head_size(url)
            print(f'{name}: {size} 字节 ({size / 1048576:.1f} MB) 拿 sha256 中…',
                  flush=True)
            digest, real = sha256_of(url)
            out[name] = {'bytes': real, 'sha256': digest}
            print(f'   sha256 = {digest}')
        except Exception as e:  # noqa: BLE001
            print(f'   ✗ 失败: {type(e).__name__}: {str(e)[:100]}')

    print()
    print('=== 可直接粘进代码的清单 ===')
    for name, meta in out.items():
        print(f"  '{name}': {{'bytes': {meta['bytes']}, "
              f"'sha256': '{meta['sha256']}'}},")
    return 0


if __name__ == '__main__':
    sys.exit(main())
