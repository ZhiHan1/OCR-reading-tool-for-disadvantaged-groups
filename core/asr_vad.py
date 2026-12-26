"""基于 sherpa-onnx 的 Silero VAD 适配（KB-PERF-016）。

**为什么需要它**：`VoicePipeline.start()` 原来无论选什么引擎，都用
`from funasr import AutoModel` 加载 FSMN-VAD 做分段。而

    `import funasr` 实测 10.5 秒（含 torch）

于是「SenseVoice 模型 1.4 秒就绪」的收益被 VAD 完全抵消——
实测真实录音 **11.75 秒**才开麦。

本适配器用 sherpa-onnx 的 Silero VAD（与 DSH 同款），
把这段彻底去掉：**不再 import funasr，也就不再 import torch**。

**接口对齐**：`generate()` 的签名与返回值要兼容
`qt_web/voice_pipeline.py::feed()` 对 FSMN-VAD 的调用：

    results = vad.generate(input=audio, cache=..., fs=16000, chunk_size=200,
                           is_streaming_input=True, is_final=final, ...)
    for result in results:
        for start_ms, end_ms in result.get('value', []): ...

FSMN-VAD 返回的是**成对事件**（先 `[start, -1]` 后 `[-1, end]`）；
Silero 直接给出完整段，所以这里返回 `[[start_ms, end_ms]]`
（两个值都 >= 0），正好同时满足调用方两处判断。

⚠️ 坐标语义：两者都相对「本次流开始」累积，单位毫秒，
与本项目 `AudioWindow` 的绝对采样坐标一致（`* 16` = 采样点）。
"""
from __future__ import annotations

import threading
from typing import List, Optional


def is_available() -> bool:
    try:
        import sherpa_onnx  # noqa: F401
        return True
    except Exception:
        return False


class SileroVadAdapter:
    """把 sherpa-onnx 的 VoiceActivityDetector 包装成 FSMN-VAD 的调用形态。

    只实现 `generate()`，因为 `feed()` 只用到这一个方法。
    """

    # 告诉调用方：本 VAD 是「延迟输出完整段」的（检测到静音才吐段）。
    # `qt_web/voice_pipeline.py::feed()` 据此决定**不能提前裁掉旧音频**，
    # 否则段落到来时起点已被丢弃 → 丢字。
    DELAYED_OUTPUT = True

    def __init__(self, model_path: str, threshold: float = 0.5,
                 min_silence: float = 0.8, min_speech: float = 0.25,
                 max_speech: float = 30.0, window_size: int = 512,
                 threads: int = 2, sample_rate: int = 16000):
        self.model_path = model_path
        self.threshold = float(threshold)
        self.min_silence = float(min_silence)
        self.min_speech = float(min_speech)
        self.max_speech = float(max_speech)
        self.window_size = int(window_size)
        self.threads = max(1, int(threads))
        self.sample_rate = int(sample_rate)
        self._vad = None
        self._lock = threading.Lock()
        self._load_error: Optional[str] = None
        # 已送入 VAD 的采样数：用于把 Silero 的「相对本段」索引
        # 换算成与 AudioWindow 一致的「相对整轮」索引。
        self._fed = 0

    def load(self):
        with self._lock:
            if self._vad is not None:
                return self._vad
            if not is_available():
                self._load_error = '未安装 sherpa-onnx'
                return None
            try:
                import sherpa_onnx as so

                sil = so.SileroVadModelConfig()
                sil.model = self.model_path
                sil.threshold = self.threshold
                sil.min_silence_duration = self.min_silence
                sil.min_speech_duration = self.min_speech
                sil.max_speech_duration = self.max_speech
                sil.window_size = self.window_size

                cfg = so.VadModelConfig()
                cfg.silero_vad = sil
                cfg.sample_rate = self.sample_rate
                cfg.num_threads = self.threads
                cfg.provider = 'cpu'
                cfg.debug = 0

                # 缓冲区要能装下最长一段 + 静音余量
                buffer_seconds = max(4, int(self.max_speech + self.min_silence + 2))
                self._vad = so.VoiceActivityDetector(cfg, buffer_seconds)
                self._load_error = None
            except Exception as exc:  # noqa: BLE001
                self._load_error = f'Silero VAD 加载失败：{exc}'
                self._vad = None
            return self._vad

    def reset(self):
        """新一轮录音开始时清空内部状态。"""
        with self._lock:
            if self._vad is not None:
                try:
                    self._vad.reset()
                except Exception:  # noqa: BLE001
                    pass
            self._fed = 0

    def generate(self, input, cache=None, fs: int = 16000, chunk_size: int = 200,
                 is_streaming_input: bool = True, is_final: bool = False,
                 batch_size: int = 1, dynamic_silence: bool = False,
                 max_end_silence_time: int = 800, disable_pbar: bool = True,
                 **kwargs) -> List[dict]:
        """接收一块音频，返回 `[{'value': [[start_ms, end_ms], ...]}]`。

        参数与 FSMN-VAD 的 `generate` 尽量同名，这样调用方不用改。
        `max_end_silence_time`（= `segment_silence_ms`）用于动态调整
        最小静音时长——用户配置越短，切段越灵敏。
        """
        import numpy as np

        vad = self.load()
        if vad is None:
            return [{'value': []}]

        x = np.asarray(input, dtype=np.float32).reshape(-1)
        if x.size == 0:
            return [{'value': []}]

        # 用户把「分段静音」调短时，让 Silero 也跟着更灵敏。
        # 只在明显偏离默认值时调整，避免每块都重建配置。
        try:
            desired = max(0.2, min(2.0, max_end_silence_time / 1000.0))
            if abs(desired - self.min_silence) > 0.15:
                self.min_silence = desired
                self._apply_silence(vad)
        except Exception:  # noqa: BLE001
            pass

        with self._lock:
            vad.accept_waveform(x)
            self._fed += x.size
            if is_final:
                vad.flush()

            events = []
            while not vad.empty():
                seg = vad.front
                # ⚠️ `seg.start` 是**相对整个流**的绝对采样索引
                # （实测：3.41 秒音频得到 start=2144、len=52128，
                # 2144+52128=54272 ≤ 总长 54560，不越界）。
                # 所以**不能**再加 self._fed——加了会导致区间整体偏移，
                # 提交给识别的是越界音频 → 被 `_submit` 的长度检查丢弃 → 丢字。
                start = int(seg.start)
                length = len(seg.samples)
                start_ms = int(start * 1000 / fs)
                end_ms = int((start + length) * 1000 / fs)
                if end_ms > start_ms:
                    events.append([start_ms, end_ms])
                vad.pop()
        return [{'value': events}]

    def _apply_silence(self, vad):
        """运行时调整最小静音时长（sherpa-onnx 支持改 config 后重建）。"""
        try:
            cfg = vad.config
            cfg.silero_vad.min_silence_duration = self.min_silence
            vad.config = cfg
        except Exception:  # noqa: BLE001
            pass

    def load_error(self) -> Optional[str]:
        return self._load_error

    def is_loaded(self) -> bool:
        return self._vad is not None
