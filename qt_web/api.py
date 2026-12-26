"""WebEngine 前端 ↔ Python 后端桥接。

设计：
- JS 侧只有一个入口 ``api.request(action, payloadJson, callback)``，全部动作
  走 JSON 字符串，返回也是 JSON 字符串，避免 QWebChannel 参数类型摩擦。
- 后端 → 前端推送统一走 ``event`` Qt 信号（payload 为 JSON 字符串），
  QWebChannel 会自动把它暴露成 JS 里的 ``api.event.connect(...)``。
- 后端（core / controllers / services）一行不改，这里只做「翻译官」。

54 个动作与状态快照的实现已搬到 UI 无关的 ``controllers/app_actions.py``
（``AppActions``）；这里保留 ``WebApi.do_*`` 转发薄壳、Qt/WebChannel 适配与
启动期定时器。动作清单见 WebApi._dispatch。
"""
import json
import os
import threading
import copy
import collections
import yaml
from typing import Any, Dict, Optional

from PySide6.QtCore import QObject, Signal, Slot, QTimer
from utils.paths import model_drop_root

from core.config_manager import load_defaults, validate_config
from core.model_manager import ModelManager
from controllers.app_actions import AppActions
from controllers.modes import (
    MODE_ATTRS,
    MODE_TO_ATTR,
    MODES,
    ONE_SHOT_MODES,
    QUEUE_MODES,  # noqa: F401 —— 历史导入路径的再导出，测试与外部脚本在用
    queue_mode_default,  # noqa: F401 —— 同上（F 项守门测试从 api 导入）
)
from qt_web.hotkeys import normalize_hotkey
from qt_web.modes import enabled_map, queue_mode_map
from qt_web.one_shot import OneShotGuard

# **页面模式清单与两张属性映射的唯一来源是 `controllers/modes.py`**
# （KB-PERF-044 D）。这里保留同名导入，历史 `from qt_web.api import MODE_TO_ATTR`
# 的调用方不受影响；`api.py` 与 `main.py` 的同向/反向命名约定见那边的注释。
#
# 队列模式默认值同样来自 `controllers/modes.py::queue_mode_default`（唯一来源是
# defaults.yaml）——历史上两个入口各写一份字面量，同一个键读出两个值（F 项）。

# 当前 MainWindow 的 AppController；历史入口保留（main.py 仍会写它），
# 动作层已改为经 host.app 取控制器，不再依赖这个全局。
_CURRENT_APP = None

# 启动期延后调用（QTimer.singleShot）与推送记录。生产环境就是真正排队；
# 测试里靠它们观察「启动时是否真的排了模型检测」。
_qtimer_calls = []
# 最近若干条推送，仅供调试与测试观察。
#
# **必须有上限**（KB-PERF-027）：原来是无界 list，每条推送永久留一份 dict。
# 扫描模式下 push_status 每帧一条（0.3~0.4 s/帧），长时间扫描会持续增长。
# 保留最近 200 条足以覆盖调试需求，同时把内存钉死在常量级。
_PUSH_HISTORY_MAX = 200
_pushed = collections.deque(maxlen=_PUSH_HISTORY_MAX)


def _later(delay_ms, callback):
    _qtimer_calls.append(delay_ms)
    QTimer.singleShot(delay_ms, callback)


