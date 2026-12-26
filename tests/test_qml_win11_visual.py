"""浅色模式 Win11 视觉修复守门测试（2026-12-24）。

覆盖：
1. 字体：QML 的 ``font.family`` 只设单一 Segoe UI Variable，缺 CJK 字形时
   Qt 会回落宋体；``make_app()`` 必须安装替换，使中文落到微软雅黑 UI；
2. 滑块：QML 不得直接实例化裸 ``Slider``（FluentWinUI3 在 ``stepSize > 0``
   时会画上下两排刻度），6 处统一用 ``AppSlider``，且 ``AppSlider`` 自绘
   轨道/拇指、不画刻度；
3. 浅色 token：强调色 #005FB8、ControlFillColorSecondary 白 0.50、
   cardFill 0.70、导航选中/悬停专用填充、ControlStrongFill；
4. 导航项选中/悬停使用专用 token；
5. 按钮 success/warn 文字回归中性色，只保留 primary / danger；
6. QML 不得残留 emoji（统一走 Segoe Fluent Icons 单色字形）；
7. 滑块数据展示：6 处统一「可选图标 + 固定宽数值（轨道左侧）+ 拇指上方气泡」，
   保留各滑块原有语义格式（整数 / 0.00–1.00 / 0.70–0.95），不强制百分比；
8. 文本框顶部对齐：全部 TextArea 显式 ``verticalAlignment: Text.AlignTop``，
   首页结果区改为只读可选 TextArea（可复制 / 右键菜单 / 内部滚动）；
9. 悬浮说明：InfoTip 组件（\\uE946 图标 + Popup + Theme.tooltip*）、IconBtn/
   SettingSwitch 的提示能力、SectionHead/FuncCard/Main 的描述改走 InfoTip；
10. 功能描述不再作为常显 Text：清单里的说明字符串只能出现在 InfoTip / tip，
   动态说明绑定（sourceHint / modeText / engineCaption / deviceHintText）不再挂在 Text。

运行：py -3.14 -m unittest tests.test_qml_win11_visual -v
"""
import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
QML_DIR = ROOT / "qt_qml" / "qml"
MAIN_PY = ROOT / "qt_qml" / "main.py"

#: 彩色 emoji / 符号（含变体选择符），QML 里不允许出现
EMOJI_RE = re.compile(
    "[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\u23E9-\u23FA\uFE0F]"
)


def _read(path):
    return path.read_text(encoding="utf-8")


def _qml_files():
    return sorted(QML_DIR.glob("*.qml"))


def _blank_comments(src):
    """把 // 与 /* */ 注释替换成等长空白（保留换行），方便按花括号切 QML 块。"""
    out = []
    i = 0
    n = len(src)
    in_str = None
    while i < n:
        ch = src[i]
        if in_str:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(src[i + 1])
                i += 2
                continue
            if ch == in_str:
                in_str = None
            i += 1
            continue
        if ch in "\"'":
            in_str = ch
            out.append(ch)
            i += 1
            continue
        if ch == "/" and i + 1 < n and src[i + 1] == "/":
            j = src.find("\n", i)
            if j < 0:
                j = n
            out.append(" " * (j - i))
            i = j
            continue
        if ch == "/" and i + 1 < n and src[i + 1] == "*":
            j = src.find("*/", i + 2)
            j = n if j < 0 else j + 2
            out.append("".join("\n" if c == "\n" else " " for c in src[i:j]))
            i = j
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _qml_blocks(src, type_name):
    """产出 ``TypeName { ... }`` 块（含注释原文），按花括号配对并跳过字符串。"""
    cleaned = _blank_comments(src)
    pat = re.compile(r"(?<![\w.])" + re.escape(type_name) + r"\s*\{")
    for m in pat.finditer(cleaned):
        start = m.end() - 1
        depth = 0
        i = start
        in_str = None
        while i < len(cleaned):
            ch = cleaned[i]
            if in_str:
                if ch == "\\":
                    i += 2
                    continue
                if ch == in_str:
                    in_str = None
            elif ch in "\"'":
                in_str = ch
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    yield src[m.start():i + 1]
                    break
            i += 1


