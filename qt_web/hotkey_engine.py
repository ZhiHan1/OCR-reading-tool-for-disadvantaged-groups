"""全局快捷键引擎：自带 WH_KEYBOARD_LL 钩子 + 存活探针 + 重装能力。

为什么不用 `keyboard` 库自带的钩子（KB-HK-001）
------------------------------------------------
1. 库把 `SetWindowsHookEx` 返回的句柄存在**局部变量**里，安装完就再也拿不到：
   既不能主动 `UnhookWindowsHookEx`，也无法在 Windows 静默摘钩后重装。
2. Windows 对 `WH_KEYBOARD_LL` 有超时保护：回调没在 `LowLevelHooksTimeout`
   （默认 5 秒）内返回，系统会**静默移除**钩子且不报错。长时间运行
   （GIL 被长任务占住）、休眠唤醒、前台切到更高权限窗口都会触发，
   用户看到的就是「快捷键突然全失效，重启软件才好」。
3. 库内部的 `_pressed_events` 只记录按下的物理键；休眠/钩子掉线期间丢掉的
   keyup 会留下「幽灵按键」，之后任何组合都匹配不上，同样表现为「热键不识别」。

本模块**保留 keyboard 库的键名解析能力**（`key_to_scan_codes`），只替换
事件采集与生命周期管理：

- 自建钩子句柄，可安全卸载/重装（重装前会真的 Unhook，不会留下死钩子
  让每次按键都等满 5 秒超时）；
- 每 2 秒发一次**注入式探针键**（VK_F24），钩子里直接吞掉、不进任何程序，
  用来确认钩子还活着；探针没回音就重装钩子；
- **空闲闸门**（KB-HK-002）：`SendInput` 注入的键在 Windows 眼里也是「一次输入」，
  会重置系统空闲计时器。用户离开后还一直探针，屏幕就永远不会到点关闭、
  机器也不会休眠。所以连续一段时间没有**真实**输入就停发探针，
  等真实输入回来再补一次探针确认钩子；
- 匹配放在独立线程里做，钩子回调只入队，避免拖住系统钩子触发超时；
- 唤醒/暂停恢复时清空按键状态，丢掉幽灵按键。

已知差异（有意为之，均不影响项目内的默认热键）：
- 只支持单步组合键（`ctrl+f1`）。UI 生成的配置全部是单步，多步组合
  （`ctrl+a, b`）只有手改 config.yaml 才可能出现，本引擎会明确报未注册。
- 探针键 VK_F24 被吞掉，因此不能把 F24 绑定成热键（极罕见）。
"""
import ctypes
import ctypes.wintypes as wintypes
import queue
import sys
import threading
import time
import traceback

from PySide6.QtCore import QObject, QTimer

# ---------------------------------------------------------------- Win32 声明

user32 = ctypes.WinDLL('user32', use_last_error=True)
kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)

WH_KEYBOARD_LL = 13
WM_KEYDOWN, WM_KEYUP = 0x0100, 0x0101
WM_SYSKEYDOWN, WM_SYSKEYUP = 0x0104, 0x0105
WM_QUIT = 0x0012

LLKHF_INJECTED = 0x10
PROBE_VK = 0x87            # VK_F24：几乎没人绑定，用来做存活探针
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_EXTENDEDKEY = 0x0001

ULONG_PTR = ctypes.c_size_t
LRESULT = ctypes.c_ssize_t


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ('vkCode', wintypes.DWORD),
        ('scanCode', wintypes.DWORD),
        ('flags', wintypes.DWORD),
        ('time', wintypes.DWORD),
        ('dwExtraInfo', ULONG_PTR),
    ]


