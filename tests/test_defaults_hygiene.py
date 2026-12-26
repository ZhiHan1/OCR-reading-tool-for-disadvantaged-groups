"""默认配置与「朗读测试」链路的守门测试（P1-a）。

**背景**：`defaults.yaml` 的 `tts.test_text` 曾经整行是 20 个字面 `?`
（第 1 行注释同样被 `?` 覆盖），链路是：

    defaults.yaml → 首次启动写入 config.yaml → api.py do_speak
      → settings.js 填进 #vs-test-text → 点「测试」→ core.tts.split_sentences

`split_sentences('?' * 20)` 返回 `[]`，一句都不排队，用户点了「测试」没有任何声音，
界面却显示成功。所以这行默认值必须守死：**可朗读的真文本**。

本文件守四条：
1. `defaults.yaml` 里没有占位符 `?` 连串、没有替换字符 `\\ufffd`，`test_text` 含中文；
2. `load_defaults()` 读出来的值同样可朗读（`split_sentences` 非空）；
3. 首次启动路径（`Config` 不存在 → `save()`）写出的 `config.yaml` 也是真文本；
4. `do_speak` 手动触发必须 `interrupt=True, dedup=False`，空文本要返回 `ok: false`。
"""
import io
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent

PLACEHOLDER = '?' * 20
CHINESE = '\u4e00-\u9fff'


def _has_chinese(text: str) -> bool:
    return any('\u4e00' <= ch <= '\u9fff' for ch in str(text))


class DefaultsFileTest(unittest.TestCase):
    """守门 1：配置文件本身必须是可朗读的真文本。"""

    def setUp(self):
        self.raw = (ROOT / 'defaults.yaml').read_bytes()
        self.text = self.raw.decode('utf-8')

    def test_first_line_is_readable_comment(self):
        """第 1 行曾经整行变成 `?`，必须仍是中文注释。"""
        first = self.text.split('\n')[0]
        self.assertTrue(first.startswith('#'), f'第 1 行应为注释行，实际: {first!r}')
        self.assertIn('默认配置', first, '第 1 行注释应说明该文件的用途')

    def test_no_placeholder_question_run(self):
        """整份默认配置里不该出现 `?` 占位符（含注释）。"""
        self.assertNotIn(PLACEHOLDER, self.text, '默认配置里残留了占位符 `?`')
        self.assertNotRegex(self.text, r'\?{3,}',
                            '默认配置里出现了 `?` 连串，说明编码/写入环节又破坏了文本')

    def test_no_replacement_char(self):
        self.assertNotIn('\ufffd', self.text, '默认配置里出现了替换字符 \\ufffd（编码损坏）')

    def test_test_text_is_real_sentence(self):
        import yaml

        value = yaml.safe_load(self.text)['tts']['test_text']
        self.assertIsInstance(value, str)
        self.assertNotIn('?', value, f'tts.test_text 不应含占位符，实际: {value!r}')
        self.assertNotIn('\ufffd', value, f'tts.test_text 编码损坏: {value!r}')
        self.assertTrue(_has_chinese(value), f'tts.test_text 应含中文，实际: {value!r}')


class LoadDefaultsTest(unittest.TestCase):
    """守门 2：经 `load_defaults()` 读出来的值能真的切出句子。"""

    def test_test_text_speakable(self):
        from core.config_manager import load_defaults
        from core.tts import split_sentences

        value = load_defaults()['tts']['test_text']
        self.assertNotIn('?', value, f'tts.test_text 不应含占位符，实际: {value!r}')
        self.assertNotIn('\ufffd', value, f'tts.test_text 编码损坏: {value!r}')
        self.assertTrue(_has_chinese(value), f'tts.test_text 应含中文，实际: {value!r}')
        self.assertTrue(split_sentences(value),
                        f'split_sentences({value!r}) 为空 —— 点「测试」会没声音')


class FirstRunWriteTest(unittest.TestCase):
    """守门 3：首次启动 `Config(...).save()`（qt_web/bootstrap.py:24-26）写出的值。"""

    def test_first_run_config_keeps_readable_test_text(self):
        from core.config_manager import Config
        from core.tts import split_sentences

        tmpdir = Path(tempfile.mkdtemp(prefix='p1a_defaults_'))
        self.addCleanup(shutil.rmtree, tmpdir, True)
        path = tmpdir / 'config.yaml'
        self.assertFalse(path.exists())

        # 首次启动会打印「配置文件不存在」「已保存配置文件」，测试里不刷屏
        with redirect_stdout(io.StringIO()):
            Config(str(path)).save()
        self.assertTrue(path.exists(), '首次启动应写出 config.yaml')

        with redirect_stdout(io.StringIO()):
            reloaded = Config(str(path))
        value = reloaded.get('tts', 'test_text')
        self.assertIsInstance(value, str)
        self.assertNotEqual(value, PLACEHOLDER, '写出的 config.yaml 仍是 `?` 占位符')
        self.assertNotIn('?', value, f'tts.test_text 不应含占位符，实际: {value!r}')
        self.assertNotIn('\ufffd', value, f'tts.test_text 编码损坏: {value!r}')
        self.assertTrue(_has_chinese(value), f'tts.test_text 应含中文，实际: {value!r}')
        self.assertTrue(split_sentences(value), '写出的 test_text 切不出句子')


class DoSpeakTest(unittest.TestCase):
    """守门 4：`api.do_speak` 的手动触发语义与失败反馈。"""

    def _api(self):
        """最小 WebApi：不建 QObject、不拉 GUI/WebEngine，只测 do_speak 的逻辑。"""
        from qt_web.api import WebApi

        api = WebApi.__new__(WebApi)      # object.__new__ 对 PySide6 子类不安全
        api.app = mock.Mock()
        api.app.tts_service = mock.Mock()
        return api

    def test_speak_uses_manual_mode(self):
        api = self._api()
        result = api.do_speak({'text': '你好，这是语音测试。'})
        api.app.tts_service.speak.assert_called_once_with(
            '你好，这是语音测试。', interrupt=True, dedup=False)
        self.assertEqual(result, {'ok': True})

    def test_empty_text_reports_error(self):
        api = self._api()
        for payload in ({'text': ''}, {'text': '   '}, {}):
            result = api.do_speak(payload)
            self.assertFalse(result.get('ok'), f'空文本不应返回 ok:true，实际: {result!r}')
            self.assertIn('error', result, '失败必须带 error，前端才能提示用户')
            self.assertIn('测试文本', result['error'])
        api.app.tts_service.speak.assert_not_called()

    def test_speak_failure_is_reported(self):
        api = self._api()
        api.app.tts_service.speak.side_effect = RuntimeError('SAPI 初始化失败')
        with redirect_stdout(io.StringIO()):
            result = api.do_speak({'text': '你好。'})
        self.assertFalse(result.get('ok'), f'朗读异常不应返回 ok:true，实际: {result!r}')
        self.assertIn('SAPI', result.get('error', ''))


if __name__ == '__main__':
    unittest.main()
