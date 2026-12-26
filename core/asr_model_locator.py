"""找出本机已有的 SenseVoice 模型（KB-ASR-016）。

**为什么需要这个文件**：
同一台机器上，DSH（DeepSeek-Harness）语音输入用的也是
SenseVoice-Small ONNX。它把模型下载到自己私有的用户目录：

    %USERPROFILE%\\.dsh\\speech-to-text\\sensevoice\\models\\
        sensevoice-onnx\\model.int8.onnx   (228 MB)
        sensevoice-onnx\\tokens.txt
        silero\\silero_vad.onnx

本项目按约定把模型放在 `模型/语音/` 下（与 paraformer-large 并列，
打包时外置，不入库）。两者互不共享搜索路径，但**资产完全相同**
（固定修订 + SHA-256，见 tools/download_sensevoice.py）。

因此正确做法不是“再下载一遍”，而是：

1. **就地引用**（首选）：把这三条绝对路径直接交给识别器，零复制、零磁盘占用。
2. **复制到本项目目录**（可选）：用户希望模型跟项目一起移动/备份时用。
3. **联网下载**（最后手段）：本机没有时才走。

`resolve()` 按上面的优先级返回一套可用路径，并给出 `source`
（`local` / `dsh` / `download`），供 UI 说明“这份模型从哪来的”。

⚠️ 引用 DSH 的目录有一个已知边界：**用户在 DSH 里卸载/清理语音模型后，
本项目的引用会失效**。所以 `resolve()` 会在每次准备时重新 `probe`，
失效时自动回退到下载提示，而不是崩在推理里。
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Optional

# DSH 语音模型可能所在的用户目录（按优先级）
# DSH 的 dataRoot 由 bundle 配置 dshHomePath('speech-to-text','sensevoice') 决定，
# 实测落在 ~/.dsh/speech-to-text/sensevoice。
def dsh_model_dirs() -> list:
    home = Path.home()
    roots = [
        home / '.dsh' / 'speech-to-text' / 'sensevoice' / 'models',
        # 兼容旧版本 DSH 的布局（模型直接放在 dataRoot 下）
        home / '.dsh' / 'speech-to-text' / 'sensevoice',
    ]
    env = os.environ.get('DSH_HOME')
    if env:
        roots.insert(0, Path(env) / 'speech-to-text' / 'sensevoice' / 'models')
    return roots


def _compose(base: Path) -> Optional[dict]:
    """从 DSH 风格的 base 目录拼出一套模型路径。

    DSH 布局：<base>/sensevoice-onnx/model.int8.onnx
              <base>/sensevoice-onnx/tokens.txt
              <base>/silero/silero_vad.onnx
    """
    model_root = base / 'sensevoice-onnx'
    for name in ('model.int8.onnx', 'model.onnx'):
        model = model_root / name
        if model.is_file():
            tokens = model_root / 'tokens.txt'
            vad = base / 'silero' / 'silero_vad.onnx'
            if tokens.is_file() and vad.is_file():
                return {'model': str(model), 'tokens': str(tokens), 'vad': str(vad),
                        'directory': str(base), 'precision': 'int8' if 'int8' in name else 'fp32'}
            return None
    return None


def find_dsh_model() -> Optional[dict]:
    """在本机 DSH 的用户目录里找一套完整的模型。"""
    for base in dsh_model_dirs():
        if not base.is_dir():
            continue
        found = _compose(base)
        if found:
            found['source'] = 'dsh'
            return found
    return None


def report() -> dict:
    """给 UI / 命令行用：本机现有模型都在哪。"""
    local = None
    try:
        from core import asr_sensevoice
        from utils.paths import app_root
        directory = asr_sensevoice.model_dir(str(app_root()))
        info = asr_sensevoice.probe(directory)
        if info.get('ok'):
            local = info
    except Exception:
        pass
    return {'local': local, 'dsh': find_dsh_model(),
            'searched': [str(p) for p in dsh_model_dirs()]}


def copy_from_dsh(dest: str) -> dict:
    """把 DSH 的模型复制到本项目目录（用户希望模型随项目走时用）。"""
    found = find_dsh_model()
    if not found:
        return {'ok': False, 'reason': '本机未找到 DSH 的 SenseVoice 模型'}
    src_base = Path(found['directory'])
    dst_base = Path(dest)
    plan = [
        (Path(found['model']), dst_base / Path(found['model']).name),
        (Path(found['tokens']), dst_base / 'tokens.txt'),
        (Path(found['vad']), dst_base / 'silero_vad.onnx'),
    ]
    dst_base.mkdir(parents=True, exist_ok=True)
    copied = []
    for src, dst in plan:
        if dst.is_file() and dst.stat().st_size == src.stat().st_size:
            continue
        shutil.copy2(src, dst)
        copied.append(dst.name)
    return {'ok': True, 'dest': str(dst_base), 'copied': copied,
            'bytes': sum(d.stat().st_size for _, d in plan if d.is_file())}


if __name__ == '__main__':
    import json
    print(json.dumps(report(), ensure_ascii=False, indent=2))