class MSG(ctypes.Structure):
    _fields_ = [
        ('hwnd', wintypes.HWND),
        ('message', wintypes.UINT),
        ('wParam', wintypes.WPARAM),
        ('lParam', wintypes.LPARAM),
        ('time', wintypes.DWORD),
        ('pt_x', wintypes.LONG),
        ('pt_y', wintypes.LONG),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ('wVk', wintypes.WORD),
        ('wScan', wintypes.WORD),
        ('dwFlags', wintypes.DWORD),
        ('time', wintypes.DWORD),
        ('dwExtraInfo', ULONG_PTR),
    ]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ('dx', wintypes.LONG),
        ('dy', wintypes.LONG),
        ('mouseData', wintypes.DWORD),
        ('dwFlags', wintypes.DWORD),
        ('time', wintypes.DWORD),
        ('dwExtraInfo', ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ('uMsg', wintypes.DWORD),
        ('wParamL', wintypes.WORD),
        ('wParamH', wintypes.WORD),
    ]


class _INPUTunion(ctypes.Union):
    _fields_ = [('mi', MOUSEINPUT), ('ki', KEYBDINPUT), ('hi', HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [('type', wintypes.DWORD), ('union', _INPUTunion)]


class LASTINPUTINFO(ctypes.Structure):
    _fields_ = [('cbSize', wintypes.UINT), ('dwTime', wintypes.DWORD)]


HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)

user32.SetWindowsHookExW.restype = ctypes.c_void_p
user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, ctypes.c_void_p, wintypes.DWORD]
user32.UnhookWindowsHookEx.restype = wintypes.BOOL
user32.UnhookWindowsHookEx.argtypes = [ctypes.c_void_p]
user32.CallNextHookEx.restype = LRESULT
user32.CallNextHookEx.argtypes = [ctypes.c_void_p, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
user32.GetMessageW.restype = ctypes.c_int
user32.GetMessageW.argtypes = [ctypes.POINTER(MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
user32.TranslateMessage.argtypes = [ctypes.POINTER(MSG)]
user32.DispatchMessageW.argtypes = [ctypes.POINTER(MSG)]
user32.PostThreadMessageW.restype = wintypes.BOOL
user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.SendInput.restype = wintypes.UINT
user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
kernel32.GetModuleHandleW.restype = ctypes.c_void_p
kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
kernel32.GetCurrentThreadId.restype = wintypes.DWORD
user32.GetLastInputInfo.restype = wintypes.BOOL
user32.GetLastInputInfo.argtypes = [ctypes.POINTER(LASTINPUTINFO)]
kernel32.GetTickCount.restype = wintypes.DWORD
kernel32.GetTickCount.argtypes = []

# ------------------------------------------------------------- 按键名 -> 修饰键

_MODIFIER_VKS = {
    'ctrl': (0x11, 0xA2, 0xA3),
    'alt': (0x12, 0xA4, 0xA5),
    'shift': (0x10, 0xA0, 0xA1),
    'windows': (0x5B, 0x5C),
}
_VK_TO_MODIFIER = {vk: name for name, vks in _MODIFIER_VKS.items() for vk in vks}
MODIFIER_NAMES = tuple(_MODIFIER_VKS)


def scan_codes_for(name):
    """键名 -> 扫描码集合（复用 keyboard 库的解析表，保证与 UI 录制一致）。

    返回空集合表示库不认识这个键名（例如手改配置写错了）。
    """
    try:
        from keyboard import key_to_scan_codes

        return {int(code) for code in key_to_scan_codes(name, error_if_missing=False) if code > 0}
    except Exception:  # noqa: BLE001
        return set()


def is_probe_event(vk, injected):
    """判断是不是本引擎发出的存活探针（注入的 VK_F24）。"""
    return bool(injected) and int(vk) == PROBE_VK


def input_after(last_input, last_probe):
    """最后一次系统输入是否晚于最后一次探针。

    `GetLastInputInfo` / `GetTickCount` 都是 32 位毫秒计数（约 49.7 天回绕），
    差值必须按无符号取模再判断方向，否则长时间开机后会算错。
    `last_probe is None` 表示还没发过探针，此时一律视为「有输入」。
    """
    if last_probe is None:
        return True
    delta = (int(last_input) - int(last_probe)) & 0xFFFFFFFF
    return 0 < delta < 0x80000000


def last_input_tick():
    """系统最后一次输入（键鼠、含注入）的 GetTickCount 时刻。"""
    info = LASTINPUTINFO()
    info.cbSize = ctypes.sizeof(LASTINPUTINFO)
    if not user32.GetLastInputInfo(ctypes.byref(info)):
        return int(kernel32.GetTickCount())
    return int(info.dwTime)


class IdleGate:
    """空闲闸门：用户离开后停发探针（KB-HK-002）。

    为什么必须有它：探针靠 `SendInput` 注入，而 Windows 会把注入的键也算作
    「一次用户输入」，于是 `GetLastInputInfo` 的空闲时间每 2 秒被清零一次——
    屏幕到点不熄、机器也不休眠，用户侧表现为「设了熄屏时间却从来不熄」。
    这是本模块自愈机制带来的副作用，不是电源设置的问题。

    判定只看「自上次探针以来有没有真实输入」：
    - 连续 `QUIET_AFTER_TICKS` 个检测周期都没有 → 进入安静态，完全不再注入；
    - 安静态里一旦出现真实输入 → 立刻退出，调用方补一次探针确认钩子。
    """

    QUIET_AFTER_TICKS = 2

    def __init__(self, quiet_after_ticks=None):
        self.quiet_after_ticks = int(quiet_after_ticks or self.QUIET_AFTER_TICKS)
        self.quiet = False
        self.idle_ticks = 0

    def reset(self):
        self.quiet = False
        self.idle_ticks = 0

    def note_input(self):
        """本周期检测到真实输入。"""
        self.idle_ticks = 0

    def note_cycle(self):
        """记录一个「没有真实输入」的周期；返回是否应转入安静态。"""
        if self.quiet:
            return False
        self.idle_ticks += 1
        return self.idle_ticks >= self.quiet_after_ticks


class Binding:
    """一条已解析的热键绑定。"""

    __slots__ = ('name', 'value', 'modifiers', 'scans', 'callback')

    def __init__(self, name, value, modifiers, scans, callback):
        self.name = name
        self.value = value
        self.modifiers = frozenset(modifiers)
        self.scans = frozenset(scans)
        self.callback = callback

    def matches(self, scan, pressed_modifiers):
        return scan in self.scans and pressed_modifiers == self.modifiers


class HotkeyMatcher:
    """把「按下/松开」事件翻译成热键回调；纯 Python，便于单元测试。

    语义与 `keyboard.add_hotkey` 对齐：组合键里的修饰键必须**恰好**按下
    （按住 Shift 时按 Ctrl+F1 不会触发 Ctrl+F1），主键按下时触发一次，
    连按（系统自动重复）也照旧重复触发。
    """

    def __init__(self):
        self._bindings = []
        self._pressed_vks = set()
        self.failures = []

    # -- 绑定管理 ---------------------------------------------------------

    def bind(self, mapping):
        """mapping: {热键名: (值, 回调)}；返回无法注册的 (名字, 原因) 列表。"""
        self._bindings = []
        self.failures = []
        for name, (value, callback) in (mapping or {}).items():
            text = str(value or '').strip().lower()
            if not text:
                continue
            if text.startswith('mouse:'):
                continue
            binding = self._parse(name, text, callback)
            if binding is None:
                continue
            self._bindings.append(binding)
        return list(self.failures)

    def _parse(self, name, value, callback):
        if ',' in value:
            self.failures.append((name, value, '多步组合键不受支持'))
            return None
        parts = value.split('+')
        modifiers = [p for p in parts if p in _MODIFIER_VKS]
        main = [p for p in parts if p not in _MODIFIER_VKS]
        if len(main) != 1:
            self.failures.append((name, value, '需要一个主键'))
            return None
        scans = scan_codes_for(main[0])
        if not scans:
            self.failures.append((name, value, f'无法识别的键名 {main[0]!r}'))
            return None
        return Binding(name, value, modifiers, scans, callback)

    @property
    def bindings(self):
        return list(self._bindings)

    def reset(self):
        """清空「当前按下的键」。

        休眠、钩子重装、暂停恢复之后必须调用：那些场景会丢掉 keyup，
        残留的修饰键会让之后所有组合都匹配不上。
        """
        self._pressed_vks.clear()

    # -- 事件处理 ---------------------------------------------------------

    def feed(self, event_type, vk, scan):
        """喂一个按键事件；返回本次触发的绑定列表。"""
        vk, scan = int(vk), int(scan)
        if event_type == 'down':
            self._pressed_vks.add(vk)
            pressed = {_VK_TO_MODIFIER[v] for v in self._pressed_vks if v in _VK_TO_MODIFIER}
            return [b for b in self._bindings if b.matches(scan, pressed)]
        self._pressed_vks.discard(vk)
        return []


class HotkeyEngine(QObject):
    """全局热键：注册、暂停、残留检测、唤醒重建。"""

    PROBE_INTERVAL_MS = 2000     # 常态检测周期
    PROBE_TIMEOUT = 1.2          # 探针多久没回音就判定钩子失效
    SLOW_INTERVAL_MS = 30000     # 连续失败后的降频周期
    IDLE_POLL_MS = 500           # 安静态：只查真实输入，不注入任何东西
    VERIFY_INTERVAL_MS = 1400    # 从安静态恢复：尽快确认钩子还活着
    _MAX_SLOW_STRIKES = 3

    def __init__(self, parent=None):
        super().__init__(parent)
        self.matcher = HotkeyMatcher()
        self._queue = queue.Queue()
        self._hook = None
        self._hook_thread = None
        self._hook_thread_id = 0
        self._dispatch_thread = threading.Thread(
            target=self._dispatch_loop, name='HotkeyDispatch', daemon=True)
        self._dispatch_thread.start()
        self._probe_seen = 0.0     # 最近一次收到探针的时间
        self._probe_sent = 0.0     # 最近一次成功发出探针的时间（0=没在等）
        self._misses = 0           # 连续失败次数
        self._restarts = 0
        self._stopping = False
        self._gate = IdleGate()    # 空闲闸门：离开后停发探针，别挡住熄屏
        self._last_probe_tick = None   # 最近一次探针的 GetTickCount
        self._real_input_seen = False  # 钩子看到真实按键（非注入探针）
        self._timer = QTimer(self)
        self._timer.setInterval(self.PROBE_INTERVAL_MS)
        self._timer.timeout.connect(self._tick)
        self._install_hook()
        self._timer.start()

    # -- 对外接口 ---------------------------------------------------------

    @property
    def bound_count(self):
        return len(self.matcher.bindings)

    def bind(self, mapping):
        """mapping: {热键名: (值, 回调)}。返回注册失败列表。"""
        failures = self.matcher.bind(mapping)
        self.matcher.reset()
        # 重新绑定说明用户就在跟前：退出安静态、恢复正常探针节奏。
        self._gate.reset()
        self._probe_sent = 0.0
        self._misses = 0
        self._restarts = 0
        self._last_probe_tick = None
        self._timer.setInterval(self.PROBE_INTERVAL_MS)
        for name, value, reason in failures:
            print(f'[快捷键] {name}={value} 未注册：{reason}')
        return failures

    def clear(self):
        self.matcher.bind({})
        self.matcher.reset()

    def handle_system_resume(self):
        """系统唤醒：主动重装钩子并清空残留按键。

        休眠期间钩子失效是常态（系统静默摘钩 / 采集线程被挂起丢 keyup），
        等下一次探针才发现会让用户经历几秒「按了没反应」。这里直接重建。
        """
        self.matcher.reset()
        self._probe_sent = 0.0
        self._misses = 0
        self._restarts = 0
        self._gate.reset()
        self._last_probe_tick = None
        self._timer.setInterval(self.PROBE_INTERVAL_MS)
        self._reinstall('系统唤醒')
        return True

    def stop(self):
        self._stopping = True
        try:
            self._timer.stop()
        except Exception:  # noqa: BLE001
            pass
        self._stop_hook()
        self._queue.put(None)
        thread = self._dispatch_thread
        self._dispatch_thread = None
        if thread is not None:
            thread.join(0.5)

    # -- 钩子生命周期 -----------------------------------------------------

    HOOK_READY_TIMEOUT = 0.1   # 钩子就绪等待上限（秒）

    def _install_hook(self):
        if sys.platform != 'win32':
            return
        ready = threading.Event()
        thread = threading.Thread(
            target=self._hook_loop, args=(ready,), name='HotkeyHook', daemon=True)
        self._hook_thread = thread
        thread.start()
        ready.wait(self.HOOK_READY_TIMEOUT)

    def _hook_loop(self, ready):
        self._hook_thread_id = int(kernel32.GetCurrentThreadId())
        proc = HOOKPROC(self._hook_proc)
        self._hook_proc = proc          # 必须保留引用，否则回调被 GC
        hook = user32.SetWindowsHookExW(
            WH_KEYBOARD_LL, proc, kernel32.GetModuleHandleW(None), 0)
        if not hook:
            error = ctypes.get_last_error()
            print(f'[快捷键] 安装键盘钩子失败（错误 {error}）')
            ready.set()
            return
        self._hook = hook
        ready.set()
        msg = MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
        user32.UnhookWindowsHookEx(hook)
        if self._hook == hook:
            self._hook = None

    def _hook_proc(self, nCode, wParam, lParam):
        """钩子回调：只做判断与入队，绝不做重活（否则会被系统判超时摘钩）。"""
        try:
            if nCode >= 0:
                data = ctypes.cast(lParam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                injected = bool(int(data.flags) & LLKHF_INJECTED)
                vk = int(data.vkCode)
                if is_probe_event(vk, injected):
                    self._probe_seen = time.monotonic()
                    return 1                    # 吞掉探针，别让任何程序收到 F24
                if wParam in (WM_KEYDOWN, WM_SYSKEYDOWN):
                    kind = 'down'
                elif wParam in (WM_KEYUP, WM_SYSKEYUP):
                    kind = 'up'
                else:
                    kind = None
                if kind is not None and not self._stopping:
                    self._real_input_seen = True   # 真实按键：空闲闸门据此恢复
                    self._queue.put((kind, vk, int(data.scanCode)))
        except Exception:  # noqa: BLE001
            traceback.print_exc()
        return user32.CallNextHookEx(self._hook, nCode, wParam, lParam)

    def _stop_hook(self):
        thread, tid = self._hook_thread, self._hook_thread_id
        self._hook_thread = None
        self._hook_thread_id = 0
        if thread is None:
            return
        # 消息队列可能还没建好，PostThreadMessage 会失败；重试几次即可。
        # Q1（KB-PERF-043）：上限收敛到 5×0.1 = 0.5 s。KB-PERF-036 实测单帧
        # OCR 最长约 0.1 s，钩子线程收到 WM_QUIT 后基本立刻退出；超过 0.5 s
        # 还没停的是真卡住，再等也不会自己好（末尾还有 os._exit(0) 兜底）。
        for _ in range(5):
            if tid:
                user32.PostThreadMessageW(tid, WM_QUIT, 0, 0)
            thread.join(0.1)
            if not thread.is_alive():
                break
        hook = self._hook
        self._hook = None
        if hook:
            user32.UnhookWindowsHookEx(hook)

    def _reinstall(self, reason):
        self._restarts += 1
        print(f'[快捷键] 重建键盘钩子（{reason}）')
        self.matcher.reset()
        self._stop_hook()
        self._install_hook()

    # -- 存活探针 ---------------------------------------------------------

    def _tick(self):
        if self._stopping:
            return
        # 没有热键绑定就没有需要自愈的东西；此时探针只会白白重置空闲计时器。
        if not self.matcher.bindings:
            self._gate.reset()
            self._probe_sent = 0.0
            return

        now = time.monotonic()
        active = self._take_real_input()
        if not active and input_after(last_input_tick(), self._last_probe_tick):
            active = True

        if self._gate.quiet:
            if not active:
                # 安静态：不发探针，让 Windows 正常累计空闲 → 到点熄屏/休眠
                return
            self._leave_quiet()
        elif active:
            self._gate.note_input()
        elif self._gate.note_cycle():
            self._enter_quiet()
            return

        if self._hook is None or self._hook_thread is None or not self._hook_thread.is_alive():
            self._reinstall('钩子线程已退出')
            return
        if self._probe_sent and now - self._probe_sent < self.PROBE_TIMEOUT:
            return                                   # 还在等上一次探针
        if self._probe_sent:
            if self._probe_seen >= self._probe_sent:
                self._misses = 0
                self._restarts = 0
                if self._timer.interval() != self.PROBE_INTERVAL_MS:
                    self._timer.setInterval(self.PROBE_INTERVAL_MS)
            else:
                self._misses += 1
                self._probe_sent = 0.0
                self._reinstall(f'存活探针无响应（第 {self._misses} 次）')
                if self._misses >= self._MAX_SLOW_STRIKES:
                    # 可能是安全软件/高权限窗口拦截注入键；降频，避免反复重装。
                    # 已注册的热键本身不受影响，只是检测变稀疏。
                    self._timer.setInterval(self.SLOW_INTERVAL_MS)
                return
        sent = self._send_probe()
        self._probe_sent = now if sent else 0.0
        if sent:
            # 记下探针自身的 tick：下一次据此判断「之后有没有真实输入」。
            self._last_probe_tick = last_input_tick()

    # -- 空闲闸门 ---------------------------------------------------------

    def _take_real_input(self):
        """取走「钩子看到真实按键」的标记（跨线程只写布尔值，无锁安全）。"""
        if self._real_input_seen:
            self._real_input_seen = False
            return True
        return False

    def _enter_quiet(self):
        """用户离开：停止注入探针。"""
        self._gate.quiet = True
        self._probe_sent = 0.0
        self._timer.setInterval(self.IDLE_POLL_MS)

    def _leave_quiet(self):
        """用户回来：立刻补一次探针，确认安静期间钩子没被摘掉。"""
        self._gate.reset()
        self._probe_sent = 0.0
        self._misses = 0
        self._restarts = 0
        self._timer.setInterval(self.VERIFY_INTERVAL_MS)

    def _send_probe(self):
        """注入一次 F24 探针；返回实际插入的事件数（0 表示被系统拦下）。

        前台是高权限窗口时 SendInput 会被 UIPI 拒绝，此时**不能**判钩子失效
        （否则会陷入「一直重装」的循环），下一次再做检测即可。
        """
        events = (INPUT * 2)()
        events[0].type = 1                      # INPUT_KEYBOARD
        events[0].union.ki = KEYBDINPUT(
            PROBE_VK, 0, KEYEVENTF_EXTENDEDKEY, 0, 0)
        events[1].type = 1
        events[1].union.ki = KEYBDINPUT(
            PROBE_VK, 0, KEYEVENTF_EXTENDEDKEY | KEYEVENTF_KEYUP, 0, 0)
        try:
            return int(user32.SendInput(2, events, ctypes.sizeof(INPUT)))
        except Exception:  # noqa: BLE001
            return 0

    def _dispatch_loop(self):
        while True:
            item = self._queue.get()
            if item is None:
                return
            try:
                fired = self.matcher.feed(*item)
            except Exception:  # noqa: BLE001
                traceback.print_exc()
                continue
            for binding in fired:
                try:
                    binding.callback()
                except Exception:  # noqa: BLE001
                    print(f'[快捷键] 执行 {binding.name}={binding.value} 失败')
                    traceback.print_exc()