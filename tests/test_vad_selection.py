"""VAD 选择与冷启动性能的守门测试（KB-PERF-016）。

**用户反馈**：「模型每次第一次加载都特别慢，DSH 不会。」

**根因**：`VoicePipeline.start()` 原来无论选什么引擎，都用
`from funasr import AutoModel` 加载 FSMN-VAD 做分段。而

    `import funasr` 实测 10.5 秒（含 torch）

于是「SenseVoice 模型 1.4 秒就绪」被完全抵消：

| 引擎 | 只加载模型 | 真实 start（含 funasr VAD） |
|---|---|---|
| SenseVoice | 2.0 s | **11.75 s** |
| Paraformer+PyTorch | 12.2 s | 12.30 s |

**修法**：SenseVoice / Paraformer-ONNX 档改用 sherpa-onnx 的 Silero VAD，
不再 import funasr / torch。实测 **11.75 s → 2.30 s**。

本测试守住：
1. ONNX 档必须用 Silero VAD，**不得 import funasr**；
2. funasr 档仍可用 FSMN-VAD（不能一刀切删掉）；
3. Silero VAD 适配器的接口要兼容 `feed()` 的调用约定；
4. 新一轮录音必须 reset（流式 VAD 状态会累积）。
"""
import ast
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent


def _method(path: str, name: str) -> str:
    source = (ROOT / path).read_text(encoding='utf-8')
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            body = [n for n in node.body
                    if not (isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)
                            and isinstance(n.value.value, str))]
            return '\n'.join(ast.unparse(n) for n in body)
    return ''


class VadSelectionTest(unittest.TestCase):
    """守门 1：ONNX 档不得依赖 funasr。"""

    def test_onnx_engines_use_silero(self):
        body = _method('qt_web/voice_pipeline.py', '_build_vad')
        self.assertTrue(body, '必须找到 _build_vad')
        self.assertIn('sensevoice', body)
        self.assertIn('paraformer_onnx', body)
        self.assertIn('asr_vad', body, '必须走 sherpa-onnx 的 Silero VAD')

    def test_funasr_still_available(self):
        """不能一刀切：funasr 档仍需 FSMN-VAD 作为回退。"""
        body = _method('qt_web/voice_pipeline.py', '_build_vad')
        self.assertIn('AutoModel', body, 'funasr 档仍要能加载 FSMN-VAD')

    def test_start_no_longer_imports_funasr_unconditionally(self):
        """`start()` 本身不得再直接 import funasr（已挪进 _build_vad 的回退分支）。"""
        body = _method('qt_web/voice_pipeline.py', 'start')
        self.assertNotIn('from funasr import', body,
                         'start() 里不能再无条件 import funasr')

    def test_vad_reset_between_turns(self):
        """Silero VAD 是流式的，新的一轮必须 reset。"""
        body = _method('qt_web/voice_pipeline.py', 'start')
        self.assertIn('reset', body,
                      '新一轮录音前必须 reset VAD，否则上一轮状态会串进来')

    def test_silero_path_prefers_sensevoice_dir(self):
        body = _method('qt_web/voice_pipeline.py', '_silero_vad_path')
        self.assertIn('silero_vad.onnx', body)
        self.assertIn('sensevoice-onnx', body)


