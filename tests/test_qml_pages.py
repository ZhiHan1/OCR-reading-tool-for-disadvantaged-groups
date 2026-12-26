"""P3a/P3b 守门测试：老 Web UI 的页面已迁到 ``qt_qml``。

不启动窗口（只用静态断言 + 复用动作白名单），覆盖六类：

1. 页面文件存在，且都在 ``Main.qml`` 里被实例化；
2. 文件里 ``callAction("x")`` / ``api.call("x")`` 的动作名都在
   ``AppActions.ACTION_NAMES``（多行写法也要被扫到）；
3. 关键事件名已接线：``TranslatePage`` 含 ``translate-result``，
   ``TtsPage`` 含 ``tts-progress`` 与 ``tts-export-done``，
   ``VoicePage`` 含 ``asr-state`` 与 ``asr-result``；
4. 不出现「原型」字样（正式界面不得残留原型阶段文案）；
5. 语言表与 ``qt_web/web/js/ui/components.js`` 的 LANGS 一致（防止两份表漂移）；
6. 悬浮窗链路：``VoiceFloat.qml`` 是置顶无边框 Window，``shell.py`` 会推
   ``voice-float``（``show_voice_float`` / ``hide_voice_float``）；
7. P3c-1 设置页签：三个 ``Settings*Tab.qml`` 由 ``ThemePage.qml`` 实例化，
   数值写入 300 ms 防抖、写失败落页内、热键录制起止成对；
8. P3c-2a 翻译 / 识别页签：扫描用返回值刷新、在线测试事件接线、四个识别键齐全；
9. P3c-2b 个人词库页签：保存/导入是两个动作、payload 回灌文本域与候选、候选传 right。

运行：py -3.14 -m unittest tests.test_qml_pages -v
"""
import ast
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
QML_DIR = ROOT / "qt_qml" / "qml"
MAIN_QML = QML_DIR / "Main.qml"
SHELL_PY = ROOT / "qt_qml" / "shell.py"
COMPONENTS_JS = ROOT / "qt_web" / "web" / "js" / "ui" / "components.js"

#: P3a 迁入的三页：文件名 → Main.qml 里的实例化类型名
PAGES = {
    "TranslatePage.qml": "TranslatePage",
    "TtsPage.qml": "TtsPage",
    "AboutPage.qml": "AboutPage",
}

#: P3b 迁入的语音输入页与悬浮麦克风窗
VOICE_PAGES = {
    "VoicePage.qml": "VoicePage",
    "VoiceFloat.qml": "VoiceFloat",
}

#: P3b 语音页真正用到的动作（与 ``tests/test_actions_parity.py`` 的
#: ``EXPECTED_QML_ACTIONS`` 同源，改一处必须两处一起改）
VOICE_ACTIONS = {
    "asr_start", "asr_stop", "asr_state", "asr_load_model",
    "asr_devices", "hotwords_learn", "set_config", "copy_text",
}

#: P3c-1 迁入的三个设置页签。它们实例化在 ``ThemePage.qml`` 里
#: （设置是单页多页签，不进 Main.qml 的页面栈）。
SETTINGS_TABS = {
    "SettingsFuncTab.qml": "SettingsFuncTab",
    "SettingsVoiceTab.qml": "SettingsVoiceTab",
    "SettingsHotkeyTab.qml": "SettingsHotkeyTab",
    "SettingsTransTab.qml": "SettingsTransTab",
    "SettingsRecogTab.qml": "SettingsRecogTab",
    "SettingsHotwordTab.qml": "SettingsHotwordTab",
}
THEME_PAGE_QML = QML_DIR / "ThemePage.qml"

#: 各设置页签真正用到的动作（集合变化必须同步，防止悄悄扩面）
SETTINGS_TAB_ACTIONS = {
    "SettingsFuncTab.qml": {"set_mode_enabled", "set_config", "set_config_nested"},
    "SettingsVoiceTab.qml": {"set_config", "speak"},
    "SettingsHotkeyTab.qml": {
        "hotkey_capture_start", "hotkey_capture_end", "set_hotkey", "reset_hotkeys",
    },
    "SettingsTransTab.qml": {
        "scan_model_folders", "open_model_folder", "pick_file", "add_local_model",
        "enable_local_model", "disable_local_model", "enable_online_model",
        "remove_online_model", "add_online_model", "test_online_model",
        "test_online_config", "copy_text", "set_config",
    },
    "SettingsRecogTab.qml": {"set_config"},
    "SettingsHotwordTab.qml": {
        "hotwords", "hotwords_save", "hotwords_add", "hotwords_export",
        "hotwords_accept", "hotwords_dismiss",
    },
}

#: 与 ``tests/test_actions_parity.py`` 同一组正则（``\s`` 含换行，
#: 因此 ``api.call(\n  "x"`` 这种多行写法同样会被扫到）。
CALL_PATTERNS = (
    re.compile(r'callAction\(\s*"([A-Za-z0-9_]+)"'),
    re.compile(r'api\.call\(\s*"([A-Za-z0-9_]+)"'),
)

#: components.js:415 的 LANGS（显示名），逐字对齐
LANG_NAMES = ("自动检测", "英语", "中文", "日语", "韩语", "法语", "德语", "西班牙语", "俄语")


def _read(path):
    return path.read_text(encoding="utf-8")


def _read_code(path):
    """读 QML 源码并去掉注释（块注释 + 行注释，字符串内的 ``//`` 保留）。

    守门断言若直接对全文做正则，文件头注释里的示例写法
    （如 ``set_config{section:"recognition", ...}``）会把断言「喂饱」，
    真代码改错也测不出来——P3c-2a 反向验证第 ② 组就踩到过。
    """
    text = _read(path)
    out = []
    i, n = 0, len(text)
    in_str = None
    while i < n:
        ch = text[i]
        if in_str is not None:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 2
                continue
            if ch == in_str:
                in_str = None
            i += 1
            continue
        if ch in ('"', "'"):
            in_str = ch
            out.append(ch)
            i += 1
            continue
        if text.startswith("/*", i):
            end = text.find("*/", i + 2)
            if end == -1:
                break
            out.append("\n" * text.count("\n", i, end + 2))
            i = end + 2
            continue
        if text.startswith("//", i):
            end = text.find("\n", i)
            if end == -1:
                break
            i = end
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _function_code(path, name):
    """取 Python 文件里某个函数/方法的可执行代码（AST unparse，剔除 docstring）。"""
    source = _read(path)
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            body = [n for n in node.body
                    if not (isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)
                            and isinstance(n.value.value, str))]
            return "\n".join(ast.unparse(n) for n in body)
    return ""