class FontFallbackTest(unittest.TestCase):
    """守门 1：CJK 字形不得回落宋体。"""

    def test_make_app_substitutes_cjk_fallback_to_yahei(self):
        script = (
            "import sys\n"
            "from PySide6.QtGui import QFont, QTextLayout\n"
            "from qt_qml.main import make_app\n"
            "app = make_app([])\n"
            "for family in ('Segoe UI Variable Text', 'Segoe UI Variable Display'):\n"
            "    f = QFont()\n"
            "    f.setFamily(family)\n"
            "    f.setPixelSize(25)\n"
            "    f.setWeight(QFont.DemiBold)\n"
            "    tl = QTextLayout('文字转语音', f)\n"
            "    tl.beginLayout()\n"
            "    line = tl.createLine()\n"
            "    line.setLineWidth(2000)\n"
            "    tl.endLayout()\n"
            "    fams = [r.rawFont().familyName() for r in line.glyphRuns()]\n"
            "    print(family + '=' + '|'.join(fams))\n"
        )
        proc = subprocess.run(
            [sys.executable, "-c", script],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr[-2000:])
        lines = [ln.strip() for ln in proc.stdout.splitlines() if "=" in ln]
        self.assertGreaterEqual(len(lines), 2, proc.stdout)
        for line in lines:
            family, _, runs = line.partition("=")
            self.assertIn("Microsoft YaHei UI", runs,
                          f"{family} 的中文没有落到微软雅黑 UI: {runs}")
            self.assertNotIn("SimSun", runs,
                             f"{family} 的中文仍回落到宋体: {runs}")

    def test_main_source_installs_substitutions_in_make_app(self):
        src = _read(MAIN_PY)
        self.assertIn("def install_font_substitutions", src)
        self.assertIn("QFont.insertSubstitutions", src)
        m = re.search(r"def make_app\b[\s\S]{0,900}", src)
        self.assertIsNotNone(m)
        self.assertIn("install_font_substitutions()", m.group(0))


class LightPaletteTest(unittest.TestCase):
    """守门 2：浅色调色板强调色用 WinUI AccentFillColorDefault。"""

    def test_palette_accent_by_theme(self):
        from PySide6.QtGui import QPalette
        from qt_qml.main import _palette

        light = _palette(False, "#0078D4")
        dark = _palette(True, "#0078D4")
        self.assertEqual(light.color(QPalette.Accent).name().upper(), "#005FB8")
        self.assertEqual(dark.color(QPalette.Accent).name().upper(), "#0078D4")
        custom = _palette(False, "#FF0000")
        self.assertEqual(custom.color(QPalette.Accent).name().upper(), "#FF0000")


class SliderVisualTest(unittest.TestCase):
    """守门 3：滑块不得出现 FluentWinUI3 离散刻度。"""

    def test_no_raw_slider_anywhere(self):
        for path in _qml_files():
            if path.name == "AppSlider.qml":
                continue
            for i, line in enumerate(_read(path).splitlines(), 1):
                if re.match(r"\s*Slider\s*\{", line):
                    self.fail(f"{path.name}:{i} 仍在用裸 Slider（会画刻度）")

    def test_six_app_sliders_in_expected_pages(self):
        counts = {}
        for path in _qml_files():
            if path.name == "AppSlider.qml":
                continue
            counts[path.name] = len(re.findall(r"\bAppSlider\s*\{", _read(path)))
        self.assertEqual(counts.get("TtsPage.qml"), 2)
        self.assertEqual(counts.get("SettingsFuncTab.qml"), 1)
        self.assertEqual(counts.get("SettingsVoiceTab.qml"), 3)
        self.assertEqual(sum(counts.values()), 6, counts)

    def test_app_slider_is_custom_win11_without_ticks(self):
        path = QML_DIR / "AppSlider.qml"
        self.assertTrue(path.exists(), "缺少共享组件 AppSlider.qml")
        src = _read(path)
        self.assertRegex(src, r"\bSlider\s*\{")
        self.assertIn("background:", src)
        self.assertIn("handle:", src)
        self.assertIn("trackHeight: 4", src)
        self.assertIn("thumbSize: 20", src)
        self.assertIn("Theme.controlStrongFill", src)
        self.assertIn("Theme.accent", src)
        for bad in ("ticksTop", "ticksBottom", "Repeater", "tickmarks"):
            self.assertNotIn(bad, src, f"AppSlider 不应包含 {bad}")


