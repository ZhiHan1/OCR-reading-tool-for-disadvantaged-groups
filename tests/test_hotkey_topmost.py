"""守门测试：全局快捷键失效重装（KB-HK-001）+ 悬浮窗始终置顶（KB-WEB-011）。

两条用户故障：

① **快捷键长时间不用 / 休眠唤醒后不识别**
   根因不是「注册丢了」，而是 `WH_KEYBOARD_LL` 钩子被 Windows 静默摘除：
   - 回调没在 `LowLevelHooksTimeout`（默认 5 s）内返回 → 系统移除钩子不报错；
   - 休眠唤醒、驱动复位、权限更高的前台窗口都会触发；
   - keyboard 库把句柄存在局部变量里，既不能重装，也没有存活检测；
   - 休眠期间丢掉的 keyup 会留下「幽灵按键」，之后任何组合都匹配不上。
   修法：自建钩子（句柄可重装）+ 注入式 F24 探针（2 s 一次，钩子内吞掉）
   + 唤醒时主动重建 + 重装/恢复时清空按键状态。

② **悬浮麦克风窗被别的窗口压到最底部，点了也回不来**
   根因：窗口是 `WS_EX_NOACTIVATE`，点击**不会**让 Windows 调整 z 序；
   而 `Qt.WindowStaysOnTopHint` 只是初始样式，另一个 topmost 窗口（游戏浮层、
   播放器）抢到 topmost 带头部之后，它就一直被压在下面。
   修法：低频守卫检测「样式丢失 / 被置顶窗口遮挡」，用
   `SetWindowPos(HWND_TOPMOST, SWP_NOACTIVATE)` 主动重申置顶。
"""
import ast
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _read(*parts) -> str:
    return (ROOT.joinpath(*parts)).read_text(encoding='utf-8')


class _Harness:
    """匹配器 + 回调记录；模拟引擎 dispatch 线程「命中就调回调」。"""

    def __init__(self):
        from qt_web.hotkey_engine import HotkeyMatcher

        self.matcher = HotkeyMatcher()
        self.fired = []

    def bind(self, mapping):
        bindings = {}
        for name, value in mapping.items():
            bindings[name] = (value, (lambda n=name: self.fired.append(n)))
        return self.matcher.bind(bindings)

    def feed(self, kind, vk, scan):
        hits = self.matcher.feed(kind, vk, scan)
        for binding in hits:
            binding.callback()
        return hits

    def reset(self):
        self.matcher.reset()

    @property
    def bindings(self):
        return self.matcher.bindings


class _FakeTimer:
    """替身 QTimer：只记录 interval，避免单测去建真的事件循环。"""

    def __init__(self, interval=2000):
        self._interval = int(interval)
        self.changes = []

    def interval(self):
        return self._interval

    def setInterval(self, ms):
        self._interval = int(ms)
        self.changes.append(int(ms))


def _fake_engine(bindings=None):
    """不装真钩子，只复用 HotkeyEngine._tick 的空闲闸门判定。"""
    from qt_web.hotkey_engine import HotkeyEngine, HotkeyMatcher, IdleGate

    class _Engine(HotkeyEngine):
        def __init__(self):      # 不调 super().__init__：不装钩子、不建 QTimer
            pass

    engine = _Engine()
    engine.matcher = HotkeyMatcher()
    engine.matcher.bind({'func1_trigger': ('f2', lambda: None)}
                        if bindings is None else bindings)
    engine._gate = IdleGate()
    engine._stopping = False
    engine._hook = object()
    engine._hook_thread = type('_T', (), {'is_alive': lambda self: True})()
    engine._probe_sent = 0.0
    engine._probe_seen = 0.0
    engine._misses = 0
    engine._restarts = 0
    engine._last_probe_tick = None
    engine._real_input_seen = False
    engine._timer = _FakeTimer()
    engine.probes = 0
    engine.reinstalls = []

    def send_probe():
        engine.probes += 1
        return 2

    engine._send_probe = send_probe
    engine._reinstall = lambda reason: engine.reinstalls.append(reason)
    return engine