class PageFileTest(unittest.TestCase):
    """守门 1：页面文件存在，且都在 Main.qml 里被实例化。"""

    def test_pages_exist(self):
        for name in PAGES:
            path = QML_DIR / name
            self.assertTrue(path.is_file(), f"缺少 {path}")
            self.assertGreater(len(_read(path)), 1500, f"{name} 内容过短，疑似空壳")

    def test_voice_pages_exist(self):
        for name in VOICE_PAGES:
            path = QML_DIR / name
            self.assertTrue(path.is_file(), f"缺少 {path}")
            self.assertGreater(len(_read(path)), 1200, f"{name} 内容过短，疑似空壳")

    def test_settings_tabs_exist(self):
        for name in SETTINGS_TABS:
            path = QML_DIR / name
            self.assertTrue(path.is_file(), f"缺少 {path}")
            self.assertGreater(len(_read(path)), 1500, f"{name} 内容过短，疑似空壳")

    def test_settings_tabs_are_instantiated_in_theme_page(self):
        """三个页签由 ThemePage.qml 实例化；主题页签的页签行必须还在。"""
        text = _read(THEME_PAGE_QML)
        for name, type_name in SETTINGS_TABS.items():
            self.assertRegex(text, r"\b%s\s*\{" % type_name,
                             f"ThemePage.qml 里没有实例化 {type_name}（{name}）")
        for key in ("func", "voice", "hotkey", "trans", "recog", "hotwords", "theme"):
            self.assertIn('key: "%s"' % key, text, f"页签 {key} 被删掉了")
        self.assertIn('property string tab: "func"', text, "设置页默认页签应为功能设置")

    def test_pages_are_instantiated_in_main(self):
        main = _read(MAIN_QML)
        for name, type_name in PAGES.items():
            pattern = r"\b%s\s*\{" % type_name
            self.assertRegex(main, pattern, f"Main.qml 里没有实例化 {type_name}（{name}）")
        for name, type_name in VOICE_PAGES.items():
            pattern = r"\b%s\s*\{" % type_name
            self.assertRegex(main, pattern, f"Main.qml 里没有实例化 {type_name}（{name}）")

    def test_no_placeholder_left_in_main(self):
        """六个页面全部有真实实现，占位文案必须彻底移除。"""
        main = _read(MAIN_QML)
        self.assertNotIn("该页面将在后续版本迁移至新界面", main)
        self.assertRegex(main, r'win\.page\s*===\s*"voice_input"')
        self.assertNotIn('win.page !== "home" && win.page !== "settings"', main)


class PageActionTest(unittest.TestCase):
    """守门 2：页面里写的动作名必须在动作白名单内。"""

    def test_called_actions_are_whitelisted(self):
        from controllers.app_actions import AppActions

        allowed = set(AppActions.ACTION_NAMES)
        bad = []
        used = {}
        for name in list(PAGES) + list(VOICE_PAGES) + list(SETTINGS_TABS) + ["ConfigBar.qml"]:
            text = _read(QML_DIR / name)
            found = set()
            for pattern in CALL_PATTERNS:
                found.update(pattern.findall(text))
            used[name] = found
            bad.extend(f"{name}: {a}" for a in sorted(found) if a not in allowed)
        self.assertEqual(bad, [], "页面调用了不存在的动作: " + ", ".join(bad))

    def test_settings_tabs_use_expected_actions(self):
        """三个页签必须真的接上后端（防止把调用改成本地假成功）。"""
        for name, expected in SETTINGS_TAB_ACTIONS.items():
            text = _read(QML_DIR / name)
            found = set()
            for pattern in CALL_PATTERNS:
                found.update(pattern.findall(text))
            self.assertEqual(found, expected, f"{name} 的动作集合与预期不符")

    def test_voice_page_uses_the_p3b_action_set(self):
        """语音输入页必须真的接上后端（防止把调用改成本地假成功）。"""
        used = set()
        for name in VOICE_PAGES:
            text = _read(QML_DIR / name)
            for pattern in CALL_PATTERNS:
                used.update(pattern.findall(text))
        self.assertEqual(used, VOICE_ACTIONS, "P3b 语音页/悬浮窗的动作集合与预期不符")

    def test_new_pages_use_the_p3a_action_set(self):
        """三页必须真的接上后端（防止把调用改成本地假成功）。"""
        expected = {
            "translate", "speak",
            "tts_preview", "tts_export", "stop_speak",
            "pick_folder", "open_folder",
        }
        used = set()
        for name in PAGES:
            text = _read(QML_DIR / name)
            for pattern in CALL_PATTERNS:
                used.update(pattern.findall(text))
        self.assertEqual(used, expected, "P3a 三页的动作集合与预期不符")

    def test_multiline_call_is_scanned(self):
        """多行写法（``api.call(`` 换行后才是动作名）同样会被扫到。

        直接对正则做一次正反例，避免「扫描只匹配单行 → 漏扫」的假绿。
        """
        multi = 'var r = api.call(\n    "tts_export", { text: t })\n'
        self.assertEqual(CALL_PATTERNS[1].findall(multi), ["tts_export"])
        one = 'callAction("speak", { text: t })\n'
        self.assertEqual(CALL_PATTERNS[0].findall(one), ["speak"])


