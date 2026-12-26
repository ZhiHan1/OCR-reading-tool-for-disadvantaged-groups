# 架构与调用链（ARC）

> 域编号：`KB-ARC-*`。所有路径相对项目根目录。

## 1. 一句话

桌面应用 = **本地 Web 页面（前端）** + **PySide6 壳层（Qt）** + **Python 后端服务（core）**。
前端只负责展示与交互，所有能力通过与 Python 之间唯一的 QWebChannel 通道取得。

```
QWebEngineView 渲染 qt_web/web/index.html
        │  QWebChannel 注入对象 "api" 与 "nav"
        ▼
qt_web/api.py  WebApi.request(action, payloadJson, cb)
        │  动作名 → "_dispatch" → do_<action>(payload)
        │  WebApi.do_* → AppActions.<action> → controllers/*
        ▼
controllers/app_actions.py  AppActions（54 个动作 + snapshot，UI 无关 host 协议）
        │
        ▼
controllers/app_controller.py  AppController 的 13 个 @property（懒构造）
        │
        ▼
controllers/* 控制器（func1/2/3 · manga · game · translation · voice）
        │
        ▼
core/* 服务（ocr · asr · tts · translation · model_manager · config …）
        │
        ▼
系统与模型：onnxruntime / RapidOCR、funasr、SAPI+edge-tts、llama.cpp、Win32 API
```

## 2. 分层总览（KB-ARC-001）

| 层 | 位置 | 职责 | 允许依赖 |
| --- | --- | --- | --- |
| 表现层 | `qt_web/web/` | 页面渲染、动画、交互 | 只能经 `bridge` 调后端 |
| 壳层 | `qt_web/main.py`、`qt_web/api.py`、`qt_web/voice_*` | 窗口、通道、API 面、语音子进程 | 可依赖下层 |
| 编排层 | `controllers/` | 把一个业务流程串起来（框选→识别→显示→朗读→翻译） | 依赖 core |
| 内核层 | `core/` | 单一能力，尽量不依赖 UI | 依赖 utils + 第三方 |
| 原生控件 | `qt_ui/` | 选区器、结果路由（**只剩 3 个模块**） | 不依赖 qt_web |
| 工具层 | `utils/` | 路径、截图、热键、线程限制、托盘 | 不依赖上层 |

**约束**：`core/` 不得 import `qt_ui/` 或 `qt_web/`；`qt_ui/` 不得 import `qt_web/`。
自 2026-12-23 P1 起，界面动作已分层：`WebApi.do_* → AppActions.<action> → controllers/*`；
动作实现在 `controllers/app_actions.py`（不导入 Qt，只经 host 协议触达界面），`qt_web/api.py` 只保留转发薄壳与 WebChannel 适配。
新 UI 走同一套动作：`QML → api.call(action, payload) → QmlBridge → AppActions.<action>`；
两套 UI 的导入边界由 `tests/test_ui_isolation.py` 守（`qt_qml` 不 import WebEngine/WebChannel，`qt_web` 不 import QtQml/QtQuick）。
历史遗留的 tkinter 界面（原 `legacy/`，8145 行）**已于 2026-11-05 整体删除**；
`ScreenshotService` 的选区实现现在只能由调用方注入（Web/Qt 入口都注入
`QtSelectorAdapter`），未注入时提示并返回 `None`，不再有任何 tkinter 回退。

## 3. 目录职责对照表（KB-ARC-002）

