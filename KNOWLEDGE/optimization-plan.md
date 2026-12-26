# 架构优化方案：小减法 / 延迟 / 域建模（KB-PERF-044）

> 日期：2026-12-23。状态：**方案待实施**（只出方案时未改任何源文件）。
> 方法：matt 的 `improve-codebase-architecture` + `codebase-design`（深模块 / 接缝 /
> 可测试性 / 接口宽度 / 行为归属）；poteto 原则见 §1。
> 只读实测基线见 **KB-PERF-043**（`performance.md` §15）。
> 实施状态在 §10「实施记录」逐条更新，条目本身不重排。

---

## 0. 怎么用这份文档

- 每条包含：**证据**（`文件:行号` 或实测数据）、**判断**（matt 词汇）、
  **动作**、**守门测试**、**反向验证**。没有证据的推测一律标「待验证」。
- 反向验证纪律：**串行**执行，不与测试套件并行（KB-GOT-018）；
  脚本用 `try/finally` 还原源文件（KB-GOT-015）；先清 `__pycache__`（KB-GOT-013）。
- 改任何 JS/CSS 后，`qt_web/web/index.html` 里 **24 处** `?v=` 一起 bump
  （当前 `?v=20261118g`，KB-WEB-007）；本方案大部分条目不动前端。
- 分层：`core/` 与 `controllers/` 不感知界面，界面适配只在 `qt_web/`；
  `core/` 只做最小兼容改动。
- 行号为 2026-12-23 方案定稿时；实施后若漂移，以函数名为准。

---

## 1. 本轮点名的 poteto 原则（只引用读过叶子 `SKILL.md` 的两条）

- **principle-subtract-before-you-add**：能删就先删、能合并就合并，不靠新增守卫/
  新增层解决问题。→ 决定了 B/C、删基类 `_on_text`，以及启动/关闭项「先砍无效等待、
  再并行化」。
- **principle-model-the-domain**：把领域编码进唯一的数据结构/清单，不靠散落分支和
  重复布尔表达。→ 决定了 D（模式清单唯一来源）、F（`queue_mode` 默认值收口）、
  E（朗读开关收口）、A（翻译成败结构化）。

---

## 2. 方案总览（推荐排序）

> 排序原则：**零行为变化的小减法先做** → 再做**用户可感知的 bug/收益** →
> 大重构放后面 → 明确不做。

| 序 | 条目 | 类型 | 风险 | 归属层 | 状态 |
| --- | --- | --- | --- | --- | --- |
| 1 | **B** 删死代码 `build_prompt` | 小减法 | 极低 | `controllers/` | 已完成 |
| 2 | **C** 删 `qt_ui/bridge.py` 翻译落地死路径 | 小减法 | 低 | `qt_ui/` | 已完成 |
| 3 | **X** 删基类 `_on_text` + 同步改测试 | 小减法 | 低 | `controllers/` + `tests/` | 已完成 |
| 4 | **F** 修 `queue_mode` 默认不一致 | 行为修正 | 低 | `qt_web/` | 已完成 |
| 5 | **A** 翻译成败可判别结构（替换 `("", mode)` 占位） | 接口收窄 | 中 | `controllers/` | 已完成 |
| 6 | **S** 启动延迟：把同步等待/提前实例化挪出关键路径 | 性能 | 中 | `qt_web/`（+`core/` 最小兼容） | 已完成（S1–S5） |
| 7 | **Q** 关闭延迟：收敛串行 join 上界 | 性能/稳定性 | 中 | `qt_web/` + `controllers/` | 已完成（Q1–Q5，含 Q4b） |
| 8 | **D** 模式清单唯一来源 | 域建模 | 中 | `controllers/modes.py` + `qt_web/modes.py` | 已完成 |
| 9 | **E** 朗读开关收口 | 域建模 | 中 | `controllers/` + `qt_web/` | 已完成 |
| 10 | **G** 一次性识别守卫可注入 | 可测试性 | 中 | `qt_web/one_shot.py` | 已完成 |
| — | **H** `qt_web/api.py` 深度 | 不做 | — | — | 不做 |

---

## 3. 小减法（B / C / X）——principle-subtract-before-you-add

