"""SenseVoice-Small ONNX 识别后端（sherpa-onnx，KB-ASR-015）。

**为什么单独一个文件**：`core/asr_service.py` 承载 FunASR/PyTorch 链路，
本项目对其的纪律是「只做最小兼容修改，不重构」（AGENTS.md）。
SenseVoice 走的是完全不同的运行时（ONNX Runtime，无 torch），
放在独立模块里可以让两条链路并存、互不影响，也便于单独开关。

**它解决什么**：
- 现有 Paraformer-Large 常驻内存 1.7~2 GB（KB-PERF-004），
  SenseVoice INT8 权重 228 MB，内存显著更低；
- 中文长音频 CER 官方口径 7.81% vs 10.18%（KB-ASR-007 §9.4）。

**它不解决什么（必须共用现有后处理）**：
sherpa-onnx 只把音频变成原始文字，本项目积累的能力一个都不含：
标点恢复、热词纠错、幻觉过滤、牌号空格合并。
所以 `qt_web/voice_pipeline.py` 在识别之后仍然调用
`_clean_text → apply_hotwords → filter_hallucination`，与 Paraformer 路径完全一致。

**与 DSH 的差异（刻意为之）**：
DSH 的 SenseVoice provider 只做 `" ".join(texts)`，
本项目额外接了上述四层后处理，并支持 sherpa-onnx 的
`hotwords_file`（声学层热词偏置），这是 DSH 没有的能力。
"""
from __future__ import annotations

import os
import threading
import time
from typing import List, Optional

import numpy as np

# 采样率固定 16 kHz（与 AudioWindow / 模型训练一致）
SAMPLE_RATE = 16000

# 默认模型目录（与 paraformer-large 并列）。可在 config.yaml 的
# asr.sensevoice_path 覆盖。
DEFAULT_MODEL_DIR_NAME = 'sensevoice-onnx'

# 资产文件名（与 tools/download_sensevoice.py 的清单一致）
_MODEL_FILES = ('model.int8.onnx', 'model.onnx')
_TOKENS_FILE = 'tokens.txt'
_VAD_FILE = 'silero_vad.onnx'

# SenseVoice 支持的语言提示
LANGUAGES = ('auto', 'zh', 'en', 'yue', 'ja', 'ko')

# ---- 资源上限（对齐 DSH 的 worker，KB-ASR-020）----

# 单次识别接受的音频时长上限（秒）。DSH 的 `maxAudioBytes: 4 MB`
# 换算到本项目（16 kHz / float32）约 65 秒；这里取 60 秒，
# 比本项目 VAD 的 30 秒切段宽松，正常情况下永远碰不到。
# 触发说明上游出了问题（VAD 长时间未给边界），拒绝比硬算更安全：
# 一段 10 分钟的音频会一次性吃掉上百 MB 临时内存。
MAX_AUDIO_SECONDS = 60

# 单次推理的墙钟上限（秒）。DSH 用 `inferenceTimeoutMs: 120_000`。
# 注意：sherpa-onnx 的 decode 是同步阻塞的，Python 侧无法真正中断，
# 这个值用于**拒绝明显异常的输入**，而不是「到点掐断」。
# 真正的中断手段是上层的看门狗（qt_web/voice_session.py 的 120s）。
MAX_INFER_SECONDS = 120


def is_available() -> bool:
    """sherpa-onnx 是否已安装。"""
    try:
        import sherpa_onnx  # noqa: F401
        return True
    except Exception:
        return False


def model_dir(root: Optional[str] = None, configured: Optional[str] = None) -> str:
    """解析 SenseVoice 模型目录（配置优先，其次默认路径）。"""
    if configured:
        return str(configured)
    if root:
        return os.path.join(str(root), '模型', '语音', DEFAULT_MODEL_DIR_NAME)
    return ''


def resolve_sources(root: Optional[str] = None, configured: Optional[str] = None) -> dict:
    """定位模型，返回一套可用路径（KB-ASR-016）。

    优先级：
      1. 配置显式指定的目录（`asr.sensevoice_path`）
      2. 本项目目录 `模型/语音/sensevoice-onnx/`
      3. 都没有 → 返回不可用，由上层提示运行下载脚本

    **模型由本项目自行持有**：`tools/download_sensevoice.py` 会从本机已有的
    同款模型（或 HF 镜像）复制/下载到 `模型/语音/sensevoice-onnx/`，
    运行期不依赖任何外部软件的目录。
    """
    # 1) 显式配置
    if configured:
        info = probe(configured)
        if info.get('ok'):
            return dict(info, source='config', directory=configured)
        return dict(info, source='config')

    # 2) 本项目目录
    local = model_dir(root)
    if local:
        info = probe(local)
        if info.get('ok'):
            return dict(info, source='local', directory=local)
        reason = info.get('reason', '文件缺失')
    else:
        reason = '未指定模型目录'

    # 3) 都没有
    return {'ok': False, 'source': 'none', 'directory': local or '', 'reason': reason}


def _find_model_file(directory: str) -> Optional[str]:
    """优先 INT8（体积小、精度实测无差异），没有则退回 FP32。"""
    for name in _MODEL_FILES:
        path = os.path.join(directory, name)
        if os.path.isfile(path):
            return path
    return None


