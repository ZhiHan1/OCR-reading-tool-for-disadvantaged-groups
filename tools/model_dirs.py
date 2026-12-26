"""语音模型目录的共用定义。

`stage_voice_models.py`（早期打包路径）与 `sync_external_models.py`（现在的
外置同步路径）都需要同一套东西：识别模型目录表、运行时必需件、FunASR
`config.yaml` 的 `model` 字段到 kind 的映射，以及「读一个模型目录判断它是什么」。

这些曾各写一份，两边的 `detect_kind` 甚至异常捕获范围都不同（一个捕
`ValueError`、一个捕 `yaml.YAMLError`）。这里统一，避免表项增删时漏改一边。

只提供**纯数据与纯函数**，不做任何复制/写盘动作——两个用法差异太大，
留在各自的脚本里。
"""
from pathlib import Path

import yaml

# 语音识别模型：(源目录相对路径, 模型 id, 显示名)。目录不存在时视为可选。
#
# 目录命名有两代（KB-PERF-043）：
# - **ONNX 版**（sherpa-onnx，当前在用）：`sensevoice-onnx` / `paraformer-onnx`，
#   靠 `model.int8.onnx` / `model.onnx` 等文件识别，没有 config.yaml；
# - **FunASR 版**（torch）：`paraformer-large`，靠 `config.yaml` + `model.pt`。
#
# 历史上这里只写了 FunASR 名字（`SenseVoiceSmall`），而实际目录早已叫
# `sensevoice-onnx` → 打包时同步脚本「找不到即跳过」，产物里没有 SenseVoice，
# 运行期只能回退 Paraformer。**表要与真实目录保持一致。**
VOICE_MODELS = (
    ('模型/语音/sensevoice-onnx', 'sensevoice', 'SenseVoice-Small (ONNX)'),
    ('模型/语音/paraformer-onnx', 'paraformer_onnx', 'Paraformer (ONNX)'),
    ('模型/语音/paraformer-large', 'paraformer_large', 'Paraformer-Large (FunASR)'),
)

# 旧目录名（仅用于兼容早期产物；缺失不算错误）
VOICE_MODELS_LEGACY = (
    ('模型/语音/SenseVoiceSmall', 'sensevoice', 'SenseVoice-Small'),
)

# 运行时必需件：(源相对路径, 目标相对路径)。缺一不可。
RUNTIME_MODELS = (
    ('models/asr/fsmn-vad', 'models/asr/fsmn-vad'),
    ('models/asr/ct-punc', 'models/asr/ct-punc'),
)

# 一个模型目录要能用的最小文件集
MODEL_FILES = ('config.yaml', 'model.pt')

# ONNX（sherpa-onnx）模型的识别文件：任一存在即视为可用模型目录
ONNX_MARKERS = ('model.int8.onnx', 'model.onnx', 'model.fp16.onnx')

# FunASR config.yaml 里的 `model` 字段 → 统一 kind
KINDS = {
    'SenseVoiceSmall': 'sensevoice',
    'BiCifParaformer': 'paraformer_large',
    'Paraformer': 'paraformer_large',
}


def detect_kind(directory):
    """读 `<directory>/config.yaml` 判断**FunASR** 模型种类，无法判断时返回 None。

    ONNX 模型没有 config.yaml，请用 `is_onnx_model()` 先判断。

    Args:
        directory: 模型目录（含 config.yaml）

    Returns:
        str | None: `sensevoice` / `paraformer_large`，或 None
    """
    try:
        data = yaml.safe_load((Path(directory) / 'config.yaml').read_text(encoding='utf-8'))
    except (OSError, yaml.YAMLError):
        return None
    if not isinstance(data, dict):
        return None
    return KINDS.get(data.get('model'))


def is_onnx_model(directory) -> bool:
    """目录里是否存在 sherpa-onnx 的模型文件（KB-PERF-043）。

    用于区分「ONNX 模型目录」与「FunASR 模型目录」：
    前者没有 config.yaml/model.pt，只有 `*.onnx` + `tokens.txt`。
    """
    d = Path(directory)
    if not d.is_dir():
        return False
    return any((d / name).is_file() for name in ONNX_MARKERS)


def model_kind_any(directory):
    """综合判断模型种类：先看 ONNX 文件，再看 FunASR config.yaml。"""
    d = Path(directory)
    if is_onnx_model(d):
        name = d.name.lower()
        if 'sensevoice' in name:
            return 'sensevoice'
        if 'paraformer' in name:
            return 'paraformer_onnx'
        return 'onnx'
    return detect_kind(d)
