"""验证绕过 funasr 包 __init__ 的方案（KB-PERF-022）。

**思路**：`funasr/utils/postprocess_hotwords.py` 本身只 import os/re/dataclasses/typing，
pypinyin/rapidfuzz 还是函数内懒导入。慢的不是这个文件，而是 `funasr/__init__.py`
里的 `import_submodules(__name__)` 递归导入整包 → torch。

所以用 `importlib.util.spec_from_file_location` **按路径直接加载该文件**，
绕过包的 `__init__`，应该又快又不拉 torch，且行为完全一致。

本脚本对比三种方式：
1. 包内导入（现状）
2. 按路径加载（候选方案）
3. 两者匹配结果的等价性
"""
from __future__ import annotations

import io
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

CHILD = r'''
import json, sys, time, os
root, mode = sys.argv[1], sys.argv[2]
sys.path.insert(0, root)

OUT = {"mode": mode}

def load_by_path():
    import importlib.util
    spec = importlib.util.find_spec
    # 先定位文件（不导入包）
    import funasr  # noqa: F401  ← 这里仍会导入包，改用别的方式
    raise RuntimeError("unreachable")

if mode == "package":
    t0 = time.perf_counter()
    from funasr.utils.postprocess_hotwords import (
        build_postprocess_hotword_matcher, _to_pinyin_key)
    OUT["seconds"] = time.perf_counter() - t0
elif mode == "bypath":
    t0 = time.perf_counter()
    import importlib.util
    import site
    from pathlib import Path
    # 在所有 site-packages 里找该文件，**不 import funasr**
    target = None
    for sp in site.getsitepackages():
        cand = Path(sp) / "funasr" / "utils" / "postprocess_hotwords.py"
        if cand.is_file():
            target = cand
            break
    if target is None:
        OUT["error"] = "找不到 postprocess_hotwords.py"
        print(json.dumps(OUT, ensure_ascii=False)); sys.exit(0)
    OUT["path"] = str(target)
    spec = importlib.util.spec_from_file_location("_ocr_hotword_matcher", target)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["_ocr_hotword_matcher"] = mod
    spec.loader.exec_module(mod)
    build_postprocess_hotword_matcher = mod.build_postprocess_hotword_matcher
    _to_pinyin_key = mod._to_pinyin_key
    OUT["seconds"] = time.perf_counter() - t0

OUT["torch_loaded"] = "torch" in sys.modules
OUT["funasr_loaded"] = "funasr" in sys.modules
OUT["module_count"] = len(sys.modules)

# 行为等价性：拿同一批文本跑匹配器
words = ["智谱清言", "阴极铜", "漆包线", "GPE->TP1"]
try:
    m = build_postprocess_hotword_matcher(
        postprocess_hotwords=words,
        postprocess_hotword_threshold=0.80,
        enable_fuzzy=True)
    cases = ["用纸朴青言帮我看看", "这批因极铜价格涨了", "细胞线的绕包工艺", "用GPE做样品"]
    res = []
    for t in cases:
        fixed, matches = m.apply_text(t)
        res.append([t, fixed, [x.as_dict() for x in matches]])
    OUT["results"] = res
    OUT["pinyin_key_阴极"] = str(_to_pinyin_key("阴"))
except Exception as e:
    OUT["error2"] = f"{type(e).__name__}: {e}"

try:
    import psutil
    OUT["rss_mb"] = psutil.Process().memory_info().rss / 1048576
except Exception:
    OUT["rss_mb"] = None
print(json.dumps(OUT, ensure_ascii=False))
'''


def run(mode: str) -> dict:
    script = ROOT / '.cache' / '_bypass_probe.py'
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_text(CHILD, encoding='utf-8')
    p = subprocess.run([sys.executable, str(script), str(ROOT), mode],
                       capture_output=True, text=True, encoding='utf-8',
                       errors='replace', cwd=str(ROOT), timeout=600)
    for line in reversed((p.stdout or '').splitlines()):
        if line.strip().startswith('{'):
            try:
                return json.loads(line)
            except json.JSONDecodeError:
                continue
    return {'mode': mode, 'error': (p.stderr or '无输出')[-500:]}


def main() -> int:
    pkg = run('package')
    byp = run('bypath')

    print('=' * 84)
    print('绕过 funasr 包 __init__ 的可行性')
    print('=' * 84)
    print(f'{"方式":<26} {"耗时":>10} {"torch":>8} {"funasr":>8} {"模块数":>8}')
    print('-' * 84)
    for r in (pkg, byp):
        if r.get('error'):
            print(f'{r["mode"]:<26} 失败: {r["error"][:60]}')
            continue
        label = {'package': '包内导入（现状）', 'bypath': '按路径加载（候选）'}[r['mode']]
        print(f'{label:<26} {r["seconds"]:>8.2f} s {str(r["torch_loaded"]):>8} '
              f'{str(r["funasr_loaded"]):>8} {r["module_count"]:>8}')

    print()
    print('行为等价性：')
    a, b = pkg.get('results'), byp.get('results')
    if a and b:
        same = a == b
        print(f'  四句测试文本匹配结果完全一致: {same}')
        if not same:
            for x, y in zip(a, b):
                if x != y:
                    print(f'    包内: {x}')
                    print(f'    按路: {y}')
    else:
        print('  无法对比（有失败）')

    print()
    print('=' * 84)
    if byp.get('seconds') is not None and not byp.get('error'):
        gain = pkg.get('seconds', 0) - byp['seconds']
        no_torch = not byp['torch_loaded'] and not byp['funasr_loaded']
        print(f'结论：按路径加载比包内导入快 {gain:.2f} 秒；'
              f'不拉 torch/funasr: {no_torch}')
        if no_torch and gain > 5:
            print('  ✓ 方案可行，值得实施')
        else:
            print('  ⚠ 需谨慎：收益不足或仍拉入重依赖')
    return 0


if __name__ == '__main__':
    sys.exit(main())
