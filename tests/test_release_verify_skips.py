"""默认构建缺外部语音模型时，5 个自检项不能静默消失。

**真实缺口**（2026-12-23 打包自检发现）：`tools/verify_web_release.py` 里两处
`if ... and external['voice'] and ...` 在默认构建（权重外置、`external['voice'] == []`）
时条件为假，于是

- `gui_inference` / `worker_inference` / `gpu_inference`（259 行）
- `worker_ipc` / `worker_record_stop`（297 行）

既不在 `checks` 也不在 `deferred_checks` 里。报告看起来「全过」，实际少验了 5 项。

本测试守住：
1. `mark_skipped()` 的行为（写入 deferred_checks=False + skip_reasons、不覆盖已有结果、幂等）；
2. 那两处门必须有 `else` 且 `else` 里**在 `checks.get(...)` 为真时**调用 `mark_skipped`。
   结构断言走 AST，不用字符串匹配——注释里出现同样的单词会误判（历史多次踩到）。
"""
import ast
import importlib.util
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VERIFY = ROOT / 'tools/verify_web_release.py'

# 默认构建缺模型时的 5 个检查名
SKIPPED_NAMES = (
    'gui_inference',
    'gpu_inference',
    'worker_inference',
    'worker_ipc',
    'worker_record_stop',
)


def _load_verify():
    """按路径加载自检模块。

    模块顶部只 import 标准库（hashlib/json/os/Path/subprocess/sys/tempfile/
    queue/threading/time），没有 PyInstaller、torch、PySide6 等重依赖；
    `from PyInstaller...` 在 `main()` 函数体内，导入模块不会触发。
    所以直接 exec 是安全的，行为测试无需再复制一份源码。
    """
    spec = importlib.util.spec_from_file_location('_verify_skips_probe', VERIFY)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _main_node():
    tree = ast.parse(VERIFY.read_text(encoding='utf-8'))
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == 'main':
            return node
    raise AssertionError('verify_web_release.py 必须有 main()')


def _voice_gate_ifs():
    """找出 main() 里所有以 `external['voice']` 为条件一部分的 if。

    恰好两处：259 行（推理自检）与 297 行（worker IPC）。
    """
    gates = []
    for node in ast.walk(_main_node()):
        if not isinstance(node, ast.If):
            continue
        for sub in ast.walk(node.test):
            if (isinstance(sub, ast.Subscript)
                    and isinstance(sub.value, ast.Name)
                    and sub.value.id == 'external'
                    and isinstance(sub.slice, ast.Constant)
                    and sub.slice.value == 'voice'):
                gates.append(node)
                break
    gates.sort(key=lambda n: n.lineno)
    return gates


def _calls(node, func_name):
    return [
        n for n in ast.walk(node)
        if isinstance(n, ast.Call)
        and isinstance(n.func, ast.Name)
        and n.func.id == func_name
    ]


def _string_consts(node):
    return {
        n.value for n in ast.walk(node)
        if isinstance(n, ast.Constant) and isinstance(n.value, str)
    }


def _guarded_by_checks_get(statements, call):
    """`call` 是否位于 `if checks.get(...):` 的函数体里（statements 是语句列表）。"""
    for stmt in statements:
        for node in ast.walk(stmt):
            if not isinstance(node, ast.If):
                continue
            test = node.test
            if not (isinstance(test, ast.Call)
                    and isinstance(test.func, ast.Attribute)
                    and test.func.attr == 'get'
                    and isinstance(test.func.value, ast.Name)
                    and test.func.value.id == 'checks'):
                continue
            if any(item is call for item in ast.walk(node)):
                return True
    return False


