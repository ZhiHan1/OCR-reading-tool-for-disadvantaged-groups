"""发布版自检脚本的公共定义（Web / QML 两套产物共用）。

只依赖标准库，可在未安装 PyInstaller / PySide6 的环境里直接导入测试。
`tests/test_release_verify_skips.py` 与 `tests/test_qml_release_verify.py`
会按路径加载它，行为断言基于本模块。
"""
# 外置 OCR 模型文件名（与 core/ocr_engine.py 默认参数一致）
OCR_FILES = {
    'PP-OCRv6_det_small.onnx',
    'ch_ppocr_mobile_v2.0_cls_mobile.onnx',
    'PP-OCRv6_rec_small.onnx',
}
MODEL_FILES = ('config.yaml', 'model.pt')
RUNTIME_VOICE = ('models/asr/fsmn-vad', 'models/asr/ct-punc')
# 识别模型按发布目录里实际存在的算，不再硬性要求 SenseVoice。
# 目录名要与真实模型目录一致（KB-PERF-043）：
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

VOICE_MODELS_ABSENT_REASON = (
    '外部语音模型未随包提供（默认构建不拷权重），本项检查未执行'
)


def is_onnx_kind(kind):
    return str(kind).endswith('_onnx')


def discover_voice_models(out):
    """按产物目录里实际存在的模型目录，返回 [(相对路径, 显示名, kind)]。"""
    out = Path_like(out)
    return [
        (relative, name, kind)
        for relative, name, kind in VOICE_CANDIDATES
        if (out / relative).is_dir()
    ]


def Path_like(value):
    from pathlib import Path

    return value if isinstance(value, Path) else Path(value)


def voice_model_complete(out, relative, kind):
    """识别模型文件校验按家族区分（KB-PERF-043）。

    - ONNX（sherpa-onnx）：目录里至少有 model.int8.onnx / model.onnx 之一；
    - FunASR：目录里有 config.yaml + model.pt。
    """
    out = Path_like(out)
    directory = out / relative
    if not directory.is_dir():
        return False
    if is_onnx_kind(kind):
        return any((directory / name).is_file() for name in ONNX_WEIGHT_FILES)
    return all((directory / name).is_file() for name in MODEL_FILES)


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


def detect_cpu_only(out):
    """CPU 精简版没有 CUDA 运行库与 CUDA EP，自检据此反向断言。"""
    out = Path_like(out)
    return bool(list(out.rglob('gpu-runtime-manifest.json'))) is False and \
        not bool(list((out / '_internal').rglob('onnxruntime_providers_cuda.dll')))