| 目录 | 文件数 | 关键文件 |
| --- | --- | --- |
| `core/` | 26 | `ocr_engine` `asr_service` `tts`（真实实现）`tts_service`（兼容层）`translation_service` `model_manager` `config_manager` `deduplication_service` `history_manager` `hotwords` `screenshot_service` `device_manager` `audio_capture` |
| `controllers/` | 13 | `app_controller`（13 个懒构造属性）`app_actions`（UI 无关动作层：54 动作 + `snapshot()`，host 协议）`base_controller`（所有控制器的根骨架）`func1_controller` `func2_controller` `func3_controller` `manga_controller` `game_mode_controller` `scan_mode_controller`（继承 `base_controller`）`translation_manager`（翻译队列）`translation_controller`（只切后端）`voice_input_controller` `modes`（模式清单唯一来源，纯数据） |
| `qt_web/` | 20 py + web | `main.py` `api.py` `modes`（界面侧开关字典）`one_shot`（一次性识别守卫）`bootstrap` `hotkeys` `hotkey_engine` `power_monitor`（电源事件）`window_topmost` `voice_session` `voice_worker` `voice_pipeline` `voice_modes` `cursor_input` `tts_export` `asr_models` `release_check_common` + 两个 `release_*_check` |
| `qt_qml/` | 5 py + qml | 新 Win11 Fluent UI：`main.py`（QML 窗口 + `SystemBridge`/DWM Mica）、`bridge.py`（`QmlBridge`：`state`/`call`/`event` + host 协议）、`shell.py`（`QmlWindowShell`：真实后端接线 + 休眠唤醒电源过滤器/悬浮窗置顶守卫/托盘生命周期，704 行）、`release_gui_check.py`（冻结发布版自检）、`qml/**` 8,946 行（27 个文件：`Theme` `Main` `HomePage` `ThemePage` `TranslatePage` `TtsPage` `VoicePage` `AboutPage` `VoiceFloat` `SettingsFuncTab` `SettingsVoiceTab` `SettingsHotkeyTab` `SettingsTransTab` `SettingsRecogTab` `SettingsHotwordTab` `FuncCard` `NavItem` `Btn` `IconBtn` `ThemeModeCard` `SectionHead` `SettingSwitch` `SettingNumber`；P3a 2026-12-23 迁入翻译/文字转语音/关于三页，P3b 迁入语音输入页与置顶悬浮麦克风，P3c-1 迁入设置的功能/语音/按键三页签，P3c-2a 迁入设置的翻译/识别两页签，P3c-2b 迁入个人词库页签——7 个设置页签全部迁完） |
| `qt_ui/` | 3（+`__init__`） | `selector` `selector_adapter` `bridge`（旧的 `settings_panel` / `theme` / `widgets` 共 1409 行已于 2026-11-05 删除） |
| `utils/` | 5 | `paths` `screenshot` `env_limits` `system_tray` `model_discovery`（`hotkey` 已于 2026-11-15 删除，改由 `qt_web/hotkeys.py` 负责） |
| `tests/` | 11 | `test_selector` `test_backend_refactor` `test_external_models` `test_package_size` `test_sleep_resume` `test_no_duplicate_impl` `test_asr_quality` `test_hotwords` `test_hotword_learning` `test_audio_devices` `test_clean_text` |
| `tools/` | 25 | `smoke_gui` `mem_report` `verify_web_release` `verify_qml_release` `release_verify_common` `model_audit` `model_dirs` `stage_*` `sync_external_models` `stage_external_models` `download_asr_models` `quantize_gguf` `trim_punc_vocab` |

### 3.1 控制器继承关系（2026-11-15 起）

```
BaseController                    ← 回调骨架：_update_status / _show_result / _report_error
│                                  ← 朗读出口：_speak（E/KB-PERF-044，唯一）
│                                  ← 开关位置：READ_SWITCH_SECTION（recognition / None）
├── Func1Controller               ← 一次性朗读（框选）
├── Func2Controller               ← 一次性朗读（固定区域）
└── ScanModeController            ← 扫描类骨架：后台线程 / 去重 / 状态通知
    ├── Func3Controller
    ├── MangaController
    └── GameModeController
```

**朗读只有一个出口（E，2026-12-23）**：func1/func2 走 `_speak_or_translate`（委托
`_speak`），func3/漫画/游戏也走 `_speak`。过去三个扫描控制器各自
`if self._show_result(...): return` + `self.tts.speak(...)`，绕开
`_should_read()`，于是「朗读开关」只对手动模式生效。现在统一在 `_speak` 里判断
「翻译接管 → 不读 / 开关关闭 → 不读 / 否则读」，扫描模式的
`READ_SWITCH_SECTION = None` 表示没有开关（始终朗读，行为不变）。
`Func3Controller` 原有的 `_speak`（去重 + 打印 + 朗读）已改名 `_speak_confirmed`，
避免与基类出口同名覆盖。

**三个回调只在 `BaseController` 里实现一份**。历史上 `ScanModeController` 把
`_update_status` / `_show_result` / `_report_error` 又写了一遍（AST 完全一致），
2026-11-15 合并后改为继承。改动原因与反向验证见 KB-PERF-014（performance.md §14）。

⚠ `ScanModeController` 独有的只有 `_notify_state_changed`（运行状态变化），
别顺手删掉。守门测试 `tests/test_no_duplicate_impl.py` 用 AST 检查
「子类不得重新定义基类的那三个方法」，行为测试抓不到这种重复。

## 4. 一次点击的完整调用链（KB-ARC-003）

以首页「功能2 · 朗读」为例：

```
1. js/pages/home.js     按钮 click → A.bridge.call("func2_read", {})
2. js/core/bridge.js    api.request("func2_read", "{}", cb)   ← 20s 超时
3. qt_web/api.py        WebApi.request() → json.loads → _dispatch()
4. qt_web/api.py        do_func2_read(p) → actions.func2_read(p)   ← WebApi.do_* → AppActions.<action> → controllers/*
5. controllers/app_actions.py  AppActions.func2_read(p)
6. controllers/func2_controller.py  截当前选区 → ocr.recognize()
7. core/ocr_engine.py   RapidOCR 推理
8. 结果回调链：_show_result → on_result → SignalBridge.emit_result
9. qt_ui/bridge.py      QtResultRouter.route_result：复制 / 翻译判定 / 显示
10. qt_web/api.py       push_result / push_translate_result → event 信号
11. js/core/bridge.js   收到推送 → emit 事件 → 页面更新结果区
12. 若未启用翻译：core/tts.py TTSManager.add(text, dedup=False) 入队朗读
```

