"""bridge 加固与合并重绘的守门测试（KB-PERF-024）。

**修的三类缺陷**

1. **`on()` 返回 bridge 而不是退订函数** → 调用方无法单独退订。
2. **`activeScope` 是单变量** → 第二次 `beginScope()` 会把第一次的作用域
   孤儿化，其订阅再也无法释放（内存泄漏来源）。
3. **`emit()` 遍历活数组**，而 `off()` 用 `splice` 原地删除 →
   若某个回调在回调里触发退订（如回调里 `router.refresh()` →
   `disposeCurrent()`），**后面的 handler 会被跳过一格**。

以及两处衍生问题：

4. **`window`/`document` 上的监听不受作用域管辖**（`A.on` 只是裸
   `addEventListener`）→ 每进一次语音页泄漏一份，一次 blur 触发多次 stopRec。
5. **首页一次点击 7 次全量重绘**（后端连发 4 条 region-changed + 3 条
   scan-state，前端逐条 `router.refresh()`）。
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _js(name: str) -> str:
    return (ROOT / 'qt_web/web/js' / name).read_text(encoding='utf-8')


class BridgeScopeStackTest(unittest.TestCase):
    """守门 1：作用域必须是栈，不能是单变量。"""

    def test_scope_stack_not_single_variable(self):
        src = _js('core/bridge.js')
        self.assertIn('scopeStack', src, '作用域必须用栈（scopeStack）')
        self.assertNotIn('let activeScope = null', src,
                         '单变量 activeScope 会让第二次 beginScope 孤儿化第一次作用域')

    def test_begin_scope_returns_releaser(self):
        src = _js('core/bridge.js')
        idx = src.find('beginScope:')
        self.assertGreaterEqual(idx, 0)
        block = src[idx:idx + 700]
        self.assertIn('return function', block, 'beginScope 必须返回释放函数')
        self.assertIn('splice', block, '释放时必须把自己从栈里摘掉')

    def test_register_cleanup_exposed(self):
        """dom.js 的 A.onScoped 依赖它登记 DOM 监听。"""
        src = _js('core/bridge.js')
        self.assertIn('registerCleanup', src,
                      '必须暴露 registerCleanup 给 DOM 监听复用')


class BridgeOnReturnsOffTest(unittest.TestCase):
    """守门 2：on() 返回退订函数。"""

    def test_on_returns_off(self):
        src = _js('core/bridge.js')
        idx = src.find('on: function')
        self.assertGreaterEqual(idx, 0)
        block = src[idx:idx + 600]
        self.assertIn('return off', block,
                      'on() 必须返回退订函数，而不是 bridge 本身')
        self.assertNotIn('return bridge;', block,
                         "不能返回 bridge：调用方无法单独退订")


class BridgeEmitSnapshotTest(unittest.TestCase):
    """守门 3：emit 必须遍历快照，避免回调内退订导致跳过。"""

    def test_emit_slices_list(self):
        src = _js('core/bridge.js')
        idx = src.find('emit: function')
        self.assertGreaterEqual(idx, 0)
        block = src[idx:idx + 600]
        self.assertIn('slice()', block,
                      'emit 必须遍历 list.slice()：off() 的 splice 会让活数组错位')


class ScopedDomListenerTest(unittest.TestCase):
    """守门 4：DOM 监听必须能挂进页面作用域。"""

    def test_on_scoped_exists(self):
        """必须定义 `A.onScoped`。

        ⚠️ 必须匹配**赋值定义** `A.onScoped = function`，不能只搜符号名：
        文件里注释也提到 `A.onScoped`，搜索会命中注释（反向验证抓到过）。
        """
        src = _js('core/dom.js')
        self.assertIsNotNone(
            re.search(r'A\.onScoped\s*=\s*function', src),
            '必须定义 A.onScoped = function(...)')

    def test_on_scoped_registers_cleanup(self):
        src = _js('core/dom.js')
        idx = src.find('A.onScoped = function')
        self.assertGreaterEqual(idx, 0, '必须定义 A.onScoped')
        block = src[idx:idx + 900]
        self.assertIn('registerCleanup', block,
                      'onScoped 必须把 removeEventListener 登记进作用域')
        self.assertIn('removeEventListener', block)

    def test_voice_page_uses_scoped_for_window_listeners(self):
        """语音页挂在 window/document 上的监听必须用 onScoped。"""
        src = _js('pages/voice.js')
        self.assertNotIn("A.on(window, 'blur'", src,
                         'window 上的 blur 必须用 A.onScoped，否则切页后永久残留')
        self.assertNotIn("A.on(document, 'visibilitychange'", src,
                         'document 上的 visibilitychange 同上')
        self.assertIsNotNone(
            re.search(r"A\.onScoped\(\s*window\s*,\s*'blur'", src),
            '必须 A.onScoped(window, \'blur\', ...)')
        self.assertIsNotNone(
            re.search(r"A\.onScoped\(\s*document\s*,\s*'visibilitychange'", src),
            "必须 A.onScoped(document, 'visibilitychange', ...)")


class MergedRefreshTest(unittest.TestCase):
    """守门 5：同一轮多次重绘必须合并成一帧一次。"""

    def test_request_refresh_exists(self):
        src = _js('router.js')
        self.assertIn('requestRefresh', src, '必须提供合并刷新入口')

    def test_uses_raf_and_guard(self):
        """合并刷新必须用 rAF + pending 标志。

        ⚠️ 必须定位**方法定义** `requestRefresh: function`，
        不能只搜 `requestRefresh`——文件里注释也会提到它，
        搜索会命中注释而不是实现（本次实测被抓到）。
        """
        src = _js('router.js')
        idx = src.find('requestRefresh: function')
        self.assertGreaterEqual(idx, 0, '必须定义 requestRefresh 方法')
        block = src[idx:idx + 700]
        self.assertIn('requestAnimationFrame', block,
                      '合并刷新必须用 requestAnimationFrame')
        self.assertIn('refreshPending', block,
                      '必须有 pending 标志，避免同一帧排队多次')

    def test_app_uses_merged_refresh(self):
        """app.js 的三个事件处理器不能再用裸 refresh()。"""
        src = _js('app.js')
        for evt in ('scan-state', 'region-changed', 'enabled-changed'):
            idx = src.find('"%s"' % evt)
            self.assertGreaterEqual(idx, 0, f'找不到 {evt} 处理器')
            block = src[idx:idx + 400]
            self.assertIn('requestRefresh', block,
                          f'{evt} 处理器应改用 requestRefresh 合并重绘')
            self.assertNotIn('A.router.refresh()', block,
                             f'{evt} 处理器不能再逐条裸 refresh（一次动作会重建 7 次）')

    def test_refresh_pending_declared(self):
        src = _js('router.js')
        self.assertIsNotNone(
            re.search(r'let\s+refreshPending\s*=\s*false', src),
            '必须声明 refreshPending 变量')


if __name__ == '__main__':
    unittest.main()
