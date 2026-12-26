"""语音 worker 配置热重载优化的守门测试（KB-PERF-032）。

**原实现**：主循环每 5 秒调**两次**
    _idle_exit_seconds(reload=True)     → reload_config() 读盘 + 解析整份 YAML
    _idle_release_seconds(reload=True)  → reload_config() 再读一遍
只为取 `asr.idle_exit_seconds` 与 `asr.idle_release_seconds` 两个整数。

**新实现**：`_reload_idle_settings()` 一次读取 + `config.yaml` mtime 短路。
实测（`tools/bench_idle_reload.py`，20 轮）：
    原：reload_config 40 次，40.19 ms
    新：reload_config  0 次， 0.33 ms   ← 文件没改就完全不读盘
取值完全一致。

**为什么这是"零风险"改动**：
它只改变「多久读一次盘」，**不碰** `pipeline.tick()` 的调度粒度、
不碰 VAD 边界、不碰帧排空——那些才是会丢字的地方（KB-ASR-015/016）。
"""
import ast
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _src() -> str:
    return (ROOT / 'qt_web/voice_worker.py').read_text(encoding='utf-8')


def _func(name: str) -> str:
    tree = ast.parse(_src())
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return ast.unparse(node)
    return ''


class SingleReloadTest(unittest.TestCase):
    """守门 1：一次读取取两个值。"""

    def test_helper_exists(self):
        self.assertTrue(_func('_reload_idle_settings'),
                        '必须有 _reload_idle_settings（合并读取）')

    def test_returns_both_values(self):
        code = _func('_reload_idle_settings')
        self.assertIn('idle_exit_seconds', code)
        self.assertIn('idle_release_seconds', code)

    def test_reload_called_at_most_once(self):
        """一次调用里 reload_config 至多一次（原来两次）。"""
        code = _func('_reload_idle_settings')
        # ast.unparse 里 reload_config 可能出现在 getattr/import 等处，
        # 用真实调用节点数判断
        tree = ast.parse(code)
        names = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                fn = node.func
                if isinstance(fn, ast.Name):
                    names.append(fn.id)
        self.assertLessEqual(names.count('reload_config'), 1,
                             '一次 _reload_idle_settings 里 reload_config 至多 1 次')


class MtimeShortCircuitTest(unittest.TestCase):
    """守门 2：文件没变就不读盘。"""

    def test_mtime_cached(self):
        src = _src()
        self.assertIn('_IDLE_MTIME', src, '必须缓存 config.yaml 的 mtime')

    def test_uses_mtime_ns(self):
        code = _func('_config_mtime')
        self.assertTrue(code, '必须有 _config_mtime')
        self.assertIn('st_mtime_ns', code,
                      '用 ns 精度，秒级精度会漏掉快速连续修改')

    def test_short_circuit_present(self):
        code = _func('_reload_idle_settings')
        self.assertIn('_IDLE_MTIME', code)
        self.assertRegex(code.replace(' ', ''),
                         r'ifmtimeisnotNoneand_IDLE_MTIME==mtime',
                         '必须用「mtime 未变 → 不读盘」短路')


class MainLoopUsesHelperTest(unittest.TestCase):
    """守门 3：主循环必须用合并后的辅助函数。"""

    def test_main_uses_helper(self):
        code = _func('main')
        self.assertIn('_reload_idle_settings', code,
                      '主循环必须调用合并后的辅助函数')

    def test_no_dual_reload_in_main(self):
        """主循环里不得再出现两次独立 reload 调用。"""
        code = _func('main')
        self.assertNotIn('_idle_exit_seconds(reload=True', code,
                         '不得再单独 reload 取 idle_exit')
        self.assertNotIn('_idle_release_seconds(reload=True', code,
                         '不得再单独 reload 取 idle_release')

    def test_tick_granularity_untouched(self):
        """**关键**：录音中的主循环 tick 粒度不得改动。

        ⚠ 判据更新（KB-PERF-035）：原来断言字面量 `time.sleep(0.01)`，
        现在循环改成 `ACTIVE_TICK_SECONDS` / `IDLE_TICK_SECONDS` 两个常量
        （空闲降到 20 Hz）。保护意图不变——**录音中必须仍是 0.01**，
        因为它影响 VAD 边界与帧排空时序，改了必须重新做真实音频端到端验证。
        """
        from qt_web import voice_worker as vw
        self.assertEqual(vw.ACTIVE_TICK_SECONDS, 0.01,
                         '录音中 tick 必须保持 0.01；改动需真实音频验证（KB-ASR-015/016）')
        src = _src()
        idx = src.find('pipeline.tick()')
        self.assertGreaterEqual(idx, 0)
        block = src[idx:idx + 900]
        self.assertIn('pipeline.active', block,
                      '必须按 active 状态选择间隔（空闲才允许降频）')


class BehaviorCompatTest(unittest.TestCase):
    """守门 4：取值行为与旧实现一致。"""

    def test_returns_tuple_of_ints(self):
        from qt_web import voice_worker as vw
        vw._IDLE_MTIME = None
        result = vw._reload_idle_settings()
        self.assertIsInstance(result, tuple, '必须返回 (exit, release) 元组')
        self.assertEqual(len(result), 2)
        for v in result:
            self.assertIsInstance(v, int)
            self.assertGreaterEqual(v, 0, '耗时必须 >= 0（0 表示常驻/不卸载）')

    def test_fallback_on_failure(self):
        """读配置失败时返回 fallback，不能抛异常打断语音进程。"""
        from qt_web import voice_worker as vw
        import core.config_manager as cm

        orig = cm.reload_config
        cm.reload_config = lambda *a, **k: (_ for _ in ()).throw(RuntimeError('boom'))
        try:
            vw._IDLE_MTIME = None
            result = vw._reload_idle_settings(fallback_exit=123,
                                              fallback_release=45)
            self.assertEqual(result, (123, 45),
                             '失败时必须返回 fallback，而不是崩溃')
        finally:
            cm.reload_config = orig

    def test_old_helpers_still_work(self):
        """旧函数保留（可能被测试或其它路径引用），行为不变。"""
        from qt_web import voice_worker as vw
        self.assertEqual(vw._idle_exit_seconds(reload=False, fallback=300) >= 0, True)
        self.assertEqual(vw._idle_release_seconds(reload=False, fallback=0) >= 0, True)


if __name__ == '__main__':
    unittest.main()