class SliderDataDisplayTest(unittest.TestCase):
    """守门 7：滑块数据按 Win11 设置页展示（内联 + 拇指气泡）。"""

    def test_app_slider_owns_inline_value_and_bubble(self):
        src = _read(QML_DIR / "AppSlider.qml")
        for needle in (
            'property string glyph: ""',
            "property int valueWidth: 40",
            "property var valueFormatter:",
            "readonly property string displayValue: valueFormatter(value)",
            "readonly property bool valueBubbleVisible: valueBubble.visible",
            "property bool showValueBubble: true",
            "leftPadding: reservedWidth",
            "Theme.tooltipFill",
            "Theme.tooltipStroke",
            "Theme.tooltipText",
            "Popup {",
            "visible: c.showValueBubble && (c.pressed || c.hovered || c.activeFocus)",
        ):
            self.assertIn(needle, src, f"AppSlider 缺少数据展示实现: {needle}")
        # 轨道与拇指必须按 leftPadding 偏移，否则数值区会压住滑轨
        self.assertIn("x: c.leftPadding + c.thumbSize / 2", src)
        self.assertIn("c.width - c.leftPadding - c.thumbSize", src)
        self.assertIn("c.leftPadding + c.visualPosition * (c.width - c.leftPadding - width)", src)

    def test_six_sliders_have_icon_and_formatter(self):
        tts = _read(QML_DIR / "TtsPage.qml")
        voice = _read(QML_DIR / "SettingsVoiceTab.qml")
        func = _read(QML_DIR / "SettingsFuncTab.qml")
        # 每处 AppSlider 都传 glyph + valueFormatter
        for name, text, count in (
            ("TtsPage.qml", tts, 2),
            ("SettingsVoiceTab.qml", voice, 3),
            ("SettingsFuncTab.qml", func, 1),
        ):
            self.assertEqual(text.count("AppSlider {"), count, name)
            self.assertEqual(
                text.count("valueFormatter: function(v)"), count,
                f"{name} 格式化函数数不对",
            )
        for glyph in ("\\uEC4A", "\\uE9E9"):
            self.assertIn(f'glyph: "{glyph}"', tts)
        for glyph in ("\\uE8D6", "\\uEC4A", "\\uE767"):
            self.assertIn(f'glyph: "{glyph}"', voice)
        self.assertIn('glyph: "\\uE9E9"', func)

    def test_original_semantic_formats_preserved(self):
        tts = _read(QML_DIR / "TtsPage.qml")
        voice = _read(QML_DIR / "SettingsVoiceTab.qml")
        func = _read(QML_DIR / "SettingsFuncTab.qml")
        # 语速/语调/音色是 -10..10 整数，不是百分比
        self.assertEqual(tts.count("function(v) { return String(Math.round(v)) }"), 2)
        self.assertEqual(voice.count("function(v) { return String(Math.round(v)) }"), 2)
        # 音量仍是 0.00–1.00 显示（落盘 /100），不改成百分比；相似度仍是 0.70–0.95
        self.assertIn("function(v) { return (v / 100).toFixed(2) }", voice)
        self.assertIn("function(v) { return (v / 100).toFixed(2) }", func)
        self.assertIn("text: \"音量（0.0 到 1.0）\"", voice)
        self.assertIn("page.volumePct / 100", voice)
        for text in (tts, voice, func):
            # 数值显示不引入百分比（TtsPage 的 %Y%m%d 是日期占位符，不算）
            self.assertNotRegex(text, r"toFixed\([^)]*\)\s*\+\s*\"%\"")
            self.assertNotIn("Math.round(value) + \"%\"", text)

    def test_no_duplicate_trailing_value_text(self):
        tts = _read(QML_DIR / "TtsPage.qml")
        voice = _read(QML_DIR / "SettingsVoiceTab.qml")
        func = _read(QML_DIR / "SettingsFuncTab.qml")
        for stale in (
            "text: String(page.rateValue)",
            "text: String(page.pitchValue)",
            "text: (page.volumePct / 100).toFixed(2)",
            "text: (page.simValue / 100).toFixed(2)",
        ):
            self.assertNotIn(stale, tts + voice + func, f"页面仍保留重复的尾部数值: {stale}")


