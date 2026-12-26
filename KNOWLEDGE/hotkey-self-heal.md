# 全局快捷键长时间不用 / 休眠后被静默摘钩（KB-HK-001）

> 用户反馈：2026-11-24。状态：**已修复**。
> 相关：`qt_web/hotkey_engine.py`、`qt_web/main.py`（`apply_hotkeys` / `pause_hotkeys`）。

## 1. 症状

> 电脑待机唤醒之后，全局快捷键有时候就不认了，
> 得重启软件才恢复。长时间不用也会这样。

关键点：**没有任何报错**，进程还活着，热键就是「按了没反应」。

## 2. 根因：`WH_KEYBOARD_LL` 会被系统静默摘除

`keyboard` 库用 `SetWindowsHookEx(WH_KEYBOARD_LL)` 装钩子。Windows 对低层
钩子有**超时保护**：回调没在 `LowLevelHooksTimeout`（默认 5 秒）内返回，
系统会**直接把钩子摘掉，且不通知任何人**。

触发场景：

- 主线程/GIL 被长任务占住（OCR、模型加载、打包）；
- 休眠/唤醒、驱动复位；
- 前台切到权限更高的窗口；
- 安全软件干预。

而 `keyboard` 库有三个结构性缺陷，让它无法自愈：

| 缺陷 | 后果 |
| --- | --- |
| `SetWindowsHookEx` 的句柄存在**局部变量**里（`_winkeyboard.prepare_intercept`） | 装完就再也拿不到句柄，既不能主动 `Unhook` 也不能重装 |
| 没有任何存活检测 | 钩子被摘了，库依旧认为自己「已注册」 |
| `_pressed_events` 只记按下、不清理 | 休眠期间丢掉的 keyup 留下「幽灵按键」，之后所有组合都匹配不上 |

第二、三条叠加，用户看到的就是「快捷键突然全失效」。

## 3. 修法：自建钩子 + 存活探针 + 唤醒重建

新增 `qt_web/hotkey_engine.py`，**只替换事件采集与生命周期**，
键名解析仍用 `keyboard` 的 `key_to_scan_codes`（保证与设置页录制一致）。

1. **句柄存实例**（`self._hook`），可以安全 `UnhookWindowsHookEx` + 重装；
   重装前一定真的 unhook，**不留死钩子**（残留死钩子会让每次按键都等满 5 秒，
   整个系统变卡）；
2. **存活探针**：每 2 秒 `SendInput` 注入一个 `VK_F24`（几乎没人绑定），
   钩子回调里识别 `LLKHF_INJECTED` 后直接 `return 1` **吞掉**——任何程序都
   收不到。探针 1.2 秒没回音就判定钩子死了，重装；
3. **回调只入队**：钩子回调里绝不跑匹配/业务回调（这正是触发 5 秒超时的元凶），
   匹配放到独立 `HotkeyDispatch` 线程；
4. **唤醒即重建**：`PowerMonitor.resumed` → `handle_system_resume()`，
   主动重装钩子并清空按键状态，用户不必等下一个探针周期；
5. **清幽灵按键**：`matcher.reset()` 在重装、暂停恢复、系统唤醒三处调用；
6. **降频兜底**：连续失败 ≥3 次时把探针间隔放到 30 秒，避免和
   「安全软件拦截 SendInput」的环境陷入「检测→重装→检测」的死循环。

## 4. 关键实现细节（踩过的坑）

### 4.1 不能自己另写一套键名解析

`keyboard` 的 `key_to_scan_codes` 是唯一与 UI 录制结果一致的来源。实测：

```
'f2' -> (60,)     'ctrl' -> (29, 57629, 57373)
'a'  -> (30,)     'windows' -> (57435, 91, 57436, 92)
```

自己维护映射表必然和后端录制出来的值漂移。

### 4.2 `SendInput` 被 UIPI 拒绝 ≠ 钩子死了

前台是高权限窗口时 `SendInput` 返回 0（实测原始调用 `err=87`）。此时
**不能**判钩子失效，否则高权限窗口一开就无限重装。看返回值，为 0 就跳过
这一轮。

### 4.3 钩子回调里不能做重活

这是最容易写错的地方：在回调里跑匹配、打日志、调 Qt 都可能拖过 5 秒。
回调只做：读 `KBDLLHOOKSTRUCT` → 判探针 → 入队 → `CallNextHookEx`。

### 4.4 `pause_hotkeys` 不卸载钩子

录制热键时暂停的语义是「不触发热键」，不是「拆掉钩子」。卸载再装会丢掉
系统注册，而且录制期间正是需要按键进到页面的时候。暂停只清绑定
（`matcher.bind({})`），恢复时重新 `bind` 并 `reset()`。

### 4.5 退出必须真的 `UnhookWindowsHookEx`

`HotkeyEngine.stop()` → `PostThreadMessageW(WM_QUIT)` 让消息循环退出 →
`UnhookWindowsHookEx`。不卸载的后果是每次按键系统都要等钩子超时，
**整台机器都会变卡**。

## 5. 本机实测

`tools/verify_hotkey_engine.py`（真实钩子 + 真实注入键）：

```
bind           bound=2, hook_installed=true
A_hotkeys_fire single=true, combo=true           ← F2 与 ctrl+F1 都触发
B_probe        sent_events=2, seen_by_hook=true, hotkeys_fired=[]
C_reinstall    restarted=true, hotkey_works_after=true
               （人为 UnhookWindowsHookEx 模拟系统静默摘钩）
D_pause_resume silent_when_paused=true, works_after_resume=true
stop           hook=null, thread_alive=false
```

