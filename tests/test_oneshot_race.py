"""一次性识别竞态与「假成功」返回的守门测试（KB-PERF-025）。

**修的两类正确性问题**

1. **一次性识别竞态**
   `do_trigger_func1` / `do_func2_read` 各起一个线程，而互斥标志
   （`is_busy` / `is_reading`）的**判断与置位都在子线程内**：

       if self.is_reading:            # ← 在子线程
           return
       self.is_reading = True         # ← 也在子线程

   快速点两次会各起一个线程，两个线程都可能读到 `False` →
   **两帧 OCR 并发跑同一区域**（浪费，且可能重复朗读/翻译）。

   修法：由 `WebApi` 在**主线程**先占位（`_claim_one_shot`）再起线程，
   Qt 主线程是单线程的，竞态窗口被关掉。

2. **「看起来成功、其实没做」**
   - `do_open_folder`：路径不存在也返回 `ok:True` → 用户点「打开」没反应。
   - `do_toggle_scan`：`start()` 内部框选被取消后仍返回 `ok:True`。
   - `do_clear_result`：什么都不做，直接 `ok:True`。

   `backend-api.md` §2 的契约是「失败必须 ok:False + 可读 error」。
"""
import ast
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _api_src() -> str:
    return (ROOT / 'qt_web/api.py').read_text(encoding='utf-8')


def _actions_src() -> str:
    return (ROOT / 'controllers/app_actions.py').read_text(encoding='utf-8')


def _func(name: str) -> str:
    # 动作实现已搬到 controllers/app_actions.py（方法名去掉 do_ 前缀）；
    # WebApi 上保留同名 do_* 转发薄壳。两处都找，断言语义不变。
    if name.startswith('do_'):
        candidates = [
            (ROOT / 'controllers/app_actions.py', name[3:]),
            (ROOT / 'qt_web/api.py', name),
        ]
    else:
        candidates = [
            (ROOT / 'qt_web/api.py', name),
            (ROOT / 'controllers/app_actions.py', name),
        ]
    for path, func_name in candidates:
        tree = ast.parse(path.read_text(encoding='utf-8'))
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name == func_name:
                return ast.unparse(node)
    return ''


class OneShotRaceTest(unittest.TestCase):
    """守门 1：一次性识别的守卫必须在主线程。"""

    def test_busy_guard_is_injected_object(self):
        """G（KB-PERF-044）：占位表必须是可注入的 OneShotGuard。

        判断+置位历史上散在 api.py 里，既没法脱离 Qt 测，也没法做反向
        验证。收进 qt_web/one_shot.py 后，api 只留薄壳。
        """
        src = _api_src()
        self.assertIn('OneShotGuard(ONE_SHOT_MODES)', src,
                      '必须用守卫对象，不能退回散装的字典占位')
        self.assertNotIn('_one_shot_busy', src,
                         '占位字典应活在守卫里，api 不再直捅内部状态')
        self.assertIn('one_shot_guard=None', src,
                      '守卫必须可注入，否则测试没法换执行器')

    def test_claim_release_helpers(self):
        for name in ('_claim_one_shot', '_release_one_shot', '_run_one_shot'):
            self.assertTrue(_func(name), f'必须有 {name}')

    def test_func1_claims_before_thread(self):
        code = _func('do_trigger_func1')
        self.assertIn('_claim_one_shot', code,
                      'func1 必须在起线程前占位')
        # 占位必须早于起线程
        i_claim = code.find('_claim_one_shot')
        i_thread = code.find('_run_one_shot')
        self.assertGreaterEqual(i_thread, 0, '必须通过 _run_one_shot 起线程')
        self.assertLess(i_claim, i_thread, '必须先占位再起线程')

    def test_func2_claims_before_thread(self):
        code = _func('do_func2_read')
        self.assertIn('_claim_one_shot', code)
        i_claim = code.find('_claim_one_shot')
        i_thread = code.find('_run_one_shot')
        self.assertLess(i_claim, i_thread)

    def test_releases_in_finally(self):
        code = _func('_run_one_shot')
        self.assertIn('finally', code, '必须在 finally 里释放占位，异常也要释放')
        self.assertIn('_release_one_shot', code)

    def test_returns_busy_when_claimed(self):
        for name in ('do_trigger_func1', 'do_func2_read'):
            code = _func(name)
            self.assertIn('busy', code,
                          f'{name} 被占用时应返回 busy 而不是静默丢弃')

    def test_no_bare_thread_spawn(self):
        """一次性识别不能再裸起线程（会绕过占位）。"""
        for name in ('do_trigger_func1', 'do_func2_read'):
            code = _func(name)
            self.assertNotIn('threading.Thread', code,
                             f'{name} 不能裸 threading.Thread，'
                             f'必须走 _run_one_shot（它保证释放占位）')


