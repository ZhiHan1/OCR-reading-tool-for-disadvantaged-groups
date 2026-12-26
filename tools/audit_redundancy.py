"""打包产物冗余审计（KB-PERF-021）。

**用户问**：「再看一下哪里还有冗余的地方。」

已知体积大头（`_internal` 3247 MB）：
    gpu_runtime 1843.8 / torch 373.0 / onnxruntime 328.4 / PySide6 305.2
    cv2 111.8 / scipy 46.6 / transformers 40.7 / jieba 29.6 ...

本脚本专门找**冗余**（不是单纯大，而是「重复」或「装了两份」）：
1. 同名 DLL 出现在多处（重复副本）
2. OpenBLAS 被 numpy 和 scipy 各带一份
3. rapidocr 包内模型与 models/ocr 重复
4. Chromium 本地化包 / 调试资源
5. .pyc 与 .py 同时存在
6. 空文件、.dist-info 等无用元数据
"""
from __future__ import annotations

import hashlib
import io
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')


def newest_out() -> Path | None:
    dist = ROOT / 'dist'
    if not dist.is_dir():
        return None
    builds = sorted((p for p in dist.iterdir() if p.is_dir()),
                    key=lambda p: p.stat().st_mtime, reverse=True)
    if not builds:
        return None
    app = builds[0] / 'OCR_Reader_Web'
    return app if app.is_dir() else builds[0]


def main() -> int:
    out = newest_out()
    if out is None:
        print('没有 dist/')
        return 1
    internal = out / '_internal'
    print(f'审计产物: {out.parent.name}')
    print()

    files = [p for p in internal.rglob('*') if p.is_file()]
    total = sum(p.stat().st_size for p in files)
    print(f'文件数 {len(files)}，合计 {total / 1048576:.0f} MB')
    print()

    findings = []

    # ---- 1. 同名文件重复 ----
    by_name: dict[str, list[Path]] = defaultdict(list)
    for p in files:
        by_name[p.name.lower()].append(p)
    dup_name = []
    for name, paths in by_name.items():
        if len(paths) < 2:
            continue
        # 只关心 >1MB 的
        sized = [(q.stat().st_size, q) for q in paths]
        if sum(s for s, _ in sized) < 1048576:
            continue
        dup_name.append((sum(s for s, _ in sized), name, sized))
    dup_name.sort(reverse=True)
    if dup_name:
        findings.append(('同名文件出现多份', dup_name))

    # ---- 2. 相同内容重复（按大小分组后算哈希，只查 >2MB） ----
    by_size: dict[int, list[Path]] = defaultdict(list)
    for p in files:
        s = p.stat().st_size
        if s >= 2 * 1048576:
            by_size[s].append(p)
    dup_content = []
    for size, paths in by_size.items():
        if len(paths) < 2:
            continue
        digests: dict[str, list[Path]] = defaultdict(list)
        for p in paths:
            try:
                with p.open('rb') as f:
                    digests[hashlib.file_digest(f, 'sha256').hexdigest()].append(p)
            except OSError:
                continue
        for _d, same in digests.items():
            if len(same) >= 2:
                dup_content.append((size * (len(same) - 1), size, same))
    dup_content.sort(reverse=True)
    if dup_content:
        findings.append(('内容完全相同的重复文件', dup_content))

    # ---- 3. OpenBLAS 双份 ----
    blas = [p for p in files if 'openblas' in p.name.lower()]
    if len(blas) >= 2:
        findings.append(('OpenBLAS 多份', [(p.stat().st_size, p.name, [(0, p)]) for p in blas]))

    # ---- 4. rapidocr 包内模型 ----
    rr = [p for p in files
          if 'rapidocr' in str(p).lower()
          and p.suffix.lower() in ('.onnx', '.txt', '.yaml', '.json')]
    if rr:
        findings.append(('rapidocr 包内残留模型/配置',
                         [(sum(q.stat().st_size for q in rr), 'rapidocr 资源', [])] + \
                         [(p.stat().st_size, p.name, [(0, p)]) for p in rr]))

    # ---- 5. 调试/本地化资源 ----
    junk_pat = ('.debug.pak', '.map', '.dist-info', '.egg-info')
    junk = [p for p in files if any(j in str(p).lower() for j in junk_pat)]
    if junk:
        findings.append(('.dist-info / .map 等元数据',
                         [(sum(q.stat().st_size for q in junk), '元数据', [])] + \
                         [(p.stat().st_size, str(p.relative_to(internal)), [(0, p)])
                          for p in junk[:15]]))

    # ---- 6. .pyc 与 .py 并存 ----
    pys = {p.relative_to(internal).with_suffix('') for p in files if p.suffix == '.py'}
    pycs = {p.relative_to(internal).with_suffix('') for p in files if p.suffix == '.pyc'}
    both = pys & pycs
    if both:
        findings.append(('.py 与 .pyc 同时存在（源码可与字节码二选一）',
                         [(sum((internal / str(x.with_suffix('.py'))).stat().st_size
                               for x in both if (internal / str(x.with_suffix('.py'))).is_file()),
                           f'{len(both)} 组', [])]))

    # ---- 输出 ----
    print('=' * 90)
    print('冗余审计结果')
    print('=' * 90)
    if not findings:
        print('未发现明显冗余。')
    for title, rows in findings:
        print()
        print(f'■ {title}')
        for item in rows[:12]:
            wasted, label, detail = item[0], item[1], item[2]
            print(f'   {wasted / 1048576:8.1f} MB  {label}')
            for s, p in detail[:6]:
                try:
                    rel = p.relative_to(internal)
                except ValueError:
                    rel = p
                print(f'              - {rel}')

    print()
    print('=' * 90)
    print('其它可考虑项（不是冗余，看需求）')
    print('=' * 90)
    for sub, note in [
        ('transformers', '仅 OPUS-MT 在线翻译后端需要；纯本地 GGUF 可去'),
        ('hf_xet', 'HuggingFace 下载加速；发布版通常不联网下模型'),
        ('llama_cpp', '本地 GGUF 翻译需要；只用在线翻译可去'),
        ('scipy', 'funasr 依赖（signal）；放弃 funasr 档可去'),
        ('jieba', '分词（文本修正）；若只做热词可评估'),
        ('opengl32sw.dll', '软件 OpenGL 回退；无显卡/远程桌面必需，勿删'),
    ]:
        hits = [p for p in files if sub.lower() in p.name.lower()
                or sub.lower() in str(p).lower()]
        if hits:
            size = sum(p.stat().st_size for p in hits)
            print(f'  {sub:<16} {size / 1048576:8.1f} MB  {note}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
