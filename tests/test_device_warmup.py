"""设备探测异步化与语音 worker 降频的守门测试（KB-PERF-031 / 032）。

**KB-PERF-031：设备探测阻塞主线程**
`probe_devices()` 首次调用实测 **332 ms**（干净进程：
`import onnxruntime` 245 ms + `nvidia-smi` 55 ms + 解析），
而它被 `_build_state()` 调用，跑在 **Qt 主线程**上 → 首次打开设置页卡约 0.33 秒。

修法：
- `device_manager.cached_selectable_devices()` 只读缓存、**不触发探测**；
- `_build_state()` 只读缓存，没探测过就先给 CPU；
- `WebApi._warm_devices_async()` 后台预热，完成后推 `ocr-devices` 事件；
- 前端订阅该事件，只刷新下拉框选项、保留用户当前选择。

> 第一次测量我测错了：探针在 `probe_devices()` 之前就 `import onnxruntime` 了，
> 于是只测到 63 ms。必须在**干净进程里先调 probe_devices** 才能得到真实成本。
"""
import ast
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _read(*parts) -> str:
    return (ROOT.joinpath(*parts)).read_text(encoding='utf-8')


def _func(path: Path, name: str) -> str:
    tree = ast.parse(path.read_text(encoding='utf-8'))
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return ast.unparse(node)
    return ''


class CachedDevicesTest(unittest.TestCase):
    """守门 1：core 层必须提供非阻塞的缓存读取。"""

    def test_function_exists(self):
        src = _read('core/device_manager.py')
        self.assertIn('def cached_selectable_devices', src)

    def test_does_not_call_probe(self):
        """关键：缓存读取绝不能触发 probe（否则等于没优化）。

        用 AST 检查真实调用，不能按文本匹配——文档字符串里提到了
        `probe_devices()` 作为对照说明。
        """
        code = _func(ROOT / 'core/device_manager.py', 'cached_selectable_devices')
        self.assertTrue(code, '必须有 cached_selectable_devices')
        tree = ast.parse(code)
        calls = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                fn = node.func
                if isinstance(fn, ast.Name):
                    calls.append(fn.id)
                elif isinstance(fn, ast.Attribute):
                    calls.append(fn.attr)
        self.assertNotIn('probe_devices', calls,
                         'cached_selectable_devices 不得调用 probe_devices（会阻塞）')
        self.assertNotIn('list_selectable_devices', calls,
                         '也不得调用 list_selectable_devices（它内部会 probe）')

    def test_returns_none_when_not_cached(self):
        from core import device_manager
        old = device_manager._probe_cache
        try:
            device_manager._probe_cache = None
            self.assertIsNone(device_manager.cached_selectable_devices())
        finally:
            device_manager._probe_cache = old


class BuildStateNonBlockingTest(unittest.TestCase):
    """守门 2：_build_state 不得同步探测设备。"""

    def test_uses_cached(self):
        code = _func(ROOT / 'controllers/app_actions.py', 'snapshot')
        self.assertIn('cached_selectable_devices', code,
                      '_build_state 必须用缓存读取，否则主线程会卡 332 ms')

    def test_does_not_use_blocking_api(self):
        code = _func(ROOT / 'controllers/app_actions.py', 'snapshot')
        self.assertNotIn('list_selectable_devices', code,
                         '_build_state 不得调用会阻塞的 list_selectable_devices')
        self.assertNotIn('probe_devices', code)

    def test_falls_back_to_cpu(self):
        """未预热时必须至少给出 CPU 选项，不能让下拉框空着。"""
        code = _func(ROOT / 'controllers/app_actions.py', 'snapshot')
        self.assertIn("'cpu'", code.replace('"', "'"),
                      '必须有 CPU 兜底选项')


class WarmupTest(unittest.TestCase):
    """守门 3：必须有后台预热与结果推送。"""

    def test_warmup_exists_and_threaded(self):
        code = _func(ROOT / 'qt_web/api.py', '_warm_devices_async')
        self.assertTrue(code, '必须有 _warm_devices_async')
        self.assertIn('Thread', code, '预热必须放后台线程')

    def test_pushes_event(self):
        """预热完成后必须真的推 `ocr-devices` 事件。

        ⚠ 不能用 `assertIn('ocr-devices', code)`：`ast.unparse` **保留文档字符串**，
        而本函数的 docstring 里恰好写着「完成后推 `ocr-devices`」——
        哪怕把推送代码整段删掉，断言照样通过（反向验证抓到，同类问题第 19 次）。
        必须用 AST 找**真实的 `_push({...})` 调用**并读出 type 字段。
        """
        tree = ast.parse(_read('qt_web/api.py'))
        for node in ast.walk(tree):
            if not (isinstance(node, ast.FunctionDef) and node.name == '_warm_devices_async'):
                continue
            types = []
            for sub in ast.walk(node):
                if not (isinstance(sub, ast.Call)
                        and isinstance(sub.func, ast.Attribute)
                        and sub.func.attr in ('_push',)
                        and sub.args
                        and isinstance(sub.args[0], ast.Dict)):
                    continue
                for k, v in zip(sub.args[0].keys, sub.args[0].values):
                    if (isinstance(k, ast.Constant) and k.value == 'type'
                            and isinstance(v, ast.Constant)):
                        types.append(v.value)
            self.assertIn('ocr-devices', types,
                          f'必须真的推送 ocr-devices 事件，实际推送类型：{types}')
            return
        self.fail('找不到 _warm_devices_async')

    def test_called_on_init(self):
        code = _func(ROOT / 'qt_web/api.py', '__init__')
        self.assertIn('_warm_devices_async', code,
                      '启动时必须触发热身')

    def test_skips_when_already_cached(self):
        """OCR 引擎先加载过就无需重复探测。"""
        code = _func(ROOT / 'qt_web/api.py', '_warm_devices_async')
        self.assertIn('cached_selectable_devices', code,
                      '预热前应先检查缓存，避免重复探测')


class FrontendDeviceRefreshTest(unittest.TestCase):
    """守门 4：前端要订阅并刷新下拉框。"""

    def test_subscribes(self):
        src = _read('qt_web/web/js/pages/settings.js')
        self.assertIsNotNone(
            re.search(r"A\.bridge\.on\(\s*['\"]ocr-devices['\"]", src),
            "前端必须 A.bridge.on('ocr-devices', ...)")

    def test_preserves_selection(self):
        """刷新选项不能把用户已选设备丢掉。"""
        src = _read('qt_web/web/js/pages/settings.js')
        idx = src.find("A.bridge.on('ocr-devices'")
        self.assertGreaterEqual(idx, 0)
        block = src[idx:idx + 1200]
        self.assertIn('stillThere', block,
                      '刷新后要保持用户选择（设备仍可用时）')
        self.assertIn('"cpu"', block.replace("'", '"'),
                      '设备消失时应回落到 CPU')


if __name__ == '__main__':
    unittest.main()