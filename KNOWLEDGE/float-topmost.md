# 悬浮麦克风窗「始终置顶」（KB-WEB-011）

> 用户反馈：2026-11-24。状态：**已修复**（事件驱动方案）。
> 相关：`qt_web/window_topmost.py`、`qt_web/main.py::VoiceFloatWindow`。

## 1. 症状

用户原话：

> 麦克风小窗点击其他窗口后会被压到最底下，被别的窗口遮挡，
> 而且点它也没法回到上面。

特征：**不是百分百复现**。用户补充的场景清单：

1. 点其他应用窗口之后；
2. 全屏程序（视频/游戏）退出之后；
3. 电脑休眠唤醒之后；
4. 同时开着别的置顶软件（录屏、字幕、输入法浮层）时。

## 2. 先厘清事实：丢的是「位置」，不是样式

排查时**不要**假设「激活别的窗口会让置顶样式丢失」。本机实测
（`probe_loss.py`，DPR=1.25 单屏 1536×960）：

| 操作序列 | `WS_EX_TOPMOST` | z 序名次 |
| --- | --- | --- |
| 初始 | 保留 | 30 |
| `hide()` → `show()` | 保留 | 30 |
| 主窗口最小化 / 恢复 | 保留 | 30 |
| `setWindowFlag(WindowStaysOnTopHint, True)` | 保留 | 30 |
| `move()`（模拟拖动） | 保留 | 30 |
| 主窗口 `hide()` / `show()` | 保留 | 30 |
| **别的进程整屏置顶窗显示** | 保留 | **31 → 被压到下面** |

结论：Qt 层的 flags 一直是正确的，`hide/show`、最小化、`setWindowFlags`
都不会把 `WS_EX_TOPMOST` 弄丢。**掉的是它在这个 topmost 带里排第几**。

> QML 悬浮窗特别注意：在 `Main.qml` 的 `ApplicationWindow` 里声明的子 `Window` 会被 Qt
> 自动设成主窗的 `transientParent` → Win32 owned window，主窗最小化时 Windows 会连它一起
> 隐藏（`isVisible()` 仍为 True）。`qt_qml/qml/VoiceFloat.qml` 显式 `transientParent: null`
> 后实测 owner=0、主窗最小化仍 `IsWindowVisible=True`；主窗 `hide()`/关闭到托盘本来就不影响。

## 3. 根因：`NOACTIVATE` + 同带竞争

悬浮窗的样式是 `WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE`
（实测 `ex=0x8000088`）。这是有意为之：不能抢用户焦点。

但 `WS_EX_NOACTIVATE` 意味着**点击它不会让 Windows 调整 z 序**——不激活就不改
z 序。同时，topmost 带内部仍然是「后到者在上」：另一个同为 `TOPMOST` 的窗口
（播放器、录屏、字幕浮层、游戏浮层）显示或抬升之后，就排在悬浮窗上面。

两者叠加 = 悬浮窗被压住之后，**用户怎么点都抬不起来**，只能重启软件。
用户说的「不是百分百」也解释得通：取决于别的程序是不是置顶窗、何时抢到头部。

## 4. 走过的弯路（重要，别再走）

### 弯路 1：定时轮询 + 抢 z 序

最初实现是 `QTimer` 每 200 ms 扫一遍全局 z 序（`GetTopWindow` + `GetWindow`
遍历最多 400 个窗口，每个窗口 4 次 syscall），发现被遮挡就
`SetWindowPos(HWND_TOPMOST)`。

问题：

- 两个置顶窗口会陷入「谁重申得更快」的拉锯，谁的定时器更密谁就短暂占上风；
- 白烧 CPU：本机空载实测 `ensure_visible_on_top` 约 0.089 ms/次，
  5 次/秒 ≈ 0.45 ms/秒（0.04% 主线程）。**空载很低，但窗口多时 z 序列表更长**；
- 覆盖不准：用户「点其他窗口」这个动作本身不产生可轮询的状态变化，
  只能靠「恰好扫到」；
- 还会压住**自己的菜单**（见下）。

### 弯路 2：忽略「同进程弹出层也是 TOPMOST」

实测本进程的 `QMenu` / `QComboBox` 下拉 / `QToolTip` 的样式：

| 窗口 | style | exstyle |
| --- | --- | --- |
| 主窗口 | `0x96cf0000` | `0x100` |
| `QMenu` | `0x96000000` | **`0x88`**（TOPMOST+TOOLWINDOW） |
| `QComboBox` 下拉 | `0x96000000` | **`0x88`** |
| 悬浮窗（Qt.Tool） | `0x96000000` | `0x8000088` |

也就是说菜单和悬浮窗**在同一个 topmost 带里**。如果守卫把「置顶 + 相交」
一律当成遮挡，托盘菜单/右键菜单一弹出，悬浮窗就会跳到菜单上面——
**菜单点不到**，而且每次 popup 都触发一次无意义的抢 z 序（实测可复现：
`float_above_menu: true`）。

## 5. 修法：事件驱动（Windows 官方通知机制）

用 `SetWinEventHook` 替代轮询——这是微软给「前台窗口变了」这类事件的标准
通知方式（PowerToys 等同类工具的做法）：

```python
EVENT_SYSTEM_FOREGROUND = 0x0003      # 别人抢了前台
EVENT_OBJECT_SHOW       = 0x8002      # 新的顶层窗口出现（字幕浮层等）
WINEVENT_OUTOFCONTEXT   = 0x0000      # 不注入别的进程
WINEVENT_SKIPOWNPROCESS = 0x0002      # 本进程自己的窗口不产生事件
```

