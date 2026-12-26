"""语音输入页结果框「保选区 / 条件滚动 / 复制反馈」的静态结构守门（P2）。

背景（2026-12-23）：

1. `asr-result` 处理器过去整串重设 `output.value` 并无条件
   `output.scrollTop = output.scrollHeight`：编辑中收到新结果会丢光标/选区，
   用户往上翻看历史时又被强行拉到底。
2. 复制按钮失败时走 `output.select() + document.execCommand("copy")` 兜底：
   异步回调里已无用户手势，QWebEngine 下必然无效，却仍提示「已复制识别结果」。
3. `#asr-copy` 开关只写配置、不更新 `A.state.asr.copy_to_clipboard`；
   设置页「试听」不检查 `speak` 返回的 `ok:false`。
4. 改了 JS 必须 bump `index.html` 里 24 处 `?v=`。

这些行为在真实 QWebEngine 里由 `tools/probe_voice_result.py` 验证；
这里做便宜的静态守门，删掉关键行就会变红。

运行：py -3.14 -m unittest tests.test_voice_caret_copy -v
"""
import os
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

VOICE_JS = ROOT / "qt_web" / "web" / "js" / "pages" / "voice.js"
SETTINGS_JS = ROOT / "qt_web" / "web" / "js" / "pages" / "settings.js"
INDEX_HTML = ROOT / "qt_web" / "web" / "index.html"


def _block(src, pattern, label):
    match = re.search(pattern, src, re.S)
    if match is None:
        raise AssertionError(f"找不到{label}（正则: {pattern}）")
    return match.group(0)


class VoiceCaretProtectionTest(unittest.TestCase):
    """`asr-result` 追加文本时必须保住选区/光标与用户当前滚动位置。"""

    def setUp(self):
        self.src = VOICE_JS.read_text(encoding="utf-8")

    def _handler(self):
        return _block(
            self.src,
            r'A\.bridge\.on\("asr-result".*?\n      \}\);',
            " asr-result 处理块",
        )

    def test_records_and_restores_selection(self):
        body = self._handler()
        self.assertIn("document.activeElement === output", body,
                      "写入前必须判断结果框是否有焦点")
        self.assertIn("output.selectionStart", body, "写入前必须记录选区起点")
        self.assertIn("output.selectionEnd", body, "写入前必须记录选区终点")
        self.assertRegex(
            body,
            r"if\s*\(\s*focused\s*\)\s*\{[^}]*setSelectionRange\(\s*selStart\s*,\s*selEnd\s*\)",
            "有焦点时必须调用 setSelectionRange 恢复原选区/光标（不能踢到末尾）",
        )

    def test_scroll_only_follows_when_already_at_bottom(self):
        body = self._handler()
        self.assertIn("atBottom", body,
                      "必须先判断写入前是否已在底部（atBottom / 等价判断）")
        self.assertRegex(
            body,
            r"if\s*\(\s*atBottom\s*\)\s*\{[^}]*output\.scrollTop\s*=\s*output\.scrollHeight",
            "已在底部时才跟随滚到底",
        )
        self.assertRegex(
            body,
            r"else\s*\{[^}]*output\.scrollTop\s*=\s*prevTop",
            "不在底部时必须恢复写入前的 scrollTop，保持用户浏览位置",
        )

    def test_unconditional_scroll_removed(self):
        body = self._handler()
        # 去掉两处条件滚动语句后，处理块里不应再有一行独立的
        # `output.scrollTop = output.scrollHeight;` 直接跟在 value 赋值后面。
        stripped = body.replace("output.scrollTop = output.scrollHeight;", "", 1)
        self.assertNotRegex(
            stripped,
            r"output\.value\s*=[^\n]*\n\s*output\.scrollTop\s*=\s*output\.scrollHeight",
            "不能保留「重设 value 后无条件滚到底」的旧逻辑",
        )

    def test_last_raw_rule_preserved(self):
        body = self._handler()
        self.assertRegex(
            body,
            r"if\s*\(!editing\)\s*lastRaw\s*=",
            "编辑中不更新 lastRaw 的规则必须保留（KB-WEB-010）",
        )

    def test_edit_focus_does_not_scroll_or_change_selection(self):
        self.assertRegex(
            self.src,
            r"output\.focus\(\s*\{\s*preventScroll:\s*true\s*\}\s*\)",
            "setEditing 里 focus 必须带 preventScroll:true，避免切编辑时页面跳动",
        )
        # 允许出现带参数的 focus，但不能再有裸的 `output.focus()`。
        self.assertNotRegex(
            self.src,
            r"output\.focus\(\s*\)",
            "不应再出现裸 output.focus()（会触发滚动且可能改动选区）",
        )


