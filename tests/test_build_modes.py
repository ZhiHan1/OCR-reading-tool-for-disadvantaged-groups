"""两种打包方式（含/不含 CUDA）的守门测试（KB-PERF-020）。

**用户需求**：「可以弄两种打包方式」

**为什么需要两种**（实测数据，本机 RTX 3060 Ti）：
- CUDA 运行库 `_internal/gpu_runtime` 1843.8 MB + `onnxruntime_providers_cuda.dll`
  298.1 MB ≈ **2142 MB**；
- 换来 OCR **3.29~4.83 倍**加速（一行字 61→19 ms，表格 233→48 ms），
  文本结果完全一致。

所以：有 NVIDIA 显卡的用户值得用完整版；没有显卡的用户那 2.1 GB 纯属浪费。

本测试守住：
1. `--no-cuda` 开关存在且会带 `-cpu` 产物名后缀；
2. CPU 版跳过 CUDA staging、删掉 CUDA EP、把 `ocr.device` 固定为 cpu；
3. 自检脚本能识别 CPU 版并**反向断言**（CUDA 构件必须不存在）；
4. 完整版行为不变。
"""
import ast
import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _src(name: str) -> str:
    return (ROOT / name).read_text(encoding='utf-8')


def _func(path: str, name: str) -> str:
    tree = ast.parse(_src(path))
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            body = [n for n in node.body
                    if not (isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)
                            and isinstance(n.value.value, str))]
            return '\n'.join(ast.unparse(n) for n in body)
    return ''


class NoCudaFlagTest(unittest.TestCase):
    """守门 1：开关与产物命名。"""

    def test_flag_exists(self):
        """必须提供 `--no-cuda` 参数。

        ⚠️ 不能用 assertIn('--no-cuda', stdout)：把参数改名成
        `--no-cuda-REMOVED` 后仍是它的前缀，断言照样通过
        （反向验证抓到过）。必须精确匹配「独立参数」——后面跟空白。
        """
        out = subprocess.run([sys.executable, 'build_web.py', '--help'],
                             capture_output=True, text=True, encoding='utf-8',
                             errors='replace', cwd=str(ROOT))
        self.assertIsNotNone(
            re.search(r'^\s*--no-cuda\s', out.stdout, re.M),
            'build_web.py 必须提供独立的 --no-cuda 参数')

    def test_cpu_suffix_in_name(self):
        body = _func('build_web.py', 'main')
        self.assertIn("'cpu' if args.no_cuda else ''", body,
                      'CPU 版产物名必须带 cpu 后缀，避免与完整版混淆覆盖')

    def test_help_mentions_saving(self):
        out = subprocess.run([sys.executable, 'build_web.py', '--help'],
                             capture_output=True, text=True, encoding='utf-8',
                             errors='replace', cwd=str(ROOT))
        self.assertIn('2.1', out.stdout,
                      '帮助里要写明省多少，用户才知道怎么选')


class CpuBuildStepsTest(unittest.TestCase):
    """守门 2：CPU 版的打包动作。"""

    def test_skips_gpu_staging(self):
        """CPU 分支必须跳过 CUDA staging，完整分支必须调用它。

        ⚠️ 不能用「找 args.no_cuda 后截 1600 字符」——
        产物命名处也出现 args.no_cuda，且截断会漏掉后面的完整分支
        （反向验证抓到过这个假阴性）。改为分别断言两条分支。
        """
        src = _src('build_web.py')
        # CPU 分支：明确跳过
        idx = src.find('if args.no_cuda:')
        self.assertGreaterEqual(idx, 0, 'main() 必须按 no_cuda 分支')
        end = src.find('else:', idx)
        self.assertGreater(end, idx, 'CPU 分支必须配 else')
        cpu_branch = src[idx:end]
        self.assertIn('跳过', cpu_branch, 'CPU 版应提示已跳过 CUDA staging')
        self.assertNotIn('stage_gpu_runtime', cpu_branch,
                         'CPU 分支里不能调用 stage_gpu_runtime')

        # 完整分支：必须 stage
        tail = src[end:]
        nxt = tail.find('say(\'staging 完成\')')
        full_branch = tail[:nxt] if nxt > 0 else tail[:1200]
        self.assertIn('stage_gpu_runtime', full_branch,
                      '完整版必须调用 stage_gpu_runtime')

    def test_removes_cuda_provider(self):
        body = _func('build_web.py', 'main')
        self.assertIn('onnxruntime_providers_cuda.dll', body,
                      'CPU 版必须删除 CUDA EP（298 MB）')

    def test_removes_manifest(self):
        body = _func('build_web.py', 'main')
        self.assertIn('gpu-runtime-manifest.json', body,
                      'CPU 版不能留下 CUDA 清单，否则自检会误判')

    def test_pins_ocr_device_to_cpu(self):
        body = _func('build_web.py', 'assert_cpu_only_config')
        self.assertTrue(body, '必须有 assert_cpu_only_config()')
        self.assertIn('device', body)
        self.assertIn('cpu', body)

    def test_config_write_is_bomless(self):
        """写 config.yaml 必须无 BOM（项目写作纪律）。"""
        body = _func('build_web.py', 'assert_cpu_only_config')
        self.assertIn('write_bytes', body,
                      '必须用字节级写入，避免 PowerShell 编码事故')
        self.assertIn('encode(\'utf-8\')', body)