class ThemeTokenTest(unittest.TestCase):
    """守门 4：浅色语义 token 与 WinUI 3 对齐。"""

    def setUp(self):
        self.src = _read(QML_DIR / "Theme.qml")

    def test_accent_follows_theme(self):
        self.assertRegex(
            self.src,
            r'property color accent:\s*dark\s*\?\s*"#0078D4"\s*:\s*"#005FB8"',
        )

    def test_light_surface_tokens(self):
        self.assertRegex(self.src, r"cardFill:[^\n]*Qt\.rgba\(1, 1, 1, 0\.70\)")
        self.assertRegex(self.src, r"controlFillHover:[^\n]*Qt\.rgba\(1, 1, 1, 0\.50\)")
        self.assertRegex(
            self.src,
            r"controlStrongFill:\s*dark\s*\?\s*Qt\.rgba\(1, 1, 1, 0\.545\)"
            r"\s*:\s*Qt\.rgba\(0, 0, 0, 0\.447\)",
        )

    def test_nav_fill_tokens(self):
        self.assertRegex(
            self.src,
            r"navSelectedFill:\s*dark\s*\?\s*Qt\.rgba\(1, 1, 1, 0\.0605\)"
            r"\s*:\s*Qt\.rgba\(0, 0, 0, 0\.055\)",
        )
        self.assertRegex(
            self.src,
            r"navHoverFill:\s*dark\s*\?\s*Qt\.rgba\(1, 1, 1, 0\.0941\)"
            r"\s*:\s*Qt\.rgba\(0, 0, 0, 0\.03\)",
        )
        nav = _read(QML_DIR / "NavItem.qml")
        self.assertIn("Theme.navSelectedFill", nav)
        self.assertIn("Theme.navHoverFill", nav)
        self.assertNotIn("item.active ? Theme.controlFill", nav)

    def test_tooltip_tokens(self):
        self.assertRegex(
            self.src,
            r'tooltipFill:\s*dark\s*\?\s*"#2B2B2B"\s*:\s*"#FFFFFF"',
        )
        self.assertRegex(
            self.src,
            r"tooltipStroke:\s*dark\s*\?\s*Qt\.rgba\(1, 1, 1, 0\.08\)"
            r"\s*:\s*Qt\.rgba\(0, 0, 0, 0\.08\)",
        )
        self.assertRegex(
            self.src,
            r'tooltipText:\s*dark\s*\?\s*"#FFFFFF"\s*:\s*"#E4000000"',
        )

    def test_dialog_tokens(self):
        """确认弹窗的不透明底色 + 描边（WinUI ContentDialog 风格）。"""
        self.assertRegex(
            self.src,
            r'dialogFill:\s*dark\s*\?\s*"#2B2B2B"\s*:\s*"#FFFFFF"',
        )
        self.assertRegex(
            self.src,
            r"dialogStroke:\s*dark\s*\?\s*Qt\.rgba\(1, 1, 1, 0\.10\)"
            r"\s*:\s*Qt\.rgba\(0, 0, 0, 0\.10\)",
        )
        dlg = _read(QML_DIR / "ConfirmDialog.qml")
        self.assertIn("Theme.dialogFill", dlg)
        self.assertIn("Theme.dialogStroke", dlg)
        self.assertIn("Overlay.modal:", dlg, "确认弹窗缺少模态遮罩")


