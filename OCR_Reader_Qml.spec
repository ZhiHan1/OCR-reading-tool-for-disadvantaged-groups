# -*- mode: python ; coding: utf-8 -*-
"""仅 QML GUI；双 EXE 共用依赖目录，不收集任何预训练权重。

与 OCR_Reader_Web.spec 并列：入口是 qml_entry.py，数据只收 qt_qml/qml，
不导入也不收集 QtWebEngine / QtWebChannel；Qt 侧保留 FluentWinUI3 与
QtQuick.Effects 等实际用到的 DLL，PySide6/qml 只保留实测导入闭包。
"""
import os
from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files, collect_submodules, copy_metadata

root = os.path.abspath(SPECPATH)
excluded = ['PyQt5','PyQt6','PySide2','tensorflow','paddle','paddleocr','openvino',
            'main_modular_win11','qt_main','onnxruntime.training',
            'IPython','notebook','jupyterlab','pytest']
data = [(os.path.join(root,'Logo.ico'),'.'),(os.path.join(root,'defaults.yaml'),'.'),
        (os.path.join(root,'qt_qml/qml'),'qt_qml/qml')]
for package in ['rapidocr','certifi']:
    data += collect_data_files(package)
for package in ['funasr','transformers','tokenizers','sentencepiece','soundfile','sounddevice',
                'kaldi-native-fbank','torch','scipy','numpy','hydra-core','omegaconf','modelscope']:
    try: data += copy_metadata(package)
    except Exception: pass
gui_hidden = ['PySide6.QtQml','PySide6.QtQuick','PySide6.QtQuickControls2','PySide6.QtSvg',
          'rapidocr.main',
          'onnxruntime','llama_cpp','pythoncom','pywintypes','win32com.client',
          'edge_tts','edge_tts.communicate','edge_tts.voices','edge_tts.drm','aiohttp',
          'certifi','lameenc','pystray._win32','sounddevice','soundfile',
          # 翻译后端是**动态导入**的：core/translation_service.py 用
          # importlib.import_module("core.xxx_translation_model") 按名字加载，
          # 字符串不在静态依赖图里，PyInstaller 一个都收不到。
          # 必须显式列出；新增翻译后端时同步加到这里。
          'core.gguf_translation_model','core.opus_translation_model',
          'core.google_translation_model','core.custom_openai_translation_model',
          'core.translation_service']
worker_hidden = ['sounddevice','soundfile','kaldi_native_fbank','sentencepiece','tokenizers','scipy.linalg'] + collect_submodules('funasr')
# funasr 只在评测/语音分离里用到 sklearn、numba、llvmlite：
#   metrics/compute_eer.py       -> sklearn.metrics.roc_curve
#   models/campplus/cluster_backend.py -> sklearn
#   models/sense_voice/whisper_lib/timing.py -> numba
# 本项目只做 ASR 推理，这三条路径都不会走到（已实测：屏蔽后
# AutoModel 仍能加载 paraformer-large 并正常推理）。
# 排除后省下 sklearn 12 MiB + llvmlite 115 MiB + numba，约 130 MiB。
_ASR_ONLY_EXCLUDES = ['sklearn','numba','llvmlite','scipy.spatial','scipy.cluster']
common = dict(pathex=[root],hookspath=[os.path.join(root,'pyinstaller_hooks')])
gui = Analysis([os.path.join(root,'qml_entry.py')],datas=data,hiddenimports=gui_hidden,
    excludes=excluded+['torch','funasr','transformers','scipy','sklearn','numba','llvmlite',
                       'qt_web.release_worker_check','qt_web.release_gui_check','qt_web.main',
                       'PySide6.QtWebEngineWidgets','PySide6.QtWebEngineCore','PySide6.QtWebChannel'],**common)
worker = Analysis([os.path.join(root,'voice_worker_entry.py')],datas=data[:2]+collect_data_files('funasr'),hiddenimports=worker_hidden,
    excludes=excluded+_ASR_ONLY_EXCLUDES+['PySide6','shiboken6','rapidocr','onnxruntime','llama_cpp','pystray','tkinter',
                                          'qt_web.main','qt_web.release_gui_check',
                                          'qt_qml.main','qt_qml.shell','qt_qml.bridge','qt_qml.release_gui_check'],**common)