注意：**必须 pump Qt 事件循环**（`app.processEvents()`），否则引擎里的
`QTimer` 永不触发，探针与重装看起来「不起作用」——这是测试脚本的坑，
不是实现的问题（踩过一次）。

## 6. 验证方法

- 守门测试：`tests/test_hotkey_topmost.py`
  （`HotkeyMatcherTest`、`HotkeyEngineSourceTest`、`MainWindowHotkeyWiringTest`）；
- 反向验证：`tools/reverse_check_hotkey_topmost.py` 案例 ①–⑥；
- 端到端：`py -3.14 tools/verify_hotkey_engine.py`。

「探针无响应必须重装」这条断言要**定位到 `_misses += 1` 之后的分支**，
只写 `assertIn('_reinstall', tick)` 会被 `_tick` 开头「钩子线程已退出」
那处重装蒙混过关（反向验证时抓到的假通过）。

## 7. 变更记录

- 2026-11-24：从 `keyboard.add_hotkey` 迁移到自建 `HotkeyEngine`
  （句柄可重装 + F24 探针 + 唤醒重建 + 幽灵按键清理）。
- 2026-11-30：新增**空闲闸门**（见 §8 / KB-HK-002），修复「到点不熄屏」。

## 8. 到点不熄屏 / 机器不休眠（KB-HK-002）

> 用户反馈：2026-11-30。状态：**已修复**。
> 相关：`qt_web/hotkey_engine.py`（`IdleGate`、`input_after`、`_tick`）。

### 8.1 症状与误判

- 电源计划完全正常（平衡方案，AC 下 `VIDEOIDLE=300` 秒关屏），
  `powercfg /requests` 的 DISPLAY 请求始终是「无」，但屏幕到点就是不关。
- `GetLastInputInfo` 的空闲时间只在 0.1~2 秒之间规律振荡；
  Raw Input 抓包 30 秒真实设备输入为 0 —— 说明是**软件用 `SendInput`
  注入的假输入**在不停重置空闲计时器，不是电源设置问题。

### 8.2 根因：存活探针本身就是一次「用户输入」

KB-HK-001 的探针每 2 秒 `SendInput` 一次 F24（按下 + 抬起），钩子里
`return 1` 吞掉。但「吞掉」只决定事件是否继续下发给其它程序，
**不影响 `GetLastInputInfo`**：Windows 在注入时就把它记成一次输入。

于是系统空闲时间永远到不了 `VIDEOIDLE`，屏幕不熄、机器也不休眠。
两个容易忽略的点：

1. 探针被钩子吞掉后 `GetLastInputInfo` 仍会更新（有钩子 / 无钩子本机实测
   都是 `idle_ms = 0`，见 §8.5）；
2. 探针无响应时引擎会降频到 30 秒，但**每 30 秒一次注入同样够让空闲计时器
   永远归零**——降频只缓解重装风暴，解决不了熄屏问题。

### 8.3 修法：空闲闸门（`IdleGate`）

`_tick` 在发探针之前先判断「自上次探针以来有没有真实输入」：

- **真实输入**有两个来源：钩子看到非探针按键（`_real_input_seen`），
  以及 `GetLastInputInfo` 的 tick 晚于上次探针（覆盖鼠标）；
- 连续 `QUIET_AFTER_TICKS`（2 个周期，约 4 秒）没有真实输入 → 进入安静态，
  **完全停止注入**；QTimer 降到 500ms，只查输入；
- 安静态里一旦检测到真实输入 → 立即退出，补一次探针确认钩子
  （间隔 1400ms 的快速复检），随后恢复 2 秒节奏；
- 没有绑定热键（录制 / 暂停 / 用户没配热键）时根本不发探针——
  没有需要自愈的东西，就不该碰系统空闲计时器。

`GetTickCount` 是 32 位、约 49.7 天回绕，统一用 `input_after()` 做无符号差值
判断（`(last - probe) & 0xFFFFFFFF`），不能直接比大小。

### 8.4 验证

- 守门测试：`tests/test_hotkey_topmost.py::HotkeyIdleGateTest`
  （tick 回绕、闸门开合、安静态不再注入、回来后补探针、无绑定不注入）；
- 反向验证：`tools/reverse_check_hotkey_topmost.py` 案例 ⑭；
- 端到端（本机实测，先退出旧版 OCR 程序，避免它自己的探针干扰）：
  `first_quiet_at_s=6.3, probes_at_quiet=2, probes_total=2,
   max_idle_after_quiet_s=25.5` —— 进入安静态后探针冻结，
  系统空闲时间从「最高 2 秒」变成持续增长。
- 自愈功能未退化：`py -3.14 tools/verify_hotkey_engine.py` 六步全 `ok`
  （其中 C 步改为持续注入无害的 F23 模拟用户在场，否则空闲闸门会按设计
  停发探针，等不到静默摘钩后的重装）。

### 8.5 排查提醒

- `SendInput` 注入的键在 Raw Input 里看不到，但 `GetLastInputInfo`
  一定能看到 —— 「Raw Input = 0 而 idle 一直很小」就是注入式假输入的铁证。
- 如果本机还跑着**旧版本**（没有空闲闸门的）OCR_Reader_Web，它每 2 秒注入
  一次，会干扰任何新测试；验证前先确认该进程已退出。