class ButtonToneTest(unittest.TestCase):
    """守门 5：按钮不再给 success/warn 上绿/棕字。"""

    def test_success_and_warn_are_neutral(self):
        src = _read(QML_DIR / "Btn.qml")
        block = re.search(r"readonly property color labelColor:\s*\{[\s\S]*?\n    \}", src)
        self.assertIsNotNone(block)
        body = block.group(0)
        self.assertNotIn("Theme.success", body, "success tone 不应再给文字上绿字")
        self.assertNotIn("Theme.warning", body, "warn tone 不应再给文字上棕字")
        self.assertIn("return palette.buttonText", body)
        self.assertIn("Theme.danger", body)
        self.assertIn("Theme.textOnAccent", body)


class NoEmojiTest(unittest.TestCase):
    """守门 6：QML 不残留彩色 emoji。"""

    def test_no_emoji_in_qml(self):
        bad = []
        for path in _qml_files():
            for i, line in enumerate(_read(path).splitlines(), 1):
                if EMOJI_RE.search(line):
                    bad.append(f"{path.name}:{i}: {line.strip()[:80]}")
        self.assertEqual(bad, [], "QML 仍残留 emoji:\n" + "\n".join(bad))

    def test_voice_page_uses_fluent_glyphs_and_accent_chip(self):
        src = _read(QML_DIR / "VoicePage.qml")
        for glyph in ("\\uE720", "\\uE70F", "\\uE72E", "\\uE74E", "\\uE8C8", "\\uE74D"):
            self.assertIn(glyph, src, f"VoicePage 缺少 Fluent 字形 {glyph}")
        self.assertRegex(src, r"page\.inputMode === modelData\.value\s*\?\s*Theme\.accent")
        self.assertRegex(src, r"page\.inputMode === modelData\.value\s*\?\s*Theme\.textOnAccent")


class TextAreaTopAlignTest(unittest.TestCase):
    """守门 8：所有 TextArea 顶部对齐；首页结果区只读可选。"""

    def _areas(self):
        found = []
        for path in _qml_files():
            for block in _qml_blocks(_read(path), "TextArea"):
                found.append((path.name, block))
        return found

    def test_all_text_areas_align_top(self):
        areas = self._areas()
        counts = {}
        for name, block in areas:
            counts[name] = counts.get(name, 0) + 1
            self.assertIn("verticalAlignment: Text.AlignTop", block,
                          f"{name} 的 TextArea 缺少顶部对齐")
        self.assertEqual(counts, {
            "Main.qml": 1,
            "TranslatePage.qml": 2,
            "TtsPage.qml": 1,
            "VoicePage.qml": 1,
            "SettingsHotwordTab.qml": 1,
        })

    def test_home_result_area_is_readonly_selectable_textarea(self):
        main_src = _read(QML_DIR / "Main.qml")
        areas = [b for b in _qml_blocks(main_src, "TextArea")
                 if 'objectName: "homeResultArea"' in b]
        self.assertEqual(len(areas), 1, "首页结果区必须且只能有一个 TextArea")
        block = areas[0]
        for needle in (
            "readOnly: true",
            "selectByMouse: true",
            "text: win.resultText",
            "wrapMode: TextArea.Wrap",
            "verticalAlignment: Text.AlignTop",
            'placeholderText: "识别结果将显示在这里…"',
        ):
            self.assertIn(needle, block, f"首页结果 TextArea 缺少 {needle}")
        # 结果文字不得再交给常显 Text
        for tb in _qml_blocks(main_src, "Text"):
            self.assertNotIn("win.resultText", tb, "首页结果仍由常显 Text 渲染")
        # 复制/清空按钮仍在，复制走既有 copy_text 链路
        self.assertIn('objectName: "homeCopyBtn"', main_src)
        self.assertIn('objectName: "homeClearBtn"', main_src)
        self.assertIn("onClicked: win.copyResult()", main_src)
        self.assertIn("onClicked: win.clearResult()", main_src)
        self.assertIn('callAction("copy_text", { text: resultText })', main_src)
        self.assertIn("已复制识别结果到剪贴板", main_src)
        # 清空只清本页，不调后端 clear_result：该动作会把 voice.session 置 None，
        # 导致之后导入配置 / 恢复默认在 voice.close() 里抛 TypeError。
        clear_body = main_src.split("function clearResult()", 1)[1].split("}", 1)[0]
        self.assertNotIn('callAction("clear_result"', clear_body,
                         "clearResult 不得调后端 clear_result（会破坏 voice.session）")