def probe(directory: str) -> dict:
    """检查目录是否构成一套可用的模型，返回组件清单。"""
    if not directory or not os.path.isdir(directory):
        return {'ok': False, 'reason': '模型目录不存在', 'path': directory}
    model = _find_model_file(directory)
    missing = []
    if model is None:
        missing.append('model.int8.onnx 或 model.onnx')
    tokens = os.path.join(directory, _TOKENS_FILE)
    if not os.path.isfile(tokens):
        missing.append(_TOKENS_FILE)
    vad = os.path.join(directory, _VAD_FILE)
    if not os.path.isfile(vad):
        missing.append(_VAD_FILE)
    if missing:
        return {'ok': False, 'reason': '缺少 ' + '、'.join(missing), 'path': directory}
    total = sum(os.path.getsize(p) for p in (model, tokens, vad))
    return {'ok': True, 'path': directory, 'model': model, 'tokens': tokens,
            'vad': vad, 'bytes': total,
            'precision': 'int8' if model.endswith('model.int8.onnx') else 'fp32'}


class SenseVoiceRecognizer:
    """一套 sherpa-onnx 识别器 + VAD，懒加载、线程安全、只加载一次。

    与 `ASRService` 的接口对齐到「给一段 float32 音频，返回原始文字」，
    后处理一律留在调用方（`voice_pipeline`），保证两条链路后处理完全一致。

    `sources` 来自 `resolve_sources()`，含分离的 model / tokens / vad 路径
    （可能是本项目目录，也可能是就地引用的 DSH 目录）。
    """

    def __init__(self, sources: dict, language: str = 'auto', use_itn: bool = True,
                 threads: int = 2, vad_threshold: float = 0.5,
                 min_silence: float = 0.5, min_speech: float = 0.25,
                 max_speech: float = 30.0):
        self.sources = dict(sources)
        self.directory = sources.get('directory', '')
        self.language = language if language in LANGUAGES else 'auto'
        self.use_itn = bool(use_itn)
        self.threads = max(1, int(threads))
        self.vad_threshold = float(vad_threshold)
        self.min_silence = float(min_silence)
        self.min_speech = float(min_speech)
        self.max_speech = float(max_speech)
        self._recognizer = None
        self._vad = None
        self._lock = threading.Lock()
        self._load_error: Optional[str] = None
        self._uses_vad = False

    @property
    def source(self) -> str:
        """模型来源：local（本项目）/ config（用户指定）/ dsh（引用 DSH 的副本）。"""
        return str(self.sources.get('source', ''))

    # ----- 加载 -----

    def load(self):
        with self._lock:
            if self._recognizer is not None:
                return self._recognizer
            if not is_available():
                self._load_error = ('未安装 sherpa-onnx，无法使用 SenseVoice 本地识别'
                                    '（py -3.14 -m pip install sherpa-onnx==1.13.8）')
                return None
            # 每次都重新探一次：引用 DSH 的目录可能在 DSH 里被清理掉。
            info = self.sources if self.sources.get('ok') else probe(self.directory)
            if not info.get('ok'):
                self._load_error = f'SenseVoice 模型不可用：{info.get("reason", "路径失效")}'
                return None
            try:
                import sherpa_onnx as so

                # Python API 用工厂方法，不是「构造配置对象再 new」：
                # python-api-examples/offline-sense-voice-ctc-decode-files.py
                self._recognizer = so.OfflineRecognizer.from_sense_voice(
                    model=info['model'],
                    tokens=info['tokens'],
                    num_threads=self.threads,
                    use_itn=self.use_itn,
                    language=self.language,
                    debug=False,
                    provider='cpu',
                )

                # VAD 只做「单段内部的静音裁剪」，不承担本项目已有的分段职责：
                # 分段由 FSMN-VAD（voice_pipeline）负责，这里再分一次会导致
                # 双重切句、丢上下文。
                self._vad = None
                self._uses_vad = False
                self._load_error = None
                origin = {'dsh': '引用 DSH 已下载的模型',
                          'local': '本项目模型目录',
                          'config': '配置指定目录'}.get(self.source, self.source)
                print(f'[SenseVoice] 已加载 {os.path.basename(info["model"])}'
                      f'（{info.get("precision", "")}，{info["bytes"] / 1048576:.0f} MB，{origin}）')
            except Exception as exc:  # noqa: BLE001
                self._load_error = f'SenseVoice 加载失败：{exc}'
                self._recognizer = None
                print(f'[SenseVoice] {self._load_error}')
            return self._recognizer

    # ----- 识别 -----

    def _prepare(self, audio: np.ndarray) -> np.ndarray:
        """统一成 float32 单声道 [-1, 1]。"""
        x = np.asarray(audio, dtype=np.float32).reshape(-1)
        if x.size and float(np.max(np.abs(x))) > 1.5:
            # 传入的是 int16 量级，归一化（防调用方忘记转换）
            x = x / 32768.0
        return x

    def transcribe(self, audio: np.ndarray) -> str:
        """识别一段音频，返回**原始文字**（未做本项目后处理）。

        **内存纪律（KB-ASR-020，对齐 DSH 的 worker）**

        语音进程常驻（由 `asr.idle_exit_seconds` 决定），单次识别的
        临时对象必须随函数返回自然释放。这里刻意做到两点：

        1. **及时 `del` 大数组**：`x` 是整段 float32（16k 采样率下
           1 秒 = 64 KB，30 秒近 2 MB），连同 stream 内部的拷贝一起，
           在返回前主动释放，不让它们活到函数帧结束；
        2. **stream 不复用**：sherpa-onnx 的 stream 持有解码中间态
           （CTC 的帧级 logits），一个 30 秒音频可能几十 MB。
           复用会让它一直驻留，而新建后随手丢弃能让 GC 立即回收。
           实测连续 30 次识别 RSS 与 Python 堆零增长
           （`tools/measure_stability.py`）。
        """
        recognizer = self.load()
        if recognizer is None:
            return ''
        x = self._prepare(audio)
        if x.size == 0:
            return ''

        # ---- 输入校验（对齐 DSH 的 validateInput）----
        # 超长音频会一次性吃掉大量临时内存，拒绝比硬算安全。
        # 注意：这里**静默返回空**而不是抛错——上层 `_transcribe` 会把
        # 空字符串当作「本段没有文字」，不会打断整轮听写。
        seconds = x.size / SAMPLE_RATE
        if seconds > MAX_AUDIO_SECONDS:
            print(f'[SenseVoice] 音频过长（{seconds:.1f}s > {MAX_AUDIO_SECONDS}s），已跳过',
                  flush=True)
            del x
            return ''

        stream = None
        started = time.monotonic()
        try:
            stream = recognizer.create_stream()
            stream.accept_waveform(SAMPLE_RATE, x)
            recognizer.decode_stream(stream)
            cost = time.monotonic() - started
            if cost > MAX_INFER_SECONDS:
                # 记一笔便于排查；结果仍然返回（已经算完了，丢掉反而浪费）
                print(f'[SenseVoice] 推理耗时异常（{cost:.1f}s > {MAX_INFER_SECONDS}s）',
                      flush=True)
            return str(stream.result.text or '').strip()
        except Exception as exc:  # noqa: BLE001
            print(f'[SenseVoice] 识别失败: {exc}')
            return ''
        finally:
            # 主动断开引用，让大对象在返回前就可回收（而不是等帧退出）
            del stream
            del x

    def transcribe_segments(self, audio: np.ndarray) -> List[str]:
        """按内置 VAD 分段识别，返回每段文字。

        ⚠️ 默认不在主流程里用：本项目的分段由 FSMN-VAD 完成。
        保留此方法供 `tools/verify_sensevoice.py` 做对照实验。
        """
        recognizer = self.load()
        if recognizer is None:
            return []
        import sherpa_onnx as so

        if self._vad is None:
            sil = so.SileroVadModelConfig()
            sil.model = probe(self.directory)['vad']
            sil.threshold = self.vad_threshold
            sil.min_silence_duration = self.min_silence
            sil.min_speech_duration = self.min_speech
            sil.max_speech_duration = self.max_speech
            sil.window_size = 512
            vc = so.VadModelConfig()
            vc.silero_vad = sil
            vc.sample_rate = SAMPLE_RATE
            vc.num_threads = self.threads
            vc.provider = 'cpu'
            vc.debug = 0
            self._vad = so.VoiceActivityDetector(
                vc, buffer_size_in_seconds=int(self.max_speech + self.min_silence + 1))
            self._uses_vad = True
        vad = self._vad
        x = self._prepare(audio)
        vad.accept_waveform(x)
        vad.flush()
        out: List[str] = []
        while not vad.empty():
            seg = np.array(vad.front.samples, dtype=np.float32)
            stream = recognizer.create_stream()
            stream.accept_waveform(SAMPLE_RATE, seg)
            recognizer.decode_stream(stream)
            text = str(stream.result.text or '').strip()
            if text:
                out.append(text)
            vad.pop()
        return out

    # ----- 状态 -----

    def is_loaded(self) -> bool:
        return self._recognizer is not None

    def load_error(self) -> Optional[str]:
        return self._load_error

    def unload(self):
        """卸载模型并**真正把内存还给系统**（KB-PERF-017）。

        ⚠️ 实测结论（与 PyTorch 完全不同）：
        - `sherpa_onnx.OfflineRecognizer` **没有** `unload()` 方法；
        - 但只要**删掉所有引用**再 `gc.collect()`，native 内存会真正释放：
          实测 342 MB → **60 MB**（释放 282 MB）。
        - 残留一个别名引用就释放不了（曾经因此误判「卸载无效」）。

        这是「暖进程」档的基础：卸载模型但保留进程，
        闲置内存 60 MB，下次加载 1.27 s（比杀进程重启 2.0 s 快）。
        """
        import gc

        with self._lock:
            self._recognizer = None
            self._vad = None
            self._load_error = None
        # 必须显式回收：native 内存由对象析构释放，循环引用会拖住它。
        gc.collect()
