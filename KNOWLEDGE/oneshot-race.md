# 一次性识别竞态与「假成功」返回（KB-PERF-025）

> 日期：2026-11-17。架构评审发现，本轮已实施。

---

## 一、一次性识别竞态：快速点两次会并发跑两帧 OCR

### 1.1 问题

`qt_web/api.py` 起线程后，互斥标志的**判断与置位都在子线程里**：

```python
# api.py（旧）
def do_func2_read(self, p):
    threading.Thread(target=lambda: self._scan_controller("func2").read_region(...)).start()
```

```python
# controllers/func2_controller.py
def read_region(self, interrupt_mode=False):
    ...
    if self.is_reading:              # ← 在子线程里判断
        print("[功能2] 上一次识别还在进行中，已忽略本次点击")
        return
    self.is_reading = True           # ← 也在子线程里置位
```

**两个快速点击各起一个线程，两个线程都可能先读到 `False`**，再各自置位 →
**两帧 OCR 并发跑同一区域**。后果：浪费算力，且可能**重复朗读/重复翻译**。
（`func1` 的 `is_busy` 同理。）

> 注：`core/ocr_engine.py` 有 `_infer_lock` 会串行化真正的推理，所以不会崩，
> 但两帧都会被跑完、结果都会被朗读——是「双份朗读」而不是崩溃，更难察觉。

### 1.2 修法：把守卫提到主线程

Qt 主线程是单线程的，**在主线程先占位再起线程**即可彻底关掉竞态窗口。

> **2026-12-23 更新（KB-PERF-044 G）**：占位逻辑已从 `api.py` 抽到
> `qt_web/one_shot.py::OneShotGuard`，`WebApi` 只留同名薄壳，执行器
> （`spawn`）可注入。原因是旧写法只能靠「源码里有没有这个字符串」来守，
> 逻辑写错（比如 `claim` 恒返回 True）时测试照样绿；现在可以脱离 Qt 直接测。

```python
# qt_web/one_shot.py（现）
class OneShotGuard:
    def __init__(self, modes, spawn=None):
        self._busy = {mode: False for mode in modes}
        self._spawn = spawn or _daemon_thread     # 默认守护线程
        self._lock = threading.Lock()             # claim 主线程 / release 识别线程

    def claim(self, mode):
        with self._lock:
            if mode not in self._busy or self._busy[mode]:
                return False
            self._busy[mode] = True
            return True
```

```python
# qt_web/api.py（现）
def __init__(self, win, one_shot_guard=None):
    ...
    self._one_shot = one_shot_guard or OneShotGuard(ONE_SHOT_MODES)

def _claim_one_shot(self, mode):
    return self._one_shot.claim(mode)

def _run_one_shot(self, mode, action, thread_name):
    def runner():
        try:
            action()
        except Exception as exc:
            print(f'[一次性识别] {mode} 失败: {exc}')
        finally:
            self._release_one_shot(mode)      # 异常也要释放
    self._one_shot.spawn(runner, thread_name)

def do_trigger_func1(self, p):
    if not self.win.enabled("func1"):
        return {"ok": False, "error": "功能1已禁用"}
    if not self._claim_one_shot('func1'):
        return {"ok": False, "busy": True, "error": "上一次识别还在进行中，请稍候"}
    self.app.stop_scan_modes()
    self._run_one_shot('func1', lambda: self.app.func1.execute(...), "WebFunc1")
    return {"ok": True}
```

**关键点**：
- 占位在**主线程**、起线程之前；
- `finally` 里释放，异常不会把占位永久卡住；
- 控制器自身的 `is_reading` / `is_busy` **保留**作为第二道防线（纵深防御）。
- 不同模式之间**不互相阻塞**（func1 与 func2 各自独立占位）——避免"func1 在等框选时 func2 点不动"。
- **未登记的模式一律拒绝占位**（G 之后）：模式名拼错时不会静默放行、起一个无人守的线程。

---

## 二、「看起来成功、其实没做」

`backend-api.md` §2 的契约是「失败必须 `ok:False` + 可读 `error`」。三处违反：

| 位置 | 旧行为 | 新行为 |
|---|---|---|
| `do_open_folder` | 路径不存在也 `ok:True` → 用户点「打开」**没反应** | 空路径 / 目录不存在 / 打开失败 **三种都 `ok:False`** + 具体原因 |
| `do_toggle_scan` | `start()` 内部框选被取消后仍 `ok:True` | 检查 `controller.is_running`，未启动则 `{"ok": False, "cancelled": True, "error": "未选择区域，已取消启动"}` |
| `do_clear_result` | 空实现，直接 `ok:True` | 真的清空后端持有的会话状态 |

### 2.1 一条修正：`do_remove_local_model` 本来就是对的

架构评审报告把它列为「假成功」，实际查代码**它已经正确返回 `ok:False`**：

```python
ok = mm.remove_model(mid, delete_file=False)
if not ok:
    return {"ok": False, "error": "删除失败：模型文件可能仍被占用，请先禁用模型后重试"}
```

**没有改它**，只补了一条守门测试锁住现状（别退化）。评审结论也需要核对，不能照单全收。

