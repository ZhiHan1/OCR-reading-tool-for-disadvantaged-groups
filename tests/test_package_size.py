"""守门测试：打包体积控制（模型外置 + Qt / funasr 瘦身）。

背景：发布包曾达 4.45 GiB，其中模型只占约 0.9 GiB，大头是
CUDA 运行库 1.8 GiB 与整包 PySide6 448 MiB（含 3D/图表/PDF/虚拟键盘）。

这里锁住「不会随 bug 回归而膨胀」的几条规则，纯静态检查 spec，
不需要跑完整打包：
  ① 权重不进包（.onnx/.pt/.gguf 等）
  ② PySide6 只保留界面真正需要的 Qt 模块
  ③ funasr 的评测依赖（sklearn/numba/llvmlite）不进 worker
  ④ Chromium 本地化包只留中英文
"""
import ast
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

SPEC = ROOT / 'OCR_Reader_Web.spec'
QML_SPEC = ROOT / 'OCR_Reader_Qml.spec'


def _load_spec_namespace(spec=SPEC):
    """把 spec 里的 _QT_KEEP 与 no_weights 取出来单独执行（不触发真实打包）。"""
    source = spec.read_text(encoding='utf-8')
    tree = ast.parse(source)
    namespace = {'Path': Path}
    wanted = {'_QT_KEEP', '_QML_KEEP_DIRS', '_QML_KEEP_CONTAINERS', '_ASR_ONLY_EXCLUDES'}
    for node in tree.body:
        if (isinstance(node, ast.Assign)
                and isinstance(node.targets[0], ast.Name)
                and node.targets[0].id in wanted):
            exec(compile(ast.Module([node], []), '<spec>', 'exec'), namespace)
        elif isinstance(node, ast.FunctionDef) and node.name == 'no_weights':
            exec(compile(ast.Module([node], []), '<spec>', 'exec'), namespace)
    return namespace


class SpecWeightsTest(unittest.TestCase):
    """① 任何模型权重都不能进包。"""

    def setUp(self):
        self.no_weights = _load_spec_namespace()['no_weights']

    def test_model_weights_stripped(self):
        items = [[f'_internal/{name}', '', ''] for name in
                 ('model.onnx', 'model.pt', 'model.pth', 'x.gguf', 'x.safetensors', 'x.ckpt')]
        self.assertEqual(self.no_weights(items), [], '模型权重必须全部剔除')

    def test_debug_and_pdb_stripped(self):
        items = [['a.pdb', '', ''], ['b.lib', '', ''],
                 ['icudtl.debug.pak', '', ''],
                 ['v8_context_snapshot.debug.bin', '', '']]
        self.assertEqual(self.no_weights(items), [], '调试符号不能进发布包')

    def test_normal_files_kept(self):
        items = [['qt_web/web/index.html', '', ''], ['config.yaml', '', '']]
        self.assertEqual(len(self.no_weights(items)), 2, '普通文件不能被误删')


