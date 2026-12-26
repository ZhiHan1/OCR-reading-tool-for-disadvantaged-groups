"""设置页写盘与主线程阻塞的守门测试（KB-PERF-023）。

**修的两个问题**

1. **滑杆每个像素写一次盘**
   `bindImmediate` 同时监听 `input`/`change` 却**没有防抖**（注释写着“带防抖”，
   实现里没有）。拖一次音量滑杆（0~100）会触发几十~100 次 `set_config`，
   每次后端都要：2 次 deepcopy → validate_config → `config.save()`
   （整份 YAML + `os.fsync` + replace）→ `reload_config`（**再读一次盘**）
   → 推送整份配置。

2. **「测试连接」在主线程同步发网络请求**
   `_test_provider` 里 `urlopen(timeout=20)` 直接跑在 Qt 主线程，
   点一下按钮界面可能假死到超时；而且旧实现会临时改写**全局 config**
   （后台翻译线程同时在读）→ 竞态。

**修法**
- 前端：`bindImmediate` 加 300ms 防抖，`change` 立即落盘（保证最后一次生效）。
- 后端：`_test_provider` 改为用**独立实例**试译（不动全局 config），
  并由 `_start_online_test` 放到后台线程，结果经 `online-test-result` 事件推回。
"""
import ast
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _js() -> str:
    return (ROOT / 'qt_web/web/js/pages/settings.js').read_text(encoding='utf-8')


def _py(name: str) -> str:
    return (ROOT / name).read_text(encoding='utf-8')


def _func_code(path: str, name: str) -> str:
    """取函数体（ast.unparse 已剥掉注释，避免匹配到说明文字）。"""
    tree = ast.parse(_py(path))
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return ast.unparse(node)
    return ''


class DebounceTest(unittest.TestCase):
    """守门 1：输入类设置必须有防抖。"""

    def test_bindimmediate_uses_debounce(self):
        src = _js()
        idx = src.find('function bindImmediate')
        self.assertGreaterEqual(idx, 0, '必须找到 bindImmediate')
        block = src[idx:idx + 1200]
        self.assertIn('setTimeout', block, 'bindImmediate 必须用 setTimeout 防抖')
        self.assertIn('clearTimeout', block, '必须 clearTimeout，否则最后一次不合并')

    def test_input_is_debounced_change_is_immediate(self):
        src = _js()
        idx = src.find('function bindImmediate')
        block = src[idx:idx + 1200]
        # input 分支要挂定时器
        i_input = block.find("'input'")
        i_change = block.find("'change'")
        self.assertGreaterEqual(i_input, 0)
        self.assertGreaterEqual(i_change, 0)
        input_part = block[i_input:i_change]
        self.assertIn('setTimeout', input_part,
                      "input 事件必须防抖（拖动 range 时每个像素都会触发）")
        # change 分支要直接落盘
        change_part = block[i_change:]
        self.assertIn('flush', change_part,
                      'change 事件必须立即 flush，保证最后一次值一定落盘')

    def test_debounce_interval_documented(self):
        src = _js()
        self.assertIn('INPUT_DEBOUNCE_MS', src, '防抖间隔应提成常量便于调参')

    def test_comment_matches_implementation(self):
        """注释说“带防抖”就必须真有防抖（历史上这里注释与代码相反）。"""
        src = _js()
        idx = src.find('function bindImmediate')
        block = src[idx:idx + 1200]
        has_debounce = 'setTimeout' in block
        self.assertTrue(has_debounce,
                        'bindImmediate 的注释声称带防抖，实现必须一致')


class OnlineTestAsyncTest(unittest.TestCase):
    """守门 2：测试连接必须异步，且不动全局 config。"""

    def test_start_online_test_spawns_thread(self):
        code = _func_code('controllers/app_actions.py', '_start_online_test')
        self.assertTrue(code, '必须有 _start_online_test')
        self.assertIn('Thread', code, '必须放到后台线程')
        self.assertIn('pending', code, '必须立即返回 pending，不阻塞前端')

    def test_returns_pending_contract(self):
        code = _func_code('controllers/app_actions.py', '_start_online_test')
        self.assertIn("'pending': True", code.replace('"', "'"),
                      '契约：返回 {ok:True, pending:True}')

    def test_test_provider_does_not_mutate_global_config(self):
        """绝不能再用 config.set 临时改写全局配置（会与翻译线程竞争）。"""
        code = _func_code('controllers/app_actions.py', '_test_provider')
        self.assertNotIn('config.set', code,
                         '_test_provider 不得改写全局 config：'
                         '后台翻译线程同时在读，存在竞态')
        self.assertNotIn('switch_model', code,
                         '不得切换全局翻译模型')

    def test_test_provider_builds_own_instance(self):
        code = _func_code('controllers/app_actions.py', '_test_provider')
        self.assertIn('CustomOpenAITranslationModel', code,
                      '必须用独立实例试译，用完即弃')

    def test_push_event_exists(self):
        code = _func_code('controllers/app_actions.py', '_start_online_test')
        self.assertIn('online-test-result', code,
                      '结果必须通过事件推回前端')

    def test_frontend_subscribes(self):
        """前端必须真的订阅 `online-test-result` 事件。

        ⚠️ 不能用 assertIn('online-test-result', src)：把订阅名改成
        `online-test-result-REMOVED` 后仍是它的前缀，断言照样通过
        （反向验证抓到过）。必须精确匹配「bridge.on 里的独立事件名」。
        """
        src = _js()
        self.assertIsNotNone(
            re.search(r"A\.bridge\.on\(\s*['\"]online-test-result['\"]", src),
            '前端必须 A.bridge.on(\'online-test-result\', ...) 精确订阅')

    def test_frontend_handles_pending(self):
        src = _js()
        self.assertIn('res.pending', src,
                      '前端收到 pending 时应保持“正在测试”，等事件推回')


class NoMainThreadNetworkTest(unittest.TestCase):
    """守门 3：do_* 里不得出现同步网络调用。"""

    def test_do_test_handlers_are_async(self):
        for name in ('test_online_model', 'test_online_config'):
            code = _func_code('controllers/app_actions.py', name)
            self.assertIn('_start_online_test', code,
                          f'{name} 必须走异步入口')
            self.assertNotIn('_test_provider(', code,
                             f'{name} 不能直接同步调用 _test_provider')


if __name__ == '__main__':
    unittest.main()
