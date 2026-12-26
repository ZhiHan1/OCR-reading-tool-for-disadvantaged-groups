# 双 UI + 双打包方案（老 Web UI 保留，新增 Win11 Fluent QML UI）

> 状态：**设计方案（待拍板）** · 2026-12-23
> 背景：`KNOWLEDGE/qml-prototype.md`（KB-PERF-045）已实测 QML 路线的收益
> （启动约 1.9×、内存 -58%、无渲染子进程）与代价（复刻旧视觉会让代码量增加）。
> 本方案决定：**排版方式与信息架构沿用现有 Web 版，视觉规范整体换成 Win11 Fluent；老 Web UI 一行不动地保留，两种打包并存。**
> （修订 2026-12-23：之前写的「不复刻旧视觉」口径不准——用户要求的是「保留当前排版 + 换 Win11 视觉」，见 `prototype/qml_win11/README.md` 与 KB-PERF-045 的 Win11 实测。）

## 1. 目标与边界

| 项 | 要求 |
| --- | --- |
| 老 UI | `qt_web/web/**` 全部保留，行为与外观不变，继续能打包发布 |
| 新 UI | Win11 Fluent 设计规范（FluentWinUI3 + Mica + Segoe UI Variable + Segoe Fluent Icons）；**排版/信息架构沿用现有 Web 版** |
| 打包 | 两个独立产物：`Web-*`（老）与 `Qml-*`（新）；默认仍出 `Web-*` |
| 共用 | `core/` 与 `controllers/` 不动；两套 UI 共用同一套动作与状态 |
| 打包 | 不把两套 UI 塞进同一个包（WebEngine 194 MiB + Quick 模块会白白叠加） |

## 2. 现状盘点（为什么不能直接照搬）

`qt_web/` 现在同时承担两种职责，这是双 UI 最大的障碍：

| 归属 | 文件 | 行数 | 说明 |
| --- | --- | --- | --- |
| **Web 适配层** | `qt_web/api.py` | 1,538 | QWebChannel：54 个 `do_*`（646 行）+ `_build_state()`（125 行）+ 23 处 `_push` |
| **Web 窗口** | `qt_web/main.py` | 825 | `QWebEngineView` 主窗口 + 后端接线 |
| Web 前端 | `qt_web/web/**` | 5,964 | 老 UI 本体 |
| **平台服务（与 UI 无关）** | `voice_pipeline` 636 / `voice_session` 326 / `voice_worker` 250 / `hotkey_engine` 608 / `window_topmost` 334 / `cursor_input` 193 / `tts_export` 259 / `asr_models` 154 / `power_monitor` 106 / `one_shot` 66 / `modes` 24 / `hotkeys` 72 / `voice_modes` 37 / `bootstrap` 26 / `release_check_*` 151 | ≈3,190 | **却在 qt_web 包内** |
| 原生选区 | `qt_ui/selector.py` 474 + `selector_adapter.py` 104 | 578 | 已经是 Qt 原生，两套 UI 可共用 |
| 信号桥 | `qt_ui/bridge.py`（`SignalBridge`） | 204 | 通用 Qt 信号桥，可复用 |

**关键风险**：`qt_web/api.py` 的 54 个 `do_*` 里只有 18 个是 ≤6 行的薄壳（`do_set_config` 44 行、
`do_hotwords_accept` 34 行、`do_toggle_scan` 31 行、`do_tts_export` 29 行…）。
如果新 UI 再实现一遍，就是 **646 行动作逻辑 + 125 行状态构造的双份副本**，两套 UI 必然漂移。

**所以第一件事不是写 QML，而是把「动作」从「传输」里剥出来。**

## 3. 目标架构

```
core/            业务内核（不动）
controllers/     控制器（不动）
controllers/app_actions.py   ★新增：UI 无关的动作实现（54 个动作 + snapshot()）
        ▲                 ▲
        │                 │
   qt_web/api.py     qt_qml/bridge.py        ← 两个薄适配器（只做传输）
   qt_web/main.py    qt_qml/main.py          ← 两个窗口
   qt_web/web/**     qt_qml/qml/**           ← 两个前端
        │                 │
   web_entry.py      qml_entry.py            ← 两个打包入口
        │                 │
 OCR_Reader_Web.spec  OCR_Reader_Qml.spec    ← 两个 spec（DLL 白名单互斥）
```

- **老 UI 侧**：`qt_web/api.py` 的 `do_*` 改为转发到 `app_actions`（一层调用），行为 100% 不变。
- **新 UI 侧**：`qt_qml/bridge.py` 把同一批动作暴露成 `Q_INVOKABLE`，把 `snapshot()` 的 dict
  暴露成 `state` 属性 + `stateChanged` 信号。QML 只认这一个对象。
- **`qt_web/` 里那些平台服务**（`voice_pipeline` 等，约 3,190 行）：先让 `qt_qml` 直接从
  `qt_web.*` 导入（**零搬家、零风险**）；等新 UI 真被采纳，再一次性搬到 `qt_shared/`
  （纯 import 路径改名，全量测试守门）。这是有意的两步：先跑通，再整理。

### 3.1 动作层契约（`controllers/app_actions.py`）

```python
class AppActions:
    def __init__(self, app_controller): ...        # 只依赖 controllers，不碰界面

    # 54 个动作：名字与现有 do_* 去掉 do_ 前缀后一一对应
    def toggle_scan(self, mode): ...
    def func1_trigger(self): ...
    def set_config(self, section, key, value): ...
    def hotwords_accept(self, words, source): ...
    ...

    def snapshot(self) -> dict: ...               # 唯一的状态构造，原 _build_state()
```

- 现 `_build_state()` 搬进 `snapshot()`，**把 dict 当状态协议的唯一定义**：
  Web 侧照旧序列化为 JSON；QML 侧直接以 `QVariantMap` 被 QML 读取（无 JSON 编解码开销）。
- 为保住"两边一致"，不另写一套类型化 Q_PROPERTY（那是第二份形状，会漂移）；
  QML 直接读 `api.state.enabled.func1`，信号 `stateChanged`。
  状态量很小（几个 map + 几段文本），5 个窗口内全量 signal 足够，实测后再决定是否细粒度属性。
- **守门测试**：`WebApi.do_*` 集合 == `AppActions` 方法集合 == `QmlBridge` 暴露集合；
  三者任一新增/改名而不同步，测试红。

### 3.2 桥接（`qt_qml/bridge.py` ≈ 400–600 行）

```python
class QmlBridge(QObject):
    stateChanged = Signal()
    @Property('QVariantMap', notify=stateChanged)
    def state(self): return self._actions.snapshot()

    @Slot(str, 'QVariantMap')
    def call(self, action, payload):   # 白名单分派 → actions.<action>(**payload)
        ...
```

- 后端线程推送（`_push` 那些点）：沿用 `qt_ui/bridge.py` 的 `SignalBridge` 思路，后端回调 →
  `stateChanged.emit()`（Qt 自动跨线程排队到主线程）。QML 侧 `Connections { target: bridge }`。
- 与 Web 协议的区别：**不做 JSON 字符串、不做 `"type"` 键**（那是 Web 专属的 23 处字符串）。
- 老 `api.py` 里 `_push` / `_pushed`（200 条环形缓冲）/ `_one_shot` 守卫逻辑仍留原处不动，
  新桥接不复制它们（`_pushed` 只被 Web 端测试用）。

## 4. 打包双模式

### 4.1 命令行

现有 `build_web.py` 保留（AGENTS.md、文档、脚本都指向它），新增选择：

```powershell
py -3.14 build_web.py --ui web      # 现状，默认（行为与现在完全一致）
py -3.14 build_web.py --ui qml      # 新 Win11 UI
py -3.14 build_web.py --ui both     # 两个产物连出（开发用）
```

- `--ui web` 走原有全部分支：`OCR_Reader_Web.spec`（**一个字不改**）、`dist/Web-<stamp>/`、
  `build/latest-web-release.txt`、`tools/verify_web_release.py`。
- `--ui qml` 走新分支：`OCR_Reader_Qml.spec`、`dist/Qml-<stamp>/`、
  `build/latest-qml-release.txt`、`tools/verify_qml_release.py`。
- 产物名、EXE 名都分开：`OCR_Reader_Web.exe` ↔ `OCR_Reader_QML.exe`，
  共用 `OCR_VoiceWorker.exe`；两套 latest 指针分开，互不覆盖。
- 另有 PowerShell 薄封装 `build_qml.ps1`（等价于 `--ui qml`，支持
  `-NoCuda` / `-SkipTests` / `-SyncModels` / `-Tag`）。

### 4.2 新 spec（`OCR_Reader_Qml.spec`）

- 入口：`qml_entry.py`（与 `web_entry.py` 同构：`apply_runtime_limits` → `freeze_support` →
  `bootstrap.initialize()` → `--self-test` 调 `qt_qml.release_gui_check.gui_check()` →
  `qt_qml.main.main()`）。
- 数据：`(qt_qml/qml, 'qt_qml/qml')`，**不收** `qt_web/web`。
- `_QT_KEEP` 另一张白名单（25 个 DLL，按 QtQuick + FluentWinUI3 插件 DLL 的 PE 导入表
  可达闭包实测）：保留 core/gui/widgets/network/opengl/qml/qmlmeta/qmlmodels/
  qmlworkerscript/quick/quickcontrols2（Basic/FluentWinUI3/Fusion/impl）/quickeffects/
  quicklayouts/quickshapes/quicktemplates2/svg、pyside6.abi3 / pyside6qml.abi3、
  `opengl32sw.dll`；**剔除** WebEngine 系（`qt6webenginecore.dll` 194 MiB、
  `qt6webenginewidgets.dll`、`qt6webchannel.dll`）与 3D/Charts/Pdf/Multimedia/Test 等。