class QtSlimTest(unittest.TestCase):
    """② PySide6 只保留 QtWebEngine 依赖闭包。"""

    @classmethod
    def setUpClass(cls):
        ns = _load_spec_namespace()
        cls.keep = ns['_QT_KEEP']

    def _filter(self, *names):
        items = [[f'PySide6/{n}', '', ''] for n in names]
        # 每次重新取函数：挂在类上会被绑定成方法，多传一个 self
        return {Path(i[0]).name for i in _load_spec_namespace()['no_weights'](items)}

    def test_webengine_kept(self):
        """界面完全依赖 QWebEngine，缺一个都起不来。"""
        required = ['Qt6WebEngineCore.dll', 'Qt6WebEngineWidgets.dll',
                    'Qt6Core.dll', 'Qt6Gui.dll', 'Qt6Widgets.dll',
                    'Qt6Network.dll', 'Qt6WebChannel.dll']
        kept = self._filter(*required)
        self.assertEqual(kept, set(required), f'这些 DLL 必须保留: {required}')

    def test_opengl_software_fallback_kept(self):
        """opengl32sw 不在导入表里，是 qt6gui 的隐式回退，删了无显卡机器会黑屏。"""
        self.assertIn('opengl32sw.dll', self.keep,
                      'opengl32sw.dll 必须留在保留清单里')
        self.assertIn('opengl32sw.dll', self._filter('opengl32sw.dll'))

    def test_unused_qt_modules_removed(self):
        """3D / 图表 / PDF / 多媒体 / 虚拟键盘 / 测试模块都用不到。"""
        unused = ['Qt6Quick3D.dll', 'Qt6Charts.dll', 'Qt6Pdf.dll',
                  'Qt6Multimedia.dll', 'Qt6VirtualKeyboard.dll', 'Qt6Test.dll',
                  'Qt6DataVisualization.dll', 'Qt6Graphs.dll',
                  'Qt63DRender.dll', 'Qt6Sensors.dll']
        kept = self._filter(*unused)
        self.assertEqual(kept, set(), f'这些模块应被剔除，实际仍在: {kept}')

    def test_every_kept_dll_is_qt(self):
        """保留清单里不该混入非 Qt 的 DLL（防止手滑写错名字）。"""
        for name in self.keep:
            self.assertTrue(name.startswith(('qt6', 'pyside6', 'opengl32sw')),
                            f'保留清单里的 {name} 不像 Qt 模块')

    def test_translations_only_chinese_and_english(self):
        """Chromium 的 .pak 每个语言 0.3~1.6 MiB，216 个合计 53 MiB。"""
        names = ['zh-CN.pak', 'zh-TW.pak', 'en-US.pak', 'en-GB.pak',
                 'ja.pak', 'de.pak', 'ru.pak', 'ar.pak']
        kept = self._filter(*[f'translations/{n}' for n in names])
        self.assertEqual(kept, {'zh-CN.pak', 'zh-TW.pak', 'en-US.pak', 'en-GB.pak'},
                         '只应保留中英文本地化包')

    def test_qt_qm_translations_removed(self):
        """程序没有安装任何 QTranslator，Qt 自身的 .qm 永远不加载。"""
        kept = self._filter('translations/qtbase_zh_CN.qm', 'translations/qt_zh_CN.qm')
        self.assertEqual(kept, set())

    def test_devtools_resources_removed(self):
        """11 MiB 的开发者工具资源，发布版不开 Inspector。"""
        kept = self._filter('resources/qtwebengine_devtools_resources.pak')
        self.assertEqual(kept, set())

    def test_qml_plugins_removed(self):
        kept = self._filter('plugins/qmltooling/qmldbg_native.dll')
        self.assertEqual(kept, set())


class WorkerSlimTest(unittest.TestCase):
    """③ funasr 的评测/分离依赖不进 worker。"""

    def test_asr_only_excludes_declared(self):
        source = SPEC.read_text(encoding='utf-8')
        self.assertIn('_ASR_ONLY_EXCLUDES', source,
                      'worker 必须排除 sklearn/numba/llvmlite（约 127 MiB）')
        ns = {}
        for node in ast.parse(source).body:
            if isinstance(node, ast.Assign) and getattr(node.targets[0], 'id', None) == '_ASR_ONLY_EXCLUDES':
                exec(compile(ast.Module([node], []), '<spec>', 'exec'), ns)
        excludes = set(ns.get('_ASR_ONLY_EXCLUDES', []))
        for name in ('sklearn', 'numba', 'llvmlite'):
            self.assertIn(name, excludes,
                          f'{name} 只被 funasr 的评测路径使用，应排除')

    def test_funasr_itself_not_excluded(self):
        """排除的是 funasr 的「可选依赖」，不能把 funasr 本身排掉。"""
        source = SPEC.read_text(encoding='utf-8')
        ns = {}
        for node in ast.parse(source).body:
            if isinstance(node, ast.Assign) and getattr(node.targets[0], 'id', None) == '_ASR_ONLY_EXCLUDES':
                exec(compile(ast.Module([node], []), '<spec>', 'exec'), ns)
        excludes = set(ns.get('_ASR_ONLY_EXCLUDES', []))
        self.assertNotIn('funasr', excludes, 'funasr 是 ASR 的主体，绝不能排除')
        self.assertNotIn('torch', excludes,
                         'funasr 导入时强制拉起 torch，排掉会导致语音不可用')


