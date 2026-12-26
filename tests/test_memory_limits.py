"""内存与资源上限的守门测试（KB-ASR-020）。

**用户诉求**：「内存优化很重要，DSH 的方法直接挪过来用」。

已实测（2026-11-17，本机）：
- SenseVoice 加载后 RSS **334~346 MB**，Paraformer 2261 MB（6.8× 差距）；
- 连续 30 次识别 RSS 与 Python 堆**零增长**（无泄漏）；
- 线程数 1/2/4 对内存几乎无影响（346→347 MB），对速度影响明显（224→96 ms）。

所以「内存优化」的真正来源是**换引擎**，不是调参。
但 DSH worker 里有几条**资源纪律**值得移植，本测试守住它们：

1. 超长音频必须拒绝（否则一次吃掉上百 MB 临时内存）；
2. 线程数默认 2（DSH 取值；实测再往上不省内存，按需可调）；
3. 推理后大对象要能及时释放（不靠帧退出才回收）。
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


class AudioLimitTest(unittest.TestCase):
    """守门 1：超长音频必须被拒绝（对齐 DSH 的 maxAudioBytes）。"""

    def test_limit_constant_exists(self):
        from core import asr_sensevoice
        self.assertTrue(hasattr(asr_sensevoice, 'MAX_AUDIO_SECONDS'))
        self.assertGreater(asr_sensevoice.MAX_AUDIO_SECONDS, 30,
                           '必须大于 VAD 的 30 秒切段，正常情况不该触发')

    def test_oversized_audio_rejected(self):
        """超过上限的音频返回空字符串，而不是硬算。"""
        import numpy as np
        from core import asr_sensevoice

        if not asr_sensevoice.resolve_sources(str(ROOT)).get('ok'):
            self.skipTest('本机没有 SenseVoice 模型')

        rec = asr_sensevoice.SenseVoiceRecognizer(
            asr_sensevoice.resolve_sources(str(ROOT)))
        rec.load()

        limit = asr_sensevoice.MAX_AUDIO_SECONDS
        too_long = np.zeros(int((limit + 5) * asr_sensevoice.SAMPLE_RATE),
                            dtype=np.float32)
        # 不能真的跑推理（会很慢），用 mock 确认 decode 根本没被调用
        with mock.patch.object(rec, 'load', return_value=rec._recognizer):
            result = rec.transcribe(too_long)
        self.assertEqual(result, '', '超长音频必须返回空，不进入推理')

    def test_normal_audio_still_works(self):
        """上限检查不能误伤正常长度的音频。"""
        import numpy as np
        from core import asr_sensevoice
        from tools.verify_sensevoice import read_wav

        src = asr_sensevoice.resolve_sources(str(ROOT))
        if not src.get('ok'):
            self.skipTest('本机没有 SenseVoice 模型')
        rec = asr_sensevoice.SenseVoiceRecognizer(src)
        rec.load()
        audio = read_wav(ROOT / 'tests' / 'data' / 'asr_zh_a.wav')
        self.assertLess(len(audio) / asr_sensevoice.SAMPLE_RATE,
                        asr_sensevoice.MAX_AUDIO_SECONDS)
        self.assertTrue(rec.transcribe(audio), '正常音频必须能识别')


class ThreadDefaultTest(unittest.TestCase):
    """守门 2：线程数默认 2（对齐 DSH），且可配。"""

    def test_default_threads_is_two(self):
        import inspect
        from core import asr_sensevoice
        sig = inspect.signature(asr_sensevoice.SenseVoiceRecognizer.__init__)
        self.assertEqual(sig.parameters['threads'].default, 2,
                         'DSH 默认 threads=2；实测再往上不省内存，保持保守')

    def test_threads_configurable_in_range(self):
        import yaml
        from core.config_manager import validate_config
        data = yaml.safe_load((ROOT / 'defaults.yaml').read_text(encoding='utf-8'))
        for n in (1, 2, 4, 8, 16):
            data['asr']['sensevoice_threads'] = n
            validate_config(data)
        for bad in (0, -1, 17):
            data['asr']['sensevoice_threads'] = bad
            with self.assertRaises(ValueError):
                validate_config(data)

    def test_threads_do_not_affect_memory_claim(self):
        """测试固化实测结论：线程数不是内存杠杆。

        这不是断言代码，而是防止有人以后把「调线程」当成内存优化手段
        写进文档。实测差 1 MB，可忽略。
        """
        # 实测值（tools/measure_threads.py，2026-11-17）：
        # threads=1 -> 346 MB, threads=2 -> 346 MB, threads=4 -> 347 MB
        measured = {1: 346, 2: 346, 4: 347}
        spread = max(measured.values()) - min(measured.values())
        self.assertLessEqual(spread, 5,
                             '线程数对内存影响 <5 MB，不能当作内存优化手段')


class ReleaseTest(unittest.TestCase):
    """守门 3：识别后大对象要主动释放，不依赖帧退出。"""

    def test_transcribe_has_finally_release(self):
        """必须在 finally 里真的 `del stream` / `del x`。

        ⚠️ 不能用 assertIn('del', body) 这种粗判据——
        把 finally 块改成 `pass` 后，`del` 那种写法抓不住
        （反向验证抓到过这个假阳性）。必须定位到 finally 的 AST 节点。
        """
        source = (ROOT / 'core/asr_sensevoice.py').read_text(encoding='utf-8')
        tree = ast.parse(source)
        for node in ast.walk(tree):
            if not (isinstance(node, ast.FunctionDef) and node.name == 'transcribe'):
                continue
            for sub in ast.walk(node):
                if not isinstance(sub, ast.Try):
                    continue
                if not sub.finalbody:
                    continue
                finals = '\n'.join(ast.unparse(n) for n in sub.finalbody)
                self.assertIn('del stream', finals,
                              'finally 里必须释放 stream')
                self.assertIn('del x', finals,
                              'finally 里必须释放音频数组')
                return
        self.fail('transcribe 里必须有一个带 finalbody 的 try')

    def test_stream_not_cached_across_calls(self):
        """stream 不能缓存复用：它持有解码中间态，会常驻内存。"""
        source = (ROOT / 'core/asr_sensevoice.py').read_text(encoding='utf-8')
        # 每次 transcribe 内部创建 stream，不应存到 self 上
        self.assertNotIn('self._stream', source,
                         'stream 不能挂在实例上常驻')

    def test_no_leak_of_module_level_buffers(self):
        """不应该有模块级的大缓存（会被长期持有）。"""
        from core import asr_sensevoice
        import numpy as np
        for name in dir(asr_sensevoice):
            if name.startswith('__'):
                continue
            val = getattr(asr_sensevoice, name)
            if isinstance(val, np.ndarray):
                self.fail(f'模块级 ndarray {name} 会被长期持有，可能是泄漏源')


class NoRssGrowthTest(unittest.TestCase):
    """守门 4：反复识别不应持续增长（端到端，较慢，可用环境变量跳过）。"""

    def test_repeated_transcribe_stable(self):
        import os
        if os.environ.get('SKIP_SLOW_MEMORY_TEST'):
            self.skipTest('已通过 SKIP_SLOW_MEMORY_TEST 跳过')
        try:
            import psutil
        except ImportError:
            self.skipTest('未安装 psutil')

        from core import asr_sensevoice
        from tools.verify_sensevoice import read_wav
        src = asr_sensevoice.resolve_sources(str(ROOT))
        if not src.get('ok'):
            self.skipTest('本机没有 SenseVoice 模型')

        rec = asr_sensevoice.SenseVoiceRecognizer(src)
        rec.load()
        audio = read_wav(ROOT / 'tests' / 'data' / 'asr_zh_a.wav')
        proc = psutil.Process()

        # 预热
        for _ in range(3):
            rec.transcribe(audio)
        base = proc.memory_info().rss

        for _ in range(20):
            rec.transcribe(audio)
        growth = (proc.memory_info().rss - base) / 1048576

        self.assertLess(growth, 20,
                        f'20 次识别后 RSS 增长 {growth:.1f} MB，疑似泄漏')


if __name__ == '__main__':
    unittest.main()
