"""配置加载输出的守门测试（KB-GOT-017）。

**用户反馈**：
> `[配置] 已加载配置文件: ...` 为什么会一直有这个提示？

**根因**：`Config._load_config()` 每次读盘都 `print` 一行，
而调用方在**高频路径**上反复调用：

1. `qt_web/voice_worker.py` **每 5 秒**调一次 `_idle_exit_seconds(reload=True)`
   → `reload_config()` → `_load_config()`。语音进程活着就一直刷。
2. `qt_web/voice_pipeline.py::prepare()` 每次点麦克风都 `reload_config()`。

「成功加载配置」是**正常状态**，不是事件。它和第 6 轮那个
「翻译未启用」刷屏是同一类错误（KB-GOT-016）：
**把内部正常流程当成用户可见输出**。

修法：降为 `logger.debug`，但要**保留失败路径的 print**
（配置读不出来是用户必须知道的真实异常）。
"""
import ast
import io
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent


def _config_manager_source() -> str:
    return (ROOT / 'core/config_manager.py').read_text(encoding='utf-8')


def _function_body(source: str, method: str) -> str:
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == method:
            body = [n for n in node.body
                    if not (isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)
                            and isinstance(n.value.value, str))]
            return '\n'.join(ast.unparse(n) for n in body)
    return ''


class SuccessLoadIsSilentTest(unittest.TestCase):
    """守门 1：**成功**加载配置不得输出。"""

    def test_success_path_has_no_print(self):
        body = _function_body(_config_manager_source(), '_load_config')
        self.assertTrue(body, '必须找到 _load_config')
        # 判据要精确到「print 调用」，不能用 assertNotIn('已加载', body)——
        # logger.debug 那行也含「已加载」，会误报（这条曾被反向验证抓到）。
        tree = ast.parse(_config_manager_source())
        for node in ast.walk(tree):
            if not (isinstance(node, ast.FunctionDef) and node.name == '_load_config'):
                continue
            for call in ast.walk(node):
                if not (isinstance(call, ast.Call)
                        and getattr(call.func, 'id', '') == 'print'):
                    continue
                printed = ast.unparse(call)
                self.assertNotIn('已加载配置文件', printed,
                                 f'成功加载配置不能 print，会每 5 秒刷屏: {printed}')
        self.assertIn('logger.debug', body,
                      '成功加载应走 logger.debug')

    def test_module_has_logger(self):
        source = _config_manager_source()
        self.assertIn('import logging', source)
        self.assertIn('logger = logging.getLogger', source)


class FailureStillVisibleTest(unittest.TestCase):
    """守门 2：失败路径的提示必须**保留 print**（真实异常要让用户看见）。

    这是反方向的坑：修刷屏时一刀切全换成 logger，
    用户就再也看不到「配置文件写坏了」这种关键错误。

    ⚠️ 判据必须精确到「print 调用」：只断言文案存在是不够的——
    把 print 换成 logger.debug 后文案还在，测试照样通过
    （反向验证抓到过这个假阳性）。
    """

    def _print_calls(self):
        tree = ast.parse(_config_manager_source())
        found = []
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name == '_load_config':
                for call in ast.walk(node):
                    if (isinstance(call, ast.Call)
                            and getattr(call.func, 'id', '') == 'print'):
                        found.append(ast.unparse(call))
        return found

    def test_missing_file_still_prints(self):
        self.assertTrue(any('配置文件不存在' in c for c in self._print_calls()),
                        '文件不存在必须用 print 让用户看见，不能降为 logger')

    def test_load_error_still_prints(self):
        self.assertTrue(any('加载配置文件失败' in c for c in self._print_calls()),
                        '加载失败必须用 print 让用户看见')

    def test_invalid_content_still_prints(self):
        self.assertTrue(any('配置文件内容无效' in c for c in self._print_calls()),
                        '内容无效必须用 print 让用户看见')

    def test_success_is_debug_not_print(self):
        """反方向确认：成功路径那条必须是 logger.debug。"""
        body = _function_body(_config_manager_source(), '_load_config')
        self.assertIn('logger.debug', body)
        self.assertFalse(any('已加载配置文件' in c for c in self._print_calls()),
                         '成功加载不能是 print')


class RepeatedReloadIsQuietTest(unittest.TestCase):
    """守门 3：真实跑一遍——反复 reload 不能产生任何输出。"""

    def test_repeated_reload_is_silent(self):
        from core import config_manager

        # 确保有全局实例，走「原地刷新」分支（voice_worker 的实际路径）
        config_manager.get_config()

        buf = io.StringIO()
        with redirect_stdout(buf):
            for _ in range(5):
                config_manager.reload_config()

        out = buf.getvalue()
        self.assertEqual(out, '',
                         f'反复 reload 不应有输出，实际: {out!r}')

    def test_new_instance_is_silent(self):
        """新建 Config 也不能输出（多处会 new）。"""
        from core.config_manager import Config

        buf = io.StringIO()
        with redirect_stdout(buf):
            Config()
        self.assertEqual(buf.getvalue(), '',
                         f'构造 Config 不应有输出，实际: {buf.getvalue()!r}')


class CallFrequencyTest(unittest.TestCase):
    """守门 4：确认调用方确实是高频的（文档性质，防止以后有人把 logger 改回 print）。"""

    def test_voice_worker_refreshes_periodically(self):
        """语音进程必须周期性热重载配置。

        **判据更新（KB-PERF-032）**：原实现每 5 秒调**两次**
        `_idle_exit_seconds(reload=True)` / `_idle_release_seconds(reload=True)`，
        各自把整份 YAML 读一遍；现在合并成 `_reload_idle_settings()`
        一次读取 + mtime 短路。所以不能再断言字面量 `reload=True`，
        要断言**新的热重载机制**仍然存在。
        """
        source = (ROOT / 'qt_web/voice_worker.py').read_text(encoding='utf-8')
        self.assertIn('IDLE_REFRESH_SECONDS', source)
        self.assertIn('_reload_idle_settings', source,
                      '语音进程每 IDLE_REFRESH_SECONDS 秒热重载配置')
        self.assertIn('reload_config', source,
                      '必须真的重新读盘（不是只读内存缓存）')

    def test_refresh_interval_is_seconds_not_minutes(self):
        """间隔是秒级：任何 print 在这里都会变成刷屏。"""
        from qt_web import voice_worker
        self.assertLessEqual(voice_worker.IDLE_REFRESH_SECONDS, 60,
                             '秒级刷新，输出必须静默')


if __name__ == '__main__':
    unittest.main()
