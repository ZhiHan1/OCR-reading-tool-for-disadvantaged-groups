"""SenseVoice 后端与模型定位的守门测试（KB-ASR-015/016）。

覆盖三条容易回归的契约：
1. **模型不重复下载**：本机已有完整副本时，`resolve_sources()` 必须能
   直接在 `模型/语音/sensevoice-onnx/` 找到，不依赖任何外部软件目录。
2. **后处理两条链路完全一致**：SenseVoice 与 Paraformer 必须走同一个
   `_clean_text → apply_hotwords → filter_hallucination` 顺序，
   否则热词/幻觉过滤会只在一条链路上生效。
3. **缺模型时不静默降级**：必须抛出可操作的错误，而不是偷偷用回 Paraformer。
"""
import ast
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent

MODEL_DIR = ROOT / '模型' / '语音' / 'sensevoice-onnx'


class SenseVoiceModelDiscoveryTest(unittest.TestCase):
    """守门 1：模型就在本项目目录，不需要联网下载。"""

    def test_resolves_to_project_directory(self):
        from core import asr_sensevoice
        sources = asr_sensevoice.resolve_sources(str(ROOT))
        self.assertTrue(sources.get('ok'), f'应能找到模型：{sources.get("reason")}')
        self.assertEqual(sources['source'], 'local')
        self.assertTrue(sources['directory'].startswith(str(ROOT)),
                        '模型必须在本项目目录内，运行期不依赖外部软件')

    def test_resolve_is_not_hardcoded_to_dsh(self):
        """运行期解析不得引用 DSH 的目录（模型已复制到本项目）。"""
        code = (ROOT / 'core/asr_sensevoice.py').read_text(encoding='utf-8')
        tree = ast.parse(code)
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name == 'resolve_sources':
                body = ast.unparse(node)
                self.assertNotIn('asr_model_locator', body,
                                 '运行期解析不应再引用 DSH 目录，模型已复制到本项目')
                self.assertNotIn('.dsh', body)
                return
        self.fail('必须有 resolve_sources()')

    def test_configured_path_wins(self):
        from core import asr_sensevoice
        sources = asr_sensevoice.resolve_sources(str(ROOT), str(MODEL_DIR))
        self.assertTrue(sources.get('ok'))
        self.assertEqual(sources['source'], 'config')

    def test_probe_reports_missing_components(self):
        from core import asr_sensevoice
        info = asr_sensevoice.probe(str(ROOT / '模型' / '语音' / '不存在的目录'))
        self.assertFalse(info['ok'])
        self.assertIn('reason', info)


class SenseVoiceSharpenPostprocessTest(unittest.TestCase):
    """守门 2：后处理两条链路共用，顺序不得改变。"""

    def _pipeline_source(self):
        return (ROOT / 'qt_web/voice_pipeline.py').read_text(encoding='utf-8')

    def test_single_transcribe_helper_used_by_both_backends(self):
        source = self._pipeline_source()
        tree = ast.parse(source)
        method = None
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name == '_transcribe':
                method = ast.unparse(node)
        self.assertIsNotNone(method, '必须有统一的 _transcribe()')
        # 两条后端都从同一处取文字
        self.assertIn('sensevoice', method)
        self.assertIn('generate', method)

    def test_postprocess_order_clean_then_hotword_then_filter(self):
        source = self._pipeline_source()
        tree = ast.parse(source)
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name == '_transcribe':
                body = ast.unparse(node)
                i_clean = body.find('_clean_text(')
                i_hot = body.find('apply_hotwords(')
                i_hall = body.find('filter_hallucination(')
                self.assertTrue(i_clean >= 0 and i_hot >= 0 and i_hall >= 0,
                                '三步后处理必须都在 _transcribe 里')
                self.assertLess(i_clean, i_hot,
                                '必须先 _clean_text 再 apply_hotwords（KB-ASR-010 坑 1）')
                self.assertLess(i_hot, i_hall,
                                '幻觉过滤必须在热词之后，才能判最终文本')
                return
        self.fail('找不到 _transcribe()')


