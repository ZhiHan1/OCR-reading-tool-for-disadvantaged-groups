"""自绘 tooltip 机制与说明文字迁移的守门测试（P3）。

守三件事：
1. 机制正确：事件委托只挂一次（document）、浮层懒创建并挂 body、
   hover 400ms / focus 立即 / Esc·滚动·点击·切页隐藏、定位夹在视口内；
2. 可访问性：真实按钮触发器、aria-label / aria-describedby、正文 ≥12.5px、
   对比色用 --t1/--t2、不破坏全局 user-select:none；
3. 迁移边界：原理/参数/技术说明进 tooltip，破坏性后果、使用前提、
   动态状态与错误反馈、弹窗说明、placeholder 等必须仍常显。
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "qt_web" / "web"


def _read(rel: str) -> str:
    return (WEB / rel).read_text(encoding="utf-8")


def _components_js() -> str:
    return _read("js/ui/components.js")


def _components_css() -> str:
    return _read("css/components.css")


def _settings_js() -> str:
    return _read("js/pages/settings.js")


def _voice_js() -> str:
    return _read("js/pages/voice.js")


def _tts_js() -> str:
    return _read("js/pages/tts.js")


def _translate_js() -> str:
    return _read("js/pages/translate.js")


def _app_js() -> str:
    return _read("js/app.js")


def _index_html() -> str:
    return _read("index.html")


def _tip_css_block() -> str:
    css = _components_css()
    start = css.find("#tip-pop")
    assert start >= 0, "components.css 缺少 #tip-pop 样式"
    return css[start:]


class TooltipMechanismTest(unittest.TestCase):
    """机制与事件契约。"""

    def test_info_button_is_real_focusable_button(self):
        js = _components_js()
        self.assertIn("function info(", js)
        self.assertIn("function bindTips(", js)
        self.assertIn("info: info,", js)
        self.assertIn("bindTips: bindTips,", js)
        self.assertIn('<button type="button" class="info-btn"', js)
        self.assertIn("data-tip=", js)
        self.assertIn("aria-label=", js)

    def test_document_delegation_is_idempotent(self):
        js = _components_js()
        self.assertIn("let tipsBound = false;", js)
        self.assertRegex(js, r"if\s*\(tipsBound\)\s*return;")
        self.assertIn('document.addEventListener("mouseover"', js)
        self.assertIn('document.addEventListener("mouseout"', js)
        self.assertIn('document.addEventListener("focusin"', js)
        self.assertIn('document.addEventListener("focusout"', js)
        self.assertIn('document.addEventListener("keydown"', js)
        self.assertIn('document.addEventListener("scroll"', js)
        self.assertIn('document.addEventListener("click"', js)
        self.assertIn('A.bridge.on("page-changed"', js)

    def test_hover_delay_and_focus_immediate(self):
        js = _components_js()
        self.assertRegex(js, r"TIP_DELAY_MS\s*=\s*400")
        # focusin 直接 showTip，不经过 scheduleTip 的 400ms 定时器
        focusin = js.split('document.addEventListener("focusin"', 1)[1].split("});", 1)[0]
        self.assertIn("showTip(el)", focusin)
        self.assertNotIn("scheduleTip", focusin)

    def test_escape_scroll_click_page_change_hide(self):
        js = _components_js()
        self.assertIn('if (e.key === "Escape") hideTip();', js)
        scroll = js.split('document.addEventListener("scroll"', 1)[1].split("});", 1)[0]
        self.assertIn("hideTip()", scroll)
        self.assertRegex(scroll, r"},\s*true\);")
        click = js.split('document.addEventListener("click"', 1)[1].split("});", 1)[0]
        self.assertIn("hideTip()", click)
        page = js.split('A.bridge.on("page-changed"', 1)[1].split("});", 1)[0]
        self.assertIn("hideTip()", page)

    def test_uses_text_content_from_dataset_tip_without_cached_node(self):
        js = _components_js()
        self.assertIn("const text = el.dataset.tip;", js)
        self.assertIn("pop.textContent = text;", js)
        self.assertNotIn("innerHTML", js.split("function tipPop()", 1)[1].split("function hideTip()", 1)[0])
        # 事件委托每次从 e.target.closest 取节点，不按 .info-btn 逐个绑定
        self.assertEqual(js.count("querySelectorAll"), 1,
                         "只应通过 clearDescribed 清 aria-describedby，不缓存按钮节点")

    def test_pop_lazy_created_and_appended_to_body(self):
        js = _components_js()
        self.assertIn('document.getElementById("tip-pop")', js)
        self.assertIn('pop.id = "tip-pop";', js)
        self.assertIn('pop.setAttribute("role", "tooltip");', js)
        self.assertIn("pop.hidden = true;", js)
        self.assertIn("document.body.appendChild(pop);", js)
        # 不在 index.html 里静态写浮层
        self.assertNotIn("tip-pop", _index_html())
        # bindTips 不提前创建浮层（真正懒创建）
        bind = js.split("function bindTips()", 1)[1].split("/* 第二个参数", 1)[0]
        self.assertNotIn("tipPop()", bind)

    def test_placement_below_above_and_clamped(self):
        js = _components_js()
        block = js.split("function placeTip(", 1)[1].split("function showTip(", 1)[0]
        self.assertIn("const margin = 8;", block)
        self.assertIn("r.bottom + gap", block)
        self.assertIn("r.top - pr.height - gap", block)
        self.assertIn("vh - margin", block)
        self.assertIn("Math.max(margin, Math.min(left, vw - pr.width - margin))", block)
        self.assertIn('pop.style.left', block)
        self.assertIn('pop.style.top', block)

    def test_bindtips_called_once_at_boot(self):
        app = _app_js()
        self.assertEqual(app.count("A.components.bindTips()"), 1,
                         "app.js 只能调用一次 bindTips()")
        self.assertIn("A.components.bindCommon(document);\n    A.components.bindTips();", app)


class TooltipAccessibilityCssTest(unittest.TestCase):
    """低视力可读性与交互样式。"""

    def test_trigger_and_pop_styles(self):
        css = _components_css()
        self.assertIn(".info-btn", css)
        block = _tip_css_block()
        self.assertRegex(block, r"position:\s*fixed;")
        self.assertRegex(block, r"z-index:\s*10000;")
        self.assertRegex(block, r"pointer-events:\s*auto;")
        self.assertRegex(block, r"max-width:\s*320px;")
        self.assertRegex(block, r"font-size:\s*12\.5px;")
        self.assertRegex(block, r"line-height:\s*1\.5;")
        self.assertRegex(block, r"white-space:\s*normal;")
        self.assertRegex(block, r"border-radius:\s*\d+px;")
        self.assertRegex(block, r"border:\s*1px\s+solid\s+var\(--line-strong\);")
        self.assertRegex(block, r"color:\s*var\(--t1\);")
        self.assertRegex(block, r"background:\s*var\(--modal-bg\);")

    def test_reduced_motion_and_no_text_select_override(self):
        css = _components_css()
        block = _tip_css_block()
        self.assertIn("@media (prefers-reduced-motion: reduce)", block)
        self.assertIn("transition: none;", block)
        self.assertNotIn("user-select: text", block)
        self.assertNotIn("user-select: auto", block)
        layout = _read("css/layout.css")
        self.assertRegex(layout, r"user-select:\s*none;")
        self.assertRegex(layout, r"body\s+\*\s*\{[^}]*user-select:\s*none;")

    def test_js_respects_reduced_motion(self):
        js = _components_js()
        self.assertIn("prefers-reduced-motion: reduce", js)
        self.assertIn("if (reduceMotion())", js)


class TooltipMigrationTest(unittest.TestCase):
    """说明文字迁入 data-tip，必须常显的内容仍在。"""

    def _assert_info_label(self, src, label, where):
        self.assertIn('C.info(', src, where + " 应使用 C.info()")
        self.assertIn(label, src, where + " 缺少说明标签 " + label)

    def test_settings_technical_hints_migrated(self):
        js = _settings_js()
        labels = [
            "队列模式说明", "去重设置说明", "相似度检测说明",
            "漫画模式设置说明", "游戏模式设置说明", "推理设备说明",
            "计算设备状态说明", "语音来源说明", "测试按钮说明",
            "翻译模型说明", "OCR 翻译集成说明", "识别设置说明",
            "剪贴板复制说明", "朗读原文说明", "正式词表说明",
            "候选词说明", "毛玻璃效果说明", "请求体模板占位符说明",
        ]
        for label in labels:
            self._assert_info_label(js, label, "settings.js/" + label)
        self.assertIn("function deviceHint(", js)
        self.assertIn("function voiceSourceTip(", js)
        self.assertIn("const deviceOptions", js)

    def test_dynamic_tips_updated(self):
        settings = _settings_js()
        self.assertIn('id: "set-device-hint"', settings)
        self.assertIn("tip.dataset.tip = deviceHint(dev.value);", settings)
        self.assertIn("devTip.dataset.tip = deviceHint(sel.value);", settings)
        self.assertIn('id: "vs-source-tip"', settings)
        self.assertIn("srcTip.dataset.tip = voiceSourceTip(isEdge);", settings)

        voice = _voice_js()
        self.assertIn("id: 'asr-engine-info'", voice)
        self.assertIn("engineCaption(engine)", voice)
        self.assertIn("engineInfo.dataset.tip = engineCaption(selected);", voice)
        self.assertNotIn('id="asr-engine-caption"', voice)

    def test_voice_and_tts_and_translate_migrated(self):
        voice = _voice_js()
        for label in ("麦克风列表说明", "识别引擎说明", "闲置退出说明", "闲置释放模型说明"):
            self._assert_info_label(voice, label, "voice.js/" + label)
        self.assertNotIn("model-caption", voice)

        tts = _tts_js()
        for label in ("语音参数说明", "试听与导出说明", "文件名占位符说明"):
            self._assert_info_label(tts, label, "tts.js/" + label)
        self.assertNotIn("要合成语音的文字内容", tts)

        tr = _translate_js()
        self.assertNotIn('"输入要翻译的文字"', tr)
        self.assertNotIn("翻译结果（只读）", tr)
        self.assertIn("请先输入要翻译的文字", tr, "动态错误提示仍必须保留")

    def test_mandatory_always_visible_texts_remain(self):
        settings = _settings_js()
        voice = _voice_js()
        tts = _tts_js()
        all_src = settings + voice + tts
        keep_texts = [
            "关闭队列模式后，新的朗读请求会立即打断当前正在进行的朗读",
            "需要联网，首次合成稍有延迟；失败会自动回退到本机语音",
            "悬浮麦克风卡住时，按住此按钮将结束旧任务并重新录音。",
            "结果框默认只读，避免误触改字；需要纠正错误时点「✏️ 编辑」",
            "自动输入前先在目标应用点好输入光标；识别结果不会自动回车发送。",
            "分段停顿不会结束整轮发言；自动模式先等您开口，再按整轮静音判定，15 秒未开口会暂停。",
            "支持单键、Ctrl/Alt/Shift/Win 组合键；按 ESC 取消，设置后自动保存",
            "投放位置：模型/翻译/。放入 GGUF 文件后自动加入列表，选择并启用即可。",
            "仅用于 OCR 识别后的自动翻译（翻译页面有独立的语言选择）",
            "💡 仅支持 llama.cpp 的 GGUF 格式。模型越大翻译质量越好，但占用内存也更多。",
        ]
        for text in keep_texts:
            self.assertIn(text, all_src, "必须常显的文字被移走了: " + text)
        # 弹窗破坏性 desc 模板与 3 个调用点
        self.assertIn("modal-desc", settings)
        self.assertGreaterEqual(settings.count("confirmReset("), 4,
                                "confirmReset 模板 + 调用点都应保留")
        # 在线服务帮助仍常显
        self.assertIn('id="om-help"', settings)
        self.assertIn("class=\"modal-note\"", settings)
        # placeholder 仍保留
        self.assertIn('placeholder="在此输入要朗读的文字…"', tts)
        self.assertIn('placeholder="在此输入或粘贴要翻译的内容…"', _translate_js())
        self.assertIn('placeholder="翻译结果将显示在这里…"', _translate_js())
        # 页面顶部 desc / SectionHead 副标题 / FuncCard 描述仍常显
        self.assertIn('desc: "输入文字，试听或导出为 MP3"', tts)
        self.assertIn('desc: "识别或输入文字，翻译为指定语言"', _translate_js())
        home = _read("js/pages/home.js")
        self.assertIn("C.sectionHead(", home)
        self.assertIn("desc: m.desc", home)

    def test_dynamic_status_ids_remain(self):
        all_src = (_settings_js() + _voice_js() + _tts_js()
                   + _translate_js() + _components_js() + _app_js()
                   + _read("js/ui/result.js"))
        ids = [
            "local-hint", "online-msg", "model-hint", "hw-msg", "hw-count",
            "tts-status", "tr-status", "talk-status", "asr-device-status",
            "asr-engine-status", "asr-model-status", "asr-model-path",
            "asr-delivery-status", "status-text", "om-test-msg",
        ]
        for el_id in ids:
            self.assertIn(el_id, all_src, "动态状态元素缺失: #" + el_id)

    def test_engine_caption_anchor_kept(self):
        voice = _voice_js()
        self.assertRegex(voice, r"function engineCaption\(engine\)")
        self.assertIn("engineCaption(engine)", voice)
        self.assertIn("SenseVoice INT8", voice)
        self.assertIn("paraformer_onnx", voice)


class TooltipVersionTest(unittest.TestCase):
    def test_index_has_24_bumped_versions(self):
        html = _index_html()
        versions = re.findall(r"\?v=([0-9a-z]+)", html)
        self.assertEqual(len(versions), 24, f"应有 24 处 ?v=，实际 {len(versions)}")
        self.assertEqual(set(versions), {"20261223b"},
                         f"版本号应统一为 20261223b，实际 {sorted(set(versions))}")


if __name__ == "__main__":
    unittest.main()