class PageEventWiringTest(unittest.TestCase):
    """守门 3：异步事件必须接上（译文 / 导出进度 / 导出结果都只有事件一条路）。"""

    def test_translate_page_handles_translate_result(self):
        text = _read(QML_DIR / "TranslatePage.qml")
        # 必须是真的比较（而不是注释里提了一嘴），回退成别的名字就要红
        self.assertRegex(text, r'msg\.type\s*[!=]==\s*"translate-result"',
                         "TranslatePage 没有处理 translate-result 事件")
        self.assertIn('callAction("translate"', text)
        self.assertIn("pending", text, "TranslatePage 丢了 {ok,pending} 的等待语义")

    def test_tts_page_handles_progress_and_done(self):
        text = _read(QML_DIR / "TtsPage.qml")
        self.assertRegex(text, r'msg\.type\s*===\s*"tts-progress"',
                         "TtsPage 没有处理 tts-progress 进度事件")
        self.assertRegex(text, r'msg\.type\s*!==\s*"tts-export-done"',
                         "TtsPage 没有处理 tts-export-done 收尾事件")
        self.assertIn("exporting", text, "TtsPage 缺少导出中互斥标记")

    def test_about_page_matches_web_copy(self):
        text = _read(QML_DIR / "AboutPage.qml")
        for snippet in ("OCR 文字朗读工具", "版本 2.0 · 模块化架构 · 本地识别 · 文字朗读",
                        "© 2024 OCR 朗读工具", "朗读模式", "智能处理", "效率工具", "技术架构"):
            self.assertIn(snippet, text, f"AboutPage 缺少 about.js 的文案：{snippet}")

    def test_voice_page_handles_asr_events(self):
        text = _read(QML_DIR / "VoicePage.qml")
        # 必须是真比较（而不是注释里提了一嘴），回退成别的名字就要红
        self.assertRegex(text, r'msg\.type\s*[!=]==\s*"asr-state"',
                         "VoicePage 没有处理 asr-state 事件")
        self.assertRegex(text, r'msg\.type\s*[!=]==\s*"asr-result"',
                         "VoicePage 没有处理 asr-result 事件")
        # asr-result 是「追加」语义（旧 UI 是 text + "\n"）
        self.assertRegex(text, r'\+\s*"\\n"\s*\+',
                         "VoicePage 的识别结果不是追加语义")
        # 悬浮窗卡住时可接管的状态文字（voice.js:544）
        self.assertIn("悬浮窗任务进行中 · 按住此按钮可接管", text)
        # P0-2：自动输入投递结果（cursor_input._report 推送的 asr-delivery）
        code = _read_code(QML_DIR / "VoicePage.qml")
        self.assertRegex(code, r'msg\.type\s*[!=]==\s*"asr-delivery"',
                         "VoicePage 没有处理 asr-delivery 事件")
        self.assertIn("applyDelivery", code)
        self.assertRegex(code, r'page\.applyDelivery\s*\(\s*msg\s*\)',
                         "VoicePage 收到 asr-delivery 后没有调用 applyDelivery")
        self.assertIn("deliveryMsg", code)

    def test_voice_page_surfaces_auto_input_guidance(self):
        """P0-3：自动输入收紧后，必须在页内提示「先在目标应用点好光标」。"""
        code = _read_code(QML_DIR / "VoicePage.qml")
        self.assertIn("function beginDeliveryHint()", code)
        self.assertGreaterEqual(
            code.count("page.beginDeliveryHint()"), 2,
            "开始录音的两条路径（modeStart / startHold）都必须给出自动输入引导",
        )
        self.assertIn("目标应用", code)
        self.assertIn("输入光标", code)
        self.assertRegex(code, r'page\.statusKind\s*===\s*"warn"',
                         "VoicePage 状态栏没有 warning 配色分支")

    def test_voice_float_handles_asr_delivery(self):
        """P0-2：悬浮窗在非录音中也要提示自动输入失败原因。"""
        code = _read_code(QML_DIR / "VoiceFloat.qml")
        self.assertRegex(code, r'msg\.type\s*[!=]==\s*"asr-delivery"',
                         "VoiceFloat 没有处理 asr-delivery 事件")
        self.assertIn("shortDeliveryHint", code)
        self.assertRegex(code, r'root\.hint\s*=\s*root\.shortDeliveryHint\s*\(\s*msg\.text\s*\)',
                         "悬浮窗收到失败投递后没有写入短提示")
        self.assertIn("先点输入光标", code)

    def test_voice_float_uses_anchor_screen_for_multiscreen(self):
        """P2-1：悬浮窗按主窗口所在屏幕定位，而不是写死主屏。"""
        code = _read_code(QML_DIR / "VoiceFloat.qml")
        self.assertIn("anchorScreen", code)
        self.assertRegex(code, r'var\s+scr\s*=\s*anchorScreen\s*\|\|\s*root\.screen',
                         "placeNearCorner 必须优先用传入的主窗所在屏幕")
        self.assertIn("desktopAvailableWidth", code)
        self.assertIn("virtualX", code)
        main_code = _read_code(MAIN_QML)
        self.assertIn("anchorScreen: win.screen", main_code)

    def test_voice_float_is_a_topmost_window(self):
        text = _read(QML_DIR / "VoiceFloat.qml")
        self.assertRegex(text, r'\bWindow\s*\{', "VoiceFloat.qml 的根节点必须是 Window")
        self.assertIn("objectName: \"voiceFloat\"", text)
        for flag in ("Qt.Tool", "Qt.FramelessWindowHint",
                     "Qt.WindowStaysOnTopHint", "Qt.WindowDoesNotAcceptFocus"):
            self.assertIn(flag, text, f"VoiceFloat 缺少窗口标志 {flag}")
        self.assertIn('color: "transparent"', text)
        self.assertIn("asr_start", text)
        self.assertIn("asr_stop", text)

    def test_shell_pushes_voice_float_event(self):
        """shell 必须把开关意图推给 QML（否则开关只改标志，悬浮窗不动）。"""
        text = SHELL_PY.read_text(encoding="utf-8")
        self.assertIn('"voice-float"', text)
        self.assertRegex(text, r'"visible"\s*:\s*True', "show_voice_float 没推 visible:True")
        self.assertRegex(text, r'"visible"\s*:\s*False', "hide_voice_float 没推 visible:False")
        self.assertIn("_notify_voice_float", text, "启动时没有按配置推送悬浮窗可见性")

    def test_voice_float_is_independent_and_has_transparent_background(self):
        """悬浮窗必须是独立顶层窗口（不随主窗最小化隐藏），背景保持老版透明。"""
        code = _read_code(QML_DIR / "VoiceFloat.qml")
        self.assertRegex(code, r"transientParent\s*:\s*null",
                         "VoiceFloat 必须清空 transientParent（否则主窗最小化会隐藏所属窗口）")
        # 老版 QWidget 悬浮窗的卡片底色没画出来：只显示圆形按钮 + 文字，透明背景
        card_match = re.search(r"id:\s*card\b.*?\n\s*\}", code, re.S)
        self.assertIsNotNone(card_match, "找不到悬浮窗 card 底板")
        card_block = card_match.group(0)
        self.assertRegex(card_block, r'color\s*:\s*"transparent"',
                         "悬浮窗卡片底板必须透明（不能是深色/黑色底）")
        self.assertIn("border.width: 0", card_block, "透明底板不需要卡片描边")
        self.assertNotIn("Qt.rgba(0.137", code, "残留了深色卡片填充色")
        # 斜线空隙不能用透明卡片色去盖，必须擦除透出圆形底座
        self.assertIn('globalCompositeOperation = "destination-out"', code,
                      "待机斜线空隙没有用 destination-out 擦除")
        self.assertNotIn("ctx.strokeStyle = card.color", code,
                         "不能再用 card.color 当斜线擦除色（卡片已透明）")

    def test_voice_float_is_compact_and_has_waveform_glyph(self):
        """悬浮窗尺寸回到老版 88×100，并接回真实电平波动（asr-level + 33 ms 计时器）。"""
        raw = _read(QML_DIR / "VoiceFloat.qml")
        self.assertRegex(raw, r"\bwidth:\s*88\b", "VoiceFloat 窗口宽度未回到老版 88")
        self.assertRegex(raw, r"\bheight:\s*100\b", "VoiceFloat 窗口高度未回到老版 100")
        code = _read_code(QML_DIR / "VoiceFloat.qml")
        for needle in ("Canvas {", 'objectName: "voiceFloatGlyph"', "Timer {",
                       "interval: 33", "levelHistory", "tickGlyph", "paintGlyph",
                       "Theme.accent"):
            self.assertIn(needle, code, f"VoiceFloat 缺少波形绘制/动画要素：{needle}")
        self.assertRegex(code, r'msg\.type\s*[!=]==\s*"asr-level"',
                         "VoiceFloat 没有处理 asr-level 事件")
        self.assertIn("root.setLevel(msg.value)", code,
                      "VoiceFloat 收到 asr-level 后没有写入目标电平")
        self.assertRegex(code, r'waveformActive\s*:\s*phase\s*===\s*"recording"',
                         "录音阶段必须不限定来源地显示波形")
        for phase in ("starting", "stopping", "recognizing", "loading"):
            self.assertIn(f'phase === "{phase}"', code, f"旋转弧线缺少阶段 {phase}")
        # 老 VoiceGlyph 算法：250ms 超时衰减、上升 0.65 / 下降 0.3、5 帧历史
        for needle in ("< 250", "0.65", "0.3", "0.025", "0.975", "0.55", "2 + 30"):
            self.assertIn(needle, code, f"波形算法偏离老 VoiceGlyph：{needle}")

    def test_shell_forwards_voice_level_as_runtime_event(self):
        """shell 必须把 VoiceSession.level 作为 asr-level 运行时事件推给悬浮窗。"""
        attach = _function_code(SHELL_PY, "attach_api")
        self.assertIn("self.voice.level.connect(self._on_voice_level)", attach,
                      "attach_api 没有接上 VoiceSession.level")
        active = _function_code(SHELL_PY, "_voice_float_is_active")
        for needle in ("_closing", "_api", "_voice_float_wanted", "isVisible"):
            self.assertIn(needle, active, f"_voice_float_is_active 缺少 {needle}")
        forward = _function_code(SHELL_PY, "_on_voice_level")
        self.assertIn("_voice_float_is_active()", forward)
        self.assertIn("asr-level", forward)
        self.assertIn("value", forward)
        self.assertIn("max(0.0, min(1.0, raw))", forward)
        self.assertIn("raw != raw", forward, "NaN 电平没有被拦住")
        from qt_qml.bridge import STATE_EVENTS
        self.assertNotIn("asr-level", STATE_EVENTS,
                         "asr-level 是运行时事件，不能触发 state 缓存失效")