class VerifyRecognisesCpuBuildTest(unittest.TestCase):
    """守门 3：自检要能区分两种产物。"""

    def test_detects_cpu_only(self):
        body = _func('tools/verify_web_release.py', 'main')
        self.assertIn('cpu_only', body, '自检必须识别 CPU 版')
        self.assertIn('onnxruntime_providers_cuda.dll', body)

    def test_reverse_asserts_cuda_absent(self):
        src = _src('tools/verify_web_release.py')
        idx = src.find('if cpu_only:')
        self.assertGreaterEqual(idx, 0)
        seg = src[idx:idx + 700]
        self.assertIn("not gpu_manifest.exists()", seg,
                      'CPU 版必须断言 CUDA 清单不存在')
        self.assertIn('not bool', seg,
                      'CPU 版必须断言 CUDA EP 不存在')

    def test_expect_gpu_follows_mode(self):
        src = _src('tools/verify_web_release.py')
        self.assertIn("'expect_gpu': not cpu_only", src,
                      'CPU 版不能期待 CUDAExecutionProvider')

    def test_gpu_inference_branch(self):
        """CPU 版要有单独分支：证明 OCR 真的加载并推理成功，而不是要求 CUDA。

        ⚠️ 判据必须用报告里**真实存在**的字段：
        GUI 自检报告的顶层键是
        `imports/ui_file/icon/folders/config_created/sapi_voices/mp3_encoding/
         auto_discovery/ocr_text_recognition/cpu_providers/cpu_inference/
         external_model_tests/pages/voice_models/translation_models/ok`
        ——**没有顶层 `ocr`，也没有顶层 `gpu_inference`**。
        OCR 的证据在 `external_model_tests['ocr'] == 'loaded_and_inferred'`。
        曾经写成 `data.get('ocr')` 导致该项恒为 False（实测自检失败才发现）。
        """
        src = _src('tools/verify_web_release.py')
        marker = "checks['gpu_inference']"
        positions = []
        start = 0
        while True:
            i = src.find(marker, start)
            if i < 0:
                break
            positions.append(i)
            start = i + 1
        self.assertGreaterEqual(len(positions), 2,
                                'CPU 版与完整版应各有一处 gpu_inference 赋值')
        cpu_block = src[positions[0] - 500: positions[-1] + 200]
        self.assertIn('cpu_only', cpu_block, 'CPU 版必须单独处理 gpu_inference')
        self.assertIn('external_model_tests', cpu_block,
                      '必须用报告里真实存在的 external_model_tests 字段')
        self.assertIn('loaded_and_inferred', cpu_block,
                      '要断言 OCR 真的加载并推理成功')

        # 反向断言必须走 AST：ast.unparse 会剥掉注释，
        # 而源码原文匹配会命中我自己写的「写成 data.get('ocr') 会恒为 False」
        # 这句注释（本次实测被抓到，是同一类假阳性）。
        code = _func('tools/verify_web_release.py', 'main')
        self.assertNotIn("data.get('ocr')", code,
                         "顶层没有 'ocr' 键，代码里不能用它做判据")

    def test_path_not_forced_when_missing(self):
        """CPU 版没有 gpu_runtime 目录，不能强行拼进 PATH。"""
        src = _src('tools/verify_web_release.py')
        self.assertIn('if runtime_path.is_dir()', src,
                      '只有目录存在时才加 PATH')