class SileroAdapterTest(unittest.TestCase):
    """守门 2：适配器接口要兼容 feed()。"""

    def test_generate_signature_compatible(self):
        """`feed()` 会用这些关键字调用，签名必须兼容。"""
        import inspect

        from core.asr_vad import SileroVadAdapter
        sig = inspect.signature(SileroVadAdapter.generate)
        for name in ('input', 'cache', 'fs', 'is_streaming_input', 'is_final'):
            self.assertIn(name, sig.parameters,
                          f'generate() 缺参数 {name}，feed() 会调用失败')

    def test_generate_returns_value_list(self):
        """返回形态必须是 [{'value': [[start_ms, end_ms], ...]}]。"""
        from core import asr_vad
        adapter = asr_vad.SileroVadAdapter('不存在的模型.onnx')
        # 模型不存在 → load 失败，应安全返回空事件而不是抛错
        out = adapter.generate(__import__('numpy').zeros(1600, dtype='float32'))
        self.assertIsInstance(out, list)
        self.assertTrue(out)
        self.assertIn('value', out[0])
        self.assertIsInstance(out[0]['value'], list)

    def test_has_reset(self):
        from core.asr_vad import SileroVadAdapter
        self.assertTrue(hasattr(SileroVadAdapter, 'reset'))

    def test_events_are_ms_pairs(self):
        """事件必须是 [start_ms, end_ms] 且 end > start（feed 里按此判断）。

        ⚠️ 必须用**真实语音**测：Silero 是针对语音训练的模型，
        对 440 Hz 纯正弦完全不响应（threshold=0.5 时检出 0 段）。
        一开始用正弦波测，误以为是适配器坏了——实际是测试素材不对。
        低于 0.2 的阈值才能让它勉强响应正弦，但那在公司产品里是错的方向。
        """
        import numpy as np

        from core import asr_vad
        adapter = asr_vad.SileroVadAdapter(str(
            ROOT / '模型' / '语音' / 'sensevoice-onnx' / 'silero_vad.onnx'))
        if adapter.load() is None:
            self.skipTest(f'本机没有 Silero VAD: {adapter.load_error()}')

        import wave
        wav = ROOT / 'tests' / 'data' / 'asr_zh_a.wav'
        if not wav.is_file():
            self.skipTest('缺少真实语音样例')
        with wave.open(str(wav), 'rb') as w:
            frames = w.readframes(w.getnframes())
        audio = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0

        events = []
        for i in range(0, len(audio), 512):
            for item in adapter.generate(audio[i:i + 512]):
                events.extend(item['value'])
        for item in adapter.generate(np.zeros(512, np.float32), is_final=True):
            events.extend(item['value'])

        for start_ms, end_ms in events:
            self.assertGreaterEqual(start_ms, 0)
            self.assertGreater(end_ms, start_ms,
                               f'事件应为 [start, end] 且 end>start，实际 {start_ms},{end_ms}')
        self.assertTrue(events, '真实语音应被 Silero VAD 检出至少一段')

    def test_music_tone_not_detected(self):
        """纯正弦不应被当成语音——这验证 VAD 在正常工作，而非胡乱触发。"""
        import numpy as np

        from core import asr_vad
        adapter = asr_vad.SileroVadAdapter(str(
            ROOT / '模型' / '语音' / 'sensevoice-onnx' / 'silero_vad.onnx'))
        if adapter.load() is None:
            self.skipTest('本机没有 Silero VAD')

        sr = 16000
        t = np.arange(sr) / sr
        tone = (0.3 * np.sin(2 * np.pi * 440 * t)).astype(np.float32)
        audio = np.concatenate([np.zeros(sr, np.float32), tone, np.zeros(sr, np.float32)])

        events = []
        for i in range(0, len(audio), 512):
            for item in adapter.generate(audio[i:i + 512]):
                events.extend(item['value'])
        self.assertEqual(events, [],
                         '纯音调不是语音，Silero 不应触发（threshold=0.5）')


class NoTorchInVadPathTest(unittest.TestCase):
    """守门 3：Silero VAD 路径不得依赖 torch/funasr。"""

    def test_asr_vad_module_clean(self):
        source = (ROOT / 'core/asr_vad.py').read_text(encoding='utf-8')
        tree = ast.parse(source)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for a in node.names:
                    self.assertNotIn(a.name.split('.')[0], ('torch', 'funasr'))
            elif isinstance(node, ast.ImportFrom) and node.module:
                self.assertNotIn(node.module.split('.')[0], ('torch', 'funasr'))