- `PySide6/qml/**` 的处理与旧 spec 相反：保留实测导入闭包
  （`QtQml/{Models,WorkerScript}`、`QtQuick/{Effects,Layouts,Shapes,Templates,Window}`、
  `QtQuick/Controls/{Basic,FluentWinUI3,Fusion,impl}` 及 `QtQml`/`QtQuick`/
  `QtQuick/Controls` 容器直接文件）；剔除其他演示/测试模块、
  `QtQuick/Shapes/DesignHelpers`（Qt Designer 插件，连同其专用 DLL）与
  `plugins/qmltooling/`；翻译 `.pak` 只留中英文，`.qm` 与 devtools 资源剔除。
- `no_weights` / 权重外置 / `--no-cuda` 逻辑两者共用（spec 里同构一份，
  `build_web.py` 的 `check_weights()` / `assert_cpu_only_config()` 共用）。

### 4.3 自检

- `tools/verify_web_release.py` 保持不动（`tests/test_release_verify_skips.py` 的 AST
  锚点仍基于它）；两端共用的常量与 `mark_skipped()` 抽到
  `tools/release_verify_common.py`，目前由 QML 验证器引用。
- 新增 `tools/verify_qml_release.py`：`qml_engine_loads`、`fluent_style_present`、
  `mica_capable`、`qml_pages`、`no_webengine_dlls`、`qml_runtime_present`、
  `qml_modules_present`、`qml_assets`、`web_assets_excluded`、
  `gui_no_webengine_modules`、`gui_imports`、`worker`、`mp3_encoder`、
  `microphone_listing`、`size_bytes`、`deferred_checks`（同款语义）。
- 默认构建（不拷模型）仍 `ok=true`：3 项模型检查与 5 项推理/会话门进 `deferred_checks`
  （其中 5 项同时写 `skip_reasons`），不判失败，与 web 版同语义。

## 5. 老 UI 冻结策略

- `qt_web/web/**`：**只修 bug，不加功能**。改了就 bump `index.html` 的 24 处 `?v=`。
- `qt_web/api.py`、`qt_web/main.py`：只做一件事——`do_*` 改为转发 `app_actions`（等价重构，行为不变）。
- 每个阶段结束跑全量测试 + `smoke_gui.py`；web 版 17 项自检保持不变。

## 6. 测试与守门

| 测试 | 守什么 |
| --- | --- |
| `tests/test_actions_parity.py` | Web / AppActions / QmlBridge 三份动作名集合一致；动作名缺失立刻红 |
| `tests/test_ui_isolation.py` | `qt_qml` 不 import QtWebEngine/QtWebChannel；`qt_web` 不 import QtQuick；`core`/`controllers` 不 import PySide6 |
| `tests/test_build_modes.py`（扩展） | `--ui` 解析、`web` 默认、QML 分支产物/CPU 反向断言/`--expect-models` 开关 |
| `tests/test_package_size.py`（扩展） | QML spec 的 `_QT_KEEP` 与 `PySide6/qml` 白名单、WebEngine/调试插件剔除 |
| `tests/test_qml_release_verify.py`（新） | `release_verify_common` 行为 + QML 验证器 AST 断言 + 自检入口结构 |
| 反向验证 | 每个新守门都要回退一次验证会变红（KB-GOT-015） |

## 7. 分阶段（每阶段可单独停，且都能回滚）

| 阶段 | 内容 | 产出 | 风险 |
| --- | --- | --- | --- |
| **P0** | Win11 Fluent 最小验证原型（`prototype/qml_win11/`，**已完成**：1,622 行、首帧 1,048.7 ms、WS 193.5 MB、`mica_readback=2`、深浅色截图 4 张） | 启动/内存/代码量/观感 四组数据 | 零（不动现有代码） |
| **P1** | `controllers/app_actions.py` 抽取；`WebApi.do_*` 转发；parity 守门（**已完成** 2026-12-23：动作层落地，`tests/test_actions_parity.py` 7 项守门；全量 unittest 725 项 OK（skipped=1），`smoke_gui` 与 `probe_voice_result`/`probe_tooltip`/`render_check_voice_page` PASS，3 组反向验证全 PASS） | 老 UI 行为不变，动作只有一份 | 中：要全量测试 + 反向验证 |
| **P2** | `qt_qml/` 骨架：`main.py`（Mica 窗口）+ `bridge.py` + 首页 + 设置·主题（**已完成** 2026-12-23：`bridge.py` 266 + `shell.py` 388 + `main.py` 267 行 + `qml/**` 1,611 行；真实后端接线，首页五张卡与主题页接 `api.state`/`api.call`；全量 unittest 750 项 OK（skipped=1）；`tools/probe_qml_gui.py`：`mica_readback=2`、state 顶层键 14、动作 54、QML 警告 0、无 WebEngine 模块/子进程、深浅截图 4 张色种 461–779、退出码 0；3 组反向验证 PASS） | 最小可运行新 UI | 低（只新增） |
| **P3** | 逐页迁移 6 页面 + 7 设置页签，每页配 parity 守门（**P3a 已完成 2026-12-23**：翻译 / 文字转语音 / 关于三页迁入 `qt_qml/qml/{TranslatePage,TtsPage,AboutPage}.qml`（302 / 653 / 138 行；`qml/**` 合计 2,720 行），`Main.qml` 596 行、占位只留 `voice_input`；接 `translate` / `speak` / `tts_preview` / `tts_export` / `pick_folder` / `open_folder` 6 个动作与 `translate-result` / `tts-progress` / `tts-export-done` 3 个事件，QML 动作集合 12 → 18（`tests/test_actions_parity.py:26-33`）；新增 `tests/test_qml_pages.py` 11 项；全量 unittest 761 项 OK（skipped=1）；`tools/probe_qml_gui.py` 扩到 5 页 × 深浅 10 张截图（色种 458–719）、`mica_readback=2`、state 14 键、动作 54、QML 警告 0、退出码 0；2 组反向验证 PASS；**P3b 已完成 2026-12-23**：语音输入页 `VoicePage.qml` 1,298 行（按住说话 / 识别结果只读+编辑+`hotwords_learn` 学习 / 识别设置折叠卡：三档识别方式、分段与整轮静音、麦克风+刷新、三档引擎、模型+加载、闲置退出/释放、三个输出开关）与置顶悬浮麦克风 `VoiceFloat.qml` 197 行（`Qt.Tool|Frameless|StaysOnTop|DoesNotAcceptFocus`，点击开始/停止、可拖动），`shell.py` 388 → 410 行（`show/hide_voice_float` 真推 `voice-float` 运行时事件，见 `qt_qml/shell.py:208-229`），`qml/**` 合计 4,225 行、`Main.qml` 606 行（占位文案整体移除）；QML 动作集合 18 → 25（+`asr_start/asr_stop/asr_state/asr_load_model/asr_devices/hotwords_learn/set_config`）；`tests/test_qml_pages.py` 11 → 16 项；全量 unittest 766 项 OK（skipped=1）；探针扩到 6 页 × 深浅 12 张截图（语音页色种 867–871）、推 `asr-state`/`asr-result` 断言 `busy`/追加语义/编辑态、悬浮窗显示与隐藏均通、QML 警告 0、退出码 0；2 组反向验证 PASS；**P3c-1 已完成 2026-12-23**：设置前 3 个页签迁入 `qt_qml/qml/{SettingsFuncTab,SettingsVoiceTab,SettingsHotkeyTab}.qml`（826 / 637 / 436 行）+ 复用件 `SettingSwitch.qml`（47）/ `SettingNumber.qml`（46），`ThemePage.qml` 238 → 256 行（页签默认 `func`，`trans`/`recog`/`hotwords` 仍留占位），`qml/**` 合计 4,225 → 6,235 行；QML 动作集合 25 → 31（+`set_mode_enabled` / `set_config_nested` / `set_hotkey` / `reset_hotkeys` / `hotkey_capture_start` / `hotkey_capture_end`）；`tests/test_qml_pages.py` 16 → 28 项；全量 unittest 778 项 OK（skipped=1）；探针扩到 15 张截图（+3 个设置页签深色），实测功能页 `set_mode_enabled` 翻转再还原、`set_config_nested` 写回临时配置且读回一致、语音页 `backend` / `voiceList` 与 `state` 对齐、按键页 `capture` 成对 + 冲突键被拒（`与 func2_read 冲突`）+ `set_hotkey` 改到 `f10` 再还原 `f6`、QML 警告 0；2 组反向验证 PASS；**P3c-2a 已完成 2026-12-23**：翻译设置与识别设置迁入 `qt_qml/qml/SettingsTransTab.qml`（1,114 行，三卡：翻译模型/语言设置/OCR 翻译集成；本地在线分段切换、源/目标语言下拉（去掉「自动检测」，`langNames.slice(1)`）、5 个功能开关、行内可展开表单替代 web modal、`model-folders-changed`/`online-test-result` 事件、`doScan` 用 `res.models` 刷新）与 `SettingsRecogTab.qml`（262 行，4 个开关 `set_config{section:"recognition"}`），`ThemePage.qml` 256 → 268 行（占位只剩 `hotwords` 1 个页签），`qml/**` 6,235 → 7,622 行；QML 动作集合 31 → 42（+11：`scan_model_folders`/`open_model_folder`/`pick_file`/`add_local_model`/`enable_local_model`/`disable_local_model`/`add_online_model`/`enable_online_model`/`remove_online_model`/`test_online_model`/`test_online_config`）；`tests/test_qml_pages.py` 28 → 35 项（新增 `TransRecogTabBehaviorTest` 7 项 + `_read_code` 去注释读取器）；全量 unittest 785 项 OK（skipped=1）；探针扩到 17 张截图（+翻译/识别深色）、两项写后读回 `true`、QML 警告 0；2 组反向验证 PASS；**P3c-2b 已完成 2026-12-23**：个人词库迁入
  `qt_qml/qml/SettingsHotwordTab.qml`（411 行，两卡：正式词表 / 候选词；读用 `hotwords`，
  「保存词表」= `hotwords_save` 整体替换、「导入」= `hotwords_add` 并入去重——两个动作语义
  不同不合并；`hotwords_export` 走 `host.save_text_file` 原生另存为；候选行按权重降序 +
  `×N` 徽标，加入/忽略传 `rights:[right]`；页签常驻实例化故 `onVisibleChanged` 才读一次；
  词表 TextArea 包 Flickable，回灌后 `contentY=0` 防止长词表停在旧光标处），
  `ThemePage.qml` 268 → 264 行（**7 个设置页签全部迁完**，占位文案彻底移除），
  `qml/**` 7,622 → 8,028 行；QML 动作集合 42 → 48（+6：
  `hotwords`/`hotwords_save`/`hotwords_add`/`hotwords_export`/`hotwords_accept`/`hotwords_dismiss`）；
  `snapshot()` 的 `tts` 补 `export_dir`/`filename_pattern` 两键（`controllers/app_actions.py:1076-1077`，
  缺键空串，仍无写入方）；`tests/test_qml_pages.py` 35 → 40 项（新增 `HotwordTabBehaviorTest`
  5 项）、`tests/test_actions_parity.py` 9 → 10 项（白名单 +6、`test_snapshot_tts_export_fields`）；
  全量 unittest 791 项 OK（skipped=1）；探针扩到 18 张截图（+个人词库深色，色种 2,252），
  实测词库页 `hotwordText`/`totalCount=132`、`candidateCount=0` 与临时配置/候选池一致、
  同值 `hotwords_save` 写回后词表不变、进程内替换 `list_candidates` 渲染候选行 0 警告、
  `state.tts` 两键在位、QML 警告 0；3 组反向验证 PASS） | 功能对等的新 UI | 中：表单最多 |