class ExternModelsOptionalTest(unittest.TestCase):
    """守门 5：默认「纯出程序」不得因缺模型判失败。

    权重外置是设计约定（`build_web.py` 文件头：缺模型不是打包错误）。
    早期自检把「缺模型」直接判 False，导致 `py -3.14 build_web.py --no-cuda`
    生成的**可用产物**拿不到 `WEB_BUILD_OK`（2026-11-25 实测）。
    """

    def test_flag_parsed_and_default_lenient(self):
        src = _src('tools/verify_web_release.py')
        self.assertIn('--expect-models', src,
                      '自检必须能区分「这次是否要求带模型」')
        body = _func('tools/verify_web_release.py', 'main')
        self.assertIn("expect_models = '--expect-models' in argv", body)
        self.assertIn('deferred_checks', body,
                      '缺模型要记进 deferred_checks，而不是判失败')
        # 精确到 AST：不许 `checks['ocr_runtime_assets'] = ...` 之类直写，
        # 否则那个开关就形同虚设（反向验证抓到过一次）。
        tree = ast.parse(_src('tools/verify_web_release.py'))
        guards = ('ocr_runtime_assets', 'voice_models_external', 'voice_registry')
        direct = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if (isinstance(target, ast.Subscript)
                            and getattr(target.value, 'id', '') == 'checks'
                            and isinstance(target.slice, ast.Constant)):
                        if target.slice.value in guards:
                            direct.add(target.slice.value)
        self.assertEqual(direct, set(),
                         f'这些检查必须走 model_check()，不能绕过开关：{direct}')

    def test_build_passes_flag_only_when_syncing(self):
        body = _func('build_web.py', 'main')
        idx = body.find('--expect-models')
        self.assertGreaterEqual(idx, 0,
                               '带模型打包才会向自检传 --expect-models')
        guard = body.rfind('if args.sync_models', 0, idx)
        self.assertGreaterEqual(guard, 0,
                               '--expect-models 必须由 --sync-models 控制')
        # 没有同步模型时绝不能传该开关（否则又回到「缺模型就失败」）
        seg = body[idx - 200:idx + 200]
        self.assertIn('verify_args.append', seg)
        self.assertIn('if args.sync_models', seg)

    def test_missing_models_reported_not_silently_dropped(self):
        body = _func('tools/verify_web_release.py', 'main')
        self.assertIn("report['deferred_checks'][name] = value", body,
                      'deferred 的检查项仍要写进报告，便于人工核查')
    """守门 4：两种产物互不干扰。"""

    def test_full_build_unchanged(self):
        """完整版仍必须 stage CUDA（不能因为加开关把默认行为改坏）。"""
        body = _func('build_web.py', 'main')
        self.assertIn("run(py('tools/stage_gpu_runtime.py'", body,
                      '完整版必须仍然调用 stage_gpu_runtime.py')
        self.assertIn('stage_gpu_runtime.py', body)

    def test_doc_mentions_both_modes(self):
        head = _src('build_web.py')[:1200]
        self.assertIn('--no-cuda', head,
                      '文件头用法说明要列出两种打包方式')


