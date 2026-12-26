"""QML 版打包自检与发布验证脚本的守门测试。

与 `tests/test_release_verify_skips.py` 并列：那套锚点锁的是老 Web 版
`tools/verify_web_release.py`，这里锁新 QML 版 `tools/verify_qml_release.py`
与两套共用的 `tools/release_verify_common.py`，保证：

1. 缺外部模型时 5 个检查项走 `mark_skipped`（deferred + skip_reasons），不静默消失；
2. `--expect-models` 仍由 `--sync-models` 控制，模型项走 `model_check()`；
3. CPU 精简版反向断言 CUDA 构件不存在，且不把不存在的 gpu_runtime 拼进 PATH；
4. QML 自检真实走 `make_app` / `load_window`，校验 FluentWinUI3、Mica、
   六个页面、无 WebEngine，并在退出前调用 `shell.shutdown()`。
"""
import ast
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VERIFY = ROOT / 'tools/verify_qml_release.py'
COMMON = ROOT / 'tools/release_verify_common.py'
CHECK = ROOT / 'qt_qml/release_gui_check.py'
ENTRY = ROOT / 'qml_entry.py'

SKIPPED_NAMES = (
    'gui_inference',
    'gpu_inference',
    'worker_inference',
    'worker_ipc',
    'worker_record_stop',
)