class QmlTopmostAndLifecycleTest(unittest.TestCase):
    """P1：悬浮窗置顶守卫、关闭主窗保留悬浮窗、显式退出与翻译结果契约。"""

    def test_shell_wires_float_topmost_guard(self):
        init = _function_code(SHELL_PY, "__init__")
        self.assertIn("window_topmost.ForegroundWatcher", init)
        self.assertIn("self.power_monitor.resumed.connect(self._reassert_float_topmost)", init)

        attach = _function_code(SHELL_PY, "attach_float_window")
        for needle in ("installEventFilter", "visibleChanged", "screenChanged"):
            self.assertIn(needle, attach, f"attach_float_window 缺 {needle}")

        visible = _function_code(SHELL_PY, "_on_float_visible_changed")
        self.assertIn(".start()", visible, "悬浮窗显示时必须启动置顶守卫")
        self.assertIn(".stop()", visible, "悬浮窗隐藏时必须卸载置顶守卫")

        reassert = _function_code(SHELL_PY, "_reassert_float_topmost")
        self.assertIn("_ensure_float_on_top(force=True)", reassert)

        shutdown = _function_code(SHELL_PY, "shutdown")
        self.assertIn("_float_topmost_watcher.stop", shutdown)

    def test_main_close_hides_and_keeps_float_until_quit(self):
        main_qml = _read_code(MAIN_QML)
        self.assertRegex(main_qml, r"property\s+bool\s+allowClose\s*:\s*false")
        self.assertRegex(main_qml, r"onClosing\s*:\s*function")
        self.assertIn("close.accepted = false", main_qml)
        self.assertIn("win.visible = false", main_qml)

        make_app = _function_code(ROOT / "qt_qml" / "main.py", "make_app")
        self.assertIn("setQuitOnLastWindowClosed(False)", make_app,
                      "关闭主窗只隐藏，不能因 lastWindowClosed 退出进程")
        load_window = _function_code(ROOT / "qt_qml" / "main.py", "load_window")
        self.assertNotIn("win.closing.connect(shell.shutdown)", load_window,
                         "关闭主窗不能直接 shutdown（会把悬浮窗一起关掉）")
        self.assertIn("aboutToQuit.connect(shell.shutdown)", load_window)

        quit_app = _function_code(SHELL_PY, "quit_app")
        for needle in ("allowClose", "shutdown()", "app.quit()"):
            self.assertIn(needle, quit_app, f"quit_app 缺 {needle}")

        setup_tray = _function_code(SHELL_PY, "_setup_tray")
        self.assertIn("QSystemTrayIcon", setup_tray)
        self.assertIn("退出软件", setup_tray)

        shutdown = _function_code(SHELL_PY, "shutdown")
        for needle in ("floatWanted", "setVisible(False)", "_float_topmost_watcher.stop",
                       "cancel_pending", "config.save", "removeNativeEventFilter"):
            self.assertIn(needle, shutdown, f"shutdown 收尾缺 {needle}")

    def test_manual_translation_uses_outcome_ok(self):
        """P2-2：手动翻译必须看得见 outcome.ok，不能只看 text 是否非空。"""
        from types import SimpleNamespace
        from controllers.translation_manager import MANUAL_MODE
        from qt_qml.shell import QmlWindowShell

        class FakeApi:
            def __init__(self):
                self.pushed = []

            def push(self, msg):
                self.pushed.append(dict(msg))

        shell = QmlWindowShell.__new__(QmlWindowShell)
        shell._api = FakeApi()
        shell._deliver_translation(SimpleNamespace(
            mode=MANUAL_MODE, ok=False, text="残留文本", error="网络错误"))
        msg = shell._api.pushed[-1]
        self.assertEqual(msg["type"], "translate-result")
        self.assertFalse(msg["ok"], "必须遵循 outcome.ok，不能只看 text 是否非空")
        self.assertIn("网络错误", msg["error"])

        shell._deliver_translation(SimpleNamespace(
            mode=MANUAL_MODE, ok=True, text="你好", error=""))
        self.assertTrue(shell._api.pushed[-1]["ok"])


