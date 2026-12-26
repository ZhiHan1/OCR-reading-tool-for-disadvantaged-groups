"""Web 语音工作进程：命令读取独立于录音/VAD/ASR，停止无需等识别完成。"""
import json
import os
import sys
import threading
import time
from collections import deque

# 开发态用 `-m qt_web.voice_worker` 启动，不经过 voice_worker_entry；
# 这里补一次必须早于 numpy/funasr 的运行时限制。
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from utils.env_limits import apply_runtime_limits
apply_runtime_limits()


class Commands:
    """只读已到达的管道字节，避免后台阻塞读与本机 SciPy DLL 加载互锁。"""
    def __init__(self):
        self.fd = sys.stdin.fileno()
        self.buffer = b''
        self.messages = deque()
        self.closed = False
        if os.name == 'nt':
            import ctypes
            import msvcrt
            from ctypes import wintypes
            msvcrt.setmode(self.fd, os.O_BINARY)
            self.handle = wintypes.HANDLE(msvcrt.get_osfhandle(self.fd))
            self.peek = ctypes.WinDLL('kernel32', use_last_error=True).PeekNamedPipe
            self.peek.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD,
                                  ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
            self.peek.restype = wintypes.BOOL

    def get(self):
        if self.messages:
            return self.messages.popleft()
        if self.closed:
            return None
        if os.name == 'nt':
            import ctypes
            from ctypes import wintypes
            available = wintypes.DWORD()
            if not self.peek(self.handle, None, 0, None, ctypes.byref(available), None):
                error = ctypes.get_last_error()
                if error not in (109, 232):
                    raise OSError(error, '读取语音命令管道失败')
                self.closed = True
                return None
            size = min(available.value, 65536)
        else:
            import select
            size = 65536 if select.select([self.fd], [], [], 0)[0] else 0
        if size:
            data = os.read(self.fd, size)
            if not data:
                self.closed = True
                return None
            self.buffer += data
            while b'\n' in self.buffer:
                line, self.buffer = self.buffer.split(b'\n', 1)
                try:
                    self.messages.append(json.loads(line.decode('utf-8')))
                except ValueError:
                    continue
        return self.messages.popleft() if self.messages else {}


def _idle_exit_seconds(reload=False, fallback=300):
    """闲置多少秒后退出进程（0 = 常驻）。

    reload=True 时重新读盘，供主进程改完设置后热生效；读失败则保留旧值。
    """
    try:
        from core.config_manager import get_config, reload_config

        cfg = reload_config() if reload else get_config()
        return max(0, int(cfg.get("asr", "idle_exit_seconds", default=300)))
    except Exception:
        return fallback


def _idle_release_seconds(reload=False, fallback=0):
    """闲置多少秒后**卸载模型但保留进程**（KB-PERF-017），0 = 不卸载。

    这是介于「常驻」与「退出进程」之间的档位（命名避开 translation
    段已有的 `idle_unload_seconds`，避免同名混淆）：
    - 常驻：338 MB，恢复 0.02 s
    - 暖进程（本设置）：60 MB，恢复 1.27 s
    - 退出进程：0 MB，恢复 2.00 s
    """
    try:
        from core.config_manager import get_config, reload_config

        cfg = reload_config() if reload else get_config()
        return max(0, int(cfg.get("asr", "idle_release_seconds", default=0)))
    except Exception:
        return fallback


IDLE_REFRESH_SECONDS = 5.0

# 主循环 tick 间隔（KB-PERF-035）
ACTIVE_TICK_SECONDS = 0.01   # 录音中：100 Hz，与历史行为完全一致
IDLE_TICK_SECONDS = 0.05     # 空闲：20 Hz，唤醒次数降到 1/5

# config.yaml 的 mtime 缓存：文件没变就不重复解析（KB-PERF-032）。
# 原来每 5 秒调**两次** reload_config()，各自把整份 YAML 读盘 + 解析一遍，
# 而两次只是为了取 asr.idle_exit_seconds 与 asr.idle_release_seconds 两个值。
_IDLE_MTIME = None


def _config_mtime():
    """当前 config.yaml 的 mtime（拿不到时返回 None）。"""
    try:
        from core.config_manager import get_config

        path = getattr(get_config(), 'config_path', None)
        if path is None:
            return None
        return path.stat().st_mtime_ns
    except Exception:
        return None


