"""SenseVoice 模型复用回归测试（KB-ASR-017）。

**故障现象**（用户反馈）：
    选了 SenseVoice 后，**每次点麦克风都要重新加载一次模型**。
    换句话说，「常驻」对 SenseVoice 无效，1.5 秒的加载每次都发生。

**根因**：
    `VoicePipeline._prepare_sensevoice()` 每次调用都 `new` 一个新的
    `SenseVoiceRecognizer`，于是 `SenseVoiceRecognizer.load()` 里
    「已加载就复用」的判断永远命中不了——对象是新的，`_recognizer` 必为 None。

    对比 FunASR 路径：`ASRService._load_local_model()` 缓存在 **service 实例**
    上，service 由 `VoicePipeline.__init__` 创建一次，所以天然复用。
    SenseVoice 的缓存挂在了「每次新建的识别器」上，等于没有缓存。

**修法**：
    缓存到 pipeline 上，并记录「加载参数指纹」。同类参数再次 prepare 时
    直接复用；参数变了（换引擎/改语言/改线程）才重建。

    ⚠️ 只比 `sources` 路径不够：语言、ITN、线程数变化也必须重建，
    否则用户改了 `sensevoice_language` 却仍跑旧配置。
"""
import ast
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent


class SenseVoiceReuseTest(unittest.TestCase):
    """守门：同一 pipeline 内反复 prepare 不得重复加载模型。"""

    def test_prepare_reuses_existing_recognizer(self):
        """第二次 prepare 必须复用第一次加载的识别器对象。"""
        from core import asr_sensevoice
        sources = asr_sensevoice.resolve_sources(str(ROOT))
        if not sources.get('ok'):
            self.skipTest('本机没有 SenseVoice 模型，跳过实测复用')

        from qt_web.voice_pipeline import VoicePipeline

        pipeline = object.__new__(VoicePipeline)
        pipeline.sv = None
        pipeline._sv_key = None
        pipeline.emit = lambda *a, **k: None
        pipeline.asr = mock.Mock()
        pipeline.asr.config.get = lambda sec, key, default=None: {
            'sensevoice_path': '', 'sensevoice_language': 'auto',
            'sensevoice_itn': True, 'sensevoice_threads': 2,
        }.get(key, default)

        pipeline._prepare_sensevoice()
        first = pipeline.sv
        self.assertIsNotNone(first)
        self.assertTrue(first.is_loaded())

        # 再准备一次（等同用户再点一次麦克风）
        pipeline._prepare_sensevoice()
        self.assertIs(pipeline.sv, first,
                      '第二次 prepare 复用了新对象 = 模型被重复加载')

    def test_reload_when_settings_change(self):
        """改了加载参数必须重建，不能复用旧配置的识别器。"""
        from core import asr_sensevoice
        sources = asr_sensevoice.resolve_sources(str(ROOT))
        if not sources.get('ok'):
            self.skipTest('本机没有 SenseVoice 模型')

        from qt_web.voice_pipeline import VoicePipeline

        pipeline = object.__new__(VoicePipeline)
        pipeline.sv = None
        pipeline._sv_key = None
        pipeline.emit = lambda *a, **k: None
        settings = {'sensevoice_path': '', 'sensevoice_language': 'auto',
                    'sensevoice_itn': True, 'sensevoice_threads': 2}
        pipeline.asr = mock.Mock()
        pipeline.asr.config.get = lambda sec, key, default=None: settings.get(key, default)

        pipeline._prepare_sensevoice()
        first = pipeline.sv

        settings['sensevoice_language'] = 'en'
        pipeline._prepare_sensevoice()
        self.assertIsNot(pipeline.sv, first,
                         '语言改变后必须重建识别器，否则仍按旧语言识别')

    def test_source_has_cache_on_pipeline(self):
        """静态守住：复用状态必须挂在 pipeline 上，而不是每次新建。"""
        source = (ROOT / 'qt_web/voice_pipeline.py').read_text(encoding='utf-8')
        tree = ast.parse(source)
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name == '_prepare_sensevoice':
                body = ast.unparse(node)
                self.assertIn('_sv_key', body,
                              '必须按加载参数指纹决定是否复用（见 KB-ASR-017）')
                self.assertIn('self.sv is', body,
                              '必须判断「已有识别器且参数一致」才复用')
                return
        self.fail('找不到 _prepare_sensevoice()')

    def test_init_declares_cache_fields(self):
        """守住 `VoicePipeline.__init__` 初始化了缓存字段。

        ⚠️ 必须按类名定位：同文件里 `LiveCapture` 也有 `__init__`，
        用 ast.walk 裸找 FunctionDef 会先命中它（曾经因此误报）。
        """
        source = (ROOT / 'qt_web/voice_pipeline.py').read_text(encoding='utf-8')
        tree = ast.parse(source)
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef) and node.name == 'VoicePipeline':
                for item in node.body:
                    if isinstance(item, ast.FunctionDef) and item.name == '__init__':
                        init = ast.unparse(item)
                        self.assertIn('_sv_key', init, 'VoicePipeline.__init__ 要初始化 _sv_key')
                        self.assertIn('self.sv', init, 'VoicePipeline.__init__ 要初始化 self.sv')
                        return
                self.fail('VoicePipeline 里找不到 __init__')
        self.fail('找不到 VoicePipeline 类')


class LoadCountTest(unittest.TestCase):
    """端到端计数：反复 prepare，sherpa-onnx 只应被构造一次。"""

    def test_only_one_native_construction(self):
        from core import asr_sensevoice
        if not asr_sensevoice.resolve_sources(str(ROOT)).get('ok'):
            self.skipTest('本机没有 SenseVoice 模型')

        import sherpa_onnx
        real = sherpa_onnx.OfflineRecognizer.from_sense_voice
        calls = []

        def counting(*args, **kwargs):
            calls.append(1)
            return real(*args, **kwargs)

        from qt_web.voice_pipeline import VoicePipeline

        pipeline = object.__new__(VoicePipeline)
        pipeline.sv = None
        pipeline._sv_key = None
        pipeline.emit = lambda *a, **k: None
        pipeline.asr = mock.Mock()
        pipeline.asr.config.get = lambda sec, key, default=None: {
            'sensevoice_path': '', 'sensevoice_language': 'auto',
            'sensevoice_itn': True, 'sensevoice_threads': 2,
        }.get(key, default)

        with mock.patch.object(sherpa_onnx.OfflineRecognizer, 'from_sense_voice', counting):
            for _ in range(3):
                pipeline._prepare_sensevoice()

        self.assertEqual(len(calls), 1,
                         f'3 次 prepare 构造了 {len(calls)} 个识别器，应为 1')


if __name__ == '__main__':
    unittest.main()