### B. 删 `TranslationManager.build_prompt` ✅ 已完成（2026-12-23）

- **证据**：`controllers/translation_manager.py:374` 定义 `build_prompt(self, text,
  source_lang, target_lang)`；全仓 grep 无调用方（提示词由
  `core/translation_service.py` 的后端模板负责，见 KB-TR-002）。
- **判断（matt）**：**接口宽度**过剩——模块对外暴露了一个没人用的入口；
  早期「自己拼提示词」方案的遗留。
- **动作**：删除该函数（连同不再使用的 import/常量一并清掉，若没有就只删函数）。
  → 实际删了函数 + `from core.language_utils import language_display_name,
  normalize_lang`（仅此处使用）；`List/Optional/Tuple` 仍在用，保留。
- **守门测试**：源码断言 `assertNotIn('def build_prompt', src)`。
  → 落在 `tests/test_no_duplicate_impl.py::TestTranslationManagerNoDeadPrompt`。
- **反向验证**：把函数加回去，守门测试必须失败（串行执行）。→ **已通过**
  （输出 `REVERSE-VERIFY: CAUGHT`，`restored: True`）。

### C. 删 `qt_ui/bridge.py` 翻译落地死路径 ✅ 已完成（2026-12-23）

- **证据**：`qt_web/main.py:520-523` 注释明确「翻译结果不经控制器回调，而是走
  TranslationManager 的队列（`main.py` 下方 `drain_results` →
  `api.push_translate_result`）……TranslationController 没有 `on_result`」；
  `qt_ui/bridge.py` 里 `emit_result`（`:51`）的翻译分支无人走，`translate_output_text`
  是旧路径残留（它是**控件属性名**，不是方法）。
- **判断（matt）**：**行为归属**错位——翻译结果的所有权在 `TranslationManager`，
  bridge 里那份是过期副本；删掉后接缝只剩一条。
- **动作**：删除翻译结果落地死路径（保留 `emit_result` 在其它模式仍走的路径）：
  - `_TRANSLATION_TARGETS` 类属性（原 `:116-122`）
  - `handle_translation_results`（原 `:209-220`）
  - `_display_translation_result`（原 `:222-245`）
  - `_show_manual_result`（原 `:247-249`）
  - `_should_read_aloud`（原 `:251-254`）
  - `_append_result`（原 `:256+`）
  - 随之无人使用的 `self.tts` / `self._get_widget` 两个构造参数 → 构造函数收窄为
    `__init__(self, config, translation_manager, parent=None)`；
    调用方 `qt_web/main.py:385` 与占位方法 `_get_noop_widget` 同步删掉；
  - 顶部 `from controllers.translation_manager import STALE_DROP_MODES` 删除。
- **守门测试**：保留现有「结果区仍能显示翻译」行为测试；跑
  `tests.test_func3_scan_stability` 等回归；加一条源码断言死路径入口已不在。
  → 落在 `tests/test_func3_scan_stability.py::TranslationDeliveryTest`：
  `test_bridge_has_no_dead_translation_landing`（5 个属性全部不得存在）、
  `test_stale_drop_modes_is_a_module_level_constant`（改为断言 bridge **不再**导入它）。
- **反向验证**：把死路径入口加回去，守门测试必须失败。→ **已通过**
  （`handle_translation_results` 与 `_should_read_aloud` 各注入一次，两次都
  `CAUGHT` 且还原成功）。

### X. 删基类 `ScanModeController._on_text` ✅ 已完成（2026-12-23）

- **证据**（已确认是死代码）：
  - `controllers/scan_mode_controller.py:242-268` 定义基类 `_on_text`；
  - 三个子类（func3 / manga / game）**全部覆盖** `_on_text`，且全仓无
    `super()._on_text(...)` 调用；
  - 基类实现在 func3 上调用会因 `self.history`（`:253`）抛 `AttributeError`
    ——它从来就跑不通；
  - 唯一钉着它的是 `tests/test_console_output.py:74-80`
    （`ScanResultOutputTest.test_scan_controller_prints_text_not_summary`，
    用 `_function_body('controllers/scan_mode_controller.py', '_on_text')` 断言
    「扫描结果」）。同文件 `:82-89` 的 `test_func3_prints_scan_result` 已覆盖真正
    生效的 func3 `_speak`。
