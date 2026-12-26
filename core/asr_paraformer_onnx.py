"""Paraformer 的 sherpa-onnx 后端（KB-PERF-015）。

**为什么做这个**：Paraformer-Large 原链路是 FunASR + PyTorch，
实测**加载 11.96 s、常驻 1426~2261 MB**（`tools/measure_memory.py`、
`tools/compare_paraformer_variants.py`）。用户要求「Paraformer 也要优化内存」。

**怎么做**：Paraformer 也能走 sherpa-onnx——它原生提供
`OfflineRecognizer.from_paraformer()`。这条路去掉 PyTorch，
并把 859 MB 的 `model.pt` 换成 **216.8 MB 的 INT8 ONNX**。

**实测收益（本机 2026-11-17）**：

| 指标 | FunASR + PyTorch | sherpa-onnx INT8 |
|---|---|---|
| 加载 | 11.96 s | **1.89 s** |
| 常驻 RSS | 1426 MB | **322 MB** |
| 单次推理 | 311 ms | **108 ms** |

**已知代价：丢标点。**
原链路外挂 `ct-punc`（FunASR 版，20 MB，依赖 torch）。
走 ONNX 后要补标点需另加 sherpa-onnx 标点模型（**294 MB**），
实测常驻内存从 322 MB 涨到 **626 MB**。

**所以本模块不内置标点**，把选择权交给上层：
- 不加标点 → 322 MB（**比原链路省 77%**），文字无标点；
- 需要标点 → 建议直接用 SenseVoice（335 MB，自带 ITN 标点，
  比 Paraformer+标点的 626 MB 更划算）。

⚠️ 与 KB-ASR-008 的关系：那条结论是「自己写 ONNX 推理太重」
（需 FBank+CIF+词表还原全套）。**sherpa-onnx 已封装这些**，
所以现在这条路才可行——结论变了，原因也写清楚了。
"""
from __future__ import annotations

import os
import threading
import time
from typing import Optional

import numpy as np

from core.asr_sensevoice import SAMPLE_RATE

# 单次识别音频上限（与 SenseVoice 一致）
MAX_AUDIO_SECONDS = 60


def is_available() -> bool:
    try:
        import sherpa_onnx  # noqa: F401
        return True
    except Exception:
        return False


def probe(directory: str) -> dict:
    """检查目录是否是一套可用的 Paraformer ONNX。"""
    if not directory or not os.path.isdir(directory):
        return {'ok': False, 'reason': '模型目录不存在', 'path': directory}

    model = None
    for name in ('model.int8.onnx', 'model.onnx'):
        path = os.path.join(directory, name)
        if os.path.isfile(path):
            model = path
            break
    tokens = os.path.join(directory, 'tokens.txt')

    missing = []
    if model is None:
        missing.append('model.int8.onnx 或 model.onnx')
    if not os.path.isfile(tokens):
        missing.append('tokens.txt')
    if missing:
        return {'ok': False, 'reason': '缺少 ' + '、'.join(missing), 'path': directory}

    total = sum(os.path.getsize(p) for p in (model, tokens))
    return {'ok': True, 'path': directory, 'model': model, 'tokens': tokens,
            'bytes': total,
            'precision': 'int8' if model.endswith('model.int8.onnx') else 'fp32'}


class ParaformerOnnxRecognizer:
    """Paraformer-Large 的 ONNX 运行时（无 PyTorch）。

    接口与 `SenseVoiceRecognizer` 对齐：`load()` / `transcribe()` / `unload()`，
    返回**原始文字**，后处理交给调用方。
    """

    def __init__(self, sources: dict, threads: int = 2):
        self.sources = dict(sources)
        self.directory = sources.get('directory', '')
        self.threads = max(1, int(threads))
        self._recognizer = None
        self._lock = threading.Lock()
        self._load_error: Optional[str] = None

    def load(self):
        with self._lock:
            if self._recognizer is not None:
                return self._recognizer
            if not is_available():
                self._load_error = ('未安装 sherpa-onnx，无法使用 Paraformer ONNX'
                                    '（py -3.14 -m pip install sherpa-onnx==1.13.8）')
                return None
            info = self.sources if self.sources.get('ok') else probe(self.directory)
            if not info.get('ok'):
                self._load_error = f'Paraformer ONNX 不可用：{info.get("reason", "路径失效")}'
                return None
            try:
                import sherpa_onnx as so

                self._recognizer = so.OfflineRecognizer.from_paraformer(
                    paraformer=info['model'],
                    tokens=info['tokens'],
                    num_threads=self.threads,
                    sample_rate=SAMPLE_RATE,
                    feature_dim=80,
                    decoding_method='greedy_search',
                    debug=False,
                    provider='cpu',
                )
                self._load_error = None
                print(f'[Paraformer-ONNX] 已加载 {os.path.basename(info["model"])}'
                      f'（{info.get("precision", "")}，'
                      f'{info["bytes"] / 1048576:.0f} MB）', flush=True)
            except Exception as exc:  # noqa: BLE001
                self._load_error = f'Paraformer ONNX 加载失败：{exc}'
                self._recognizer = None
                print(f'[Paraformer-ONNX] {self._load_error}', flush=True)
            return self._recognizer

    def transcribe(self, audio: np.ndarray) -> str:
        """识别一段音频，返回原始文字（未做本项目后处理）。"""
        recognizer = self.load()
        if recognizer is None:
            return ''
        x = np.asarray(audio, dtype=np.float32).reshape(-1)
        if x.size and float(np.max(np.abs(x))) > 1.5:
            x = x / 32768.0
        if x.size == 0:
            return ''

        seconds = x.size / SAMPLE_RATE
        if seconds > MAX_AUDIO_SECONDS:
            print(f'[Paraformer-ONNX] 音频过长（{seconds:.1f}s > '
                  f'{MAX_AUDIO_SECONDS}s），已跳过', flush=True)
            del x
            return ''

        stream = None
        try:
            stream = recognizer.create_stream()
            stream.accept_waveform(SAMPLE_RATE, x)
            recognizer.decode_stream(stream)
            return str(stream.result.text or '').strip()
        except Exception as exc:  # noqa: BLE001
            print(f'[Paraformer-ONNX] 识别失败: {exc}', flush=True)
            return ''
        finally:
            del stream
            del x

    def is_loaded(self) -> bool:
        return self._recognizer is not None

    def load_error(self) -> Optional[str]:
        return self._load_error

    def unload(self):
        """卸载模型并真正释放内存（KB-PERF-017）。

        与 SenseVoice 同理：sherpa-onnx 的对象在引用清零 + gc 后会释放
        native 内存，这是「暖进程」档的基础。
        """
        import gc

        with self._lock:
            self._recognizer = None
            self._load_error = None
        gc.collect()