class HotkeyIdleGateTest(unittest.TestCase):
    """KB-HK-002：用户离开后必须停发探针，否则屏幕永远不熄。

    探针是 SendInput 注入，Windows 把它也当成一次输入；只要不停，空闲计时器
    每 2 秒被清零一次，「到点熄屏」就永远不会发生。
    """

    def test_input_after_handles_tick_wraparound(self):
        from qt_web.hotkey_engine import input_after

        self.assertTrue(input_after(100, None), '还没发过探针时视为有输入')
        self.assertTrue(input_after(120, 100))
        self.assertFalse(input_after(100, 120), '输入在探针之前 = 没人在用')
        self.assertFalse(input_after(100, 100), '探针自身的输入不算真实输入')
        # GetTickCount 约 49.7 天回绕，跨过零点仍要判断正确
        self.assertTrue(input_after(20, 0xFFFFFFF0))
        self.assertFalse(input_after(0xFFFFFFF0, 20))

    def test_gate_closes_after_quiet_cycles(self):
        from qt_web.hotkey_engine import IdleGate

        gate = IdleGate()
        self.assertEqual(gate.quiet_after_ticks, 2)
        self.assertFalse(gate.note_cycle())
        self.assertTrue(gate.note_cycle(), '连续 2 个空闲周期就该安静')
        gate.quiet = True
        self.assertFalse(gate.note_cycle(), '已经安静后不再重复触发')
        gate.note_input()
        self.assertEqual(gate.idle_ticks, 0, '真实输入必须把空闲计数清零')

    def test_tick_stops_probing_when_no_real_input(self):
        from unittest import mock

        engine = _fake_engine()
        with mock.patch('qt_web.hotkey_engine.last_input_tick', return_value=5000):
            engine._tick()                 # 首个周期：发一次探针
            self.assertEqual(engine.probes, 1)
            engine._probe_sent = 0.0
            engine._tick()                 # 第 1 个空闲周期
            engine._probe_sent = 0.0
            engine._tick()                 # 第 2 个空闲周期 -> 安静
            self.assertTrue(engine._gate.quiet)
            self.assertEqual(engine._timer.interval(), 500)
            sent = engine.probes
            for _ in range(8):
                engine._tick()
            self.assertEqual(engine.probes, sent, '安静态绝不能再注入探针')

    def test_tick_resumes_on_real_input(self):
        from unittest import mock

        engine = _fake_engine()
        with mock.patch('qt_web.hotkey_engine.last_input_tick', return_value=5000):
            engine._tick()
            engine._probe_sent = 0.0
            engine._tick()
            engine._probe_sent = 0.0
            engine._tick()
            self.assertTrue(engine._gate.quiet)
            sent = engine.probes
            engine._real_input_seen = True      # 钩子看到了真实按键
            engine._tick()
            self.assertFalse(engine._gate.quiet)
            self.assertEqual(engine.probes, sent + 1, '回来后要补一次探针确认钩子')
            self.assertEqual(engine._timer.interval(), 1400)

    def test_no_bindings_never_probes(self):
        """暂停/关闭热键时没有需要自愈的钩子，不许再碰空闲计时器。"""
        engine = _fake_engine(bindings={})
        for _ in range(5):
            engine._tick()
        self.assertEqual(engine.probes, 0)