- **判断（matt）**：**减法** + **行为归属**——基类不该拥有没人走、且对本类不成立
  的行为。
- **动作**：删基类 `_on_text`；把 `test_scan_controller_prints_text_not_summary`
  改为针对真正生效的子类实现。→ 基类现为 244 行处的注释说明「`_on_text` 必须由
  子类实现」；`_scan_loop` 直接 `self._on_text(...)`，子类漏实现会立刻
  `AttributeError` 而不是悄悄走错默认逻辑。
- **守门测试**：`tests/test_console_output.py` 全部通过；
  加源码断言基类不再定义 `_on_text`（或断言 `_on_text` 只在子类出现）。
  → 新增 4 条：`test_base_class_has_no_default_on_text`、
  `test_every_scan_mode_implements_on_text`、
  `test_scan_result_is_printed_somewhere_alive`、
  `test_no_dead_on_text_prints_text`；原 `test_func3_*` / `test_game_mode_*` 四条保留。
- **反向验证**：临时把基类 `_on_text` 加回去，守门测试必须失败；还原（`try/finally`）。
  → **已通过**（`ScanResultOutputTest` 8 项中 2 项变红，还原成功）。

---

## 4. F. `queue_mode` 默认不一致 ✅ 已完成（2026-12-23）

- **证据**：
  - `defaults.yaml:17-18`：`func1_queue_mode: false`、`func2_queue_mode: true`；
  - `qt_web/api.py:817`（原）：`default=(mode=='func2')`（与 `defaults.yaml` 一致）；
  - `qt_web/main.py:400-402`（原）：两处都 `default=True`（**func1 默认错**）；
  - `qt_web/main.py:578-579`（原）：`queue_mode()` 缺失时兜底 `True`（与 func1 默认也矛盾）。
  - 影响面：`config.yaml:17-18` 已写这两个键，所以只在「用户配置里没有该键」时显形
    ——启动后 func1 是「排队」，设置页保存一次变成「打断」，同一个键读出两个值。
- **判断（matt）**：**域建模**——同一配置键两处默认 = 规则散落；应归口到唯一来源。
- **动作**：把默认值收口到 `qt_web/api.py::queue_mode_default(mode)`，它读
  `core/config_manager.load_defaults()`（`defaults.yaml` 是唯一来源，
  该模块本来就已 `from core.config_manager import load_defaults`）；
  - 新增 `QUEUE_MODES = ("func1", "func2")`（`MODES` 之后）；
  - `qt_web/main.py:398-404` 初始化改为
    `default=api_module.queue_mode_default(m)`、`for m in api_module.QUEUE_MODES`；
  - `qt_web/main.py:575-577` `queue_mode()` 兜底改为 `api_module.queue_mode_default(mode)`；
  - `qt_web/api.py::_apply_current` 改为 `default=queue_mode_default(mode)`、
    `for mode in QUEUE_MODES`。
  - **与方案原文的偏差**：原文想「与 D 的 `controllers/modes.py` 共用同一份默认值」，
    但 D 尚未实施且 `api.py` 是唯一同时被 `main.py` 与自身引用的模块
    （`main.py` 已 `import api as api_module`，反向 import 会成环）。等 D 建
    `controllers/modes.py` 时，把 `QUEUE_MODES` 与默认值表迁过去即可，
    不新增第二份默认值。
- **守门测试**：`tests/test_backend_refactor.py::QueueModeDefaultTest`（4 项）：
  - `test_defaults_come_from_yaml`：每个 `QUEUE_MODES` 成员的默认值与
    `defaults.yaml["tts"][f"{mode}_queue_mode"]` 相等（行为层）；
  - `test_shipped_defaults`：锁产品意图 `func1=False`、`func2=True`；
  - `test_main_init_reads_default_table`：切出 `self._queue_mode = {` 到
    `for m in api_module.QUEUE_MODES` 这一段，断言含 `queue_mode_default`、
    不含 `default=True`；
  - `test_apply_current_reads_default_table`：切出 `self.win._queue_mode = {` 到
    `for mode in QUEUE_MODES`，断言含 `queue_mode_default`、不含 `default=(mode`。
  > 为什么不用「源码里搜字面量」这种写法：第一次就是这么写的，注入
  > `f"{m}_queue_mode", default=True` 能绕过字符串断言，而 `main.py:577`
  > 的兜底里也有 `queue_mode_default`，`assertIn` 同样会误判。改成
  > **切出那一小段初始化代码再断言**才真正指向行为。
