"""控制台输出纪律的守门测试（KB-GOT-016）。

**用户反馈**：
> [功能1控制器] 翻译未启用，每次扫描后台总是输出这个信息，这不对。
> 还有后台应该输出扫描出来的结果才对。
> 有翻译时，应该输出扫描出来的结果和翻译结果。

拆成三条可测的契约：

1. **内部决策过程不得用 print**：`_speak_or_translate` 的三条分支
   （翻译已启用 / 朗读开关关闭 / 翻译未启用）是每次触发都会走的判定，
   用 print 输出会让扫描模式下每帧刷一行，把真正的结果淹掉。
   必须是 `logger.debug`。

2. **扫描结果必须真有输出**：`_on_text` 过去打印
   `history.get_history_summary()`，输出的是「历史记录数量: 1/20」，
   不是识别到的文字。必须打印识别结果本身。

3. **有翻译时要输出译文**：译文只在 `TranslationManager` 产生，必须在那里打印。

历史背景：这三条对应同一类错误——**把内部状态当成用户可见的输出**。
"""
import ast
import inspect
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _function_body(path: str, name: str) -> str:
    """取函数体（不含 docstring），用于断言代码而非注释。"""
    source = (ROOT / path).read_text(encoding='utf-8')
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            body = [n for n in node.body
                    if not (isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)
                            and isinstance(n.value.value, str))]
            return '\n'.join(ast.unparse(n) for n in body)
    return ''


class DecisionLogTest(unittest.TestCase):
    """守门 1：决策过程用 logger.debug，不用 print。

    E（KB-PERF-044）之后，三条分支的决策收口到 `BaseController._speak`
    （`_speak_or_translate` 只委托），断言跟着搬过去。
    """

    def test_speak_has_no_print(self):
        body = _function_body('controllers/base_controller.py', '_speak')
        self.assertTrue(body, '必须找到 _speak')
        self.assertNotIn('print(', body,
                         '决策过程不能用 print：扫描模式下每帧都会刷'
                         '「翻译未启用，朗读原文」（用户反馈的原话）')

    def test_speak_uses_logger_debug(self):
        body = _function_body('controllers/base_controller.py', '_speak')
        self.assertIn('logger.debug', body,
                      '内部决策必须走 logger.debug，默认级别下不输出')

    def test_three_branches_all_debug(self):
        """三条分支都必须降级，只改一条等于没改。"""
        body = _function_body('controllers/base_controller.py', '_speak')
        self.assertEqual(body.count('logger.debug'), 3,
                         '「翻译已启用 / 朗读开关关闭 / 翻译未启用」三条分支都要 debug')

    def test_speak_or_translate_delegates(self):
        """手动触发的入口不得再自己写一套决策。"""
        body = _function_body('controllers/base_controller.py', '_speak_or_translate')
        self.assertIn('self._speak(', body,
                      'func1/func2 入口必须委托给统一朗读出口 _speak')
        self.assertNotIn('print(', body)

    def test_controller_has_logger(self):
        source = (ROOT / 'controllers/base_controller.py').read_text(encoding='utf-8')
        self.assertIn('import logging', source)
        self.assertIn('logger = logging.getLogger', source)


class ScanResultOutputTest(unittest.TestCase):
    """守门 2：扫描结果必须真的打印识别文字，且打印点在**真正生效的**实现里。

    历史：``ScanModeController._on_text`` 曾有一份「默认实现」，三个子类全都
    覆盖了它且从不调 ``super()``，所以那份代码从来没有执行过（KB-PERF-044 X 项
    于 2026-12-23 删除）。当时本测试断言的正是那份死代码 —— 测试是绿的，
    用户要的「扫描结果」却只在另外两个子类里真的打出来。
    现在改成两条契约：基类不得再长回默认实现；每个子类的实现里必须有输出。
    """

    def test_base_class_has_no_default_on_text(self):
        """基类不得再有 ``_on_text`` 默认实现（死代码会让守门测试指错地方）。"""
        from controllers.scan_mode_controller import ScanModeController

        self.assertFalse(
            "_on_text" in ScanModeController.__dict__,
            "基类 _on_text 没有任何调用点（子类全覆盖且不调 super），必须删除",
        )

    def test_every_scan_mode_implements_on_text(self):
        """三个子类都必须自己实现 ``_on_text``（基类没有默认实现了）。"""
        from controllers.func3_controller import Func3Controller
        from controllers.game_mode_controller import GameModeController
        from controllers.manga_controller import MangaController

        for cls in (Func3Controller, GameModeController, MangaController):
            self.assertIn("_on_text", cls.__dict__,
                          f"{cls.__name__} 必须自己实现 _on_text")

    def test_scan_result_is_printed_somewhere_alive(self):
        """``扫描结果`` 必须出现在真正会执行的代码里。

        func3 在 ``_speak_confirmed``（去重之后）打印，漫画/游戏在确认朗读的那一步打印。
        这条测试防止「把打印留在没人走的默认实现里」。
        """
        alive = [
            ('controllers/func3_controller.py', '_speak_confirmed'),
            ('controllers/game_mode_controller.py', '_speak_new'),
        ]
        found = [f for f, fn in alive
                 if '扫描结果' in _function_body(f, fn)]
        self.assertEqual(found, [f for f, _ in alive],
                         '扫描结果必须在真正执行的渲染函数里打印')

    def test_no_dead_on_text_prints_text(self):
        """基类里不得再出现打印「扫描结果」的死实现。"""
        source = (ROOT / 'controllers/scan_mode_controller.py').read_text(encoding='utf-8')
        self.assertNotIn('扫描结果', source,
                         '基类没有 _on_text 了，不应残留扫描结果的打印')

    def test_func3_prints_scan_result(self):
        body = _function_body('controllers/func3_controller.py', '_speak_confirmed')
        self.assertIn('扫描结果', body, '功能3 也必须输出扫描结果')

    def test_func3_prints_after_dedup(self):
        """必须在去重之后打印，否则慢字幕会被重复刷屏。"""
        body = _function_body('controllers/func3_controller.py', '_speak_confirmed')
        self.assertLess(body.find('should_skip'), body.find('扫描结果'),
                        '打印要放在去重判断之后')

    def test_game_mode_prints_scan_result(self):
        body = _function_body('controllers/game_mode_controller.py', '_speak_new')
        self.assertIn('扫描结果', body,
                      '游戏模式过去完全不输出扫描结果')

    def test_game_mode_prints_only_on_stable(self):
        """打字机逐字输出时不能每帧打印，只在确认朗读时打印。"""
        body = _function_body('controllers/game_mode_controller.py', '_on_text')
        self.assertNotIn('扫描结果', body,
                         '打字机每一帧都在变，打印必须放在 _speak_new（稳定后）')