class VoiceFloatLevelForwardingTest(unittest.TestCase):
    """asr-level 转发行为：只在悬浮窗需要时转发，非法值丢弃、超界夹紧。"""

    class _FakeApi:
        def __init__(self):
            self.pushed = []

        def push(self, msg):
            self.pushed.append(dict(msg))

    class _FakeWin:
        def __init__(self, visible):
            self._visible = visible

        def isVisible(self):
            return self._visible

    def _shell(self, wanted=False, window=None, closing=False):
        from qt_qml.shell import QmlWindowShell

        shell = QmlWindowShell.__new__(QmlWindowShell)
        shell._api = self._FakeApi()
        shell._closing = closing
        shell._voice_float_wanted = wanted
        shell._float_window = window
        return shell

    def test_forwards_only_when_float_active_and_clamps(self):
        shell = self._shell(wanted=True)
        for value in (0.42, 2.0, -1.0, float("nan"), "bad", None):
            shell._on_voice_level(value)
        self.assertEqual([m["value"] for m in shell._api.pushed], [0.42, 1.0, 0.0],
                         "电平应夹紧到 0..1 并忽略 NaN / 非法值")
        for msg in shell._api.pushed:
            self.assertEqual(msg["type"], "asr-level")

    def test_drops_when_hidden_quit_or_not_wanted(self):
        for kwargs in (
            dict(wanted=False, window=None),
            dict(wanted=False, window=self._FakeWin(False)),
            dict(wanted=True, closing=True),
            dict(wanted=False, window=None, closing=True),
        ):
            shell = self._shell(**kwargs)
            shell._on_voice_level(0.5)
            self.assertEqual(shell._api.pushed, [], f"不应转发 level：{kwargs}")
        shell = self._shell(wanted=False, window=self._FakeWin(True))
        shell._on_voice_level(0.5)
        self.assertEqual(shell._api.pushed, [{"type": "asr-level", "value": 0.5}],
                         "窗口可见时即使标志未置也应转发")