- **反向验证**：`api.py` 注入 `default=(mode=='func2')`、`main.py` 注入
  `default=True`（串行、`try/finally` 还原）→ 两次都
  `REVERSE-VERIFY ... CAUGHT (as expected)`，`restored ... identical=True`。

---

## 5. A. 翻译成败可判别结构 ✅ 已完成（2026-12-23）

- **证据（实施前）**：`controllers/translation_manager.py` 的 `drain_results()`
  返回 `List[Tuple[str, str]]`；手动翻译失败用 `("", mode)` 占位；调用方
  （`qt_web/main.py` → `api.push_translate_result`）只能靠「空串」猜失败。
- **判断（matt）**：**模块接缝**信息不足——返回值意图是「结果 + 模式」，却把
  「失败」硬编码成空串，**接口宽度**被迫让调用方做字符串哨兵判断。
- **最终形状**：模块级 `TranslationResult(NamedTuple)`（`controllers/translation_manager.py:27`），
  四字段 `text, mode, ok=True, error=""`。不引入 dataclass（NamedTuple 够用、
  零运行时负担、仍是 tuple 的子类）。四个入队点全部改：
  - `_translate_and_queue` 成功分支 `TranslationResult(result, mode, ok=True)`（`:441`）；
  - `_report_manual_failure(mode, error="")` 入队 `ok=False` + 可显示的失败原因（`:407`）；
  - `reset_auto` 的下标取值 `result[1]` → `result.mode`；
  - `drain_results() -> List[TranslationResult]`。
- **消费端（`qt_web/main.py`）**：`_deliver_translation(outcome)` 取 `mode = outcome.mode`；
  手动分支 `push_translate_result(outcome.text or "", error=outcome.error)`；
  新增 `if not outcome.ok: return`——把「自动翻译失败不当译文念出来」显式化。
- **不新增 `ok` 形参**：`qt_web/api.py:1406` `push_translate_result(text, error="")`
  的 `ok=bool(text)` 在本链路与 `outcome.ok` 等价（成功只在 `if result:` 为真时入队，
  失败一律空文本），同一事实不两处存放。
- **前端不动**：`qt_web/web/js/pages/translate.js:104-110` 已在读 `msg.ok/text/error`，
  事件字段不变 → **无需 bump `?v=`**。
- **守门测试**：`TranslationManagerTest.test_manual_failure_is_explicit_not_inferred_from_empty_text`、
  `test_successful_translation_is_marked_ok`；`TranslationDeliveryTest.test_manual_failure_reaches_the_page_with_the_reason`、
  `test_failed_auto_result_is_not_spoken`。
- **反向验证**（`rev_A.py`，串行、`try/finally` 还原、清 `__pycache__`）：
  A1 手动失败退回 `("", mode)`、A2 成功分支退回元组、A3 去掉 `ok` 守卫、
  A4 失败原因不随译文送达——**四点全部 CAUGHT**，`restored identical=True`。
- **文档同步**：`KNOWLEDGE/console-output.md`（§4 示例 + §13 变更记录）、
  `KNOWLEDGE/translation.md`（§13）已同步为新形状。

---

## 6. S. 启动延迟（新增条目，KB-PERF-043 为基线）

**目标**：把 `WebMainWindow.__init__`（`qt_web/main.py:337-473`）里「同步等完成」
的事项移出启动关键路径，让窗口先立起来。

**证据（代码 + 实测）**：
1. `import qt_web.main` 全链 0.96 s，其中 `PySide6.QtWebEngineWidgets` 0.40 s
   （`main.py:20-24` 顶层导入）——Web 版必须用，记为**已知下界**，不动。