| **P4** | `qml_entry.py`、`OCR_Reader_Qml.spec`、`verify_qml_release.py`、`build_web.py --ui` | 两个产物都能出 | 中：打包链路要实测（**已完成 2026-12-25**） |
| **P5** | 可选：把 `qt_web` 里的平台服务搬到 `qt_shared/` | 目录职责诚实 | 低（纯改名） |

**建议停在 P0 做完再拍板**：如果 Fluent 版实测的代码量没降到预期，就不继续 P1。

## 8. 风险与未决

1. **`FluentWinUI3` 许可（2026-12-23 已核实）**：随 PySide6 分发，目录内无独立 LICENSE
   （`PySide6/qml/QtQuick/Controls/FluentWinUI3/` 只有 41 个 `.qml` + `qmldir`）。它属 Qt
   自有模块内容：`pyside6_essentials-6.12.0.dist-info/METADATA` 声明
   `License: LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only`，该 dist-info 的 `licenses/`
   目录只有 `LicenseRef-Qt-Commercial.txt`。本项目 GPLv3，与三选一许可无冲突。
2. **仅 Win11**：Mica 要 build ≥ 22621。若仍需兼容 Win10，得给 Win10 一条降级路径（无 Mica 时普通实色）。
3. **观感差异（2026-12-24 浅色修复后）**：`FluentWinUI3` 风格不等于逐像素的 WinUI 3。
   已修：CJK 字体回落宋体（`QFont.insertSubstitutions` → 微软雅黑 UI）、滑块刻度与自绘
   WinUI 轨道/圆点、滑块「图标 + 左侧固定宽数值 + 拇指上方气泡」数据展示（保留各滑块
   语义格式，不强制百分比）、浅色强调色 `#005FB8`、卡片/控件填充与导航选中层次、按钮
   `success/warn` 中性文字色、QML 内 emoji 全部换 Fluent 单色字形。仍保留的近似：Qt
   `TextArea` 底边使用 `textarea-background.png`（深灰底边）、`ComboBox` 高度 31–32
   逻辑像素与 Win11 略有差异、深色强调色暂保持 `#0078D4`。
4. **打包体积与模块清单**：P4 已按实测的 DLL/QML 导入闭包定下
   `_QT_KEEP`（25 项）与 `PySide6/qml` 白名单（见 §4.2）；新增 QML 模块或更换
   PySide6 版本后须重跑 `--ui qml` 完整打包，让 `gui` 自检确认 QML 引擎仍能加载。
5. **`qt_web` 命名与职责混装**：P5 之前，`qt_qml` 会 import `qt_web.*` 的平台服务，属已知债务。
6. **P3 当前边界（P3c-2b + 2026-12-24 语音稳定性修复之后）**：首页 / 设置 / 翻译 / 文字转语音 / 关于 / 语音输入 6 页
   已接真实 `api.state` / `api.call`，**占位文案已整体移除**；设置里 **7 个页签已全部迁完**
   （功能/语音/按键/主题/翻译/识别/个人词库，`ThemePage.qml:259-262` 实例化
   `SettingsHotwordTab`）。
   悬浮麦克风已接（`VoiceFloat.qml` + `voice-float` 事件），尺寸回到老版 88×100
   （58×58 圆形图标区 + 11px 状态文字），**独立顶层窗口**（`transientParent: null`，
   主窗最小化/关闭到托盘时不跟着隐藏）、**背景透明**（底板 `card` 不填充，只保留
   圆形底座 + 下方文字，与老 Web 悬浮窗一致），录音阶段 5 根竖条跟随真实麦克风电平
   （`qt_qml/shell.py` 把 `VoiceSession.level` 转成 `asr-level` 运行时事件）波动，
   启动/停止/识别/加载显示旋转弧线，待机显示斜线麦克风；且**置顶守卫已迁入**
   `qt_qml/shell.py`：复用 `qt_web/window_topmost.py` 的 `ForegroundWatcher` /
   `ensure_visible_on_top` / `raise_topmost`，悬浮窗显示时启动、隐藏时停止，
   休眠唤醒 / 屏幕变化 / 拖动松手时强制重申置顶（KB-WEB-011）。
   主窗关闭生命周期按用户口径改为「关闭主窗只隐藏到托盘，不关闭麦克风悬浮窗」：
   `Main.qml` 的 `onClosing` 在 `allowClose` 为假时 `close.accepted = false; win.visible = false`；
   `qt_qml/main.py` 设 `setQuitOnLastWindowClosed(False)`（且不把 `QQuickWindow.closing`
   直接连到 Python 槽，PySide6 无法转换 `QQuickCloseEvent*`）。托盘用 Qt 自带
   `QSystemTrayIcon` 提供「显示主窗口 / 退出软件」；只有托盘「退出软件」走
   `shell.quit_app()` → `shutdown()` 隐藏悬浮窗、卸载置顶守卫与唤醒过滤器并 `app.quit()`。
   模型目录轮询仍未接到新 UI。
   新 UI 的 `QmlBridge.push` 用 `STATE_EVENTS` 白名单决定是否让 `state` 缓存失效（见 `qt_qml/bridge.py:44-57`）；
   `voice-float` 与 `asr-level` 都是**运行时事件**，不进 `snapshot()`，也不让状态缓存失效。
7. **`state.tts` 的导出两键（P3c-2b 已补，仍无写入方）**：`snapshot()` 的 `tts`
   （`controllers/app_actions.py:1065-1078`）现含 `export_dir` / `filename_pattern`
   （缺键空串，`qt_web/web/js/pages/tts.js:87,96` 与 `TtsPage.qml::init()` 读的就是它们）。
   两套 UI 都把导出目录/文件名当**本页临时值**、不做 `set_config` 落盘，所以这两键
   目前只有「用户手工写进 config.yaml」一种来源；要不要加写入方（导出后回填配置）
   是一个待拍板的产品决策，不属于 P3 范围。
8. **`probe_qml_gui.py` 的消息处理器旧写法会把警告吞掉**：原来写裸 `QtDebugMsg` / `QtInfoMsg`，
   PySide6 没有这两个常量——真出现 Qt 警告时 handler 抛 `NameError`，`qt_messages` 反而不记录。
   P3a 改成 `QtMsgType.QtDebugMsg` / `QtMsgType.QtInfoMsg` 并带上 `file`/`line` 后，
   实测 10 页截图 + 事件推送全程 `qt_messages == []`、stderr 也 0 警告。

## 变更记录

- 2026-12-23 初稿：双 UI 架构、动作层抽取、双打包方案、分阶段与守门测试。
- 2026-12-23 修订：把「不复刻旧视觉」改为「保留旧版排版 + 换 Win11 视觉」（用户最终口径）；
  P0 原型完成并实测（代码量 1,622 行、首帧 1,048.7 ms、WS 193.5 MB、Mica 回读 2、深浅色均验证），
  数据与已知问题见 `prototype/qml_win11/README.md`。
