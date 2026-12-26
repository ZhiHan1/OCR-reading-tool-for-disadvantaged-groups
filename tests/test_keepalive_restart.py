"""语音会话「常驻模型被无谓重启」的回归测试（KB-ASR-014）。

**故障现象**（用户反馈）：
    在语音输入页勾选了「常驻（不退出）」后，模型仍会被重启，表现为
    「卡死 → 语音输入重启」。不确定是一次性的，也可能是长时间待机后发生。

**根因**（本条测试守住的三个缺陷）：

1. `handle_system_resume()` 在 `phase == 'idle'` 时**无条件** `_discard()`。
   只要收到一次 `WM_POWERBROADCAST` 唤醒/恢复消息，空闲中的语音进程就被杀掉，
   下次说话必须重新加载模型（11~14 秒）。**与「常驻」设置直接冲突。**

2. `VoicePipeline.emit()` 用 `self.session` 给每条消息盖当前会话号。
   而 `VoiceSession._receive_voice_event()` 对语音进程的**所有**事件统一
   `if msg.get('session') != self.session: return`。

   于是：用户在「识别中」阶段改选了模型（`switch_model` → `session += 1`，
   并按 KB-ASR-006 的纪律杀掉进程以释放内存），旧进程在退出前发出的
   `error` 消息带着**旧会话号**被全部丢弃 —— 前端永远收不到失败通知，
   只能等看门狗超时，界面上就是**卡死**。

3. 唤醒重连被推迟（录音中收到唤醒）后，`_reconnect_if_pending()` 在回到
   `idle` 时无条件 `_discard()`，同样无视「常驻」设置。

修复原则：**「常驻」的语义是「用户没让模型退出，就不要让模型退出」**，
因此重启语音进程必须由「是否需要重建音频设备表」这一真实理由驱动，
而不是由任何一次事件到来驱动。
"""
import ast
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _method_source(file_name: str, method: str) -> str:
    source = (ROOT / file_name).read_text(encoding='utf-8')
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == method:
            return ast.get_source_segment(source, node) or ''
    return ''


def _method_code_only(file_name: str, method: str) -> str:
    """只取方法里的**可执行代码**，剔除 docstring 与注释。

    断言「不许调用 _discard()」时必须用这个：本项目的注释会写明
    「不能调用 `_discard()`」这类反例说明，用原文匹配会误报。
    """
    source = (ROOT / file_name).read_text(encoding='utf-8')
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == method:
            body = [n for n in node.body
                    if not (isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)
                            and isinstance(n.value.value, str))]
            return '\n'.join(ast.unparse(n) for n in body)
    return ''


class KeepAliveNotRestartedTest(unittest.TestCase):
    """守门 1：空闲时的唤醒事件不得重启「常驻」的语音进程。"""

    def test_resume_does_not_discard_when_idle(self):
        code = _method_code_only('qt_web/voice_session.py', 'handle_system_resume')
        self.assertTrue(code, 'VoiceSession 必须有 handle_system_resume')
        self.assertNotIn(
            '_discard', code,
            '空闲唤醒时不能无条件 _discard()：会杀掉常驻模型，'
            '违背 asr.idle_exit_seconds=0 的「不退出」承诺（卡死/重启的直接来源）')

    def test_resume_reconnects_lazily(self):
        """空闲唤醒也不该完全不管：下一次开录音前重建设备表即可。"""
        code = _method_code_only('qt_web/voice_session.py', 'handle_system_resume')
        self.assertIn(
            '_needs_reconnect', code,
            '空闲唤醒应标记「下次开录音前需要重建音频设备」')

    def test_start_honours_pending_reconnect(self):
        """真正重建设备表的时机是「下一次开录音」，且只看标记，不看闲置设置。"""
        code = _method_code_only('qt_web/voice_session.py', 'start')
        self.assertIn(
            '_needs_reconnect', code,
            'start() 必须消费唤醒标记，在下一次开录音前重建音频设备表')
        self.assertNotIn(
            'idle_exit', code,
            '重建音频设备与「常驻/闲置退出」设置无关，不能在 start 里读 idle_exit 做条件')

    def test_deferred_reconnect_does_not_discard(self):
        code = _method_code_only('qt_web/voice_session.py', '_reconnect_if_pending')
        self.assertTrue(code, '必须有 _reconnect_if_pending')
        self.assertNotIn(
            '_discard', code,
            '补做重连同样不能杀进程，否则常驻模型在每次唤醒后都被重启')


class OrphanEventDeliveryTest(unittest.TestCase):
    """守门 2：语音进程已死时，它的最后一句话必须能送到前端。"""

    def test_error_from_dead_process_is_not_dropped(self):
        code = _method_code_only('qt_web/voice_session.py',
                                 '_receive_voice_event')
        self.assertTrue(code, '必须有可单测的事件分发函数')
        # 会话号过滤只能用于「同一进程内的串场保护」，
        # 不能把「进程已退出」的 error 一起丢掉。
        self.assertIn(
            'error', code,
            '分发函数必须单独处理 error')

    def test_no_global_session_filter_before_dispatch(self):
        """不能在分发前统一按 session 拦截 error。"""
        code = _method_code_only('qt_web/voice_session.py', '_read')
        self.assertIn('_receive_voice_event', code,
                      '_read 应把解析后的事件交给 _receive_voice_event 统一分发')
        self.assertNotIn(
            'session', code,
            "禁止在 _read 里统一按 `session` 拦截：会吞掉旧进程的 error，"
            "表现为「卡死」而非「报错」")


class SessionCounterDefenseTest(unittest.TestCase):
    """P1-3：VoiceSession 的会话号自增必须容忍历史遗留的 None。"""

    def test_close_tolerates_none_session(self):
        from unittest import mock

        from PySide6.QtCore import QCoreApplication

        app = QCoreApplication.instance()
        if app is None:
            QCoreApplication([])
        from qt_web.voice_session import VoiceSession

        with mock.patch('qt_web.voice_session.get_config'), \
                mock.patch('qt_web.voice_session.ModelRegistry'):
            voice = VoiceSession()
            voice.session = None
            voice.close()  # 不能抛 TypeError: unsupported operand type(s) for +=
            self.assertEqual(voice.session, 1)


if __name__ == '__main__':
    unittest.main()
