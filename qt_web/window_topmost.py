"""让悬浮麦克风窗**始终**置顶（KB-WEB-011）。

为什么只用 `Qt.WindowStaysOnTopHint` 还不够
--------------------------------------------
置顶不是一条永久属性，而是「`WS_EX_TOPMOST` 样式 + 位于 topmost 带的哪个位置」。
窗口保持置顶样式没问题（本项目实测 hide/show、主窗口最小化、`setWindowFlag`、
拖动都不丢样式），**掉的是位置**：悬浮窗是 `WS_EX_NOACTIVATE`，点击它不会让
Windows 调整 z 序；另一个同样是 topmost 的窗口（播放器、录屏、字幕浮层、
游戏浮层）被显示或抬到 topmost 带头部之后，悬浮窗就一直压在它下面，
用户怎么点都抬不起来——这就是「小窗跑到最底部、档住、回不来」。

为什么不用「定时轮询 + 抢 z 序」
----------------------------------
轮询是错误方向：每隔几百毫秒遍历一次全局 z 序（`GetTopWindow` + `GetWindow`
走完最多几百个窗口），既白烧 CPU，又会让两个置顶窗口陷入「谁重申得更快」
的拉锯。本项目实测轮询版每秒要扫上万次 syscall 才能覆盖「点别的窗口」这种
瞬间变化，仍然可能刚好错过。

成熟做法（Windows 官方支持的事件通知）
----------------------------------------
`SetWinEventHook(EVENT_SYSTEM_FOREGROUND, ..., WINEVENT_OUTOFCONTEXT)` 是
微软给「前台窗口变了」这类事件的标准通知机制（PowerToys 等同类工具都这么做）：

- **事件驱动**：只在真的有前后台切换时回调，空闲时零开销、零轮询；
- **`WINEVENT_OUTOFCONTEXT`**：钩子在系统侧执行，不注入别的进程，不会拖慢
  其他程序，也没有低层钩子那种「超时被系统摘掉」的风险；
- **`WINEVENT_SKIPOWNPROCESS`**：本进程自己的窗口（包括 `QMenu`、下拉、提示）
  不产生事件。这从结构上避免了「悬浮按钮把自己菜单压住」——本应用的菜单
  应当盖在悬浮按钮之上，而它们是同进程的，天然不进入判定。

再叠加两个同样靠事件驱动的补点：
- `EVENT_OBJECT_SHOW`：别的置顶窗口**新出现**（不一定抢前台，例如字幕浮层）；
- 电源唤醒 / 屏幕增删（`PowerMonitor.resumed`、`QApplication.screenAdded` 等）。

每次事件只做**廉价判断**（读样式 + 只在被别的进程置顶窗盖住时重申一次），
用 `SetWindowPos(HWND_TOPMOST, SWP_NOACTIVATE)`，全程不抢焦点、不移动、不改尺寸。

判定逻辑（`topmost_action` / `is_occluded`）刻意做成纯函数，便于单元测试。
"""
import ctypes
import ctypes.wintypes as wt
import os
import sys

GWL_EXSTYLE = -20
WS_EX_TOPMOST = 0x00000008
GA_ROOT = 2
HWND_TOPMOST = wt.HWND(-1)

SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOACTIVATE = 0x0010
SWP_NOOWNERZORDER = 0x0200

GW_HWNDNEXT = 2

# ------------------------------------------------------------------ WinEvent
EVENT_SYSTEM_FOREGROUND = 0x0003
EVENT_OBJECT_SHOW = 0x8002
WINEVENT_OUTOFCONTEXT = 0x0000
WINEVENT_SKIPOWNPROCESS = 0x0002

_WinEventProc = ctypes.WINFUNCTYPE(
    None, wt.HANDLE, wt.DWORD, wt.HWND, wt.LONG, wt.LONG, wt.DWORD, wt.DWORD)


class RECT(wt.RECT):
    pass


def rects_overlap(own, other):
    """两个 (left, top, right, bottom) 矩形是否相交（边界相接不算）。"""
    try:
        l1, t1, r1, b1 = own
        l2, t2, r2, b2 = other
    except (TypeError, ValueError):
        return False
    return l1 < r2 and l2 < r1 and t1 < b2 and t2 < b1