- 2026-12-23 P1 完成：§7 标记 P1 已完成——`controllers/app_actions.py` 落地 54 个动作与
  `snapshot()`（host 协议、无 Qt 导入），`WebApi.do_*` 改为转发薄壳；全量 unittest 725 项 OK
  （skipped=1），GUI 冒烟与 3 项探针 PASS，3 组反向验证全 PASS。
- 2026-12-23 P2 完成：§7 标记 P2 已完成——新建 `qt_qml/`（`main.py` 267 / `bridge.py` 266 /
  `shell.py` 388 行 + `qml/**` 1,611 行），`QmlBridge` 暴露 `state`（缓存）/`call`/`event`，
  `QmlWindowShell` 接真实 `AppController`/`VoiceSession`/`TranslationManager`；首页五卡与
  设置·主题接 `api.state`/`api.call`（12 个动作）。新增 `tests/test_qml_bridge.py`、
  `tests/test_ui_isolation.py`，`tests/test_actions_parity.py` 扩到三方一致 + QML 动作名校验；
  全量 750 项 OK（skipped=1）。`tools/probe_qml_gui.py` 实测 Mica=2、state 14 键、动作 54、
  QML 警告 0、无 WebEngine 模块与子进程、4 张截图色种 461–779、退出码 0；3 组反向验证 PASS。
  §8 补 P2 当前边界（其余页面/悬浮窗/托盘留 P3）。
- 2026-12-23 P3a 完成：翻译 / 文字转语音 / 关于三页迁入正式 QML UI。新增
  `qt_qml/qml/TranslatePage.qml`（302 行，含照抄 `components.js:415-432` 的 9 语言表）、
  `TtsPage.qml`（653 行，三张卡；语音列表按 `state.voices[backend]` 重建）、
  `AboutPage.qml`（138 行，四组特性卡）；`Main.qml` 580 → 596 行（三页实例化，
  占位只留 `voice_input`）。接入动作 6 个（translate / speak / tts_preview / tts_export /
  pick_folder / open_folder）、事件 3 个（translate-result / tts-progress / tts-export-done），
  QML 动作集合 12 → 18。新增 `tests/test_qml_pages.py`（11 项：文件存在 + Main 实例化 +
  动作白名单 + 事件比较式 + 无「原型」字样 + 语言表）；`tools/probe_qml_gui.py` 扩到
  5 页 × 深浅 10 张截图（色种 458–719）并真实推送三类事件断言页面属性（译文写入、
  progress 0.5、导出目录回填 `C:\tmp`），`translate`/`tts_export` 空文本均返回 `ok:False`；
  顺手修了探针消息处理器 `QtDebugMsg` NameError 的潜伏 bug。实测全量 unittest 761 项 OK
  （skipped=1）、`probe_qml_gui.py` 退出码 0 / QML 警告 0、`smoke_gui.py` `ok:true`；
  2 组反向验证 PASS（`restored: True identical: True`）。§8 更新边界并记 `state.tts`
  缺 `export_dir`/`filename_pattern` 两键（留 P3c）。
- 2026-12-23 P3b 完成：语音输入页 + 悬浮麦克风迁入正式 QML UI。新增
  `qt_qml/qml/VoicePage.qml`（1,298 行：按住说话用 `onPressed/onReleased` 映射
  `asr_start`/`asr_stop`；识别结果只读/编辑切换 + `hotwords_learn` 的 `raw→final` diff 学习；
  识别设置折叠卡覆盖三档识别方式、分段/整轮静音、麦克风枚举与刷新、三档引擎、模型与加载、
  闲置退出/释放、三个输出开关，`busy` 时按 `voice.js:531-542` 禁用联动）与
  `qt_qml/qml/VoiceFloat.qml`（197 行：`Qt.Tool|FramelessWindowHint|WindowStaysOnTopHint|
  WindowDoesNotAcceptFocus`，右下角就近摆放、可拖动）。`qt_qml/shell.py` 388 → 410 行：
  `show_voice_float`/`hide_voice_float` 从空占位改为推 `{"type":"voice-float","visible":bool}`
  （`qt_qml/shell.py:208-229`），启动按 `asr.floating_window` 推一次。`Main.qml` 596 → 606 行，
  占位文案整体移除。QML 动作集合 18 → 25；`tests/test_qml_pages.py` 11 → 16 项（新增悬浮窗
  置顶标志、`voice-float` 推送、asr 事件接线）；`tools/probe_qml_gui.py` 扩到 6 页 × 深浅
  12 张截图（语音页色种 867–871），真实推 `asr-state`/`asr-result` 断言 `busy`、追加语义
  （`第一段\n第二段`）与编辑态往返，悬浮窗 show/hide 均通且**全程不调 `asr_start`**（不开麦克风）。
  实测全量 unittest 766 项 OK（skipped=1）、探针退出码 0 / QML 警告 0、`smoke_gui.py` `ok:true`；
  2 组反向验证 PASS（`restored: True identical: True`）。§8 记置顶守卫（`ForegroundWatcher`）
  未迁，留 P4 前补。
- 2026-12-23 P3c-1 完成：设置页前 3 个页签迁入正式 QML UI。新增
  `qt_qml/qml/SettingsFuncTab.qml`（826 行：5 个功能开关走 `set_mode_enabled`、两条队列
  开关走 `set_config(tts/*_queue_mode)`、功能3 冷却/相似度 70–95 滑杆（`Math.round(simValue)/100`）
  /稳定帧/短句阈值、漫画与游戏三参数、推理设备 `ocr.device`，九处数值输入各挂 300 ms 防抖
  `Timer`）、`SettingsVoiceTab.qml`（637 行：来源切换、SAPI 角色筛选由 `state.voices.sapi`
  的 `gender - age` 动态去重生成、语音列表按角色过滤、Edge 列表、音色/语速/音量滑杆、
  测试文本 + 试听 `speak`；`sapiVoiceCount` 暴露给守门）、`SettingsHotkeyTab.qml`（436 行：
  6 行键帽按 web 顺序，`Keys.onPressed` 捕获，ESC 取消不写配置，`hotkey_capture_start` 与
  `hotkey_capture_end` **计数相等**由守门断言，恢复默认用按钮两步确认替代 QML 弹窗）。
  复用件新增 `SettingSwitch.qml`（47）/ `SettingNumber.qml`（46）。
  `ThemePage.qml` 238 → 256 行：页签默认值 `theme` → `func`，`Main.qml` 的 `settingsTab`
  同步改 `func`，探针里显式切 `theme` 再截图故既有断言不破；`trans`/`recog`/`hotwords`
  仍渲占位「该页签将在后续版本迁移至新界面」。`qml/**` 4,225 → 6,235 行；QML 动作集合
  25 → 31（+`set_mode_enabled` / `set_config_nested` / `set_hotkey` / `reset_hotkeys` /
  `hotkey_capture_start` / `hotkey_capture_end`）；`tests/test_qml_pages.py` 16 → 28 项
  （含防抖 `interval: 300` ≥ 10 / 页内错误行 / 键帽成对性 / 剩下 3 页签仍占位）。
  `tools/probe_qml_gui.py` 606 → 788 行：12 → 15 张截图，实测 `set_mode_enabled(game)`
  翻转 → QML `gameOn` 跟随 → 还原、`set_config_nested(ocr.func3.stable_frames)` 写临时配置
  且 `_cfg_top()` 读回一致、语音页 `backend`/`voiceList` 对齐 `state`、按键页 capture 成对
  且冲突返回 `{'ok': False, 'error': '与 func2_read 冲突'}`、`set_hotkey` 改到空闲键 `f10`
  再还原 `f6`。实测全量 unittest 778 项 OK（skipped=1）、探针 `QML_PROBE_OK`（`mica=2`、
  state 14 键、动作 54、QML 警告 0、退出码 0）、`smoke_gui` `ok:true`；2 组反向验证 PASS
  （`restored: True identical: True`）。§8 更新只剩 3 个页签，并把 `FluentWinUI3` 许可
  从「待核实」改成实测结论。
- 2026-12-23 P3c-2a 完成：设置页的翻译设置与识别设置两个页签迁入正式 QML UI。新增
  `qt_qml/qml/SettingsTransTab.qml`（1,114 行：三卡「翻译模型 / 语言设置 / OCR 翻译集成」，
  本地/在线分段切换，本地模型面板只有 下拉/添加/禁用/打开文件夹/重新扫描（与 web 一致，
  **不设删除按钮**，故不用 `remove_local_model`），在线模型新增改用**卡内可展开行内表单**
  替代 web modal，源/目标语言下拉去掉「自动检测」（`langNames.slice(1)`，真实索引 +1），
  5 个功能开关走 `set_config(translation/*_enabled)`，两个下拉变更走
  `set_config(translation/source_lang|target_lang)`，`Connections.onEvent` 处理
  `model-folders-changed` 与 `online-test-result`（失败结果可「复制错误信息」→ `copy_text`），
  `doScan` 用 `res.models` 重建列表）与 `SettingsRecogTab.qml`（262 行：4 个 `SettingSwitch`
  写 `set_config{section:"recognition", key, value}`，默认 `*_copy=false`、`*_read=true`，
  写失败把开关拨回原值并在页内显示 danger 文本）。`ThemePage.qml` 256 → 268 行：接入两页签，
  占位只剩 `hotwords`。`qml/**` 6,235 → 7,622 行；QML 动作集合 31 → 42（+11 个模型/文件动作）。
  `tests/test_qml_pages.py` 28 → 35 项（`TransRecogTabBehaviorTest` 7 项，并新增 `_read_code`
  去块/行注释读取器——反向验证第 ② 组曾因文件头注释里写着 `section:"recognition"` 而假绿）。
  `tests/test_actions_parity.py` 白名单同步扩 11 项。`tools/probe_qml_gui.py` 788 → 912 行，
  12 → 17 张截图（+`shot-settings-trans-dark.png` 1377×889 / `shot-settings-recog-dark.png`），
  实测翻译页 `local_count` / `online_count` / `source` / `target` / `nav` 与 `state` 一致、
  识别页 4 开关属性与 `state` 一致，同值 `set_config` 写后 `api.call("state")` 读回 `true`
  （`api.state` 是桥接层缓存，只在 `STATE_EVENTS` 推送时失效，见 `qt_qml/bridge.py:92-106`），
  QML 警告 0、退出码 0。实测全量 unittest 785 项 OK（skipped=1）、`smoke_gui` `ok:true`；
  2 组反向验证 PASS（`restored: True identical: True`）。`scan_model_folders` 是同步阻塞调用，
  扫描期间「扫描中…」文本不会重绘（长时间目录扫描时窗口短暂无响应，属已知取舍）。
