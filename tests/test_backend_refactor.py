"""控制器与翻译后端重构后的守门测试。

守的是 2026-11-05 那次「后端压缩与优化」改动里容易被后续修改破坏的约定：

1. ``func1`` / ``func2`` 继承 ``BaseController`` 后，三个行为必须保持和重构前一致：
   - ``_show_result`` 返回 True（翻译接管）时**不朗读**原文；
   - 朗读开关关闭时**不朗读**；
   - 朗读时一律 ``dedup=False``（手动触发，重复点也要重读）。
2. ``scan_mode_controller._read_stable_frames`` 的取值约束（1~10，非法值回退默认），
   func3 / 漫画 / 游戏三个子类共用同一份实现，不能再各自覆盖。
3. ``AppController`` 的 13 个懒构造属性必须仍然是**只读 property**。
4. ``GGUFTranslationModel._max_tokens_for`` 不能再有 256 的硬上限（KB-TR-003）。

运行：py -3.14 -m unittest tests.test_backend_refactor -v
"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


class _FakeTTS:
    def __init__(self):
        self.calls = []

    def speak(self, text, interrupt=False, dedup=True, realtime=False):
        self.calls.append({"text": text, "interrupt": interrupt, "dedup": dedup})


class _FakeOCR:
    def __init__(self, text="测试文字"):
        self.text = text

    def recognize(self, image):
        return self.text


class _FakeScreenshot:
    def capture_and_select(self):
        return (0, 0, 10, 10), object()

    def capture_region(self, region):
        return object()

    def select_region(self):
        return (0, 0, 10, 10)


class _Config:
    """最小配置桩：只实现 get(*keys, default=)"""

    def __init__(self, values=None):
        self.values = values or {}

    def get(self, *keys, default=None):
        return self.values.get(".".join(keys), default)


class ReadOnceControllerTest(unittest.TestCase):
    """func1 / func2 的朗读决策（重构前两份代码逐字相同，现在共用 _speak_or_translate）"""

    def _make(self, which, config=None, result_handled=False):
        from controllers.func1_controller import Func1Controller
        from controllers.func2_controller import Func2Controller

        tts = _FakeTTS()
        cls = Func1Controller if which == "func1" else Func2Controller
        ctrl = cls(_FakeOCR(), tts, _FakeScreenshot(), config if config is not None else _Config())
        ctrl.handled = result_handled
        ctrl.seen = []

        def on_result(mode, text, status, display):
            ctrl.seen.append({"mode": mode, "text": text, "status": status, "display": display})
            return ctrl.handled

        ctrl.on_result = on_result
        return ctrl, tts

    def test_mode_and_label_are_set(self):
        for which in ("func1", "func2"):
            ctrl, _ = self._make(which)
            self.assertEqual(ctrl.MODE, which)
            self.assertTrue(ctrl.LABEL)

    def test_translation_handled_skips_speaking(self):
        for which in ("func1", "func2"):
            ctrl, tts = self._make(which, result_handled=True)
            ctrl._speak_or_translate("你好")
            self.assertEqual(tts.calls, [], f"{which}: 翻译接管时不应朗读原文")
            self.assertEqual(len(ctrl.seen), 1)

    def test_read_switch_off_skips_speaking(self):
        for which in ("func1", "func2"):
            cfg = _Config({f"recognition.{which}_read": False})
            ctrl, tts = self._make(which, config=cfg)
            ctrl._speak_or_translate("你好")
            self.assertEqual(tts.calls, [], f"{which}: 朗读开关关闭时不应朗读")

    def test_speaks_without_dedup(self):
        for which in ("func1", "func2"):
            ctrl, tts = self._make(which)
            ctrl._speak_or_translate("你好", interrupt_mode=True)
            self.assertEqual(len(tts.calls), 1, f"{which}: 应朗读")
            call = tts.calls[0]
            self.assertEqual(call["text"], "你好")
            self.assertTrue(call["interrupt"])
            self.assertFalse(call["dedup"], f"{which}: 手动触发必须 dedup=False")

    def test_display_prefix_matches_label(self):
        for which in ("func1", "func2"):
            ctrl, _ = self._make(which)
            ctrl._speak_or_translate("你好")
            self.assertEqual(ctrl.seen[0]["display"], f"[{ctrl.LABEL}] 你好")

    def test_func1_execute_end_to_end(self):
        ctrl, tts = self._make("func1")
        ctrl.execute()
        self.assertEqual(len(tts.calls), 1)
        self.assertFalse(ctrl.is_busy)

    def test_func2_read_region_requires_region(self):
        ctrl, tts = self._make("func2")
        ctrl.read_region()
        self.assertEqual(tts.calls, [])
        ctrl.region = (0, 0, 10, 10)
        ctrl.read_region()
        self.assertEqual(len(tts.calls), 1)


class ScanModeStableFramesTest(unittest.TestCase):
    """_read_stable_frames 已上提到 ScanModeController，三个子类不应再各自覆盖"""

    def _make(self, cls_name):
        from controllers import func3_controller, game_mode_controller, manga_controller

        cls = {
            "func3": func3_controller.Func3Controller,
            "manga": manga_controller.MangaController,
            "game": game_mode_controller.GameModeController,
        }[cls_name]
        obj = cls.__new__(cls)
        return obj

    def test_subclasses_do_not_override(self):
        from controllers.scan_mode_controller import ScanModeController

        for name in ("func3", "manga", "game"):
            obj = self._make(name)
            self.assertIs(
                type(obj)._read_stable_frames,
                ScanModeController._read_stable_frames,
                f"{name} 不应再覆盖 _read_stable_frames",
            )

    def test_clamp_and_fallback(self):
        from controllers.scan_mode_controller import ScanModeController

        class Probe(ScanModeController):
            CONFIG_SECTION = "func3"
            DEFAULT_STABLE_FRAMES = 2

        probe = Probe.__new__(Probe)

        # scan_mode_controller 用的是 `from core.config_manager import get_config`，
        # 名字已绑定到它自己的模块命名空间，必须 patch 那里才生效。
        import controllers.scan_mode_controller as smc

        original = smc.get_config
        try:
            for raw, expected, why in (
                (0, 1, "0 视为『出现即读』→ 夹到 1"),
                (1, 1, "下限 1"),
                (3, 3, "正常值"),
                (10, 10, "上限 10"),
                (99, 10, "超上限夹到 10"),
                ("bad", 2, "非数字回退默认"),
                (None, 2, "None 回退默认"),
                (2.7, 2, "浮点截断为 2"),
                (True, 1, "bool 按 int 1 处理"),
            ):
                smc.get_config = lambda raw=raw: _Config({"ocr.func3.stable_frames": raw})
                self.assertEqual(
                    probe._read_stable_frames(), expected, f"输入 {raw!r}（{why}）"
                )
        finally:
            smc.get_config = original


class AppControllerAccessorTest(unittest.TestCase):
    """13 个懒构造属性必须仍是只读 property，且都有对应的 _make_ 方法"""

    def test_all_members_are_readonly_properties(self):
        from controllers.app_controller import AppController

        self.assertEqual(len(AppController.LAZY_MEMBERS), 13)
        for name in AppController.LAZY_MEMBERS:
            self.assertIsInstance(
                getattr(AppController, name, None), property, f"{name} 不是 property"
            )
            self.assertTrue(
                hasattr(AppController, "_make_" + name), f"{name} 缺少 _make_ 方法"
            )

    def test_property_is_readonly(self):
        from controllers.app_controller import AppController

        inst = AppController.__new__(AppController)
        inst._lazy = {}
        inst._build_lock = __import__("threading").RLock()
        with self.assertRaises(AttributeError):
            inst.func1 = object()


class MaxTokensTest(unittest.TestCase):
    """KB-TR-003：max_tokens 不能有 256 的硬上限

    注意：llama-cpp-python 里 `Llama.n_ctx` 是**方法**（`n_ctx()`），不是属性。
    第一版测试把它写成了属性，真机跑才发现 `int(<method>)` 抛 TypeError，
    所以下面同时覆盖「方法」与「属性」两种形态。
    """

    def _model(self, prompt_tokens, n_ctx=2048):
        from core.gguf_translation_model import GGUFTranslationModel

        fake = type("FakeLlama", (), {})()
        fake.tokenize = lambda data, add_bos=True, special=False: list(range(prompt_tokens))
        fake.n_ctx = lambda: n_ctx  # 真实形态：方法
        m = GGUFTranslationModel.__new__(GGUFTranslationModel)
        m.model = fake
        return m

    def test_long_text_is_not_capped_at_256(self):
        # 447 字实测需要 420 tokens；旧实现只给 256，必然截断
        m = self._model(278)
        self.assertGreater(m._max_tokens_for("x"), 256)

    def test_never_exceeds_context_window(self):
        m = self._model(1000)
        budget = m._max_tokens_for("x")
        self.assertLessEqual(1000 + budget, 2048)
        self.assertGreaterEqual(budget, 32)

    def test_short_text_still_gets_room(self):
        m = self._model(10)
        self.assertGreaterEqual(m._max_tokens_for("x"), 64)

    def test_n_ctx_property_form_also_works(self):
        """兼容把 n_ctx 实现成属性的其它版本 / 假对象"""
        from core.gguf_translation_model import GGUFTranslationModel

        class PropN:
            n_ctx = 1024

            def tokenize(self, *a, **k):
                return list(range(900))

        m = GGUFTranslationModel.__new__(GGUFTranslationModel)
        m.model = PropN()
        self.assertLessEqual(900 + m._max_tokens_for("x"), 1024)

    def test_tokenize_failure_falls_back(self):
        from core.gguf_translation_model import GGUFTranslationModel

        class Boom:
            def n_ctx(self):
                return 2048

            def tokenize(self, *a, **k):
                raise RuntimeError("boom")

        m = GGUFTranslationModel.__new__(GGUFTranslationModel)
        m.model = Boom()
        self.assertGreaterEqual(m._max_tokens_for("短" * 100), 32)


class ConfigDefaultsCacheTest(unittest.TestCase):
    """load_defaults 现在走 lru_cache，必须仍返回可以自由修改的独立副本"""

    def test_returns_independent_copies(self):
        from core.config_manager import load_defaults

        a = load_defaults()
        b = load_defaults()
        self.assertEqual(a, b)
        a.setdefault("tts", {})["rate"] = 999
        self.assertNotEqual(a, b, "改副本不应影响下一次的结果")
        self.assertNotIn("_probe", b)


class QueueModeDefaultTest(unittest.TestCase):
    """``tts.<mode>_queue_mode`` 的默认值只有一处来源：``defaults.yaml``
    （KB-PERF-044 F）。

    历史缺陷：``qt_web/main.py`` 初始化写 ``default=True``，而
    ``qt_web/api.py::_apply_current`` 写 ``default=(mode == 'func2')``。当
    config.yaml 里没有该键时，启动后 func1 是「排队」，设置页一保存就变
    「打断当前朗读」——同一个键在两个入口读出两个值。
    """

    def test_defaults_come_from_yaml(self):
        from core.config_manager import load_defaults
        from qt_web.api import QUEUE_MODES, queue_mode_default

        tts = load_defaults()["tts"]
        for mode in QUEUE_MODES:
            self.assertEqual(
                queue_mode_default(mode), bool(tts[f"{mode}_queue_mode"]),
                f"{mode} 的默认值必须与 defaults.yaml 一致",
            )

    def test_shipped_defaults(self):
        """锁住产品意图：功能1 打断（false），功能2 排队（true）。"""
        from qt_web.api import queue_mode_default

        self.assertFalse(queue_mode_default("func1"),
                         "功能1 默认应「打断当前朗读」")
        self.assertTrue(queue_mode_default("func2"),
                        "功能2 默认应「排队朗读」")

    @staticmethod
    def _slice(src, start, end):
        """截取 `start` 到 `end`（含）之间的源码片段。"""
        i = src.index(start)
        j = src.index(end, i)
        return src[i:j + len(end)]

    def test_main_init_reads_default_table(self):
        """main.py 初始化 ``self._queue_mode`` 必须走唯一入口，不得写死值。

        KB-PERF-044 D 之后，启动与设置页刷新都走 ``qt_web/modes.queue_mode_map``；
        默认值仍读 defaults.yaml（F 项）。
        """
        with open(os.path.join(ROOT, "qt_web", "main.py"), encoding="utf-8") as f:
            src = f.read()
        self.assertIn("self._queue_mode = queue_mode_map(self.config)", src,
                      "main.py 队列模式初始化必须走 queue_mode_map")
        self.assertNotIn("_queue_mode = {", src,
                         "main.py 不得再自己拼字典/写字面量默认值")
        with open(os.path.join(ROOT, "qt_web", "modes.py"), encoding="utf-8") as f:
            modes_src = f.read()
        self.assertIn("queue_mode_default", modes_src,
                      "queue_mode_map 必须读 defaults.yaml")

    def test_apply_current_reads_default_table(self):
        """app_actions.py 的 _apply_current 同样必须走唯一入口。"""
        with open(os.path.join(ROOT, "qt_web", "api.py"), encoding="utf-8") as f:
            src = f.read()
        with open(os.path.join(ROOT, "controllers", "app_actions.py"), encoding="utf-8") as f:
            src += "\n" + f.read()
        self.assertIn("self.host.win._queue_mode = queue_mode_map(c)", src,
                      "app_actions.py _apply_current 必须走 queue_mode_map")
        self.assertNotIn("default=(mode", src,
                         "api.py/app_actions.py 不得再写 default=(mode=='func2') 这类字面量")
        self.assertNotIn("mode+'_queue_mode', default=", src,
                         "队列模式默认值不得再散落在 api.py/app_actions.py")


class LazyTranslationServiceTest(unittest.TestCase):
    """S1（KB-PERF-043）：启动期不得构造多后端翻译服务。

    ``TranslationService.__init__`` 会 ``import_module`` 四个后端；旧
    ``qt_web/main.py`` 构造 ``TranslationManager`` 时直接传
    ``self.app.translation_service`` / ``self.app.tts_service``，属性访问即
    强制构造懒成员（``AppController.LAZY_MEMBERS``）。
    """

    def _fake_config(self):
        class _Cfg:
            def get(self, section, key, default=None):
                return default

        return _Cfg()

    def test_constructor_does_not_call_the_factory(self):
        from controllers.translation_manager import TranslationManager

        calls = []

        def factory():
            calls.append(1)
            return object()

        tm = TranslationManager(self._fake_config(),
                                tts_service=None,
                                translation_service_factory=factory)
        self.assertEqual(calls, [], "构造时不得解析翻译服务")
        self.assertIsNone(tm._translation_service)

    def test_service_is_resolved_once_on_first_use(self):
        from controllers.translation_manager import TranslationManager

        made = object()
        calls = []

        def factory():
            calls.append(1)
            return made

        tm = TranslationManager(self._fake_config(),
                                translation_service_factory=factory)
        self.assertIs(tm.translation_service, made)
        self.assertIs(tm.translation_service, made, "再次访问应复用同一实例")
        self.assertEqual(calls, [1], "工厂只应被调用一次")

    def test_explicit_service_is_returned_as_is(self):
        from controllers.translation_manager import TranslationManager

        made = object()
        tm = TranslationManager(self._fake_config(), translation_service=made)
        self.assertIs(tm.translation_service, made)

    def test_main_init_does_not_touch_app_services(self):
        """主窗口初始化不得提前访问 ``app.tts_service`` / 传实例。"""
        with open(os.path.join(ROOT, "qt_web", "main.py"), encoding="utf-8") as f:
            src = f.read()
        start = "self.translation_manager = TranslationManager("
        block = src[src.index(start):src.index("self.bridge = SignalBridge()")]
        self.assertNotIn("self.app.tts_service", block,
                         "初始化 TranslationManager 不得访问 app.tts_service"
                         "（当前 tts 不参与翻译流程，访问只会强制构造懒成员）")
        self.assertNotIn("translation_service=self.app", block,
                         "不得把 app.translation_service 实例直接传入"
                         "（属性访问会提前构造四后端），应传惰性工厂")


class ShutdownBudgetTest(unittest.TestCase):
    """Q2（KB-PERF-043）：三个扫描线程的等待必须共享一个总预算。

    旧实现 ``for attr in SCAN_MODE_ATTRS: _wait_for_thread_stop(timeout=2.0)``
    是串行等待，最坏 3×2.0 = 6.0 s。改为共享截止时间后总预算 2.0 s，
    前面的线程超时后，后面的只能拿到剩余时间。
    """

    def test_scan_thread_wait_uses_shared_deadline(self):
        import threading

        import controllers.app_controller as ac_mod

        class _FakeTime:
            t = 0.0

            def monotonic(self):
                return self.t

        fake = _FakeTime()
        rec = []
        delays = {"func3": 1.5, "manga_mode": 1.0, "game_mode": 1.0}

        class _FakeCtl:
            def __init__(self, delay):
                self.delay = delay

            def _wait_for_thread_stop(self, timeout=2.0):
                rec.append(round(timeout, 3))
                fake.t += min(self.delay, timeout)
                return True

        ac = ac_mod.AppController.__new__(ac_mod.AppController)
        ac._lazy = {}
        ac._build_lock = threading.RLock()
        ac.config = None
        ac.stop_all = lambda: None
        ac._built = lambda name: (_FakeCtl(delays[name])
                                  if name in ac.SCAN_MODE_ATTRS else None)

        original_time = ac_mod.time
        ac_mod.time = fake
        try:
            ac.shutdown()
        finally:
            ac_mod.time = original_time

        self.assertTrue(rec, "至少应等待一个已构造的扫描线程")
        self.assertLessEqual(
            sum(rec), 2.6,
            "扫描线程等待必须共享 2.0 s 总预算，不能各等 2.0 s（最坏 6.0 s）")
        self.assertLess(rec[-1], 1.0, "后续等待应使用剩余预算")


class WorkerStopWakeupTest(unittest.TestCase):
    """Q4b（KB-PERF-043）：停止工作线程不得再等满 1.0 s 队列轮询。

    实测（tools/measure_start_close.py）关闭链里 stop_worker 占 848~884 ms，
    几乎全是 `request_queue.get(timeout=1.0)` 的空转；投停止哨兵后应回到毫秒级。
    """

    class _Cfg:
        def get(self, *args, **kwargs):
            return kwargs.get("default")

    def _manager(self):
        from controllers.translation_manager import TranslationManager

        return TranslationManager(self._Cfg(), translation_service=object())

    def test_stop_worker_returns_quickly_on_idle_worker(self):
        import time

        tm = self._manager()
        tm.start_worker()
        time.sleep(0.05)
        started = time.perf_counter()
        tm.stop_worker()
        elapsed = time.perf_counter() - started
        self.assertFalse(tm._worker_thread.is_alive(), "工作线程必须退出")
        self.assertLess(elapsed, 0.3,
                        f"必须靠哨兵唤醒，不能等队列轮询（实测 {elapsed * 1000:.0f} ms）")

    def test_stop_sentinel_does_not_leak_into_next_run(self):
        import time

        tm = self._manager()
        tm.start_worker()
        time.sleep(0.05)
        tm.stop_worker()
        tm.start_worker()
        time.sleep(0.08)
        self.assertTrue(tm._worker_thread.is_alive(),
                        "重启后线程不得被残留哨兵立刻打死")
        tm.stop_worker()


if __name__ == "__main__":
    unittest.main()


class OnDemandBackendRegistrationTest(unittest.TestCase):
    """S4（KB-PERF-043）：构造 TranslationService 不得一次导入全部后端。

    实测（tools/measure_close_path.py 同口径）：``import custom_openai`` 约
    122~134 ms，而多数会话只用 GGUF。构造期只注册配置指定的后端，其余在
    首次被加载/查询时才 ``ensure_backend``。
    """

    def _fresh(self):
        from core.translation_service import TranslationService

        saved = dict(TranslationService.AVAILABLE_MODELS)
        TranslationService.AVAILABLE_MODELS.clear()
        self.addCleanup(lambda: (TranslationService.AVAILABLE_MODELS.clear(),
                                 TranslationService.AVAILABLE_MODELS.update(saved)))
        return TranslationService

    def test_constructor_registers_only_requested_backend(self):
        TS = self._fresh()
        svc = TS(model_name="gguf")
        self.assertEqual(list(svc.AVAILABLE_MODELS), ["gguf"],
                         "构造期只应注册配置指定的后端")
        self.assertIn("gguf", svc.AVAILABLE_MODELS)

    def test_ensure_backend_is_idempotent(self):
        TS = self._fresh()
        TS.ensure_backend("gguf")
        first = TS.AVAILABLE_MODELS["gguf"]
        TS.ensure_backend("gguf")
        self.assertIs(TS.AVAILABLE_MODELS["gguf"], first, "重复调用应返回同一类")

    def test_ensure_backend_registers_other_backend_on_demand(self):
        TS = self._fresh()
        TS(model_name="gguf")
        self.assertNotIn("google", TS.AVAILABLE_MODELS,
                         "未用到的后端不应提前注册")
        TS.ensure_backend("google")
        self.assertIn("google", TS.AVAILABLE_MODELS,
                      "按需请求的后端应能注册成功")

    def test_unknown_backend_is_none(self):
        TS = self._fresh()
        self.assertIsNone(TS.ensure_backend("no_such_backend"))
