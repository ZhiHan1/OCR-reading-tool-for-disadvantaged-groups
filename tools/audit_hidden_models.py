"""盘点「不在 模型/ 目录里」的大文件：模型、Chromium 资源、包内置模型（KB-PERF-019）。

**用户质疑**：除了 `模型/` 里的文件，为什么还有 300 多 MB？是不是还有别的模型
没放在模型文件夹里？（OCR 识别模型不算）

本脚本列出三类可能的大文件：
1. site-packages 里内置的模型（rapidocr / funasr / onnxruntime 等）
2. PySide6 的 Chromium 资源（.pak / V8 快照 .bin）
3. 其它 >5 MB 的可疑文件
"""
from __future__ import annotations

import io
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

MODEL_EXT = {'.onnx', '.pt', '.pth', '.bin', '.gguf', '.safetensors',
             '.tflite', '.mnn', '.pdmodel', '.pdiparams', '.npz', '.h5'}
CHROME_EXT = {'.pak', '.dat', '.bin', '.dll'}

MIN_MB = 3.0


def site_packages() -> Path | None:
    out = subprocess.run([sys.executable, '-c', 'import site; print(site.getsitepackages()[0])'],
                         capture_output=True, text=True)
    p = out.stdout.strip().splitlines()
    return Path(p[0]) if p else None


def scan(base: Path, label: str) -> list[tuple[float, Path]]:
    rows = []
    if not base or not base.is_dir():
        return rows
    for f in base.rglob('*'):
        try:
            if not f.is_file():
                continue
            mb = f.stat().st_size / 1048576
            if mb >= MIN_MB:
                rows.append((mb, f))
        except OSError:
            continue
    rows.sort(reverse=True)
    return rows


def main() -> int:
    sp = site_packages()
    print(f'site-packages: {sp}')
    print()

    models = []
    chrome = []
    others = []
    for mb, f in scan(sp, 'site-packages'):
        ext = f.suffix.lower()
        name = f.name.lower()
        # 排除 Qt 的普通 DLL（属于库，不是数据）
        if ext in MODEL_EXT:
            models.append((mb, f))
        elif ext == '.pak' or ('snapshot' in name and ext == '.bin'):
            chrome.append((mb, f))
        elif mb >= 10:
            others.append((mb, f))

    def show(title: str, rows: list, note: str = '') -> float:
        total = sum(mb for mb, _ in rows)
        print('=' * 84)
        print(f'{title}  合计 {total:.1f} MB，{len(rows)} 个')
        if note:
            print(f'（{note}）')
        print('=' * 84)
        for mb, f in rows[:20]:
            try:
                rel = f.relative_to(sp)
            except ValueError:
                rel = f
            print(f'  {mb:8.1f} MB  {rel}')
        if len(rows) > 20:
            print(f'  ... 另有 {len(rows) - 20} 个')
        print()
        return total

    m = show('一、包内置的模型权重文件', models,
             '这些不在 模型/ 里，是 pip 包自带的')
    c = show('二、Chromium / Qt 资源（.pak、V8 快照）', chrome,
             '界面必需，不是模型')
    o = show('三、其它 >10 MB 的可疑文件', others)

    print('=' * 84)
    print('小结')
    print('=' * 84)
    print(f'  包内置模型      {m:8.1f} MB')
    print(f'  Chromium 资源   {c:8.1f} MB')
    print(f'  其它大文件      {o:8.1f} MB')

    print()
    print('重点：下面这些「模型」是否在 模型/ 目录之外？')
    for mb, f in models[:15]:
        in_models = '模型' in str(f) or 'models' in str(f).lower()
        mark = '（在 models 类路径下）' if in_models else '← 不在 模型/ 里！'
        print(f'  {mb:8.1f} MB  {f.name}  {mark}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