class MarkSkippedBehaviourTest(unittest.TestCase):
    """守门 1：mark_skipped() 的写入语义。"""

    @classmethod
    def setUpClass(cls):
        cls.mod = _load_verify()

    def test_records_five_names_as_deferred(self):
        report = {'checks': {}, 'deferred_checks': {}}
        reason = self.mod.VOICE_MODELS_ABSENT_REASON
        self.mod.mark_skipped(report, list(SKIPPED_NAMES), reason)

        for name in SKIPPED_NAMES:
            self.assertIn(name, report['deferred_checks'])
            self.assertIs(report['deferred_checks'][name], False,
                          'deferred 的值必须是 False（不是字符串/None）')
            self.assertEqual(report['skip_reasons'][name], reason)
            self.assertIn('外部语音模型未随包提供', report['skip_reasons'][name],
                          '原因要能看出是缺外部语音模型')
            self.assertIn('不拷权重', report['skip_reasons'][name],
                          '原因要说明默认构建不拷权重')
        self.assertEqual(report['checks'], {},
                         '跳过不能写成通过（checks 里不能出现这些名字）')
        # 报告要能落盘成 JSON
        json.dumps(report, ensure_ascii=False)

    def test_existing_checks_not_overwritten(self):
        report = {'checks': {'gui_inference': True}, 'deferred_checks': {}}
        self.mod.mark_skipped(report, ['gui_inference', 'worker_ipc'], 'reason')
        self.assertIs(report['checks']['gui_inference'], True,
                      '已跑出的结果不能被跳过覆盖')
        self.assertNotIn('gui_inference', report['deferred_checks'])
        self.assertNotIn('gui_inference', report['skip_reasons'])
        self.assertIs(report['deferred_checks']['worker_ipc'], False)

    def test_existing_deferred_failure_not_downgraded(self):
        """deferred_checks 里已有 True 时，setdefault 不能把它改成 False。"""
        report = {'checks': {}, 'deferred_checks': {'worker_ipc': True}}
        self.mod.mark_skipped(report, ['worker_ipc'], 'reason')
        self.assertIs(report['deferred_checks']['worker_ipc'], True)

    def test_repeated_calls_idempotent(self):
        report = {'checks': {}, 'deferred_checks': {}}
        reason = self.mod.VOICE_MODELS_ABSENT_REASON
        self.mod.mark_skipped(report, list(SKIPPED_NAMES), reason)
        first = json.dumps(report, ensure_ascii=False, sort_keys=True)
        self.mod.mark_skipped(report, list(SKIPPED_NAMES), reason)
        self.assertEqual(
            json.dumps(report, ensure_ascii=False, sort_keys=True), first,
            '同样的调用重复执行结果必须一致')


class GateStructureTest(unittest.TestCase):
    """守门 2：两处缺模型的门都必须有 else 记录跳过（AST 断言）。"""

    def test_two_voice_gates_exist(self):
        gates = _voice_gate_ifs()
        self.assertEqual(len(gates), 2,
                         '应以 external[\'voice\'] 为条件恰好两处门')
        self.assertLess(gates[0].lineno, gates[1].lineno)

    def test_gates_have_else_calling_mark_skipped(self):
        gates = _voice_gate_ifs()
        expected = [
            {'_inference', 'gpu_inference'},   # gui / worker 推理 + gui 的 GPU 项
            {'worker_ipc', 'worker_record_stop'},
        ]
        for gate, names in zip(gates, expected):
            with self.subTest(line=gate.lineno):
                self.assertTrue(gate.orelse,
                                f'{gate.lineno} 行的 if 缺 else：缺模型时检查会静默消失')
                calls = [c for stmt in gate.orelse for c in _calls(stmt, 'mark_skipped')]
                self.assertTrue(calls,
                                f'{gate.lineno} 行的 else 必须调用 mark_skipped')
                recorded = set()
                for call in calls:
                    # names 是第 2 个位置参数
                    self.assertGreaterEqual(len(call.args), 3,
                                            'mark_skipped(report, names, reason) 三个参数')
                    recorded |= _string_consts(call.args[1])
                    self.assertTrue(
                        _guarded_by_checks_get(gate.orelse, call),
                        f'{gate.lineno} 行：只有 checks.get(...) 为真时才记 deferred'
                        '（基础检查失败就是失败，不能当跳过）',
                    )
                self.assertTrue(names <= recorded,
                                f'{gate.lineno} 行漏记了 {sorted(names - recorded)}')


if __name__ == '__main__':
    unittest.main()