扫描类（功能3 / 漫画 / 游戏）的入口是 `do_toggle_scan`，它调
`AppController.stop_scan_modes(except_mode=...)` 保证同时只有一个扫描在跑，
再调控制器的 `start()`；`start()` 在无选区时先**同步框选**，这一环会从后台线程
跨回主线程（见 KB-SEL-002）。

## 5. 线程模型（KB-ARC-004）

| 执行体 | 拥有者 | 干什么 | 约束 |
| --- | --- | --- | --- |
| 主线程 | Qt | 窗口、QWebEngine、**一切 Qt 控件** | 耗时操作必须挪走 |
| 扫描线程 | `ScanModeController.worker_thread` | 截图 → 变化检测 → OCR → 回调 | 不能直接建 Qt 控件 |
| 翻译线程 | `TranslationManager._worker` | 队列化翻译 | 结果由 120ms QTimer 在主线程取出 |
| 语音子进程 | `VoiceSession` → `qt_web.voice_worker` | 麦克风采集 + VAD + ASR | 独立进程，闲置退出 |
| TTS 线程 | `TTSManager._worker` | 朗读队列 | 需 `pythoncom.CoInitialize()` |

**跨线程到主线程的两条通道**

1. Qt 信号：`SignalBridge` 声明 `Signal`，后台线程 emit，主线程自动排队执行。
2. 适配器：`QtSelectorAdapter` 用信号 + `threading.Event` 阻塞后台线程直到主线程完成框选。

> 曾经的反例：`SelectorBridge._do_select.emit()` 从主线程发出时是**直接调用**
> 而非排队，导致调用线程被自己阻塞。所以适配器对「已在主线程」的情况要单独走同步分支。

## 6. 启动流程与懒构造装配（KB-ARC-005）

```
qt_web/main.py::main()
  ├─ utils.env_limits.apply_runtime_limits()   ← 必须在 import 重依赖之前
  ├─ QApplication / 高 DPI 设置
  └─ WebMainWindow.__init__()
       ├─ AppController()                     ← 只建配置与锁，其它全部懒构造
       ├─ api_module._CURRENT_APP = app       ← 供 _mode_flags 读已构造控制器
       ├─ get_config()
       ├─ VoiceFloatWindow / VoiceSession / CursorInput
       ├─ TranslationManager(config, tts_service=None, translation_service=None,
       │                     translation_service_factory=...)   ← S1 惰性，不碰 TTS/翻译
       ├─ SignalBridge + QtResultRouter
       ├─ app.screenshot_service.selector = QtSelectorAdapter(...)
       ├─ _enabled / _queue_mode = qt_web/modes.py 从配置读入（清单来自 controllers/modes.py）
       ├─ QWebEngineView + WebApi + QWebChannel
       │    registerObject("api", self.api)
       ├─ view.load(web/index.html)
       ├─ _setup_callbacks()                  ├─ 注册 NavBridge 为 "nav"
       ├─ apply_hotkeys()
       ├─ TranslationManager.start_worker() + 120ms drain timer
       └─ SystemTray.start()
```

前提：`apply_runtime_limits()` 必须在导入 `onnxruntime` / numpy 之前执行，
否则 BLAS 线程数已经定了，改环境变量无效。

## 7. 结果路由：谁负责显示、谁负责读（KB-ARC-006）

所有功能最终走 `qt_ui/bridge.py::QtResultRouter.route_result(mode, text, status, display)`：

```
if status 或空文本 → 只显示，返回 False
if 模式属于 func1/func2 且配置开启复制 → 复制到剪贴板（信号转发到主线程）
if mode != "voice_input" 且翻译「可用」且该模式翻译开关开着
        → auto_translate_if_enabled() 返回 True → 返回 True（调用方不再读原文）
否则 → 显示，返回 False（调用方朗读原文）
```

**两条容易踩的规则**

- 返回 `True` 的语义是「翻译已接管，别读原文」，由调用方决定是否朗读，
  路由本身不发朗读指令。
- 「翻译可用」不只看开关：`WebMainWindow` 把 `api.translation_usable` 注入为
  `router.translation_available`。没有可用模型时退回「显示 + 读原文」，
  避免开关开着却什么都不发生。注入钩子不存在时（原生 Qt 版）默认 True。

结果目标控件固定映射（`_RESULT_TARGETS`）：func1/2/3/manga/game → `result_text`，
voice_input → `voice_result_text`，均为追加模式（replace=False）。