class HotkeyMatcherTest(unittest.TestCase):
    """匹配语义必须与 keyboard.add_hotkey 对齐（含修饰键严格相等）。"""

    def _harness(self, mapping):
        h = _Harness()
        h.bind(mapping)
        return h

    def test_single_key_fires_on_down_only(self):
        h = self._harness({'func1_trigger': 'f2'})
        self.assertEqual(len(h.feed('down', 0x71, 60)), 1)
        self.assertEqual(h.fired, ['func1_trigger'])
        # 松开不重复触发
        self.assertEqual(h.feed('up', 0x71, 60), [])
        self.assertEqual(h.fired, ['func1_trigger'])

    def test_modifier_must_be_pressed(self):
        h = self._harness({'func1_trigger': 'ctrl+f1'})
        # 不按 ctrl 直接按 F1：不该触发
        self.assertEqual(h.feed('down', 0x70, 59), [])
        self.assertEqual(h.fired, [])
        # 按下 ctrl 再按 F1：触发
        h.feed('down', 0x11, 29)
        self.assertEqual(len(h.feed('down', 0x70, 59)), 1)
        self.assertEqual(h.fired, ['func1_trigger'])

    def test_extra_modifier_blocks_match(self):
        """按住 shift 时 ctrl+f1 不应触发（否则会和输入法的组合冲突）。"""
        h = self._harness({'func1_trigger': 'ctrl+f1'})
        h.feed('down', 0x11, 29)      # ctrl
        h.feed('down', 0x10, 42)      # shift
        self.assertEqual(h.feed('down', 0x70, 59), [])
        self.assertEqual(h.fired, [])

    def test_release_clears_state(self):
        h = self._harness({'func1_trigger': 'ctrl+f1'})
        h.feed('down', 0x11, 29)
        h.feed('up', 0x11, 29)
        self.assertEqual(h.feed('down', 0x70, 59), [],
                         '修饰键松开后不该再匹配')

    def test_ghost_modifier_is_cleared_by_reset(self):
        """休眠期间丢掉 keyup 留下的幽灵按键，重装后必须清掉。"""
        h = self._harness({'func1_trigger': 'f2'})
        h.feed('down', 0x11, 29)       # ctrl 按下，keyup 丢了
        self.assertEqual(h.feed('down', 0x71, 60), [],
                         '残留 ctrl 会让纯 f2 匹配不上（这就是「热键失效」）')
        h.reset()
        self.assertEqual(len(h.feed('down', 0x71, 60)), 1, 'reset 后必须恢复')

    def test_six_default_hotkeys_all_match(self):
        """配置文件里的 6 个默认热键都必须能触发（防止映射表写错）。"""
        h = self._harness({
            'func1_trigger': 'f2', 'func2_select': 'f9', 'func2_read': 'f8',
            'func3_toggle': 'f4', 'func3_reselect': 'f5', 'stop_speak': 'f6',
        })
        for vk, scan in ((0x71, 60), (0x78, 67), (0x77, 66),
                         (0x73, 62), (0x74, 63), (0x75, 64)):
            self.assertEqual(len(h.feed('down', vk, scan)), 1)
            h.feed('up', vk, scan)
        self.assertEqual(len(h.fired), 6)

    def test_unparsable_binding_is_reported_not_silent(self):
        """坏配置要明确报出来，不能静默失效。"""
        h = _Harness()
        failures = h.bind({'func1_trigger': 'ctrl++f1'})
        self.assertEqual(h.bindings, [])
        self.assertTrue(failures, '非法组合键必须返回失败原因')

    def test_multi_step_binding_rejected_explicitly(self):
        h = _Harness()
        failures = h.bind({'func1_trigger': 'ctrl+a, b'})
        self.assertEqual(h.bindings, [])
        self.assertEqual(failures[0][0], 'func1_trigger')

    def test_scan_codes_come_from_keyboard_library(self):
        """键名解析沿用 keyboard 库，保证与设置页录制出来的值一致。"""
        from qt_web.hotkey_engine import scan_codes_for

        self.assertIn(60, scan_codes_for('f2'))
        self.assertIn(59, scan_codes_for('f1'))
        self.assertEqual(scan_codes_for('不存在的键名'), set())
        # 录制出来的小写写法必须能解析
        self.assertEqual(scan_codes_for('a'), {30})


