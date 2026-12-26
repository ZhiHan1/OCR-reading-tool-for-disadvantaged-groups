"""本批修复的守门测试（KB-PERF-038 ~ 042）。

覆盖 6 件事：
1. **SCAN_ATTRS 同名反义** → 拆成 `MODE_TO_ATTR`（api）/ `ATTR_TO_MODE`（main）
2. **热键清单 4 份** → 统一到 `qt_web/hotkeys.HOTKEY_KEYS` + `conflicts()`
3. **bridge 统一 20 s 超时** → 按动作给超时（慢动作 60 s，选择器 null）
4. **启动时同步枚举麦克风**（约 378 ms）→ 延后台 + 推 `asr-devices`
5. **TTS 音频缓存只按条数** → 增加字节上界 + 切本机合成时清空
6. **翻译服务每次翻译建 Timer 线程** → 一条常驻 watchdog
"""
import ast
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _read(*parts) -> str:
    return (ROOT.joinpath(*parts)).read_text(encoding='utf-8')


def _strip_comments(src: str) -> str:
    """去注释（本项目已 20 次因为注释命中而误判，结构断言必须先剥注释）。"""
    src = re.sub(r'/\*.*?\*/', '', src, flags=re.S)
    src = re.sub(r'//[^\n]*', '', src)
    return src


class ScanAttrsNamingTest(unittest.TestCase):
    """守门 1：两个反向映射不得再同名。"""

    def test_api_uses_mode_to_attr(self):
        src = _read('qt_web/api.py')
        self.assertIn('MODE_TO_ATTR', src)
        self.assertNotIn('SCAN_ATTRS = ', src,
                         '不得再定义名为 SCAN_ATTRS 的映射（与 main.py 同名反义）')

    def test_main_uses_attr_to_mode(self):
        src = _read('qt_web/main.py')
        self.assertIn('ATTR_TO_MODE', src)
        self.assertNotIn('SCAN_ATTRS = ', src)

    def test_maps_are_inverse(self):
        """两个映射必须互为逆映射（否则模式/属性会串）。"""
        from qt_web.api import MODE_TO_ATTR
        from qt_web.main import ATTR_TO_MODE

        for mode, attr in MODE_TO_ATTR.items():
            self.assertEqual(ATTR_TO_MODE.get(attr), mode,
                             f'{mode} -> {attr} 的逆映射不对')

    def test_main_has_no_self_import(self):
        """历史上 main.py 里 `from qt_web.main import ...` 自导入。

        ⚠ 必须用 AST 查真实 ImportFrom 节点：本次改动的**注释里**
        就写着「历史上写成 `from qt_web.main import ...` 自导入」，
        文本匹配会命中注释而误报（同类问题第 21 次）。
        """
        tree = ast.parse(_read('qt_web/main.py'))
        mods = [n.module for n in ast.walk(tree)
                if isinstance(n, ast.ImportFrom) and n.module]
        self.assertNotIn('qt_web.main', mods,
                         'main.py 不得自导入（直接用模块级常量即可）')


class HotkeySingleSourceTest(unittest.TestCase):
    """守门 2：热键清单与冲突校验只有一份。"""

    def test_hotkey_keys_defined(self):
        src = _read('qt_web/hotkeys.py')
        self.assertIn('HOTKEY_KEYS', src)
        self.assertIn('def conflicts(', src)

    def test_key_list_has_all_six(self):
        from qt_web.hotkeys import HOTKEY_KEYS

        self.assertEqual(len(HOTKEY_KEYS), 6)
        self.assertEqual(set(HOTKEY_KEYS), {
            'func1_trigger', 'func2_select', 'func2_read',
            'func3_toggle', 'func3_reselect', 'stop_speak',
        })

    def test_pages_do_not_duplicate_list(self):
        """main.py / api.py 不得再手写 6 键清单。"""
        for name in ('qt_web/main.py', 'qt_web/api.py', 'controllers/app_actions.py'):
            src = _read(name)
            self.assertNotIn(
                '"func1_trigger": self.config.get', src,
                f'{name} 仍手写 6 键字典，应改用 HOTKEY_KEYS')
            self.assertNotIn(
                'keys = ["func1_trigger"', src,
                f'{name} 仍手写键名列表')

    def test_conflicts_behaviour(self):
        from qt_web.hotkeys import conflicts

        mapping = {'func1_trigger': 'Ctrl+Shift+A', 'func2_read': 'mouse:x1'}
        self.assertEqual(conflicts(mapping, 'func2_select', 'ctrl+shift+a'),
                         'func1_trigger')
        self.assertEqual(conflicts(mapping, 'func2_select', 'ctrl+b'), '')
        # 鼠标键不参与冲突
        self.assertEqual(conflicts(mapping, 'func2_select', 'mouse:x1'), '')

    def test_safe_normalize_never_raises(self):
        from qt_web.hotkeys import safe_normalize

        self.assertEqual(safe_normalize(''), '')
        self.assertEqual(safe_normalize('!!!'), '!!!')
        self.assertEqual(safe_normalize('Control+A'), 'ctrl+a')


