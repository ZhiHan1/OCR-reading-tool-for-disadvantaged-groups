"""模式清单唯一来源的守门测试（KB-PERF-044 D）。

历史问题：模式名散落在 6 处字面量里——`qt_web/api.py` 的 `MODES` /
`QUEUE_MODES` / 两张属性映射、`qt_web/main.py` 的五元组 + `ATTR_TO_MODE`、
`controllers/app_controller.py` 的 `SCAN_MODE_ATTRS`。新增/改名一个模式要改
6 个地方，漏一处就是「某个页面没接线」。

守的是：
1. 清单只在 `controllers/modes.py` 定义，其它模块**导入**而不是重写字面量；
2. 同向映射 `MODE_TO_ATTR` 与反向映射 `ATTR_TO_MODE` 仍然互逆；
3. 启动（`main.py`）与设置页刷新（`api.py::_apply_current`）读同一个入口
   `qt_web/modes.py`，不会读出两个默认值（F 项回归）。

运行：py -3.14 -m unittest tests.test_mode_table -v
"""
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


def _read(*parts) -> str:
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


def _strip_comments_and_strings(src: str) -> str:
    """去掉注释与字符串字面量：本项目多次因注释命中而误判结构断言。"""
    src = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
    src = re.sub(r"#[^\n]*", "", src)
    return src


class ModeTableTest(unittest.TestCase):
    """清单本身与两张映射。"""

    def test_modes_and_queue_modes(self):
        from controllers import modes

        self.assertEqual(modes.MODES, ("func1", "func2", "func3", "manga", "game"))
        self.assertEqual(modes.QUEUE_MODES, ("func1", "func2"))
        self.assertEqual(modes.ONE_SHOT_MODES, ("func1", "func2"))
        self.assertEqual(modes.SCAN_MODE_ATTRS,
                         ("func3", "manga_mode", "game_mode"),
                         "关闭时要等的扫描控制器集合不能变")

    def test_mode_attr_maps_are_inverse(self):
        from controllers.modes import ATTR_TO_MODE, MODE_TO_ATTR

        for mode, attr in MODE_TO_ATTR.items():
            self.assertEqual(ATTR_TO_MODE.get(attr), mode,
                             f"{mode} -> {attr} 的逆映射不对")

    def test_mode_attrs_covers_func2(self):
        from controllers.modes import MODE_ATTRS, MODE_TO_ATTR

        self.assertEqual(MODE_ATTRS["func2"], "func2")
        for mode, attr in MODE_TO_ATTR.items():
            self.assertEqual(MODE_ATTRS[mode], attr)

    def test_queue_mode_default_reads_yaml(self):
        from core.config_manager import load_defaults
        from controllers.modes import QUEUE_MODES, queue_mode_default

        tts = load_defaults()["tts"]
        for mode in QUEUE_MODES:
            self.assertEqual(queue_mode_default(mode),
                             bool(tts[f"{mode}_queue_mode"]))

    def test_legacy_reexports_still_work(self):
        """历史导入路径必须继续可用（F 项测试与外部脚本在用）。"""
        import controllers.modes as modes
        import qt_web.api as api
        from qt_web.api import queue_mode_default as api_default

        self.assertIs(api.QUEUE_MODES, modes.QUEUE_MODES)
        self.assertIs(api.MODES, modes.MODES)
        self.assertIs(api.MODE_TO_ATTR, modes.MODE_TO_ATTR)
        self.assertIs(api_default, modes.queue_mode_default)