class HotkeyEngineSourceTest(unittest.TestCase):
    """结构断言：引擎必须真的具备「可重装 + 存活探针」的能力。"""

    def setUp(self):
        self.source = _read('qt_web/hotkey_engine.py')
        self.tree = ast.parse(self.source)

    def test_hook_handle_kept_on_instance(self):
        """句柄必须存到实例上，否则永远无法卸载/重装。"""
        found = [n for n in ast.walk(self.tree)
                 if isinstance(n, ast.Assign)
                 and any(isinstance(t, ast.Attribute) and t.attr == '_hook'
                         for t in n.targets)]
        self.assertTrue(found, '必须把 SetWindowsHookEx 的句柄存到 self._hook')

    def test_callback_reference_kept(self):
        """回调对象必须被引用住，否则被 GC 后钩子直接失效（且无报错）。"""
        self.assertIn('self._hook_proc = proc', self.source)

    def test_probe_is_swallowed_inside_hook(self):
        """探针必须由钩子直接吞掉，绝不能让任何程序看到 F24。"""
        handler = None
        for node in ast.walk(self.tree):
            if isinstance(node, ast.FunctionDef) and node.name == '_hook_proc':
                handler = ast.get_source_segment(self.source, node) or ''
        self.assertIsNotNone(handler)
        self.assertIn('is_probe_event', handler)
        self.assertRegex(handler, r'return 1', )

    def test_probe_uses_injected_flag(self):
        """靠 LLKHF_INJECTED 区分探针，避免用户真按 F24 时被吞。"""
        self.assertIn('LLKHF_INJECTED', self.source)
        self.assertIn('PROBE_VK', self.source)

    def test_probe_failure_triggers_reinstall(self):
        self.assertIn('_reinstall', self.source)
        tick = None
        for node in ast.walk(self.tree):
            if isinstance(node, ast.FunctionDef) and node.name == '_tick':
                tick = ast.get_source_segment(self.source, node) or ''
        self.assertIsNotNone(tick)
        self.assertIn('_send_probe', tick)
        # 必须落在「探针失败」这个分支里：`_misses += 1` 之后紧跟重装。
        # （_tick 开头还有一处「钩子线程已退出」的重装，只看 assertIn 会漏掉。）
        miss_at = tick.find('self._misses += 1')
        self.assertGreaterEqual(miss_at, 0, '必须统计连续失败次数')
        window = tick[miss_at:miss_at + 600]
        self.assertIn('_reinstall', window,
                      '探针无响应必须重装钩子，否则钩子死了也发现不了')

    def test_probe_not_sent_when_uipi_blocks_it(self):
        """前台是高权限窗口时 SendInput 会失败，不能把它当成「钩子死了」。"""
        tick = None
        for node in ast.walk(self.tree):
            if isinstance(node, ast.FunctionDef) and node.name == '_tick':
                tick = ast.get_source_segment(self.source, node) or ''
        self.assertIn('_send_probe()', tick)

    def test_probe_backoff_after_repeated_failures(self):
        """连续失败要降频，否则会陷入「检测→重装→检测」的循环。"""
        self.assertIn('SLOW_INTERVAL_MS', self.source)
        self.assertIn('_MAX_SLOW_STRIKES', self.source)

    def test_hook_loop_pumps_messages(self):
        """LL 钩子必须有消息循环，否则回调永远不会被调用。"""
        loop = None
        for node in ast.walk(self.tree):
            if isinstance(node, ast.FunctionDef) and node.name == '_hook_loop':
                loop = ast.get_source_segment(self.source, node) or ''
        self.assertIsNotNone(loop)
        self.assertIn('GetMessageW', loop)
        self.assertIn('UnhookWindowsHookEx', loop)

    def test_stop_unhooks_for_real(self):
        """退出时必须真的 Unhook：残留死钩子会让每次按键等满 5 秒超时。"""
        stop = None
        for node in ast.walk(self.tree):
            if isinstance(node, ast.FunctionDef) and node.name == '_stop_hook':
                stop = ast.get_source_segment(self.source, node) or ''
        self.assertIsNotNone(stop)
        self.assertIn('PostThreadMessageW', stop)
        self.assertIn('UnhookWindowsHookEx', stop)
        # Q1（KB-PERF-043）：重试等待要收敛到 0.5 s 级，不能 20×0.1=2.0 s。
        self.assertIn('range(5)', stop,
                      '钩子退出重试上限应为 5 次（5×0.1=0.5 s）')
        self.assertNotIn('range(20)', stop,
                         '关闭链不得再保留 20×0.1=2.0 s 的钩子等待')

    def test_install_hook_wait_is_short(self):
        """S2（KB-PERF-043）：钩子就绪等待发生在启动主线程，不得长达 1.0 s。

        实测（tools/measure_close_path.py）就绪后 ready.wait 仍会耗到上限
        1005 ms，把窗口构造白白拖慢 1 秒。
        """
        install = None
        for node in ast.walk(self.tree):
            if isinstance(node, ast.FunctionDef) and node.name == '_install_hook':
                install = ast.get_source_segment(self.source, node) or ''
        self.assertIsNotNone(install)
        self.assertIn('HOOK_READY_TIMEOUT', install)
        self.assertNotIn('ready.wait(1.0)', install,
                         '钩子就绪等待上限必须收敛（S2，KB-PERF-043）')
        from qt_web.hotkey_engine import HotkeyEngine

        self.assertLessEqual(HotkeyEngine.HOOK_READY_TIMEOUT, 0.25)

    def test_hook_callback_does_no_heavy_work(self):
        """钩子回调里不能跑匹配/回调，否则拖慢会触发系统的 5 秒摘钩。"""
        handler = None
        for node in ast.walk(self.tree):
            if isinstance(node, ast.FunctionDef) and node.name == '_hook_proc':
                handler = ast.get_source_segment(self.source, node) or ''
        self.assertNotIn('binding.callback()', handler)
        self.assertNotIn('matcher.feed', handler)


