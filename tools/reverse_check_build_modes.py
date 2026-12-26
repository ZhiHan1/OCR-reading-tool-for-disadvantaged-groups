"""反向验证两种打包方式（KB-PERF-020）。

回退任一改动后，`tests.test_build_modes` 必须失败。
"""
import pathlib
import shutil
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
BW = pathlib.Path('build_web.py')
VR = pathlib.Path('tools/verify_web_release.py')

CASES = [
    (BW, '① 去掉 --no-cuda 开关',
     "    parser.add_argument('--no-cuda', action='store_true',",
     "    parser.add_argument('--no-cuda-REMOVED', action='store_true',"),

    (BW, '② CPU 版不再带 -cpu 后缀',
     "    tag = args.tag or ('cpu' if args.no_cuda else '')",
     "    tag = args.tag or ''"),

    (BW, '③ CPU 版不删 CUDA EP',
     "        for dll in (out / '_internal').rglob('onnxruntime_providers_cuda.dll'):\n"
     "            removed += dll.stat().st_size\n"
     "            dll.unlink()",
     "        pass"),

    (BW, '④ CPU 版不固定 ocr.device=cpu',
     "    if new != text:\n"
     "        path.write_bytes(new.encode('utf-8'))   # 始终写成无 BOM\n"
     "        say('已将随包 config.yaml 的 ocr.device 固定为 cpu')",
     "    pass"),

    (VR, '⑤ 自检不识别 CPU 版（按完整版要求 CUDA）',
     "    if cpu_only:\n"
     "        checks['gpu_runtime_assets'] = not gpu_manifest.exists() and not runtime.exists()",
     "    if False:\n"
     "        checks['gpu_runtime_assets'] = not gpu_manifest.exists() and not runtime.exists()"),

    (VR, '⑥ CPU 版 gpu_inference 用不存在的顶层键（恒为 False）',
     "                            emt = data.get('external_model_tests') or {}\n"
     "                            checks['gpu_inference'] = (\n"
     "                                emt.get('ocr') == 'loaded_and_inferred'\n"
     "                                and bool(data.get('cpu_inference', True))\n"
     "                            )",
     "                            checks['gpu_inference'] = data.get('ocr') is not None"),
]

TEST = 'tests.test_build_modes'


def run():
    # 反向验证必须清 __pycache__（KB-GOT-013）：同秒 mtime 会让 Python
    # 复用语料里的坏字节码，出现「已还原却仍报错」的假结论。
    for d in ROOT.rglob('__pycache__'):
        if any(part in ('dist', 'build', '.venv') for part in d.parts):
            continue
        shutil.rmtree(d, ignore_errors=True)
    out = subprocess.run([sys.executable, '-m', 'unittest', TEST, '-q'],
                         capture_output=True, text=True, encoding='utf-8', errors='replace')
    return out.returncode


def main():
    backups = {p: p.read_bytes() for p in {c[0] for c in CASES}}
    ok = True
    try:
        for path, label, old, new in CASES:
            text = backups[path].decode('utf-8')
            if old not in text:
                print(f'{label}: [跳过] 锚点未找到')
                ok = False
                continue
            path.write_bytes(text.replace(old, new, 1).encode('utf-8'))
            code = run()
            verdict = 'PASS（测试如预期失败）' if code != 0 else 'FAIL（回退后仍通过 = 守门无效）'
            if code == 0:
                ok = False
            print(f'{label}: {verdict}')
            path.write_bytes(backups[path])
    finally:
        for path, data in backups.items():
            path.write_bytes(data)
        print('源文件已还原。')
    code = run()
    print('还原后复测:', 'OK' if code == 0 else 'FAILED')
    return 0 if ok and code == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