class NoDuplicateLiteralTest(unittest.TestCase):
    """清单不得在其他模块重写一遍。"""

    def test_api_has_no_mode_literals(self):
        for parts in (("qt_web", "api.py"), ("controllers", "app_actions.py")):
            src = _strip_comments_and_strings(_read(*parts))
            for literal in ("(\"func1\", \"func2\", \"func3\", \"manga\", \"game\")",
                            "('func1', 'func2', 'func3', 'manga', 'game')",
                            "(\"func1\", \"func2\")", "('func1', 'func2')"):
                self.assertNotIn(literal, src,
                                 f"{'/'.join(parts)} 不得重写模式清单：{literal}")

    def test_main_has_no_mode_literals(self):
        src = _strip_comments_and_strings(_read("qt_web", "main.py"))
        self.assertNotIn("\"func1\", \"func2\", \"func3\", \"manga\", \"game\"", src,
                         "qt_web/main.py 不得重写模式清单")

    def test_app_controller_scan_attrs_comes_from_table(self):
        src = _strip_comments_and_strings(_read("controllers", "app_controller.py"))
        self.assertIn("mode_table.SCAN_MODE_ATTRS", src,
                      "SCAN_MODE_ATTRS 必须从 controllers/modes.py 取")
        self.assertNotIn("(\"func3\", \"manga_mode\", \"game_mode\")", src,
                         "app_controller.py 不得重写扫描属性元组")

    def test_api_and_main_use_the_same_entry(self):
        api_src = _read("qt_web", "api.py") + "\n" + _read("controllers", "app_actions.py")
        main_src = _read("qt_web", "main.py")
        self.assertIn("from qt_web.modes import enabled_map, queue_mode_map", api_src)
        self.assertIn("from qt_web.modes import enabled_map, queue_mode_map", main_src)
        self.assertIn("self.host.win._enabled = enabled_map(c)", api_src)
        self.assertIn("self.host.win._queue_mode = queue_mode_map(c)", api_src)
        self.assertIn("self._enabled = enabled_map(self.config)", main_src)
        self.assertIn("self._queue_mode = queue_mode_map(self.config)", main_src)


class ModeMapBehaviorTest(unittest.TestCase):
    """`qt_web/modes.py` 的两个字典读取函数。"""

    class _Cfg:
        def __init__(self, values=None):
            self.values = values or {}

        def get(self, *keys, default=None):
            return self.values.get(".".join(keys), default)

    def test_enabled_map_reads_ui_keys(self):
        from qt_web.modes import enabled_map

        cfg = self._Cfg({"ui.manga_enabled": False})
        flags = enabled_map(cfg)
        self.assertFalse(flags["manga"])
        self.assertTrue(flags["func1"], "缺省为启用")
        self.assertEqual(set(flags), {"func1", "func2", "func3", "manga", "game"})

    def test_queue_mode_map_reads_tts_keys(self):
        from qt_web.modes import queue_mode_map

        cfg = self._Cfg({"tts.func1_queue_mode": True})
        flags = queue_mode_map(cfg)
        self.assertTrue(flags["func1"])
        self.assertTrue(flags["func2"],
                        "config 没写该键时读 defaults.yaml：func2 默认排队")

    def test_queue_mode_map_falls_back_to_defaults(self):
        from controllers.modes import queue_mode_default
        from qt_web.modes import queue_mode_map

        flags = queue_mode_map(self._Cfg())
        for mode in ("func1", "func2"):
            self.assertEqual(flags[mode], queue_mode_default(mode),
                             f"{mode} 缺省值必须与 defaults.yaml 一致")


