"""GUI 层语音会话：按钮优先接管，可真正结束卡住的音频/识别进程。"""
import json
import os
import sys

from PySide6.QtCore import QObject, QProcess, QProcessEnvironment, QTimer, Signal
from core.config_manager import get_config
from qt_web.asr_models import ModelRegistry
from qt_web.voice_modes import settings
from utils.paths import app_root


class VoiceSession(QObject):
    changed = Signal(dict)
    level = Signal(float)
    result = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.phase = 'idle'
        self.owner = None
        self.session = 0
        self.process = None
        self.model_status = '模型尚未加载'
        self.config = get_config()
        self.registry = ModelRegistry()
        self.mode = 'manual'
        self.pending = 0
        self.text = '就绪 · 松开自动识别'
        # 唤醒时若正在说话，把重连推迟到本轮结束（见 handle_system_resume）。
        self._resume_pending = False
        # 唤醒后需要重建 PortAudio 设备表，但**不能立刻杀进程**：
        # 常驻（idle_exit_seconds=0）的语义是「用户没要求就别让模型退出」。
        # 这里只记一个标记，真正重建推迟到下一次开录音之前（见 start()）。
        self._needs_reconnect = False
        self._watchdog = QTimer(self)
        self._watchdog.setSingleShot(True)
        self._watchdog.timeout.connect(self._timeout)

    def snapshot(self):
        return dict(type='asr-state', phase=self.phase, source=self.owner, session=self.session,
                    recording=self.phase == 'recording', busy=self.phase != 'idle',
                    text=self.text, model_status=self.model_status, mode=self.mode, pending=self.pending)

    def _state(self, phase, text):
        self.phase, self.text = phase, text
        if phase == 'idle':
            self.owner = None
            self._watchdog.stop()
            self.level.emit(0.0)
        self.changed.emit(self.snapshot())
        # 唤醒时若正在说话，重连被推迟到这里补做。
        if phase == 'idle':
            self._reconnect_if_pending()

    def _spawn(self):
        p = QProcess(self)
        p.setWorkingDirectory(str(app_root()))
        env = QProcessEnvironment.systemEnvironment()
        env.insert('PYTHONIOENCODING', 'utf-8')
        if not getattr(sys, 'frozen', False):
            env.insert('PYTHONPATH', str(app_root()) + os.pathsep + env.value('PYTHONPATH'))
        p.setProcessEnvironment(env)
        self.process = p
        p._voice_buffer = b''
        p.readyReadStandardOutput.connect(lambda: self._read(p))
        p.readyReadStandardError.connect(lambda: self._logs(p))
        p.finished.connect(lambda *_: self._finished(p))
        p.errorOccurred.connect(lambda error: self._error(p, error))
        if getattr(sys, 'frozen', False):
            p.start(str(app_root() / 'OCR_VoiceWorker.exe'), [])
        else:
            p.start(sys.executable, ['-u', '-m', 'qt_web.voice_worker'])
        return p

    def _send(self, command, **extra):
        p = self.process or self._spawn()
        p.write((json.dumps(dict(command=command, session=self.session, **extra)) + '\n').encode('utf-8'))

    def _next_session(self):
        """自增会话号；防御历史遗留把 ``session`` 置成 ``None`` 的路径。"""
        try:
            current = int(self.session)
        except (TypeError, ValueError):
            current = 0
        self.session = current + 1
        return self.session

    def _discard(self):
        self._watchdog.stop()
        p = self.process
        self._next_session()
        if p is not None:
            # 不启动第二个采集进程，直到旧进程确认结束。
            self.process = None
            if p.state() != QProcess.NotRunning:
                p.kill()
                if not p.waitForFinished(1500) and p.state() != QProcess.NotRunning:
                    self.process = p
                    self._state('error', '旧录音未能结束，请再次按住说话重试')
                    return False
            p.deleteLater()
        self.model_status = '模型尚未加载（下次识别时加载）'
        self.level.emit(0.0)
        return True

    def handle_system_resume(self):
        """系统从休眠唤醒后重建音频设备表。

        PortAudio 只在导入时 `Pa_Initialize()` 一次，设备表从此固化。
        Windows 休眠会卸载/复位音频驱动，唤醒后端点重新枚举，而设备表
        不会自动刷新——表现为「录音流能打开，但采到纯静音」，
        界面上就是「未检测到说话」，重试无效，只有重启软件才好。

        语音工作进程是独立进程，杀掉它等于重新导入 sounddevice、
        重建 PortAudio 设备表。

        **但不能收到唤醒消息就杀进程**（KB-ASR-014，用户反馈「常驻还是被重启」）：
        唤醒消息不只来自真休眠——`PBT_APMRESUMECRITICAL`、部分驱动
        重载、乃至 RDP/电源计划事件都会发 `WM_POWERBROADCAST`。
        无条件 `_discard()` 会让空闲中的语音进程被杀，下次说话又要
        重新加载模型（11~14 秒），与「常驻」设置直接冲突。

        所以这里只**记标记**，真正重建推迟到下一次开录音之前（见 `start()`）：
        既不丢内存、也不丢用户正在说的话，还省掉一次无谓的模型加载。
        """
        self._needs_reconnect = True
        if self.phase != 'idle':
            # 正在录音/识别：不动它，等本轮结束后由 _reconnect_if_pending 补做。
            self._resume_pending = True
            self.text = '系统已唤醒，本次录音结束后将重连麦克风'
        else:
            self.text = '系统已唤醒，下次开始录音前会自动重连麦克风'
        self.changed.emit(self.snapshot())
        return True

    def _reconnect_if_pending(self):
        """录音结束后补做唤醒重连。

        唤醒时若正在说话，当时不能杀进程（会丢话）；等回到 idle 再补做。
        但补做**只标记、不杀进程**：下一次 `start()` 会先重建音频设备表，
        这样常驻模型不会因为一次唤醒就白白重新加载。

        注意不能走 `_state()`：那样会再次进入 idle 分支造成递归。
        这里直接改文案并发信号。
        """
        if not getattr(self, '_resume_pending', False) or self.phase != 'idle':
            return
        self._resume_pending = False
        self._needs_reconnect = True
        self.text = '系统已唤醒，下次开始录音前会自动重连麦克风'
        self.changed.emit(self.snapshot())

    def start(self, source):
        if source not in ('button', 'float'):
            return dict(ok=False, error='语音输入快捷键已移除')
        try:
            model = self.registry.get(self.config.get('asr', 'local_model', default='paraformer_large'))
        except (ValueError, OSError) as exc:
            return dict(ok=False, error=str(exc))
        if self.phase != 'idle':
            if source != 'button':
                return dict(ok=False, busy=True, **{'state': self.snapshot()})
            if not self._discard():
                return dict(ok=False, error=self.text)
        # 系统休眠唤醒过，且之后还没重开过录音：现在才真正重建音频设备表。
        # 延迟到此处的理由见 handle_system_resume（不让常驻模型白白重载）。
        if getattr(self, '_needs_reconnect', False):
            self._needs_reconnect = False
            if not self._discard():
                return dict(ok=False, error=self.text)
        self._next_session()
        self.owner = source
        options = settings(self.config)
        if source == 'button':
            options['mode'] = 'manual'
        self.mode = options['mode']
        self.pending = 0
        self._state('starting', '正在准备麦克风和模型…')
        self._watchdog.start(120000)
        self._send('start', model=model, options=options)
        return dict(ok=True, session=self.session)

    def stop(self, source, session=None):
        if (source != self.owner or self.phase not in ('starting', 'recording')
                or (session is not None and session != self.session)):
            return dict(ok=False, busy=self.phase != 'idle')
        self._state('stopping', '正在结束录音…')
        self.level.emit(0.0)
        self._watchdog.start(120000)
        self._send('stop')
        return dict(ok=True)

    def load_model(self):
        if self.phase != 'idle':
            return dict(ok=False, error='语音任务进行中，可按住说话接管')
        try:
            model = self.registry.get(self.config.get('asr', 'local_model', default='paraformer_large'))
        except (ValueError, OSError) as exc:
            return dict(ok=False, error=str(exc))
        self._next_session()
        self.model_status = '正在加载…'
        self._state('loading', '正在加载模型…')
        self._watchdog.start(120000)
        self._send('load', model=model)
        return dict(ok=True, status=self.model_status)

    def _read(self, p):
        raw = bytes(p.readAllStandardOutput())
        if p is not self.process:
            return
        p._voice_buffer += raw
        while b'\n' in p._voice_buffer:
            line, p._voice_buffer = p._voice_buffer.split(b'\n', 1)
            try:
                msg = json.loads(line.decode('utf-8'))
            except (ValueError, UnicodeError):
                continue
            self._receive_voice_event(msg)

    def _receive_voice_event(self, msg):
        """分发语音进程的一条事件。

        **会话号过滤只用于「同一进程内的串场保护」**（KB-ASR-014）。

        旧写法在解析后统一 `if msg.get('session') != self.session: continue`，
        于是切换模型时（`switch_model` → `session += 1`，并杀掉进程释放内存）
        旧进程退出前发出的 `error` 带着旧会话号，被**全部丢弃**：
        前端永远收不到失败通知，只能干等看门狗超时 —— 界面上就是「卡死」。

        `error` 是「这条链路已经不可用」的终态信号，必须无条件投递；
        其余事件仍按会话号过滤，避免上一轮的迟到结果串进新一轮。
        """
        kind = msg.get('type')
        stale = msg.get('session') != self.session
        if stale and kind != 'error':
            return
        if kind == 'level':
            if self.phase == 'recording' and not stale:
                self.level.emit(float(msg['value']))
        elif kind == 'preparing':
            if self.phase != 'stopping' and not stale:
                self.text = msg.get('text', '正在准备…')
                self.changed.emit(self.snapshot())
        elif kind == 'heartbeat':
            if self.phase == 'recording' and not stale:
                self.pending = int(msg.get('pending', 0))
                self._watchdog.start(15000)
                self.changed.emit(self.snapshot())
        elif kind == 'recording' and self.phase == 'starting' and not stale:
            text = '正在录音… 松开结束' if self.owner == 'button' else {
                'manual': '持续录音中 · 再点停止并输出文字',
                'realtime': '实时分段识别中 · 点击停止',
                'auto': '正在听您说话 · 长停顿后自动结束',
            }[self.mode]
            self._state('recording', text)
            self._watchdog.start(15000)
        elif kind == 'recognizing' and not stale:
            self._state('recognizing', '识别中…（按住说话可重新开始）')
            self._watchdog.start(120000)
        elif kind == 'result':
            if not stale:
                self.result.emit(msg['text'])
        elif kind == 'model':
            if not stale:
                self.model_status = msg['text']
                self.changed.emit(self.snapshot())
        elif kind == 'idle':
            if not stale:
                self._state('idle', msg.get('text', '就绪'))
        elif kind == 'error':
            # 无论会话号是否过期都要报出来，否则就是「卡死」而不是「报错」。
            text = msg.get('text', '语音任务失败')
            # 旧进程的错误不该顺手杀掉当前正在跑的新进程。
            if self._discard():
                self._state('idle', text)

    def _logs(self, p):
        text = bytes(p.readAllStandardError()).decode('utf-8', errors='replace')
        if text.strip():
            print(text.rstrip(), flush=True)

    def _finished(self, p):
        if p is self.process:
            self.process = None
            self.model_status = '模型尚未加载'
            # 闲置退出（asr.idle_exit_seconds）是正常行为：进程结束时已经在
            # idle 阶段就不该提示「异常」，否则用户隔一会儿回到界面会看到
            # 一句莫名其妙的「语音进程已结束」。
            busy = self.phase != 'idle'
            self._state('idle', '语音进程意外结束，按住说话可重试' if busy
                        else '就绪 · 松开自动识别')
            p.deleteLater()

    def _error(self, p, error):
        if p is self.process and error == QProcess.FailedToStart:
            self._finished(p)

    def _timeout(self):
        if self._discard():
            self._state('idle', '语音任务超时已清理，按住说话可重试')

    def unload(self):
        if self.phase != 'idle':
            return False
        if self._discard():
            self._state('idle', '模型已卸载，等待加载')
            return True
        return False

    def release_model(self):
        """卸载模型但**保留进程**（KB-PERF-017）。

        供「切换引擎 / 切换模型」使用：比 `unload()`（杀进程）快约 0.7 秒，
        而且不会让进程凭空消失（那个副作用需要重新 spawn + import）。
        闲置内存约 60 MB，下次加载约 1.27 秒。
        """
        if self.phase != 'idle':
            return False
        p = self.process
        if p is None or p.state() == QProcess.NotRunning:
            # 进程本来就不在，没有可释放的模型
            self.model_status = '模型尚未加载（下次识别时加载）'
            return True
        try:
            self._send('release')
        except Exception:
            return self.unload()
        self.model_status = '模型已释放（进程保留，闲置约 60 MB）'
        self.level.emit(0.0)
        self.changed.emit(self.snapshot())
        return True

    def close(self):
        self._discard()
