"""OCR 线程上限、推送记录上限与死信推送的守门测试（KB-PERF-026/027）。

**修的三处**

1. **OCR 线程上限条件写反**（KB-PERF-026）
   ```python
   # 线程数只对 CPU 有意义：GPU 推理时开多线程反而会和 CUDA 抢调度
   if device_id != "cpu" and self.intra_op_num_threads > 0:   # ← 与注释相反
   ```
   CPU 模式（默认、也是唯一需要限线程的场景）**从不设置** `intra_op_num_threads`
   → rapidocr 走默认 `-1` = 开满所有核心。

   ⚠ 实测收益很小（峰值 WS 204→203 MB、单帧 101→97 ms），
   **保留修复是因为条件客观上写错了、与注释矛盾**，不是因为有明显收益。

2. **`_pushed` 无界增长**（KB-PERF-027）
   每条推送永久留一份 dict；扫描模式每帧一条，长时间扫描持续增长。
   改为 `deque(maxlen=200)`。

3. **两条死信推送**（KB-PERF-027）
   `_push_running` 发 `{"type":"running"}`、`_push_regions` 发 `{"type":"regions"}`，
   但前端全仓 `bridge.on('running')` / `bridge.on('regions')` **命中 0 处**。
   一次「启动」9 条推送里 2 条白走序列化 + JSON.parse。
"""
import ast
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _api_src() -> str:
    return (ROOT / 'qt_web/api.py').read_text(encoding='utf-8')


def _ocr_src() -> str:
    return (ROOT / 'core/ocr_engine.py').read_text(encoding='utf-8')


def _func(path: Path, name: str) -> str:
    tree = ast.parse(path.read_text(encoding='utf-8'))
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return ast.unparse(node)
    return ''


class OcrThreadConditionTest(unittest.TestCase):
    """守门 1：CPU 才限线程，GPU 不限。

    ⚠ 必须用 AST 定位 `_build_params` 里「给 intra_op 赋值」的那条 if，
    不能按字符窗口搜：`intra_op_num_threads` 在 `__init__` 的注释里也出现，
    窗口会截到错误位置（本次实测被抓到，同类问题第 14 次）。
    """

    @staticmethod
    def _condition_for_assignment(func_name: str, key_suffix: str) -> str:
        """找出对 key_suffix 参数赋值的 if 语句，返回其条件表达式源码。"""
        tree = ast.parse(_ocr_src())
        for node in ast.walk(tree):
            if not (isinstance(node, ast.FunctionDef) and node.name == func_name):
                continue
            for sub in ast.walk(node):
                if not isinstance(sub, ast.If):
                    continue
                # 该 if 体内是否给目标键赋值
                body_src = '\n'.join(ast.unparse(s) for s in sub.body)
                if key_suffix in body_src:
                    return ast.unparse(sub.test)
        return ''

    def test_condition_is_cpu_only(self):
        cond = self._condition_for_assignment(
            '_build_params', 'EngineConfig.onnxruntime.intra_op_num_threads')
        self.assertTrue(cond, '必须找到给 intra_op_num_threads 赋值的 if 语句')
        self.assertIn('== \'cpu\'', cond.replace('"', "'"),
                      f'条件必须是 device_id == "cpu"，实际是：{cond}')
        self.assertNotIn('!=', cond,
                         f'条件里不能出现 !=（原实现写成 != "cpu"，与注释相反）：{cond}')

    def test_key_path_documented(self):
        """键名路径必须写清依据，避免以后被"优化"错。"""
        src = _ocr_src()
        self.assertIn('EngineConfig.onnxruntime.intra_op_num_threads', src)
        self.assertIn('engine_cfg', src,
                      '应说明 rapidocr 的 _init_sess_opts(cfg.engine_cfg) 关系')

    def test_verify_tool_exists(self):
        self.assertTrue((ROOT / 'tools/verify_ocr_threads.py').is_file(),
                        '必须有验证脚本（键名正确性靠它证明）')


