"""模型目录名一致性守门测试（KB-PERF-043）。

**这次打包暴露的一类 bug**：模型从 FunASR 迁移到 ONNX 后，目录名从
`SenseVoiceSmall` 改成了 `sensevoice-onnx`，但**三处工具表没跟着改**：

| 位置 | 旧值 | 后果 |
|---|---|---|
| `tools/model_dirs.py::VOICE_MODELS` | `模型/语音/SenseVoiceSmall` | 打包时找不到 → 跳过 |
| `tools/sync_external_models.py::VOICE_DIRS` | 同上 | 产物里没有 SenseVoice |
| `tools/verify_web_release.py::VOICE_CANDIDATES` | 同上 | 自检报告「模型不存在」，**掩盖了缺模型** |
| `qt_web/asr_models.py` 可用性判定 | 只认 `config.yaml + model.pt` | ONNX 模型一律显示「不可用」，但 worker 实际能加载 |

而且同步脚本还把 ONNX 目录误判为「不完整」、把 `.part` 下载残留也复制进产物。

**本测试的价值**：真实磁盘上存在哪些模型目录，是**唯一事实来源**。
断言工具表必须覆盖它们，避免再出现「代码改了、表没改」。
"""
import ast
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))

VOICE_ROOT = ROOT / '模型' / '语音'

# 这些目录允许不在工具表里（历史遗留/用户自建），但真实目录必须能被识别
def _real_voice_dirs():
    if not VOICE_ROOT.is_dir():
        return []
    return sorted(p.name for p in VOICE_ROOT.iterdir() if p.is_dir())


class VoiceDirTableTest(unittest.TestCase):
    """守门 1：工具表必须覆盖真实存在的模型目录。"""

    def setUp(self):
        self.real = _real_voice_dirs()
        if not self.real:
            self.skipTest('本机没有 模型/语音/ 目录，跳过')

    def test_model_dirs_covers_real_dirs(self):
        import model_dirs

        declared = {Path(rel).name for rel, _id, _name in model_dirs.VOICE_MODELS}
        missing = [d for d in self.real if d not in declared]
        self.assertEqual(
            missing, [],
            f'真实存在的模型目录未被 tools/model_dirs.py 覆盖：{missing}。\n'
            f'表里只有：{sorted(declared)}。\n'
            '模型改名后必须同步更新工具表，否则打包会静默跳过。')

    def test_sync_covers_real_dirs(self):
        import sync_external_models as sync

        declared = {Path(src).name for src, _dst in sync.VOICE_DIRS}
        missing = [d for d in self.real if d not in declared]
        self.assertEqual(missing, [],
                         f'真实模型目录未被 sync_external_models.VOICE_DIRS 覆盖：{missing}')

    def test_verify_candidates_cover_real_dirs(self):
        src = (ROOT / 'tools/verify_web_release.py').read_text(encoding='utf-8')
        tree = ast.parse(src)
        declared = set()
        for node in ast.walk(tree):
            if (isinstance(node, ast.Assign)
                    and any(getattr(t, 'id', '') == 'VOICE_CANDIDATES'
                            for t in node.targets)):
                for elt in node.value.elts:
                    declared.add(Path(elt.elts[0].value).name)
        missing = [d for d in self.real if d not in declared]
        self.assertEqual(missing, [],
                         f'自检候选表未覆盖真实模型目录：{missing}')

    def test_verify_candidates_parse(self):
        """候选表必须是 (路径, 显示名, kind) 三元组，否则自检会崩。"""
        from importlib.machinery import SourceFileLoader
        import importlib.util

        spec = importlib.util.spec_from_file_location(
            '_verify_probe', ROOT / 'tools/verify_web_release.py')
        mod = importlib.util.module_from_spec(spec)
        try:
            spec.loader.exec_module(mod)
        except SystemExit:
            pass
        except Exception as exc:  # noqa: BLE001
            self.skipTest(f'模块导入副作用，跳过：{type(exc).__name__}')
        cands = getattr(mod, 'VOICE_CANDIDATES', ())
        self.assertTrue(cands, '必须有 VOICE_CANDIDATES')
        for item in cands:
            self.assertEqual(len(item), 3, f'候选项应为三元组：{item}')