- 2026-12-23 P3c-2b 完成：设置页最后两个缺口——个人词库页签与 `state.tts` 导出两键。新增
  `qt_qml/qml/SettingsHotwordTab.qml`（411 行，两卡「正式词表 / 候选词（待确认）」）：
  - 读：`hotwords` 是唯一数据来源（`api.state` 没有词表字段），页签常驻实例化故用
    `onVisibleChanged` 切到本页才读一次；payload 回灌文本域与候选列表，文本域
    `listArea.text` 显式回写（TextArea 的 `text` 绑定被用户输入打断）；
  - 写：`hotwords_save{hotwords: [...]}`（保存词表 = 整表替换）与 `hotwords_add{text}`
    （导入 = 并入去重）**是两个动作，不合并**（settings.js:1241-1259）；
    `hotwords_export` 走 `host.save_text_file` 原生另存为并显示返回的 `path`；
  - 候选：按权重降序的 `candidateList` 用 `Repeater` 渲染行内控件（`wrong → right` +
    `×weight`），加入/忽略传 `rights: [right]`；失败在页内 `Theme.danger` 行显示；
  - 词表 TextArea 外包 `Flickable`（`contentHeight: listArea.implicitHeight`）：单用
    TextArea 时程序化改写 `text` 后内容停在旧光标处（实测截图从「中拉机」开始），
    且 TextArea 没有可写的 `contentY`（试过 `listArea.contentY=0` 被 QML 报
    `Cannot assign to non-existent property "contentY"`）；包 Flickable 后回灌即 `contentY=0`，
    截图确认从「裸铜线」开头显示。
  - `ThemePage.qml` 268 → 264 行：`SettingsHotwordTab` 实例化（`:259-262`），占位文案
    「该页签将在后续版本迁移至新界面」**彻底删除**；7 个设置页签全部迁完。`qml/**`
    7,622 → 8,028 行；QML 动作集合 42 → 48（+6 个 hotwords 动作）。
  - `controllers/app_actions.py` 唯一改动：`snapshot()` 的 `tts` 补
    `export_dir` / `filename_pattern`（`:1076-1077`，缺键空串）；`defaults.yaml` 与两套 UI
    都不写这两个键（web 的 `tts.js:87,96` 以前读到的也是 undefined），要不要加写入方待拍板。
    `tests/test_actions_parity.py` 9 → 10 项（新增 `test_snapshot_tts_export_fields`：
    默认配置得空串、配置有值得原样返回），白名单 +6 项 hotwords 动作。
  - `tests/test_qml_pages.py` 35 → 40 项：`SETTINGS_TABS`/`SETTINGS_TAB_ACTIONS` 加词库页；
    新增 `HotwordTabBehaviorTest` 5 项（动作集、payload 回灌用正则锚定字段名、保存/导入/导出
    语义、候选传 `modelData.right`、页内报错与无 Dialog）；原「占位文案仍显示」测试改为
    `test_no_tab_placeholder_left`（断言占位彻底移除、7 个页签键仍在）。反向验证第 ③ 组踩坑：
    首版正则用 `res\.\w+` 把字段名吃掉，改成 `res\.hotwords` / `res\.candidates` 后才红。
  - `tools/probe_qml_gui.py` 912 → 1,009 行：17 → 18 张截图（+`shot-settings-hotwords-dark.png`
    1377×889、色种 2,252）；实测 `hotwordText` / `totalCount=132` / `candidateCount=0` 与
    临时配置、候选池一致；同值 `hotwords_save` 写回后临时配置词表 132 条不变；候选池为空，
    验证候选行渲染用**进程内**替换 `hotword_learning.list_candidates`（不落盘、`finally` 还原）
    喂 1 条假候选 → `candidateCount=1`、QML 警告 0、还原后回 0；`state.tts` 两键在位；
    全程不调 `hotwords_accept`/`hotwords_dismiss`/`hotwords_learn`（会改真实候选文件
    `models/asr/hotword_candidates.json`）。3 组反向验证 PASS（`restored: True identical: True`）。
  - 实测全量 unittest 791 项 OK（skipped=1）、`smoke_gui` `ok:true`、探针退出码 0 / QML 警告 0；
    `config.yaml` sha256 仍为 `54e64562…3fd1b`（4,478 字节，未改）；编码全部无 BOM + LF。
- 2026-12-24 修 Bug：**新 QML 界面里点「功能1·触发」框选，屏幕上完全没有遮罩**（KB-SEL-007，
  详见 `KNOWLEDGE/screenshot-selector.md` §8）。现象极具误导性：鼠标能拖、Esc 能取消、
  `select()` 返回的物理 bbox 完全正确、`paintEvent` 也在执行，但像素一点不变；同一个
  `qt_ui/selector.py` 在老 Web UI 里正常。
  - 根因：`qt_qml/main.py:26` 为 DWM Mica 设的进程级 `QT_QPA_DISABLE_REDIRECTION_SURFACE=1`
    会让 Qt 给该进程内**每个**顶层窗口加上 `WS_EX_NOREDIRECTIONBITMAP`
    （实测 `ex=0x00200088`）。带该样式位的窗口没有 DWM 重定向表面，内容只能由
    DirectComposition 呈现；而 `_ScreenShade` 是 QWidget + QPainter 光栅绘制。
  - 实测数据（同一脚本、只看目标区域 luma，基准 ~211）：无 env 的纯 `QApplication` → 62.1；
    无 env + QML 普通窗口 → 62.2；`make_app()` + `Main.qml`（env=1）→ 212.3；
    纯 `QApplication` 仅设 env → 211.0。即「只要设了这个 env，遮罩就不上屏」。
  - 两条死路：窗口建完再用 `SetWindowLongPtr` 清样式位被 Windows 拒绝
    （`GetLastError()=87 ERROR_INVALID_PARAMETER`，同一窗口清 `WS_EX_TOOLWINDOW` 却能成功）；
    删掉 env 则主窗口 Mica 丢失、QML 变成白底白字（截图 `p23_main.png`）。
  - 修法（只动界面层 `qt_ui/selector.py`，`core/`、`controllers/`、web 前端、QML 全未改）：
    Qt 是**每次建窗各读一次**该变量，故新增 `_create_native_window_without_redirection_flag()`，
    在 `_ScreenShade.__init__` 里临时摘掉 env 并强制创建 HWND，`finally` 还原。结果遮罩
    `ex=0x00000088`、主窗口仍 `0x00200100` 且 `backdrop` 回读 2、Mica 正常。
  - 守门：`tests/test_selector.py` 6 → 8 项（建窗时刻 env 必须缺席且建完还原；遮罩 HWND
    不得带 `WS_EX_NOREDIRECTIONBITMAP`）。反向验证移除修复调用后 2 项 FAIL
    （`AssertionError: 2097152 != 0`），`restored: True identical: True`。
  - 实测全量 unittest 793 项 OK（skipped=1）、`smoke_gui` `ok:true`、`probe_qml_gui.py`
    `QML_PROBE_OK`（`qt_messages=[]`、18 张截图、动作 54 / state 14 键）。
  - 排查纪律教训：**别用 `paintEvent` 打桩当判据**——打桩会改变绘制时序，中途出现过
    「paints=12 但屏幕不暗」的假绿，据此做的 p5–p17 对照结论全部作废；判据只用像素。
  - `config.yaml` 本轮未被改动（前后 sha256 均为 `3FF171D4…2F0`，4,500 字节），
    但该值与此前记录的 `54e64562…3fd1b`（4,478 字节）不同——文件 `LastWriteTime`
    为 11:40:54，早于本轮排查，系期间应用自身保存所致。
