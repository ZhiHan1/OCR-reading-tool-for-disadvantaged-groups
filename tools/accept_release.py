"""CPU 精简版发布包验收（KB-PERF-020 的验收脚本）。

对打包产物做「用户视角」的验收，不依赖源码运行结果：
1. 体积与构成（程序本体 / 模型 / CUDA 构件是否绝迹）
2. 关键文件在位（EXE、README、图标、defaults.yaml）
3. 随包配置的 `ocr.device` 必须是 cpu（否则每次 OCR 先试 CUDA 失败再回退）
4. 不应存在任何 CUDA 构件（gpu_runtime / providers_cuda / 清单）
5. 模型目录完整性
"""
from __future__ import annotations

import io
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')


def dir_size(p: Path) -> int:
    if not p.exists():
        return 0
    if p.is_file():
        return p.stat().st_size
    return sum(f.stat().st_size for f in p.rglob('*') if f.is_file())


def main() -> int:
    if len(sys.argv) > 1:
        out = Path(sys.argv[1]).resolve()
    else:
        builds = sorted((p for p in (ROOT / 'dist').iterdir()
                         if p.is_dir() and p.name.endswith('-cpu')),
                        key=lambda p: p.stat().st_mtime, reverse=True)
        if not builds:
            print('找不到 cpu 产物')
            return 1
        out = builds[0] / 'OCR_Reader_Web'
        if not out.is_dir():
            out = builds[0]

    print('=' * 78)
    print(f'验收产物: {out.parent.name}')
    print('=' * 78)
    ok = True

    # ---- 1. 体积构成 ----
    program = sum(f.stat().st_size for f in out.rglob('*') if f.is_file())
    models_dir = out / '模型'
    models = dir_size(models_dir)
    internal = dir_size(out / '_internal')
    print(f'  程序本体(含模型目录): {program / 1024 ** 3:.2f} GiB')
    print(f'    其中 _internal:     {internal / 1024 ** 3:.2f} GiB')
    print(f'    其中 模型/:         {models / 1024 ** 3:.2f} GiB')
    print(f'    其余(EXE/说明):     {(program - internal - models) / 1048576:.0f} MB')

    # ---- 2. 关键文件 ----
    print('\n  [关键文件]')
    for name in ('OCR_Reader_Web.exe', 'OCR_VoiceWorker.exe',
                 'README.md', 'Logo.ico'):
        exists = (out / name).is_file()
        print(f'    {"✓" if exists else "✗"} {name}')
        if not exists:
            ok = False
    defaults = out / '_internal' / 'defaults.yaml'
    if defaults.is_file():
        text = defaults.read_text(encoding='utf-8')
        import re
        m = re.search(r'^\s*device:\s*(\S+)', text, re.M)
        dev = m.group(1) if m else '?'
        print(f'    ✓ _internal/defaults.yaml (device: {dev})')
        if dev != 'cpu':
            print(f'      ✗ 精简版必须默认 cpu，实际 {dev}')
            ok = False
    else:
        print('    ✗ 缺 _internal/defaults.yaml')
        ok = False

    # ---- 3. 随包 config.yaml（若存在）必须是 cpu ----
    cfg = out / 'config.yaml'
    if cfg.is_file():
        import re
        m = re.search(r'^\s*device:\s*(\S+)', cfg.read_text(encoding='utf-8'), re.M)
        dev = m.group(1) if m else '?'
        print(f'    ✓ 随包 config.yaml (device: {dev})')
        if dev != 'cpu':
            print('      ✗ 精简版的随包配置必须是 cpu')
            ok = False
    else:
        print('    · 无随包 config.yaml（首次运行由 defaults.yaml 生成，正常）')

    # ---- 4. CUDA 构件必须绝迹 ----
    print('\n  [CUDA 构件检查·必须全部不存在]')
    checks = [
        ('_internal/gpu_runtime 目录', (out / '_internal' / 'gpu_runtime').exists()),
        ('gpu-runtime-manifest.json', (out / 'gpu-runtime-manifest.json').exists()),
        ('onnxruntime_providers_cuda.dll',
         bool(list((out / '_internal').rglob('onnxruntime_providers_cuda.dll')))),
        ('onnxruntime_providers_tensorrt.dll',
         bool(list((out / '_internal').rglob('onnxruntime_providers_tensorrt.dll')))),
    ]
    for label, present in checks:
        mark = '✗ 仍存在' if present else '✓ 不存在'
        print(f'    {mark}  {label}')
        if present:
            ok = False

    # ---- 5. 模型完整性 ----
    print('\n  [模型]')
    weights = []
    for pat in ('*.onnx', '*.pt', '*.gguf'):
        weights.extend(f for f in out.rglob(pat) if f.is_file()
                       and '_internal' not in f.parts)
    total = sum(f.stat().st_size for f in weights)
    print(f'    外置权重 {len(weights)} 个，合计 {total / 1024 ** 3:.2f} GiB')
    for f in sorted(weights, key=lambda p: -p.stat().st_size)[:6]:
        rel = f.relative_to(out)
        print(f'      {f.stat().st_size / 1048576:8.0f} MB  {rel}')

    # ---- 6. 自检报告（若已生成）----
    report = out / 'release-test.json'
    if report.is_file():
        print('\n  [发布自检]')
        data = json.loads(report.read_text(encoding='utf-8'))
        ch = data.get('checks') or {}
        bad = {k: v for k, v in ch.items() if v is not True}
        print(f'    cpu_only={data.get("cpu_only")} ok={data.get("ok")} '
              f'检查项 {len(ch)} 个，未通过 {len(bad)} 个')
        for k, v in bad.items():
            print(f'      ✗ {k} = {v}')
        if data.get('ok') is not True:
            ok = False
    else:
        print('\n  [发布自检] 未生成 release-test.json')

    print()
    print('=' * 78)
    print('  验收结论：' + ('通过，可直接分发' if ok else '存在问题，见上方 ✗'))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())