class MainWindowHotkeyWiringTest(unittest.TestCase):
    """main.py 必须走引擎，且唤醒/暂停/退出三条路径都接上。"""

    def setUp(self):
        self.source = _read('qt_web/main.py')

    def test_uses_engine(self):
        self.assertIn('HotkeyEngine', self.source)
        self.assertIn('hotkey_engine', self.source)

    def test_no_hotkey_handle_list(self):
        """旧的 `_hotkey_hooks`（keyboard 句柄列表）必须彻底消失。"""
        tree = ast.parse(self.source)
        names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
        attrs = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
        self.assertNotIn('_hotkey_hooks', names | attrs,
                         '句柄列表说明还在用 keyboard.add_hotkey，无法重装')

    def test_resume_rebuilds_hook(self):
        self.assertIn('handle_system_resume', self.source)
        # 唤醒信号必须真正接到引擎上
        self.assertIn('self.power_monitor.resumed.connect(self.hotkey_engine.handle_system_resume)',
                      self.source)

    def test_pause_keeps_hook_installed(self):
        """暂停只清绑定，不卸钩子（录制期间卸载会让按键进不到页面）。"""
        method = None
        for node in ast.walk(ast.parse(self.source)):
            if isinstance(node, ast.FunctionDef) and node.name == 'pause_hotkeys':
                method = ast.get_source_segment(self.source, node) or ''
        self.assertIsNotNone(method)
        self.assertIn('hotkey_engine.clear()', method)
        self.assertNotIn('unhook', method)
        self.assertNotIn('stop()', method)

    def test_quit_stops_engine(self):
        method = None
        for node in ast.walk(ast.parse(self.source)):
            if isinstance(node, ast.FunctionDef) and node.name == '_on_quit':
                method = ast.get_source_segment(self.source, node) or ''
        self.assertIn('hotkey_engine.stop()', method)

    def test_quit_stops_translation_timer_before_waits(self):
        """Q3（KB-PERF-043）：关闭时先停翻译轮询，再进入各种阻塞等待。"""
        method = None
        for node in ast.walk(ast.parse(self.source)):
            if isinstance(node, ast.FunctionDef) and node.name == '_on_quit':
                method = ast.get_source_segment(self.source, node) or ''
        self.assertTrue(method, '必须能找到 _on_quit 方法')
        stop = method.find('self._translation_timer.stop()')
        save = method.find('self.config.save()')
        # 阻塞等待从 pause_hotkeys 开始算（voice.close / cursor_input.cancel 在
        # config.save 之前，本测试只钉「先停轮询、再等待、且 save 在等待前」）。
        wait_calls = (
            'self.pause_hotkeys(',
            'self.hotkey_engine.stop()',
            'run_shutdown_steps(',
        )
        waits = [method.find(c) for c in wait_calls if method.find(c) != -1]
        self.assertTrue(waits, '必须能找到至少一个关闭等待动作')
        wait = min(waits)
        self.assertNotEqual(stop, -1, '_on_quit 必须停掉翻译结果轮询定时器')
        self.assertNotEqual(save, -1, '_on_quit 必须保存配置')
        self.assertLess(stop, wait, '翻译轮询必须在任何阻塞等待之前停掉')
        self.assertLess(save, wait, 'config.save() 必须在阻塞等待之前')
        self.assertEqual(method.count('self._translation_timer.stop()'), 1,
                         '翻译轮询定时器只应被停一次')

    def test_quit_parallelizes_slow_stops(self):
        """Q4（KB-PERF-043）：三个慢收尾步骤必须交给 run_shutdown_steps 并行等。"""
        method = None
        tree = ast.parse(self.source)
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name == '_on_quit':
                method = ast.get_source_segment(self.source, node) or ''
        self.assertTrue(method, '必须能找到 _on_quit 方法')
        parallel_call = None
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name == '_on_quit':
                for sub in ast.walk(node):
                    if (isinstance(sub, ast.Call)
                            and isinstance(sub.func, ast.Name)
                            and sub.func.id == 'run_shutdown_steps'):
                        parallel_call = ast.get_source_segment(self.source, sub) or ''
        self.assertTrue(parallel_call,
                        '_on_quit 必须通过 run_shutdown_steps 并行收尾')
        for step in ('translation_manager.stop_worker',
                     'app.shutdown',
                     'tray.stop'):
            self.assertIn(step, parallel_call,
                          f'{step} 必须放进并行收尾（Q4，KB-PERF-043）')