def is_occluded(own_rect, above, own_pid=None):
    """z 序在自身之上的窗口里，是否有置顶窗口真的盖住了自己。

    Args:
        own_rect: 自身矩形 (l, t, r, b)
        above: [(hwnd, rect, topmost, visible, pid)]，**只需传 z 序在自身之上的**
        own_pid: 本进程 PID；与 `pid` 相同时视为「自己的弹出层」，不算遮挡

    Returns:
        第一个构成遮挡的窗口句柄，没有则 None。

    两类窗口被排除：
    - **普通窗口**：z 序上永远排在置顶窗口之下，不可能盖住置顶窗；
    - **同进程窗口**：本应用的 `QMenu`/下拉/提示本身就是 TOPMOST，语义是
      「临时盖住一切」。若把它们算成遮挡，悬浮按钮会把菜单压在下面，
      导致菜单点不到，并且每次 popup 都会触发一次无意义的抢 z 序。
      （WinEvent 钩子另有一道 `WINEVENT_SKIPOWNPROCESS`，这里是双保险。）
    """
    for item in above or ():
        hwnd, rect, topmost, visible = item[0], item[1], item[2], item[3]
        pid = item[4] if len(item) > 4 else None
        if not visible or not topmost:
            continue
        if own_pid is not None and pid is not None and pid == own_pid:
            continue    # 本进程的弹出层：应当盖在悬浮窗之上
        if rects_overlap(own_rect, rect):
            return hwnd
    return None


def topmost_action(visible, topmost, occluded):
    """该做什么：

    - 'hidden'  ：窗口不可见，什么都不用做；
    - 'restyle' ：置顶样式已经丢了，必须重新加回去；
    - 'raise'   ：样式还在，但被别的置顶窗口盖住了；
    - 'ok'      ：无需动作。
    """
    if not visible:
        return 'hidden'
    if not topmost:
        return 'restyle'
    if occluded:
        return 'raise'
    return 'ok'


# ------------------------------------------------------------------ Win32 访问

if sys.platform == 'win32':
    _user32 = ctypes.WinDLL('user32', use_last_error=True)
    _user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
    _user32.GetWindowLongPtrW.argtypes = [wt.HWND, ctypes.c_int]
    _user32.GetWindow.restype = wt.HWND
    _user32.GetWindow.argtypes = [wt.HWND, wt.UINT]
    _user32.GetTopWindow.restype = wt.HWND
    _user32.GetTopWindow.argtypes = [wt.HWND]
    _user32.GetAncestor.restype = wt.HWND
    _user32.GetAncestor.argtypes = [wt.HWND, wt.UINT]
    _user32.IsWindowVisible.restype = wt.BOOL
    _user32.IsWindowVisible.argtypes = [wt.HWND]
    _user32.GetWindowRect.restype = wt.BOOL
    _user32.GetWindowRect.argtypes = [wt.HWND, ctypes.POINTER(RECT)]
    _user32.SetWindowPos.restype = wt.BOOL
    _user32.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int,
                                     ctypes.c_int, ctypes.c_int, wt.UINT]
    _user32.GetWindowThreadProcessId.restype = wt.DWORD
    _user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
    _user32.SetWinEventHook.restype = wt.HANDLE
    _user32.SetWinEventHook.argtypes = [wt.DWORD, wt.DWORD, wt.HANDLE, _WinEventProc,
                                        wt.DWORD, wt.DWORD, wt.DWORD]
    _user32.UnhookWinEvent.restype = wt.BOOL
    _user32.UnhookWinEvent.argtypes = [wt.HANDLE]
else:  # 非 Windows 平台：import 时不炸，调用时全部返回空结果
    _user32 = None


def _own_pid():
    return os.getpid()


def process_id(hwnd):
    """窗口所属进程 PID；取不到返回 None。"""
    if _user32 is None:
        return None
    pid = wt.DWORD(0)
    if not _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid)):
        return None
    return int(pid.value) or None


def is_topmost(hwnd):
    if _user32 is None:
        return True
    ex = _user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
    return bool(int(ex) & WS_EX_TOPMOST)


def window_rect(hwnd):
    if _user32 is None:
        return None
    rect = RECT()
    if not _user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return None
    return (int(rect.left), int(rect.top), int(rect.right), int(rect.bottom))


def windows_above(hwnd, limit=400):
    """z 序在 `hwnd` 之上的全部顶层窗口：[(hwnd, rect, topmost, visible, pid)]。"""
    if _user32 is None:
        return []
    target = _user32.GetAncestor(hwnd, GA_ROOT) or hwnd
    out = []
    current = _user32.GetTopWindow(None)
    guard = 0
    while current and guard < limit:
        guard += 1
        if current == target:
            return out
        rect = window_rect(current)
        if rect is not None:
            out.append((current,
                        rect,
                        is_topmost(current),
                        bool(_user32.IsWindowVisible(current)),
                        process_id(current)))
        current = _user32.GetWindow(current, GW_HWNDNEXT)
    return []