2. `main.py:378-382` 构造 `TranslationManager(config, app.tts_service,
   translation_service=app.translation_service)`——访问即**强制构造懒成员**
   （`controllers/app_controller.py:28` 的 13 个 `LAZY_MEMBERS`）；
   `TranslationService(cfg)` 又会 `_register_backends` 逐个 `import_module`
   四后端（`core/translation_service.py:87-101,116`，实测 0.089 s）。
3. `main.py:436-438` 调用 `HotkeyEngine.apply_hotkeys()` →
   `_install_hook()`（`qt_web/hotkey_engine.py:415-423`）起线程并
   `ready.wait(1.0)` **在主线程同步等钩子就绪**——最坏 1.0 s 直接堵住启动。
4. `qt_web/api.py:87` `_later(0, self._scan_model_folders)`——界面还没起来先扫模型
   目录；`:95` `_later(1500, _warm_devices_async)`、`:102`
   `_later(900, _refresh_input_devices_async)` 已有延后；`:92-94` 注释本身承认
   后台 import 会给主线程 +41 ms 干扰（KB-PERF-031）。
5. 串行次序：`main.py:407-424` 才 `_ensure_qwebchannel_js()` +
   `QWebEngineView` + `view.load(index.html)`，之前把后端全建完（`:363-424`），
   **view 的加载被排在所有同步后端构造之后**。

**方案（按收益/风险排序，优先落 `qt_web/`）**：
- **S1（最高收益、低风险）** ✅ 已完成（2026-12-23）：`main.py:363-382` 不再提前触碰
  `app.tts_service` / `app.translation_service`——`TranslationManager` 改成
  **惰性工厂解析**（`translation_service_factory`），启动期只存工厂不构造；
  守住 `AppController` 的懒构造（KB-PERF-003）。实测 `window_init_ms`
  1196 → 643~735 ms（performance.md §15.4）。
- **S2** ✅ 已完成（2026-12-23）：`HotkeyEngine.HOOK_READY_TIMEOUT = 0.1`（类属性），
  `_install_hook` 改 `ready.wait(self.HOOK_READY_TIMEOUT)`。实测（新脚本
  `tools/measure_close_path.py`，真实 Win32 钩子）钩子就绪后 `wait(1.0)` 仍耗满
  1000~1011 ms，说明原 1.0 s 等待是白等；改为 0.1 s 后最坏只等 100 ms。守门在
  `tests/test_hotkey_topmost.py::HotkeyEngineSourceTest.test_install_hook_wait_is_short`。
- **S3** ✅ 已完成（2026-12-23）：`WebApi.__init__` 的模型目录首扫从
  `_later(0,…)` 改为 `_later(800,…)`，不在事件循环第一轮就抢跑；用户立刻切到
  语音/设置页时 `NavBridge` 仍会同步触发一次扫描。守门在
  `tests/test_external_models.py::StartupModelCheckTest`（延迟下限断言）。
- **S4** ✅ 已完成（2026-12-23）：`core/translation_service.py` 构造期不再
  `_register_backends()` 全量导入四后端，改为只注册配置指定的后端；新增
  `ensure_backend(key)` 按需注册，`_ensure_model_loaded` / `_load_model` /
  `get_available_models` 在使用时触发。实测 `TranslationService()` 构造
  168.9 → 94.0 ms；`custom_openai` 后端首次仅按需导入（~122~134 ms）。
- **S5** ✅ 已完成（2026-12-23）：新增 `tools/measure_start_close.py`，测
  `import_main_ms` / `window_init_ms` / `show_ms` / `load_finished_ms` /
  `frontend_ready_ms` / `first_push_ms`（进程内 `T0` 起算）。实测启动总耗时
  （到前端就绪）**2.08~2.25 s**，其中 Chromium `loadFinished` 占大头
  （2.03~2.21 s）；结论写入 `performance.md` §15.6。

**取舍/约束**：
- 不改 `core/` 除非最小兼容；界面适配只在 `qt_web/`。
- 不缩短 `voice_session.py` 的 `waitForFinished(1500)`（KB `final-batch.md:75-76`：
  缩短会有两进程抢麦风险）。
- 无证据时保守延后（`KNOWLEDGE/device-warmup.md:122`）。

**守门测试 + 反向验证**：
- 守门：断言 `TranslationManager` 构造不再触发 `tts_service`/`translation_service`
  实例化（注入替身记录访问）；断言模型扫描不在 `__init__` 同步跑。