class PushedHistoryBoundedTest(unittest.TestCase):
    """守门 2：推送记录必须有上限。"""

    def test_is_deque_with_maxlen(self):
        src = _api_src()
        self.assertIsNotNone(
            re.search(r'_pushed\s*=\s*collections\.deque\(maxlen=', src),
            '_pushed 必须是 deque(maxlen=N)，不能是无界 list')

    def test_max_is_small(self):
        src = _api_src()
        m = re.search(r'_PUSH_HISTORY_MAX\s*=\s*(\d+)', src)
        self.assertIsNotNone(m, '上限应提成常量便于调整')
        self.assertLessEqual(int(m.group(1)), 1000,
                             '上限过大就失去防增长的意义')

    def test_append_still_works_for_tests(self):
        """测试里用 _pushed.append(...)，deque 必须兼容。"""
        import collections
        d = collections.deque(maxlen=2)
        d.append({'a': 1})
        d.append({'b': 2})
        d.append({'c': 3})
        self.assertEqual(len(d), 2, 'deque(maxlen) 应自动丢弃最旧的')
        self.assertEqual(d[-1], {'c': 3})


class DeadLetterPushTest(unittest.TestCase):
    """守门 3：不得推送前端从未订阅的事件。

    ⚠ 不能断言「函数里不出现 'running' 这个词」：`scan-state` 的负载里
    本来就有 `'running': running` 这个字段，那是合法的（本次实测被抓到）。
    必须用 AST 取出所有 `_push({...})` 字面量里的 `'type'` 值再判断。
    """

    @staticmethod
    def _pushed_types(func_name: str) -> list:
        """收集函数内所有 push({...}) 的 type 字段值（含搬家后的 AppActions）。"""
        found = []
        for path in (ROOT / 'qt_web/api.py', ROOT / 'controllers/app_actions.py'):
            tree = ast.parse(path.read_text(encoding='utf-8'))
            for node in ast.walk(tree):
                if not (isinstance(node, ast.FunctionDef) and node.name == func_name):
                    continue
                for sub in ast.walk(node):
                    if not (isinstance(sub, ast.Call)
                            and isinstance(sub.func, ast.Attribute)
                            and sub.func.attr in ('_push', 'push')
                            and sub.args
                            and isinstance(sub.args[0], ast.Dict)):
                        continue
                    for k, v in zip(sub.args[0].keys, sub.args[0].values):
                        if (isinstance(k, ast.Constant) and k.value == 'type'
                                and isinstance(v, ast.Constant)):
                            found.append(v.value)
        return found

    def test_push_running_has_no_aggregate(self):
        types = self._pushed_types('_push_running')
        self.assertNotIn('running', types,
                         f"聚合的 running 事件无人订阅，应删除；实际推送类型：{types}")
        self.assertIn('scan-state', types, '必须保留逐模式 scan-state')

    def test_push_regions_has_no_aggregate(self):
        types = self._pushed_types('_push_regions')
        self.assertNotIn('regions', types,
                         f"聚合的 regions 事件无人订阅，应删除；实际推送类型：{types}")
        self.assertIn('region-changed', types, '必须保留逐模式 region-changed')

    def test_frontend_really_does_not_subscribe(self):
        """反向确认：前端确实没订阅这两个事件（否则删除会破坏功能）。"""
        js_dir = ROOT / 'qt_web/web/js'
        hits = []
        for path in js_dir.rglob('*.js'):
            if 'vendor' in path.parts:
                continue
            text = path.read_text(encoding='utf-8')
            for evt in ('running', 'regions'):
                if re.search(r"bridge\.on\(\s*['\"]%s['\"]" % evt, text):
                    hits.append(f'{path.name}:{evt}')
        self.assertEqual(hits, [],
                         f'前端若开始订阅这两个事件，就不能再删推送: {hits}')

    def test_still_pushes_per_mode(self):
        """逐模式推送必须仍在（前端只吃这个）。"""
        src = _api_src()
        self.assertIn('scan-state', src)
        self.assertIn('region-changed', src)


if __name__ == '__main__':
    unittest.main()