class QmlBuildModeTest(unittest.TestCase):
    """守门 6：QML（Win11 Fluent）打包入口与 Web 并行，互不影响。"""

    def test_ui_flag_choices_and_default(self):
        tree = ast.parse(_src('build_web.py'))
        found = None
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr == 'add_argument'
                    and node.args
                    and isinstance(node.args[0], ast.Constant)
                    and node.args[0].value == '--ui'):
                found = node
        self.assertIsNotNone(found, 'build_web.py 必须提供 --ui 参数')
        kw = {item.arg: item.value for item in found.keywords}
        self.assertEqual(ast.literal_eval(kw['choices']), ('web', 'qml', 'both'),
                         '--ui 只能选 web / qml / both')
        self.assertEqual(ast.literal_eval(kw['default']), 'web',
                         '默认仍必须是 web，保持老 Web 打包行为不变')

    def test_qml_preflight_and_exes(self):
        tree = ast.parse(_src('build_web.py'))
        constants = {}
        for node in tree.body:
            if (isinstance(node, ast.Assign)
                    and isinstance(node.targets[0], ast.Name)):
                try:
                    constants[node.targets[0].id] = ast.literal_eval(node.value)
                except (ValueError, TypeError, SyntaxError):
                    pass
        self.assertIn('PySide6.QtQml', constants.get('QML_PREFLIGHT', ''),
                      'QML 预检必须检查 QtQml')
        self.assertNotIn('QtWebEngineWidgets', constants.get('QML_PREFLIGHT', ''),
                         'QML 预检不能依赖 WebEngine')
        self.assertEqual(constants.get('QML_EXES'),
                         ('OCR_Reader_QML.exe', 'OCR_VoiceWorker.exe'),
                         'QML 主程序名必须是 OCR_Reader_QML.exe，worker 同名共用')

    def test_qml_branch_artifacts(self):
        body = _func('build_web.py', 'build_qml_release')
        self.assertTrue(body, '必须有 build_qml_release()')
        for marker in ('Qml-', 'OCR_Reader_Qml', 'OCR_Reader_Qml.spec',
                       'QML_RELEASE.md', 'latest-qml-release.txt',
                       'tools/verify_qml_release.py'):
            self.assertIn(marker, body, f'QML 打包分支缺少 {marker}')
        self.assertNotIn('verify_web_release.py', body,
                         'QML 分支不能跑 Web 版自检脚本')

    def test_qml_cpu_branch(self):
        tree = ast.parse(_src('build_web.py'))
        fn = next(n for n in tree.body
                  if isinstance(n, ast.FunctionDef) and n.name == 'build_qml_release')
        cpu_if = next(
            n for n in fn.body
            if isinstance(n, ast.If) and isinstance(n.test, ast.Name)
            and n.test.id == 'no_cuda'
        )
        cpu_src = '\n'.join(ast.unparse(stmt) for stmt in cpu_if.body)
        full_src = '\n'.join(ast.unparse(stmt) for stmt in cpu_if.orelse)
        self.assertIn('跳过', cpu_src, 'CPU 版应提示跳过 CUDA staging')
        self.assertNotIn('stage_gpu_runtime', cpu_src,
                         'CPU 分支不能调用 stage_gpu_runtime')
        self.assertIn('onnxruntime_providers_cuda.dll', cpu_src,
                      'CPU 版必须删除 CUDA EP')
        self.assertIn('gpu-runtime-manifest.json', cpu_src,
                      'CPU 版不能留下 CUDA 清单')
        self.assertIn('assert_cpu_only_config', cpu_src,
                      'CPU 版必须把随包 config.yaml 的 ocr.device 固定为 cpu')
        self.assertIn('stage_gpu_runtime', full_src,
                      '完整版仍必须调用 stage_gpu_runtime')

    def test_qml_expect_models_guard(self):
        body = _func('build_web.py', 'build_qml_release')
        idx = body.find('--expect-models')
        self.assertGreaterEqual(idx, 0,
                                '带模型打包才向 QML 自检传 --expect-models')
        guard = body.rfind('if sync_models', 0, idx)
        self.assertGreaterEqual(guard, 0,
                                '--expect-models 必须由 --sync-models 控制')
        seg = body[idx - 200:idx + 200]
        self.assertIn('verify_args.append', seg)
        self.assertIn('if sync_models', seg)

    def test_both_runs_qml_after_web(self):
        body = _func('build_web.py', 'main')
        self.assertIn("if args.ui == 'qml':", body)
        self.assertIn("if args.ui == 'both':", body)
        web_marker = body.find('WEB_BUILD_OK')
        self.assertGreaterEqual(web_marker, 0)
        both = body.find("if args.ui == 'both':")
        self.assertGreater(both, web_marker,
                           'both 必须等 Web 产物与自检全部完成后才跑 QML')


if __name__ == '__main__':
    unittest.main()