- 2026-12-24 浅色模式 Win11 视觉保真修复（用户批准 A①/B①/C①/D①；改动前整项目备份到
  `OCR模块化项目_备份_20261224_153915`，444 文件 / 7.85 MB）：
  - **字体**：QML 的 `font.family` 只能设单一字体，`Segoe UI Variable Text/Display` 缺 CJK
    字形时 Qt 回落到宋体。`qt_qml/main.py:49-53` 新增 `install_font_substitutions()`，对
    `Segoe UI Variable Text/Display/Variable` 调 `QFont.insertSubstitutions(...,
    ["Microsoft YaHei UI", "Microsoft YaHei"])`，在 `make_app()`（`:218`）里
    `QApplication` 之后调用。守门用子进程 `QTextLayout("文字转语音", font).glyphRuns()`
    实测中文 `rawFont().familyName()` 为 `Microsoft YaHei UI` 而非 `SimSun`。
  - **滑块**：Qt FluentWinUI3 的 `Slider` 在 `stepSize >= EPS` 时会用 Repeater 画上下两排
    刻度（浅色 `#9C000000`），Win11 滑块没有刻度。新增共享组件
    `qt_qml/qml/AppSlider.qml`（现 147 行，继承 `Slider`，接口不变）：4px 圆角轨道、未填充
    `Theme.controlStrongFill`、已填充 `Theme.accent`、20px 白环 + 强调色内圆（hover 14px /
    pressed 8px / disabled 10px），`background`/`handle` 全自绘，无 tick/Repeater。
    6 处替换：`TtsPage.qml:397,425`、`SettingsFuncTab.qml:490`、
    `SettingsVoiceTab.qml:456,487,518`。浅色 `shot-tts-light.png` 滑块区域实测无
    `(99,99,99)` 刻度色，轨道 `(140,140,140)`、已填充 `(0,95,184)`。
  - **滑块数据展示（对照 Windows 11 设置页，2026-12-24 补充）**：`AppSlider.qml:16-32`
    新增 `glyph` / `valueWidth` / `valueFormatter` / `displayValue` / `valueBubbleVisible`；
    左侧固定宽列显示 `[Fluent 图标][当前值]`（数值右对齐，轨道与拇指按 `leftPadding` 偏移，
    拖动时不抖），`:113-147` 用 `Popup` 在拇指正上方显示同值气泡，`:123` 绑定
    `pressed || hovered || activeFocus`（移出/松开隐藏），气泡 x 随 `visualPosition` 并
    限制在滑块宽度内；`Theme.qml:50-52` 新增 `tooltipFill`（深 `#2B2B2B` / 浅 `#FFFFFF`）、
    `tooltipStroke`、`tooltipText`。6 处全部接入，语义格式保持原样、不强制百分比：
    `TtsPage.qml:399-402` 语速 `\uEC4A` / `:427-430` 语调 `\uE9E9` 整数格式；
    `SettingsVoiceTab.qml:458-461` 音色 `\uE8D6`、`:489-492` 语速 `\uEC4A` 整数格式、
    `:520-523` 音量 `\uE767` 仍 `(v/100).toFixed(2)`（标签仍「音量（0.0 到 1.0）」，
    落盘仍 `/100`）；`SettingsFuncTab.qml:492-495` 相似度阈值 `\uE9E9` 仍
    `(v/100).toFixed(2)`；页面尾部重复的数值 `Text` 已全部移除。
  - **浅色 token 与导航层次**：`Theme.qml:12` `accent` 改为 `dark ? "#0078D4" : "#005FB8"`；
    `:29` `cardFill` 浅色 0.72 → 0.70；`:35` `controlFillHover` 浅色改 `Qt.rgba(1,1,1,0.50)`
    （WinUI `ControlFillColorSecondary` light）；`:38-40` 新增 `controlStrongFill`
    （深白 0.545 / 浅黑 0.447）、`navSelectedFill`（深白 0.0605 / 浅黑 0.055）、
    `navHoverFill`（深白 0.0941 / 浅黑 0.03）；`NavItem.qml:20-21` 改用后两者。
    `qt_qml/main.py:46,101-102` 新增 `LIGHT_ACCENT = "#005FB8"`，`_palette()` 在浅色且
    默认 `#0078D4` 时替换，使 FluentWinUI3 原生控件（Switch/Button 等）强调色同步；深色与
    非默认系统强调色不变。像素实测首页浅色侧栏 `(249,249,249)`、选中导航 `(235,235,235)`、
    主按钮 `(0,95,184)`。
  - **按钮**：`Btn.qml:28-37` `labelColor` 去掉 `success`/`warn` 语义色分支，二者回归
    `palette.buttonText`，仅保留 `primary` 强调填充白字与 `danger` 红字；`tone` 接口与调用点
    不变。
  - **emoji 清理与 Fluent 字形**：`VoicePage.qml:559-579` 按住说话改 `\uE720` + 文本；
    `:663-692` 编辑/结束编辑 `\uE70F`/`\uE72E`、保存 `\uE74E`、复制 `\uE8C8`、清空
    `\uE74D`；`:801-815` 识别方式选中态改强调色填充 + `Theme.textOnAccent` 白字。
    `SettingsFuncTab/VoiceTab/HotkeyTab/RecogTab` 的 `⚠`、`SettingsFuncTab:287,295` 与
    `SettingsTransTab:1085,1099` 的 `📖/🎮`、`SettingsHotwordTab:88-150` 与
    `SettingsTransTab:224-448` 状态前缀 `❌/✅/🔌/⚠️` 全部去除；`SettingsTransTab:65`
    `🟢/⚪` 改单色 `●/○`；保留 `已导出到 ` 等既有测试依赖文案。
  - **探针与守门**：`tools/probe_qml_gui.py` 截图 18 → 21，在 `_round("light")` 后补
    `shot-settings-func-light.png` / `shot-settings-voice-light.png`，并移动鼠标悬停
    `ttsRateSlider` 截 `shot-slider-hover-light.png`、断言 `hovered` / `valueBubbleVisible`
    / `displayValue == "5"` / 移出后气泡隐藏。新增
    `tests/test_qml_win11_visual.py` 12 → 17 项（字体行为、浅色调色板、无裸 Slider、6 处
    AppSlider、Theme token（含 tooltip）、NavItem、Btn 中性色、全 QML 无 emoji、VoicePage
    字形与选中态、滑块图标/格式化函数/气泡/无重复尾部数值/语义格式断言）。
    反向验证 5 组（首轮：字体/滑块/主题 token/emoji/按钮 tone）+ 5 组（滑块气泡/内联布局/
    语义格式/图标/tooltip token）均按预期 FAIL，`restored: True identical: True`。
    实测全量 unittest 810 项 OK（skipped=1）、`smoke_gui` `ok:true`、`probe_qml_gui.py`
    `QML_PROBE_OK`（`qt_messages=[]`、21 张截图、`slider_hovered=true`、动作 54 / state 14 键）；
    `config.yaml` 本轮脚本/测试未写入（探针全部用临时 Config），但 16:11:40 该文件被外部
    改写（`similarity_threshold` 0.85 → 0.84，4,500 字节，sha256 `3e7bac24…ce4e`），
    与探针运行时间（16:36/16:43）不符，系运行中的旧 QML 实例/用户操作所致。
    `qt_web/` 与 `core/`、`controllers/` 一行未改。
- 2026-12-24 结果区可复制 + 文本框顶部对齐 + 功能说明改悬浮提示（用户批准的方案 v2）：
  - **首页识别结果可复制**：`Main.qml` 结果区由不可选 `Text` 改为只读可选 `TextArea`
    （`objectName: "homeResultArea"`，`readOnly: true` / `selectByMouse: true` /
    `wrapMode: TextArea.Wrap` / `verticalAlignment: Text.AlignTop`，保留占位
    「识别结果将显示在这里…」与清空/复制按钮，外层 `ScrollView` 提供内部滚动）。
    鼠标框选、Ctrl+C / Ctrl+A 走 Qt 原生；右键菜单用 FluentWinUI3 自带的
    `Impl.TextEditingContextMenu`（`TextArea.qml:42`），未自建。复制按钮仍走既有
    `copyResult()` → `copy_text`（`controllers/app_actions.py`），状态栏回
    「已复制识别结果到剪贴板」。
  - **顶部对齐**：FluentWinUI3 `TextArea.qml:33` 写死 `verticalAlignment: Text.AlignVCenter`，
    短文本会竖直居中。全部 6 处 `TextArea` 显式加 `verticalAlignment: Text.AlignTop`：
    `Main.qml` 结果区、`TranslatePage.qml` 原文/译文、`TtsPage.qml` 输入、
    `VoicePage.qml` 识别结果、`SettingsHotwordTab.qml` 正式词表。
  - **统一悬浮说明 `InfoTip.qml`**（新组件）：18px `\uE946` 图标，`HoverHandler` +
    `activeFocusOnTab`（键盘可达）+ 150 ms `Timer`；独立 `Popup`（`parent: root`、
    `closePolicy: Popup.NoAutoClose`、`focus: false`、`modal: false`），颜色用
    `Theme.tooltipFill/Stroke/Text`，最大宽 320 自动换行（`Text.Wrap`）；水平用
    `root.mapToItem(null,0,0)` 与 `root.Window.width` 双向夹紧，靠近窗口顶端时翻到下方
    （`sceneY - height - 8 < 4`）。`text === ""` 时宽高 0，不占位。暴露
    `readonly property bool tipVisible: tip.visible` 供探针断言。
  - **接入点**：`IconBtn.qml` 的 `tip`、`SettingSwitch.qml` 新增可选 `tip`（210px 固定
    标签列内紧跟 `InfoTip`，开关不被推歪）、`SectionHead.qml` / `FuncCard.qml` 的 `desc`、
    `Main.qml` 页头 `pageMeta[].desc` → `objectName:"pageDescTip"`、「所有功能共用此结果区，
    显示最近一次识别结果」→ `objectName:"resultScopeTip"`；翻译/TTS/语音/设置各页的动态说明
    （`page.sourceHint` / `page.modeText` / `page.engineCaption` / `page.deviceHintText`）
    也改走 `InfoTip`，不再有常显 `Text`。
  - **`FuncCard.qml` 排版**：说明图标从标题行移到右上角纵向列（`Qt.AlignTop | Qt.AlignRight`，
    徽章在其下），窄卡片的功能名恢复 2 行内、不再被图标挤压换行。
  - **保留常显**：按钮/标签/标题/当前值、动态状态与错误/进度/计数、空状态提示
    （「暂无候选。在语音页识别后修改结果并点「保存修改」…」）、输入框占位符（个人词库长
    占位缩为「每行一条」，完整格式进正式词表 tooltip）、关于页内容、侧栏标语、语音页
    的 `deviceStatusText` / `modelStatus` / `modelPathText`。
  - **PySide6 读枚举的坑**：`QQuickTextEdit::VAlignment` / `WrapMode` 未注册元类型，
    `QObject.property()` 直接抛 `Can't find converter`。各页面把文本框对齐值转成 int
    暴露（`resultAreaVerticalAlignment` / `inputVerticalAlignment` /
    `outputVerticalAlignment` / `textAreaVerticalAlignment` /
    `outputAreaVerticalAlignment` / `listVerticalAlignment`），探针按 `32 == Qt.AlignTop` 断言。
  - **守门与实测**：`tests/test_qml_win11_visual.py` 17 → 28 项（新增 TextArea 全量
    AlignTop、首页结果区属性/复制链路、InfoTip 组件与接入点、清单说明字符串不得出现在
    任何可见 `Text` 块、动态说明绑到 InfoTip、状态/占位符仍可见）；`tools/probe_qml_gui.py`
    21 → 22 张截图（+`shot-info-tip-hover-light.png`）、check 139 → 166，实测 6 个
    TextArea 对齐值全为 32、注入结果后 `copyResult()` 剪贴板回读一致（前后备份/恢复剪贴板）
    且状态栏文案/`kind` 正确、悬停 `pageDescTip` 与复制按钮提示显隐正确、`qt_messages` 空。
    全量 unittest 821 项 OK（skipped=1）、`smoke_gui` `ok:true`；反向验证 4 组
    （结果区退回 `Text` / 删一处 AlignTop / 恢复一条常显描述 / 改掉 InfoTip 字形）均按预期
    FAIL，`restored: True identical: True`。`config.yaml` 本轮未被写入；`qt_web/`、`core/`、
    `controllers/` 一行未改。