class TranslationOutputTest(unittest.TestCase):
    """守门 3：有翻译时输出译文。"""

    def test_translation_manager_prints_result(self):
        """译文必须输出，且输出的是 `result` 变量本身。

        不能用 assertIn('result', body)——函数里到处都是 result，
        删掉那行打印也照样匹配得上（反向验证抓到过这个假阳性）。
        也不能硬比 f-string 原文：ast.unparse 会规范化引号。
        正确做法：找 print 调用，其任一参数是**引用了 result 的 f-string**。
        """
        source = (ROOT / 'controllers/translation_manager.py').read_text(encoding='utf-8')
        tree = ast.parse(source)
        found = False
        for node in ast.walk(tree):
            if not (isinstance(node, ast.FunctionDef)
                    and node.name == '_translate_and_queue'):
                continue
            for call in ast.walk(node):
                if not (isinstance(call, ast.Call)
                        and getattr(call.func, 'id', '') == 'print'):
                    continue
                for arg in call.args:
                    if not isinstance(arg, ast.JoinedStr):
                        continue
                    # f-string 里必须真的插值了 result
                    names = {n.id for n in ast.walk(arg) if isinstance(n, ast.Name)}
                    if 'result' in names:
                        found = True
        self.assertTrue(found,
                        '译文产生后必须打印，且要打印 result 本身')

    def test_no_print_for_disabled_decision(self):
        """「翻译未启用」是常态，不能每次扫描都刷一行。

        注意：同函数里其它 print（未知模式、停止朗读失败）是正确的——
        那是**真实异常**，该让用户看见。所以这里只针对「未启用」这一行，
        不能用「函数里有 print 就失败」这种粗判据。
        """
        source = (ROOT / 'controllers/translation_manager.py').read_text(encoding='utf-8')

        # 1) 「翻译未启用」必须以 logger.debug 形式出现
        self.assertIn('logger.debug("[自动翻译] %s 模式翻译未启用', source,
                      '翻译未启用的提示必须是 logger.debug')

        # 2) 不得存在打印该文案的 print
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, ast.Call) and getattr(node.func, 'id', '') == 'print':
                text = ast.unparse(node)
                self.assertNotIn('翻译未启用', text,
                                 f'「翻译未启用」不能用 print 输出: {text}')


class RuntimeBehaviorTest(unittest.TestCase):
    """真实跑一遍，确认默认日志级别下看不到决策噪声。"""

    def test_default_output_has_no_decision_noise(self):
        import io
        from contextlib import redirect_stdout
        from unittest import mock

        from controllers.base_controller import BaseController

        class Fake(BaseController):
            MODE = 'func1'
            LABEL = '功能1'

        controller = Fake(ocr_service=None, tts_service=mock.Mock(),
                          screenshot_service=None, config=mock.Mock())
        controller.config.get = lambda *a, **k: True
        controller.on_result = lambda *a, **k: False   # 翻译未接管

        buf = io.StringIO()
        with redirect_stdout(buf):
            controller._speak_or_translate('测试文字')

        out = buf.getvalue()
        self.assertNotIn('翻译未启用', out,
                         f'默认级别下不应输出决策噪声，实际输出: {out!r}')
        self.assertNotIn('朗读原文', out)


if __name__ == '__main__':
    unittest.main()