class BridgeTimeoutTest(unittest.TestCase):
    """守门 3：慢动作要有单独的超时。"""

    def _code(self) -> str:
        return _strip_comments(_read('qt_web/web/js/core/bridge.js'))

    def test_timeouts_table(self):
        code = self._code()
        self.assertIn('TIMEOUTS', code)
        self.assertIn('DEFAULT_TIMEOUT', code)

    def test_pickers_have_no_timeout(self):
        code = self._code()
        for action in ('pick_folder', 'pick_file', 'export_config'):
            self.assertRegex(code, r'%s:\s*null' % action,
                             f'{action} 必须不超时')

    def test_slow_actions_relaxed(self):
        code = self._code()
        for action in ('scan_model_folders', 'test_online_model',
                       'test_online_config', 'tts_export'):
            self.assertRegex(code, r'%s:\s*60000' % action,
                             f'{action} 需要 60 秒（20 秒会误判失败）')

    def test_opts_override_supported(self):
        code = self._code()
        self.assertIn('opts', code, 'call() 应支持 opts.timeout 覆盖')


class MicEnumerationTest(unittest.TestCase):
    """守门 4：麦克风枚举不得阻塞启动。"""

    def test_init_does_not_enumerate_sync(self):
        src = _read('qt_web/api.py')
        tree = ast.parse(src)
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name == '__init__':
                # 只看 WebApi.__init__（含 _model_scan_timer 的那一个）
                body = ast.unparse(node)
                if '_model_scan_timer' not in body:
                    continue
                self.assertNotIn('self._refresh_input_devices()', body,
                                 '启动时不得同步枚举麦克风（约 378 ms）')
                return
        self.fail('找不到 WebApi.__init__')

    def test_async_helper_exists(self):
        src = _read('qt_web/api.py')
        self.assertIn('_refresh_input_devices_async', src)
        self.assertIn("'asr-devices'", src,
                      '完成后必须推 asr-devices（前端已订阅该事件）')


class TtsCacheBoundTest(unittest.TestCase):
    """守门 5：TTS 音频缓存要有字节上界。"""

    def test_byte_limit_fields(self):
        src = _read('core/tts.py')
        self.assertIn('_cache_max_bytes', src)
        self.assertIn('_cache_bytes', src)

    def test_evicts_by_bytes(self):
        tree = ast.parse(_read('core/tts.py'))
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name == '_cache_put':
                code = ast.unparse(node)
                self.assertIn('_cache_max_bytes', code,
                              '淘汰循环必须同时看字节上界')
                return
        self.fail('找不到 _cache_put')

    def test_clear_on_local_backend(self):
        tree = ast.parse(_read('core/tts.py'))
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name == 'set_backend':
                code = ast.unparse(node)
                self.assertIn('_cache_clear', code,
                              '切到本机合成时应清空在线音频缓存')
                return
        self.fail('找不到 set_backend')


class TransWatchdogTest(unittest.TestCase):
    """守门 6：翻译服务用一条 watchdog，不再每句建 Timer。"""

    def test_no_threading_timer(self):
        """不得再每次翻译新建 Timer 线程。

        ⚠ 必须用 AST 查真实**调用**节点：本次改动的注释里就写着
        「每翻译一句就 `threading.Timer(...).start()`」，
        文本匹配会命中注释而误报（同类问题第 22 次）。
        """
        tree = ast.parse(_read('core/translation_service.py'))
        calls = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                fn = node.func
                if (isinstance(fn, ast.Attribute)
                        and isinstance(fn.value, ast.Name)
                        and fn.value.id == 'threading'
                        and fn.attr == 'Timer'):
                    calls.append(node.lineno)
        self.assertEqual(calls, [],
                         f'不得再新建 threading.Timer（行号：{calls}）')

    def test_watchdog_single(self):
        src = _read('core/translation_service.py')
        self.assertIn('_ensure_watchdog', src)
        self.assertIn('_watchdog_loop', src)
        self.assertIn('_idle_armed', src,
                      '需要显式 armed 标记，否则 release 后会被重复卸载')

    def test_armed_flags_transitions(self):
        src = _read('core/translation_service.py')
        # reset 时置 True，release 时置 False
        self.assertGreaterEqual(src.count('_idle_armed = True'), 1)
        self.assertGreaterEqual(src.count('_idle_armed = False'), 2)


if __name__ == '__main__':
    unittest.main()