- 2026-12-24 设置页补配置管理条（导入配置 / 导出配置 / 恢复全部默认设置）：
  - **漏迁点**：老 Web 设置页底部有常驻 `.config-footer`（`settings.js:1366-1372`），
    QML `ThemePage.qml` 只有页签行与各页签内容，三按钮完全缺失。新增
    `qt_qml/qml/ConfigBar.qml`（215 行，`objectName: "configBar"`），由 `Main.qml`
    放在内容区与状态栏之间、`visible: win.page === "settings"`，切页签不消失。
  - **动作与弹窗确认**：`import_config` / `export_config` / `reset_defaults` 已在
    `controllers/app_actions.py:723-753`。导出 `export_config {}`（后端 `pick_save_path`
    原生另存为，`cancelled` 静默）。导入先 `pick_file { filter: "配置文件 (*.yaml *.yml)" }`
    （`未选择` 静默）再弹确认框，确认后 `import_config { path, confirmed: true }`；恢复
    点按钮弹确认框，确认后 `reset_defaults { confirmed: true }`。曾做成热键页那种
    「点一次变确认态、3 秒超时」的两步按钮，用户反馈看不到确认提示，改为弹模态框。
    新增通用 `qt_qml/qml/ConfirmDialog.qml`（150 行，WinUI ContentDialog 风格）：
    `modal: true` + `Overlay.modal` 遮罩、圆角 `Theme.rCard`、底色/描边
    `Theme.dialogFill`/`Theme.dialogStroke`（`Theme.qml` 新增两个 token）；标题、正文、
    按钮文案与老 Web `confirmReset`（settings.js:31-47、105、115）一致（「恢复全部默认设置」
    +「将用 defaults.yaml 完整覆盖当前 config.yaml。正在进行的录音和扫描会停止，模型
    文件不会删除。」+「确认恢复」；导入为「导入配置」+「导入内容将完整覆盖当前配置，并
    立即生效。当前录音和扫描会停止。是否继续？」+「确认导入」）。只有点确认才发
    `confirmed()`；取消 / 右上角关闭按钮 / Esc 发 `cancelled()`；`closePolicy:
    Popup.CloseOnEscape`，点遮罩不误关。成功 `statusText`（`Theme.success`）/ 失败
    `Theme.danger` 仍在配置条内显示。
  - **刷新**：`api.call` 成功即 `stateChanged`，7 个设置页签中 6 个原有监听；补
    `SettingsHotwordTab.qml` 的 `stateChanged`（`_stateRefreshing` 防 `refresh()` 递归、
    `dirty` 防覆盖未保存编辑），导入含 `asr.hotwords` 的文件后词库页即时刷新。
  - **顺带修复阻断 Bug**：`Main.qml` 的 `clearResult()` 原会调后端 `clear_result`，
    而 `controllers/app_actions.py:160` 把 `voice.session` 置 `None`（`qt_web/voice_session.py:83`
    的 `self.session += 1` 随即 `TypeError`），导致「先清空结果再导入/恢复默认」失败且配置
    只写一半。QML 清空改为只清本地结果区、不再调该动作；`tests/test_actions_parity.py`
    `EXPECTED_QML_ACTIONS` 移除 `clear_result` 并加 `reset_defaults`/`import_config`/
    `export_config`。`controllers/` 与 `qt_web/` 一行未动（缺陷根因仍留在后端，
    老 Web 与探针末尾直接调该动作同样会触发，后续需在后端修复）。
  - **探针与守门**：`tests/test_qml_pages.py` 40 → 46 项（`ConfigBarTest` 3 项守按钮/动作
    集合/弹窗确认与文案，`ConfirmDialogTest` 2 项守模态遮罩/安全关闭与信号语义，
    `HotwordStateRefreshTest` 1 项）；`tests/test_qml_win11_visual.py` 28 → 29 项（补
    `clearResult` 不得调 `clear_result` 与 `test_dialog_tokens`）。`tools/probe_qml_gui.py`
    check 166 → 204、截图 22 → 23（新增 `shot-config-confirm-dark.png`）：点
    `configExportBtn`（替换 `api.pick_save_path` 为临时路径）读回 YAML 与内存配置一致；
    `configResetBtn` 弹出确认框（标题/正文/确认按钮文案、`confirmKind=reset`、弹框未关时
    配置未变），点 `confirmCancelBtn` 关闭且不执行，再点恢复 → 点 `confirmOkBtn` 恢复默认
    热键且保留 `asr.hotwords`；`configImportBtn` 先 `pick_file` 弹确认框，取消不执行，再点
    导入 → 确认后把临时配置还原为导出前原样；`configBar` 首页不可见/设置页可见。
    探针在临时配置副本里把 `tts.rate` 设为 5（不碰仓库 `config.yaml`），使「滑块展示 5」
    与「恢复默认后配置确有变化」两项断言不再依赖本机配置碰巧的取值。
    全量 unittest 828 项 OK（skipped=1）、`smoke_gui` `ok:true`；反向验证 4 组（去掉
    `modal: true` / 恢复默认绕过弹窗直接执行 / 取消也发 `confirmed()` / 去掉
    `confirmed: true`）均按预期 FAIL，`restored: True identical: True`。
    `qml/**` 8,675 行（27 个文件），`Main.qml` 625 行、`SettingsHotwordTab.qml` 430 行、
    `Theme.qml` 83 行。
- 2026-12-24 修语音稳定性回归（`KNOWLEDGE/voice-stability-report.md` §9）：
  - QML 接回休眠唤醒：`qt_qml/main.py` 装 `QAbstractNativeEventFilter` → 共用
    `PowerMonitor`，`shell.py` 连接 `voice` / `hotkey_engine` / 悬浮窗置顶重申，退出卸载。
  - `VoicePage` / `VoiceFloat` 处理 `asr-delivery` 并给自动输入引导；`VoiceFloat` 按主窗
    `anchorScreen` 多屏定位；`clear_result` 不再清 `voice.session`，`VoiceSession._next_session`
    兜底；手动翻译改看 `outcome.ok`。
  - 悬浮窗置顶守卫接入 `ForegroundWatcher`；按用户口径关闭主窗只隐藏到托盘、保留悬浮窗，
    托盘 `QSystemTrayIcon`「显示主窗口 / 退出软件」管理生命周期（`onClosing` + `allowClose`，
    `setQuitOnLastWindowClosed(False)`，显式退出 `quit_app()` → `shutdown()` 隐藏悬浮窗并卸载钩子）。
  - 新增 `tests/test_qml_lifecycle.py`，扩充 `test_qml_pages.py` 46 → 52、`test_sleep_resume.py`
    11 → 14、`test_actions_parity.py` / `test_keepalive_restart.py` 各 +1；全量 unittest 840 项
    OK（skipped=1）、`smoke_gui` `ok:true`、`probe_qml_gui.py` `QML_PROBE_OK`（`qt_messages=[]`）；
    真实 Windows QML 窗口 `PostMessageW` 实测 `voice._needs_reconnect` 与关闭生命周期；
    15 组反向验证（逐项回退→FAIL→恢复字节一致→PASS）全通过。`test_external_models.py` 的
    已删方法扫描跳过任意层级的 `.cache` / `__pycache__` / `build` / `dist`（避免本地 baseline
    备份里的 `.cache` 误报）。