四个关键性质（本机实测，见 §7）：

1. **事件驱动**：只在真的有前后台切换/新窗时回调，空闲零轮询；
2. **`OUTOFCONTEXT`**：钩子在系统侧执行，不注入别人的进程，也不会像低层
   键盘钩子那样因超时被系统静默摘掉；
3. **`SKIPOWNPROCESS`**：本应用自己的菜单/下拉/提示不产生事件——
   从结构上就不可能出现「悬浮窗压住自家菜单」；
4. 回调用**合并计时器**（30 ms singleShot）落地：一次前台切换常连发多个
   事件，合并后只检查一次，避免同一瞬间反复重申。

回调里**只做标记**（`timer.start()`），绝不查 z 序、绝不 `SetWindowPos`——
钩子回调拖慢会影响系统的事件分发。

落地判定仍是纯函数（`topmost_action` / `is_occluded`），便于单测：

- `hidden`：不可见，什么都不做；
- `restyle`：样式丢了，重新加回；
- `raise`：被**其他进程**的置顶窗且矩形相交，才 `SetWindowPos`；
- `ok`：无需动作。

重申一律 `SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE | SWP_NOOWNERZORDER`：
不抢焦点、不移动、不改尺寸。

### 事件覆盖不到的两个场景

前台事件不含「唤醒」和「换屏」，所以另外接上：

- `PowerMonitor.resumed` → `_reassert_float_topmost()`（强制重申一次）；
- `QApplication.screenAdded`（显示器热插拔/换屏）。

### 生命周期

- `show_near_corner()` 时 `watcher.start()`；`hide()` 时 `stop()`；
- `_on_quit()` 里 `voice_float.stop_topmost_guard()`——WinEvent 钩子对象
  比窗口活得久，不卸载会留下悬挂钩子。

## 6. 为什么不用别的常见写法

| 写法 | 为什么不用 |
| --- | --- |
| 只加 `Qt.WindowStaysOnTopHint` | 只保证样式，不保证在 topmost 带里的**位置**；被同带窗口压住后回不来（这就是原 Bug） |
| 定时 `raise_()` | `raise_()` 是「相对同级前移」，在 topmost 带里落后时多次 `raise_()` 也可能输给对方的定时器；且同样是轮询 |
| 定期 `SetWindowPos(HWND_TOPMOST)` | 能抬上去，但轮询 + 无条件重申会与别的置顶软件拉锯、并压住自家菜单 |
| `SetWindowPos(HWND_TOPMOST)` 一次 | 有效但只在「有人抢」的瞬间才需要；一次调用解决不了后续每次切换 |
| 每秒 `SetForegroundWindow(自己)` | **错误**：会抢用户焦点，用户在任何地方打字都会被打断 |
| 全局鼠标钩子检测点击 | 注入/低层钩子，有超时被摘风险，且没必要——前台事件已够 |

## 7. 本机实测数据

`tools/verify_float_topmost.py`（独立进程做遮挡者，避免同进程过滤的干扰）：

```
A_show                  hook_count=2, idle_timer_running=false   ← 空闲不轮询
B_other_process_occludes overlap=true, occluder_topmost=true, float_rank=2
C_recovers_via_win_event recovered_above_occluder=true,
                        position_unchanged=true, still_noactivate=true
D_repeated_occlusion    rounds=[true,true,true]
E_after_drag            above_occluder=true
F_own_menu_stays_above  menu_was_topmost=true,
                        float_did_not_jump_above_menu=true   ← 菜单没被压住
G_hide                  watcher_stopped=true
```

同时 `probe_wineventhook.py` 单独验证了钩子本身：

```
hook_installed=true, hook_error=0
callback_thread=MainThread, main_thread_dispatch=true
other_process_callbacks=1          ← 别的进程抢前台确实回调
```

## 8. 验证方法（写测试时照这个来）

1. 遮挡者必须是**独立进程**（`tools/occluder_window.py`）。同进程窗口会被
   `SKIPOWNPROCESS` + PID 过滤正确忽略——拿它当遮挡会测出「不恢复」的假失败；
2. 遮挡者要**自己算坐标**并铺满屏幕。把 `GetWindowRect` 的物理像素喂给
   `move()` 是坑：125% 缩放下会飞到屏幕外（本机 DPR=1.25，踩过）；
3. 断言用**相对名次**（`float_rank < occluder_rank`），不要断言绝对 `rank==0`
   ——系统里总有别的置顶窗口；
4. 「菜单不被压住」要单独测，这是最容易被优化掉的性质；
5. 守门测试断言 `idle_timer_running == False`，确保没有偷偷退回轮询。

守门测试：`tests/test_hotkey_topmost.py`（`VoiceFloatTopmostTest`、
`ForegroundWatcherSourceTest`、`TopmostPolicyTest`）。
反向验证：`tools/reverse_check_hotkey_topmost.py`（案例 ⑦–⑬）。

## 9. 变更记录

- 2026-11-24：初版为 200 ms 轮询 + 抢 z 序；同日改为
  `SetWinEventHook(EVENT_SYSTEM_FOREGROUND/EVENT_OBJECT_SHOW)` 事件驱动，
  并加同进程弹层放行、唤醒/换屏重申。理由见 §4 弯路清单与 §7 实测。