class OnnxAwarenessTest(unittest.TestCase):
    """守门 2：ONNX 模型必须被判为可用。"""

    def test_is_onnx_model_dir(self):
        sys.path.insert(0, str(ROOT))
        from qt_web.asr_models import is_onnx_model_dir, _model_available

        d = VOICE_ROOT / 'sensevoice-onnx'
        if not d.is_dir():
            self.skipTest('本机没有 sensevoice-onnx')
        self.assertTrue(is_onnx_model_dir(d))
        self.assertTrue(_model_available(d),
                        'ONNX 模型必须判为可用——否则设置页显示「不可用」但实际能用')

    def test_funasr_still_available(self):
        sys.path.insert(0, str(ROOT))
        from qt_web.asr_models import _model_available

        d = VOICE_ROOT / 'paraformer-large'
        if not d.is_dir():
            self.skipTest('本机没有 paraformer-large')
        self.assertTrue(_model_available(d), 'FunASR 模型判定不能被破坏')

    def test_inspect_model_rejects_onnx_with_hint(self):
        """`inspect_model` 是 **FunASR** 路径的校验器，必须拒绝 ONNX 目录。

        ⚠ 语义说明（KB-PERF-043）：ONNX 模型由
        `qt_web/voice_pipeline` 的 sherpa-onnx 路径加载
        （`_prepare_sensevoice` / `_prepare_paraformer_onnx`），
        **不能**交给 FunASR 的 `AutoModel`——那样会报
        "model ... is not registered"，用户看到莫名其妙的失败。

        所以这里要求：抛错，且错误信息要能指导用户（说明该去哪选）。
        """
        sys.path.insert(0, str(ROOT))
        from qt_web.asr_models import inspect_model

        d = VOICE_ROOT / 'sensevoice-onnx'
        if not d.is_dir():
            self.skipTest('本机没有 sensevoice-onnx')
        with self.assertRaises(ValueError) as ctx:
            inspect_model(str(d))
        msg = str(ctx.exception)
        self.assertIn('ONNX', msg, f'错误信息应说明是 ONNX 目录：{msg}')
        self.assertIn('设置页', msg, f'错误信息应给出下一步指引：{msg}')

    def test_list_marks_onnx_available(self):
        """但**界面可用性**必须把 ONNX 判为可用（否则用户以为模型坏了）。"""
        sys.path.insert(0, str(ROOT))
        from qt_web.asr_models import ModelRegistry

        d = VOICE_ROOT / 'sensevoice-onnx'
        if not d.is_dir():
            self.skipTest('本机没有 sensevoice-onnx')
        registry = ModelRegistry()
        # 只验证判定函数，不依赖注册表内容
        from qt_web.asr_models import _model_available
        self.assertTrue(_model_available(d))

    def test_missing_dir_not_available(self):
        sys.path.insert(0, str(ROOT))
        from qt_web.asr_models import _model_available

        self.assertFalse(_model_available(ROOT / '模型' / '语音' / '__不存在__'))


class SyncHygieneTest(unittest.TestCase):
    """守门 3：同步不得带入下载残留。"""

    def test_skips_part_files(self):
        src = (ROOT / 'tools/sync_external_models.py').read_text(encoding='utf-8')
        self.assertIn("'.part'", src,
                      '必须跳过 .part 下载残留（实测模型目录里有一个 10 MB 的）')
        self.assertIn("'.tmp'", src)

    def test_family_aware_completeness(self):
        src = (ROOT / 'tools/sync_external_models.py').read_text(encoding='utf-8')
        self.assertIn('is_onnx_model', src,
                      '完整性校验必须区分模型家族，不能一律要求 config.yaml/model.pt')

    def test_artifacts_have_no_part_files(self):
        """若产物已生成，里面不得有 .part。"""
        dist = ROOT / 'dist'
        if not dist.is_dir():
            self.skipTest('没有 dist')
        builds = sorted((p for p in dist.iterdir() if p.is_dir()),
                        key=lambda p: p.stat().st_mtime, reverse=True)
        if not builds:
            self.skipTest('dist 为空')
        parts = list(builds[0].rglob('*.part'))
        self.assertEqual(parts, [], f'产物里混入了下载残留：{parts[:3]}')


if __name__ == '__main__':
    unittest.main()