def raise_topmost(hwnd):
    """把窗口放回 topmost 带最上层，且不激活、不移动、不改变尺寸。"""
    if _user32 is None:
        return False
    target = _user32.GetAncestor(hwnd, GA_ROOT) or hwnd
    return bool(_user32.SetWindowPos(
        target, HWND_TOPMOST, 0, 0, 0, 0,
        SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE | SWP_NOOWNERZORDER))


def ensure_visible_on_top(hwnd):
    """按当前真实状态决定是否重申置顶；返回执行的动作名（便于日志/测试）。"""
    if _user32 is None or not hwnd:
        return 'skip'
    root = _user32.GetAncestor(hwnd, GA_ROOT) or hwnd
    visible = bool(_user32.IsWindowVisible(root))
    topmost = is_topmost(root)
    owner_rect = window_rect(root)
    occluded = False
    if visible and topmost and owner_rect:
        occluded = bool(is_occluded(owner_rect,
                                    windows_above(root),
                                    own_pid=_own_pid()))
    action = topmost_action(visible, topmost, occluded)
    if action in ('restyle', 'raise'):
        raise_topmost(root)
    return action


class ForegroundWatcher:
    """事件驱动的置顶守卫：只在前台/顶层窗口**真的变化**时检查一次。

    用法（Qt 主线程）：

        watcher = ForegroundWatcher(on_change)
        watcher.start()          # 可见时
        watcher.stop()           # 隐藏/退出时

    `on_change` 在主线程被调用，且已经被合并（突发事件只跑一次），
    它只应做廉价检查 + 必要时一次 `SetWindowPos`。
    """

    # 事件合并窗口：前后台切换常连续发出多个事件（前台 + 新窗显示），
    # 30 ms 内只处理一次，避免同一瞬间反复重申。
    COALESCE_MS = 30

    def __init__(self, on_change, coalesce_ms=None):
        self._on_change = on_change
        self._hooks = []
        self._proc = None
        self._timer = None
        self._coalesce_ms = self.COALESCE_MS if coalesce_ms is None else coalesce_ms

    # -- 生命周期 ---------------------------------------------------------

    def start(self):
        """安装钩子（重复调用安全）。返回是否装上了至少一个。"""
        if _user32 is None or self._hooks:
            return bool(self._hooks)
        self._ensure_timer()
        # 回调对象必须被引用住，否则被 GC 后钩子静默失效。
        self._proc = _WinEventProc(self._callback)
        for event in (EVENT_SYSTEM_FOREGROUND, EVENT_OBJECT_SHOW):
            hook = _user32.SetWinEventHook(
                event, event, None, self._proc, 0, 0,
                WINEVENT_OUTOFCONTEXT | WINEVENT_SKIPOWNPROCESS)
            if hook:
                self._hooks.append(hook)
            else:
                print(f'[悬浮窗] 前台事件钩子安装失败（事件 0x{event:04X}，'
                      f'错误 {ctypes.get_last_error()}）')
        return bool(self._hooks)

    def stop(self):
        """卸载钩子并停掉合并计时器（重复调用安全）。"""
        for hook in self._hooks:
            try:
                _user32.UnhookWinEvent(hook)
            except Exception:  # noqa: BLE001
                pass
        self._hooks = []
        self._proc = None
        if self._timer is not None:
            try:
                self._timer.stop()
            except Exception:  # noqa: BLE001
                pass
        return True

    @property
    def installed(self):
        return bool(self._hooks)

    # -- 内部 -------------------------------------------------------------

    def _ensure_timer(self):
        from PySide6.QtCore import QTimer

        if self._timer is None:
            timer = QTimer()
            timer.setSingleShot(True)
            timer.setInterval(self._coalesce_ms)
            timer.timeout.connect(self._flush)
            self._timer = timer

    def _callback(self, hook, event, hwnd, id_object, id_child, tid, ms):
        """WinEvent 回调：**只**标记「需要检查」，不做任何查询与重排。

        钩子是 OUTOFCONTEXT 的，回调运行在安装线程（Qt 主线程）的消息循环里。
        即便如此也绝不做重活，避免拖慢系统的事件分发。
        """
        try:
            if self._timer is not None:
                self._timer.start()      # 重新计时即合并突发事件
        except Exception:  # noqa: BLE001
            pass

    def _flush(self):
        if not self._hooks:
            return
        try:
            self._on_change()
        except Exception:  # noqa: BLE001
            pass