class SettingsTabBehaviorTest(unittest.TestCase):
    """守门 5：P3c-1 三个设置页签的写入纪律。

    这些断言覆盖「静默出错」最难发现的三处：

    1. 数值/滑杆必须 300 ms 防抖（一次拖动几十帧，逐帧落盘会整份 YAML + fsync）；
    2. 写失败的提示必须落在页内（``errorText`` + ``Theme.danger``），
       只写主窗口状态栏的话，用户在设置页看不到；
    3. 热键录制 ``hotkey_capture_start`` 与 ``hotkey_capture_end`` 必须成对，
       否则全局热键会永远停在暂停状态。
    """

    def test_func_tab_uses_expected_writes(self):
        text = _read(QML_DIR / "SettingsFuncTab.qml")
        self.assertIn('objectName: "settingsFuncTab"', text)
        self.assertIn('callAction("set_mode_enabled"', text)
        self.assertIn('callAction("set_config_nested"', text)
        self.assertIn('callAction("set_config"', text)
        # 七项开关（功能1/2/3 + 漫画 + 游戏 + 两条队列）
        self.assertIn("readonly property int switchCount: 7", text)
        # 九个数值输入（冷却 + 相似度确认帧/短句 + 漫画三项 + 游戏三项）
        self.assertIn("readonly property int numberFieldCount: 9", text)
        # 相似度阈值 70~95 存成 0.70~0.95
        self.assertIn("Math.round(page.simValue) / 100", text)

    def test_func_tab_debounces_numeric_writes(self):
        text = _read(QML_DIR / "SettingsFuncTab.qml")
        self.assertGreaterEqual(text.count("interval: 300"), 10,
                                "功能设置页的防抖 Timer 少于 10 个（每项输入一个）")
        self.assertNotIn("interval: 60", text)
        self.assertIn("simTimer.restart()", text)
        self.assertIn("onTextEdited: row.edited()", _read(QML_DIR / "SettingNumber.qml"))

    def test_func_tab_reports_errors_in_page(self):
        for name in ("SettingsFuncTab.qml", "SettingsVoiceTab.qml", "SettingsHotkeyTab.qml"):
            text = _read(QML_DIR / name)
            self.assertIn("errorText", text, f"{name} 没有页内错误行")
            self.assertIn("Theme.danger", text, f"{name} 的错误行没有用 danger 色")

    def test_voice_tab_exposes_sapi_voice_count(self):
        text = _read(QML_DIR / "SettingsVoiceTab.qml")
        self.assertIn('objectName: "settingsVoiceTab"', text)
        self.assertIn("readonly property int sapiVoiceCount: sapiVoices.length", text)
        self.assertIn('callAction("speak"', text)
        self.assertGreaterEqual(text.count("interval: 300"), 4,
                                "语音设置页的防抖 Timer 少于 4 个（音色/语速/音量/测试文本）")
        # 音量滑杆 0~100 显示、提交 /100
        self.assertIn("page.volumePct / 100", text)
        # 角色筛选来自真实语音数据，不是写死的中文列表
        self.assertIn("v.gender", text)
        self.assertIn("v.age", text)

    def test_hotkey_capture_start_and_end_are_paired(self):
        text = _read(QML_DIR / "SettingsHotkeyTab.qml")
        started = text.count('callAction("hotkey_capture_start"')
        ended = text.count('callAction("hotkey_capture_end"')
        self.assertEqual(started, 1, "hotkey_capture_start 的调用点数量异常")
        self.assertEqual(started, ended,
                         "hotkey_capture_start / hotkey_capture_end 不成对（热键会永久暂停）")

    def test_hotkey_esc_cancels_without_clearing_binding(self):
        """ESC 只取消录制：不写配置、不动已有绑定（与 Web 的清空行为有意不同）。"""
        text = _read(QML_DIR / "SettingsHotkeyTab.qml")
        self.assertRegex(text, r"event\.key === Qt\.Key_Escape[\s\S]{0,120}cancelCapture\(",
                         "ESC 没有走取消分支")
        self.assertNotIn('value: ""', text, "ESC 不应把绑定清空成空字符串")
        # 失焦也要收尾（否则录制中途点别处 = 热键永久暂停）
        self.assertRegex(text, r"onActiveFocusChanged[\s\S]{0,160}cancelCapture\(",
                         "失焦时没有收尾录制")

    def test_hotkey_reset_uses_two_step_confirm(self):
        text = _read(QML_DIR / "SettingsHotkeyTab.qml")
        self.assertIn("resetArmed", text)
        self.assertIn("确认恢复？", text)
        self.assertIn('callAction("reset_hotkeys", { confirmed: true })', text)
        self.assertRegex(text, r"interval:\s*3000", "两步确认没有 3 秒窗口")
        # 不用 QML 弹窗（设置页不许弹模态）
        self.assertNotIn("Dialog", text)

    def test_hotkey_rows_follow_web_order(self):
        text = _read(QML_DIR / "SettingsHotkeyTab.qml")
        self.assertIn("readonly property int rowCount: 6", text)
        order = ["func1_trigger", "func2_select", "func2_read",
                 "func3_toggle", "func3_reselect", "stop_speak"]
        positions = [text.index('"%s"' % key) for key in order]
        self.assertEqual(positions, sorted(positions), "热键行顺序与 settings.js 不一致")

    def test_no_tab_placeholder_left(self):
        """P3c-2b 之后七个设置页签全部有真实实现，占位文案必须彻底移除。"""
        text = _read(THEME_PAGE_QML)
        self.assertNotIn("该页签将在后续版本迁移至新界面", text)
        self.assertNotIn("该页签尚未在 QML 界面中开放", text)
        # 页签行仍齐全，且默认页签仍是功能设置
        for key in ("func", "voice", "hotkey", "trans", "recog", "hotwords", "theme"):
            self.assertIn('key: "%s"' % key, text, f"页签 {key} 被删掉了")
        self.assertIn('property string tab: "func"', text)


class TransRecogTabBehaviorTest(unittest.TestCase):
    """守门 6：P3c-2a 翻译设置 / 识别设置的接口纪律。

    这三处是「静默出错」的高发点：

    1. 「重新扫描」必须用 ``scan_model_folders`` 的**返回值**刷新下拉——
       后端推送按签名去重，列表没变时收不到事件，只靠推送就是「点了没反应」；
    2. 在线测试是异步的（后台线程 + ``online-test-result`` 事件），
       接不上事件就永远停在「正在测试」；
    3. 识别设置四个键必须齐全（copy 默认 false / read 默认 true）。
    """

    def test_trans_tab_scan_uses_returned_models(self):
        text = _read_code(QML_DIR / "SettingsTransTab.qml")
        self.assertIn('objectName: "settingsTransTab"', text)
        self.assertIn('callAction("scan_model_folders"', text)
        # 返回值（res.models）必须被用来重建列表，而不是等推送
        self.assertRegex(text, r"res\.models")
        self.assertIn("page.rebuildLocal(", text)
        self.assertIn("page.rebuildOnline(", text)

    def test_trans_tab_handles_model_and_test_events(self):
        text = _read_code(QML_DIR / "SettingsTransTab.qml")
        self.assertRegex(
            text, r'msg\.type\s*!==\s*"model-folders-changed"|msg\.type\s*===\s*"model-folders-changed"',
            "翻译设置页没有处理 model-folders-changed 事件",
        )
        self.assertRegex(
            text, r'msg\.type\s*!==\s*"online-test-result"|msg\.type\s*===\s*"online-test-result"',
            "翻译设置页没有处理 online-test-result 事件",
        )
        # 失败结果要能「复制错误信息」
        self.assertIn('callAction("copy_text"', text)

    def test_trans_tab_uses_model_actions(self):
        text = _read_code(QML_DIR / "SettingsTransTab.qml")
        for name in ("enable_local_model", "disable_local_model", "add_local_model",
                     "enable_online_model", "remove_online_model", "add_online_model",
                     "test_online_model", "test_online_config", "open_model_folder",
                     "pick_file"):
            self.assertIn('callAction("%s"' % name, text, f"缺少动作 {name}")

    def test_trans_tab_switches_and_language_writes(self):
        text = _read_code(QML_DIR / "SettingsTransTab.qml")
        self.assertIn("readonly property int switchCount: 5", text)
        for key in ("func1_enabled", "func2_enabled", "func3_enabled",
                    "manga_enabled", "game_enabled"):
            self.assertIn('"%s"' % key, text, f"缺少集成开关 {key}")
        self.assertIn('setTranslation("source_lang"', text)
        self.assertIn('setTranslation("target_lang"', text)
        self.assertRegex(text, r'section:\s*"translation"')

    def test_trans_tab_no_modal(self):
        """QML 侧没有 modal 基建：新增在线模型用行内表单，不许弹 Dialog。"""
        text = _read(QML_DIR / "SettingsTransTab.qml")
        self.assertNotIn("Dialog", text)
        self.assertIn("formOpen", text)

    def test_recog_tab_covers_four_keys(self):
        text = _read_code(QML_DIR / "SettingsRecogTab.qml")
        self.assertIn('objectName: "settingsRecogTab"', text)
        self.assertIn("readonly property int switchCount: 4", text)
        self.assertRegex(text, r'section:\s*"recognition"')
        for key in ("func1_copy", "func1_read", "func2_copy", "func2_read"):
            self.assertIn('"%s"' % key, text, f"缺少识别键 {key}")
        # 默认语义与 web 一致：copy 默认 false，read 默认 true
        self.assertIn("page.recog.func1_copy === true", text)
        self.assertIn("page.recog.func1_read !== false", text)

    def test_new_tabs_report_errors_in_page(self):
        for name in ("SettingsTransTab.qml", "SettingsRecogTab.qml"):
            text = _read(QML_DIR / name)
            self.assertIn("Theme.danger", text, f"{name} 的错误行没有用 danger 色")