- 反向验证：把 `:380-381` 的提前访问加回去 / 把 `_later(0,…)` 挪回，测试必须失败。

---

## 7. Q. 关闭延迟（新增条目，KB-PERF-043 为基线）

**目标**：`_on_quit`（`qt_web/main.py:709-761`）当前是一串串行阻塞等待，最坏
上界约 **14.5 s**（不含 GGUF 卸载与 `config.save`），而结尾直接 `os._exit(0)`
——很多等待对「进程即将退出」没有意义。

**证据（行号，详见 performance.md §15.2）**：
- `main.py:716` `voice.close()` → `voice_session.py:325-326` → `_discard()`
  `:80-96` 的 `p.waitForFinished(1500)`（**保留**）。
- `main.py:732` `hotkey_engine.stop()` → `hotkey_engine.py:400-411` +
  `_stop_hook` `:469-485`：`for 20 次: join(0.1)` 最坏 **2.0 s** +
  `_dispatch_thread.join(0.5)`。
- `main.py:747` `translation_manager.stop_worker()` →
  `translation_manager.py:229-237` `join(timeout=2.0)`。
- `main.py:751` `app.shutdown()` → `app_controller.py:271-294`：`stop_all()` →
  三个扫描线程各 `_wait_for_thread_stop(timeout=2.0)` 最多 **6.0 s** →
  `tts.stop()` `core/tts.py:422-432` `join(1.5)` → `translation.stop()`
  `core/translation_service.py:470-481` 持 `_lock` 调 `unload()`。
- `main.py:755` `tray.stop()` → `system_tray.py:119-134` `icon.stop()` +
  `tray_thread.join(timeout=1.0)`。
- `main.py:758-761` `QApplication.quit()` 后 `os._exit(0)`；
  `tests/test_hotkey_topmost.py:402,526` 用 AST 钉着 `_on_quit` 结构（改关闭链
  要同步这两条测试）。

**方案（先砍无效等待，再并行化）**：
- **Q1** ✅ 已完成（2026-12-23）：`hotkey_engine._stop_hook` 的 20×`join(0.1)`
  收敛为 5×`join(0.1)`（0.5 s），保留 `UnhookWindowsHookEx`；依据 KB-PERF-036
  「超过 0.5 s 基本都是真卡住」。
- **Q2** ✅ 已完成（2026-12-23）：`app_controller.shutdown` 的三个扫描线程等待
  改为**共享 2.0 s 截止时间**（原各 2.0 s 串行，最坏 6.0 s）；`stop_all()` 已先
  发停止信号，后续用剩余预算 join。
- **Q3** ✅ 已完成（2026-12-23）：`_on_quit` 把 `_translation_timer.stop()` 提前到
  `config.save()` 之前（原在 `pause_hotkeys` 之后）；关闭期间不再被 120 ms 轮询
  拉起 `drain/deliver`。实测 `stop_worker()` 的 join 上限 2.0 s，归零需要后续
  并行化（见下）。
- **Q4** ✅ 已完成（2026-12-23）：`qt_web/main.py` 新增模块级
  `run_shutdown_steps(steps, budget=SHUTDOWN_PARALLEL_BUDGET=2.5)`，
  `_on_quit` 末段把 `translation_manager.stop_worker`（join ≤2.0 s）、
  `app.shutdown`（扫描线程共享 2.0 s + `tts.stop` ≤1.5 s）、`tray.stop`
  （join ≤1.0 s）三步并行等待；串行最坏约 6.5 s → 主线程最多等 2.5 s。
  `config.save()` 保留在阻塞等待之前，`UnhookWindowsHookEx` 保留。守门：
  `tests/test_hotkey_topmost.py::MainWindowHotkeyWiringTest.test_quit_parallelizes_slow_stops`
  + `ShutdownParallelStepsTest`（3 项行为断言）；反向验证 2 点 `CAUGHT`。
