"""热词链路不得拖入 funasr/torch 的守门测试（KB-PERF-022）。

**背景（实测，本机 2026-11-17）**

    from funasr.utils.postprocess_hotwords import ...      9.41 s  torch✓ funasr✓ 4470 模块
    按路径 spec_from_file_location 加载同一文件            0.03 s  torch✗ funasr✗   102 模块

**为什么严重**：`apply_hotwords()` 在 `qt_web/voice_pipeline.py::_transcribe()`
里被**三档引擎共用**。所以哪怕用户选的是 SenseVoice / Paraformer-ONNX
（设计目标就是「不碰 torch」），**第一次真正识别时仍会把 funasr+torch 拉回来**：

    apply_hotwords 首次调用   9.38 s   RSS 515 MB
    修复后                    0.19 s   RSS  74 MB

KB-PERF-016 把 start 从 11.75 s 压到 1.86 s，但**那只覆盖「开麦」，没覆盖「第一次识别」**。
本条正是补上那个缺口。

**根因不在该文件本身**（它只 import os/re/dataclasses/typing，pypinyin/rapidfuzz
还是函数内懒导入），而是 `funasr/__init__.py` 里的 `import_submodules(__name__)`
会递归导入整个包 → torch。
"""
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

PROBE = r'''
import json, sys, time
sys.path.insert(0, {root!r})
from core.hotwords import apply_hotwords
t0 = time.perf_counter()
out = apply_hotwords("这是一个测试句子，帮我看看效果")
print(json.dumps({{
    "seconds": time.perf_counter() - t0,
    "torch": "torch" in sys.modules,
    "funasr": "funasr" in sys.modules,
    "modules": len(sys.modules),
    "text": out,
}}, ensure_ascii=False))
'''


class NoTorchInHotwordPathTest(unittest.TestCase):
    """守门：热词链路不得加载 torch / funasr。"""

    @classmethod
    def setUpClass(cls):
        code = PROBE.format(root=str(ROOT))
        p = subprocess.run([sys.executable, '-c', code], capture_output=True,
                           text=True, encoding='utf-8', errors='replace',
                           cwd=str(ROOT), timeout=300)
        import json
        cls.result = None
        for line in reversed((p.stdout or '').splitlines()):
            if line.strip().startswith('{'):
                try:
                    cls.result = json.loads(line)
                    break
                except json.JSONDecodeError:
                    continue
        cls.stderr = (p.stderr or '')[-400:]

    def test_probe_produced_result(self):
        self.assertIsNotNone(self.result, f'探针无输出: {self.stderr}')

    def test_torch_not_loaded(self):
        self.assertIsNotNone(self.result)
        self.assertFalse(
            self.result['torch'],
            'apply_hotwords 把 torch 拉进来了：首次识别会多花约 9 秒、'
            '多占数百 MB（KB-PERF-022）。必须按路径加载 funasr 模块，'
            '不能 `from funasr.utils... import`')

    def test_funasr_not_loaded(self):
        self.assertIsNotNone(self.result)
        self.assertFalse(
            self.result['funasr'],
            'apply_hotwords 把 funasr 整包拉进来了（其 __init__ 会递归导入 → torch）')

    def test_first_call_is_fast(self):
        """首次调用必须快（修复前 9.38 s）。"""
        self.assertIsNotNone(self.result)
        self.assertLess(
            self.result['seconds'], 3.0,
            f"apply_hotwords 首次调用耗时 {self.result['seconds']:.2f} s，"
            f'过慢——大概率又走了 funasr 包的 __init__')

    def test_module_count_reasonable(self):
        """模块数应该是几十~两百，不应该是几千（4470 = torch 全家桶）。"""
        self.assertIsNotNone(self.result)
        self.assertLess(
            self.result['modules'], 1500,
            f"加载了 {self.result['modules']} 个模块，疑似又拖入重依赖")


class SourceDoesNotImportFunasrPackageTest(unittest.TestCase):
    """守门：源码里不得出现 `from funasr...` 的包内导入。

    ⚠️ 必须用 AST 检查真实的 Import/ImportFrom 节点，不能按行文本匹配——
    `_load_matcher_module` 的文档字符串里就写了反例
    `from funasr.utils.postprocess_hotwords import ...` 作说明，
    按行匹配会命中注释而误报（本次实测被抓到，同类问题第 8 次）。
    """

    @staticmethod
    def _imported_modules(path: Path) -> list[str]:
        import ast
        tree = ast.parse(path.read_text(encoding='utf-8'))
        names = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names.extend(a.name for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                names.append(node.module)
        return names

    def test_no_funasr_import_in_hotwords(self):
        mods = self._imported_modules(ROOT / 'core/hotwords.py')
        bad = [m for m in mods if m == 'funasr' or m.startswith('funasr.')]
        self.assertEqual(
            bad, [],
            f'core/hotwords.py 不得包内导入 funasr：{bad}'
            '（改为按路径加载，见 _load_matcher_module）')

    def test_uses_by_path_loader(self):
        src = (ROOT / 'core/hotwords.py').read_text(encoding='utf-8')
        self.assertIn('spec_from_file_location', src,
                      '必须用 spec_from_file_location 按路径加载')

    def test_loader_is_lazy_and_cached(self):
        """必须懒加载 + 只尝试一次，避免每次识别都 stat 目录。"""
        src = (ROOT / 'core/hotwords.py').read_text(encoding='utf-8')
        self.assertIn('_MATCHER_TRIED', src, '必须有「只尝试一次」的缓存标志')
        self.assertIn('_MATCHER_MODULE', src, '必须缓存已加载的模块')


class HotwordStillWorksTest(unittest.TestCase):
    """守门：绕过加载后，热词功能必须照常工作。"""

    def test_matcher_builds(self):
        from core import hotwords
        module = hotwords._matcher_module()
        self.assertIsNotNone(module, '按路径加载应成功')
        self.assertTrue(hasattr(module, 'build_postprocess_hotword_matcher'))
        self.assertTrue(hasattr(module, '_to_pinyin_key'))

    def test_explicit_mapping_still_applies(self):
        from core import hotwords
        from core.config_manager import get_config
        cfg = get_config()
        old = list(cfg.get('asr', 'hotwords', default=[]) or [])
        cfg.set('asr', 'hotwords', value=['GPE=TP1', '阴极铜'])
        hotwords.reload_hotwords()
        try:
            out = hotwords.apply_hotwords('用GPE子铜做样品')
            self.assertIn('TP1', out, f'显式映射失效: {out}')
        finally:
            cfg.set('asr', 'hotwords', value=old)
            hotwords.reload_hotwords()

    def test_pinyin_key_available(self):
        """`_similar_head` 依赖 `_to_pinyin_key`，绕过加载后仍要可用。"""
        from core import hotwords
        self.assertTrue(hotwords._similar_head('因', '阴'))
        self.assertFalse(hotwords._similar_head('朴', '智'))


if __name__ == '__main__':
    unittest.main()