# PyInstaller 的 PySide6 hook 会把整个 Qt 安装目录收进来：3D、图表、PDF、
# 虚拟键盘、WebEngine 各种模块……QML 界面只需要 QtQuick + FluentWinUI3。
# 这里按「从 QtCore/QtGui/QtWidgets/QtQml/QtQuick/QtQuickControls2 以及
# QtQuick 控件插件 DLL 的 PE 导入表出发的可达闭包」保留必需项，其余剔除。
# opengl32sw.dll 是 qt6gui 的隐式软件 OpenGL 回退，不在导入表里，必须留着。
_QT_KEEP = {
    'qt6core.dll','qt6gui.dll','qt6widgets.dll','qt6network.dll','qt6opengl.dll',
    'qt6qml.dll','qt6qmlmeta.dll','qt6qmlmodels.dll','qt6qmlworkerscript.dll',
    'qt6quick.dll','qt6quickcontrols2.dll',
    'qt6quickcontrols2basic.dll','qt6quickcontrols2basicstyleimpl.dll',
    'qt6quickcontrols2fluentwinui3.dll','qt6quickcontrols2fluentwinui3styleimpl.dll',
    'qt6quickcontrols2fusion.dll','qt6quickcontrols2fusionstyleimpl.dll',
    'qt6quickcontrols2impl.dll',
    'qt6quickeffects.dll','qt6quicklayouts.dll','qt6quickshapes.dll',
    'qt6quicktemplates2.dll','qt6svg.dll',
    'pyside6.abi3.dll','pyside6qml.abi3.dll','opengl32sw.dll',
}
# PySide6/qml 只保留实际导入闭包：QtQuick.Controls 容器本身的直接文件，
# 以及 FluentWinUI3（含其依赖的 Fusion / Basic / impl）等模块目录。
# QtQuick/Shapes/DesignHelpers 是 Qt Designer 插件，界面不导入，连同其
# 专用 DLL qt6quickshapesdesignhelpers.dll 一起剔除，避免留下悬空插件。
_QML_KEEP_DIRS = {
    'qtqml/models','qtqml/workerscript',
    'qtquick/effects','qtquick/layouts','qtquick/shapes','qtquick/templates','qtquick/window',
    'qtquick/controls/basic','qtquick/controls/fluentwinui3','qtquick/controls/fusion','qtquick/controls/impl',
}
_QML_KEEP_CONTAINERS = {'qtqml','qtquick','qtquick/controls'}
def no_weights(toc):
    out = []
    for item in toc:
        path = item[0].replace(chr(92), '/')
        lower = path.lower()
        suffix = Path(path).suffix.lower()
        if suffix in {'.onnx','.pt','.pth','.gguf','.safetensors','.ckpt','.pdb','.lib'}:
            continue
        if path.endswith('.debug.pak') or path.endswith('v8_context_snapshot.debug.bin'):
            continue
        if 'onnxruntime_providers_tensorrt.dll' in lower or '/nvidia/' in lower:
            continue
        if path.startswith(('rapidocr_onnxruntime/models/','rapidocr/models/')):
            continue
        # ---- Qt 瘦身（均为 GUI 侧，worker 侧本来就没有 PySide6）----
        if path.startswith('PySide6/qml/'):
            rel = lower[len('pyside6/qml/'):]
            if '/designhelpers/' in '/' + rel:
                continue
            keep = any(rel.startswith(module + '/') for module in _QML_KEEP_DIRS)
            if not keep:
                for container in _QML_KEEP_CONTAINERS:
                    prefix = container + '/'
                    if rel.startswith(prefix) and '/' not in rel[len(prefix):]:
                        keep = True
                        break
            if not keep:
                continue
        elif path.startswith('PySide6/'):
            name = path.rsplit('/', 1)[-1].lower()
            if name.startswith('qt6') and name.endswith('.dll') and name not in _QT_KEEP:
                continue
            # Qt 自身的 .qm 翻译：程序未安装任何 QTranslator，用不到
            if suffix == '.qm':
                continue
            # 本地化 .pak：界面语言固定中文，其余语言永不加载
            if name.endswith('.pak') and path.startswith('PySide6/translations/'):
                if not name.startswith(('zh', 'en-')):
                    continue
            # QML 工具插件：发布版不带调试器
            if path.startswith('PySide6/plugins/qmltooling/'):
                continue
        out.append(item)
    return out
gui.datas = no_weights(gui.datas)
worker.datas = no_weights(worker.datas)
gui.binaries = no_weights(gui.binaries)
worker.binaries = no_weights(worker.binaries)
gui_exe = EXE(PYZ(gui.pure),gui.scripts,[],exclude_binaries=True,name='OCR_Reader_QML',
              console=False,upx=False,icon=os.path.join(root,'Logo.ico'))
worker_exe = EXE(PYZ(worker.pure),worker.scripts,[],exclude_binaries=True,name='OCR_VoiceWorker',
                 console=True,upx=False,icon=os.path.join(root,'Logo.ico'))
coll = COLLECT(gui_exe,worker_exe,gui.binaries,gui.datas,worker.binaries,worker.datas,
               strip=False,upx=False,name='OCR_Reader_Qml')
