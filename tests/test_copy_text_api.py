"""复制到剪贴板（P2）：`api.do_copy_text` 的回读校验与取消自动输入队列。

**背景**

1. 旧实现 `setText(text)` 后直接返回 `ok:true`：剪贴板被其他程序占用时
   Qt 不一定抛异常，内容其实没写进去，前端却提示「已复制识别结果」。
2. 复制成功后没有清掉 `CursorInput` 的待发送队列：语音自动输入稍后又把
   文字粘贴出去并恢复旧剪贴板，覆盖用户刚复制的内容。

守门约定：

- 正常写入并回读一致 → `ok:true`，且 `app.cursor_input.cancel_pending()` 被调用；
- 空文本 → `ok:false` 且不碰剪贴板；
- 回读不一致 → `ok:false`，error 提到剪贴板，且不取消自动输入队列；
- `app` 没有 `cursor_input` 属性时仍成功（不抛异常）；
- 换行 `\\r\\n` ↔ `\\n` 归一化后一致仍算成功（Windows 剪贴板会改写换行）。

运行：py -3.14 -m unittest tests.test_copy_text_api -v
"""
import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


class FakeClipboard:
    """替身剪贴板：setText 记录原文，text() 可模拟被占用时的回读结果。"""

    def __init__(self, readback=None):
        self.calls = []
        self.stored = ""
        self._readback = readback

    def setText(self, text):
        self.calls.append(text)
        self.stored = text

    def text(self):
        if self._readback is not None:
            return self._readback
        return self.stored


class DoCopyTextTest(unittest.TestCase):
    """`do_copy_text` 的返回契约。"""

    def _api(self, with_cursor=True, with_win_cursor=False):
        """最小 WebApi：不建 QObject、不拉 GUI/WebEngine。"""
        from qt_web.api import WebApi

        api = WebApi.__new__(WebApi)
        api.app = SimpleNamespace()
        if with_cursor:
            api.app.cursor_input = mock.Mock()
        if with_win_cursor:
            api.win = SimpleNamespace(cursor_input=mock.Mock())
        return api

    def test_success_writes_clipboard_and_cancels_pending(self):
        api = self._api()
        clip = FakeClipboard()
        with mock.patch("PySide6.QtGui.QGuiApplication.clipboard", return_value=clip):
            result = api.do_copy_text({"text": "你好，世界"})

        self.assertEqual(result, {"ok": True})
        self.assertEqual(clip.calls, ["你好，世界"], "setText 必须收到原文")
        api.app.cursor_input.cancel_pending.assert_called_once_with()

    def test_empty_text_rejected_without_touching_clipboard(self):
        api = self._api()
        for payload in ({"text": ""}, {"text": None}, {}):
            clip = FakeClipboard()
            with mock.patch("PySide6.QtGui.QGuiApplication.clipboard", return_value=clip):
                result = api.do_copy_text(payload)
            self.assertFalse(result.get("ok"), f"空文本不应返回 ok:true，实际: {result!r}")
            self.assertIn("error", result, "失败必须带 error，前端才能提示用户")
            self.assertEqual(clip.calls, [], "空文本不应调用 setText")
        api.app.cursor_input.cancel_pending.assert_not_called()

    def test_readback_mismatch_reports_clipboard_error(self):
        api = self._api()
        clip = FakeClipboard(readback="别的程序写入的内容")
        with mock.patch("PySide6.QtGui.QGuiApplication.clipboard", return_value=clip):
            result = api.do_copy_text({"text": "要复制的文字"})

        self.assertFalse(result.get("ok"), f"回读不一致不应返回 ok:true，实际: {result!r}")
        self.assertIn("剪贴板", result.get("error", ""), "错误文案应说明是剪贴板写入失败")
        api.app.cursor_input.cancel_pending.assert_not_called()

    def test_window_cursor_input_is_cancelled_in_real_wiring(self):
        """真实窗口里 cursor_input 挂在 self.win 上（WebMainWindow），不是 app。"""
        api = self._api(with_cursor=False, with_win_cursor=True)
        clip = FakeClipboard()
        with mock.patch("PySide6.QtGui.QGuiApplication.clipboard", return_value=clip):
            result = api.do_copy_text({"text": "真实窗口路径"})

        self.assertEqual(result, {"ok": True})
        api.win.cursor_input.cancel_pending.assert_called_once_with()

    def test_missing_cursor_input_still_succeeds(self):
        api = self._api(with_cursor=False)
        clip = FakeClipboard()
        with mock.patch("PySide6.QtGui.QGuiApplication.clipboard", return_value=clip):
            result = api.do_copy_text({"text": "没有 cursor_input 也不应炸"})

        self.assertEqual(result, {"ok": True})
        self.assertEqual(clip.calls, ["没有 cursor_input 也不应炸"])

    def test_crlf_readback_is_normalized(self):
        api = self._api(with_cursor=False)
        pairs = [
            ("第一行\n第二行", "第一行\r\n第二行"),   # 写入 \n，Windows 回读成 \r\n
            ("第一行\r\n第二行", "第一行\n第二行"),   # 写入 \r\n，回读成 \n
        ]
        for text, readback in pairs:
            clip = FakeClipboard(readback=readback)
            with mock.patch("PySide6.QtGui.QGuiApplication.clipboard", return_value=clip):
                result = api.do_copy_text({"text": text})
            self.assertEqual(
                result, {"ok": True},
                f"换行归一化后一致应算成功：text={text!r} readback={readback!r} -> {result!r}",
            )


if __name__ == "__main__":
    unittest.main()
