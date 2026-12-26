"""工作进程内的连续采集/VAD/串行 ASR。界面层适配，不修改 core 服务。"""
from collections import deque
import logging
import queue
import threading
import time
from pathlib import Path

import numpy as np

from core.audio_capture import AudioCapture
from core.asr_service import ASRService, SUPPORT_MODEL_DIRS
from core.config_manager import reload_config
from qt_web.asr_models import configure_service
from qt_web.voice_modes import TurnDetector
from utils.paths import resolve_path

logger = logging.getLogger(__name__)


class LiveCapture(AudioCapture):
    def __init__(self, frames, notify_level, device_name=''):
        super().__init__(device_name=device_name)
        self.frames = frames
        self.notify_level = notify_level
        self.overflow = False
        self.last_level = 0.0
        # 静音自检用：记录本次录音中出现过的最大 RMS 与已采集采样数。
        # 光看某一帧为 0 没有意义（人说话之间本来就有停顿），必须看
        # 「一整段时间内有没有出现过任何声音」。
        self.peak_rms = 0.0
        self.samples = 0

    def _callback(self, indata, frames, time_info, status):
        if status.input_overflow:
            self.overflow = True
        try:
            self.frames.put_nowait(indata[:, 0].copy())
        except queue.Full:
            self.overflow = True
        rms = float(np.sqrt(np.mean(np.square(indata))))
        self.peak_rms = max(self.peak_rms, rms)
        self.samples += len(indata)
        now = time.monotonic()
        if now - self.last_level >= 0.033:
            self.last_level = now
            self.notify_level(min(1.0, rms * 12.0))

    def silent_for(self, seconds):
        """已采集满指定秒数，且整段时间的电平始终低于「绝对静音」阈值。

        阈值取得很低（-60 dBFS 量级），只用来抓「设备根本没在出声音」
        （休眠唤醒后端点失效、麦克风被物理静音、驱动重置），
        不会把「用户只是还没开口」误判成故障。
        """
        if self.samples < self.sample_rate * seconds:
            return False
        return self.peak_rms < 0.001


class AudioWindow:
    """绝对采样坐标缓存，只保留尚未送去识别的语音与少量前滚。"""
    def __init__(self):
        self.chunks = deque()
        self.end = 0

    def append(self, audio):
        self.chunks.append((self.end, audio))
        self.end += len(audio)

    def slice(self, start, end):
        parts = [a[max(0, start-pos):min(len(a), end-pos)]
                 for pos, a in self.chunks if pos < end and pos+len(a) > start]
        return np.concatenate(parts) if parts else np.empty(0, dtype=np.float32)

    def trim(self, before):
        while self.chunks and self.chunks[0][0] + len(self.chunks[0][1]) <= before:
            self.chunks.popleft()


