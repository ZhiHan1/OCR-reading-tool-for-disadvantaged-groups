"""对实际发布 EXE 自检，不依赖源码运行结果作为成功依据。"""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import queue
import threading
import time

OCR_FILES = {
    'PP-OCRv6_det_small.onnx',
    'ch_ppocr_mobile_v2.0_cls_mobile.onnx',
    'PP-OCRv6_rec_small.onnx',
}
MODEL_FILES = ('config.yaml', 'model.pt')
RUNTIME_VOICE = ('models/asr/fsmn-vad', 'models/asr/ct-punc')
# 识别模型按发布目录里实际存在的算，不再硬性要求 SenseVoice。
# 识别模型按发布目录里实际存在的算。目录名要与真实模型目录一致（KB-PERF-043）：
# 早期只列了 FunASR 的 `SenseVoiceSmall`，而现在的目录是 ONNX 版 `sensevoice-onnx`，
# 导致自检报告里 SenseVoice 永远「不存在」，掩盖了产物缺模型的问题。
#
# 三元组第 3 项是 **kind**，并且决定了文件校验方式与由谁加载：
#   - `*_onnx`：sherpa-onnx 加载（语音管线），校验 `model.int8.onnx` 等；
#   - `paraformer_large` / `sensevoice`（FunASR）：校验 `config.yaml + model.pt`，
#     由 worker 自检里的 FunASR `AutoModel` 实际加载。
VOICE_CANDIDATES = (
    ('模型/语音/sensevoice-onnx', 'SenseVoice-Small (ONNX)', 'sensevoice_onnx'),
    ('模型/语音/paraformer-onnx', 'Paraformer (ONNX)', 'paraformer_onnx'),
    ('模型/语音/paraformer-large', 'Paraformer-Large (FunASR)', 'paraformer_large'),
    # 兼容早期产物（FunASR 版 SenseVoice）
    ('模型/语音/SenseVoiceSmall', 'SenseVoice-Small', 'sensevoice'),
)

# ONNX 模型的权重文件名（任一存在即算齐全）
ONNX_WEIGHT_FILES = ('model.int8.onnx', 'model.onnx', 'model.fp16.onnx')


def is_onnx_kind(kind: str) -> bool:
    return str(kind).endswith('_onnx')


VOICE_MODELS_ABSENT_REASON = (
    '外部语音模型未随包提供（默认构建不拷权重），本项检查未执行'
)


def mark_skipped(report, names, reason):
    """把因缺外部模型而未执行的检查记进 deferred_checks（值 False）并写明原因。

    - 只在 `name not in report['checks']` 时写入，不覆盖已经跑出的结果；
    - `deferred_checks.setdefault(name, False)`，不把已有的失败结果降级成跳过；
    - `skip_reasons[name] = reason`，保持 JSON 可序列化；
    - 重复调用幂等。
    """
    checks = report.setdefault('checks', {})
    deferred = report.setdefault('deferred_checks', {})
    reasons = report.setdefault('skip_reasons', {})
    for name in names:
        if name in checks:
            continue
        deferred.setdefault(name, False)
        reasons[name] = reason