class ReadSwitchTest(unittest.TestCase):
    """E（KB-PERF-044）：朗读开关收口到 `BaseController._speak`。

    历史：func3 / 漫画 / 游戏直接 `self.tts.speak(...)`，绕开
    `BaseController._should_read()`，于是「朗读开关」只对 func1/func2 生效。
    现在三条扫描路径也必须经过同一个出口，且**不新增**扫描朗读开关
    （`READ_SWITCH_SECTION = None` = 始终朗读，行为不变）。
    """

    class _Tts:
        def __init__(self):
            self.calls = []

        def speak(self, text, interrupt=False, dedup=True, realtime=False):
            self.calls.append({"text": text, "interrupt": interrupt,
                              "dedup": dedup, "realtime": realtime})

    class _Cfg:
        def __init__(self, values=None):
            self.values = values or {}

        def get(self, *keys, default=None):
            return self.values.get(".".join(keys), default)

    def _controller(self, base, mode, label, config=None, translated=False):
        ctrl = base(object(), self._Tts(), object(), config or self._Cfg())
        ctrl.MODE = mode
        ctrl.LABEL = label
        ctrl.on_result = (lambda *a, **k: True) if translated else (lambda *a, **k: False)
        return ctrl

    def test_switch_location_is_declared_once(self):
        from controllers.base_controller import BaseController, ReadOnceController
        from controllers.func1_controller import Func1Controller
        from controllers.func2_controller import Func2Controller

        self.assertIsNone(BaseController.READ_SWITCH_SECTION,
                          "扫描模式没有朗读开关：None = 始终朗读")
        self.assertEqual(ReadOnceController.READ_SWITCH_SECTION, "recognition")
        for cls in (Func1Controller, Func2Controller):
            self.assertEqual(cls.READ_SWITCH_SECTION, "recognition",
                             f"{cls.__name__} 的朗读开关读 recognition 段")

    def test_manual_switch_off_skips_speaking(self):
        from controllers.base_controller import ReadOnceController

        cfg = self._Cfg({"recognition.func1_read": False})
        ctrl = self._controller(ReadOnceController, "func1", "功能1", cfg)
        ctrl._speak_or_translate("原文", interrupt_mode=True)
        self.assertEqual(ctrl.tts.calls, [], "朗读开关关闭时不得朗读")

    def test_manual_speaks_without_dedup(self):
        from controllers.base_controller import ReadOnceController

        ctrl = self._controller(ReadOnceController, "func2", "功能2", self._Cfg())
        ctrl._speak_or_translate("原文", interrupt_mode=True)
        self.assertEqual(len(ctrl.tts.calls), 1)
        self.assertEqual(ctrl.tts.calls[0]["dedup"], False,
                         "手动触发必须 dedup=False（重复点也要重读）")

    def test_translation_takeover_skips_speaking_manual(self):
        from controllers.base_controller import ReadOnceController

        ctrl = self._controller(ReadOnceController, "func1", "功能1",
                                self._Cfg(), translated=True)
        ctrl._speak_or_translate("原文")
        self.assertEqual(ctrl.tts.calls, [], "翻译已接管时不得朗读原文")

    def test_scan_mode_has_no_switch_behavior_unchanged(self):
        """扫描模式：即使 config 里写了 func3_read=False 也照读（不新增开关）。"""
        from controllers.base_controller import BaseController

        cfg = self._Cfg({"recognition.func3_read": False})
        ctrl = self._controller(BaseController, "func3", "功能3", cfg)
        ctrl._speak("原文", realtime=True, display="[功能3] 原文")
        self.assertEqual(len(ctrl.tts.calls), 1,
                         "扫描模式当前没有朗读开关，行为必须保持「始终朗读」")
        self.assertTrue(ctrl.tts.calls[0]["realtime"], "实时字幕仍带 realtime")

    def test_scan_mode_skips_when_translation_takes_over(self):
        from controllers.base_controller import BaseController

        ctrl = self._controller(BaseController, "manga", "漫画",
                                self._Cfg(), translated=True)
        ctrl._speak("原文")
        self.assertEqual(ctrl.tts.calls, [])

    def test_scan_controllers_do_not_call_tts_directly(self):
        """三个扫描子类不得再自己调 `tts.speak`，必须走 `_speak`。"""
        for path in ("controllers/func3_controller.py",
                     "controllers/manga_controller.py",
                     "controllers/game_mode_controller.py"):
            src = _strip_comments_and_strings(_read(*path.split("/")))
            self.assertNotIn("tts.speak(", src,
                             f"{path} 必须走 BaseController._speak（E/KB-PERF-044）")
            self.assertIn("self._speak(", src,
                          f"{path} 必须调用统一朗读出口 _speak")


if __name__ == "__main__":
    unittest.main()