class ShutdownParallelStepsTest(unittest.TestCase):
    """Q4（KB-PERF-043）：run_shutdown_steps 的行为守门。"""

    def test_slow_steps_run_concurrently(self):
        import time as _time

        from qt_web.main import run_shutdown_steps

        ran = []
        steps = [lambda i=i: (ran.append(i), _time.sleep(0.4))[0]
                 for i in range(3)]
        started = _time.perf_counter()
        waited = run_shutdown_steps(steps, budget=3.0)
        elapsed = _time.perf_counter() - started
        self.assertEqual(sorted(ran), [0, 1, 2], '每个收尾步骤都必须执行')
        self.assertLess(elapsed, 0.95,
                        f'三步应并行（串行 1.2 s），实际 {elapsed:.2f} s')
        self.assertLessEqual(waited, 3.0)

    def test_exception_in_one_step_does_not_block_others(self):
        from qt_web.main import run_shutdown_steps

        ran = []

        def boom():
            raise RuntimeError('步骤内部错误')

        run_shutdown_steps((boom, lambda: ran.append('a'),
                            lambda: ran.append('b')), budget=2.0)
        self.assertEqual(sorted(ran), ['a', 'b'],
                         '某一步抛异常时其余步骤仍必须执行')

    def test_budget_caps_total_wait(self):
        import time as _time

        from qt_web.main import run_shutdown_steps

        started = _time.perf_counter()
        waited = run_shutdown_steps((lambda: _time.sleep(2.0),), budget=0.3)
        elapsed = _time.perf_counter() - started
        self.assertLess(elapsed, 0.9,
                        f'超过预算的步骤不得拖住主线程，实际 {elapsed:.2f} s')
        self.assertLessEqual(waited, 0.9)