class SenseVoiceNoSilentFallbackTest(unittest.TestCase):
    """守门 3：降级必须**可见**，不能静默。

    ⚠️ 语义变更（KB-ASR-018）：本测试原本断言「模型缺失必须抛错，
    绝不降级」。但默认档改成 SenseVoice 之后，模型缺失会让
    **整个语音输入不可用**（换机器/清磁盘都会触发），所以现在改为
    「**自动回退到 Paraformer，但必须明确告知**」。

    这里保留的契约是：**绝不静默**。抛错与回退的取舍归
    `tests/test_default_engine.py` 管，本文件只守「必须说出来」。
    """

    def test_missing_model_is_never_silent(self):
        from core import asr_sensevoice
        events = []
        with mock.patch.object(asr_sensevoice, 'resolve_sources',
                               return_value={'ok': False, 'source': 'none',
                                             'reason': '文件缺失'}):
            from qt_web.voice_pipeline import VoicePipeline
            pipeline = object.__new__(VoicePipeline)
            pipeline.sv = None
            pipeline._sv_key = None
            pipeline.backend = 'sensevoice'
            pipeline.emit = lambda kind, **data: events.append((kind, data.get('text', '')))
            pipeline.asr = mock.Mock()
            pipeline.asr.config.get = lambda sec, key, default=None: (
                default if key != 'sensevoice_path' else '')
            pipeline.asr._load_local_model = lambda: object()
            pipeline.asr.load_error = lambda: 'x'
            try:
                VoicePipeline._prepare_sensevoice(pipeline)
            except RuntimeError:
                pass  # 两个后端都不可用时抛错，可以接受

        joined = ' '.join(t for _, t in events)
        self.assertTrue(joined.strip(),
                        '模型不可用时必须 emit 提示，绝不能一声不吭')
        self.assertIn('文件缺失', joined,
                      '提示里要带上具体原因，用户才知道该修什么')

    def test_separate_backend_key_exists(self):
        """后端开关必须与 local_model 分离，切换引擎不丢用户选定的模型。

        默认值由 `tests/test_default_engine.py` 守（当前是 sensevoice），
        这里只确认两个键都存在且互相独立。
        """
        import yaml
        defaults = yaml.safe_load((ROOT / 'defaults.yaml').read_text(encoding='utf-8'))
        asr = defaults['asr']
        self.assertIn('backend_engine', asr)
        self.assertIn('local_model', asr, '原有 Paraformer 模型选择必须保留')
        self.assertIn(asr['backend_engine'], ('funasr', 'sensevoice'),
                      '默认引擎必须是合法选项')


class EdgeGuardTest(unittest.TestCase):
    """碎段下限：不能把正常的单字应答误杀。"""

    def test_min_speech_constant_present(self):
        source = (ROOT / 'qt_web/voice_pipeline.py').read_text(encoding='utf-8')
        self.assertIn('MIN_SPEECH_MS', source)

    def test_short_single_syllable_survives_threshold(self):
        """「好」这种单字应答，有声时长通常 >250ms，不应被下限过滤掉。

        这里用合成音频验证 active_ms 的判定，而不是拍脑袋。
        """
        import numpy as np
        from core.asr_service import active_ms
        # 300ms 的 300Hz 扫频（模拟一个音节），前后各 150ms 静音
        sr = 16000
        t = np.arange(int(0.3 * sr)) / sr
        tone = (0.3 * np.sin(2 * np.pi * (300 + 200 * t / 0.3) * t)).astype(np.float32)
        audio = np.concatenate([np.zeros(int(0.15 * sr), np.float32), tone,
                                np.zeros(int(0.15 * sr), np.float32)])
        ms = active_ms(audio)
        self.assertGreater(ms, 250, f'单音节有声时长应超过下限，实测 {ms:.0f}ms')


if __name__ == '__main__':
    unittest.main()
