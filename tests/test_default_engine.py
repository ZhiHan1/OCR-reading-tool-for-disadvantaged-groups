"""SenseVoice 成为默认档后的回归保护（KB-ASR-018）。

**背景**：用户实测「SenseVoice 准确率明显高于 Paraformer」，
因此默认引擎从 `funasr` 改为 `sensevoice`（`defaults.yaml`）。

这个改动带来一个新的风险面：**默认档一旦不可用，语音输入整块失效**。

触发场景都很现实：
- 换机器 / 重装系统 → 模型目录不存在；
- 用户清理磁盘 → 删掉 240 MB 的模型；
- 没装 sherpa-onnx → import 失败；
- 网络环境无法下载 → 模型一直缺。

所以必须有**自动回退**，且回退要**说得清楚**
（用户选了 SenseVoice 却在跑 Paraformer，不能一声不吭）。

本测试守住四条：
1. 默认引擎是 sensevoice；
2. 模型缺失时回退到 Paraformer，而不是直接报错；
3. 回退必须明确告知（emit 提示，不能静默）；
4. 两个后端都不可用时，才抛出可操作的错误。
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


class DefaultEngineTest(unittest.TestCase):
    """守门 1：默认引擎必须是 SenseVoice。"""

    def test_defaults_yaml_uses_sensevoice(self):
        import yaml
        defaults = yaml.safe_load((ROOT / 'defaults.yaml').read_text(encoding='utf-8'))
        self.assertEqual(defaults['asr']['backend_engine'], 'sensevoice',
                         '用户实测 SenseVoice 更准，默认档应选它')

    def test_idle_exit_stays_user_configurable(self):
        """闲置退出时间**由用户决定**，产品不写死。

        SenseVoice 加载只要约 1.5 秒（Paraformer 13.9 秒），
        但这**不构成**替用户改默认值的理由：
        内存紧张的用户想要频繁释放，内存充裕的用户想要常驻，
        这是使用场景问题，只有用户自己知道。

        界面「闲置退出」下拉里有 1/2/5/10/30 分钟 + 「常驻（不退出）」六档，
        本测试守的就是「这个开关不能被默认值或代码焊死」。
        """
        import yaml
        from core.config_manager import validate_config

        defaults = yaml.safe_load((ROOT / 'defaults.yaml').read_text(encoding='utf-8'))
        # 默认值本身不固定，但必须是合法取值
        self.assertIn(defaults['asr']['idle_exit_seconds'], (0, 60, 120, 300, 600, 1800),
                      '默认值必须落在下拉的可选档位里')

        # 用户能改成任意合法值（含 0 = 常驻）
        data = yaml.safe_load((ROOT / 'defaults.yaml').read_text(encoding='utf-8'))
        for seconds in (0, 60, 120, 300, 600, 1800, 86400):
            data['asr']['idle_exit_seconds'] = seconds
            validate_config(data)
        data['asr']['idle_exit_seconds'] = -1
        with self.assertRaises(ValueError):
            validate_config(data)

    def test_ui_offers_keepalive_option(self):
        """界面必须保留「常驻（不退出）」这一档，不能因为默认不是它就删掉。"""
        js = (ROOT / 'qt_web/web/js/pages/voice.js').read_text(encoding='utf-8')
        self.assertIn('常驻', js, '界面必须提供「常驻（不退出）」选项')
        self.assertIn('idle_exit_seconds', js)

    def test_defaults_still_accepts_funasr(self):
        """默认值改了，但 funasr 仍必须是合法选项（不能删掉退路）。"""
        import yaml
        from core.config_manager import validate_config
        data = yaml.safe_load((ROOT / 'defaults.yaml').read_text(encoding='utf-8'))
        data['asr']['backend_engine'] = 'funasr'
        validate_config(data)   # 不应抛异常

    def test_invalid_engine_rejected(self):
        import yaml
        from core.config_manager import validate_config
        data = yaml.safe_load((ROOT / 'defaults.yaml').read_text(encoding='utf-8'))
        data['asr']['backend_engine'] = 'whisper'
        with self.assertRaises(ValueError):
            validate_config(data)


class FallbackTest(unittest.TestCase):
    """守门 2/3：模型缺失要回退，且必须明确告知。"""

    def _pipeline(self, load_ok=True):
        from qt_web.voice_pipeline import VoicePipeline
        pipeline = object.__new__(VoicePipeline)
        pipeline.sv = None
        pipeline._sv_key = None
        pipeline.backend = 'sensevoice'
        pipeline.events = []
        pipeline.emit = lambda kind, **data: pipeline.events.append((kind, data.get('text', '')))
        pipeline.asr = mock.Mock()
        pipeline.asr.config.get = lambda sec, key, default=None: {
            'sensevoice_path': '', 'sensevoice_language': 'auto',
            'sensevoice_itn': True, 'sensevoice_threads': 2,
        }.get(key, default)
        pipeline.asr._load_local_model = (
            lambda: object() if load_ok else None)
        pipeline.asr.load_error = lambda: '模型加载失败'
        return pipeline

    def test_missing_model_falls_back(self):
        from core import asr_sensevoice
        pipeline = self._pipeline()
        with mock.patch.object(asr_sensevoice, 'resolve_sources',
                               return_value={'ok': False, 'source': 'none',
                                             'reason': '缺少 tokens.txt'}):
            pipeline._prepare_sensevoice()

        self.assertEqual(pipeline.backend, 'funasr',
                         '模型缺失时应回退到 funasr')
        joined = ' '.join(t for _, t in pipeline.events)
        self.assertIn('Paraformer', joined, '回退后要告知用户实际用的引擎')

    def test_fallback_is_announced_not_silent(self):
        """不能静默降级：用户选了 SenseVoice 却跑 Paraformer 必须知道。"""
        from core import asr_sensevoice
        pipeline = self._pipeline()
        with mock.patch.object(asr_sensevoice, 'resolve_sources',
                               return_value={'ok': False, 'source': 'none',
                                             'reason': '缺少 model.onnx'}):
            pipeline._prepare_sensevoice()
        kinds = [k for k, _ in pipeline.events]
        self.assertIn('model', kinds,
                      '必须 emit model 事件说明当前实际引擎')
        text = ' '.join(t for k, t in pipeline.events if k == 'model')
        self.assertIn('回退', text,
                      '提示里要写明「回退」，让用户知道不是自己选的引擎')

    def test_fallback_reports_reason(self):
        """回退提示要带原因，用户才知道该修什么。"""
        from core import asr_sensevoice
        pipeline = self._pipeline()
        with mock.patch.object(asr_sensevoice, 'resolve_sources',
                               return_value={'ok': False, 'source': 'none',
                                             'reason': '缺少 silero_vad.onnx'}):
            pipeline._prepare_sensevoice()
        joined = ' '.join(t for _, t in pipeline.events)
        self.assertIn('silero_vad.onnx', joined,
                      '必须告诉用户缺哪个文件')

    def test_both_unavailable_raises_actionable_error(self):
        """Paraformer 也不可用时，才报错，且要给出解决办法。"""
        from core import asr_sensevoice
        pipeline = self._pipeline(load_ok=False)
        with mock.patch.object(asr_sensevoice, 'resolve_sources',
                               return_value={'ok': False, 'source': 'none',
                                             'reason': '缺少 tokens.txt'}):
            with self.assertRaises(RuntimeError) as ctx:
                pipeline._prepare_sensevoice()
        self.assertIn('download_sensevoice', str(ctx.exception),
                      '错误里要给恢复命令')

    def test_missing_package_falls_back(self):
        """未装 sherpa-onnx 也要回退，而不是直接失败。"""
        from core import asr_sensevoice
        pipeline = self._pipeline()
        with mock.patch.object(asr_sensevoice, 'resolve_sources',
                               return_value={'ok': True, 'source': 'local',
                                             'model': 'm', 'tokens': 't',
                                             'vad': 'v', 'precision': 'int8',
                                             'bytes': 1}), \
             mock.patch.object(asr_sensevoice, 'is_available', return_value=False):
            pipeline._prepare_sensevoice()
        self.assertEqual(pipeline.backend, 'funasr')
        joined = ' '.join(t for _, t in pipeline.events)
        self.assertIn('sherpa-onnx', joined, '要说明缺的是哪个包')

    def test_source_has_fallback_path(self):
        body = _method('qt_web/voice_pipeline.py', '_prepare_sensevoice')
        self.assertIn('_fallback_to_funasr', body,
                      '必须存在回退路径（KB-ASR-018）')

    def test_fallback_resets_state(self):
        """回退后不能残留 sensevoice 状态，否则下次判断会错。"""
        body = _method('qt_web/voice_pipeline.py', '_fallback_to_funasr')
        self.assertIn('self.sv = None', body)
        self.assertIn('_sv_key', body)


class ReadyPathStillWorksTest(unittest.TestCase):
    """守门 4：模型正常时仍走 SenseVoice，不受回退逻辑影响。"""

    def test_healthy_path_uses_sensevoice(self):
        from core import asr_sensevoice
        if not asr_sensevoice.resolve_sources(str(ROOT)).get('ok'):
            self.skipTest('本机没有 SenseVoice 模型')

        from qt_web.voice_pipeline import VoicePipeline
        pipeline = object.__new__(VoicePipeline)
        pipeline.sv = None
        pipeline._sv_key = None
        pipeline.backend = 'sensevoice'
        pipeline.events = []
        pipeline.emit = lambda kind, **data: pipeline.events.append((kind, data.get('text', '')))
        pipeline.asr = mock.Mock()
        pipeline.asr.config.get = lambda sec, key, default=None: {
            'sensevoice_path': '', 'sensevoice_language': 'auto',
            'sensevoice_itn': True, 'sensevoice_threads': 2,
        }.get(key, default)

        pipeline._prepare_sensevoice()
        self.assertIsNotNone(pipeline.sv, '模型可用时必须加载 SenseVoice')
        self.assertNotEqual(pipeline.backend, 'funasr', '不应触发回退')
        text = ' '.join(t for k, t in pipeline.events if k == 'model')
        self.assertIn('SenseVoice', text)
        self.assertNotIn('回退', text)


if __name__ == '__main__':
    unittest.main()
