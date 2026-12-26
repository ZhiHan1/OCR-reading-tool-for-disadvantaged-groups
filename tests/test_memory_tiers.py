"""「暖进程」档与其内存释放的守门测试（KB-PERF-017）。

**用户问题**：模型切换/加载速度没法提升吗？后台占用没法优化吗？

**实测结论**（`tools/measure_memory_breakdown.py` / `measure_warm_process.py`）：

| 档位 | 闲置内存 | 恢复耗时 |
|---|---|---|
| 常驻（模型在内存） | 338 MB | 0.02 s |
| **暖进程（进程在、模型卸载）** | **60 MB** | **1.27 s** |
| 退出进程（现状） | 0 MB | 2.00 s |

内存构成：模型权重 298 MB / 运行时 17 MB / Python 基线 18 MB。
**298 MB 是 INT8 权重的固定成本，压不下去**；真正可优化的是
「闲置时要不要一直占着」。

**关键事实**：sherpa-onnx 的对象**没有** `unload()` 方法，
但「删掉所有引用 + gc」能让 native 内存真正释放（342 → 60 MB）。
残留一个别名引用就释放不了——这是很容易踩的坑。
"""
import ast
import gc
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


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


class ReleaseActuallyFreesMemoryTest(unittest.TestCase):
    """守门 1：卸载必须真正释放内存（这是「暖进程」档成立的前提）。"""

    def test_unload_calls_gc(self):
        """`unload()` 必须显式 gc：native 内存靠对象析构释放。"""
        for path in ('core/asr_sensevoice.py', 'core/asr_paraformer_onnx.py'):
            body = _code(path, 'unload')
            self.assertTrue(body, f'{path} 必须有 unload()')
            self.assertIn('gc.collect()', body,
                          f'{path} 的 unload 必须显式 gc.collect()，'
                          f'否则 native 内存不会还给系统')

    def test_release_model_frees_real_memory(self):
        """真机验证：release_model() 后 RSS 必须明显下降。"""
        try:
            import psutil
        except ImportError:
            self.skipTest('未安装 psutil')

        from core import asr_sensevoice
        if not asr_sensevoice.resolve_sources(str(ROOT)).get('ok'):
            self.skipTest('本机没有 SenseVoice 模型')

        from qt_web.voice_modes import TurnDetector
        from qt_web.voice_pipeline import VoicePipeline
        from core.config_manager import get_config

        cfg = get_config()
        old = cfg.get('asr', 'backend_engine', default='sensevoice')
        cfg.set('asr', 'backend_engine', value='sensevoice')
        self.addCleanup(lambda: cfg.set('asr', 'backend_engine', value=old))

        import queue as _q

        p = VoicePipeline(lambda kind, **data: None)
        p.asr.config = cfg
        p.backend = 'sensevoice'
        p.silence_ms = 800
        p.mode = 'manual'
        p.detector = TurnDetector('manual', 3000, 15000)
        p.window = __import__('qt_web.voice_pipeline', fromlist=['AudioWindow']).AudioWindow()
        p.pending_start = None
        p.held = None
        p.processed_samples = 0
        p.cache = {}
        p.pending = 0
        p.output = []
        p.vad = None

        proc = psutil.Process()
        base = proc.memory_info().rss

        p._prepare_sensevoice()
        self.assertIsNotNone(p.sv, '模型应已加载')
        gc.collect()
        loaded = proc.memory_info().rss
        self.assertGreater(loaded - base, 100 * 1048576,
                           '加载后应明显占用更多内存（否则测试无效）')

        p.release_model()
        gc.collect()
        released = proc.memory_info().rss

        freed_mb = (loaded - released) / 1048576
        self.assertGreater(
            freed_mb, 150,
            f'release_model() 只释放了 {freed_mb:.0f} MB，'
            f'说明 native 内存没有真正归还（应 >150 MB）')


