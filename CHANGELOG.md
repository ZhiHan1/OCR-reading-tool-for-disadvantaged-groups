# 更新日志

本项目从 2026-11 起使用本文件记录版本变更，格式参考
[Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)，
版本号遵循[语义化版本](https://semver.org/lang/zh-CN/)。

## [未发布]

### 新增

- **新 UI（P4）：QML 版独立打包链路落地并产出可用发布包**：新增 `qml_entry.py`（与
  `web_entry.py` 同构的冻结入口，`--self-test` 调 `qt_qml.release_gui_check.gui_check()`）、
  `OCR_Reader_Qml.spec`（双 EXE，主程序 `OCR_Reader_QML.exe` + 共用 `OCR_VoiceWorker.exe`，
  数据只收 `qt_qml/qml`；按实测导入闭包保留 25 个 Qt DLL 与 `PySide6/qml` 白名单中的
  `QtQml`/`QtQuick`（含 `FluentWinUI3`/`Basic`/`Fusion`/`Effects`/`Layouts`/`Shapes`/
  `Templates`/`Window`），剔除 WebEngine/WebChannel、3D/Charts/Pdf/Multimedia 与
  QML 调试插件；GUI 排除 torch/funasr，worker 排除 PySide6/rapidocr/onnxruntime/llama_cpp
  及 `qt_qml.*`）、`qt_qml/release_gui_check.py`（冻结进程内真实加载 QML，校验
  `FluentWinUI3`、Mica 回读、6 个页面、悬浮窗、图标/目录/音色/MP3 编码，退出前
  `shell.shutdown()`）、`tools/verify_qml_release.py`（复用 `tools/release_verify_common.py`）、
  `QML_RELEASE.md` 与 `build_qml.ps1`。`build_web.py` 新增 `--ui web|qml|both`（默认 `web`
  行为不变）与 `build_qml_release()`，产物位于 `dist/Qml-<stamp>[-cpu]/OCR_Reader_Qml/`，
  最新路径写 `build/latest-qml-release.txt`，默认不拷模型、`--expect-models` 只由
  `--sync-models` 控制，CPU 版同语义删除 CUDA 构件并固定 `ocr.device: cpu`。
  守门：`tests/test_build_modes.py` +6、`tests/test_package_size.py` +7、
  `tests/test_packaging_hiddenimports.py` +1、新增 `tests/test_qml_release_verify.py`；
  相关 71 项全 OK，7 组反向验证均 FAIL → 恢复字节一致 → PASS（含首次实测抓到的
  worker excludes 误排 `qt_web.release_worker_check` 导致自检 `no report`）。
  实测 `py -3.14 build_web.py --ui qml` 产出 7,510 文件 / 3.11 GiB（不含模型），
  `release-test.json` `ok=true`（27 项 checks 全 true；8 项 deferred：3 模型 + 5 推理/会话，
  5 项写 `skip_reasons`），无 WebEngine 文件，`gpu_runtime` 11 个 CUDA DLL，GUI/worker
  自检均 `ok=true`；真实 `config.yaml` 哈希不变、老 Web 进程未受影响。
- **新 UI：设置页补上配置管理条（导入配置 / 导出配置 / 恢复全部默认设置）**：新增
  `qt_qml/qml/ConfigBar.qml`（215 行），`Main.qml` 在设置页底部常驻显示
  （`visible: win.page === "settings"`，切 7 个页签不消失），对应老 Web 的
  `.config-footer`。三按钮都接回真实后端动作：导出走 `export_config`（无 `path` 时由后端
  弹原生另存为，`cancelled` 静默）、导入先 `pick_file { filter: "配置文件 (*.yaml *.yml)" }`
  再弹框确认后 `import_config { path, confirmed: true }`、恢复弹框确认后走
  `reset_defaults { confirmed: true }`；成功/失败落条内 `statusText`（成功 `Theme.success` /
  失败 `Theme.danger`）。
  危险操作按老 Web `confirmReset`（settings.js:31-47、105、115）补通用模态确认框
  `qt_qml/qml/ConfirmDialog.qml`（150 行，WinUI ContentDialog 风格：`modal: true` +
  `Overlay.modal` 遮罩、`Theme.dialogFill`/`Theme.dialogStroke` 不透明底色与描边；标题 /
  正文 / 「取消」「确认恢复」「确认导入」与老 Web 一致；只有点确认才发 `confirmed()`，
  取消 / 右上角关闭按钮 / Esc 发 `cancelled()`，点遮罩不误关）。`Theme.qml` 新增
  `dialogFill` / `dialogStroke` token。
  `SettingsHotwordTab.qml` 补 `stateChanged` 刷新（`_stateRefreshing` 防递归、`dirty`
  保护未保存编辑），导入含热词的配置后词库页同步。
  同时修复 `Main.qml` 的 `clearResult()` 调用后端 `clear_result` 会把 `voice.session`
  置 `None`、导致之后导入/恢复默认在 `voice.close()` 抛 `TypeError` 的问题：清空只清
  本地结果区，不再调该动作（`tests/test_actions_parity.py` QML 动作集合同步移除
  `clear_result`，新增 `reset_defaults`/`import_config`/`export_config`）。
  `tests/test_qml_pages.py` 40 → 46 项（`ConfigBarTest` 3 项 + `ConfirmDialogTest` 2 项 +
  `HotwordStateRefreshTest` 1 项）、`tests/test_qml_win11_visual.py` 28 → 29 项（补
  `clearResult` 不得调 `clear_result` 与 `test_dialog_tokens`）；`tools/probe_qml_gui.py`
  check 166 → 204、截图 22 → 23（新增 `shot-config-confirm-dark.png`），真实点按钮验证
  导出写临时文件、恢复默认弹框取消不落盘 / 确认后恢复默认热键且保留 `asr.hotwords`、
  导入选文件后弹框取消不执行 / 确认后把临时配置还原为导出前原样；探针只在临时配置副本里
  把 `tts.rate` 设为 5，避免滑块值与「配置确实被重置」断言依赖本机 `config.yaml` 的
  偶然取值；`qt_messages` 空。
  全量 unittest 828 项 OK（skipped=1），`smoke_gui` `ok:true`；反向验证 4 组（去掉
  `modal: true` / 恢复默认绕过弹窗直接执行 / 取消也发 `confirmed()` / 去掉
  `confirmed: true`）均按预期 FAIL，`restored: True identical: True`。`qt_web/`、`core/`、
  `controllers/`、`config.yaml` 一行未改。
- **新 UI（P3c-2b）：个人词库页签迁入正式 QML 界面 + `state.tts` 补导出两键**：新增
  `qt_qml/qml/SettingsHotwordTab.qml`（411 行，两卡「正式词表 / 候选词（待确认）」：
  `hotwords` 读取并回灌文本框与候选、保存词表 `hotwords_save` 与导入 `hotwords_add`
  保持两个动作、导出 `hotwords_export` 显示返回路径、候选行按权重降序并传 `rights:[right]`、
  词表 TextArea 外包 Flickable 回灌后 `contentY=0` 防止长词表停在旧光标处）。
  `ThemePage.qml` 接入最后一页签，占位文案彻底移除（7 个设置页签全部迁完）；`qml/**`
  7,622 → 8,028 行；QML 动作集合 42 → 48；`controllers/app_actions.py` 的 `snapshot()`
  在 `tts` 补 `export_dir` / `filename_pattern`（缺键空串，目前两套 UI 都不写，留待拍板）。
  `tests/test_qml_pages.py` 35 → 40 项（`HotwordTabBehaviorTest` 5 项）；`tests/test_actions_parity.py`
  白名单 +6 并新增 `test_snapshot_tts_export_fields`。`tools/probe_qml_gui.py` 扩到 18 张截图，
  实测词库页与临时配置/候选池对齐、同值 `hotwords_save` 后词表不变、进程内假候选渲染 0 警告。
  全量 unittest 791 项 OK（skipped=1），QML 警告 0；`qt_web/` 一行未改。
- **新 UI（P3c-2a）：设置的翻译 / 识别两页签迁入正式 QML 界面**：新增
  `qt_qml/qml/SettingsTransTab.qml`（1,114 行，三卡「翻译模型 / 语言设置 / OCR 翻译集成」：
  本地/在线分段切换、本地模型下拉 + 添加/禁用/打开文件夹/重新扫描、在线上下面板 + 可展开
  行内新增表单（替代 web modal）、源/目标语言下拉去掉「自动检测」、5 个功能开关走
  `set_config`；处理 `model-folders-changed` / `online-test-result` 事件，失败结果可
  「复制错误信息」）与 `SettingsRecogTab.qml`（262 行，4 个开关
  `set_config{section:"recognition"}`，默认 `*_copy=false`/`*_read=true`，写失败拨回并页内报错）。
  `ThemePage.qml` 接入两页签，占位只剩 `hotwords`；`qml/**` 6,235 → 7,622 行；QML 动作集合
  31 → 42（+11 个翻译模型/文件动作）；`tests/test_qml_pages.py` 28 → 35 项
  （`TransRecogTabBehaviorTest` 7 项 + `_read_code` 去注释读取器）；`tests/test_actions_parity.py`
  白名单同步。`tools/probe_qml_gui.py` 扩到 17 张截图并真实往返两页签（属性对齐 `state`、
  `set_config` 后 `api.call("state")` 读回 `true`）。全量 unittest 785 项 OK（skipped=1），
  QML 警告 0；老 Web UI 与 `controllers/` 一行未改。
- **新 UI（P3c-1）：设置的功能 / 语音 / 按键三页签迁入正式 QML 界面**：新增
  `qt_qml/qml/SettingsFuncTab.qml`（826 行，5 个功能开关 → `set_mode_enabled`、两条队列
  开关 → `set_config`、功能3 冷却/相似度/稳定帧/短句阈值与漫画·游戏参数 → `set_config_nested`
  或 `set_config`、推理设备 `ocr.device`，九处数值输入各挂 300 ms 防抖 Timer）、
  `SettingsVoiceTab.qml`（637 行，来源切换、SAPI 角色筛选按 `state.voices.sapi` 的
  `gender - age` 动态生成、语音列表按角色过滤、Edge 列表、音色/语速/音量滑杆、测试文本 +
  试听）、`SettingsHotkeyTab.qml`（436 行，6 行键帽按 web 顺序、`Keys.onPressed` 捕获、
  ESC 取消不写配置、`hotkey_capture_start`/`hotkey_capture_end` 成对、恢复默认用两步确认），
  复用件 `SettingSwitch.qml` / `SettingNumber.qml`；`ThemePage.qml` 页签默认值改为 `func`
  并按页签渲染三块（翻译/识别/个人词库仍占位），`qml/**` 4,225 → 6,235 行。QML 动作集合
  25 → 31；`tests/test_qml_pages.py` 28 项守门；`tools/probe_qml_gui.py` 扩到 15 张截图并
  真实往返三个页签（`set_mode_enabled` 翻转再还原、`set_config_nested` 写回临时配置读回一致、
  `set_hotkey` 改到 f10 后还原 f6、capture 成对、冲突键返回 `与 func2_read 冲突`）。全量
  unittest 778 项 OK（skipped=1），QML 警告 0；老 Web UI 与 `controllers/` 一行未改。
- **新 UI（P3b）：语音输入页与置顶悬浮麦克风迁入正式 QML 界面**：`qt_qml/qml/VoicePage.qml`
  （1,298 行）覆盖按住说话（`onPressed/onReleased` → `asr_start`/`asr_stop`）、识别结果
  （只读/编辑切换、`hotwords_learn` 的原文→终稿 diff 学习、复制就近反馈、清空）与识别设置
  （三档识别方式、分段/整轮静音、麦克风枚举与刷新、三档识别引擎、模型与加载、闲置退出/释放、
  三个输出开关，`busy` 时联动禁用）；`qt_qml/qml/VoiceFloat.qml`（197 行）为置顶无边框、
  不抢焦点的悬浮麦克风，点击开始/停止、可拖动。`qt_qml/shell.py` 的
  `show_voice_float`/`hide_voice_float` 从空占位改为推送 `voice-float` 运行时事件，启动时按
  `asr.floating_window` 推一次。QML 动作集合 18 → 25；`tests/test_qml_pages.py` 16 项守门；
  `tools/probe_qml_gui.py` 扩到 6 页 × 深浅 12 张截图，真实推 `asr-state`/`asr-result` 验证
  录音态、追加语义与编辑往返，悬浮窗显示/隐藏均通（全程不触发录音）。全量 unittest 766 项
  OK（skipped=1），QML 警告 0；老 Web UI 与 `controllers/` 一行未改。
- **新 UI（P3a）：翻译 / 文字转语音 / 关于三页迁入正式 QML 界面**：`qt_qml/qml/` 新增
  `TranslatePage.qml`（302 行，语言表照抄 `qt_web/web/js/ui/components.js:415-432`，译文由
  `translate-result` 事件回填）、`TtsPage.qml`（653 行，输入文字 / 语音参数 / 试听与导出三卡，
  语音列表按 `state.voices[backend]` 重建，导出进度走 `tts-progress`、收尾走 `tts-export-done`）、
  `AboutPage.qml`（138 行，四组特性卡）；`Main.qml` 三页实例化、占位只剩「语音输入」。
  新增 6 个动作接线（translate / speak / tts_preview / tts_export / pick_folder / open_folder），
  QML 动作集合 12 → 18；`tests/test_qml_pages.py` 11 项守门；`tools/probe_qml_gui.py` 扩到
  5 页 × 深浅 10 张截图并真实推送三类事件断言页面状态（实测色种 458–719、QML 警告 0、
  `translate`/`tts_export` 空文本均 `ok:False`）。全量 unittest 761 项 OK（skipped=1），
  `smoke_gui.py` `ok:true`；老 Web UI 与 `controllers/` 一行未改。
- **新 UI（P2）：`qt_qml/` 骨架跑通首页与设置·主题**：Win11 Fluent（`FluentWinUI3` +
  DWM Mica + Segoe UI Variable）正式界面落地，`QmlBridge` 把 P1 的 54 个动作以
  `api.call(action, payload)` 暴露给 QML，`state` 快照直接以 `QVariantMap` 读取；
  首页五张功能卡与主题页接真实配置/控制器。实测 `mica_readback=2`、state 顶层 14 键、
  QML 警告 0、无 WebEngine 模块与子进程；本阶段只迁移首页与设置·主题（老 Web UI 不动）。
- **模型权重完全外置**：安装包只包含程序本体（双 EXE + `_internal/` + 说明 + 图标），
  `.onnx` / `.pt` / `.gguf` 一律不进包。模型放在 **EXE 同级的** `模型/`（语音、翻译）与
  `models/`（OCR / VAD / 标点 / 目录簿）下，路径全部相对 `sys.executable` 解析，
  整个目录换盘符、换机器都能直接用。程序本体 3.28 GiB（不含模型），
  含模型共 4.18 GiB，其中模型约 0.9 GiB 在外置目录。
- **发布包瘦身 0.27 GiB**（4.45 → 4.18 GiB），逐项见 KB-PERF-013：
  - PySide6 **449 → 305 MiB**：PyInstaller 原本把整个 Qt 收进来，
    现在按「从 QWebEngine 出发的 DLL 依赖闭包」只留 22 个必需模块，
    3D / 图表 / PDF / 多媒体 / 虚拟键盘 / Quick 控件样式全部剔除；
    Chromium 本地化包 216 → 4 个（只留中英文）；Qt 自身的 `.qm` 翻译全部删除
    （程序从未安装 `QTranslator`）；开发者工具资源（11 MiB）不进发布版。
  - funasr 的评测依赖 `sklearn` / `numba` / `llvmlite` **约 127 MiB** 不再进 worker
    （这三者只用于 EER 评测、声纹聚类、语音分离计时，本项目不涉及）。
  - **明确保留**：`cufft64_11.dll`（被 CUDA EP 与 `torch_cpu.dll` 硬引用，删了
    GPU 推理运行期才崩）、`onnxruntime_providers_cuda.dll`、`torch`（funasr 导入时
    强制拉起 922 个模块）、`cv2`（`RapidOCR()` 初始化即 `import cv2`）。
- **启动自动检测模型**：`WebApi._check_model_health()` 在启动 1.2 秒后检查
  `模型/语音` 与 `models/asr/{fsmn-vad,ct-punc}`，缺什么就以 `models-missing` 推送到前端，
  界面右下角弹出「缺少模型文件」并列出本机绝对路径，照着放即可。
- `tools/sync_external_models.py`：把本机权重同步到任意目标目录（如从旧包拷模型到新包），
  只补缺失文件，不覆盖用户自己放的模型，同步后重写相对路径的 `models/asr/registry.json`。
- `tools/stage_external_models.py`：扫描外置模型目录并写 `external-models-manifest.json`，
  缺文件时列出清单而不是直接失败。
- `tools/model_audit.py`：只读体检模型目录，报告必需 / 多余 / 重复 / 缺失。
- `--sync-models` 参数：`py -3.14 build_web.py --sync-models` 打包后顺带把本机权重摆到产物目录。

### 修复

- **QML 悬浮麦克风窗随主窗最小化隐藏、背景变黑**：`qt_qml/qml/VoiceFloat.qml` 补
  `transientParent: null`，不再作为 `Main.qml` 子 `Window` 自动成为主窗的 Win32 owned
  window（主窗最小化/关闭到托盘时 Windows 不会再连同它隐藏）；底板 `card` 由深色
  `Qt.rgba(0.137,0.149,0.169,0.96)` 改为 `transparent` 且去掉边框，只保留圆形麦克风底座
  + 下方文字，与老版 Web 悬浮窗的透明背景一致，待机斜线空隙改用 Canvas
  `destination-out` 擦出。守门：`tests/test_qml_pages.py` 56 → 57 项、
  `tests/test_qml_lifecycle.py` 真加载断言 `transientParent is None` / 顶部 `alpha=0` /
  圆形底座 `alpha=255` / 主窗最小化后仍可见、`tools/probe_qml_gui.py` 增加
  owner=0 / 透明 / 最小化存活检查项；全量 unittest 845 项 OK（skipped=1，分三批 discover
  规避本机 commit 压力）、`smoke_gui` `ok:true`、`probe_qml_gui.py` `ok:true`；真实
  Windows 屏幕抓取圆角外透出背景色、主窗最小化后悬浮窗仍在屏幕上；2 组反向验证全部
  FAIL → 恢复字节一致 → PASS。
- **QML 悬浮麦克风窗还原老版尺寸并接回真实电平波动**：`qt_qml/qml/VoiceFloat.qml` 尺寸
  `96×104` → `88×100`（圆角 18，58×58 圆形图标区 + 11px 状态文字）；用 QML `Canvas` 移植老 Web
  `VoiceGlyph` 算法——待机斜线麦克风、启动/停止/识别/加载旋转弧线、录音 5 根竖条跟随真实
  麦克风电平（上升平滑 0.65 / 下降 0.3、250 ms 无新电平衰减、5 帧历史、静音收 5 个点），
  波形按全局 `recording` 阶段驱动不限来源，配色跟随 QML 主题。`qt_qml/shell.py` 连接
  `VoiceSession.level` → `asr-level` 运行时事件（夹紧 0..1、拦 NaN、仅悬浮窗需要时转发，
  不进 `STATE_EVENTS` / `snapshot()` / 动作集）；33 ms 动画计时器仅活跃且可见时运行，
  隐藏或 `idle` 立即停表清零。保留 `hint`、`asr-delivery`、`anchorScreen`、拖动与点按行为。
  守门：`tests/test_qml_pages.py` 52 → 56 项、`tests/test_qml_lifecycle.py` 扩充实测三帧电平与
  旋转/隐藏/待机，`tools/probe_qml_gui.py` 扩展检查项；全量 unittest 844 项 OK（skipped=1）、
  `smoke_gui` `ok:true`、`probe_qml_gui.py` `ok:true`；6 组反向验证全部 FAIL → 恢复字节一致 → PASS。
- **QML 界面语音输入稳定性回归（休眠唤醒 / 自动输入反馈 / 悬浮窗置顶与关闭生命周期）**：
  - 休眠唤醒：`qt_qml/main.py` 新增 `PowerNativeEventFilter` + `install_power_filter`（`load_window` 安装、`shutdown` 卸载），把 `WM_POWERBROADCAST` 交给共用 `qt_web/power_monitor.py`；`qt_qml/shell.py` 将 `PowerMonitor.resumed` 接到 `voice.handle_system_resume`、`hotkey_engine.handle_system_resume` 与悬浮窗置顶重申。
  - 自动输入：`VoicePage.qml` 处理 `asr-delivery`（`deliveryMsg/deliveryOk/deliveryKind` + 结果卡内可见提示），`VoiceFloat.qml` 非录音时把失败原因写入 `hint`；录音开始在两条路径调用 `beginDeliveryHint` 提示「目标应用在前台并点好输入光标」，不再静默丢弃。
  - 置顶与生命周期：`shell.py` 接回 `ForegroundWatcher`（显示启动、隐藏停止，唤醒/换屏/松手重申）；主窗关闭按用户口径只隐藏到托盘、保留悬浮窗：`Main.qml` 增 `allowClose` / `onClosing`，`main.py` 设 `setQuitOnLastWindowClosed(False)`；托盘用 `QSystemTrayIcon` 提供「显示主窗口 / 退出软件」，显式退出走 `shell.quit_app()` → `shutdown()` 隐藏悬浮窗、卸载守卫与唤醒过滤器、补 `cancel_pending()` 与 `config.save()`。
  - 后端正确性：`controllers/app_actions.py::clear_result` 不再把 `voice.session` 置 `None`（只取消未发送自动输入）；`qt_web/voice_session.py` 抽出 `_next_session()` 防御 `None` 并替换三处自增；`shell.py` 手动翻译改用 `outcome.ok`；`VoiceFloat.qml` 用主窗 `anchorScreen` 做多屏定位。
  - 守门与验证：`tests/test_qml_pages.py` 46 → 52 项、`tests/test_sleep_resume.py` 11 → 14 项、`tests/test_actions_parity.py` 与 `tests/test_keepalive_restart.py` 各 +1，新增 `tests/test_qml_lifecycle.py`（临时配置离屏真加载 QML，验证关闭主窗保留悬浮窗/托盘恢复/显式退出）；全量 unittest 840 项 OK（skipped=1）、`smoke_gui` `ok:true`、`probe_qml_gui.py` `QML_PROBE_OK`（`qt_messages=[]`）；真实 Windows QML 窗口 `PostMessageW` 实测唤醒标记与关闭生命周期；15 组反向验证全部 FAIL→恢复字节一致→PASS。详见 `KNOWLEDGE/voice-stability-report.md` §9、`KNOWLEDGE/dual-ui-qml.md` §8、`KNOWLEDGE/asr.md` §7.2。
- **新 QML 界面识别结果无法复制、多行文本框文字竖直居中、功能说明挤占版面**：
  - 首页结果区由不可选 `Text` 改为只读可选 `TextArea`（`objectName:"homeResultArea"`，
    `readOnly`/`selectByMouse`/`TextArea.Wrap`/`Text.AlignTop`，保留占位与复制/清空按钮，
    外层 `ScrollView` 内滚）。鼠标框选、Ctrl+C/Ctrl+A 走 Qt 原生，右键菜单用
    FluentWinUI3 自带 `Impl.TextEditingContextMenu`；复制仍走 `copyResult()` → `copy_text`。
  - FluentWinUI3 `TextArea.qml:33` 写死竖直居中，故 6 处 `TextArea` 全部显式
    `verticalAlignment: Text.AlignTop`（`Main`/`TranslatePage`×2/`TtsPage`/`VoicePage`/
    `SettingsHotwordTab`）。
  - 新增共享组件 `qt_qml/qml/InfoTip.qml`（18px `\uE946` + `HoverHandler` + 150 ms `Timer`
    + 独立 `Popup`，`Theme.tooltip*`，最大宽 320 换行，水平夹紧 / 顶部翻转，`tipVisible`
    供探针）。接入 `IconBtn.tip`、`SettingSwitch.tip`、`SectionHead.desc`、`FuncCard.desc`
    （说明图标移到右上角纵向列，窄卡标题不再被挤成 3 行）、`Main.qml` 页头
    `pageDescTip` 与结果区 `resultScopeTip`；各页动态说明（`sourceHint`/`modeText`/
    `engineCaption`/`deviceHintText`）也改走 `InfoTip`。按钮/标签/当前值、动态状态与错误、
    空状态提示、输入占位符、关于页内容仍常显。
  - 守门：`tests/test_qml_win11_visual.py` 17 → 28 项；`tools/probe_qml_gui.py` 21 → 22 张
    截图、check 139 → 166（6 处对齐值 = 32、`copyResult()` 剪贴板回读 + 状态栏、InfoTip
    悬停显隐、`qt_messages=[]`）。全量 unittest 821 项 OK（skipped=1）、`smoke_gui`
    `ok:true`；反向验证 4 组（结果区退回 `Text` / 删一处 AlignTop / 恢复常显描述 /
    改 InfoTip 字形）均 FAIL 并还原。详见 `KNOWLEDGE/dual-ui-qml.md` 变更记录 2026-12-24。
- **新 QML 界面浅色模式与 Win11 视觉不一致**：CJK 字体回落到宋体、滑块带刻度、
  浅色强调色/卡片/导航层次偏差、按钮 `success/warn` 被上绿/棕字、多处彩色 emoji。
  - 字体：`qt_qml/main.py:49-53` 新增 `install_font_substitutions()` 并在 `make_app()`
    调用，把 `Segoe UI Variable Text/Display/Variable` 替换到微软雅黑 UI；子进程
    `QTextLayout.glyphRuns()` 实测中文落到 `Microsoft YaHei UI` 而非 `SimSun`。
  - 滑块：新增共享组件 `qt_qml/qml/AppSlider.qml`（4px 轨道、20px 白环强调色圆点、无刻度），
    `TtsPage.qml:397,431`、`SettingsFuncTab.qml:490`、`SettingsVoiceTab.qml:456,493,530`
    共 6 处替换；浅色 `shot-tts-light.png` 实测无 `(99,99,99)` 刻度。
  - 滑块数据展示：6 处滑块统一为「可选 Fluent 图标 + 轨道左侧固定宽数值 + 拇指上方气泡」
    （`AppSlider.qml:16-32,113-147`，气泡在悬停/拖动/键盘聚焦时显示，`Popup` 避免被裁剪；
    `Theme.qml:50-52` 新增 tooltip token）。保留各滑块原有语义格式，不强制百分比：
    语速/语调/音色整数、音量 `0.00–1.00`（落盘仍 `/100`）、相似度阈值 `0.70–0.95`；
    页面尾部重复数值 `Text` 全部移除。
  - 浅色 token：`Theme.qml:12` 强调色浅色 `#005FB8`（深色保持 `#0078D4`）、卡片 0.70、
    悬停填充白 0.50、新增 `controlStrongFill`/`navSelectedFill`/`navHoverFill` 并用于
    `NavItem.qml:20-21`；`qt_qml/main.py:101-102` 同步浅色默认调色板强调色。实测首页浅色
    选中导航 `(235,235,235)` 对侧栏 `(249,249,249)`、主按钮 `(0,95,184)`。
  - 按钮与图标：`Btn.qml:28-37` 的 `success/warn` 回归中性文字色；`VoicePage.qml` 与设置
    各页签清理全部 emoji，改用 Segoe Fluent Icons 字形（按住说话 `\uE720`、编辑/保存/
    复制/清空等），识别方式选中态改强调色填充白字，`SettingsTransTab.qml:65` 改 `●/○`。
  - 守门：`tests/test_qml_win11_visual.py` 12 → 17 项；反向验证首轮 5 组 + 滑块数据展示
    5 组均 FAIL 并还原。全量 unittest 810 项 OK（skipped=1）、`smoke_gui` `ok:true`、
    `probe_qml_gui.py` `QML_PROBE_OK`（21 张截图含滑块悬停气泡、`qt_messages=[]`）；
    `config.yaml` 本轮脚本未写入（探针用临时 Config；期间 16:11:40 旧 QML 实例把
    `similarity_threshold` 0.85 改为 0.84，非测试写入）。详见 `KNOWLEDGE/dual-ui-qml.md`
    变更记录 2026-12-24。
- **新 QML 界面框选完全没有遮罩（P3 回归）**：点「功能1·触发」后鼠标能拖、`select()`
  返回坐标正确、`paintEvent` 也在执行，但屏幕上一点暗化都没有（老 Web UI 正常）。
  根因是 `qt_qml/main.py:26` 为 DWM Mica 设的进程级 `QT_QPA_DISABLE_REDIRECTION_SURFACE=1`
  让 Qt 给该进程内每个顶层窗口加 `WS_EX_NOREDIRECTIONBITMAP`（实测 `ex=0x00200088`），
  而遮罩是 QWidget + QPainter 光栅绘制，没有重定向表面就无处上屏。修法只在界面层：
  `qt_ui/selector.py` 新增 `_create_native_window_without_redirection_flag()`，在建遮罩
  原生窗口的瞬间摘掉该变量、`finally` 还原（Qt 每次建窗各读一次）。实测遮罩 `ex=0x00000088`、
  主窗口仍 `0x00200100` 且 Mica 回读 2；像素 luma 211 → 62。守门 `tests/test_selector.py`
  6 → 8 项（建窗时刻 env 必须缺席、遮罩 HWND 不得带该样式位），反向验证 2 项 FAIL。
  详见 `KNOWLEDGE/screenshot-selector.md` §8（KB-SEL-007）。
- **语音设置「测试文本」全是问号**：`defaults.yaml:19` 的 `tts.test_text` 历史乱码为
  20 个字面 `?`，`split_sentences` 把 `?` 当分隔符返回空 → 点测试无声；已定点改回中文
  默认句（同文件第 1 行注释一并修）。`speak` 同时补 `dedup=False`（手动试听 2 秒内重复点
  不再被静默丢弃）与空文本/异常返回 `ok:false`，前端据此提示「试听失败」。
  守门 `tests/test_defaults_hygiene.py`。
- **语音输入「自动输出」光标不稳定**：页内结果框（`voice.js`）不再整串重设后强制滚底，
  保留选区/光标并只在原本在底部时跟随；外部自动输入（`cursor_input.py`）不再回退旧的
  `last_external` 当目标，只认当前前台外部窗口，`hwndFocus` 未知时拒绝写入。见 KB-ASR-022。
- **「复制到剪贴板」假成功与覆盖**：`do_copy_text` 写入后回读校验、失败返回 `ok:false`；
  成功后 `cursor_input.cancel_pending()` 清掉待发送自动输入与剪贴板恢复计时；
  `voice.js` 去掉异步里无效的 `execCommand` 兜底、补 `.catch`、按钮旁显示成功/失败提示，
  空内容不再静默，开关回写 `A.state`。见 KB-API §3.3 的 `copy_text` 契约。
- **到点不熄屏 / 机器不休眠**：快捷键自愈的 F24 存活探针本身是 `SendInput`
  注入，每次都会重置系统空闲计时器（`GetLastInputInfo` 永远到不了 `VIDEOIDLE`）。
  新增空闲闸门 `IdleGate`：用户离开约 4 秒后完全停发探针，检测到真实输入再补一次
  探针确认钩子；没有绑定热键时不注入。见 KB-HK-002。
- **发布版自检失败（`ModelRegistry` 没有 `remove`）**：上一轮删掉
  `ModelRegistry.remove()` 时漏了 `qt_web/release_gui_check.py` 仍在调用它，
  导致 `py -3.14 build_web.py` 在最后一步 `gui` 检查抛 `AttributeError`。
  已改为按 id 过滤 `records()` 后落盘，并补两条守门测试（静态扫描全仓库
  是否还调用已删方法 + 断言自检脚本的清理写法）。
- **休眠唤醒后语音无法识别**：PortAudio 只在导入时 `Pa_Initialize()` 一次，
  设备表固化；Windows 休眠复位音频驱动后端点重新枚举，导致录音流「打开成功
  但采到纯静音」，界面只显示「未检测到说话」，重试无效、只有重启软件才恢复。
  现新增三层防护：`qt_web/power_monitor.py` 监听 `WM_POWERBROADCAST` 并在唤醒时
  重启语音工作进程；`VoicePipeline` 静音自检（连续 5 秒无电平即报可操作错误）；
  唤醒时正在录音则不打断，等本轮结束补做重连。见 KB-ASR-012。
- **OCR 模型缺失时静默回退到包内副本**：spec 的 `no_weights()` 会剥掉
  `rapidocr/models/`，发布版本来就没有包内副本，一旦回退就会「开发机通过、发布版崩」。
  现在只认外置 `models/ocr`，缺文件抛出带操作指引的 `FileNotFoundError`。

### 变更

- **说明文字改为悬浮提示（ⓘ）**：Web 端新增自绘 tooltip（`components.js::info/bindTips`
  + `#tip-pop`，正文 12.5px 用 `--t1/--t2`、hover 400ms / focus 立即 / Esc 关 / 可移入浮层 /
  reduced-motion），把原理与参数类说明从常显收进 ⓘ；动态状态、错误反馈、破坏性后果与使用前提、
  弹窗说明、功能卡描述与页面/分区副标题仍保持常显。见 KB-WEB-012；版本号 `?v=20261223b`。
- `build_web.py` 的 staging 步骤只保留 CUDA 运行库；`stage_voice_models.py` 与
  `stage_ocr_runtime.py` 退出打包流程（脚本保留，供需要时手工使用）。
- 发布自检 `voice_models_bundled` → `voice_models_external`，语义改为「EXE 同级目录里能找到完整模型」；
  `translation_weights_external` 现在同时禁止 `.onnx/.pt/.pth/.bin`，但排除外置的 `模型/` 与 `models/`，
  以及 PySide6 的 V8 快照与 chardet 的编码模型（它们是运行库，不是权重）。
- **删除死代码（364 行 + 2 个文件）**：`grab_all_screens`、`get_ocr_device`、
  `clear_cache`、`estimate_audio_duration`、`is_chinese_voice`、`get_all_texts`、
  `_find_common_prefix_length`、`phonetic_variants`、`mine_from_existing`、
  `get_model_path`、`_get_center_y_x`、`is_edge_available`、`synthesize_wav`、
  `ScanModeController.toggle`，以及整个 `qt_web/release_check.py`（入口早已切走）
  与 `pyinstaller_hooks/hook-customtkinter.py`。
- `requirements.txt` 移除 `customtkinter`、`pynput`（光标输入实际用 ctypes `SendInput`）；
  spec 同步移除 `customtkinter` 排除项。
- **清理冗余模型文件**：两处 HuggingFace `.cache` 下载残留、`registry.json.bak`、
  `models/LocalSubs/`、`models/Qwen2.5/`。`models/ocr` 保留（发布版唯一来源）。
- **删除语音模型手工导入/移除接口**：`do_asr_import_model`、`do_asr_remove_model`
  前端从未调用（语音页只有下拉框、没有导入按钮），功能已由 `ModelRegistry.scan()`
  自动扫描 `模型/语音/` 覆盖。连带删除 `ModelRegistry.remove()` 与 `bridge.js` 里
  对应的超时豁免。语音页文案改为「把语音模型文件夹放进程序目录的 模型/语音/ 下，会自动识别」。
- **删除其余死接口与残留模块**：`do_hotwords_clear_candidates`、`do_set_ocr_device`、
  `do_save_config` 三个 handler（前端零调用），以及整个 `utils/hotkey.py`（134 行，
  全仓库零导入，热键实际由 `qt_web/main.py` 用 `keyboard` 库实现）。
  底层 `clear_candidates()`、`reload_device()` 仍有其它调用方，予以保留。

- **麦克风输入源选择**：语音输入页可在启动时枚举出的所有输入设备中选择，
  支持手动刷新，按设备名持久化到 `asr.device_name`。
  同一支麦克风在 MME / DirectSound / WASAPI / WDM-KS 下的重复端口自动归并
  （本机实测 55 个端口 → 15 个设备）。
- `tools/download_asr_models.py`：一键下载语音识别、VAD、标点模型。
- 发布版自检新增 `microphone_listing` 项（25 项检查）。

### 修复

- **设置页页签向左切换时「闪一下旧页面」**：轨道 pane 改为按阅读顺序排列，
  视口位置只由 `translateX` 控制；`onfinish` 中先提交 DOM 再取消动画。
- 发布自检中 `radios` 页的假阴性（`{animate:false}` + `router.refresh()`）。
- 打包脚本对 SenseVoice 模型的硬编码，改为自适应（至少 1 个识别模型 + vad/punc）。

### 变更

- 闲置退出改为固定档位下拉：1 / 2 / 5 / 10 / 30 分钟 + 常驻，默认 5 分钟。
- 语音页「识别设置」面板默认展开。
- 界面文字不可选中，仅 `input` / `textarea` 内容可复制。
- 前端资源版本号统一为 `?v=20261105c`（24 处）。

### 文档

- 新增 `README.md`、`LICENSE`、`CHANGELOG.md`、`.gitattributes`。
- 知识库新增：`KB-WEB-009`（设置页切换闪旧页）、`KB-ASR-011`（麦克风选择）、
  `KB-GOT-009`（动画 bug 三帧采样法）。

### 构建

- 打包入口改为 `build_web.py`（6 步流程），`build_web.ps1` 降为薄封装。
  支持 `--skip-tests` 与 `--tag`。

---

## 说明

- 2026-11-05 之前的开发历史没有逐版本记录，完整细节见 `KNOWLEDGE/`。