def main():
    # `--expect-models`：打包时明确同步了权重（build_web.py --sync-models）
    # 才要求外置模型齐全。**默认不要求**——权重外置是设计约定，
    # 「缺模型不是打包错误」（见 build_web.py 文件头）。少了这个开关，
    # 「纯出程序」的产物会被判失败，永远拿不到 WEB_BUILD_OK。
    argv = list(sys.argv[1:])
    expect_models = '--expect-models' in argv
    argv = [item for item in argv if item != '--expect-models']
    if not argv:
        raise SystemExit('用法: verify_web_release.py <产物目录> [--expect-models]')
    out = Path(argv[0]).resolve()
    root = Path(__file__).resolve().parents[1]
    report = {'release': str(out), 'checks': {}}
    # 构建模式：CPU 精简版没有 CUDA 运行库，相关检查要反向断言
    # （产物里**不应该**有 CUDA 构件），而不是直接判失败。
    cpu_only = bool(list(out.rglob('gpu-runtime-manifest.json'))) is False and \
        not bool(list((out / '_internal').rglob('onnxruntime_providers_cuda.dll')))
    report['cpu_only'] = cpu_only
    checks = report['checks']
    voice_models = [
        (relative, name, kind)
        for relative, name, kind in VOICE_CANDIDATES
        if (out / relative).is_dir()
    ]

    # 权重一律外置：**程序本体**里不许出现 .onnx / .pt / .gguf 等；
    # 模型只放在 EXE 同级的 模型/ 与 models/ 下（相对 sys.executable 解析），
    # 所以这两个目录要排除在「本体」之外。
    forbidden = {'.gguf', '.safetensors', '.ckpt', '.onnx', '.pt', '.pth', '.bin'}
    external_prefixes = ('模型', 'models')
    # Chromium V8 快照与 chardet 的编码模型也是 .bin，但它们是运行库不是权重。
    non_model = (('_internal', 'PySide6'), ('_internal', 'chardet'))

    def in_external(relative):
        parts = relative.parts
        if parts[:1] in [(p,) for p in external_prefixes]:
            return True
        return any(parts[:len(prefix)] == prefix for prefix in non_model)

    weights = [
        p.relative_to(out).as_posix()
        for p in out.rglob('*')
        if p.is_file()
        and p.suffix.lower() in forbidden
        and not in_external(p.relative_to(out))
    ]
    checks['translation_weights_external'] = not weights
    report['stray_weights'] = weights[:20]
    checks['translation_folder_external'] = (out / '模型/翻译').is_dir()

    # 外置模型相关的检查只在「本次打包确实带了权重」时才算硬性门槛。
    # 不带权重（默认/纯出程序）时记进 deferred_checks：仍然写进报告供人查，
    # 但不判失败——否则 build_web.py 说的「缺模型不是打包错误」就自相矛盾。
    report['deferred_checks'] = {}

    def model_check(name, value):
        if expect_models:
            checks[name] = value
        else:
            report['deferred_checks'][name] = value

    model_check('ocr_runtime_assets', OCR_FILES <= {
        p.name for p in (out / 'models/ocr').glob('*.onnx')
    })
    # 识别模型文件校验**按家族区分**（KB-PERF-043）：
    #   - ONNX（sherpa-onnx）：目录里至少有 model.int8.onnx / model.onnx 之一；
    #   - FunASR：目录里有 config.yaml + model.pt。
    # 原来一律要求 config.yaml/model.pt，导致 ONNX 模型目录被判「缺文件」。
    def voice_model_complete(relative, kind):
        d = out / relative
        if not d.is_dir():
            return False
        if is_onnx_kind(kind):
            return any((d / n).is_file() for n in ONNX_WEIGHT_FILES)
        return all((d / n).is_file() for n in MODEL_FILES)

    model_check('voice_models_external', bool(voice_models) and all(
        voice_model_complete(relative, kind)
        for relative, _, kind in voice_models
    ) and all(
        (out / relative / name).is_file()
        for relative in RUNTIME_VOICE
        for name in MODEL_FILES
    ))
    report['voice_recognition_models'] = [item[0] for item in voice_models]
    registry_file = out / 'models/asr/registry.json'
    try:
        registry = json.loads(registry_file.read_text(encoding='utf-8'))
        model_check('voice_registry', (
            isinstance(registry, list)
            and len(registry) >= 1
            and all((out / item['path']).is_dir() for item in registry)
        ))
    except (OSError, ValueError, KeyError, TypeError):
        model_check('voice_registry', False)

    # CUDA 运行库按清单随包发布，保证 OCR 可以真正走 GPU。
    # CPU 精简版则**相反**：这些构件必须不存在（否则说明打包逻辑没生效）。
    gpu_manifest = out / 'gpu-runtime-manifest.json'
    runtime = out / '_internal/gpu_runtime'
    if cpu_only:
        checks['gpu_runtime_assets'] = not gpu_manifest.exists() and not runtime.exists()
        checks['cuda_provider'] = not bool(
            list((out / '_internal').rglob('onnxruntime_providers_cuda.dll'))
        )
    else:
        try:
            entries = json.loads(gpu_manifest.read_text(encoding='utf-8'))
            checks['gpu_runtime_assets'] = bool(entries) and all(
                (runtime / item['name']).is_file()
                and (runtime / item['name']).stat().st_size == item['size']
                for item in entries
            )
        except (OSError, ValueError, KeyError, TypeError):
            checks['gpu_runtime_assets'] = False
        checks['cuda_provider'] = bool(
            list((out / '_internal').rglob('onnxruntime_providers_cuda.dll'))
        ) and not bool(
            list((out / '_internal').rglob('onnxruntime_providers_tensorrt.dll'))
        )

    checks['project_icon'] = hashlib.sha256(
        (root / 'Logo.ico').read_bytes()
    ).hexdigest() == hashlib.sha256((out / '_internal/Logo.ico').read_bytes()).hexdigest()
    checks['ui_assets'] = all(
        (out / '_internal' / p.relative_to(root)).is_file()
        and (out / '_internal' / p.relative_to(root)).read_bytes() == p.read_bytes()
        for p in (root / 'qt_web/web').rglob('*')
        if p.is_file()
    )
    checks['webengine_process'] = bool(list((out / '_internal').rglob('QtWebEngineProcess.exe')))
    checks['https_certificate'] = (out / '_internal/certifi/cacert.pem').is_file()
    checks['mp3_encoder'] = bool(list((out / '_internal').rglob('lameenc*.pyd')))
    checks['debug_resources_removed'] = not bool(
        list((out / '_internal').rglob('*.debug.pak'))
    )
    checks['legacy_main_excluded'] = (
        not (out / 'OCR_Reader_Qt.exe').exists()
        and not (out / 'OCR_Reader.exe').exists()
    )

    from PyInstaller.archive.readers import CArchiveReader

    archives = {}
    for executable in ('OCR_Reader_Web.exe', 'OCR_VoiceWorker.exe'):
        archive = CArchiveReader(str(out / executable))
        pyz_name = next(name for name, entry in archive.toc.items() if name.endswith('.pyz'))
        archives[executable] = set(archive.open_embedded_archive(pyz_name).toc)
    gui_modules = archives['OCR_Reader_Web.exe']
    worker_modules = archives['OCR_VoiceWorker.exe']
    checks['gui_no_asr_framework'] = not any(
        n == 'torch' or n.startswith(('torch.', 'funasr.')) for n in gui_modules
    )
    checks['worker_no_gui_framework'] = not any(
        n == 'PySide6' or n.startswith('PySide6.') for n in worker_modules
    )
    checks['no_legacy_main_modules'] = not any(
        n in gui_modules | worker_modules for n in ['qt_main', 'main_modular_win11']
    )

    # 语音模型/OCR/VAD/标点全部从 EXE 同级的外置目录读取；只有翻译 GGUF 来自源码树。
    #
    # ⚠ `voice` 只放 **FunASR 家族** 的模型：worker 自检用的是 FunASR `AutoModel`，
    # 把 ONNX 目录（`*_onnx`）交给它会报 "model ... is not registered"。
    # ONNX 模型由语音管线的 sherpa-onnx 路径加载，不在这一步验证（KB-PERF-043）。
    external = {
        'voice': [
            {'id': 'test_' + kind, 'name': name, 'kind': kind,
             'path': str(out / relative)}
            for relative, name, kind in voice_models
            if not is_onnx_kind(kind)
        ],
        'vad': str(out / 'models/asr/fsmn-vad'),
        'punc': str(out / 'models/asr/ct-punc'),
        'ocr': str(out / 'models/ocr'),
        'gguf': str(root / '模型/翻译/HY-MT1.5-1.8B-Q6_K.gguf'),
        'expect_gpu': not cpu_only,     # CPU 精简版不期待 CUDAExecutionProvider
    }
    test_spec = out.parent / 'external-model-test.json'
    test_spec.write_text(json.dumps(external, ensure_ascii=False), encoding='utf-8')
    for exe, name, timeout in [
        ('OCR_Reader_Web.exe', 'gui', 240),
        ('OCR_VoiceWorker.exe', 'worker', 360),
    ]:
        target = out / (name + '-self-test.json')
        target.unlink(missing_ok=True)
        env = dict(os.environ, QT_QPA_PLATFORM='windows', PYTHONIOENCODING='utf-8')
        env.pop('PYTHONPATH', None)
        env.pop('PYTHONHOME', None)
        runtime_path = out / '_internal/gpu_runtime'
        if runtime_path.is_dir():      # CPU 精简版没有该目录，不能强行加进 PATH
            env['PATH'] = str(runtime_path) + os.pathsep + env.get('PATH', '')
        try:
            with (out / (name + '-self-test.log')).open('wb') as log:
                p = subprocess.run(
                    [str(out / exe), '--self-test', str(target)],
                    cwd=tempfile.gettempdir(),
                    env=env,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    timeout=timeout,
                )
            data = json.loads(target.read_text(encoding='utf-8')) if target.exists() else {'error': 'no report'}
            report[name] = data
            checks[name] = p.returncode == 0 and data.get('ok') is True
        except Exception as exc:
            checks[name] = False
            report[name] = {'error': str(exc)}
        if name == 'worker' and checks.get('worker'):
            # worker 走真实启动路径，顺带确认麦克风能被枚举到：
            # GUI 进程不加载 sounddevice，真正打开设备的永远是语音子进程。
            devices = (report.get('worker') or {}).get('input_devices')
            checks['microphone_listing'] = isinstance(devices, list) and len(devices) > 0
            report['input_devices'] = devices
        if checks.get(name) and external['voice'] and all(Path(m['path']).is_dir() for m in external['voice']):
            target = out / (name + '-inference-test.json')
            with (out / (name + '-inference-test.log')).open('wb') as log:
                try:
                    run = subprocess.run(
                        [str(out / exe), '--self-test', str(target),
                         '--test-models', str(test_spec)],
                        cwd=tempfile.gettempdir(),
                        env=env,
                        stdout=log,
                        stderr=subprocess.STDOUT,
                        timeout=timeout,
                    )
                    data = json.loads(target.read_text(encoding='utf-8')) if target.exists() else {}
                    required = {'ocr', 'gguf'} if name == 'gui' else (
                        {item['kind'] for item in external['voice']} | {'vad'}
                    )
                    checks[name + '_inference'] = (
                        run.returncode == 0
                        and data.get('ok') is True
                        and required <= set(data.get('external_model_tests', {}))
                    )
                    report[name + '_inference'] = data
                    if name == 'gui':
                        if cpu_only:
                            # CPU 精简版：不期待 CUDA，但必须证明 OCR 真的加载并推理成功。
                            # 证据在 external_model_tests['ocr']，不是顶层 'ocr'
                            # （顶层根本没有该键，写成 data.get('ocr') 会恒为 False）。
                            emt = data.get('external_model_tests') or {}
                            checks['gpu_inference'] = (
                                emt.get('ocr') == 'loaded_and_inferred'
                                and bool(data.get('cpu_inference', True))
                            )
                        else:
                            checks['gpu_inference'] = data.get('gpu_inference') == 'CUDAExecutionProvider passed'
                except Exception as exc:
                    checks[name + '_inference'] = False
                    report[name + '_inference'] = {'error': str(exc)}
        else:
            # 基础检查通过、只是缺外部语音模型（默认构建不拷权重）：
            # 记进 deferred_checks + skip_reasons，而不是静默消失。
            if checks.get(name):
                mark_skipped(
                    report,
                    [name + '_inference']
                    + (['gpu_inference'] if name == 'gui' else []),
                    VOICE_MODELS_ABSENT_REASON,
                )
    if checks.get('worker') and external['voice'] and Path(external['voice'][0]['path']).is_dir():
        import yaml

        config_file = out / 'config.yaml'
        config_original = config_file.read_bytes()
        config = yaml.safe_load(config_original)
        config.setdefault('asr', {}).update(
            vad_path=external['vad'], punc_path=external['punc']
        )
        config_file.write_text(yaml.safe_dump(config, allow_unicode=True), encoding='utf-8')
        messages = queue.Queue()
        with (out / 'worker-ipc-test.log').open('wb') as log:
            proc = subprocess.Popen(
                [str(out / 'OCR_VoiceWorker.exe')],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=log,
                cwd=out,
                env=env,
            )

            def reader():
                for line in proc.stdout:
                    try:
                        messages.put(json.loads(line.decode('utf-8')))
                    except (UnicodeError, ValueError):
                        pass

            threading.Thread(target=reader, daemon=True).start()
            try:
                command = {'command': 'load', 'session': 812, 'model': external['voice'][0]}
                proc.stdin.write((json.dumps(command) + chr(10)).encode('utf-8'))
                proc.stdin.flush()
                deadline = time.monotonic() + 150
                observed = []
                while time.monotonic() < deadline:
                    item = messages.get(timeout=max(.1, deadline - time.monotonic()))
                    observed.append(item)
                    if item.get('type') in ('idle', 'error'):
                        break
                checks['worker_ipc'] = (
                    any(m.get('type') == 'model' for m in observed)
                    and observed[-1].get('type') == 'idle'
                )
                report['worker_ipc'] = observed
                if checks['worker_ipc']:
                    command = {
                        'command': 'start',
                        'session': 813,
                        'model': external['voice'][0],
                        'options': {
                            'mode': 'manual',
                            'segment_silence_ms': 800,
                            'turn_silence_ms': 3000,
                            'initial_silence_ms': 15000,
                        },
                    }
                    proc.stdin.write((json.dumps(command) + chr(10)).encode('utf-8'))
                    proc.stdin.flush()
                    recording = False
                    stopped = False
                    levels = 0
                    recorded_at = None
                    deadline = time.monotonic() + 120
                    while time.monotonic() < deadline:
                        item = messages.get(timeout=max(.1, deadline - time.monotonic()))
                        if item.get('session') != 813:
                            continue
                        kind = item.get('type')
                        if kind == 'error':
                            raise RuntimeError(item.get('text'))
                        if kind == 'recording':
                            recording = True
                            recorded_at = time.monotonic()
                        if kind == 'level':
                            levels += 1
                        if recording and not stopped and time.monotonic() - recorded_at >= .5:
                            proc.stdin.write(
                                (json.dumps({'command': 'stop', 'session': 813}) + chr(10)).encode('utf-8')
                            )
                            proc.stdin.flush()
                            stopped = True
                        if kind == 'idle':
                            break
                    checks['worker_record_stop'] = recording and stopped and levels > 0 and kind == 'idle'
                    report['worker_record_stop'] = {
                        'recording': recording,
                        'stopped': stopped,
                        'level_updates': levels,
                        'last_event': kind,
                    }
            except Exception as exc:
                checks['worker_ipc'] = False
                report['worker_ipc'] = {'error': repr(exc), 'messages': observed}
            finally:
                proc.kill()
                proc.wait(timeout=10)
                config_file.write_bytes(config_original)
    else:
        # 基础检查通过、只是缺外部语音模型（默认构建不拷权重）：
        # worker_ipc / worker_record_stop 记进 deferred_checks + skip_reasons。
        if checks.get('worker'):
            mark_skipped(
                report,
                ['worker_ipc', 'worker_record_stop'],
                VOICE_MODELS_ABSENT_REASON,
            )

    all_files = [f for f in out.rglob('*') if f.is_file()]
    total = sum(f.stat().st_size for f in all_files)
    report['size_bytes'] = {
        'total': total,
        'gui_exe': (out / 'OCR_Reader_Web.exe').stat().st_size,
        'worker_exe': (out / 'OCR_VoiceWorker.exe').stat().st_size,
    }
    report['ok'] = all(checks.values())
    (out / 'release-test.json').write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8'
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report['ok'] else 1


if __name__ == '__main__':
    sys.exit(main())