class TopmostPolicyTest(unittest.TestCase):
    """置顶判定是纯函数，先把边界钉死。"""

    def test_rects_overlap(self):
        from qt_web.window_topmost import rects_overlap

        self.assertTrue(rects_overlap((0, 0, 10, 10), (5, 5, 15, 15)))
        self.assertFalse(rects_overlap((0, 0, 10, 10), (10, 0, 20, 10)),
                         '边界相接不算遮挡')
        self.assertFalse(rects_overlap((0, 0, 10, 10), (50, 50, 60, 60)))
        self.assertFalse(rects_overlap(None, (0, 0, 1, 1)))

    def test_is_occluded_only_counts_topmost_windows(self):
        from qt_web.window_topmost import is_occluded

        own = (0, 0, 100, 100)
        above = [(1, (0, 0, 200, 200), False, True)]     # 普通窗口：不可能盖住置顶窗
        self.assertIsNone(is_occluded(own, above))
        above = [(1, (0, 0, 200, 200), True, True)]      # 置顶窗口盖上了
        self.assertEqual(is_occluded(own, above), 1)
        above = [(1, (0, 0, 200, 200), True, False)]     # 不可见：没遮挡
        self.assertIsNone(is_occluded(own, above))
        above = [(1, (500, 500, 600, 600), True, True)]  # 置顶但没盖住
        self.assertIsNone(is_occluded(own, above))

    def test_own_process_popups_are_not_occluders(self):
        """本应用的菜单/下拉/提示自己也是 TOPMOST，不能算遮挡（否则菜单点不到）。"""
        from qt_web.window_topmost import is_occluded

        own = (0, 0, 100, 100)
        menu = (1, (0, 0, 200, 200), True, True, 4242)   # 同进程弹层
        self.assertIsNone(is_occluded(own, [menu], own_pid=4242),
                          '自己的菜单必须能盖在悬浮窗上面')
        other = (2, (0, 0, 200, 200), True, True, 9999)  # 别的进程置顶窗
        self.assertEqual(is_occluded(own, [menu, other], own_pid=4242), 2,
                         '别的应用的置顶窗仍然要算遮挡')
        # 不传 own_pid 时保持旧语义（纯函数不该强制依赖 PID）
        self.assertEqual(is_occluded(own, [menu]), 1)

    def test_topmost_action_table(self):
        from qt_web.window_topmost import topmost_action

        self.assertEqual(topmost_action(False, True, False), 'hidden')
        self.assertEqual(topmost_action(False, False, True), 'hidden')
        self.assertEqual(topmost_action(True, False, False), 'restyle',
                         '置顶样式丢了要重新加回去，而不是只 raise')
        self.assertEqual(topmost_action(True, True, True), 'raise')
        self.assertEqual(topmost_action(True, True, False), 'ok')


class VoiceFloatTopmostTest(unittest.TestCase):
    """悬浮窗必须接上事件驱动的置顶守卫，且不能抢焦点。"""

    def setUp(self):
        self.source = _read('qt_web/main.py')
        self.tree = ast.parse(self.source)

    def _class_method(self, cls_name, name):
        for node in ast.walk(self.tree):
            if isinstance(node, ast.ClassDef) and node.name == cls_name:
                for sub in node.body:
                    if isinstance(sub, ast.FunctionDef) and sub.name == name:
                        return ast.get_source_segment(self.source, sub) or ''
        return ''

    def _method(self, name):
        for node in ast.walk(self.tree):
            if isinstance(node, ast.FunctionDef) and node.name == name:
                return ast.get_source_segment(self.source, node) or ''
        return ''

    def test_uses_event_driven_watcher(self):
        """必须是事件驱动（ForegroundWatcher），不能退回到定时轮询。"""
        self.assertIn('ForegroundWatcher', self.source)
        self.assertIn('_topmost_watcher', self.source)
        self.assertNotIn('TOPMOST_GUARD_MS', self.source,
                         '定时轮询会把两个置顶窗口拖进「互相抢 z 序」的拉锯')
        init = self._class_method('VoiceFloatWindow', '__init__')
        self.assertIn('_topmost_watcher', init)

    def test_watcher_stops_when_hidden(self):
        hide = self._method('hide')
        self.assertIn('_topmost_watcher.stop()', hide)

    def test_show_starts_watcher(self):
        show = self._method('show_near_corner')
        self.assertIn('_ensure_on_top', show)
        self.assertIn('_topmost_watcher.start', show)

    def test_event_callback_checks_visibility_and_drag(self):
        keep = self._method('_keep_on_top')
        self.assertIn('isVisible', keep)
        self.assertIn('_dragging', keep)

    def test_ensure_on_top_never_activates(self):
        """重申置顶不能抢焦点（用户可能正在别处打字）。"""
        module = _read('qt_web/window_topmost.py')
        self.assertIn('SWP_NOACTIVATE', module)
        self.assertIn('HWND_TOPMOST', module)

    def test_drag_release_reasserts(self):
        """拖动会把窗口送回普通 z 序，松手必须立刻重申。"""
        handler = self._method('eventFilter')
        self.assertIn('_ensure_on_top', handler)

    def test_resume_and_screen_change_reassert(self):
        """唤醒、屏幕增删不产生前台事件，必须单独挂强制重申。"""
        self.assertIn('_reassert_float_topmost', self.source)
        self.assertIn('screenAdded', self.source)
        # 必须真的接上信号，否则唤醒后小窗仍可能落在下层
        self.assertIn(
            'self.power_monitor.resumed.connect(self._reassert_float_topmost)',
            self.source)
        method = self._method('_reassert_float_topmost')
        self.assertIn('_ensure_on_top', method)
        self.assertIn('isVisible', method)

    def test_quit_uninstalls_win_event_hook(self):
        """退出时钩子必须卸载（WinEvent 钩子比窗口活得久）。"""
        quit_method = self._method('_on_quit')
        self.assertIn('stop_topmost_guard', quit_method)