class HotwordTabBehaviorTest(unittest.TestCase):
    """守门 7：P3c-2b 个人词库页签的接口纪律。

    三处静默出错点：

    1. 「保存」与「导入」是两个不同动作（整体替换 vs 并入去重），
       合并成一个会悄悄删掉/保住用户删掉的行；
    2. 读回来的 payload 必须重新灌进文本域与候选列表（web 每次刷新都重写 textarea），
       只更新候选不更新文本域会让保存覆盖掉刚学到的词；
    3. 候选的「加入 / 忽略」必须把正确写法（right）作为 rights: [x] 传回去，
       传错字段后端会返回「未选择候选」。
    """

    def test_hotword_tab_uses_expected_actions(self):
        text = _read_code(QML_DIR / "SettingsHotwordTab.qml")
        self.assertIn('objectName: "settingsHotwordTab"', text)
        for name in ("hotwords", "hotwords_save", "hotwords_add",
                     "hotwords_export", "hotwords_accept", "hotwords_dismiss"):
            self.assertIn('callAction("%s"' % name, text, f"缺少动作 {name}")

    def test_hotword_tab_refreshes_from_payload(self):
        text = _read_code(QML_DIR / "SettingsHotwordTab.qml")
        # 返回值必须被用来回灌（防「只调接口不刷界面」的假成功）；
        # 用正则锚定 res.<字段>，字段名改错（如 res.words）就会红
        self.assertRegex(text, r"page\.hotwordText = \(res\.hotwords \|\| \[\]\)\.join")
        self.assertRegex(text, r"page\.candidateList = res\.candidates")
        self.assertIn("listArea.text = page.hotwordText", text)
        self.assertIn("listArea.cursorPosition = 0", text)
        self.assertIn("listFlick.contentY = 0", text)
        # 页签常驻实例化：切到本页才读一次
        self.assertIn("onVisibleChanged: page.syncFromVisible()", text)
        self.assertRegex(text, r"function refresh\(\)[\s\S]{0,200}callAction\(\"hotwords\"")

    def test_hotword_tab_save_import_export_semantics(self):
        text = _read_code(QML_DIR / "SettingsHotwordTab.qml")
        # save 传清洗后的行数组；import 传原始文本
        self.assertIn('callAction("hotwords_save", { hotwords: page.words() })', text)
        self.assertIn('callAction("hotwords_add", { text: String(page.hotwordText || "") })', text)
        self.assertRegex(text, r'function words\(\)[\s\S]{0,400}split\("\\n"\)')
        self.assertIn(".trim()", text)
        # 导出结果里带 path，成功提示必须把它显示出来（web:1263 同款）
        self.assertIn("已导出到 ", text)
        self.assertIn("res.path", text)

    def test_hotword_candidates_pass_right_field(self):
        text = _read_code(QML_DIR / "SettingsHotwordTab.qml")
        self.assertIn('callAction("hotwords_accept", { rights: [word] })', text)
        self.assertIn('callAction("hotwords_dismiss", { rights: [word] })', text)
        self.assertIn("page.acceptCandidate(modelData.right)", text)
        self.assertIn("page.dismissCandidate(modelData.right)", text)
        # 权重 >1 才显示 ×N（settings.js:1190）
        self.assertIn("×", text)

    def test_hotword_tab_reports_errors_in_page(self):
        text = _read_code(QML_DIR / "SettingsHotwordTab.qml")
        self.assertIn("Theme.danger", text)
        self.assertIn("statusText", text)
        # 没有 modal 基建，也不该弹 Dialog
        self.assertNotIn("Dialog", text)


class ConfigBarTest(unittest.TestCase):
    """守门 10：设置页底部配置管理条（导入配置 / 导出配置 / 恢复全部默认设置）。

    老 Web UI 的设置页底部有 ``.config-footer``（settings.js:1366-1372），
    危险操作（恢复全部默认设置 / 导入配置）走 confirmReset 弹窗确认；QML 版
    守住三件事：存在且只在设置页、动作接后端而非假成功、破坏性操作必须
    弹模态确认框且点确认才执行。
    """

    def test_config_bar_exists_and_lives_on_settings_page(self):
        path = QML_DIR / "ConfigBar.qml"
        self.assertTrue(path.is_file(), "缺少 qt_qml/qml/ConfigBar.qml")
        text = _read_code(path)
        self.assertGreater(len(text), 1500, "ConfigBar.qml 过短，疑似空壳")
        self.assertIn('objectName: "configBar"', text)
        for name in ("configImportBtn", "configExportBtn", "configResetBtn"):
            self.assertIn('objectName: "%s"' % name, text)
        for label in ("导入配置", "导出配置", "恢复全部默认设置"):
            self.assertIn(label, text, f"配置管理条缺少按钮文案：{label}")
        main = _read_code(MAIN_QML)
        self.assertRegex(main, r"\bConfigBar\s*\{", "Main.qml 没有实例化 ConfigBar")
        self.assertIn('visible: win.page === "settings"', main,
                      "配置管理条应仅在设置页显示")

    def test_config_bar_uses_expected_actions(self):
        text = _read_code(QML_DIR / "ConfigBar.qml")
        found = set()
        for pattern in CALL_PATTERNS:
            found.update(pattern.findall(text))
        self.assertEqual(found, {
            "pick_file", "import_config", "export_config", "reset_defaults",
        }, "ConfigBar 的动作集合与预期不符")

    def test_config_bar_dangerous_actions_require_confirm_dialog(self):
        text = _read_code(QML_DIR / "ConfigBar.qml")
        self.assertIn("ConfirmDialog {", text, "ConfigBar 未实例化 ConfirmDialog 弹窗")
        self.assertIn("onConfirmed: root.runPending()", text)
        self.assertIn("onCancelled: root.clearPending()", text)
        # 恢复默认 / 导入各一处 confirmed: true
        self.assertEqual(text.count("confirmed: true"), 2,
                         "reset_defaults / import_config 必须带 confirmed: true")
        # 点按钮只开弹窗，不得直接执行动作
        reset_click = text.split("function onResetClicked()", 1)[1].split("\n    }", 1)[0]
        self.assertIn('openConfirm("reset"', reset_click)
        self.assertNotIn("reset_defaults", reset_click,
                         "恢复默认按钮不得绕过弹窗直接执行")
        import_click = text.split("function onImportClicked()", 1)[1].split("\n    }", 1)[0]
        self.assertIn('openConfirm("import", path)', import_click)
        self.assertNotIn("import_config", import_click,
                         "导入按钮选完文件后必须弹窗确认，不能直接导入")
        # 老 Web confirmReset 的标题 / 正文 / 确认按钮文案对齐（settings.js:105,115）
        for needle in (
            '"恢复全部默认设置"',
            "将用 defaults.yaml 完整覆盖当前 config.yaml。正在进行的录音和扫描会停止，模型文件不会删除。",
            '"确认恢复"',
            '"导入配置"',
            "导入内容将完整覆盖当前配置，并立即生效。当前录音和扫描会停止。是否继续？",
            '"确认导入"',
        ):
            self.assertIn(needle, text, f"确认弹窗文案缺少：{needle}")
        # 旧的「点一次变确认态」两步方案已被弹窗取代
        self.assertNotIn("resetArmed", text)
        self.assertNotIn("importArmed", text)
        self.assertNotIn("armTimer", text)
        # 失败必须落本条状态（danger 色），不静默
        self.assertIn("Theme.danger", text)
        self.assertIn("statusKind", text)
        # 导出取消（cancelled）不得报错
        self.assertIn("res.cancelled", text)