class SileroSegmentCoordinateTest(unittest.TestCase):
    """守门 4：`seg.start` 坐标语义（踩过的两个坑，都会导致丢字）。

    **坑 1：多加 base 偏移**
    实测 `seg.start` 已经是「相对整个流」的绝对采样索引
    （3.41 s 音频 → start=2144、len=52128，合计 54272 ≤ 总长 54560）。
    若再累加已送采样数，区间整体右移 → 越界 →
    被 `_submit` 的长度检查丢弃 → **整段丢字**。

    **坑 2：延迟输出 + 提前裁窗**
    Silero 要等到检测到足够静音才吐出完整段。在那之前
    `pending_start` 一直是 None，若仍按「只留最后 2 秒」裁窗口，
    段落到来时起点音频已被裁掉 → 提交残缺音频 → 空结果。
    """

    def test_start_is_absolute_not_relative(self):
        import wave

        import numpy as np

        from core import asr_vad
        adapter = asr_vad.SileroVadAdapter(str(
            ROOT / '模型' / '语音' / 'sensevoice-onnx' / 'silero_vad.onnx'),
            min_silence=0.5)
        if adapter.load() is None:
            self.skipTest('本机没有 Silero VAD')

        wav = ROOT / 'tests' / 'data' / 'asr_zh_b.wav'
        with wave.open(str(wav), 'rb') as w:
            frames = w.readframes(w.getnframes())
        audio = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
        total_ms = len(audio) * 1000 // 16000

        events = []
        for i in range(0, len(audio), 512):
            for item in adapter.generate(audio[i:i + 512]):
                events.extend(item['value'])
        for item in adapter.generate(np.zeros(512, np.float32), is_final=True):
            events.extend(item['value'])

        self.assertTrue(events, '真实语音应检出段落')
        for start_ms, end_ms in events:
            self.assertLessEqual(
                end_ms, total_ms + 100,
                f'段落终点 {end_ms}ms 超出音频总长 {total_ms}ms —— '
                f'说明 seg.start 被重复加了偏移（会导致整段丢字）')
            self.assertGreaterEqual(start_ms, 0)

    def test_adapter_declares_delayed_output(self):
        from core.asr_vad import SileroVadAdapter
        self.assertIs(getattr(SileroVadAdapter, 'DELAYED_OUTPUT', None), True,
                      'Silero 是延迟输出型，必须标记给 feed() 的裁剪逻辑')

    def test_feed_does_not_trim_when_delayed(self):
        """延迟输出型 VAD 下，feed() 不得提前裁掉旧音频。"""
        body = _method('qt_web/voice_pipeline.py', 'feed')
        self.assertTrue(body)
        self.assertIn('_vad_is_delayed', body,
                      'feed() 必须区分 VAD 类型来决定是否裁剪')

    def test_fsmn_still_trims(self):
        """非延迟型（FSMN）仍要裁剪，否则长录音会无限占内存。"""
        body = _method('qt_web/voice_pipeline.py', 'feed')
        self.assertIn('32000', body,
                      'FSMN 分支仍保留「只留最后 2 秒」的裁剪')

    def test_vad_is_delayed_defaults_false(self):
        """没有 DELAYED_OUTPUT 标记的对象（如 FSMN）应视为非延迟。"""
        from qt_web.voice_pipeline import VoicePipeline
        p = object.__new__(VoicePipeline)
        p.vad = object()          # 无 DELAYED_OUTPUT 属性
        self.assertFalse(p._vad_is_delayed())


class NoWordLossTest(unittest.TestCase):
    """守门 5：端到端不得丢字（真实音频走完整 feed 链路）。"""

    def test_real_audio_recognized(self):
        import queue as _q
        import wave

        import numpy as np

        from core import asr_sensevoice
        if not asr_sensevoice.resolve_sources(str(ROOT)).get('ok'):
            self.skipTest('本机没有 SenseVoice 模型')

        from qt_web.voice_modes import TurnDetector
        from qt_web.voice_pipeline import AudioWindow, VoicePipeline

        from core.config_manager import get_config
        cfg = get_config()
        old = cfg.get('asr', 'backend_engine', default='sensevoice')
        cfg.set('asr', 'backend_engine', value='sensevoice')
        self.addCleanup(lambda: cfg.set('asr', 'backend_engine', value=old))

        wav = ROOT / 'tests' / 'data' / 'asr_zh_a.wav'
        with wave.open(str(wav), 'rb') as w:
            frames = w.readframes(w.getnframes())
        audio = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0

        p = VoicePipeline(lambda kind, **data: None)
        p.asr.config = cfg
        p.backend = 'sensevoice'
        p.silence_ms = 800
        p.mode = 'manual'
        p.detector = TurnDetector('manual', 3000, 15000)
        p.window = AudioWindow()
        p.pending_start = None
        p.held = None
        p.processed_samples = 0
        p.cache = {}
        p.pending = 0
        p.output = []
        p._prepare_sensevoice()
        p.vad = p._build_vad()

        for i in range(0, len(audio), 512):
            chunk = audio[i:i + 512]
            if chunk.size:
                p.feed(chunk)
        p.feed(np.zeros(512, np.float32), final=True)

        texts = []
        while True:
            try:
                _sid, seg = p.jobs.get_nowait()
            except _q.Empty:
                break
            texts.append(p._transcribe(seg))

        joined = ''.join(t for t in texts if t)
        self.assertTrue(joined, '真实语音必须能识别出文字（否则就是丢字）')
        self.assertIn('你好', joined, f'识别结果异常: {joined!r}')


if __name__ == '__main__':
    unittest.main()