class VoiceCopyFeedbackTest(unittest.TestCase):
    """复制结果：失败要如实提示，不再用 execCommand 假成功。"""

    def setUp(self):
        self.src = VOICE_JS.read_text(encoding="utf-8")

    def _handler(self):
        return _block(
            self.src,
            r'A\.on\(A\.qs\("#asr-copy-btn", root\), "click", function \(\) \{.*?\n      \}\);',
            " #asr-copy-btn 点击处理块",
        )

    def test_nearby_status_element_exists(self):
        self.assertIn('id="asr-copy-msg"', self.src,
                      "结果卡按钮行下方必须有近处反馈元素 #asr-copy-msg")
        self.assertRegex(
            self.src,
            r'<div[^>]*id="asr-copy-msg"[^>]*role="status"|<div[^>]*role="status"[^>]*id="asr-copy-msg"',
            "#asr-copy-msg 应带 role=status 供读屏播报",
        )
        self.assertIn('A.qs("#asr-copy-msg", root)', self.src)
        self.assertRegex(
            self.src,
            r"function\s+setCopyMsg\s*\(\s*text\s*,\s*ok\s*\)\s*\{[^}]*isConnected",
            "setCopyMsg 必须定义在 mount 里并检查 el.isConnected",
        )

    def test_empty_content_reports_instead_of_silent_return(self):
        body = self._handler()
        self.assertRegex(
            body,
            r"if\s*\(\s*!output\s*\|\|\s*!output\.value\s*\)\s*\{[^}]*setCopyMsg\(",
            "空内容必须给用户提示（不能静默 return）",
        )
        self.assertIn("没有可复制的识别结果", body)

    def test_copy_result_checks_ok_and_has_catch(self):
        body = self._handler()
        self.assertIn("res && res.ok", body, "成功/失败必须按 res.ok 分支")
        self.assertIn(".catch(", body, "bridge.call 必须有 .catch 处理超时/异常")
        self.assertIn("未知原因", body, "后端失败且没带 error 时要有兜底文案")
        self.assertRegex(
            body,
            r"setCopyMsg\(\s*\"已复制识别结果\"\s*,\s*true\s*\)",
            "成功时必须用成功色提示 setCopyMsg(\"已复制识别结果\", true)",
        )
        self.assertRegex(
            body,
            r"setCopyMsg\(\s*\"❌ 复制失败：\"\s*\+",
            "失败时必须显示 ❌ 复制失败：原因",
        )

    def test_no_exec_command_fake_success_fallback(self):
        self.assertNotIn("execCommand", self.src,
                         "必须删除 document.execCommand 兜底（异步回调无用户手势，必然无效）")
        self.assertNotRegex(self.src, r"output\.select\(\s*\)",
                            "不应再用 output.select() 作为复制兜底")

    def test_clear_button_clears_copy_message(self):
        body = _block(
            self.src,
            r'A\.on\(A\.qs\("#asr-clear-btn", root\), "click", function \(\) \{.*?\n      \}\);',
            " #asr-clear-btn 点击处理块",
        )
        self.assertIn("setCopyMsg(", body,
                      "清空结果后应同步清掉 #asr-copy-msg 的旧文案")

    def test_copy_switch_writes_back_state(self):
        body = _block(
            self.src,
            r'A\.on\(A\.qs\("#asr-copy", root\), "switchchange", function \(e\) \{.*?\n       \}\);',
            " #asr-copy switchchange 处理块",
        )
        self.assertIn("A.state.asr.copy_to_clipboard = e.detail.on", body,
                      "切换开关后必须回写 A.state.asr.copy_to_clipboard")


class SettingsSpeakFeedbackTest(unittest.TestCase):
    """设置页「试听」：speak 返回 ok:false 或异常时必须提示失败。"""

    def test_speak_failure_is_reported(self):
        src = SETTINGS_JS.read_text(encoding="utf-8")
        body = _block(
            src,
            r'A\.on\(A\.qs\("#vs-test-btn", root\), "click", function \(\) \{.*?\n    \}\);',
            " #vs-test-btn 点击处理块",
        )
        self.assertRegex(body, r"res\s*&&\s*res\.ok\s*===\s*false",
                         "必须判断 speak 返回的 ok:false")
        self.assertIn(".catch(", body, "必须处理 bridge.call 超时/异常")
        self.assertIn("试听失败", body, "失败提示应写明「试听失败」")


class AssetVersionP2Test(unittest.TestCase):
    """改 JS 后 24 处 ?v= 必须全部是 P2 的新版本号。"""

    def test_index_has_24_p2_versions(self):
        html = INDEX_HTML.read_text(encoding="utf-8")
        hits = re.findall(r"\?v=20261223b\b", html)
        self.assertEqual(len(hits), 24,
                         f"index.html 应有 24 处 ?v=20261223b，实际 {len(hits)}")
        versions = re.findall(r"\?v=([0-9a-z]+)", html)
        self.assertEqual(len(versions), 24, f"应有 24 处 ?v=，实际 {len(versions)}")
        self.assertEqual(set(versions), {"20261223b"},
                         f"存在其他版本值: {sorted(set(versions))}")


if __name__ == "__main__":
    unittest.main()
