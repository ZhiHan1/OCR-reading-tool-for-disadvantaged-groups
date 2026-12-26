"""仅通过 --self-test 显式执行的 QML 发布版自检，输出 JSON 报告。

在冻结进程里走真实启动路径：``make_app`` → ``load_window`` → 展示窗口，
逐项核对 QML 引擎、FluentWinUI3 样式、Mica、六个页面、图标、目录、音色与
MP3 编码；带 ``--test-models`` 时再做 OCR / 翻译 GGUF 的真实加载与推理。

结束时先 ``shell.shutdown()``（隐藏托盘/悬浮窗、停计时器、关语音、停热键、
停翻译 worker），再写报告并 ``os._exit``，避免 Qt / 托盘残留卡住进程。
"""
import json
import os
from pathlib import Path
import sys
import time
import traceback

from qt_web.release_check_common import imports, save


def _pump(app, milliseconds):
    """在不进 app.exec() 的情况下驱动事件循环一小段时间。"""
    deadline = time.monotonic() + milliseconds / 1000.0
    while time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.01)


def gui_check(path):
    report = {
        'imports': imports([
            'PySide6.QtQml', 'PySide6.QtQuick', 'PySide6.QtQuickControls2',
            'rapidocr', 'onnxruntime', 'llama_cpp', 'win32com.client',
            'pythoncom', 'pywintypes', 'edge_tts', 'aiohttp', 'certifi',
            'lameenc', 'pystray._win32',
        ]),
        'ok': False,
    }
    app = None
    shell = None
    win = None
    try:
        from PySide6.QtCore import QObject
        from PySide6.QtGui import QIcon
        from PySide6.QtQuickControls2 import QQuickStyle
        from qt_qml.main import SystemBridge, load_window, make_app
        from qt_qml.shell import QmlWindowShell
        from utils.paths import app_root, model_drop_root, resource_root

        app = make_app([])
        report['fluent_style_present'] = QQuickStyle.name() == 'FluentWinUI3'

        shell = QmlWindowShell()
        engine, win = load_window(shell=shell)
        report['qml_engine_loads'] = bool(engine.rootObjects())

        win.show()
        try:
            win.requestActivate()
        except Exception:  # noqa: BLE001
            pass
        _pump(app, 1200)

        system = engine.findChild(SystemBridge)
        mica = system.micaReadback() if system is not None else -1
        report['mica_readback'] = mica
        report['mica_capable'] = mica == 2

        page_anchors = (
            ('home', 'homeResultArea'),
            ('translate', 'translatePage'),
            ('tts', 'ttsPage'),
            ('voice_input', 'voicePage'),
            ('settings', 'settingsFuncTab'),
            ('about', 'aboutPage'),
        )
        pages = {}
        for name, anchor in page_anchors:
            win.setProperty('page', name)
            _pump(app, 80)
            pages[name] = bool(
                win.property('page') == name
                and win.findChild(QObject, anchor) is not None
            )
        win.setProperty('page', 'home')
        _pump(app, 80)
        report['pages'] = pages
        report['voice_float'] = win.findChild(QObject, 'voiceFloat') is not None

        logo = resource_root() / 'Logo.ico'
        report['icon'] = bool(logo.is_file() and not QIcon(str(logo)).isNull())
        report['folders'] = {
            kind: model_drop_root(kind).is_dir()
            for kind in ('voice', 'translation')
        }
        report['config_created'] = (app_root() / 'config.yaml').is_file()

        from core.tts import get_available_voices
        report['sapi_voices'] = len(get_available_voices())

        import lameenc
        encoder = lameenc.Encoder()
        encoder.set_bit_rate(64)
        encoder.set_in_sample_rate(16000)
        encoder.set_channels(1)
        encoder.set_quality(5)
        report['mp3_encoding'] = len(encoder.encode(bytes(3200)) + encoder.flush()) > 0

        state_result = shell.api.call('state', {}) if shell.api is not None else {}
        report['state_ok'] = isinstance(state_result, dict) and state_result.get('ok') is True

        if '--test-models' in sys.argv:
            spec = json.loads(Path(sys.argv[sys.argv.index('--test-models') + 1]).read_text(encoding='utf-8'))
            from rapidocr import RapidOCR
            import numpy as np
            params = {
                component + '.model_path': str(Path(spec['ocr']) / filename)
                for component, filename in [
                    ('Det', 'PP-OCRv6_det_small.onnx'),
                    ('Cls', 'ch_ppocr_mobile_v2.0_cls_mobile.onnx'),
                    ('Rec', 'PP-OCRv6_rec_small.onnx'),
                ]
            }
            ocr = RapidOCR(params=params)
            ocr(np.full((80, 320, 3), 255, dtype=np.uint8))
            from PIL import Image, ImageDraw, ImageFont
            from core.ocr_engine import OCREngine
            font = ImageFont.truetype(r'C:\Windows\Fonts\arial.ttf', 64)
            sample = Image.new('RGB', (1000, 180), 'white')
            ImageDraw.Draw(sample).text((30, 35), 'OCR TEST 123', font=font, fill='black')
            engine = OCREngine()
            recognized = engine.recognize(sample)
            report['ocr_text_recognition'] = recognized
            if 'OCR' not in recognized.upper() or '123' not in recognized:
                raise RuntimeError('Packaged OCR did not recognize the generated text: ' + repr(recognized))
            import onnxruntime as ort
            det_model = str(Path(spec['ocr']) / 'PP-OCRv6_det_small.onnx')
            cpu_session = ort.InferenceSession(det_model, providers=['CPUExecutionProvider'])
            report['cpu_providers'] = cpu_session.get_providers()
            if 'CPUExecutionProvider' not in report['cpu_providers']:
                raise RuntimeError('CPU execution provider unavailable')
            inputs = {
                item.name: np.zeros(
                    [int(dim) if isinstance(dim, int) else 64 for dim in item.shape],
                    dtype=np.float32,
                )
                for item in cpu_session.get_inputs()
            }
            cpu_session.run(None, inputs)
            report['cpu_inference'] = 'CPUExecutionProvider passed'
            if spec.get('expect_gpu'):
                providers = ort.get_available_providers()
                report['gpu_providers'] = providers
                if 'CUDAExecutionProvider' not in providers:
                    raise RuntimeError('CUDA execution provider unavailable: ' + repr(providers))
                gpu_session = ort.InferenceSession(
                    det_model, providers=['CUDAExecutionProvider', 'CPUExecutionProvider']
                )
                report['gpu_session_providers'] = gpu_session.get_providers()
                if 'CUDAExecutionProvider' not in report['gpu_session_providers']:
                    raise RuntimeError('CUDA provider failed to load: ' + repr(report['gpu_session_providers']))
                gpu_inputs = {
                    item.name: np.zeros(
                        [int(dim) if isinstance(dim, int) else 64 for dim in item.shape],
                        dtype=np.float32,
                    )
                    for item in gpu_session.get_inputs()
                }
                gpu_session.run(None, gpu_inputs)
                report['gpu_inference'] = 'CUDAExecutionProvider passed'
            from llama_cpp import Llama
            llm = Llama(model_path=spec['gguf'], n_ctx=128, n_threads=2, n_gpu_layers=0, verbose=False)
            llm('Hello', max_tokens=1)
            llm.close()
            report['external_model_tests'] = {
                'ocr': 'loaded_and_inferred',
                'gguf': 'loaded_and_inferred',
            }

        report['ok'] = bool(
            all(value == 'ok' for value in report['imports'].values())
            and report['qml_engine_loads']
            and report['fluent_style_present']
            and report['mica_capable']
            and report['voice_float']
            and report['icon']
            and all(report['folders'].values())
            and report['config_created']
            and report['sapi_voices'] > 0
            and report['mp3_encoding']
            and report['state_ok']
            and all(pages.values())
        )
    except Exception:
        report['error'] = traceback.format_exc()
        report['ok'] = False
    finally:
        if shell is not None:
            try:
                shell.shutdown()
            except Exception:  # noqa: BLE001
                pass
        if win is not None:
            try:
                win.setProperty('allowClose', True)
                win.close()
            except Exception:  # noqa: BLE001
                pass
        if app is not None:
            try:
                _pump(app, 150)
            except Exception:  # noqa: BLE001
                pass
        try:
            save(report, path)
        except Exception:  # noqa: BLE001
            pass
    try:
        sys.stdout.flush()
        sys.stderr.flush()
    except Exception:  # noqa: BLE001
        pass
    os._exit(0 if report.get('ok') else 1)