class OneShotGuardBehaviorTest(unittest.TestCase):
    """G（KB-PERF-044）：守卫本身可脱离 Qt 测试。

    过去这段逻辑和 ``WebApi`` 长在一起，只能靠「源码里有没有这个字符串」
    来守——那种测试在逻辑写错时照样绿（`claim` 恒 True 也过）。
    """

    def _guard(self, modes=("func1", "func2"), spawn=None):
        from qt_web.one_shot import OneShotGuard
        return OneShotGuard(modes, spawn=spawn)

    def test_claim_is_exclusive(self):
        guard = self._guard()
        self.assertTrue(guard.claim("func1"))
        self.assertFalse(guard.claim("func1"),
                         "同一模式第二次占位必须失败（否则快速连点并发跑两帧 OCR）")
        self.assertTrue(guard.is_busy("func1"))
        guard.release("func1")
        self.assertFalse(guard.is_busy("func1"))
        self.assertTrue(guard.claim("func1"), "释放后应能再次占位")

    def test_modes_are_independent(self):
        guard = self._guard()
        self.assertTrue(guard.claim("func1"))
        self.assertTrue(guard.claim("func2"),
                        "功能1 在跑不应挡住功能2")
        self.assertTrue(guard.is_busy("func1"))
        self.assertTrue(guard.is_busy("func2"))

    def test_unknown_mode_never_claims(self):
        guard = self._guard(("func1",))
        self.assertFalse(guard.claim("func2"),
                         "没登记的模式不能被占位（防拼错模式名时静默放行）")

    def test_spawn_is_injectable(self):
        calls = []

        def fake_spawn(fn, name):
            calls.append(name)
            fn()

        guard = self._guard(spawn=fake_spawn)
        guard.claim("func1")
        guard.spawn(lambda: None, "WebFunc1")
        self.assertEqual(calls, ["WebFunc1"],
                         "执行器必须可注入：测试不依赖真线程")

    def test_claim_is_thread_safe(self):
        """claim 在主线程、release 在识别线程，锁必须真的起作用。

        反向验证时把锁去掉、并在 `if` 与赋值之间插入让出点，这条会变红。
        """
        import threading
        guard = self._guard(("func1",))
        winners = []
        barrier = threading.Barrier(8)

        def try_claim():
            barrier.wait()
            if guard.claim("func1"):
                winners.append(1)

        threads = [threading.Thread(target=try_claim) for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(2.0)
        self.assertEqual(sum(winners), 1,
                         "8 个线程同时占位，只能有 1 个成功")

    def test_api_delegates_to_guard(self):
        """api 的薄壳必须真的转交，而不是另存一份状态。"""
        code_claim = _func("_claim_one_shot")
        code_release = _func("_release_one_shot")
        code_run = _func("_run_one_shot")
        self.assertIn("self._one_shot.claim", code_claim)
        self.assertIn("self._one_shot.release", code_release)
        self.assertIn("self._one_shot.spawn", code_run)


class NoFakeSuccessTest(unittest.TestCase):
    """守门 2：失败必须返回 ok:False。

    ⚠️ 判据注意：`ast.unparse` 会把 `"ok"` 规范化成 `'ok'`（单引号），
    所以断言必须用单引号形式，否则会误报（本次实测被抓到）。
    """

    def _false_returns(self, code: str) -> int:
        """数 `'ok': False` 出现次数（ast.unparse 输出用单引号）。"""
        return code.count("'ok': False")

    def test_open_folder_rejects_missing_dir(self):
        code = _func('do_open_folder')
        self.assertIn('os.path.isdir', code, '必须检查目录是否存在')
        self.assertIn('目录不存在', code,
                      '路径不存在必须明确报错，不能返回 ok:True')
        self.assertEqual(self._false_returns(code), 3,
                         '空路径 / 目录不存在 / 打开失败 三种情况都要 ok:False')

    def test_toggle_scan_checks_actual_state(self):
        code = _func('do_toggle_scan')
        self.assertIn('is_running', code,
                      '必须按实际运行状态回答，不能无条件 ok:True')
        self.assertIn('cancelled', code,
                      '框选取消应返回 cancelled 标记')
        self.assertGreaterEqual(self._false_returns(code), 2,
                                '未知模式 + 取消启动 都要 ok:False')

    def test_clear_result_does_something(self):
        """do_clear_result 不能是空实现还返回成功。

        ⚠️ 不能用「行数 > 2」判断：函数体里带文档字符串时，
        哪怕只剩一句 `return {'ok': True}` 也会有 3 行，判断会失真
        （反向验证抓到了这个假阴性）。必须**剔除 docstring 后数真实语句**。
        """
        tree = ast.parse(_actions_src())
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name == 'clear_result':
                body = [n for n in node.body
                        if not (isinstance(n, ast.Expr)
                                and isinstance(n.value, ast.Constant)
                                and isinstance(n.value.value, str))]
                self.assertGreater(
                    len(body), 1,
                    'do_clear_result 不能只有一句 return：'
                    '历史上它什么都不做却返回 ok:True（假成功）')
                return
        self.fail('找不到 clear_result')

    def test_remove_local_model_already_correct(self):
        """这条本来是对的，锁住别退化。"""
        code = _func('do_remove_local_model')
        self.assertGreaterEqual(self._false_returns(code), 1,
                                '删除失败必须 ok:False')

    def test_contract_documented(self):
        """源码里要写明契约来源，避免以后又改回假成功。"""
        src = _api_src() + _actions_src()
        self.assertIn('KB-PERF-025', src,
                      '不假成功的约定应标注知识库编号')


if __name__ == '__main__':
    unittest.main()