---

## 变更记录

- 2026-12-23（KB-PERF-044 D/E/G）：§3 文件数与关键文件补
  `controllers/modes.py`、`qt_web/modes.py`、`qt_web/one_shot.py`；
  §3.1 补「朗读唯一出口 `_speak`」；§6 启动树改成 S1 之后的
  `TranslationManager` 参数形状与 `qt_web/modes.py` 入口。
- 2026-12-23（P1 动作层搬家）：§1/§2 补 `WebApi.do_* → AppActions.<action> → controllers/*`；
  §3 的 `controllers/` 增至 13 个文件并加入 `app_actions`（UI 无关动作层，host 协议）；
  §4 调用链补动作层一跳。实测全量 unittest 725 项 OK（skipped=1），`smoke_gui` 与 3 项 GUI 探针 PASS。
- 2026-12-23（P2 新 UI 骨架）：§2 补新 UI 动作链 `QML → api.call → QmlBridge → AppActions`
  与导入隔离守门；§3 目录表新增 `qt_qml/`（4 py + `qml/**`，`main`/`bridge`/`shell`）。
  实测全量 unittest 750 项 OK（skipped=1），`probe_qml_gui` 与 `smoke_gui` PASS。
- 2026-12-23（P3a 三页迁移）：§3 的 `qt_qml/` 行补 `qml/**` 2,720 行与
  `TranslatePage` / `TtsPage` / `AboutPage`（翻译页 302、文字转语音页 653、关于页 138 行），
  `Main.qml` 596 行（+16：三页实例化 + 占位收窄到只剩 `voice_input`）。
  实测全量 unittest 761 项 OK（skipped=1），`probe_qml_gui`（10 张截图色种 458–719、
  QML 警告 0）与 `smoke_gui` PASS。
- 2026-12-23（P3b 语音输入页 + 悬浮麦克风）：§3 的 `qt_qml/` 行补 `VoicePage`（1,298 行）/
  `VoiceFloat`（197 行），`qml/**` 2,720 → 4,225 行，`shell.py` 388 → 410 行（推送
  `voice-float` 运行时事件），`Main.qml` 606 行且占位文案整体移除。实测全量 unittest 766 项
  OK（skipped=1），`probe_qml_gui`（6 页 × 深浅 12 张截图、语音页推送 `asr-state`/`asr-result`
  断言、悬浮窗 show/hide、QML 警告 0）与 `smoke_gui` PASS。
- 2026-12-23（P3c-1 设置前三页签）：§3 的 `qt_qml/` 行补 `SettingsFuncTab`（826 行）/
  `SettingsVoiceTab`（637）/ `SettingsHotkeyTab`（436）/ `SettingSwitch`（47）/
  `SettingNumber`（46），`qml/**` 4,225 → 6,235 行，`ThemePage.qml` 238 → 256 行（页签默认
  `func`，剩翻译/识别/个人词库三页签占位）。实测全量 unittest 778 项 OK（skipped=1），
  `probe_qml_gui`（15 张截图、三个设置页签真实往返：`set_mode_enabled` 翻转还原、
  `set_config_nested` 读回一致、`set_hotkey` 改到 f10 再还原 f6、capture 成对、QML 警告 0）
  与 `smoke_gui` PASS。
- 2026-12-23（P3c-2a 翻译设置 + 识别设置）：§3 的 `qt_qml/` 行补 `SettingsTransTab`（1,114 行）/
  `SettingsRecogTab`（262 行），`qml/**` 6,235 → 7,622 行，`ThemePage.qml` 256 → 268 行
  （7 页签已迁 6 个，只剩 `hotwords` 占位），QML 动作集合 31 → 42。实测全量 unittest 785 项
  OK（skipped=1），`probe_qml_gui`（17 张截图、翻译/识别页属性与 `state` 对齐、同值
  `set_config` 写后 `api.call("state")` 读回 `true`、QML 警告 0）与 `smoke_gui` PASS。
- 2026-12-23（P3c-2b 个人词库 + state.tts 导出两键）：§3 的 `qt_qml/` 行补
  `SettingsHotwordTab`（411 行），`qml/**` 7,622 → 8,028 行，`ThemePage.qml` 268 → 264 行
  （7 个设置页签全部迁完、占位文案移除），QML 动作集合 42 → 48（+6 hotwords 动作）；
  `controllers/app_actions.py` 的 `snapshot()` tts 段（`:1065-1078`）补 `export_dir` /
  `filename_pattern`（无写入方，缺键空串）。实测全量 unittest 791 项 OK（skipped=1），
  `probe_qml_gui`（18 张截图、词库页与临时配置/候选池对齐、同值 `hotwords_save` 后词表不变、
  候选行渲染 0 警告、QML 警告 0）与 `smoke_gui` PASS。