- **Q4b** ✅ 已完成（2026-12-23，Q5 实测后追加）：`translation_manager.stop_worker`
  光置 `_worker_running=False` 时，工作线程要等 `get(timeout=1.0)` 轮询到期才退出
  ——实测关闭链里这一步占 **848~884 ms**。改为投模块级哨兵 `_WORKER_STOP`
  立刻唤醒，`_worker` 读到哨兵即退出，`_drop_worker_stops()` 清掉未被消费的哨兵
  （防止下次 `start_worker` 立刻被打死）。守门：
  `tests/test_backend_refactor.py::WorkerStopWakeupTest`（2 项）；反向 CAUGHT。
  实测 `_on_quit` 墙钟 **861/897 → 124/32.5 ms**，`stop_worker` **848 → 1.3 ms**。
- **Q5** ✅ 已完成（2026-12-23）：新增 `tools/measure_start_close.py`（真实窗口，
  父进程串行跑子进程、每次结束按字节还原 `config.yaml`）。实测（2 次）：
  启动 `window_init_ms` 630~730、`load_finished_ms` 2028~2206、
  `frontend_ready_ms` 2082~2249、首个 `_push` 1570~1729；关闭墙钟
  861/897 ms → Q4b 后 **124/32.5 ms**。原始数据 `.cache/start_close_measure.json`，
  结论写入 `performance.md` §15.6。

**取舍/约束**：
- 绝不动 `voice_session` 的 1500。
- `tests/test_hotkey_topmost.py:402,526` 的 AST 断言随 `_on_quit` 改动同步更新，
  并做反向验证。
- 分层：`app_controller.shutdown`/`stop_worker` 属 `controllers/`，改动保持不感知
  界面。

**守门测试 + 反向验证**：
- 守门：用替身把各步 join 耗时记录成列表，断言最坏串行上界 ≤ 目标（如 ≤ 3 s）；
  断言 `config.save()` 仍在首位、`UnhookWindowsHookEx` 仍被调用。
- 反向验证：把 20×join 或 6 s 串行等待恢复，测试必须失败。

---

## 8. 待拍板两项（已按默认实现落地）

1. **D 的表拆法** → 采纳推荐拆法：`controllers/modes.py` 纯数据（模式名、两张
   属性映射、队列/一次性识别清单、`queue_mode_default`）+ `qt_web/modes.py`
   界面绑定（`enabled_map` / `queue_mode_map` 从 config 读开关）。
   `qt_web/api.py` 与 `qt_web/main.py` 只保留同名导入，历史调用路径不变。
2. **E 是否给扫描模式加朗读开关** → 本轮**不加**。三个扫描控制器改为统一走
   `BaseController._speak`，但 `READ_SWITCH_SECTION = None` = 始终朗读，
   行为与改动前一致；产品开关留成表里的一行（`controllers/modes.py` 没有扫描
   朗读键，`defaults.yaml` 也没加键）。
   附带发现：`Func3Controller` 原本自己有个 `_speak`（去重 + 打印 + 朗读），
   与基类新出口同名，已改名 `_speak_confirmed`，避免覆盖与递归。

---

## 9. 落地顺序

1. **B → C → X → F**：四个小减法，零/低行为变化，各自补守门 + 反向验证。
2. **S5 / Q5 测量脚本**：先有启动/关闭基线，再动 S1–S4、Q1–Q4。
3. **A**：接口改形状，集中一步。
4. **S1–S4 / Q1–Q4**：按测量结果做，先 `qt_web/`，`core/` 最小兼容。
5. **D / E**：按 §8 拍板/默认实现。
6. **G**：一次性识别守卫注入化（可测试性）。
7. **H 不做**。

---

## 10. 实施记录