class CudaRuntimeTest(unittest.TestCase):
    """④ CUDA 仍随包提供（GPU 是可选项，但有显卡就要能用）。"""

    def test_cufft_not_stripped(self):
        """cufft 被 onnxruntime_providers_cuda 与 torch_cpu 引用，不能删。"""
        no_weights = _load_spec_namespace()['no_weights']
        kept = no_weights([['gpu_runtime/cufft64_11.dll', '', '']])
        self.assertEqual(len(kept), 1, 'cufft 被 CUDA EP 引用，删了 GPU 推理会崩')

    def test_cuda_provider_not_stripped(self):
        no_weights = _load_spec_namespace()['no_weights']
        kept = no_weights([['onnxruntime/capi/onnxruntime_providers_cuda.dll', '', '']])
        self.assertEqual(len(kept), 1, 'CUDA EP 是 GPU 推理的唯一入口')

    def test_tensorrt_provider_stripped(self):
        no_weights = _load_spec_namespace()['no_weights']
        kept = no_weights([['onnxruntime/capi/onnxruntime_providers_tensorrt.dll', '', '']])
        self.assertEqual(kept, [], 'TensorRT EP 与本项目无关')


class QmlSpecTest(unittest.TestCase):
    """⑤ QML 版 spec：保留 QtQuick + FluentWinUI3 闭包，剔除 WebEngine 与演示模块。"""

    @classmethod
    def setUpClass(cls):
        cls.ns = _load_spec_namespace(QML_SPEC)
        cls.keep = cls.ns['_QT_KEEP']

    def _filter(self, *names):
        items = [[f'PySide6/{n}', '', ''] for n in names]
        return {Path(i[0]).name for i in self.ns['no_weights'](items)}

    def test_qml_runtime_kept(self):
        required = [
            'Qt6Core.dll', 'Qt6Gui.dll', 'Qt6Widgets.dll', 'Qt6Network.dll',
            'Qt6OpenGL.dll', 'Qt6Qml.dll', 'Qt6QmlModels.dll',
            'Qt6QmlWorkerScript.dll', 'Qt6Quick.dll', 'Qt6QuickControls2.dll',
            'Qt6QuickControls2Basic.dll', 'Qt6QuickControls2FluentWinUI3.dll',
            'Qt6QuickControls2FluentWinUI3StyleImpl.dll',
            'Qt6QuickControls2Fusion.dll', 'Qt6QuickControls2Impl.dll',
            'Qt6QuickEffects.dll', 'Qt6QuickLayouts.dll', 'Qt6QuickShapes.dll',
            'Qt6QuickTemplates2.dll', 'Qt6Svg.dll', 'opengl32sw.dll',
        ]
        kept = self._filter(*required)
        self.assertEqual(kept, set(required), f'这些 QML 运行库必须保留: {required}')

    def test_qml_webengine_stripped(self):
        names = ['Qt6WebEngineCore.dll', 'Qt6WebEngineWidgets.dll',
                 'Qt6WebEngineQuick.dll', 'Qt6WebChannel.dll',
                 'Qt6Quick3D.dll', 'Qt6Pdf.dll', 'Qt6Charts.dll']
        kept = self._filter(*names)
        self.assertEqual(kept, set(), f'QML 版不应包含这些模块: {kept}')

    def test_qml_modules_kept(self):
        modules = [
            'qml/QtQml/qmldir', 'qml/QtQml/Models/qmldir',
            'qml/QtQml/WorkerScript/qmldir',
            'qml/QtQuick/qmldir', 'qml/QtQuick/Window/qmldir',
            'qml/QtQuick/Layouts/qmldir', 'qml/QtQuick/Effects/qmldir',
            'qml/QtQuick/Shapes/qmldir', 'qml/QtQuick/Templates/qmldir',
            'qml/QtQuick/Controls/qmldir',
            'qml/QtQuick/Controls/Basic/qmldir',
            'qml/QtQuick/Controls/Basic/impl/plugins.qmltypes',
            'qml/QtQuick/Controls/Fusion/qmldir',
            'qml/QtQuick/Controls/FluentWinUI3/qmldir',
            'qml/QtQuick/Controls/FluentWinUI3/Button.qml',
            'qml/QtQuick/Controls/FluentWinUI3/impl/plugins.qmltypes',
            'qml/QtQuick/Controls/impl/qmldir',
            'plugins/qmltooling/qmldbg_native.dll',
        ]
        kept_paths = {
            item[0].replace('\\', '/')
            for item in self.ns['no_weights'](
                [[f'PySide6/{m}', '', ''] for m in modules]
            )
        }
        self.assertNotIn('PySide6/plugins/qmltooling/qmldbg_native.dll',
                         kept_paths, '发布版不带 QML 调试插件')
        missing = sorted(f'PySide6/{m}' for m in modules
                         if not m.endswith('.dll')
                         and f'PySide6/{m}' not in kept_paths)
        self.assertEqual(missing, [], f'这些 QML 模块文件必须保留: {missing}')

    def test_qml_unused_modules_and_designers_removed(self):
        unused = [
            'qml/QtQuick/Controls/Imagine/qmldir',
            'qml/QtQuick/Controls/Material/qmldir',
            'qml/QtQuick/Controls/Universal/qmldir',
            'qml/QtQuick/Controls/Windows/qmldir',
            'qml/QtQuick/Controls/designer/qmldir',
            'qml/QtQuick/Shapes/DesignHelpers/qmldir',
            'qml/QtQuick/Shapes/DesignHelpers/qtquickshapesdesignhelpersplugin.dll',
            'qml/QtQuick/Pdf/qmldir',
            'qml/QtQuick3D/qmldir',
            'qml/QtCharts/qmldir',
            'qml/QtQuick/Dialogs/qmldir',
            'qml/Qt/labs/animation/qmldir',
        ]
        kept_paths = {
            item[0].replace('\\', '/')
            for item in self.ns['no_weights'](
                [[f'PySide6/{m}', '', ''] for m in unused]
            )
        }
        self.assertEqual(kept_paths, set(), f'这些模块应被剔除: {sorted(kept_paths)}')

    def test_qml_weights_stripped(self):
        items = [[f'_internal/{name}', '', ''] for name in
                 ('model.onnx', 'model.pt', 'x.gguf', 'x.safetensors')]
        self.assertEqual(self.ns['no_weights'](items), [],
                         '模型权重不能进 QML 包')

    def test_qml_kept_dll_names_sane(self):
        for name in self.keep:
            self.assertTrue(name.startswith(('qt6', 'pyside6', 'opengl32sw')),
                            f'保留清单里的 {name} 不像 Qt 模块')

    def test_qml_spec_source_assets_and_excludes(self):
        source = QML_SPEC.read_text(encoding='utf-8')
        self.assertIn("'qt_qml/qml'", source,
                      'QML spec 必须收录 qt_qml/qml 数据目录')
        self.assertNotIn("'qt_web/web'", source,
                         'QML spec 不能收录 Web 前端资源')
        self.assertIn('qml_entry.py', source, 'QML spec 入口必须是 qml_entry.py')
        self.assertIn('PySide6.QtWebEngineCore', source,
                      'QML GUI 必须排除 QtWebEngineCore')
        # 反向验证抓到的真实缺陷：worker 入口 --self-test 要导入
        # qt_web.release_worker_check；若把它写进 worker 的 excludes，
        # 打包能过但 worker 自检报 ModuleNotFoundError（no report）。
        tree = ast.parse(source)
        worker = next(
            n for n in ast.walk(tree)
            if isinstance(n, ast.Call)
            and isinstance(n.func, ast.Name) and n.func.id == 'Analysis'
            and n.args
            and any(isinstance(a, ast.Constant) and a.value == 'voice_worker_entry.py'
                    for a in ast.walk(n.args[0]))
        )
        excludes = {
            node.value for node in ast.walk(
                next(kw.value for kw in worker.keywords if kw.arg == 'excludes')
            )
            if isinstance(node, ast.Constant) and isinstance(node.value, str)
        }
        self.assertNotIn('qt_web.release_worker_check', excludes,
                         'worker 自检依赖 qt_web.release_worker_check，不能从 worker 排除')
        self.assertIn('qt_web.release_gui_check', excludes,
                      'worker 不需要 GUI 自检模块')


if __name__ == '__main__':
    unittest.main()