def _load_module(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _main_node(path=VERIFY):
    tree = ast.parse(path.read_text(encoding='utf-8'))
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == 'main':
            return node
    raise AssertionError(f'{path.name} 必须有 main()')


def _voice_gate_ifs(path=VERIFY):
    gates = []
    for node in ast.walk(_main_node(path)):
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


class CommonBehaviourTest(unittest.TestCase):
    """公共常量与辅助函数（Web / QML 共用）。"""

    @classmethod
    def setUpClass(cls):
        cls.mod = _load_module(COMMON, '_release_verify_common_probe')

    def test_constants_match_project_assets(self):
        self.assertEqual(
            self.mod.OCR_FILES,
            {'PP-OCRv6_det_small.onnx', 'ch_ppocr_mobile_v2.0_cls_mobile.onnx',
             'PP-OCRv6_rec_small.onnx'},
        )
        self.assertIn('model.int8.onnx', self.mod.ONNX_WEIGHT_FILES)
        self.assertEqual(self.mod.MODEL_FILES, ('config.yaml', 'model.pt'))

    def test_voice_model_complete_by_family(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            onnx_dir = out / '模型/语音/sensevoice-onnx'
            onnx_dir.mkdir(parents=True)
            self.assertFalse(self.mod.voice_model_complete(
                out, '模型/语音/sensevoice-onnx', 'sensevoice_onnx'))
            (onnx_dir / 'model.int8.onnx').write_bytes(b'x')
            self.assertTrue(self.mod.voice_model_complete(
                out, '模型/语音/sensevoice-onnx', 'sensevoice_onnx'))

            fun_dir = out / '模型/语音/paraformer-large'
            fun_dir.mkdir(parents=True)
            (fun_dir / 'model.pt').write_bytes(b'x')
            self.assertFalse(self.mod.voice_model_complete(
                out, '模型/语音/paraformer-large', 'paraformer_large'),
                'FunASR 家族必须同时有 config.yaml 与 model.pt')
            (fun_dir / 'config.yaml').write_text('model: x', encoding='utf-8')
            self.assertTrue(self.mod.voice_model_complete(
                out, '模型/语音/paraformer-large', 'paraformer_large'))

    def test_discover_voice_models_only_existing_dirs(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            self.assertEqual(self.mod.discover_voice_models(out), [])
            (out / '模型/语音/paraformer-onnx').mkdir(parents=True)
            found = self.mod.discover_voice_models(out)
            self.assertEqual([item[0] for item in found],
                             ['模型/语音/paraformer-onnx'])
            self.assertEqual(found[0][2], 'paraformer_onnx')

    def test_detect_cpu_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            (out / '_internal').mkdir()
            self.assertTrue(self.mod.detect_cpu_only(out),
                            '既无清单也无 CUDA EP 应识别为 CPU 版')
            (out / 'gpu-runtime-manifest.json').write_text('[]', encoding='utf-8')
            self.assertFalse(self.mod.detect_cpu_only(out),
                             '有 CUDA 清单说明是完整版')
            (out / 'gpu-runtime-manifest.json').unlink()
            cuda = out / '_internal/onnxruntime/capi/onnxruntime_providers_cuda.dll'
            cuda.parent.mkdir(parents=True)
            cuda.write_bytes(b'x')
            self.assertFalse(self.mod.detect_cpu_only(out),
                             '有 CUDA EP 说明是完整版')

    def test_mark_skipped_semantics(self):
        report = {'checks': {}, 'deferred_checks': {}}
        reason = self.mod.VOICE_MODELS_ABSENT_REASON
        self.mod.mark_skipped(report, list(SKIPPED_NAMES), reason)
        for name in SKIPPED_NAMES:
            self.assertIn(name, report['deferred_checks'])
            self.assertIs(report['deferred_checks'][name], False)
            self.assertEqual(report['skip_reasons'][name], reason)
        self.assertEqual(report['checks'], {})
        json.dumps(report, ensure_ascii=False)

        report = {'checks': {'gui_inference': True}, 'deferred_checks': {}}
        self.mod.mark_skipped(report, ['gui_inference', 'worker_ipc'], 'reason')
        self.assertIs(report['checks']['gui_inference'], True)
        self.assertNotIn('gui_inference', report['deferred_checks'])
        self.assertIs(report['deferred_checks']['worker_ipc'], False)


class QmlVerifyStructureTest(unittest.TestCase):
    """QML 版自检脚本结构：与 Web 版同语义的 CPU / deferred / 门禁。"""

    def test_uses_shared_common_module(self):
        src = VERIFY.read_text(encoding='utf-8')
        self.assertIn('release_verify_common', src,
                      'QML 验证器应复用 release_verify_common 常量与 mark_skipped')

    def test_cpu_reverse_asserts_cuda_absent(self):
        src = VERIFY.read_text(encoding='utf-8')
        idx = src.find('if cpu_only:')
        self.assertGreaterEqual(idx, 0)
        seg = src[idx:idx + 700]
        self.assertIn('not gpu_manifest.exists()', seg)
        self.assertIn('not bool', seg)
        self.assertIn("'expect_gpu': not cpu_only", src)
        self.assertIn('if runtime_path.is_dir()', src)

    def test_expect_models_guard(self):
        body = '\n'.join(ast.unparse(n) for n in _main_node().body)
        self.assertIn("expect_models = '--expect-models' in argv", body)
        self.assertIn('deferred_checks', body)
        tree = ast.parse(VERIFY.read_text(encoding='utf-8'))
        guards = ('ocr_runtime_assets', 'voice_models_external', 'voice_registry')
        direct = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if (isinstance(target, ast.Subscript)
                            and getattr(target.value, 'id', '') == 'checks'
                            and isinstance(target.slice, ast.Constant)
                            and target.slice.value in guards):
                        direct.add(target.slice.value)
        self.assertEqual(direct, set(),
                         f'这些检查必须走 model_check()，不能绕过开关：{direct}')

    def test_two_voice_gates_have_else_mark_skipped(self):
        gates = _voice_gate_ifs()
        self.assertEqual(len(gates), 2, '应以 external[\'voice\'] 为条件恰好两处门')
        expected = [
            {'_inference', 'gpu_inference'},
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
                    self.assertGreaterEqual(len(call.args), 3)
                    recorded |= _string_consts(call.args[1])
                    self.assertTrue(
                        _guarded_by_checks_get(gate.orelse, call),
                        '只有 checks.get(...) 为真时才记 deferred')
                self.assertTrue(names <= recorded,
                                f'{gate.lineno} 行漏记了 {sorted(names - recorded)}')

    def test_qml_specific_checks_present(self):
        src = VERIFY.read_text(encoding='utf-8')
        for marker in ('OCR_Reader_QML.exe', 'qml_engine_loads',
                       'fluent_style_present', 'mica_capable', 'qml_pages',
                       'no_webengine_dlls', 'qml_runtime_present',
                       'qml_modules_present', 'web_assets_excluded',
                       'gui_no_webengine_modules', 'microphone_listing'):
            self.assertIn(marker, src, f'QML 验证器缺少 {marker}')

    def test_no_web_gui_inference_bug(self):
        """顶层没有 'ocr' 键，CPU 版 OCR 证据必须用 external_model_tests。"""
        body = '\n'.join(ast.unparse(n) for n in _main_node().body)
        self.assertNotIn("data.get('ocr')", body)
        self.assertIn('external_model_tests', body)
        self.assertIn('loaded_and_inferred', body)


class QmlSelfCheckStructureTest(unittest.TestCase):
    """QML 发布版自检入口：冻结进程内真实加载 QML 并安全收尾。"""

    def test_entry_wires_self_test_and_main(self):
        src = ENTRY.read_text(encoding='utf-8')
        self.assertIn("'--self-test' in sys.argv", src)
        self.assertIn('from qt_qml.release_gui_check import gui_check', src)
        self.assertIn('from qt_qml.main import main', src)
        self.assertIn('apply_runtime_limits()', src)
        self.assertIn('multiprocessing.freeze_support()', src)

    def test_self_check_runs_real_qml_and_cleans_up(self):
        src = CHECK.read_text(encoding='utf-8')
        for marker in ('make_app', 'load_window', 'QmlWindowShell',
                       'QQuickStyle', 'FluentWinUI3', 'micaReadback',
                       'homeResultArea', 'translatePage', 'ttsPage',
                       'voicePage', 'settingsFuncTab', 'aboutPage',
                       'voiceFloat', 'shell.shutdown()', 'os._exit',
                       'release_check_common'):
            self.assertIn(marker, src, f'QML 自检缺少 {marker}')
        # shutdown 必须在 os._exit 之前
        self.assertLess(src.find('shell.shutdown()'), src.find('os._exit'))


if __name__ == '__main__':
    unittest.main()