class VoicePipeline:
    # FSMN-VAD 的起点通常比真实发声晚 100~300ms，直接按 VAD 起点切片会吞掉
    # 第一个字（例如「你好」的「你」）。这里统一向前多留 300ms 作为前滚。
    #
    # 旁证（KB-ASR-015）：DSH 语音输入用 Silero VAD，独立地收敛到同一个
    # 300ms（`vadOnsetPaddingSeconds: 0.3`）。两个不同 VAD、两套代码都得
    # 出同一数字，说明这不是调参巧合，而是这类 VAD 起点判定的固有延迟。
    PREROLL_MS = 300

    # 静音自检窗口：连续这么多秒采集到的电平都低于「绝对静音」阈值，
    # 判定为设备没在出声音（而不是用户没开口）。取 5 秒是因为人正常呼吸/
    # 环境底噪都会产生 > -60 dBFS 的电平；真静音只可能是设备侧问题。
    SILENCE_CHECK_SECONDS = 5.0

    # 碎片段下限：真正有声时长低于这个值的段不送识别（KB-ASR-015）。
    # 参考 DSH 的 `minSpeechSeconds: 0.25`。键盘声、碰麦、呼吸这类瞬态噪声
    # 常被 VAD 切成几百毫秒的碎片，送进模型只会产出幻觉。
    # 注意：这不等于「最短语音 0.25 秒」——单字应答（「好」「嗯」）在
    # `active_ms` 里通常也有 300ms 以上有声，不会被误杀（已用守门测试覆盖）。
    MIN_SPEECH_MS = 250

    # 单段音频上限（约 2 分钟 @16k/16bit）。正常分句远小于它，
    # 触发说明 VAD 长时间没给边界，属于异常输入，拒绝比硬算更安全。
    MAX_SEGMENT_SAMPLES = 16000 * 120

    def __init__(self, send):
        self.send = send
        self.asr = ASRService()
        self.vad = None
        self.capture = None
        self.active = False
        self.ending = False
        self.session = 0
        self.jobs = queue.Queue(maxsize=32)
        self.completed = queue.Queue()
        self.pending = 0
        self.output = []
        self.last_heartbeat = 0.0
        self.frames = queue.Queue(maxsize=500)
        # SenseVoice 后端（None 表示当前用 FunASR/Paraformer）
        self.sv = None
        # Paraformer ONNX 后端（KB-PERF-015）
        self.pf = None
        self._pf_key = None
        # SenseVoice 加载参数指纹：与 self.sv 配对使用（KB-ASR-017）。
        # 每次 prepare 都新建识别器会让「已加载就复用」永远失效，
        # 表现为「每点一次麦克风就重新加载一次模型」。
        self._sv_key = None
        self.backend = 'funasr'
        self.thread = threading.Thread(target=self._recognize, daemon=True, name='ASRSegments')
        self.thread.start()

    def emit(self, kind, **data):
        self.send(kind, session=self.session, **data)

    def is_idle(self):
        """没有录音、没有待识别任务、也没有等待收尾。"""
        return not self.active and not self.pending and not getattr(self, 'ending', False)

    # 支持的识别引擎。三档差别只在「模型 + 运行时」，后处理完全共用。
    ENGINES = ('funasr', 'sensevoice', 'paraformer_onnx')

    def prepare(self, msg):
        self.session = msg['session']
        self.asr.config = reload_config()
        configure_service(self.asr, msg['model'])
        backend = str(self.asr.config.get('asr', 'backend_engine', default='funasr') or 'funasr')
        self.backend = backend if backend in self.ENGINES else 'funasr'
        if self.backend == 'sensevoice':
            self._prepare_sensevoice()
            return
        if self.backend == 'paraformer_onnx':
            self._prepare_paraformer_onnx()
            return
        self.sv = None
        self.pf = None
        self.emit('preparing', text='正在准备本地识别模型…')
        if self.asr._load_local_model() is None:
            raise RuntimeError(self.asr.load_error() or '模型加载失败')
        self.emit('model', text='已加载：' + self.asr.model_label())

    def _prepare_paraformer_onnx(self):
        """准备 Paraformer 的 ONNX 后端（KB-PERF-015）。

        与 funasr 档的区别：**不碰 torch**，内存从 1426 MB 降到 322 MB。

        **已知代价：丢标点**（原链路外挂 ct-punc，依赖 torch）。
        实测补标点要另加 294 MB 模型、常驻涨到 626 MB，
        不如直接用 SenseVoice（335 MB 自带标点），所以这里不内置标点。
        缺模型时回退 funasr 并明确告知——不能静默降级。
        """
        from core import asr_paraformer_onnx
        from utils.paths import app_root

        self.emit('preparing', text='正在准备 Paraformer ONNX 模型…')
        configured = str(self.asr.config.get('asr', 'paraformer_onnx_path', default='') or '')
        directory = configured or str(app_root() / '模型' / '语音' / 'paraformer-onnx')
        info = asr_paraformer_onnx.probe(directory)

        if not info.get('ok') or not asr_paraformer_onnx.is_available():
            reason = info.get('reason') if not info.get('ok') else '未安装 sherpa-onnx'
            if self._fallback_to_funasr(reason):
                self.backend = 'funasr'
                return
            raise RuntimeError(f'{reason}，且 Paraformer(FunASR) 也不可用')

        threads = int(self.asr.config.get('asr', 'sensevoice_threads', default=2) or 2)
        key = (info['model'], info['tokens'], threads)
        if getattr(self, 'pf', None) is not None and self._pf_key == key and self.pf.is_loaded():
            self.emit('model', text=f'已加载：Paraformer ONNX（{info["precision"]}，'
                                   f'{info["bytes"] / 1048576:.0f} MB，已复用）')
            return

        self.pf = asr_paraformer_onnx.ParaformerOnnxRecognizer(info, threads=threads)
        if self.pf.load() is None:
            err = self.pf.load_error() or '加载失败'
            self.pf = None
            self._pf_key = None
            raise RuntimeError(err)
        self._pf_key = key
        self.sv = None
        self.emit('model', text=f'已加载：Paraformer ONNX（{info["precision"]}，'
                               f'{info["bytes"] / 1048576:.0f} MB，无标点）')

    def _prepare_sensevoice(self):
        """准备 SenseVoice ONNX 后端（KB-ASR-015/016/017）。

        与 FunASR 路径的区别：
        - 不碰 `ASRService`（不走 torch / funasr）；
        - 缺 sherpa-onnx 或模型文件时给出**可操作**的提示，而不是静默降级，
          否则用户会以为选了 SenseVoice 实际还在用 Paraformer。

        **模型常驻复用（KB-ASR-017）**：
        每次用户点麦克风都会走到这里。绝不能每次都新建识别器，
        否则 `SenseVoiceRecognizer.load()` 的复用判断永远命中不了，
        表现为「每点一次麦克风就重新加载一次模型」。

        缓存键包含全部影响推理的参数（路径 + 语言 + ITN + 线程），
        参数没变就复用，变了才重建——改了 `sensevoice_language`
        却仍按旧语言识别同样是 bug。
        """
        from core import asr_sensevoice
        from utils.paths import app_root

        self.emit('preparing', text='正在准备 SenseVoice 模型…')
        sources = asr_sensevoice.resolve_sources(
            str(app_root()),
            str(self.asr.config.get('asr', 'sensevoice_path', default='') or '') or None)

        # ---- 回退保护（KB-ASR-018）----
        # 默认档已经是 SenseVoice，所以「模型缺失」不再是可选功能失效，
        # 而是**整个语音输入不可用**。换机器、清缓存、挪目录都会触发。
        # 这里自动退回 Paraformer 并明确告知，而不是让用户面对一句报错。
        if not sources.get('ok') or not asr_sensevoice.is_available():
            reason = sources.get('reason') if not sources.get('ok') else '未安装 sherpa-onnx'
            if self._fallback_to_funasr(reason):
                return
            raise RuntimeError(
                f'{reason}。且 Paraformer 也不可用，语音输入无法启动。'
                '可运行 py -3.14 tools\\download_sensevoice.py 获取模型')

        language = str(self.asr.config.get('asr', 'sensevoice_language', default='auto') or 'auto')
        use_itn = bool(self.asr.config.get('asr', 'sensevoice_itn', default=True))
        threads = int(self.asr.config.get('asr', 'sensevoice_threads', default=2) or 2)

        # 指纹覆盖「换模型 / 换语言 / 改 ITN / 改线程」四类变化
        key = (sources['model'], sources['tokens'], language, use_itn, threads)

        if self.sv is not None and self._sv_key == key and self.sv.is_loaded():
            # 已加载且参数一致：直接复用，不再构造 native 识别器。
            self.emit('model', text=self._describe_sv(sources, cached=True))
            return

        self.sv = asr_sensevoice.SenseVoiceRecognizer(
            sources, language=language, use_itn=use_itn, threads=threads)
        if self.sv.load() is None:
            self.sv = None
            self._sv_key = None
            raise RuntimeError(asr_sensevoice.SenseVoiceRecognizer(sources, language=language).load_error()
                               or 'SenseVoice 模型加载失败')
        self._sv_key = key
        self.emit('model', text=self._describe_sv(sources, cached=False))

    @staticmethod
    def _describe_sv(sources, cached):
        origin = {'dsh': '本机 DSH 已下载',
                  'local': '本项目目录',
                  'config': '配置指定'}.get(sources.get('source', ''), '')
        suffix = '，已复用' if cached else ''
        return (f'已加载：SenseVoice（{sources.get("precision", "")}，'
                f'{sources.get("bytes", 0) / 1048576:.0f} MB，{origin}{suffix}）')

    def _fallback_to_funasr(self, reason):
        """SenseVoice 不可用时退回 Paraformer（KB-ASR-018）。

        **为什么不静默降级**：用户选了 SenseVoice 却跑起 Paraformer，
        如果一声不吭，用户会以为「SenseVoice 也就这样」，或者根本不知道
        自己用的不是选的引擎。所以这里必须 `emit` 一条明确提示，
        且把原因带上（缺哪个文件、缺哪个包）。

        **为什么仍要降级**：默认档已是 SenseVoice，语音输入是核心功能，
        宁可让用户先用上（Paraformer 那套原本就存在、模型也在本地），
        也不要因为一个可修复的缺文件而整块功能不可用。

        Returns: True 表示已成功回退，调用方应直接返回。
        """
        try:
            self.emit('preparing', text=f'SenseVoice 不可用（{reason}），正在改用 Paraformer…')
            if self.asr._load_local_model() is None:
                return False
            self.backend = 'funasr'
            self.sv = None
            self._sv_key = None
            self.emit('model', text=f'已回退：Paraformer（SenseVoice 不可用：{reason}）')
            print(f'[语音] SenseVoice 不可用（{reason}），已自动回退到 Paraformer', flush=True)
            return True
        except Exception as exc:  # noqa: BLE001
            logger.warning('回退 Paraformer 失败: %s', exc)
            return False

    def _build_vad(self):
        """按后端选择 VAD 实现（KB-PERF-016）。

        **为什么这一步是性能关键**：原来无论选什么引擎都用
        `from funasr import AutoModel` 加载 FSMN-VAD，
        而 `import funasr` 实测 **10.5 秒**（含 torch）。
        于是「SenseVoice 1.4 秒就绪」被完全抵消——真实录音要 11.7 秒。

        SenseVoice / Paraformer-ONNX 档改用 sherpa-onnx 的 Silero VAD，
        **不再 import funasr、也不再 import torch**：
        实测开麦时间从 11.75 s 降到约 2.6 s。

        funasr 档仍用 FSMN-VAD（那条链路本来就要 torch，换不换都一样慢）。
        """
        from utils.paths import app_root

        if self.backend in ('sensevoice', 'paraformer_onnx'):
            model = self._silero_vad_path()
            if model:
                from core import asr_vad
                if asr_vad.is_available():
                    adapter = asr_vad.SileroVadAdapter(
                        model,
                        threshold=float(self.asr.config.get('asr', 'vad_threshold', default=0.5) or 0.5),
                        min_silence=max(0.2, self.silence_ms / 1000.0),
                        min_speech=float(self.asr.config.get('asr', 'min_speech_seconds', default=0.25) or 0.25),
                        max_speech=30.0,
                        threads=int(self.asr.config.get('asr', 'sensevoice_threads', default=2) or 2),
                    )
                    if adapter.load() is not None:
                        print(f'[语音] VAD: Silero（sherpa-onnx），无需 torch', flush=True)
                        return adapter
                    print(f'[语音] Silero VAD 加载失败（{adapter.load_error()}），回退 FSMN-VAD',
                          flush=True)

        # 回退：原有的 FSMN-VAD（需要 funasr / torch）
        from funasr import AutoModel
        path = resolve_path(self.asr.config.get('asr', 'vad_path',
                                                default=SUPPORT_MODEL_DIRS['fsmn-vad']))
        if not (path / 'model.pt').is_file() or not (path / 'config.yaml').is_file():
            raise RuntimeError('缺少本地 FSMN-VAD，无法进行停顿分段')
        print('[语音] VAD: FSMN-VAD（funasr）', flush=True)
        return AutoModel(model=str(path), device='cpu', ncpu=2, disable_update=True,
                         trust_remote_code=False, disable_pbar=True, disable_log=True)

    def _silero_vad_path(self):
        """找 Silero VAD 模型文件（优先与当前引擎的模型同目录）。"""
        from utils.paths import app_root

        candidates = []
        configured = str(self.asr.config.get('asr', 'silero_vad_path', default='') or '')
        if configured:
            candidates.append(Path(configured))
        root = Path(str(app_root()))
        candidates += [
            root / '模型' / '语音' / 'sensevoice-onnx' / 'silero_vad.onnx',
            root / '模型' / '语音' / 'paraformer-onnx' / 'silero_vad.onnx',
        ]
        for path in candidates:
            try:
                if path.is_file():
                    return str(path)
            except OSError:
                continue
        return ''

    def release_model(self):
        """卸载模型但**保留进程**（KB-PERF-017「暖进程」档）。

        实测数据（本机 2026-11-17）：

        | 档位 | 闲置内存 | 恢复耗时 |
        | --- | --- | --- |
        | 常驻（模型在内存） | 338 MB | 0.02 s |
        | **暖进程（本方法）** | **60 MB** | **1.27 s** |
        | 退出进程 | 0 MB | 2.00 s |

        所以「暖进程」= 比常驻省 278 MB，只比常驻慢 1.25 s；
        比退进程快 0.73 s，只多占 60 MB。

        **用途**：
        1. 闲置超过 `asr.idle_unload_seconds` 时释放（省内存又不丢进程）；
        2. 切换引擎/模型时释放旧模型（不必杀进程，省 ~0.7 s）。
        """
        self.sv = None
        self._sv_key = None
        if getattr(self, 'pf', None) is not None:
            try:
                self.pf.unload()
            except Exception as exc:  # noqa: BLE001
                logger.warning('卸载 Paraformer ONNX 失败: %s', exc)
        self.pf = None
        self._pf_key = None
        # FunASR 那条链路：卸载依赖 torch 的分配器，回收有限（KB-PERF-004），
        # 这里只清引用，真正的内存要靠退进程。
        if self.asr is not None:
            try:
                self.asr.switch_model(self.asr._model_name or 'paraformer_large')
            except Exception:  # noqa: BLE001
                pass
        self.vad = None
        import gc

        gc.collect()
        print('[语音] 模型已卸载（进程保留，闲置约 60 MB）', flush=True)

    def start(self, msg):
        if self.active or self.pending:
            raise RuntimeError('上一语音任务尚未结束')
        self.prepare(msg)
        options = msg['options']
        self.mode = options['mode']
        self.silence_ms = options['segment_silence_ms']
        self.detector = TurnDetector(self.mode, options['turn_silence_ms'], options['initial_silence_ms'])
        if self.vad is None:
            self.vad = self._build_vad()
        else:
            # Silero VAD 是流式的，内部会累积已送音频与检测状态。
            # 新的一轮必须清零，否则上一轮的说话状态会串进来（丢字或重复）。
            reset = getattr(self.vad, 'reset', None)
            if callable(reset):
                reset()
        self.cache = {}
        self.window = AudioWindow()
        self.pending_start = None
        self.held = None
        self.processed_samples = 0
        self.frames = queue.Queue(maxsize=500)
        self.output = []
        self.pending = 0
        self.ending = False
        self.stop_reason = ''
        self._last_text = None
        # 麦克风来自配置；空字符串表示跟随系统默认输入设备。
        self.device_name = str(self.asr.config.get('asr', 'device_name', default='') or '')
        self.capture = LiveCapture(self.frames, lambda value: self.emit('level', value=value),
                                   device_name=self.device_name)
        if not self.capture.start():
            if self.device_name:
                raise RuntimeError(
                    f'麦克风启动失败：找不到或无法打开「{self.device_name}」，'
                    '请检查设备是否已连接，或换一个输入设备')
            raise RuntimeError('麦克风启动失败，请检查输入设备')
        self.active = True
        self.emit('recording')

    def _recognize(self):
        while True:
            sid, audio = self.jobs.get()
            try:
                text = self._transcribe(audio)
                self.completed.put((sid, text, None))
            except Exception as exc:
                self.completed.put((sid, '', str(exc)))
            finally:
                self.jobs.task_done()

    def _transcribe(self, audio):
        """识别一段音频并跑**完整后处理**，两条后端共用同一套收尾。

        后处理顺序（每一步的位置都是踩坑换来的，不要调整）：
            原始文字 → _clean_text → apply_hotwords → filter_hallucination
        - `_clean_text` 必须在前：模型输出是带空格的分字形式，
          拼音匹配器按连续串匹配，先纠错会全部漏掉（KB-ASR-010 坑 1）。
        - `filter_hallucination` 放最后：它要看到最终文本才能判复读/样板句。
        """
        from core.asr_service import (
            _clean_text, active_ms, filter_hallucination, local_generate_kwargs,
        )
        from core.hotwords import apply_hotwords

        if self.backend == 'sensevoice':
            raw = self.sv.transcribe(audio) if self.sv is not None else ''
        elif self.backend == 'paraformer_onnx':
            raw = self.pf.transcribe(audio) if getattr(self, 'pf', None) is not None else ''
        else:
            kind = self.asr._model_kind or self.asr._model_name or 'paraformer_large'
            kwargs = local_generate_kwargs(kind)
            result = self.asr._model.generate(
                input=audio, batch_size_s=60, disable_pbar=True, **kwargs)
            raw = result[0].get('text', '') if result else ''

        # ---- 三档共用同一套后处理（KB-ASR-015）----
        # 顺序不可换：先合并空格 → 再热词 → 最后幻觉过滤。
        text = _clean_text(raw)
        text = apply_hotwords(text)
        return filter_hallucination(text, len(audio) / 16, active_ms(audio))

    def _submit(self, start, end):
        audio = self.window.slice(max(0, start), min(end, self.window.end))
        if len(audio) < 3200:
            return
        try:
            self.jobs.put_nowait((self.session, audio))
        except queue.Full:
            raise RuntimeError('识别速度跟不上录音，已停止；请换用更快模型')
        self.pending += 1

    def feed(self, audio, final=False):
        self.window.append(audio)
        self.processed_samples += len(audio)
        results = self.vad.generate(input=audio, cache=self.cache, fs=16000, chunk_size=200,
                                    is_streaming_input=True, is_final=final, batch_size=1,
                                    dynamic_silence=False, max_end_silence_time=self.silence_ms,
                                    disable_pbar=True)
        for result in results:
            events = result.get('value', [])
            self.detector.events(events)
            for start_ms, end_ms in events:
                if start_ms >= 0:
                    if self.pending_start is not None:
                        raise RuntimeError('VAD 返回了重复的起点，请重新录音')
                    # 向前多留 PREROLL_MS，避免 FSMN-VAD 起点偏晚吞掉首字。
                    preroll = self.PREROLL_MS * 16
                    self.pending_start = max(0, int(start_ms * 16) - preroll)
                if end_ms >= 0 and self.pending_start is not None:
                    self._submit(self.pending_start, int(end_ms * 16))
                    self.pending_start = None
        # 很长且无停顿的语音分块识别，但绝不据此自动结束整轮发言。
        if self.pending_start is not None and self.processed_samples - self.pending_start >= 480000:
            self._submit(self.pending_start, self.processed_samples)
            self.pending_start = self.processed_samples

        # ---- 音频窗口裁剪（KB-PERF-016，必须区分 VAD 类型）----
        #
        # FSMN-VAD 是**流式增量**的：说话一开始就给出起点，
        # 于是 `pending_start` 会及时指向「还没识别的最早位置」，
        # 裁掉它之前的数据是安全的。
        #
        # **Silero VAD 是延迟输出的**：它要等到检测到足够静音（整段结束）
        # 才吐出完整段 [start, end]。在那之前 `pending_start` 一直是 None，
        # 若仍按「只留最后 2 秒」裁剪，等段落真的到来时，
        # 它的起点音频**已被裁掉** → 提交给识别的是残缺音频 → 丢字/空结果。
        #
        # 实测：不改这里时，所有测试音频都识别为空。
        # 所以 Silero 模式下保留整轮音频（几十秒 × 64 KB/s ≈ 数 MB，可接受）。
        if self._vad_is_delayed():
            retain = 0
        else:
            retain = (self.pending_start if self.pending_start is not None
                      else self.processed_samples - 32000)
        self.window.trim(max(0, retain))

    def _vad_is_delayed(self) -> bool:
        """当前 VAD 是否是「延迟输出完整段」型（Silero）。

        见 `feed()` 里裁剪逻辑的说明：这决定了能否提前丢掉旧音频。
        """
        return getattr(self.vad, 'DELAYED_OUTPUT', False) is True

    def tick(self):
        if self.active:
            if self.capture.overflow:
                raise RuntimeError('音频缓冲溢出，已停止以避免丢字；请减少系统负载')
            # 静音自检：录音流开了却一直没任何电平，说明设备在「假工作」。
            # 最常见原因是电脑休眠唤醒后 PortAudio 设备表过期——唤醒事件
            # 会重启工作进程，但若事件丢失仍需这里兜底，给出可操作的提示，
            # 而不是 15 秒后含糊地说「未检测到说话」。
            if self.capture.silent_for(self.SILENCE_CHECK_SECONDS):
                raise RuntimeError(
                    '麦克风没有声音：录音已打开但一直采集到静音。'
                    '常见原因是电脑休眠唤醒后音频设备失效，'
                    '请重新插拔麦克风，或在语音页点「刷新」后重新开始；'
                    '若仍无效请重启本软件')
            # 保留最后一个非空块，在 stop 时用 is_final=True 只提交一次。
            for _ in range(8):
                try:
                    audio = self.frames.get_nowait()
                except queue.Empty:
                    break
                if self.held is not None:
                    self.feed(self.held)
                self.held = audio
                if self.detector.should_stop(self.processed_samples / 16):
                    self.stop_reason = '发言结束，已暂停' if self.detector.heard_speech else '未检测到说话，已暂停'
                    self.stop()
                    break
            now = time.monotonic()
            if now - self.last_heartbeat > 1:
                self.last_heartbeat = now
                self.emit('heartbeat', pending=self.pending, speech=self.detector.in_speech)
        while True:
            try:
                sid, text, error = self.completed.get_nowait()
            except queue.Empty:
                break
            if sid != self.session:
                continue
            self.pending -= 1
            if error:
                raise RuntimeError('语音识别失败：' + error)
            if text:
                # 连续两段完全相同的长句，多半是模型在静音/噪声上重复「幻觉」；
                # 只对较长文本判重，避免把正常的口头重复（「谢谢」）当成幻觉丢掉。
                if len(text) >= 8 and text == getattr(self, '_last_text', None):
                    continue
                self._last_text = text
                if self.mode == 'realtime':
                    self.emit('result', text=text)
                else:
                    self.output.append(text)
        if self.ending and self.pending == 0:
            if self.mode != 'realtime' and self.output:
                self.emit('result', text='\n'.join(self.output))
            self.output = []
            self.ending = False
            self.emit('idle', text=self.stop_reason or '已停止 · 点击可再次开始')

    def stop(self):
        if not self.active:
            return
        self.active = False
        self.capture.stop()
        # 麦克风停止后冲刷队列；识别线程继续完成末尾任务，不再采集新语音。
        while True:
            try:
                audio = self.frames.get_nowait()
            except queue.Empty:
                break
            if self.held is not None:
                self.feed(self.held)
            self.held = audio
        if self.held is not None:
            self.feed(self.held, final=True)
            self.held = None
        if self.pending_start is not None:
            # 用户明确停止时提交当前未闭合语音；不是自动判断其语义已结束。
            self._submit(self.pending_start, self.processed_samples)
            self.pending_start = None
        self.ending = True
        self.emit('recognizing')

    def close(self):
        self.active = False
        if self.capture:
            self.capture.stop()