| 日期 | 条目 | 结果 | 验证 |
| --- | --- | --- | --- |
| 2026-12-23 | — | 方案定稿 + 只读基线（KB-PERF-043） | 未改源文件 |
| 2026-12-23 | **B** 删 `build_prompt` | 函数 + 两条死 import 已删 | `test_no_duplicate_impl` 通过；反向验证 CAUGHT |
| 2026-12-23 | **C** 删 bridge 翻译落地死路径 | 6 个死属性 + 构造参数收窄 | `test_func3_scan_stability` 通过；2 次反向验证 CAUGHT |
| 2026-12-23 | **X** 删基类 `_on_text` | 基类实现删除，测试改写为 8 项 | 全量 608 项通过；反向验证 CAUGHT |
| 2026-12-23 | **F** `queue_mode` 默认收口 | `queue_mode_default()` 读 `defaults.yaml`，两入口同源 | `QueueModeDefaultTest` 4 项通过；2 次反向验证 CAUGHT |
| 2026-12-23 | **A** 翻译结果结构化 | `TranslationResult(NamedTuple)` 四字段替换 `("", mode)` 占位；消费端 + 2 组守门测试 | `test_func3_scan_stability` 32 项通过；`rev_A.py` 4 点全 CAUGHT |
| 2026-12-23 | **S1** 启动去提前构造 | `TranslationManager` 惰性工厂，`main.py` 不再碰 `app.tts_service` / `app.translation_service` | `window_init_ms` 1196→643~735；`LazyTranslationServiceTest` 4 项；2 次反向 CAUGHT |
| 2026-12-23 | **S3** 模型首扫延后 | `_later(0,…)` → `_later(800,…)` | `StartupModelCheckTest` 加延迟下限；反向 CAUGHT |
| 2026-12-23 | **Q1** 钩子等待收敛 | `_stop_hook` 20×0.1 → 5×0.1 | `HotkeyEngineSourceTest` 加范围断言；反向 CAUGHT |
| 2026-12-23 | **Q2** 扫描线程共享预算 | 3×2.0 s 串行 → 共享 2.0 s 截止 | `ShutdownBudgetTest`；反向 CAUGHT |
| 2026-12-23 | **S2** 钩子就绪等待收敛 | `ready.wait(1.0)` → `HOOK_READY_TIMEOUT=0.1` | `test_install_hook_wait_is_short`；反向 CAUGHT |
| 2026-12-23 | **S4** 翻译后端按需注册 | 构造期只注册配置后端，`ensure_backend` 按需 | `OnDemandBackendRegistrationTest` 4 项；反向 CAUGHT |
| 2026-12-23 | **Q3** 关闭先停翻译轮询 | `_translation_timer.stop()` 提到 `config.save()` 前 | `MainWindowHotkeyWiringTest` 新守门；反向 CAUGHT |
| 2026-12-23 | **Q4** 关闭慢收尾并行化 | `run_shutdown_steps` 并行 `stop_worker`/`app.shutdown`/`tray.stop`，预算 2.5 s | `test_quit_parallelizes_slow_stops` + `ShutdownParallelStepsTest` 3 项；反向 2 点 CAUGHT |
| 2026-12-23 | **Q5/S5** 启动关闭基线 | 新增 `tools/measure_start_close.py`；启动到前端就绪 2.08~2.25 s，关闭 861/897 ms | 真实窗口 2 次采样；`config.yaml` 字节还原 True |
| 2026-12-23 | **Q4b** 停止哨兵唤醒 worker | `_WORKER_STOP` 唤醒 `get(timeout=1.0)`；`_drop_worker_stops` 防残留 | `WorkerStopWakeupTest` 2 项；反向 CAUGHT；`stop_worker` 848→1.3 ms |
| 2026-12-23 | **D** 模式清单唯一来源 | 新建 `controllers/modes.py`（纯数据）+ `qt_web/modes.py`（`enabled_map` / `queue_mode_map`）；`api.py` / `main.py` / `app_controller.py` 改为导入 | `tests/test_mode_table.py` 12 项；`rev_D.py` 2 点 CAUGHT；`QueueModeDefaultTest` 4 项改写后仍绿 |
| 2026-12-23 | **E** 朗读开关收口 | `BaseController._speak` 成唯一朗读出口；`READ_SWITCH_SECTION` 声明开关位置（扫描模式 `None`）；`Func3Controller._speak` → `_speak_confirmed` | `ReadSwitchTest` 7 项 + `test_console_output` 改写；`rev_E.py` 2 点 CAUGHT |
| 2026-12-23 | **G** 一次性识别守卫注入 | 新建 `qt_web/one_shot.py::OneShotGuard`（`claim`/`release`/`spawn`，带锁）；`WebApi(win, one_shot_guard=None)` 可注入 | `one_shot_race` 新增 6 项行为测试；`rev_G.py` 2 点 CAUGHT；全量 659 项 OK |