class ForegroundWatcherSourceTest(unittest.TestCase):
    """结构断言：WinEvent 钩子必须 OUTOFCONTEXT + SKIPOWNPROCESS，且可卸载。"""

    def setUp(self):
        self.source = _read('qt_web/window_topmost.py')
        self.tree = ast.parse(self.source)

    def _method(self, name):
        for node in ast.walk(self.tree):
            if isinstance(node, ast.FunctionDef) and node.name == name:
                return ast.get_source_segment(self.source, node) or ''
        for node in ast.walk(self.tree):
            if isinstance(node, ast.ClassDef) and node.name == 'ForegroundWatcher':
                for sub in node.body:
                    if isinstance(sub, ast.FunctionDef) and sub.name == name:
                        return ast.get_source_segment(self.source, sub) or ''
        return ''

    def test_uses_setwineventhook(self):
        """前台变化必须走系统事件通知，而不是自己定时扫描。"""
        self.assertIn('SetWinEventHook', self.source)
        self.assertIn('EVENT_SYSTEM_FOREGROUND', self.source)

    def test_hook_is_outofcontext_and_skips_own_process(self):
        """OUTOFCONTEXT 不注入别的进程；SKIPOWNPROCESS 让自家菜单天然不参与。"""
        start = self._method('start')
        self.assertIn('WINEVENT_OUTOFCONTEXT', start)
        self.assertIn('WINEVENT_SKIPOWNPROCESS', start)

    def test_callback_does_no_heavy_work(self):
        """钩子回调只做合并标记，绝不查 z 序/重排窗口/调业务回调。"""
        callback = self._method('_callback')
        self.assertNotIn('windows_above', callback)
        self.assertNotIn('SetWindowPos', callback)
        self.assertNotIn('raise_topmost', callback)
        self.assertNotIn('_on_change()', callback,
                         '回调里直接调业务逻辑会拖慢系统事件分发，'
                         '而且一次前台切换会连发多个事件')
        self.assertIn('_timer.start()', callback,
                      '回调必须把工作丢给合并计时器，不能自己执行')

    def test_callback_reference_is_kept(self):
        """回调对象被 GC 后钩子会静默失效，必须存到实例上。"""
        start = self._method('start')
        self.assertIn('self._proc = ', start)

    def test_stop_unhooks_every_hook(self):
        stop = self._method('stop')
        self.assertIn('UnhookWinEvent', stop)

    def test_events_are_coalesced(self):
        """前后台切换常连发多个事件，必须合并成一次检查。"""
        self.assertIn('COALESCE_MS', self.source)
        self.assertIn('setSingleShot', self._method('_ensure_timer'))

    def test_only_topmost_windows_occlude(self):
        """纯函数层面：普通窗口不可能盖住置顶窗。"""
        module = self.source
        self.assertIn('if not visible or not topmost:', module)


if __name__ == '__main__':
    unittest.main()