- 2026-12-24 悬浮麦克风窗还原老版尺寸并接回真实电平波动：
  - 尺寸 `96×104` → 老版 `88×100`（圆角 18，内部 58×58 圆形图标区 + 下方 11px 状态文字）；
    `VoiceFloat.qml` 用 QML `Canvas` 移植老 Web `VoiceGlyph.paintEvent()` 的 58×58 坐标与算法：
    待机画带斜线麦克风、`starting`/`stopping`/`recognizing`/`loading` 画旋转弧线、
    `recording` 画 5 根声波竖条；条高 `2 + 30 * ((v - 0.025) / 0.975) ** 0.55`，
    上升平滑 `0.65`、下降 `0.3`，超过 250 ms 无新电平向 0 衰减，独占 5 帧历史，
    静音收成 5 个点。配色跟随 QML 主题（`Theme.accent` / `Theme.textSecondary`）。
  - 波形按全局 `phase === "recording"` 驱动（**不限来源**，主窗口发起录音时也波动）；
    现有 `recording`（`source === "float"`）仍只决定提示文案与点按接管语义，`hint` 与
    `asr-delivery` 短提示行为不变。动画 `Timer`（33 ms）只在可见且活跃阶段运行，
    隐藏或回到 `idle` 立即停止并清零电平/历史/旋转相位。
  - `qt_qml/shell.py` 在 `attach_api()` 连接 `VoiceSession.level`，新增
    `_on_voice_level(level)` 推 `{"type": "asr-level", "value": ...}`（夹紧 0..1、拦 NaN、
    仅悬浮窗显示意图或可见且未退出时转发）。`asr-level` 是运行时事件，不加入
    `QmlBridge.STATE_EVENTS`、不触发 `state` 缓存失效、不写 `snapshot()`、不新增动作。
  - 守门：`tests/test_qml_pages.py` 52 → 56 项（新增悬浮窗尺寸/波形算法/计时器静态项、
    `asr-level` 转发与运行时事件约束、`VoiceFloatLevelForwardingTest` 行为项）；
    `tests/test_qml_lifecycle.py` 扩充实测 88×100、主窗口来源录音三帧电平
    （起始 0 → 中间升高 → 静音/超时衰减）、`recognizing` 旋转相位推进、`idle`/隐藏停表清零；
    `tools/probe_qml_gui.py` 检查项同步扩展（截图仍 23 张、`qt_messages=[]`）。全量 unittest
    844 项 OK（skipped=1）、`smoke_gui` `ok:true`、`probe_qml_gui.py` `ok:true`；6 组反向验证
    （尺寸改回 96×104 / 删 `voice.level` 连接 / 删 `asr-level` 分支 / 冻结历史数组 / 禁用计时器 /
    `asr-level` 误入 `STATE_EVENTS`）全部 FAIL → 恢复字节一致 → PASS。
- 2026-12-24 修悬浮麦克风窗跟随主窗隐藏、背景变黑（用户反馈）：
  - 独立顶层窗口：`VoiceFloat.qml` 显式 `transientParent: null`。之前在 `Main.qml` 的
    `ApplicationWindow` 里声明为子 `Window`，Qt 自动把它挂到主窗 `transientParent` 下
    → Win32 owned window（`GetWindow(hwnd, GW_OWNER)` 非 0），主窗最小化时 Windows
    连所属窗口一起隐藏（`QWindow.isVisible()` 仍是 True，所以单看 Qt 可见性会漏掉）。
    清空后 owner=0，实测主窗最小化与关闭到托盘（`allowClose=false` 隐藏）时悬浮窗
    `IsWindowVisible` 都保持 True。
  - 透明背景：老版 Web 悬浮窗的圆角卡片底色/描边从未画出来，屏幕上只有 58×58 圆形
    麦克风底座 + 下方文字，圆角外透出桌面；QML 版之前用深色 `Qt.rgba(0.137,0.149,0.169,0.96)`
    填满整块圆角卡片，在透明窗口上就成了一块黑底。改为 `card` 透明、`border.width: 0`；
    待机斜线空隙改用 Canvas `destination-out` 擦出（原实现拿 `card.color` 当擦除色，
    卡片透明后会把底色填回黑块）；圆形底座保持深色 `#293139` / 描边 `#4d5a62`。
  - 守门：`tests/test_qml_pages.py` 56 → 57 项（新增
    `test_voice_float_is_independent_and_has_transparent_background`：断言
    `transientParent: null`、`card` 透明/无边框/无深色填充、`destination-out` 擦除）；
    `tests/test_qml_lifecycle.py` 真加载验证 `transientParent() is None`、窗口自身抓图
    顶部空白区 `alpha=0` / 圆形底座 `alpha=255`、`win.showMinimized()` 后悬浮窗仍可见；
    `tools/probe_qml_gui.py` 增加 `voice_float_transient_none` /
    `voice_float_native_owner_zero` / `voice_float_bg_alpha` /
    `voice_float_survives_minimize` 检查项（截图仍 23 张、state 14 键、动作 54、
    `qt_messages=[]`）。
  - 验证：全量 unittest 845 项 OK（skipped=1；本机 IDE helper 常驻进程占用大量 commit，
    单进程全跑在收尾加载 ONNX 时触发「页面文件太小 / bad allocation」，按文件前缀分三批
    `discover` 全部通过：257 + 415 + 173 = 845）、`smoke_gui` `ok:true`、
    `probe_qml_gui.py` `ok:true`；真实 Windows 屏幕抓取（红色 QML 背景窗口垫底）悬浮窗
    圆角外与顶部空白像素为纯红背景、圆形底座不透明，主窗最小化后悬浮窗仍在屏幕上；2 组
    反向验证（删 `transientParent: null` / 恢复深色卡片填充）均 FAIL → 恢复字节一致 → PASS。
- 2026-12-25 P4 完成：QML 版独立打包链路落地并实测产出可用发布包。
  - 新增 `qml_entry.py`（与 `web_entry.py` 同构的冻结入口，`--self-test` 调
    `qt_qml.release_gui_check.gui_check()`）、`OCR_Reader_Qml.spec`（双 Analysis/EXE/COLLECT，
    按实测导入闭包定 `_QT_KEEP` 25 项 DLL 与 `PySide6/qml` 白名单；GUI 排除
    WebEngine/WebChannel/torch/funasr；worker 排除 PySide6/rapidocr/onnxruntime/llama_cpp 及
    `qt_qml.*`，保留自检所需的 `qt_web.release_worker_check`）、
    `qt_qml/release_gui_check.py`（冻结进程内真实 `make_app`/`load_window`，校验
    `FluentWinUI3` 样式、Mica 回读 2、6 个页面、悬浮窗、图标、目录、音色、MP3 编码、
    可选 `--test-models`；退出前 `shell.shutdown()` + `allowClose` + `os._exit`）、
    `tools/release_verify_common.py` 与 `tools/verify_qml_release.py`、
    `QML_RELEASE.md`、`build_qml.ps1`。
  - `build_web.py` 增加 `--ui web|qml|both`（默认 `web` 行为不变）与 `build_qml_release()`：
    `OCR_Reader_Qml.spec` → `dist/Qml-<stamp>[-cpu]/OCR_Reader_Qml/`、
    `build/latest-qml-release.txt`、`tools/verify_qml_release.py`；QML 版 EXE 名为
    `OCR_Reader_QML.exe`，共用 `OCR_VoiceWorker.exe`；CPU 分支同语义删 CUDA EP/清单并
    固定 `ocr.device: cpu`，默认不拷权重，`--expect-models` 只由 `--sync-models` 控制。
  - 首次实测抓到真实缺陷：QML spec 的 worker excludes 误把 `qt_web.release_worker_check`
    排掉，打包成功但 `worker` 自检 `ModuleNotFoundError: No module named
    'qt_web.release_worker_check'`（`no report`），验证器判 `worker=false`；修正 spec 并
    补守门（`tests/test_package_size.py::QmlSpecTest.test_qml_spec_source_assets_and_excludes`
    解析 worker Analysis 的 excludes），反向验证（回退后该测试 FAIL、恢复字节一致后 PASS）。
  - 守门与测试：`tests/test_build_modes.py` +6（`QmlBuildModeTest`）、
    `tests/test_package_size.py` +7（`QmlSpecTest`）、
    `tests/test_packaging_hiddenimports.py` +1（QML spec 覆盖翻译后端）、
    新增 `tests/test_qml_release_verify.py`（公共模块行为 + QML 验证器 AST + 自检入口结构）；
    相对路径相关 71 项全 OK；6 组反向验证 + 1 组 worker excludes 反向验证全部
    FAIL → 恢复字节一致 → PASS。
  - 实测构建：`py -3.14 build_web.py --ui qml` 产出
    `dist/Qml-20261225-010517/OCR_Reader_Qml/`（7,510 文件 / 3.11 GiB，不含模型；
    `OCR_Reader_QML.exe` 18.8 MiB、`OCR_VoiceWorker.exe` 94.3 MiB；Qt6 DLL 23 个、
    `PySide6/qml` 仅 `QtQml`/`QtQuick`、`FluentWinUI3` 860 个文件、无 WebEngine 文件、
    `gpu_runtime` 11 个 CUDA DLL），`release-test.json` `ok=true`（27 项 checks 全 true；
    8 项 deferred：3 模型 + 5 推理/会话，5 项写 `skip_reasons`）；GUI 自检
    `fluent_style_present`/`qml_engine_loads`/`mica_capable`（回读 2）/6 页/`voice_float`/
    `state_ok` 全 true；worker 自检 `ok=true`、枚举 7 个输入设备。
  - 真实 `config.yaml` 前后 sha256 均为 `13660ecb73705e37…`；老 Web 进程 PID 31224
    仍在运行；未执行任何 git 写操作。