class WebApi(QObject):
    """暴露给 JS 的唯一对象：channel.objects.api"""

    # 后端推送（JSON 字符串：{"type": "...", ...}）
    event = Signal(str)

    def __init__(self, win, one_shot_guard=None):
        super().__init__()
        self.win = win
        self.app = win.app
        self.config = win.config
        self.translation_manager = win.translation_manager
        self.bridge = win.bridge
        self.router = win.router
        self._asr_loading = False
        # 一次性识别（func1/func2）的「进行中」占位守卫（G，KB-PERF-044）。
        # 必须在主线程占位再起线程，否则快速连点会并发跑两帧 OCR（KB-PERF-025）。
        # 守卫可注入（one_shot_guard），测试里换成同步 spawn 即可脱离 Qt 跑。
        self._one_shot = one_shot_guard or OneShotGuard(ONE_SHOT_MODES)
        self._model_scan_snapshot = None
        # 模型目录轮询：语音页/设置页才需要「目录一有变化就刷新」，
        # 其它页面只是空转（每轮 registry.scan + ModelManager.scan）。
        # 页面不可见时降到 30 秒一次；切回语音/设置页时由 NavBridge 触发立即扫描。
        self._model_scan_timer = QTimer(self)
        self._model_scan_timer.setInterval(3000)
        self._model_scan_timer.timeout.connect(self._scan_model_folders)
        self._model_scan_timer.start()
        # S3（KB-PERF-043）：首扫不要抢在窗口出现之前。0 延迟会在事件循环第一
        # 轮就跑 registry.scan + ModelManager.scan，推迟窗口绘制。延后到界面立起来
        # 之后；用户若立刻切到语音/设置页，NavBridge 会同步触发一次扫描，不会空着。
        _later(800, self._scan_model_folders)
        _later(1200, self._check_model_health)
        # 设备探测预热（KB-PERF-031）：首次 probe 要 ~332 ms（import onnxruntime
        # + nvidia-smi），放到后台线程，完成后推事件刷新设置页的下拉框。
        #
        # **延后 1.5 s 再触发**：实测后台 import onnxruntime 会因 Python 导入锁
        # 给主线程带来约 +41 ms 干扰（`tools/bench_warmup_interference.py`）。
        # 数值不大，但启动期本来就在抢时间，等界面先立起来更稳。
        _later(1500, self._warm_devices_async)
        # 麦克风列表：**启动时不枚举**（KB-PERF-038）。
        # 首次 `import sounddevice` + 枚举设备实测约 378 ms（KB-PERF-016 冷启动表），
        # 而结果只给一个下拉框用。现在改为延后到界面立起来之后再枚举，
        # 完成后推 `asr-devices` 事件——前端 voice.js 早就订阅了这个事件
        # 并会重渲染下拉框，因此**不需要改前端**。
        self._input_devices = []
        self._actions = AppActions(self, one_shot_guard=self._one_shot)
        _later(900, self._refresh_input_devices_async)

    @property
    def actions(self) -> AppActions:
        """动作层实例（懒创建，兼容 ``WebApi.__new__`` 的最小测试实例）。"""
        actions = getattr(self, "_actions", None)
        if actions is None:
            actions = AppActions(self)
            self._actions = actions
        return actions

    def _warm_devices_async(self):
        """后台预热设备探测，完成后推 `ocr-devices`（KB-PERF-031）。"""
        def worker():
            try:
                from core import device_manager

                if device_manager.cached_selectable_devices() is not None:
                    return          # 已预热过（例如 OCR 引擎先加载了）
                devices = device_manager.list_selectable_devices()
                payload = [
                    {"value": d.get("id", ""),
                     "label": device_manager.device_display_name(d)}
                    for d in devices
                ]
                _later(0, lambda: self._push(
                    {'type': 'ocr-devices', 'devices': payload}))
            except Exception as exc:  # noqa: BLE001
                print(f'[设备列表] 预热失败: {exc}')

        threading.Thread(target=worker, name='DeviceWarmup', daemon=True).start()

    def _refresh_input_devices(self):
        """同步枚举麦克风（保留给「刷新设备」按钮等显式调用）。"""
        try:
            from core.audio_capture import input_devices

            self._input_devices = input_devices()
        except Exception as exc:  # noqa: BLE001
            print(f'[麦克风] 设备列表加载失败: {exc}')
            self._input_devices = []
        return self._input_devices

    def _refresh_input_devices_async(self):
        """后台枚举麦克风，完成后推 `asr-devices`（KB-PERF-038）。

        首次 `import sounddevice` + `query_devices()` 约 378 ms，
        放在启动主线程上会明显拖慢首屏。前端 voice.js 已订阅
        `asr-devices` 并重渲染下拉框，所以这里推事件即可，无需改前端。
        """
        def worker():
            try:
                devices = self._refresh_input_devices()
                _later(0, lambda: self._push(
                    {'type': 'asr-devices', 'devices': list(devices or [])}))
            except Exception as exc:  # noqa: BLE001
                print(f'[麦克风] 后台枚举失败: {exc}')

        threading.Thread(target=worker, name='MicEnum', daemon=True).start()

    def _set_model_scan_active(self, active: bool):
        """页面切换时调节模型目录轮询频率（3000ms 快 / 30000ms 慢）。"""
        interval = 3000 if active else 30000
        if self._model_scan_timer.interval() != interval:
            self._model_scan_timer.setInterval(interval)
        if active:
            self._scan_model_folders()

    def _scan_model_folders(self):
        try:
            self.win.voice.registry.scan()
            self._model_manager().scan()
            payload = {'type':'model-folders-changed', 'asr':self.do_asr_models({}), 'models':self._models_state()}
            signature = json.dumps(payload, sort_keys=True, ensure_ascii=False)
            if signature != self._model_scan_snapshot:
                self._model_scan_snapshot = signature
                self._push(payload)
            return {'ok':True}
        except Exception as exc:
            print(f'[模型扫描] {exc}')
            return {'ok':False,'error':str(exc)}

    def _check_model_health(self):
        """启动后检查外置模型目录，缺什么就推给前端提示（不阻塞启动）。

        权重不进安装包，模型一律放在 EXE 同级的 `模型/` 与 `models/` 下；
        这里给出的是**绝对路径**提示，方便用户直接把文件夹拖到对应位置。
        """
        try:
            from core.asr_service import SUPPORT_MODEL_DIRS, _is_model_dir
            from utils.paths import app_root

            root = app_root()
            asr = self.do_asr_models({})
            models = [m for m in (asr.get('models') or []) if m.get('available')]
            missing = []
            if not models:
                missing.append(str(root / '模型' / '语音'))
            missing += [path for path in SUPPORT_MODEL_DIRS.values() if not _is_model_dir(path)]
            payload = {
                'type': 'models-missing',
                'missing': missing,
                'root': str(root),
                'message': '缺少模型文件，语音识别不可用。请把模型放到上述文件夹后重试。',
            }
            if missing:
                print('[模型检查] 缺少外置模型: ' + ', '.join(missing))
                _later(500, lambda: self._push(payload))
            return payload
        except Exception as exc:  # noqa: BLE001
            print(f'[模型检查] 失败: {exc}')
            return {'missing': [], 'error': str(exc)}

    # ================= 对 JS 的唯一入口 =================

    @Slot(str, str, result=str)
    def request(self, action: str, payload_json: str) -> str:
        """JS: api.request(action, payloadJson, cb) -> cb(resultJson)"""
        try:
            payload = json.loads(payload_json) if payload_json else {}
        except Exception:
            payload = {}
        try:
            result = self._dispatch(action, payload)
            if result is None:
                result = {"ok": True}
        except Exception as e:  # noqa: BLE001
            import traceback

            traceback.print_exc()
            result = {"ok": False, "error": str(e)}
        return json.dumps(result, ensure_ascii=False, default=str)

    # ================= 动作分发 =================

    def _dispatch(self, action: str, p: Dict[str, Any]) -> Optional[dict]:
        handler = getattr(self, "do_" + action, None)
        if handler is None:
            return {"ok": False, "error": f"未知动作: {action}"}
        return handler(p)

    # ================= 54 个动作：只转发到 AppActions =================

    def do_scan_model_folders(self, p):
        return self.actions.scan_model_folders(p)

    def do_open_model_folder(self, p):
        return self.actions.open_model_folder(p)

    def do_state(self, p):
        return self.actions.state(p)

    def do_set_theme(self, p):
        return self.actions.set_theme(p)

    def do_set_frost(self, p):
        return self.actions.set_frost(p)

    def do_clear_result(self, p):
        return self.actions.clear_result(p)

    def do_stop_speak(self, p):
        return self.actions.stop_speak(p)

    def do_trigger_func1(self, p):
        return self.actions.trigger_func1(p)

    def do_func2_select(self, p):
        return self.actions.func2_select(p)

    def do_func2_read(self, p):
        return self.actions.func2_read(p)

    def do_func2_clear(self, p):
        return self.actions.func2_clear(p)

    def do_toggle_scan(self, p):
        return self.actions.toggle_scan(p)

    def do_reselect_scan(self, p):
        return self.actions.reselect_scan(p)

    def do_clear_scan(self, p):
        return self.actions.clear_scan(p)

    def do_translate(self, p):
        return self.actions.translate(p)

    def do_speak(self, p):
        return self.actions.speak(p)

    def do_copy_text(self, p):
        return self.actions.copy_text(p)

    def do_tts_preview(self, p):
        return self.actions.tts_preview(p)

    def do_tts_export(self, p):
        return self.actions.tts_export(p)

    def do_pick_folder(self, p):
        return self.actions.pick_folder(p)

    def do_open_folder(self, p):
        return self.actions.open_folder(p)

    def do_pick_file(self, p):
        return self.actions.pick_file(p)

    def do_asr_start(self, p):
        return self.actions.asr_start(p)

    def do_asr_stop(self, p):
        return self.actions.asr_stop(p)

    def do_asr_state(self, p):
        return self.actions.asr_state(p)

    def do_asr_load_model(self, p):
        return self.actions.asr_load_model(p)

    def do_asr_models(self, p):
        return self.actions.asr_models(p)

    def do_asr_devices(self, p):
        return self.actions.asr_devices(p)

    def do_hotwords(self, p):
        return self.actions.hotwords(p)

    def do_hotwords_add(self, p):
        return self.actions.hotwords_add(p)

    def do_hotwords_save(self, p):
        return self.actions.hotwords_save(p)

    def do_hotwords_accept(self, p):
        return self.actions.hotwords_accept(p)

    def do_hotwords_dismiss(self, p):
        return self.actions.hotwords_dismiss(p)

    def do_hotwords_learn(self, p):
        return self.actions.hotwords_learn(p)

    def do_hotwords_export(self, p):
        return self.actions.hotwords_export(p)

    def do_set_config(self, p):
        return self.actions.set_config(p)

    def do_set_config_nested(self, p):
        return self.actions.set_config_nested(p)

    def do_set_mode_enabled(self, p):
        return self.actions.set_mode_enabled(p)

    def do_reset_defaults(self, p):
        return self.actions.reset_defaults(p)

    def do_import_config(self, p):
        return self.actions.import_config(p)

    def do_export_config(self, p):
        return self.actions.export_config(p)

    def do_set_hotkey(self, p):
        return self.actions.set_hotkey(p)

    def do_reset_hotkeys(self, p):
        return self.actions.reset_hotkeys(p)

    def do_hotkey_capture_start(self, p):
        return self.actions.hotkey_capture_start(p)

    def do_hotkey_capture_end(self, p):
        return self.actions.hotkey_capture_end(p)

    def do_enable_local_model(self, p):
        return self.actions.enable_local_model(p)

    def do_disable_local_model(self, p):
        return self.actions.disable_local_model(p)

    def do_remove_local_model(self, p):
        return self.actions.remove_local_model(p)

    def do_add_local_model(self, p):
        return self.actions.add_local_model(p)

    def do_enable_online_model(self, p):
        return self.actions.enable_online_model(p)

    def do_remove_online_model(self, p):
        return self.actions.remove_online_model(p)

    def do_add_online_model(self, p):
        return self.actions.add_online_model(p)

    def do_test_online_model(self, p):
        return self.actions.test_online_model(p)

    def do_test_online_config(self, p):
        return self.actions.test_online_config(p)

    # ================= host 协议：供 AppActions 调用的界面原语 =================

    def push(self, msg: dict):
        self._push(msg)

    def later(self, ms, fn):
        _later(ms, fn)

    def focus_main(self):
        try:
            self.win.activateWindow()
            self.win.view.setFocus()
        except Exception as e:  # noqa: BLE001
            print(f"[Web设置] 恢复网页焦点失败: {e}")

    def pick_folder(self, title, directory):
        from PySide6.QtWidgets import QFileDialog

        return QFileDialog.getExistingDirectory(self.win, title, directory)

    def pick_file(self, title, filt):
        from PySide6.QtWidgets import QFileDialog

        path, _ = QFileDialog.getOpenFileName(self.win, title, "", filt)
        return path

    def save_text_file(self, text, default_name, title):
        from PySide6.QtWidgets import QFileDialog

        path, _ = QFileDialog.getSaveFileName(self.win, title, default_name,
                                              '文本文件 (*.txt);;所有文件 (*)')
        if not path:
            return ''
        with open(path, 'wb') as fh:
            fh.write(str(text).encode('utf-8'))
        return path

    def pick_save_path(self, title, default_path, filt):
        from PySide6.QtWidgets import QFileDialog

        path, _ = QFileDialog.getSaveFileName(self.win, title, default_path, filt)
        return path or ''

    def write_clipboard(self, text):
        try:
            from PySide6.QtGui import QGuiApplication

            clipboard = QGuiApplication.clipboard()
            clipboard.setText(text)
            # 回读校验：剪贴板被其他程序占用/锁住时 setText 不一定抛异常，
            # 内容却没写进去。比较前统一换行（Windows 剪贴板会把 \n 变 \r\n）。
            def _norm(s):
                return str(s or "").replace("\r\n", "\n")

            if _norm(text) != _norm(clipboard.text()):
                return False, "剪贴板写入失败（可能被其他程序占用）"
            return True, ""
        except Exception as e:  # noqa: BLE001
            print(f"[剪贴板] 复制失败: {e}")
            return False, str(e)

    def refresh_input_devices(self):
        return self._refresh_input_devices()

    @property
    def input_devices(self):
        return self._input_devices

    # ================= 兼容转发薄壳 =================

    def _model_manager(self) -> ModelManager:
        return self.actions._model_manager()

    def _models_state(self) -> dict:
        return self.actions._models_state()

    def translation_usable(self, mode: str = "") -> bool:
        return self.actions.translation_usable(mode)

    def _build_state(self) -> dict:
        return self.actions.snapshot()

    def _push_running(self):
        self.actions._push_running()

    def _push_regions(self):
        self.actions._push_regions()

    # ================= 推送 =================

    def _push(self, msg: dict):
        _pushed.append(msg)
        self.event.emit(json.dumps(msg, ensure_ascii=False, default=str))

    def push_status(self, text: str, kind: str = ""):
        self._push({"type": "status", "text": text, "kind": kind})

    def push_result(self, text: str, status: str = "", append: bool = False):
        self._push({"type": "result", "text": text, "status": status, "append": append})

    def push_translate_result(self, text: str, error: str = ""):
        """手动翻译结果（翻译页输出框专用，不进结果区）。"""
        self._push(
            {
                "type": "translate-result",
                "ok": bool(text),
                "text": text or "",
                "error": "" if text else (error or "翻译失败：没有返回结果（请检查翻译模型是否可用）"),
            }
        )

    def push_asr_result(self, text: str):
        """语音输入识别结果（语音输入页的专用结果框）。"""
        self._push({"type": "asr-result", "text": text or ""})

    def push_scan_state(self, mode: str, running: bool):
        self._push({"type": "scan-state", "mode": mode, "running": running})

    def push_region(self, mode: str, has_region: bool):
        self._push({"type": "region-changed", "mode": mode, "has_region": has_region})