class InfoTipTest(unittest.TestCase):
    """守门 9：统一 InfoTip 悬浮提示组件与接入点。"""

    def test_infotip_component(self):
        path = QML_DIR / "InfoTip.qml"
        self.assertTrue(path.exists(), "缺少共享组件 InfoTip.qml")
        src = _read(path)
        for needle in (
            'property string text: ""',
            "readonly property bool tipVisible: tip.visible",
            'implicitWidth: text !== "" ? 18 : 0',
            'activeFocusOnTab: text !== ""',
            "HoverHandler {",
            "Timer {",
            "interval: 150",
            "Popup {",
            "closePolicy: Popup.NoAutoClose",
            "focus: false",
            "modal: false",
            "Theme.tooltipFill",
            "Theme.tooltipStroke",
            "Theme.tooltipText",
            "Theme.fontIcons",
            'text: "\\uE946"',
            "wrapMode: Text.Wrap",
            "Math.min(320",
            "root.Window.width",
            "sceneY - height - 8 < 4 ? root.height + 8 : -height - 8",
        ):
            self.assertIn(needle, src, f"InfoTip 缺少 {needle}")

    def test_iconbtn_and_setting_switch_expose_tooltip(self):
        icon = _read(QML_DIR / "IconBtn.qml")
        for needle in (
            "property string tip: \"\"",
            "readonly property bool tipVisible: tipPopup.visible",
            "Popup {",
            "closePolicy: Popup.NoAutoClose",
            "Theme.tooltipFill",
            "Theme.tooltipStroke",
            "Theme.tooltipText",
            "text: btn.tip",
        ):
            self.assertIn(needle, icon, f"IconBtn 缺少 {needle}")

        sw = _read(QML_DIR / "SettingSwitch.qml")
        for needle in (
            'property string tip: ""',
            "InfoTip {",
            "text: row.tip",
            "Layout.maximumWidth: 210",
        ):
            self.assertIn(needle, sw, f"SettingSwitch 缺少 {needle}")

    def test_section_and_card_render_desc_as_tooltip(self):
        section = _read(QML_DIR / "SectionHead.qml")
        self.assertIn("InfoTip {", section)
        self.assertIn("text: root.desc", section)
        self.assertNotIn("id: sd", section)
        self.assertNotIn("text: root.desc", "\n".join(_qml_blocks(section, "Text")))

        card = _read(QML_DIR / "FuncCard.qml")
        self.assertIn("InfoTip {", card)
        self.assertIn("text: card.desc", card)
        self.assertNotIn("text: card.desc", "\n".join(_qml_blocks(card, "Text")))
        # 右上角纵向排列：说明图标 + 徽章不横向挤压窄卡片里的功能名
        self.assertIn("Layout.alignment: Qt.AlignTop | Qt.AlignRight", card)

    def test_main_page_desc_and_result_scope_are_tooltips(self):
        src = _read(QML_DIR / "Main.qml")
        text_blocks = "\n".join(_qml_blocks(src, "Text"))
        self.assertNotIn("pageMeta[win.page].desc", text_blocks)
        self.assertNotIn("所有功能共用", text_blocks)
        tips = list(_qml_blocks(src, "InfoTip"))
        self.assertTrue(any("pageMeta[win.page].desc" in b for b in tips),
                        "页面标题旁缺少 description InfoTip")
        self.assertTrue(any('text: "所有功能共用此结果区' in b for b in tips),
                        "结果区标题旁缺少「所有功能共用」InfoTip")
        self.assertIn('objectName: "pageDescTip"', src)
        self.assertIn('objectName: "resultScopeTip"', src)
        for desc in (
            "选择一种识别方式开始朗读",
            "识别或输入文字，翻译为指定语言",
            "输入文字，试听或导出为 MP3",
            "选择识别方式 · 悬浮麦克风按所选模式工作",
            "全局配置管理",
            "版本与信息",
        ):
            self.assertIn(desc, src, f"pageMeta 说明文案丢失: {desc}")

    def test_infotip_usage_counts(self):
        expected = {
            "Main.qml": 2,
            "SectionHead.qml": 1,
            "FuncCard.qml": 1,
            "TtsPage.qml": 4,
            "VoicePage.qml": 10,
            "SettingsFuncTab.qml": 6,
            "SettingsVoiceTab.qml": 3,
            "SettingsHotkeyTab.qml": 1,
            "SettingsTransTab.qml": 4,
            "SettingsRecogTab.qml": 1,
            "SettingsHotwordTab.qml": 2,
            "ThemePage.qml": 2,
        }
        actual = {name: _read(QML_DIR / name).count("InfoTip {")
                  for name in expected}
        self.assertEqual(actual, expected)
        recog = _read(QML_DIR / "SettingsRecogTab.qml")
        self.assertEqual(recog.count('tip: "'), 4, "识别设置 4 个开关都要带 tip")
        self.assertNotIn("Layout.leftMargin: 224", recog)


