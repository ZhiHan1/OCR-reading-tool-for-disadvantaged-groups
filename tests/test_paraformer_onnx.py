"""Paraformer ONNX 后端的守门测试（KB-PERF-015）。

**背景**：用户要求「Paraformer 也要优化内存」。

实测（`tools/compare_paraformer_variants.py`，本机 2026-11-17）：

| 指标 | FunASR + PyTorch | sherpa-onnx INT8 |
|---|---|---|
| 加载 | 11.96 s | **1.89 s** |
| 常驻 RSS | 1426 MB | **322 MB** |
| 单次推理 | 311 ms | **108 ms** |

**已知代价：丢标点**。补标点要另加 294 MB 模型（常驻涨到 626 MB），
不如直接用 SenseVoice（335 MB 自带标点），所以本档**不内置标点**。

本测试守住：
1. 三档引擎都能被正确分派；
2. Paraformer ONNX 走的是 sherpa-onnx，**不碰 torch**；
3. 缺模型时回退并明确告知（不能静默）；
4. 三档共用同一套后处理（热词/幻觉过滤）。
"""
import ast
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
PF_DIR = ROOT / '模型' / '语音' / 'paraformer-onnx'


def _code(path: str, name: str) -> str:
    source = (ROOT / path).read_text(encoding='utf-8')
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            body = [n for n in node.body
                    if not (isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)
                            and isinstance(n.value.value, str))]
            return '\n'.join(ast.unparse(n) for n in body)
    return ''


class ParaformerOnnxModelTest(unittest.TestCase):
    """守门 1：模型探测正确。"""

    def test_probe_finds_model(self):
        from core import asr_paraformer_onnx
        info = asr_paraformer_onnx.probe(str(PF_DIR))
        if not info.get('ok'):
            self.skipTest(f'本机没有 Paraformer ONNX 模型: {info.get("reason")}')
        self.assertEqual(info['precision'], 'int8')
        self.assertTrue(info['model'].endswith('model.int8.onnx'))
        self.assertIn('tokens.txt', info['tokens'])

    def test_probe_missing_dir(self):
        from core import asr_paraformer_onnx
        info = asr_paraformer_onnx.probe(str(ROOT / '不存在的目录'))
        self.assertFalse(info['ok'])
        self.assertIn('reason', info)

    def test_probe_reports_missing_tokens(self):
        from core import asr_paraformer_onnx
        info = asr_paraformer_onnx.probe(str(ROOT / '模型'))
        self.assertFalse(info['ok'])


class NoTorchTest(unittest.TestCase):
    """守门 2：Paraformer ONNX 不得依赖 torch（这是内存优化的根本）。"""

    def test_module_does_not_import_torch(self):
        source = (ROOT / 'core/asr_paraformer_onnx.py').read_text(encoding='utf-8')
        tree = ast.parse(source)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for a in node.names:
                    self.assertNotIn(a.name.split('.')[0], ('torch', 'funasr'),
                                     'ONNX 后端不能依赖 torch/funasr')
            elif isinstance(node, ast.ImportFrom) and node.module:
                self.assertNotIn(node.module.split('.')[0], ('torch', 'funasr'),
                                 'ONNX 后端不能依赖 torch/funasr')

    def test_uses_sherpa_onnx(self):
        source = (ROOT / 'core/asr_paraformer_onnx.py').read_text(encoding='utf-8')
        self.assertIn('from_paraformer', source,
                      '必须用 sherpa-onnx 的 Paraformer 工厂方法')

    def test_real_load_works(self):
        """真机：能加载并识别。"""
        from core import asr_paraformer_onnx
        if not asr_paraformer_onnx.probe(str(PF_DIR)).get('ok'):
            self.skipTest('本机没有 Paraformer ONNX 模型')
        if not asr_paraformer_onnx.is_available():
            self.skipTest('未安装 sherpa-onnx')
        from tools.verify_sensevoice import read_wav
        rec = asr_paraformer_onnx.ParaformerOnnxRecognizer(
            asr_paraformer_onnx.probe(str(PF_DIR)))
        self.assertIsNotNone(rec.load(), rec.load_error())
        text = rec.transcribe(read_wav(ROOT / 'tests' / 'data' / 'asr_zh_a.wav'))
        self.assertIn('你好', text, f'识别结果异常: {text}')
        rec.unload()


class EngineDispatchTest(unittest.TestCase):
    """守门 3：三档分派正确，且共用后处理。"""

    def test_three_engines_listed(self):
        from qt_web.voice_pipeline import VoicePipeline
        self.assertIn('funasr', VoicePipeline.ENGINES)
        self.assertIn('sensevoice', VoicePipeline.ENGINES)
        self.assertIn('paraformer_onnx', VoicePipeline.ENGINES)

    def test_transcribe_dispatches_paraformer_onnx(self):
        code = _code('qt_web/voice_pipeline.py', '_transcribe')
        self.assertIn('paraformer_onnx', code)
        self.assertIn('self.pf', code)
        self.assertIn('sensevoice', code)
        self.assertIn('generate', code, 'funasr 档仍走 generate')

    def test_shared_postprocess(self):
        """三档必须共用同一套后处理（顺序不能分叉）。"""
        code = _code('qt_web/voice_pipeline.py', '_transcribe')
        self.assertEqual(code.count('_clean_text('), 1)
        self.assertEqual(code.count('apply_hotwords('), 1)
        self.assertEqual(code.count('filter_hallucination('), 1)

    def test_config_accepts_three_engines(self):
        import yaml
        from core.config_manager import validate_config
        data = yaml.safe_load((ROOT / 'defaults.yaml').read_text(encoding='utf-8'))
        for engine in ('funasr', 'sensevoice', 'paraformer_onnx'):
            data['asr']['backend_engine'] = engine
            validate_config(data)
        data['asr']['backend_engine'] = 'whisper'
        with self.assertRaises(ValueError):
            validate_config(data)


class FallbackTest(unittest.TestCase):
    """守门 4：缺模型回退并告知。"""

    def _pipeline(self):
        from qt_web.voice_pipeline import VoicePipeline
        p = object.__new__(VoicePipeline)
        p.sv = None
        p.pf = None
        p._pf_key = None
        p._sv_key = None
        p.backend = 'paraformer_onnx'
        p.events = []
        p.emit = lambda kind, **data: p.events.append((kind, data.get('text', '')))
        p.asr = mock.Mock()
        p.asr.config.get = lambda sec, key, default=None: {
            'paraformer_onnx_path': str(ROOT / '不存在'),
            'sensevoice_threads': 2,
        }.get(key, default)
        p.asr._load_local_model = lambda: object()
        p.asr.load_error = lambda: 'x'
        return p

    def test_missing_model_falls_back_with_notice(self):
        p = self._pipeline()
        p._prepare_paraformer_onnx()
        self.assertEqual(p.backend, 'funasr')
        joined = ' '.join(t for _, t in p.events)
        self.assertIn('Paraformer', joined)

    def test_source_mentions_punctuation_tradeoff(self):
        """源码必须写明「丢标点」这个代价，避免以后有人以为漏做了。"""
        source = (ROOT / 'core/asr_paraformer_onnx.py').read_text(encoding='utf-8')
        self.assertIn('丢标点', source)
        self.assertIn('294 MB', source, '要记下补标点的真实代价')


if __name__ == '__main__':
    unittest.main()