class ConfirmDialogTest(unittest.TestCase):
    """守门 10a：通用模态确认框 ConfirmDialog 的交互契约。"""

    def test_confirm_dialog_is_modal_with_scrim_and_safe_close(self):
        text = _read_code(QML_DIR / "ConfirmDialog.qml")
        self.assertIn('objectName: "confirmDialog"', text)
        self.assertIn("modal: true", text)
        self.assertIn("Overlay.modal:", text, "模态弹窗缺少遮罩层")
        self.assertIn("closePolicy: Popup.CloseOnEscape", text,
                      "只允许 Esc 关闭，点遮罩不得误关")
        self.assertNotIn("CloseOnPressOutside", text)
        for name in ("confirmDialogTitle", "confirmDialogMessage",
                     "confirmCancelBtn", "confirmOkBtn", "confirmCloseBtn"):
            self.assertIn('objectName: "%s"' % name, text)
        self.assertIn('text: "取消"', text)
        self.assertIn("Theme.dialogFill", text)
        self.assertIn("Theme.rCard", text)

    def test_confirm_dialog_only_emits_confirmed_from_accept(self):
        text = _read_code(QML_DIR / "ConfirmDialog.qml")
        accept = text.split("function accept()", 1)[1].split("\n    }", 1)[0]
        self.assertIn("dlg.close()", accept)
        self.assertIn("dlg.confirmed()", accept)
        reject = text.split("function reject()", 1)[1].split("\n    }", 1)[0]
        self.assertIn("dlg.close()", reject)
        self.assertNotIn("confirmed()", reject, "取消不得发 confirmed()")
        # 未点确认就关闭（取消 / ✕ / Esc）发 cancelled()
        closed = text.split("onClosed:", 1)[1]
        self.assertIn("dlg.cancelled()", closed)
        self.assertIn("if (!_accepted)", closed)
        # 只有确认按钮连 accept；取消 / ✕ 连 reject
        self.assertIn("onClicked: dlg.accept()", text)
        self.assertEqual(text.count("onClicked: dlg.reject()"), 2)
        # 标题 / 正文 / 确认按钮文案来自 openConfirm 参数
        self.assertIn("text: dlg.headingText", text)
        self.assertIn("text: dlg.messageText", text)
        self.assertIn("text: dlg.confirmText", text)


class HotwordStateRefreshTest(unittest.TestCase):
    """守门 10b：导入配置 / 恢复默认后词库页签也要跟着刷新，且不能递归。"""

    def test_hotword_tab_refreshes_on_state_change_with_guards(self):
        text = _read_code(QML_DIR / "SettingsHotwordTab.qml")
        self.assertIn("function onStateChanged()", text,
                      "个人词库页签未监听 stateChanged（导入含热词的配置后不会刷新）")
        self.assertIn("_stateRefreshing", text,
                      "refresh() 会调 api.call 触发 stateChanged，必须防递归")
        self.assertIn("!page.visible || page.dirty || page._stateRefreshing", text,
                      "stateChanged 回调必须同时检查可见性、未保存编辑与递归标记")
        self.assertIn("page._stateRefreshing = true", text)
        self.assertIn("page._stateRefreshing = false", text)
        self.assertIn("if (!page.visible || page._stateRefreshing)", text,
                      "切到词库页签首次读取时也要防 stateChanged 递归")
        self.assertIn("page.dirty", text, "有未保存编辑时不得被 stateChanged 覆盖")
        self.assertIn("page.dirty = true", text)
        self.assertEqual(text.count("page.dirty = false"), 1,
                         "applyPayload 成功回填后必须清掉 dirty")


class PageCopyTest(unittest.TestCase):
    """守门 4：正式界面不得残留原型文案。"""

    def test_no_prototype_wording(self):
        for name in list(PAGES) + list(VOICE_PAGES) + list(SETTINGS_TABS):
            text = _read(QML_DIR / name)
            for bad in ("本原型", "原型"):
                self.assertNotIn(bad, text, f"{name} 出现「{bad}」字样")

    def test_language_names_match_components_js(self):
        text = _read(QML_DIR / "TranslatePage.qml")
        source = _read(COMPONENTS_JS)
        # components.js 的 LANGS 仍然包含这些显示名时，QML 侧必须一字不差
        self.assertIn("const LANGS = [", source)
        missing = [n for n in LANG_NAMES if n in source and n not in text]
        self.assertEqual(missing, [], f"TranslatePage 语言表缺 {missing}")


if __name__ == "__main__":
    unittest.main()