### 2.2 `do_toggle_scan` 这条当前**对用户无可见影响**

前端是 fire-and-forget：

```js
} else if (act === "toggle") {
  A.bridge.call("toggle_scan", { mode: mode });   // ← 不看返回值
}
```

所以改前改后用户感受一样。这条的价值是**让 API 契约诚实**（任何检查 `ok` 的
调用方——包括未来的代码和测试——能拿到真实结果），而不是体验改进。
**如实记录，不夸大。**

---

## 三、守门测试与反向验证

`tests/test_oneshot_race.py`（18 项）+ `tools/reverse_check_oneshot_race.py`（5 项，全 PASS）。

覆盖：守卫可注入、`_claim/_release/_run` 三个辅助函数转交守卫、func1/func2 占位早于起线程、
`finally` 里释放、被占用时返回 `busy`、**不得裸 `threading.Thread`**、
三处 `ok:False`、`do_clear_result` 非空实现、`do_remove_local_model` 不退化。

G（2026-12-23）新增 6 项**行为**测试（`OneShotGuardBehaviorTest`）：占位互斥、
模式独立、未登记模式拒绝、`spawn` 可注入、8 线程并发只 1 个成功、api 薄壳真的转交。
反向验证 `rev_G.py` 2 点 CAUGHT（去掉锁重开竞态窗口 / api 不再转交守卫）。

### 3.1 两个测试写法坑（第 12、13 次）

**坑 1：`ast.unparse` 会规范化引号**
断言写 `code.count('"ok": False')` 全部失败——`ast.unparse` 输出是单引号
`'ok': False`。改用 `code.count("'ok': False")`。

**坑 2：用行数判断"函数是不是空实现"会失真**
`test_clear_result_does_something` 最初写 `len(code.splitlines()) > 2`。
回退成空实现后，**文档字符串还在**，函数仍有 3 行 → 测试照样通过（反向验证抓到）。
改为**剔除 docstring 后数真实语句**：

```python
body = [n for n in node.body
        if not (isinstance(n, ast.Expr)
                and isinstance(n.value, ast.Constant)
                and isinstance(n.value.value, str))]
self.assertGreater(len(body), 1, ...)
```

> 累计第 13 次踩「验证代码结构用文本/行数判断」的坑。
> **行数、符号名、字符串匹配都不可靠；要判断"有没有做事"，必须看 AST 的语句节点。**

---

## 四、本批之后遗留项（2026-12-23 复核：已清零）

> 2026-12-23 复核：以下条目均已落地或有意保留，见各条括号内 KB 编号与文件:行号。

| 项 | 状态 |
|---|---|
| 设置页切页签重建 1~7 个 pane + 订阅累积 | 已修（KB-PERF-034，`qt_web/web/js/pages/settings.js:1370,1392-1398,1478-1480`） |
| `groupRows` 排序里反复 `getBoundingClientRect` | 已修（KB-PERF-028，`qt_web/web/js/router.js:60-66`） |
| CSS 模糊层 / `no-frost` 覆盖不全 / `.talk-btn` 死规则 | 已修（KB-PERF-037，`tokens.css:205`、`pages.css:11`、`panels.css:147-148`、`light-overrides.css:43`） |
| `_pushed` 无界增长 + 2 条死信推送（`running` / `regions`） | 已修（KB-PERF-027，`qt_web/api.py:59-60,1418-1435`） |
| 前端重复实现约 120~150 行（toast/alert、状态文字设置器 ×4 等） | 部分已修，剩余（`<option>` 构建 4 处）有意不做（KB-PERF-030，`refactor-batch.md` §七） |
| 语音 worker 100 Hz 空转 + 每 5 秒两次 `reload_config` | 已修（KB-PERF-032/035，`qt_web/voice_worker.py:100-104,112-153,239-240`；活动期 100 Hz 有意保留） |
| 主线程 `join` / `waitForFinished` 最长 1.5 s | 扫描线程 join 已 1.5→0.5 s（KB-PERF-036，`controllers/scan_mode_controller.py:272,314`）；`qt_web/voice_session.py:89` 的 `waitForFinished(1500)` 有意保留 |
| `ocr_engine` 的 CPU 线程上限条件写反（`!=` 应为 `==`） | 已修（KB-PERF-026，`core/ocr_engine.py:140`） |
| `history_manager` 用 NumPy 做假向量化 | 已修（KB-PERF-029，`core/history_manager.py:5-24`） |
| `device_manager` 在调用线程跑 `nvidia-smi` | 主线程路径已绕开（KB-PERF-031，`qt_web/api.py:115-134,1250-1264`，`core/device_manager.py:278-295`） |

---

## 五、变更记录

- 2026-11-17 新增本节（KB-PERF-025 实施记录）。
- 2026-12-23 更新 §1.2：占位逻辑抽为 `qt_web/one_shot.py::OneShotGuard`，
  执行器可注入；§3 补 G 的 6 项行为测试与 `rev_G.py` 反向验证结果（KB-PERF-044 G）。
- 2026-12-23 复核并标注遗留项状态（见正文各表）。