class DescriptionHiddenTest(unittest.TestCase):
    """守门 10：功能描述只做悬浮提示，不再常显为 Text。"""

    HIDDEN = {
        "TtsPage.qml": [
            "本页设置仅对本页生效，不影响朗读功能",
            "试听与导出共用同一份合成结果",
            "支持 %Y%m%d 等日期占位符",
            "需要联网，首次合成稍有延迟；失败会自动回退到本机语音",
            "使用系统已安装的语音，无需联网",
        ],
        "VoicePage.qml": [
            "悬浮麦克风卡住时，按住此按钮将结束旧任务并重新录音。",
            "结果框默认只读，避免误触改字；需要纠正错误时点「编辑」",
            "本地离线识别 · 无快捷键",
            "分段停顿不会结束整轮发言；自动模式先等您开口，再按整轮静音判定，15 秒未开口会暂停。",
            "只列出 Windows 判定为「在线」的麦克风（与系统设置一致）；插拔设备后点「刷新」。留空则跟随 Windows 默认输入。",
            "超时后释放全部内存：闲置超时后语音进程退出以释放内存，下次识别需重新加载（约 2 秒）；选「常驻」则一直驻留到关闭程序。",
            "进程保留，占用降到约 60 MB：闲置后先卸载模型、保留语音进程，下次识别约 1.3 秒（比进程重启快约 0.7 秒）。设得比「闲置退出」更短才有意义。",
            "自动输入前先在目标应用点好输入光标；识别结果不会自动回车发送。",
        ],
        "SettingsFuncTab.qml": [
            "关闭队列模式后，新的朗读请求会立即打断当前正在进行的朗读",
            "功能3 / 漫画 / 游戏模式始终使用队列模式（不打断）",
            "功能1 / 功能2 为手动触发的一次性朗读，不走去重，点击即朗读",
            "相似度阈值只对 11 字以上的文本生效；10 字以内固定按 0.75 判定，不受此滑块影响",
            "手动下滑页面时，只朗读最新出现的新增文字（滚动中间态会被过滤）",
            "等待打字机式文字输出结束后再朗读整句，避免读一半",
            "选择文字识别（OCR）使用的计算设备：CPU 兼容性最好，GPU 在大区域识别时更快",
        ],
        "SettingsVoiceTab.qml": [
            "选择语音后会立即生效，可以点击测试按钮试听",
            "需要联网，首次合成稍有延迟；失败会自动回退到本机语音",
            "使用系统已安装的语音，无需联网",
        ],
        "SettingsHotkeyTab.qml": [
            "支持单键、Ctrl/Alt/Shift/Win 组合键；按 ESC 取消，设置后自动保存",
        ],
        "SettingsTransTab.qml": [
            "本地 GGUF 模型与在线翻译服务二选一，点上方按钮切换",
            "投放位置：模型/翻译/。放入 GGUF 文件后自动加入列表，选择并启用即可。",
            "仅用于 OCR 识别后的自动翻译（翻译页面有独立的语言选择）",
            "设置各功能识别出的文字是否自动翻译",
        ],
        "SettingsRecogTab.qml": [
            "控制功能1 / 功能2 识别后的剪贴板复制与朗读行为",
            "开启后，功能1 识别到的原文自动复制到系统剪贴板",
            "关闭后，功能1 识别结果只复制/显示，不朗读（含译文）",
            "开启后，功能2 识别到的原文自动复制到系统剪贴板",
            "关闭后，功能2 识别结果只复制/显示，不朗读（含译文）",
        ],
        "SettingsHotwordTab.qml": [
            "这些词在每次识别后自动纠错。两字词（如 TP1）建议写成「错误=正确」显式映射；三字以上才参与拼音模糊纠错",
            "每行一条。写成「错词=正确词」可强制替换，例如：音机铜=阴极铜",
            "从你修改识别结果时自动学习，确认后才会并入正式词表",
        ],
        "ThemePage.qml": [
            "切换后立即生效",
            "开启后窗口背景使用 Windows 11 云母（Mica）材质，呈现通透的磨砂质感",
        ],
    }

    def test_descriptions_only_in_tooltip(self):
        for fname, snippets in self.HIDDEN.items():
            src = _read(QML_DIR / fname)
            text_blocks = list(_qml_blocks(src, "Text"))
            for snippet in snippets:
                self.assertIn(snippet, src,
                              f"{fname} 的说明文案丢失（应保留在 tooltip）: {snippet}")
                for block in text_blocks:
                    self.assertNotIn(snippet, block,
                                     f"{fname} 的说明文案仍由常显 Text 渲染: {snippet}")

    def test_dynamic_descriptions_bound_to_infotip_not_text(self):
        bindings = {
            "TtsPage.qml": ["page.sourceHint"],
            "VoicePage.qml": ["page.modeText", "page.engineCaption"],
            "SettingsFuncTab.qml": ["page.deviceHintText"],
            "SettingsVoiceTab.qml": ["page.sourceHint"],
        }
        for fname, needles in bindings.items():
            src = _read(QML_DIR / fname)
            text_blocks = list(_qml_blocks(src, "Text"))
            tips = list(_qml_blocks(src, "InfoTip"))
            for needle in needles:
                self.assertTrue(any(needle in t for t in tips),
                                f"{fname} 的动态说明没有接到 InfoTip: {needle}")
                for block in text_blocks:
                    self.assertNotIn(needle, block,
                                     f"{fname} 的动态说明仍挂在常显 Text: {needle}")

    def test_home_desc_props_still_passed_for_tooltips(self):
        home = _read(QML_DIR / "HomePage.qml")
        descs = (
            "手动触发，识别一次读一次",
            "持续监控区域，出现新文字即朗读（三者互斥）",
            "框选屏幕任意区域，立即识别并朗读，每次触发都响应。",
            "先框选一个固定区域，之后随时按键读取该区域内容。",
            "持续监控区域内容变化，出现新文字立即朗读。",
            "框选区域实时识别，只显示最新出现的对话文字。",
            "智能去重相同文字，适合文字冒险 / 视觉小说类游戏。",
        )
        self.assertEqual(home.count('desc: "'), len(descs))
        for desc in descs:
            self.assertIn(f'desc: "{desc}"', home,
                          f"HomePage 卡片/分区描述丢失: {desc}")

    def test_visible_status_and_empty_states_kept(self):
        voice_tab = _read(QML_DIR / "SettingsVoiceTab.qml")
        self.assertIn('visible: page.statusText !== ""', voice_tab)
        voice = _read(QML_DIR / "VoicePage.qml")
        self.assertIn("page.deviceStatusText", voice)
        self.assertIn("page.modelStatus", voice)
        self.assertIn("page.modelPathText", voice)
        hw = _read(QML_DIR / "SettingsHotwordTab.qml")
        self.assertIn('placeholderText: "每行一条"', hw)
        self.assertNotIn('placeholderText: "每行一条。写成', hw)
        self.assertIn("暂无候选。在语音页识别后修改结果并点「保存修改」", hw)


if __name__ == "__main__":
    unittest.main()