class WarmProcessTierTest(unittest.TestCase):
    """守门 2：暖进程档的配置与下发。"""

    def test_config_key_exists(self):
        import yaml
        from core.config_manager import validate_config
        defaults = yaml.safe_load((ROOT / 'defaults.yaml').read_text(encoding='utf-8'))
        self.assertIn('idle_release_seconds', defaults['asr'],
                      '必须有暖进程档配置键')
        # 合法范围
        import copy
        for v in (0, 60, 300, 86400):
            d = copy.deepcopy(defaults)
            d['asr']['idle_release_seconds'] = v
            validate_config(d)
        d = copy.deepcopy(defaults)
        d['asr']['idle_release_seconds'] = -1
        with self.assertRaises(ValueError):
            validate_config(d)

    def test_key_name_does_not_collide_with_translation(self):
        """不能与 translation.idle_unload_seconds 同名，否则很混淆。"""
        import yaml
        defaults = yaml.safe_load((ROOT / 'defaults.yaml').read_text(encoding='utf-8'))
        self.assertIn('idle_unload_seconds', defaults.get('translation', {}),
                      'translation 段已有 idle_unload_seconds')
        self.assertNotIn('idle_unload_seconds', defaults['asr'],
                         'asr 段不能复用 translation 的同名键')

    def test_worker_reads_it(self):
        source = (ROOT / 'qt_web/voice_worker.py').read_text(encoding='utf-8')
        self.assertIn('idle_release_seconds', source)
        self.assertIn('_idle_release_seconds', source)

    def test_worker_releases_before_exit(self):
        """闲置时必须**先**释放模型，再考虑退进程。

        ⚠️ 不能用 `body.find('break')` 找位置——`main()` 里前面还有
        `if msg is None: break` 那个循环退出，会先命中（曾因此误报）。
        改为在「闲置分支」内比较两个动作的先后。
        """
        source = (ROOT / 'qt_web/voice_worker.py').read_text(encoding='utf-8')
        idx = source.find('idle_for = time.monotonic()')
        self.assertGreaterEqual(idx, 0, 'worker 必须有闲置处理分支')
        seg = source[idx:idx + 900]
        i_release = seg.find('release_model')
        i_exit = seg.find('退出以释放内存')
        self.assertGreaterEqual(i_release, 0, '闲置分支必须调用 release_model')
        self.assertGreaterEqual(i_exit, 0, '闲置分支必须有退进程逻辑')
        self.assertLess(i_release, i_exit,
                        '闲置时先释放模型（快），再考虑退进程（慢）')

    def test_api_exposes_state(self):
        source = (ROOT / 'controllers/app_actions.py').read_text(encoding='utf-8')
        self.assertIn('idle_release_seconds', source,
                      '状态快照要下发该字段，UI 才能显示')

    def test_ui_has_option(self):
        js = (ROOT / 'qt_web/web/js/pages/voice.js').read_text(encoding='utf-8')
        self.assertIn('asr-idle-release', js)
        self.assertIn('IDLE_RELEASE_OPTIONS', js)


class SwitchWithoutRestartTest(unittest.TestCase):
    """守门 3：切换引擎用 release_model（不杀进程），比重启快。"""

    def test_session_has_release_model(self):
        source = (ROOT / 'qt_web/voice_session.py').read_text(encoding='utf-8')
        self.assertIn('def release_model', source)

    def test_api_uses_release_model_for_switch(self):
        """切换引擎必须调 `release_model()`，不能调 `unload()`（杀进程）。

        ⚠️ 不能只断言「文件里有 release_model 字样」——
        把调用改回 `unload()` 时字样仍在别处（曾经因此假阳性）。
        必须定位到切换分支内，且断言该分支里**没有** `unload()` 调用。
        """
        source = (ROOT / 'controllers/app_actions.py').read_text(encoding='utf-8')
        idx = source.find("key in ('local_model', 'backend_engine')")
        self.assertGreaterEqual(idx, 0, '找不到切换分支')
        # 截到该分支结束（下一个 return 附近）
        seg = source[idx: idx + 1200]
        self.assertIn('release_model', seg,
                      '切换引擎/模型应卸载模型而不是杀掉整个进程')
        self.assertNotIn('.unload()', seg,
                         '切换分支里不能调 unload()（会杀进程，多花 0.7 秒）')

    def test_release_model_sends_command(self):
        body = _code('qt_web/voice_session.py', 'release_model')
        self.assertIn("'release'", body,
                      '必须给 worker 发 release 命令')
        self.assertNotIn('_discard()', body,
                         '不能用 _discard（会杀进程），要用 release')

    def test_worker_actually_calls_release(self):
        """worker 闲置分支必须**真的调用** `release_model()`。

        ⚠️ 同样不能只断言字样存在：把调用改成 `if False:` 包住后
        字样仍在，需要断言真的在被执行的分支里。
        """
        source = (ROOT / 'qt_web/voice_worker.py').read_text(encoding='utf-8')
        idx = source.find('idle_for = time.monotonic()')
        self.assertGreaterEqual(idx, 0)
        seg = source[idx: idx + 900]
        self.assertIn('pipeline.release_model()', seg,
                      '闲置分支必须真的调用 pipeline.release_model()')
        self.assertNotIn('if False', seg,
                         '不能把释放逻辑用 if False 关掉')

    def test_worker_handles_release(self):
        source = (ROOT / 'qt_web/voice_worker.py').read_text(encoding='utf-8')
        self.assertIn("== 'release'", source,
                      'worker 必须处理 release 命令')
        self.assertIn('pipeline.release_model()', source)


class MemoryBreakdownDocumentedTest(unittest.TestCase):
    """守门 4：把「298 MB 是模型、压不下去」这个结论固化下来。

    防止以后有人以为还能靠调参压缩内存而白费力气。
    """

    def test_docs_record_the_breakdown(self):
        text = (ROOT / 'KNOWLEDGE/perf-memory-tiers.md').read_text(encoding='utf-8') \
            if (ROOT / 'KNOWLEDGE/perf-memory-tiers.md').is_file() else ''
        self.assertTrue(text, '需要有文档记录内存分层与三档对比')
        self.assertIn('298', text, '要写明模型权重占用')
        self.assertIn('60', text, '要写明暖进程档占用')


if __name__ == '__main__':
    unittest.main()
