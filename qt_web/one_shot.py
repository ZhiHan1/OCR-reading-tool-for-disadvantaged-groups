"""一次性识别的「进行中」守卫（G，KB-PERF-044）。

功能1 / 功能2 是「点一下跑一帧 OCR」的手动触发。历史上互斥标志
（``is_busy`` / ``is_reading``）的判断与置位都在**子线程**里：

    if self.is_reading:      # ← 子线程
        return
    self.is_reading = True   # ← 也在这里

快速点两次会各起一个线程，两个线程都可能读到 ``False`` → 两帧 OCR 并发
跑同一区域（浪费，且可能重复朗读/翻译，KB-PERF-025）。修法是把占位提到
主线程（Qt 主线程单线程，竞态窗口自然关闭）。

本模块把那段逻辑收成一个可注入的小对象，好处是**不依赖 Qt 就能测**：
``spawn`` 可注入（测试里改成同步执行），``claim`` / ``release`` 也可
单独调用。``qt_web/api.py`` 只保留同名薄壳，历史调用方（与 AST 守门）
不受影响。

注意：``claim`` 在主线程，``release`` 在识别线程，两个线程真的会同时碰
``_busy``，所以加锁不是仪式感——旧实现没有锁。
"""
import threading


def _daemon_thread(fn, name):
    """默认执行器：起一个守护线程。"""
    threading.Thread(target=fn, daemon=True, name=name).start()


class OneShotGuard:
    """按模式占位的「进行中」守卫。

    Args:
        modes: 参与占位的模式名（``ONE_SHOT_MODES``）。
        spawn: 执行器，签名 ``(fn, thread_name) -> None``；测试可注入同步版本。
    """

    def __init__(self, modes, spawn=None):
        self._busy = {mode: False for mode in modes}
        self._spawn = spawn or _daemon_thread
        self._lock = threading.Lock()

    def claim(self, mode: str) -> bool:
        """占位；已被占用返回 False（调用方据此返回 busy）。

        未登记的模式一律拒绝：模式名拼错时不能让守卫静默放行。
        """
        with self._lock:
            if mode not in self._busy or self._busy[mode]:
                return False
            self._busy[mode] = True
            return True

    def release(self, mode: str):
        """释放占位。必须在识别线程的 ``finally`` 里调用，异常也要释放。"""
        with self._lock:
            if mode in self._busy:
                self._busy[mode] = False

    def is_busy(self, mode: str) -> bool:
        with self._lock:
            return bool(self._busy.get(mode))

    def spawn(self, fn, thread_name: str):
        """交给执行器（默认守护线程）。"""
        self._spawn(fn, thread_name)
