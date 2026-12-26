"""验证：热词链路是否把 funasr+torch 拽进 ONNX 路径（KB-PERF-022）。

**core-review 报告的关键指控**：
`core/hotwords.py` 里有两处
    from funasr.utils.postprocess_hotwords import ...
而 `funasr/__init__.py` 会 `import_submodules(__name__)` 递归导入整包 → torch。

调用点在 `qt_web/voice_pipeline.py::_transcribe()` 的 `apply_hotwords(text)`，
这是**三档引擎共用**的收尾。若成立，则：
- 首次识别 +约 11 秒
- worker 内存 +约 1.4 GB（torch）
- 我在 KB-PERF-016 里「1.86 s」的成果被抵消（那次只测了 start，没测真实识别）

本脚本严格验证这一点。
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
root = sys.argv[1]
mode = sys.argv[2]
sys.path.insert(0, root)

from core.config_manager import get_config
cfg = get_config()
hot = list(cfg.get("asr", "hotwords", default=[]) or [])
out = {"hotword_count": len(hot), "mode": mode}

if mode == "import_funasr_path":
    t0 = time.perf_counter()
    from funasr.utils.postprocess_hotwords import build_postprocess_hotword_matcher  # noqa
    out["seconds"] = time.perf_counter() - t0
elif mode == "apply_hotwords":
    from core.hotwords import apply_hotwords
    t0 = time.perf_counter()
    text = apply_hotwords("这是一个测试句子，用纸朴青言帮我看看")
    out["seconds"] = time.perf_counter() - t0
    out["text"] = text
else:
    out["seconds"] = 0.0

out["torch_loaded"] = "torch" in sys.modules
out["funasr_loaded"] = "funasr" in sys.modules
out["module_count"] = len(sys.modules)
try:
    import psutil
    out["rss_mb"] = psutil.Process().memory_info().rss / 1048576
except Exception:
    out["rss_mb"] = None
print(json.dumps(out, ensure_ascii=False))
'''


def run(mode: str) -> dict:
    script = ROOT / '.cache' / '_hotword_probe.py'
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
    return {'mode': mode, 'error': (p.stderr or '无输出')[-400:]}


def main() -> int:
    print('=' * 80)
    print('验证 1：apply_hotwords 是否会拽进 funasr / torch')
    print('=' * 80)
    r = run('apply_hotwords')
    if r.get('error'):
        print('  失败:', r['error'])
        return 1
    print(f"  配置里的热词条数: {r['hotword_count']}")
    print(f"  apply_hotwords 耗时: {r['seconds']:.2f} s")
    print(f"  torch 被加载: {r['torch_loaded']}")
    print(f"  funasr 被加载: {r['funasr_loaded']}")
    print(f"  已加载模块数: {r['module_count']}")
    print(f"  进程 RSS: {r['rss_mb']:.0f} MB" if r.get('rss_mb') else '  RSS: 未知')
    print(f"  清理后文本: {r.get('text')!r}")

    print()
    print('=' * 80)
    print('验证 2：直接 import funasr 那条路径（对照）')
    print('=' * 80)
    r2 = run('import_funasr_path')
    if not r2.get('error'):
        print(f"  耗时: {r2['seconds']:.2f} s")
        print(f"  torch 被加载: {r2['torch_loaded']}")
        print(f"  进程 RSS: {r2['rss_mb']:.0f} MB" if r2.get('rss_mb') else '')

    print()
    print('=' * 80)
    print('结论')
    print('=' * 80)
    if r.get('torch_loaded') or r.get('funasr_loaded'):
        print('  ✗ 确认成立：热词链路会把 funasr/torch 拽进 ONNX 档')
        print(f'    → 首次识别多花 {r["seconds"]:.1f} 秒，worker 常驻多占约 '
              f'{(r.get("rss_mb") or 0) - 340:.0f} MB')
        print('    → KB-PERF-016 的「1.86 s」只覆盖了 start，未覆盖首次识别')
    else:
        print('  ✓ 未成立：热词链路没有加载 funasr/torch（可能已有 importlib 规避）')
    return 0


if __name__ == '__main__':
    sys.exit(main())
