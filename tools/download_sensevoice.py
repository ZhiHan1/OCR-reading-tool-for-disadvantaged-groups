"""下载并校验 SenseVoice-Small ONNX 模型（KB-ASR-015）。

复用 DSH 语音输入所用的同一组固定资产（`runtime/assets.json` 的
URL / 字节数 / SHA-256），保证与本项目其它模型互不干扰。

默认下载 INT8：约 228 MB，精度与 FP32 实测无可见差异（KB-ASR-008/009）。

用法：
    py -3.14 tools/download_sensevoice.py                # 下载 INT8 + 词表 + VAD
    py -3.14 tools/download_sensevoice.py --precision fp32
    py -3.14 tools/download_sensevoice.py --check        # 只校验已有文件
    py -3.14 tools/download_sensevoice.py --dest <目录>

设计原则：
- **幂等**：已存在且大小/哈希正确的文件直接跳过。
- **原子**：先写 `.part`，校验通过后再改名，中断不会留下半个文件。
- **不写原模型目录**：产物落在 `模型/语音/sensevoice-onnx/`，与 paraformer 并列。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import urllib.request
from pathlib import Path

# 固定修订的资产清单（与 DSH 0.2.2-rc.3 的 runtime/assets.json 完全一致）
ASSETS = {
    'int8': {
        'name': 'model.int8.onnx',
        'bytes': 239233841,
        'sha256': 'c71f0ce00bec95b07744e116345e33d8cbbe08cef896382cf907bf4b51a2cd51',
        'url': ('https://huggingface.co/csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17/'
                'resolve/2365baeacb507f821a0c8120fcee3d484dba7a07/model.int8.onnx'),
    },
    'fp32': {
        'name': 'model.onnx',
        'bytes': 937617178,
        'sha256': '977016bd9c79f9eb343430b5cc305e07ab64d5212dff41b0dcfa1694bee9a8cb',
        'url': ('https://huggingface.co/csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17/'
                'resolve/2365baeacb507f821a0c8120fcee3d484dba7a07/model.onnx'),
    },
}

TOKENS = {
    'name': 'tokens.txt',
    'bytes': 315894,
    'sha256': 'f449eb28dc567533d7fa59be34e2abca8784f771850c78a47fb731a31429a1dc',
    'url': ('https://huggingface.co/csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17/'
            'resolve/2365baeacb507f821a0c8120fcee3d484dba7a07/tokens.txt'),
}

VAD = {
    'name': 'silero_vad.onnx',
    'bytes': 1807522,
    'sha256': 'a35ebf52fd3ce5f1469b2a36158dba761bc47b973ea3382b3186ca15b1f5af28',
    'url': ('https://huggingface.co/csukuangfj/vad/'
            'resolve/fba88cd2e921609e7675c3aaf51e0b9b295da4bc/silero_vad.onnx'),
}

# Hugging Face 在国内经常连不上，镜像优先（两者内容相同，哈希校验兜底）。
MIRROR = 'https://hf-mirror.com'

# ---- Paraformer 的 ONNX 版本（KB-PERF-015）----
# 让 Paraformer 也走 sherpa-onnx：去掉 PyTorch，859 MB model.pt → 216.8 MB INT8。
# 大小与哈希由 tools/fetch_paraformer_assets.py 实测取得（不是猜的）。
PARAFORMER_REV = '906992d326ebf0c5171cde675aa0902be9e5bc6c'
PARAFORMER_REPO = 'csukuangfj/sherpa-onnx-paraformer-zh-2024-03-09'
PARAFORMER_ASSETS = {
    'int8': {
        'name': 'model.int8.onnx',
        'bytes': 227330205,
        'sha256': '90bc03034ae1bef9575f8cc798cd1519c8be8aa9e8b458a033e32017ff4d584c',
        'url': (f'https://huggingface.co/{PARAFORMER_REPO}'
                f'/resolve/{PARAFORMER_REV}/model.int8.onnx'),
    },
    'fp32': {
        'name': 'model.onnx',
        'bytes': 822641426,
        'sha256': 'ed302fb061dcb65655b5240f5f8cd18d6d6c2f5c2b5cb63184d413d728bc1ec4',
        'url': (f'https://huggingface.co/{PARAFORMER_REPO}'
                f'/resolve/{PARAFORMER_REV}/model.onnx'),
    },
}
PARAFORMER_TOKENS = {
    'name': 'tokens.txt',
    'bytes': 75354,
    'sha256': '6c0e3b35cece259829e6cb5b8d90d13db88f61ea3a2953d11898e4b2bfd7a2e2',
    'url': (f'https://huggingface.co/{PARAFORMER_REPO}'
            f'/resolve/{PARAFORMER_REV}/tokens.txt'),
}

ROOT = Path(__file__).resolve().parent.parent


def _ascii_safe(path: Path) -> bool:
    return str(path).isascii()


def default_dest() -> Path:
    """模型目录：模型/语音/sensevoice-onnx（与 paraformer-large 并列）。"""
    return ROOT / '模型' / '语音' / 'sensevoice-onnx'


def default_paraformer_dest() -> Path:
    """Paraformer 的 ONNX 目录（与原 PyTorch 目录并列，互不覆盖）。"""
    return ROOT / '模型' / '语音' / 'paraformer-onnx'


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b''):
            digest.update(chunk)
    return digest.hexdigest()


def verify(path: Path, asset: dict) -> bool:
    if not path.is_file():
        return False
    if path.stat().st_size != asset['bytes']:
        return False
    return _sha256(path) == asset['sha256']


def _mirror_url(url: str) -> str:
    if not url.startswith('https://huggingface.co/'):
        return url
    return MIRROR + url[len('https://huggingface.co'):]


def download(asset: dict, dest: Path, force: bool = False) -> bool:
    target = dest / asset['name']
    if not force and verify(target, asset):
        print(f'  [跳过] {asset["name"]} 已存在且校验通过')
        return True

    dest.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix(target.suffix + '.part')
    urls = [_mirror_url(asset['url']), asset['url']]
    last_error = None
    for url in urls:
        host = url.split('/')[2]
        try:
            print(f'  [下载] {asset["name"]}  <- {host}  ({asset["bytes"] / 1048576:.1f} MB)')
            req = urllib.request.Request(url, headers={'User-Agent': 'ocr-reader/1.0'})
            with urllib.request.urlopen(req, timeout=60) as response, partial.open('wb') as out:
                total = int(response.headers.get('Content-Length') or asset['bytes'])
                done = 0
                step = max(1, total // 20)
                next_mark = step
                while True:
                    chunk = response.read(1 << 20)
                    if not chunk:
                        break
                    out.write(chunk)
                    done += len(chunk)
                    if done >= next_mark:
                        pct = done * 100 / total if total else 0
                        print(f'         {pct:5.1f}%  {done / 1048576:.1f} MB', flush=True)
                        next_mark += step
            if not verify(partial, asset):
                size = partial.stat().st_size
                raise RuntimeError(f'校验失败：大小 {size}（期望 {asset["bytes"]}）或 SHA-256 不符')
            partial.replace(target)
            print(f'  [完成] {asset["name"]} 校验通过')
            return True
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            print(f'  [失败] {host}: {exc}')
            partial.unlink(missing_ok=True)
    print(f'  [放弃] {asset["name"]}：{last_error}')
    return False


def ascii_bpe_hint(model_dir: Path) -> None:
    """SenseVoice 走 ONNX，不经 sentencepiece，但仍提示中文路径风险（KB-ASR-009）。"""
    if not _ascii_safe(model_dir):
        print(f'  [提示] 模型目录含非 ASCII 字符：{model_dir}')
        print('         sherpa-onnx 的主流程已验证可用；若遇到加载失败，'
              '可用 --dest 指到纯英文目录。')


def write_manifest(dest: Path, precision: str) -> None:
    manifest = {
        'precision': precision,
        'model': ASSETS[precision]['name'],
        'tokens': TOKENS['name'],
        'vad': VAD['name'],
        'assets': {k: {'name': v['name'], 'bytes': v['bytes'], 'sha256': v['sha256']}
                   for k, v in {**ASSETS, 'tokens': TOKENS, 'vad': VAD}.items()},
    }
    (dest / 'manifest.json').write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def main() -> int:
    parser = argparse.ArgumentParser(description='准备本地 ASR 模型（SenseVoice / Paraformer-ONNX）')
    parser.add_argument('--model', choices=['sensevoice', 'paraformer'], default='sensevoice',
                        help='要准备哪个模型')
    parser.add_argument('--precision', choices=['int8', 'fp32'], default='int8')
    parser.add_argument('--dest', default='')
    parser.add_argument('--check', action='store_true', help='只校验，不下载')
    parser.add_argument('--force', action='store_true', help='忽略已有文件重新获取')
    parser.add_argument('--download', action='store_true',
                        help='允许联网下载（默认只尝试本机复制，不联网）')
    args = parser.parse_args()

    if args.model == 'paraformer':
        return _run_paraformer(args)

    dest = Path(args.dest or default_dest())
    print(f'目标目录: {dest}')
    ascii_bpe_hint(dest)

    plan = [ASSETS[args.precision], TOKENS, VAD]
    names = {a['name'] for a in plan}

    if args.check:
        ok = True
        for asset in plan:
            good = verify(dest / asset['name'], asset)
            print(f'  {"[OK]  " if good else "[缺失]"} {asset["name"]}')
            ok = ok and good
        if dest.is_dir():
            extra = [p.name for p in dest.glob('model*.onnx') if p.name not in names]
            for name in extra:
                print(f'  [忽略] {name}（另一种精度的权重，不参与当前选择）')
        return 0 if ok else 1

    # ---- 1) 先就地校验：已经有完整副本就什么都不做 ----
    if not args.force and all(verify(dest / a['name'], a) for a in plan):
        write_manifest(dest, args.precision)
        print(f'\n已就绪，无需任何操作：{dest}')
        return 0

    # ---- 2) 从本机已有副本复制（同一份资产，固定修订 + SHA-256 一致）----
    if not args.force:
        copied = _copy_from_existing(dest, plan)
        if copied:
            print(f'  [复制] 从本机已有副本取得 {", ".join(copied)}')
        if all(verify(dest / a['name'], a) for a in plan):
            write_manifest(dest, args.precision)
            print(f'\n全部就绪（未联网）：{dest}')
            return 0

    if not args.download:
        missing = [a['name'] for a in plan if not verify(dest / a['name'], a)]
        print(f'\n本机没有可复制的完整副本，缺：{", ".join(missing)}')
        print('确认需要联网下载时，加 --download 重跑：')
        print(f'  py -3.14 tools\\download_sensevoice.py --download --precision {args.precision}')
        return 1

    # ---- 3) 联网下载 ----
    results = [download(asset, dest, force=args.force) for asset in plan]
    if all(results):
        write_manifest(dest, args.precision)
        print(f'\n全部就绪：{dest}')
        return 0
    print('\n有文件未下载成功，请检查网络或代理后重试。')
    return 1


def _run_paraformer(args) -> int:
    """准备 Paraformer 的 ONNX 版本（KB-PERF-015）。"""
    dest = Path(args.dest or default_paraformer_dest())
    plan = [PARAFORMER_ASSETS[args.precision], PARAFORMER_TOKENS]

    print(f'目标目录: {dest}')
    if args.check:
        ok = True
        for asset in plan:
            good = verify(dest / asset['name'], asset)
            print(f'  {"[OK]  " if good else "[缺失]"} {asset["name"]}')
            ok = ok and good
        return 0 if ok else 1

    if not args.force and all(verify(dest / a['name'], a) for a in plan):
        print(f'\n已就绪，无需任何操作：{dest}')
        return 0

    if not args.download:
        missing = [a['name'] for a in plan if not verify(dest / a['name'], a)]
        print(f'\n缺：{", ".join(missing)}')
        print('确认联网下载时，加 --download 重跑：')
        print(f'  py -3.14 tools\\download_sensevoice.py --model paraformer --download')
        return 1

    results = [download(asset, dest, force=args.force) for asset in plan]
    if all(results):
        print(f'\n全部就绪：{dest}')
        return 0
    print('\n有文件未下载成功，请检查网络或代理后重试。')
    return 1


def _copy_from_existing(dest: Path, plan) -> list:
    """从本机其它软件已下载的同款模型复制（避免重复下载）。

    目前识别 DSH（DeepSeek-Harness）语音输入的模型目录。
    复制后仍走 SHA-256 校验，源文件不可信也不会污染本项目。
    """
    try:
        from core import asr_model_locator
    except Exception:
        return []
    found = asr_model_locator.find_dsh_model()
    if not found:
        return []
    mapping = {
        'model.int8.onnx': found['model'] if 'int8' in found['model'] else None,
        'model.onnx': found['model'] if 'int8' not in found['model'] else None,
        'tokens.txt': found['tokens'],
        'silero_vad.onnx': found['vad'],
    }
    import shutil

    dest.mkdir(parents=True, exist_ok=True)
    copied = []
    for asset in plan:
        src = mapping.get(asset['name'])
        if not src:
            continue
        src_path = Path(src)
        target = dest / asset['name']
        if not src_path.is_file():
            continue
        if target.is_file() and verify(target, asset):
            continue
        if src_path.stat().st_size != asset['bytes']:
            continue
        shutil.copy2(src_path, target)
        copied.append(asset['name'])
    return copied


if __name__ == '__main__':
    sys.exit(main())