def _reload_idle_settings(fallback_exit=300, fallback_release=0):
    """**一次**读取配置，返回 (idle_exit, idle_release)，文件未变时直接返回缓存值。

    KB-PERF-032：
    1. 合并读取——原来 `_idle_exit_seconds(reload=True)` 与
       `_idle_release_seconds(reload=True)` 各 reload 一遍，等于每 5 秒
       解析两遍同一份 YAML；
    2. mtime 短路——`config.yaml` 没被改写（mtime 相同）就不重新解析，
       只有用户在设置页真的改了配置才读盘。

    读盘失败时返回 fallback（保持旧行为：失败不清零、不影响计时）。
    """
    global _IDLE_MTIME
    try:
        from core.config_manager import get_config, reload_config

        mtime = _config_mtime()
        if mtime is not None and _IDLE_MTIME == mtime:
            cfg = get_config()          # 内存里的已是最新，无需读盘
        else:
            cfg = reload_config()
            _IDLE_MTIME = mtime
        exit_s = max(0, int(cfg.get("asr", "idle_exit_seconds",
                                    default=fallback_exit)))
        release_s = max(0, int(cfg.get("asr", "idle_release_seconds",
                                       default=fallback_release)))
        return exit_s, release_s
    except Exception:
        return fallback_exit, fallback_release


def main():
    wire = sys.stdout
    sys.stdout = sys.stderr
    from qt_web.voice_pipeline import VoicePipeline
    commands = Commands()
    lock = threading.Lock()

    def send(kind, **data):
        with lock:
            wire.write(json.dumps(dict(type=kind, **data), ensure_ascii=False) + '\n')
            wire.flush()

    pipeline = VoicePipeline(send)
    idle_exit = _idle_exit_seconds()
    idle_release = _idle_release_seconds()
    idle_since = time.monotonic()
    model_released = False
    next_idle_refresh = time.monotonic() + IDLE_REFRESH_SECONDS
    try:
        while True:
            msg = commands.get()
            if msg is None:
                break
            try:
                # 设置页可随时改闲置退出时间：每 5 秒读一次盘，
                # 改完无需重启语音进程也能生效。
                now = time.monotonic()
                if now >= next_idle_refresh:
                    next_idle_refresh = now + IDLE_REFRESH_SECONDS
                    # 一次读取拿两个值，且 config.yaml 没变就不读盘（KB-PERF-032）
                    updated, unload_updated = _reload_idle_settings(
                        fallback_exit=idle_exit, fallback_release=idle_release)
                    if updated != idle_exit:
                        idle_exit = updated
                        print(
                            f'[语音进程] 闲置退出时间已更新为 '
                            f'{"常驻" if idle_exit == 0 else str(idle_exit) + " 秒"}',
                            flush=True,
                        )
                    if unload_updated != idle_release:
                        idle_release = unload_updated
                        print(
                            f'[语音进程] 闲置卸载模型时间已更新为 '
                            f'{"关闭" if idle_release == 0 else str(idle_release) + " 秒"}',
                            flush=True,
                        )
                if msg:
                    idle_since = time.monotonic()
                    model_released = False
                    if msg.get('command') == 'start':
                        pipeline.start(msg)
                    elif msg.get('command') == 'load':
                        pipeline.prepare(msg)
                        pipeline.emit('idle', text='模型已加载')
                    elif msg.get('command') == 'release':
                        # 切换引擎/模型时用：卸载模型但保留进程，
                        # 比杀进程快约 0.7 s，也不会留下 "进程消失了" 的副作用。
                        pipeline.release_model()
                        model_released = True
                        send('released', session=pipeline.session)
                    elif msg.get('command') == 'stop' and msg['session'] == pipeline.session:
                        pipeline.stop()
                else:
                    idle_for = time.monotonic() - idle_since
                    # ① 先尝试「卸载模型、保留进程」（比退进程快 0.73 s）
                    if (idle_release and not model_released and pipeline.is_idle()
                            and idle_for >= idle_release):
                        pipeline.release_model()
                        model_released = True
                    # ② 再退进程（内存完全归零）
                    elif idle_exit and pipeline.is_idle() and idle_for >= idle_exit:
                        print(f'[语音进程] 闲置 {idle_exit} 秒，退出以释放内存', flush=True)
                        break
                pipeline.tick()
                # 空闲降频（KB-PERF-035）：录音中保持 100 Hz 不动（时序完全不变），
                # 空闲时降到 20 Hz，把常驻唤醒次数降到 1/5。
                #
                # **为什么录音时必须保持 100 Hz**：本项目两次因 VAD 时序改动丢字。
                # 实测（tools/bench_worker_tickrate.py，真实音频按真实节奏喂帧）：
                #   100 Hz 与 20 Hz 切出的语音段边界**逐毫秒相同**（[(0, 49280)]），
                #   首段提交延迟差 -10~44 ms（不到一个音频块 64 ms），
                #   也无队列积压。所以理论上可以全时段降频，
                #   但"活跃路径一点不动"是更稳妥的选择，收益也已经拿到。
                time.sleep(IDLE_TICK_SECONDS if not pipeline.active
                           else ACTIVE_TICK_SECONDS)
            except Exception as exc:
                pipeline.close()
                send('error', session=msg.get('session', pipeline.session), text=str(exc))
                break
    finally:
        pipeline.close()


if __name__ == '__main__':
    main()
