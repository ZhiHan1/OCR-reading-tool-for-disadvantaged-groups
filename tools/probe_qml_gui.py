"""QML 正式界面的 GUI 探针（P2/P3a/P3b/P3c-1/P3c-2a/P3c-2b 守门工具，不是单元测试）。

在**隔离子进程**里真跑一次 ``qt_qml.main.load_window()``，逐项核对：

1. 窗口可见（``win.isVisible()``）；
2. DWM Mica 回读 = 2，且 ``set_frost(False/True)`` 真实切换 2 ↔ 1；
3. ``api.call("state")`` 返回 14 个顶层键、``QmlBridge.ACTION_NAMES`` 54 项；
4. 主题 / 毛玻璃往返真实写入**临时** ``config.yaml``（不碰仓库里的 config.yaml）；
5. 未知动作返回 ``{'ok': False, 'error': '未知动作: ...'}``；
6. ``result`` 事件追加/覆盖语义 + ``clearResult()`` 清空 + ``stop_speak``；
7. P3a 三页真接后端：``translate`` / ``tts_export`` 空文本返回 ``ok:False``；
   ``translate-result`` / ``tts-progress`` / ``tts-export-done`` 事件送达页面对象
   （``objectName`` 为 ``translatePage`` / ``ttsPage`` 的 QML 根项）；
8. P3b 语音页：``asr_state`` 返回含 ``phase`` 的 dict；推 ``asr-state`` 后
   页面 ``busy`` / ``statusText`` 跟着变；连推两段 ``asr-result`` 后
   ``outputText`` 是 ``第一段\\n第二段``（追加语义）；``toggleEditing()`` 能把
   ``editing`` 翻成 True。**全程不调 ``asr_start``**（会真开麦克风）；
9. 悬浮麦克风窗：推 ``voice-float{visible:true}`` 后能按 ``objectName``
   在顶层窗口里找到且可见，尺寸 88×100；推 ``asr-state(recording)`` 并注入真实
   ``voice.level`` 后波形历史在起始/中间/结束三帧发生变化（静音衰减、无新电平
   超时衰减），``recognizing`` 阶段旋转相位推进、``idle``/隐藏后计时器停止并清零；
   推 ``visible:false`` 后不可见（只验显隐与电平注入，不录音）；
10. 进程里没有 QtWebEngine 模块、没有 ``QtWebEngineProcess`` 子进程；
11. P3c-1 设置三页签（功能/语音/按键）真接后端：功能页 ``set_mode_enabled`` 翻转再
    还原、``set_config_nested`` 写回临时配置；语音页 ``backend`` / ``voiceList`` 与
    ``state.voices.sapi`` 对齐（**不点试听**，避免出声）；按键页 ``hotkey_capture_start``
    / ``hotkey_capture_end`` 成对 ok、冲突键被拒、``set_hotkey`` 改到空闲键再还原；
12. P3c-2a 翻译设置 / 识别设置真接后端：翻译页 ``localCount`` / ``onlineCount`` /
    ``sourceLang`` / ``targetLang`` 与 ``state.models`` / ``state.translation`` 对齐、
    ``switchCount`` == 5、同值 ``set_config(translation.func1_enabled)`` 返回 ok；
    识别页 4 个属性与 ``state.recognition`` 对齐、``switchCount`` == 4、
    同值 ``set_config(recognition.func2_copy)`` 返回 ok。**不调** ``scan_model_folders`` /
    ``open_model_folder`` / 任何 ``*_model`` 写动作 / ``test_online_*``；
13. P3c-2b 个人词库页签真接后端：``hotwordText`` / ``totalCount`` / ``candidateCount``
    与临时配置 ``asr.hotwords``、候选池 ``list_candidates()`` 对齐；同值 ``hotwords_save``
    写回后词表字节级不变。**不调** ``hotwords_accept`` / ``hotwords_dismiss`` /
    ``hotwords_learn``（会改真实候选文件 ``models/asr/hotword_candidates.json``）；
    并核对 ``state.tts`` 里已有 ``export_dir`` / ``filename_pattern`` 两个键；
14. 深浅两套 × 六个页面（首页/翻译/文字转语音/语音输入/关于/设置·主题）共 12 张，
    外加六个设置页签深色各 1 张（功能/语音/按键/翻译/识别/个人词库）、浅色功能/语音
    页签各 1 张、滑块悬停气泡 1 张、InfoTip 悬停 1 张与恢复默认确认弹窗 1 张，
    共 23 张截图，色种 > 50；
15. 文本框顶部对齐：6 个 TextArea 的 verticalAlignment 都是 Text.AlignTop；首页结果区
    是只读可选 TextArea，注入结果后走 ``copyResult()`` 回读剪贴板与状态栏（前后备份/
    恢复剪贴板）；悬停页面标题 InfoTip 与复制按钮 IconBtn 提示显隐正确；
16. 设置页配置管理条（ConfigBar）：仅设置页可见；导出走按钮 + 替换的原生另存为路径
    生成文件；恢复全部默认 / 导入配置都先弹模态确认框（ConfirmDialog），取消不落盘、
    点确认才执行；恢复默认保留热词；导入最终把临时配置恢复成导出前的原样；
17. Qt / QML 警告 0 条（``qInstallMessageHandler`` 捕获 + 子进程 stderr）。

用法：
    py -3.14 tools/probe_qml_gui.py

产物写在 ``%TEMP%/opencode/qml_probe/``（仓库内不落产物）。
退出码 0 表示全部通过，并通过时在最后一行打印 ``QML_PROBE_OK``。
"""
from __future__ import annotations

import ctypes
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from ctypes import wintypes

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROBE_DIR = os.path.join(tempfile.gettempdir(), "opencode", "qml_probe")
DWMWA_EXTENDED_FRAME_BOUNDS = 9
DWMWA_SYSTEMBACKDROP_TYPE = 38

user32 = ctypes.windll.user32
dwm = ctypes.windll.dwmapi
gdi32 = ctypes.windll.gdi32


# ============================================================
# 截图 / 回读（与 prototype/qml_win11/probe.py 同一口径）
# ============================================================
class _BIH(ctypes.Structure):
    _fields_ = [("biSize", ctypes.c_uint32), ("biWidth", ctypes.c_int32), ("biHeight", ctypes.c_int32),
                ("biPlanes", ctypes.c_uint16), ("biBitCount", ctypes.c_uint16),
                ("biCompression", ctypes.c_uint32), ("biSizeImage", ctypes.c_uint32),
                ("biXPelsPerMeter", ctypes.c_int32), ("biYPelsPerMeter", ctypes.c_int32),
                ("biClrUsed", ctypes.c_uint32), ("biClrImportant", ctypes.c_uint32)]


class _BI(ctypes.Structure):
    _fields_ = [("bmiHeader", _BIH), ("bmiColors", ctypes.c_uint32 * 3)]


def _print_window(hwnd, path):
    """按 HWND PrintWindow(PW_RENDERFULLCONTENT) 抓整窗（含 Mica 合成结果）。"""
    rc = wintypes.RECT()
    if dwm.DwmGetWindowAttribute(wintypes.HWND(hwnd), DWMWA_EXTENDED_FRAME_BOUNDS,
                                 ctypes.byref(rc), ctypes.sizeof(rc)) != 0:
        user32.GetWindowRect(hwnd, ctypes.byref(rc))
    w, h = rc.right - rc.left, rc.bottom - rc.top
    hdc = user32.GetWindowDC(hwnd)
    mem = gdi32.CreateCompatibleDC(hdc)
    bmp = gdi32.CreateCompatibleBitmap(hdc, w, h)
    gdi32.SelectObject(mem, bmp)
    ok = user32.PrintWindow(hwnd, mem, 2)   # PW_RENDERFULLCONTENT

    bi = _BI()
    bi.bmiHeader.biSize = ctypes.sizeof(_BIH)
    bi.bmiHeader.biWidth = w
    bi.bmiHeader.biHeight = -h
    bi.bmiHeader.biPlanes = 1
    bi.bmiHeader.biBitCount = 32
    buf = ctypes.create_string_buffer(w * h * 4)
    gdi32.GetDIBits(mem, bmp, 0, h, buf, ctypes.byref(bi), 0)

    from PySide6.QtGui import QImage
    img = QImage(buf, w, h, w * 4, QImage.Format_ARGB32).copy()
    img.save(path)
    gdi32.DeleteObject(bmp)
    gdi32.DeleteDC(mem)
    user32.ReleaseDC(hwnd, hdc)
    return bool(ok), [img.width(), img.height()]


def _color_count(path, step=3):
    from PySide6.QtGui import QImage
    img = QImage(path)
    if img.isNull():
        return 0
    colors = set()
    for y in range(0, img.height(), step):
        for x in range(0, img.width(), step):
            colors.add(img.pixel(x, y))
    return len(colors)


def _mica_readback(hwnd):
    out = ctypes.c_int(-1)
    hr = dwm.DwmGetWindowAttribute(wintypes.HWND(hwnd), DWMWA_SYSTEMBACKDROP_TYPE,
                                   ctypes.byref(out), ctypes.sizeof(out))
    return out.value if hr == 0 else None


def _pump(app, ms):
    from PySide6.QtCore import QEventLoop
    end = time.perf_counter() + ms / 1000.0
    while time.perf_counter() < end:
        app.processEvents(QEventLoop.AllEvents, 20)
        time.sleep(0.005)


# ============================================================
# 子进程：真跑一次 QML 窗口
# ============================================================
def run_child(out_path):
    sys.path.insert(0, ROOT)

    # ---- 配置隔离：必须在任何 get_config() 之前换掉全局单例 ----
    run_dir = os.path.join(PROBE_DIR, "run-%d" % os.getpid())
    os.makedirs(run_dir, exist_ok=True)
    src_cfg = os.path.join(ROOT, "config.yaml")
    tmp_cfg = os.path.join(run_dir, "config.yaml")
    if os.path.exists(src_cfg):
        shutil.copyfile(src_cfg, tmp_cfg)
    src_defaults = os.path.join(ROOT, "defaults.yaml")
    if os.path.exists(src_defaults):
        shutil.copyfile(src_defaults, os.path.join(run_dir, "defaults.yaml"))
    import core.config_manager as cm
    cm._config = cm.Config(tmp_cfg)
    # 只改临时副本：把 TTS 语速设为非默认 5，保证「滑块展示 5」与
    # 「reset_defaults 真的把偏离默认的配置改回去」两项断言不依赖本机
    # config.yaml 碰巧的取值；仓库里的 config.yaml 不动。
    try:
        cm._config.set("tts", "rate", value=5)
        cm._config.save()
    except Exception:
        pass

    # ---- 捕获 Qt / QML 警告 ----
    from PySide6.QtCore import Q_ARG, QObject, QPoint, QPointF, QMetaObject, Qt, QtMsgType, qInstallMessageHandler
    qt_messages = []
    qt_clipboard_noise = []
    _CLIPBOARD_NOISE = ("Retrying to obtain clipboard.", "Unable to obtain clipboard.")

    def _msg_handler(mode, context, message):
        # 只收警告及以上（QtDebugMsg / QtInfoMsg 是正常输出）。
        # 注意用 QtMsgType.QtDebugMsg：PySide6 没有裸的 QtDebugMsg 常量，
        # 旧写法在真出现警告时会抛 NameError，反而把警告吞掉。
        if mode in (QtMsgType.QtDebugMsg, QtMsgType.QtInfoMsg):
            return
        msg = str(message)
        # Windows 剪贴板被资源管理器/RadeonSoftware 等外部剪贴板监听器短暂占用时，
        # Qt 平台层会打这两条重试日志（不是 QML 警告，复制仍成功）。单列计数，
        # 不污染 qt_messages 的 QML 警告空断言。
        if msg in _CLIPBOARD_NOISE:
            qt_clipboard_noise.append(msg)
            return
        qt_messages.append({
            "mode": int(mode.value),
            "message": msg,
            "file": str(getattr(context, "file", "") or ""),
            "line": int(getattr(context, "line", 0) or 0),
        })

    qInstallMessageHandler(_msg_handler)

    from qt_qml.bridge import QmlBridge
    from qt_qml.main import load_window, make_app
    from qt_qml.shell import QmlWindowShell

    app = make_app()
    shell = QmlWindowShell()
    engine, win = load_window(shell=shell)
    api = shell.api
    win.show()
    win.requestActivate()
    _pump(app, 900)

    hwnd = int(win.winId())
    checks = {}

    # ---- 1. 可见 ----
    checks["visible"] = bool(win.isVisible())

    # ---- 2. Mica 回读 + frost 真实切换 ----
    checks["mica_readback"] = _mica_readback(hwnd)
    checks["system_mica_readback"] = int(shell._window is not None)
    checks["frost_off_result"] = api.call("set_frost", {"frost": False})
    _pump(app, 350)
    checks["mica_after_frost_off"] = _mica_readback(hwnd)
    checks["frost_on_result"] = api.call("set_frost", {"frost": True})
    _pump(app, 350)
    checks["mica_after_frost_on"] = _mica_readback(hwnd)

    # ---- 3. state / 动作清单 ----
    state_res = api.call("state", {})
    checks["state_ok"] = bool(state_res.get("ok"))
    state = state_res.get("state") or {}
    checks["state_keys"] = sorted(state.keys())
    checks["state_key_count"] = len(state.keys())
    checks["action_count"] = len(QmlBridge.ACTION_NAMES)
    voices = state.get("voices") or {}
    checks["voices_sapi_count"] = len(voices.get("sapi") or [])
    checks["voices_edge_count"] = len(voices.get("edge") or [])

    # ---- 4. 主题 / 毛玻璃往返写临时 config ----
    def _cfg_top():
        import yaml
        with open(tmp_cfg, encoding="utf-8") as fh:
            return yaml.safe_load(fh) or {}

    def _cfg_ui():
        return _cfg_top().get("ui") or {}

    api.call("set_theme", {"theme": "light"})
    _pump(app, 250)
    checks["theme_after_light"] = _cfg_ui().get("web_theme")
    checks["state_theme_after_light"] = api.state.get("theme")
    api.call("set_theme", {"theme": "dark"})
    _pump(app, 250)
    checks["theme_after_dark"] = _cfg_ui().get("web_theme")

    api.call("set_frost", {"frost": False})
    _pump(app, 150)
    checks["frost_after_off"] = _cfg_ui().get("web_frost")
    api.call("set_frost", {"frost": True})
    _pump(app, 150)
    checks["frost_after_on"] = _cfg_ui().get("web_frost")

    # ---- 5. 未知动作 ----
    checks["unknown_action"] = api.call("no_such_action", {})

    # ---- 6. 结果事件 + clearResult + stop_speak ----
    api.push({"type": "result", "text": "第一行", "status": "", "append": False})
    _pump(app, 120)
    checks["result_first"] = win.property("resultText")
    api.push({"type": "result", "text": "第二行", "status": "", "append": True})
    _pump(app, 120)
    checks["result_appended"] = win.property("resultText")
    QMetaObject.invokeMethod(win, "clearResult")
    _pump(app, 120)
    checks["result_after_clear"] = win.property("resultText")
    checks["stop_speak_action"] = api.call("stop_speak", {})
    _pump(app, 100)

    # ---- 6.2 文本框顶部对齐 + 首页结果区只读可选 / 复制链路 ----
    # 说明：QQuickTextEdit 的 verticalAlignment 是未注册枚举，PySide6 直接
    # property() 会抛 "Can't find converter"；QML 侧把各处值转成 int 暴露。
    from PySide6.QtQuick import QQuickItem
    from PySide6.QtGui import QGuiApplication

    ALIGN_TOP = 32  # Qt.AlignTop
    area_items = [it for it in win.findChildren(QQuickItem)
                  if it.metaObject().className().startswith("TextArea")]
    checks["textarea_count"] = len(area_items)
    home_area = win.findChild(QQuickItem, "homeResultArea")
    checks["home_result_area_found"] = home_area is not None
    if home_area is not None:
        checks["home_result_area_readonly"] = bool(home_area.property("readOnly"))
        checks["home_result_area_select_by_mouse"] = bool(
            home_area.property("selectByMouse"))
    checks["home_result_area_valign"] = int(win.property("resultAreaVerticalAlignment"))
    for key, page_name, prop in (
        ("translate_input_valign", "translatePage", "inputVerticalAlignment"),
        ("translate_output_valign", "translatePage", "outputVerticalAlignment"),
        ("tts_textarea_valign", "ttsPage", "textAreaVerticalAlignment"),
        ("voice_output_valign", "voicePage", "outputAreaVerticalAlignment"),
        ("hotword_list_valign", "settingsHotwordTab", "listVerticalAlignment"),
    ):
        obj = win.findChild(QObject, page_name)
        checks[key] = int(obj.property(prop)) if obj is not None else None

    # 复制链路：注入结果 → copyResult()（与复制按钮同函数）→ 剪贴板回读 + 状态栏
    _copy_text = "复制校验第一行\n复制校验第二行"
    api.push({"type": "result", "text": _copy_text, "status": "", "append": False})
    _pump(app, 150)
    checks["home_result_area_text"] = (
        str(home_area.property("text")) if home_area is not None else None)
    clip = QGuiApplication.clipboard()
    clip_before = clip.text()
    clip_after = ""
    try:
        QMetaObject.invokeMethod(win, "copyResult")
        _pump(app, 250)
        clip_after = clip.text()
    finally:
        clip.setText(clip_before)
    _pump(app, 80)
    checks["home_copy_expected"] = _copy_text
    checks["home_copy_clipboard"] = clip_after.replace("\r\n", "\n")
    checks["home_copy_status"] = str(win.property("statusText"))
    checks["home_copy_status_kind"] = str(win.property("statusKind"))
    checks["qt_external_clipboard_retries"] = len(qt_clipboard_noise)
    QMetaObject.invokeMethod(win, "clearResult")
    _pump(app, 120)

    # ---- 6.5 P3a 三页：空文本拦截 + 事件真的送到页面对象 ----
    # 只调空文本路径（translate/tts_export 都在最前面就返回 ok:False），
    # 不碰 tts_preview（会真出声）与 open_folder（会弹资源管理器）。
    win.setProperty("page", "translate")
    _pump(app, 350)
    checks["translate_empty"] = api.call("translate", {"text": ""})
    translate_page = win.findChild(QObject, "translatePage")
    checks["translate_page_found"] = translate_page is not None
    if translate_page is not None:
        api.push({"type": "translate-result", "ok": True, "text": "你好，世界", "error": ""})
        _pump(app, 150)
        checks["translate_output"] = translate_page.property("outputText")
        checks["translate_status_ok"] = translate_page.property("statusText")
        api.push({"type": "translate-result", "ok": False, "text": "", "error": "翻译模型未加载"})
        _pump(app, 150)
        checks["translate_status_err"] = translate_page.property("statusText")

    win.setProperty("page", "tts")
    _pump(app, 350)
    checks["tts_export_empty"] = api.call("tts_export", {"text": ""})
    tts_page = win.findChild(QObject, "ttsPage")
    checks["tts_page_found"] = tts_page is not None
    if tts_page is not None:
        voice_model = tts_page.property("voiceModel")
        voice_model = voice_model.toVariant() if hasattr(voice_model, "toVariant") else voice_model
        checks["tts_voice_count"] = len(voice_model or [])
        api.push({"type": "tts-progress", "ratio": 0.5, "text": "合成中 50%"})
        _pump(app, 150)
        checks["tts_progress"] = float(tts_page.property("progress"))
        checks["tts_progress_text"] = tts_page.property("progressText")
        api.push({"type": "tts-export-done", "ok": True,
                  "path": "C:\\tmp\\probe.mp3", "size": 2048})
        _pump(app, 150)
        checks["tts_exporting_after_done"] = bool(tts_page.property("exporting"))
        checks["tts_export_dir"] = tts_page.property("exportDir")
        checks["tts_export_status"] = tts_page.property("statusText")
        api.push({"type": "tts-export-done", "ok": False, "error": "编码器缺失"})
        _pump(app, 150)
        checks["tts_export_status_err"] = tts_page.property("statusText")
        checks["tts_progress_after_fail"] = float(tts_page.property("progress"))

        # 来源切换 → 语音列表按 state.voices 重建（onActivated 走的就是 rebuildVoices）
        checks["tts_backend_initial"] = tts_page.property("backend")
        checks["tts_voice_count_initial"] = checks.get("tts_voice_count")
        tts_page.setProperty("backend", "edge")
        QMetaObject.invokeMethod(tts_page, "rebuildVoices", Qt.DirectConnection,
                                 Q_ARG("QVariant", ""))
        _pump(app, 150)
        edge_model = tts_page.property("voiceModel")
        edge_model = edge_model.toVariant() if hasattr(edge_model, "toVariant") else edge_model
        checks["tts_voice_count_edge"] = len(edge_model or [])
        checks["tts_source_hint_edge"] = tts_page.property("sourceHint")
        tts_page.setProperty("backend", "sapi")
        QMetaObject.invokeMethod(tts_page, "rebuildVoices", Qt.DirectConnection,
                                 Q_ARG("QVariant", ""))
        _pump(app, 150)
        sapi_model = tts_page.property("voiceModel")
        sapi_model = sapi_model.toVariant() if hasattr(sapi_model, "toVariant") else sapi_model
        checks["tts_voice_count_sapi"] = len(sapi_model or [])
        checks["tts_source_hint_sapi"] = tts_page.property("sourceHint")

    # ---- 6.6 P3b 语音输入页 + 悬浮麦克风窗（**全程不调 asr_start**） ----
    win.setProperty("page", "voice_input")
    _pump(app, 350)
    asr_state_res = api.call("asr_state", {})
    checks["asr_state_ok"] = isinstance(asr_state_res, dict)
    checks["asr_state_phase"] = (asr_state_res or {}).get("phase") if isinstance(
        asr_state_res, dict) else None
    voice_page = win.findChild(QObject, "voicePage")
    checks["voice_page_found"] = voice_page is not None
    if voice_page is not None:
        api.push({"type": "asr-state", "phase": "recording", "busy": True,
                  "text": "录音中 3 秒", "source": "button", "recording": True,
                  "model_status": "模型已就绪", "mode": "manual", "pending": 0,
                  "session": 1})
        _pump(app, 150)
        checks["voice_busy_recording"] = bool(voice_page.property("busy"))
        checks["voice_phase_recording"] = voice_page.property("phase")
        checks["voice_status_recording"] = voice_page.property("statusText")
        checks["voice_model_status"] = voice_page.property("modelStatus")
        api.push({"type": "asr-state", "phase": "idle", "busy": False, "text": "就绪",
                  "source": "", "recording": False, "model_status": "模型已就绪",
                  "mode": "manual", "pending": 0, "session": 1})
        _pump(app, 150)
        checks["voice_busy_idle"] = bool(voice_page.property("busy"))
        api.push({"type": "asr-result", "text": "第一段"})
        _pump(app, 120)
        checks["voice_output_first"] = voice_page.property("outputText")
        api.push({"type": "asr-result", "text": "第二段"})
        _pump(app, 120)
        checks["voice_output_appended"] = voice_page.property("outputText")
        checks["voice_editing_initial"] = bool(voice_page.property("editing"))
        QMetaObject.invokeMethod(voice_page, "toggleEditing")
        _pump(app, 120)
        checks["voice_editing_after_toggle"] = bool(voice_page.property("editing"))
        QMetaObject.invokeMethod(voice_page, "toggleEditing")
        _pump(app, 120)
        checks["voice_editing_back"] = bool(voice_page.property("editing"))

    # 悬浮窗：只验显隐（不点、不录音）
    from PySide6.QtGui import QGuiApplication

    checks["float_wanted_before"] = bool(win.property("floatWanted"))
    api.push({"type": "voice-float", "visible": True})
    _pump(app, 400)
    checks["float_wanted_after_show"] = bool(win.property("floatWanted"))
    float_windows = [w for w in QGuiApplication.topLevelWindows()
                     if w.objectName() == "voiceFloat"]
    checks["voice_float_count"] = len(float_windows)
    checks["voice_float_visible"] = bool(float_windows and float_windows[0].isVisible())
    if float_windows:
        float_win = float_windows[0]

        def _float_prop(name):
            value = float_win.property(name)
            return value.toVariant() if hasattr(value, "toVariant") else value

        def _float_history():
            return [float(v) for v in list(_float_prop("levelHistory") or [])]

        checks["voice_float_width"] = int(float_win.width())
        checks["voice_float_height"] = int(float_win.height())
        checks["voice_float_transient_none"] = float_win.transientParent() is None
        fw_hwnd = int(float_win.winId())
        user32_probe = ctypes.windll.user32
        user32_probe.GetWindow.restype = ctypes.c_void_p
        user32_probe.GetWindow.argtypes = [ctypes.c_void_p, ctypes.c_uint]
        checks["voice_float_native_owner_zero"] = (
            user32_probe.GetWindow(ctypes.c_void_p(fw_hwnd), 4) in (None, 0))
        # 背景透明（老版卡片不填黑底），顶部空白区 alpha 应为 0
        fw_img = float_win.grabWindow()
        fw_dpr = float_win.devicePixelRatio()
        checks["voice_float_bg_alpha"] = int(
            fw_img.pixelColor(int(44 * fw_dpr), int(5 * fw_dpr)).alpha())
        # 最小化主窗时悬浮窗不能被 Windows 当作 owned window 一起隐藏
        try:
            win.showMinimized()
            _pump(app, 250)
            checks["voice_float_survives_minimize"] = bool(
                user32_probe.IsWindowVisible(fw_hwnd))
        finally:
            win.showNormal()
            win.requestActivate()
            _pump(app, 200)
        checks["float_wave_idle_running"] = bool(_float_prop("glyphTimerRunning"))

        # 录音阶段不限定来源：主窗口来源（button）也要驱动悬浮窗波形
        api.push({"type": "asr-state", "phase": "recording", "source": "button",
                  "busy": True, "session": 1, "recording": True,
                  "text": "录音中", "model_status": "模型已就绪",
                  "mode": "manual", "pending": 0})
        _pump(app, 100)
        checks["float_wave_recording"] = bool(_float_prop("waveformActive"))
        checks["float_wave_spin_while_recording"] = bool(_float_prop("spinActive"))
        checks["float_wave_running"] = bool(_float_prop("glyphTimerRunning"))
        start_hist = _float_history()
        checks["float_wave_start_max"] = max(start_hist or [0.0])

        shell.voice.level.emit(0.9)
        _pump(app, 130)
        mid_hist = _float_history()
        checks["float_wave_mid_max"] = max(mid_hist or [0.0])
        checks["float_wave_mid_level"] = float(_float_prop("level"))

        shell.voice.level.emit(0.0)
        _pump(app, 180)
        end_hist = _float_history()
        checks["float_wave_end_max"] = max(end_hist or [0.0])

        # 250 ms 没有新电平也要向 0 衰减（VoiceGlyph 超时语义）
        shell.voice.level.emit(0.9)
        _pump(app, 100)
        checks["float_wave_hot_max"] = max(_float_history() or [0.0])
        _pump(app, 650)
        checks["float_wave_cold_max"] = max(_float_history() or [0.0])

        # recognizing：旋转弧线 + 相位推进；idle：停表清零
        api.push({"type": "asr-state", "phase": "recognizing", "source": "button",
                  "busy": True, "session": 1, "recording": False,
                  "text": "识别中", "model_status": "模型已就绪",
                  "mode": "manual", "pending": 0})
        _pump(app, 100)
        checks["float_wave_spin_active"] = bool(_float_prop("spinActive"))
        checks["float_wave_waveform_during_spin"] = bool(_float_prop("waveformActive"))
        checks["float_wave_spin_running"] = bool(_float_prop("glyphTimerRunning"))
        step_before = int(_float_prop("phaseStep"))
        _pump(app, 120)
        checks["float_wave_spin_phase_advanced"] = (
            int(_float_prop("phaseStep")) != step_before)
        api.push({"type": "asr-state", "phase": "idle", "source": "",
                  "busy": False, "session": 1, "recording": False,
                  "text": "就绪", "model_status": "模型已就绪",
                  "mode": "manual", "pending": 0})
        _pump(app, 120)
        checks["float_wave_idle_active"] = bool(_float_prop("glyphActive"))
        checks["float_wave_idle_timer_running"] = bool(_float_prop("glyphTimerRunning"))
        checks["float_wave_idle_level"] = float(_float_prop("level"))
        checks["float_wave_idle_history_max"] = max(_float_history() or [0.0])

    api.push({"type": "voice-float", "visible": False})
    _pump(app, 300)
    checks["float_wanted_after_hide"] = bool(win.property("floatWanted"))
    checks["voice_float_hidden"] = bool(float_windows and not float_windows[0].isVisible())

    # ---- 6.7 P3c-1 设置三页签（功能/语音/按键）----
    def _py(value):
        return value.toVariant() if hasattr(value, "toVariant") else value

    win.setProperty("page", "settings")
    _pump(app, 300)

    # (a) 功能设置：开关往返 + set_config_nested 写回临时配置
    win.setProperty("settingsTab", "func")
    _pump(app, 450)
    func_tab = win.findChild(QObject, "settingsFuncTab")
    checks["settings_func_found"] = func_tab is not None
    if func_tab is not None:
        enabled = api.state.get("enabled") or {}
        game_before = bool(enabled.get("game") is not False)
        checks["settings_game_before"] = game_before
        checks["settings_func_game_on"] = bool(func_tab.property("gameOn"))
        checks["settings_func_device_count"] = len(
            list(_py(func_tab.property("deviceList")) or []))
        checks["settings_toggle_off"] = api.call(
            "set_mode_enabled", {"mode": "game", "enabled": not game_before})
        _pump(app, 300)
        checks["settings_game_after_toggle"] = bool(
            (api.state.get("enabled") or {}).get("game") is not False)
        checks["settings_func_game_on_after"] = bool(func_tab.property("gameOn"))
        checks["settings_toggle_restore"] = api.call(
            "set_mode_enabled", {"mode": "game", "enabled": game_before})
        _pump(app, 300)
        checks["settings_game_restored"] = bool(
            (api.state.get("enabled") or {}).get("game") is not False)
        stable = int(((api.state.get("ocr") or {}).get("func3") or {}).get(
            "stable_frames", 2) or 2)
        checks["settings_nested_value"] = stable
        checks["settings_nested_write"] = api.call("set_config_nested", {
            "section": "ocr", "sub": "func3", "key": "stable_frames",
            "value": stable,
        })
        _pump(app, 300)
        checks["settings_nested_readback"] = int(
            ((_cfg_top().get("ocr") or {}).get("func3") or {}).get("stable_frames", -1))

    # (b) 语音设置：初值与 state 对齐（不点试听，避免出声）
    win.setProperty("settingsTab", "voice")
    _pump(app, 450)
    voice_tab = win.findChild(QObject, "settingsVoiceTab")
    checks["settings_voice_found"] = voice_tab is not None
    if voice_tab is not None:
        checks["settings_voice_backend"] = str(voice_tab.property("backend"))
        checks["settings_voice_state_backend"] = str(
            (api.state.get("tts") or {}).get("backend") or "")
        checks["settings_voice_roles"] = len(
            list(_py(voice_tab.property("roles")) or []))
        checks["settings_voice_rows"] = len(
            list(_py(voice_tab.property("voiceList")) or []))
        checks["settings_voice_sapi_count"] = len(
            (api.state.get("voices") or {}).get("sapi") or [])

    # (c) 按键设置：capture 成对、冲突被拒、改到空闲键再还原
    win.setProperty("settingsTab", "hotkey")
    _pump(app, 450)
    hotkey_tab = win.findChild(QObject, "settingsHotkeyTab")
    checks["settings_hotkey_found"] = hotkey_tab is not None
    if hotkey_tab is not None:
        checks["settings_hotkey_rows"] = len(
            dict(_py(hotkey_tab.property("hotkeys")) or {}))
        checks["settings_capture_start"] = api.call("hotkey_capture_start", {})
        checks["settings_capture_end"] = api.call("hotkey_capture_end", {})
        before = dict(api.state.get("hotkeys") or {})
        checks["settings_hotkey_before"] = before
        occupied = str(before.get("func2_read") or "")
        checks["settings_hotkey_occupied"] = occupied
        if occupied:
            checks["settings_hotkey_conflict"] = api.call(
                "set_hotkey", {"key": "stop_speak", "value": occupied})
        used = {str(v) for v in before.values() if v}
        free = ""
        for cand in ("f10", "f11", "f12", "ctrl+f10", "alt+f10"):
            if cand not in used:
                free = cand
                break
        checks["settings_hotkey_free"] = free
        original = str(before.get("stop_speak") or "")
        checks["settings_hotkey_original"] = original
        if free:
            checks["settings_hotkey_set"] = api.call(
                "set_hotkey", {"key": "stop_speak", "value": free})
            _pump(app, 300)
            checks["settings_hotkey_after_set"] = str(
                (api.state.get("hotkeys") or {}).get("stop_speak") or "")
            checks["settings_hotkey_restore"] = api.call(
                "set_hotkey", {"key": "stop_speak", "value": original})
            _pump(app, 300)
            checks["settings_hotkey_restored"] = str(
                (api.state.get("hotkeys") or {}).get("stop_speak") or "")

    # ---- 6.8 P3c-2a 翻译设置 / 识别设置 ----
    win.setProperty("page", "settings")
    win.setProperty("settingsTab", "trans")
    _pump(app, 450)
    trans_tab = win.findChild(QObject, "settingsTransTab")
    checks["settings_trans_found"] = trans_tab is not None
    if trans_tab is not None:
        models = api.state.get("models") or ({})
        tr = api.state.get("translation") or ({})
        checks["settings_trans_local_count"] = int(trans_tab.property("localCount"))
        checks["settings_trans_local_state"] = len(models.get("local") or [])
        checks["settings_trans_online_count"] = int(trans_tab.property("onlineCount"))
        checks["settings_trans_online_state"] = len(models.get("online") or [])
        checks["settings_trans_source"] = str(trans_tab.property("sourceLang"))
        checks["settings_trans_source_state"] = str(tr.get("source_lang") or "auto")
        checks["settings_trans_target"] = str(trans_tab.property("targetLang"))
        checks["settings_trans_target_state"] = str(tr.get("target_lang") or "zh")
        checks["settings_trans_nav"] = str(trans_tab.property("nav"))
        checks["settings_trans_switches"] = int(trans_tab.property("switchCount"))
        # 同值写入：只验证 set_config 通路，不翻转真实配置
        checks["settings_trans_same_write"] = api.call("set_config", {
            "section": "translation", "key": "func1_enabled",
            "value": bool(tr.get("func1_enabled") is True),
        })
        _pump(app, 300)
        fresh = (api.call("state", {}) or {}).get("state") or {}
        checks["settings_trans_same_readback"] = bool(
            ((fresh.get("translation") or {}).get("func1_enabled") is True)
            == bool(tr.get("func1_enabled") is True))

    win.setProperty("settingsTab", "recog")
    _pump(app, 450)
    recog_tab = win.findChild(QObject, "settingsRecogTab")
    checks["settings_recog_found"] = recog_tab is not None
    if recog_tab is not None:
        r = api.state.get("recognition") or ({})
        checks["settings_recog_switches"] = int(recog_tab.property("switchCount"))
        checks["settings_recog_props"] = {
            "func1Copy": bool(recog_tab.property("func1Copy")),
            "func1Read": bool(recog_tab.property("func1Read")),
            "func2Copy": bool(recog_tab.property("func2Copy")),
            "func2Read": bool(recog_tab.property("func2Read")),
        }
        checks["settings_recog_state"] = {
            "func1Copy": r.get("func1_copy") is True,
            "func1Read": r.get("func1_read") is not False,
            "func2Copy": r.get("func2_copy") is True,
            "func2Read": r.get("func2_read") is not False,
        }
        # 同值写入：验证 set_config{section:"recognition"} 通路
        checks["settings_recog_same_write"] = api.call("set_config", {
            "section": "recognition", "key": "func2_copy",
            "value": bool(r.get("func2_copy") is True),
        })
        _pump(app, 300)
        fresh = (api.call("state", {}) or {}).get("state") or {}
        checks["settings_recog_same_readback"] = bool(
            (((fresh.get("recognition") or {}).get("func2_copy") is True)
             == (r.get("func2_copy") is True)))

    # ---- 6.9 P3c-2b 个人词库页签 ----
    win.setProperty("page", "settings")
    win.setProperty("settingsTab", "hotwords")
    _pump(app, 500)
    hw_tab = win.findChild(QObject, "settingsHotwordTab")
    checks["settings_hw_found"] = hw_tab is not None
    if hw_tab is not None:
        cfg_asr = _cfg_top().get("asr") or {}
        cfg_words = [str(w) for w in (cfg_asr.get("hotwords") or [])]
        payload = api.call("hotwords", {}) or {}
        cands = list(payload.get("candidates") or [])
        checks["settings_hw_text"] = str(hw_tab.property("hotwordText"))
        checks["settings_hw_expected_text"] = "\n".join(cfg_words)
        checks["settings_hw_total"] = int(hw_tab.property("totalCount"))
        checks["settings_hw_expected_total"] = len(cfg_words)
        checks["settings_hw_candidates"] = int(hw_tab.property("candidateCount"))
        checks["settings_hw_expected_candidates"] = len(cands)
        # 同值保存：把读到的词表原样存回临时配置（不碰仓库 config.yaml），
        # 验证 hotwords_save → config.save → reload_hotwords 这条通路
        checks["settings_hw_save"] = api.call("hotwords_save", {"hotwords": cfg_words})
        _pump(app, 300)
        saved = [str(w) for w in ((_cfg_top().get("asr") or {}).get("hotwords") or [])]
        checks["settings_hw_saved_ok"] = bool(saved == cfg_words)
        checks["settings_hw_saved_count"] = len(saved)

        # 候选行渲染：候选池当前为空，这里在进程内临时换掉 list_candidates
        # 喂一条假候选，验 Repeater 委托能无警告实例化；**不落盘**，finally 还原。
        from core import hotword_learning
        _orig_list = hotword_learning.list_candidates
        _before_msgs = len(qt_messages)
        hotword_learning.list_candidates = lambda: [
            {"wrong": "音机铜", "right": "阴极铜", "weight": 3, "source": "confirm"}
        ]
        try:
            QMetaObject.invokeMethod(hw_tab, "refresh")
            _pump(app, 300)
            checks["settings_hw_fake_candidates"] = int(hw_tab.property("candidateCount"))
            checks["settings_hw_fake_qml_warnings"] = len(qt_messages) - _before_msgs
        finally:
            hotword_learning.list_candidates = _orig_list
            QMetaObject.invokeMethod(hw_tab, "refresh")
            _pump(app, 200)
        checks["settings_hw_candidates_restored"] = int(hw_tab.property("candidateCount"))

    # state.tts 形状：web 的 TTS 页（tts.js:87,96）读 export_dir / filename_pattern
    tts_state = ((api.call("state", {}) or {}).get("state") or {}).get("tts") or {}
    checks["tts_state_has_export_dir"] = "export_dir" in tts_state
    checks["tts_state_has_filename_pattern"] = "filename_pattern" in tts_state

    # ---- 7. 无 WebEngine ----
    checks["webengine_modules"] = sorted(
        m for m in sys.modules if m.startswith("PySide6.QtWebEngine")
    )
    try:
        import psutil
        kids = psutil.Process(os.getpid()).children(recursive=True)
        checks["webengine_children"] = [c.name() for c in kids if "WebEngine" in c.name()]
    except Exception as exc:  # noqa: BLE001
        checks["webengine_children"] = []
        checks["children_error"] = str(exc)

    # ---- 8. 22 张截图（深/浅 × 首页/翻译/文字转语音/语音输入/关于/设置·主题 + 6 个设置页签 + 浅色功能/语音页签 + 滑块悬停气泡 + InfoTip 悬停） ----
    shots = {}

    def _shot(name):
        path = os.path.join(run_dir, name)
        ok, size = _print_window(hwnd, path)
        shots[name] = {"ok": ok, "size": size, "colors": _color_count(path), "path": path}

    #: 导航顺序与侧边栏一致；settings 额外切到「主题」页签
    PAGE_SHOTS = (
        ("home", "home"),
        ("translate", "translate"),
        ("tts", "tts"),
        ("voice_input", "voice"),
        ("about", "about"),
        ("settings", "theme"),
    )

    def _round(suffix):
        for page_name, shot_name in PAGE_SHOTS:
            win.setProperty("page", page_name)
            if page_name == "settings":
                win.setProperty("settingsTab", "theme")
            _pump(app, 420)
            _shot("shot-%s-%s.png" % (shot_name, suffix))

    _round("dark")

    api.call("set_theme", {"theme": "light"})
    _pump(app, 600)
    _round("light")

    # 浅色功能/语音设置页签各 1 张（18 → 20）：覆盖浅色滑块与状态行
    for tab_name in ("func", "voice"):
        win.setProperty("page", "settings")
        win.setProperty("settingsTab", tab_name)
        _pump(app, 450)
        _shot("shot-settings-%s-light.png" % tab_name)

    # 滑块数据展示（20 → 21）：悬停浅色 TTS 语速滑块，验证内联数值与拇指上方气泡
    win.setProperty("page", "tts")
    _pump(app, 450)
    from PySide6.QtQuick import QQuickItem
    from PySide6.QtTest import QTest
    rate_slider = win.findChild(QQuickItem, "ttsRateSlider")
    checks["slider_found"] = rate_slider is not None
    if rate_slider is not None:
        left = float(rate_slider.property("leftPadding") or 0)
        sw = float(rate_slider.property("width") or 0)
        sh = float(rate_slider.property("height") or 0)
        thumb = float(rate_slider.property("thumbSize") or 0)
        vp = float(rate_slider.property("visualPosition") or 0)
        hx = left + vp * (sw - left - thumb) + thumb / 2
        hover_pt = rate_slider.mapToScene(QPointF(hx, sh / 2)).toPoint()
        QTest.mouseMove(win, hover_pt)
        _pump(app, 350)
        checks["slider_hovered"] = bool(rate_slider.property("hovered"))
        checks["slider_bubble_visible"] = bool(rate_slider.property("valueBubbleVisible"))
        checks["slider_display_value"] = str(rate_slider.property("displayValue"))
        _shot("shot-slider-hover-light.png")
        QTest.mouseMove(win, QPoint(4, 4))
        _pump(app, 350)
        checks["slider_bubble_hidden_after_leave"] = not bool(
            rate_slider.property("valueBubbleVisible")
        )

    # ---- InfoTip 悬停 + IconBtn 提示（21 → 22 张截图） ----
    win.setProperty("page", "home")
    _pump(app, 450)
    page_tip = win.findChild(QQuickItem, "pageDescTip")
    scope_tip = win.findChild(QQuickItem, "resultScopeTip")
    copy_btn = win.findChild(QQuickItem, "homeCopyBtn")
    config_bar = win.findChild(QQuickItem, "configBar")
    checks["page_tip_found"] = page_tip is not None
    checks["scope_tip_found"] = scope_tip is not None
    checks["copy_btn_found"] = copy_btn is not None
    checks["config_bar_found"] = config_bar is not None
    if config_bar is not None:
        checks["config_bar_hidden_on_home"] = not bool(config_bar.isVisible())
    if page_tip is not None:
        checks["page_tip_text"] = str(page_tip.property("text"))
        checks["page_tip_visible_initial"] = bool(page_tip.property("tipVisible"))
        tip_pt = page_tip.mapToScene(
            QPointF(float(page_tip.property("width")) / 2,
                    float(page_tip.property("height")) / 2)).toPoint()
        QTest.mouseMove(win, tip_pt)
        _pump(app, 450)
        checks["page_tip_visible_hover"] = bool(page_tip.property("tipVisible"))
        _shot("shot-info-tip-hover-light.png")
        QTest.mouseMove(win, QPoint(4, 4))
        _pump(app, 300)
        checks["page_tip_visible_after_leave"] = bool(page_tip.property("tipVisible"))
    if scope_tip is not None:
        checks["scope_tip_text"] = str(scope_tip.property("text"))
    if copy_btn is not None:
        checks["copy_btn_tip"] = str(copy_btn.property("tip"))
        checks["copy_btn_tip_initial"] = bool(copy_btn.property("tipVisible"))
        btn_pt = copy_btn.mapToScene(
            QPointF(float(copy_btn.property("width")) / 2,
                    float(copy_btn.property("height")) / 2)).toPoint()
        QTest.mouseMove(win, btn_pt)
        _pump(app, 250)
        checks["copy_btn_tip_visible_hover"] = bool(copy_btn.property("tipVisible"))
        QTest.mouseMove(win, QPoint(4, 4))
        _pump(app, 250)
        checks["copy_btn_tip_visible_after_leave"] = bool(copy_btn.property("tipVisible"))

    api.call("set_theme", {"theme": "dark"})
    _pump(app, 300)

    # P3c-1 三个设置页签（深色各 1 张）：12 → 15
    for tab_name in ("func", "voice", "hotkey"):
        win.setProperty("page", "settings")
        win.setProperty("settingsTab", tab_name)
        _pump(app, 450)
        _shot("shot-settings-%s-dark.png" % tab_name)

    # P3c-2a 翻译 / 识别两个页签（深色各 1 张）：15 → 17
    for tab_name in ("trans", "recog"):
        win.setProperty("page", "settings")
        win.setProperty("settingsTab", tab_name)
        _pump(app, 450)
        _shot("shot-settings-%s-dark.png" % tab_name)

    # P3c-2b 个人词库页签（深色 1 张）：17 → 18
    for tab_name in ("hotwords",):
        win.setProperty("page", "settings")
        win.setProperty("settingsTab", tab_name)
        _pump(app, 450)
        _shot("shot-settings-%s-dark.png" % tab_name)

    # ---- 配置管理条：导入配置 / 导出配置 / 恢复全部默认设置（仅设置页） ----
    win.setProperty("page", "settings")
    win.setProperty("settingsTab", "func")
    _pump(app, 450)
    checks["config_bar_visible_settings"] = bool(
        config_bar is not None and config_bar.isVisible())
    if config_bar is not None:
        imp_btn = win.findChild(QQuickItem, "configImportBtn")
        exp_btn = win.findChild(QQuickItem, "configExportBtn")
        rst_btn = win.findChild(QQuickItem, "configResetBtn")
        checks["config_buttons_found"] = bool(imp_btn and exp_btn and rst_btn)
        if imp_btn and exp_btn and rst_btn:
            import copy as _copy

            import yaml as _yaml

            from core.config_manager import load_defaults

            cfg = shell.config
            before_cfg = _copy.deepcopy(cfg.data)
            before_hw = _copy.deepcopy((before_cfg.get("asr") or {}).get("hotwords"))
            defaults = load_defaults()
            cfg_dir = os.path.join(run_dir, "config_roundtrip")
            os.makedirs(cfg_dir, exist_ok=True)
            export_path = os.path.join(cfg_dir, "exported.yaml")
            if os.path.exists(export_path):
                os.remove(export_path)

            def _click(item):
                pt = item.mapToScene(
                    QPointF(float(item.property("width")) / 2,
                            float(item.property("height")) / 2)).toPoint()
                QTest.mouseMove(win, pt)
                _pump(app, 80)
                QTest.mouseClick(win, Qt.LeftButton, Qt.NoModifier, pt)
                _pump(app, 200)

            def _find_dialog_btn(name):
                item = win.findChild(QQuickItem, name)
                if item is None:
                    dlg = win.findChild(QObject, "confirmDialog")
                    if dlg is not None:
                        content = dlg.property("contentItem")
                        if content is not None:
                            item = content.findChild(QQuickItem, name)
                return item

            def _wait_dialog_btn(name, ms=900):
                end = time.perf_counter() + ms / 1000.0
                while time.perf_counter() < end:
                    _pump(app, 60)
                    btn = _find_dialog_btn(name)
                    if btn is not None and btn.isVisible():
                        return btn
                return _find_dialog_btn(name)

            orig_pick_save = api.pick_save_path
            orig_pick_file = api.pick_file
            # 原生另存为/打开对话框在探针里换成临时路径，其余链路（动作与 QML）全真跑
            api.pick_save_path = lambda title, default_path, filt: export_path
            api.pick_file = lambda title, filt: export_path
            try:
                # 1) 导出配置
                _click(exp_btn)
                _pump(app, 250)
                checks["config_export_exists"] = os.path.isfile(export_path)
                checks["config_export_status"] = str(config_bar.property("statusText"))
                checks["config_export_kind"] = str(config_bar.property("statusKind"))
                checks["config_export_path"] = str(config_bar.property("lastExportPath"))
                exported = None
                if os.path.isfile(export_path):
                    with open(export_path, encoding="utf-8") as fh:
                        exported = _yaml.safe_load(fh.read())
                checks["config_export_matches_config"] = (exported == before_cfg)

                # 2) 恢复全部默认设置：点按钮弹模态确认框；取消不执行；确认才执行
                _click(rst_btn)
                _pump(app, 300)
                checks["config_reset_dialog_open"] = bool(
                    config_bar.property("confirmOpen"))
                checks["config_reset_dialog_kind"] = str(
                    config_bar.property("confirmKind"))
                checks["config_reset_dialog_title"] = str(
                    config_bar.property("confirmTitle"))
                checks["config_reset_dialog_message"] = str(
                    config_bar.property("confirmMessage"))
                checks["config_reset_dialog_accept_label"] = str(
                    config_bar.property("confirmAcceptLabel"))
                checks["config_reset_not_run_yet"] = (cfg.data == before_cfg)
                _shot("shot-config-confirm-dark.png")
                cancel_btn = _wait_dialog_btn("confirmCancelBtn")
                checks["config_dialog_cancel_btn_found"] = cancel_btn is not None
                if cancel_btn is not None:
                    _click(cancel_btn)
                    _pump(app, 250)
                checks["config_reset_cancelled_closed"] = not bool(
                    config_bar.property("confirmOpen"))
                checks["config_reset_cancelled_not_run"] = (cfg.data == before_cfg)
                _click(rst_btn)
                _pump(app, 300)
                checks["config_reset_dialog_reopened"] = bool(
                    config_bar.property("confirmOpen"))
                ok_btn = _wait_dialog_btn("confirmOkBtn")
                checks["config_dialog_ok_btn_found"] = ok_btn is not None
                if ok_btn is not None:
                    _click(ok_btn)
                    _pump(app, 400)
                checks["config_reset_dialog_closed_after_ok"] = not bool(
                    config_bar.property("confirmOpen"))
                checks["config_reset_status"] = str(config_bar.property("statusText"))
                checks["config_reset_kind"] = str(config_bar.property("statusKind"))
                after_reset = _copy.deepcopy(cfg.data)
                checks["config_reset_hotkeys_default"] = (
                    after_reset.get("hotkeys") == defaults.get("hotkeys"))
                checks["config_reset_kept_hotwords"] = (
                    (after_reset.get("asr") or {}).get("hotwords") == before_hw)
                checks["config_reset_changed"] = (after_reset != before_cfg)

                # 3) 导入配置：先 pick_file（探针替换为导出文件）→ 弹框取消不执行 → 确认才导入
                _click(imp_btn)
                _pump(app, 300)
                checks["config_import_dialog_open"] = bool(
                    config_bar.property("confirmOpen"))
                checks["config_import_dialog_kind"] = str(
                    config_bar.property("confirmKind"))
                checks["config_import_dialog_title"] = str(
                    config_bar.property("confirmTitle"))
                checks["config_import_pending"] = str(
                    config_bar.property("pendingImportPath"))
                checks["config_import_not_run_yet"] = (cfg.data == after_reset)
                cancel_btn = _wait_dialog_btn("confirmCancelBtn")
                if cancel_btn is not None:
                    _click(cancel_btn)
                    _pump(app, 250)
                checks["config_import_cancelled_closed"] = not bool(
                    config_bar.property("confirmOpen"))
                checks["config_import_cancelled_not_run"] = (cfg.data == after_reset)
                _click(imp_btn)
                _pump(app, 300)
                checks["config_import_dialog_reopened"] = bool(
                    config_bar.property("confirmOpen"))
                ok_btn = _wait_dialog_btn("confirmOkBtn")
                if ok_btn is not None:
                    _click(ok_btn)
                    _pump(app, 450)
                checks["config_import_dialog_closed_after_ok"] = not bool(
                    config_bar.property("confirmOpen"))
                checks["config_import_status"] = str(config_bar.property("statusText"))
                checks["config_import_kind"] = str(config_bar.property("statusKind"))
                checks["config_import_restored"] = (cfg.data == before_cfg)
            finally:
                api.pick_save_path = orig_pick_save
                api.pick_file = orig_pick_file

    checks["shots"] = shots

    # ---- 8.5 后端 clear_result 动作（放最后；只取消未发送自动输入，不改 voice.session） ----
    checks["clear_result_action"] = api.call("clear_result", {})
    _pump(app, 80)

    # ---- 9. 收尾 ----
    shell.shutdown()
    _pump(app, 200)
    checks["closing"] = bool(shell._closing)
    checks["qt_messages"] = qt_messages

    payload = {
        "ok": True,
        "checks": checks,
    }
    with open(out_path, "wb") as fh:
        fh.write(json.dumps(payload, ensure_ascii=False).encode("utf-8"))
    return 0


# ============================================================
# 父进程：跑子进程 + 校验
# ============================================================
def main():
    os.makedirs(PROBE_DIR, exist_ok=True)
    out_path = os.path.join(PROBE_DIR, "result.json")
    if os.path.exists(out_path):
        os.remove(out_path)
    proc = subprocess.run(
        [sys.executable, os.path.abspath(__file__), "--child", out_path],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    child = None
    if os.path.exists(out_path):
        with open(out_path, encoding="utf-8") as fh:
            child = json.load(fh)

    failures = []
    if proc.returncode != 0 or child is None:
        failures.append("child returncode=%s" % proc.returncode)
    else:
        c = child["checks"]
        if not c.get("visible"):
            failures.append("window not visible")
        if c.get("mica_readback") != 2:
            failures.append("mica_readback=%r != 2" % c.get("mica_readback"))
        if c.get("mica_after_frost_off") != 1:
            failures.append("mica after frost off=%r != 1" % c.get("mica_after_frost_off"))
        if c.get("mica_after_frost_on") != 2:
            failures.append("mica after frost on=%r != 2" % c.get("mica_after_frost_on"))
        if c.get("state_key_count") != 14:
            failures.append("state keys=%r" % c.get("state_keys"))
        if c.get("action_count") != 54:
            failures.append("action_count=%r != 54" % c.get("action_count"))
        if c.get("theme_after_light") != "light" or c.get("theme_after_dark") != "dark":
            failures.append("theme roundtrip failed: %r / %r"
                            % (c.get("theme_after_light"), c.get("theme_after_dark")))
        if c.get("state_theme_after_light") != "light":
            failures.append("api.state theme after light=%r" % c.get("state_theme_after_light"))
        if c.get("frost_after_off") is not False or c.get("frost_after_on") is not True:
            failures.append("frost roundtrip failed: %r / %r"
                            % (c.get("frost_after_off"), c.get("frost_after_on")))
        if c.get("unknown_action") != {"ok": False, "error": "未知动作: no_such_action"}:
            failures.append("unknown_action=%r" % (c.get("unknown_action"),))
        if c.get("result_first") != "第一行":
            failures.append("result_first=%r" % (c.get("result_first"),))
        if c.get("result_appended") != "第一行\n第二行":
            failures.append("result_appended=%r" % (c.get("result_appended"),))
        if c.get("result_after_clear") != "":
            failures.append("result_after_clear=%r" % (c.get("result_after_clear"),))
        if c.get("clear_result_action") != {"ok": True}:
            failures.append("clear_result_action=%r" % (c.get("clear_result_action"),))
        if c.get("stop_speak_action") != {"ok": True}:
            failures.append("stop_speak_action=%r" % (c.get("stop_speak_action"),))
        if c.get("webengine_modules"):
            failures.append("webengine modules: %r" % (c.get("webengine_modules"),))
        if c.get("webengine_children"):
            failures.append("webengine children: %r" % (c.get("webengine_children"),))

        # ---- P3a 三页 ----
        if not isinstance(c.get("translate_empty"), dict) or c["translate_empty"].get("ok") is not False:
            failures.append("translate empty text=%r" % (c.get("translate_empty"),))
        if not c.get("translate_page_found"):
            failures.append("translatePage objectName not found in QML tree")
        if c.get("translate_output") != "你好，世界":
            failures.append("translate outputText=%r" % (c.get("translate_output"),))
        if c.get("translate_status_ok") != "翻译完成":
            failures.append("translate status(ok)=%r" % (c.get("translate_status_ok"),))
        if "翻译模型未加载" not in str(c.get("translate_status_err") or ""):
            failures.append("translate status(err)=%r" % (c.get("translate_status_err"),))

        if not isinstance(c.get("tts_export_empty"), dict) or c["tts_export_empty"].get("ok") is not False:
            failures.append("tts_export empty text=%r" % (c.get("tts_export_empty"),))
        if not c.get("tts_page_found"):
            failures.append("ttsPage objectName not found in QML tree")
        if abs(float(c.get("tts_progress") or 0) - 0.5) > 1e-6:
            failures.append("tts progress=%r != 0.5" % (c.get("tts_progress"),))
        if c.get("tts_progress_text") != "合成中 50%":
            failures.append("tts progressText=%r" % (c.get("tts_progress_text"),))
        if c.get("tts_exporting_after_done") is not False:
            failures.append("tts exporting after done=%r" % (c.get("tts_exporting_after_done"),))
        if c.get("tts_export_dir") != "C:\\tmp":
            failures.append("tts exportDir=%r" % (c.get("tts_export_dir"),))
        if "已导出" not in str(c.get("tts_export_status") or ""):
            failures.append("tts export status=%r" % (c.get("tts_export_status"),))
        if "编码器缺失" not in str(c.get("tts_export_status_err") or ""):
            failures.append("tts export status(err)=%r" % (c.get("tts_export_status_err"),))
        if abs(float(c.get("tts_progress_after_fail") or 0)) > 1e-6:
            failures.append("tts progress after fail=%r != 0"
                            % (c.get("tts_progress_after_fail"),))
        expect_initial = (c.get("voices_edge_count") if c.get("tts_backend_initial") == "edge"
                          else c.get("voices_sapi_count"))
        if c.get("tts_voice_count_initial") != expect_initial:
            failures.append("tts initial voice count=%r != %r (backend=%r)"
                            % (c.get("tts_voice_count_initial"), expect_initial,
                               c.get("tts_backend_initial")))
        if c.get("tts_voice_count_edge") != c.get("voices_edge_count"):
            failures.append("tts edge voice count=%r != state %r"
                            % (c.get("tts_voice_count_edge"), c.get("voices_edge_count")))
        if c.get("tts_voice_count_sapi") != c.get("voices_sapi_count"):
            failures.append("tts sapi voice count=%r != state %r"
                            % (c.get("tts_voice_count_sapi"), c.get("voices_sapi_count")))
        if "需要联网" not in str(c.get("tts_source_hint_edge") or ""):
            failures.append("tts edge hint=%r" % (c.get("tts_source_hint_edge"),))
        if "无需联网" not in str(c.get("tts_source_hint_sapi") or ""):
            failures.append("tts sapi hint=%r" % (c.get("tts_source_hint_sapi"),))

        # ---- P3b 语音输入页 + 悬浮窗 ----
        if not c.get("asr_state_ok"):
            failures.append("asr_state did not return a dict: %r" % (c.get("asr_state_ok"),))
        if not c.get("asr_state_phase"):
            failures.append("asr_state has no phase: %r" % (c.get("asr_state_phase"),))
        if not c.get("voice_page_found"):
            failures.append("voicePage objectName not found in QML tree")
        if c.get("voice_busy_recording") is not True:
            failures.append("voice busy after asr-state(recording)=%r"
                            % (c.get("voice_busy_recording"),))
        if c.get("voice_phase_recording") != "recording":
            failures.append("voice phase=%r" % (c.get("voice_phase_recording"),))
        if "录音中" not in str(c.get("voice_status_recording") or ""):
            failures.append("voice statusText=%r" % (c.get("voice_status_recording"),))
        if c.get("voice_model_status") != "模型已就绪":
            failures.append("voice modelStatus=%r" % (c.get("voice_model_status"),))
        if c.get("voice_busy_idle") is not False:
            failures.append("voice busy after asr-state(idle)=%r"
                            % (c.get("voice_busy_idle"),))
        if c.get("voice_output_first") != "第一段":
            failures.append("voice outputText(first)=%r" % (c.get("voice_output_first"),))
        if c.get("voice_output_appended") != "第一段\n第二段":
            failures.append("voice outputText append=%r" % (c.get("voice_output_appended"),))
        if c.get("voice_editing_initial") is not False:
            failures.append("voice editing initial=%r" % (c.get("voice_editing_initial"),))
        if c.get("voice_editing_after_toggle") is not True:
            failures.append("voice editing after toggleEditing()=%r"
                            % (c.get("voice_editing_after_toggle"),))
        if c.get("voice_editing_back") is not False:
            failures.append("voice editing after second toggle=%r"
                            % (c.get("voice_editing_back"),))
        if c.get("float_wanted_after_show") is not True:
            failures.append("floatWanted after voice-float{true}=%r"
                            % (c.get("float_wanted_after_show"),))
        if int(c.get("voice_float_count") or 0) < 1:
            failures.append("no top-level window with objectName 'voiceFloat'")
        if c.get("voice_float_visible") is not True:
            failures.append("voiceFloat not visible after show: %r"
                            % (c.get("voice_float_visible"),))
        if c.get("float_wanted_after_hide") is not False:
            failures.append("floatWanted after voice-float{false}=%r"
                            % (c.get("float_wanted_after_hide"),))
        if c.get("voice_float_hidden") is not True:
            failures.append("voiceFloat still visible after hide: %r"
                            % (c.get("voice_float_hidden"),))
        # ---- 悬浮窗尺寸 + 独立顶层窗口 + 透明背景 + 录音波动三帧 ----
        if c.get("voice_float_width") != 88 or c.get("voice_float_height") != 100:
            failures.append("voiceFloat size=%r×%r != 88×100"
                            % (c.get("voice_float_width"), c.get("voice_float_height")))
        if c.get("voice_float_transient_none") is not True:
            failures.append("voiceFloat still has transientParent: %r"
                            % (c.get("voice_float_transient_none"),))
        if c.get("voice_float_native_owner_zero") is not True:
            failures.append("voiceFloat HWND still owned by another window")
        if int(c.get("voice_float_bg_alpha") if c.get("voice_float_bg_alpha") is not None else -1) != 0:
            failures.append("voiceFloat background not transparent (alpha=%r)"
                            % (c.get("voice_float_bg_alpha"),))
        if c.get("voice_float_survives_minimize") is not True:
            failures.append("voiceFloat hidden when main window minimized")
        if c.get("float_wave_idle_running") is not False:
            failures.append("voiceFloat glyph timer runs while idle: %r"
                            % (c.get("float_wave_idle_running"),))
        if c.get("float_wave_recording") is not True:
            failures.append("voiceFloat waveform not active on recording (source=button)")
        if c.get("float_wave_spin_while_recording") is not False:
            failures.append("voiceFloat drew spin arc while recording")
        if c.get("float_wave_running") is not True:
            failures.append("voiceFloat glyph timer not running while recording")
        if float(c.get("float_wave_start_max") or 0.0) != 0.0:
            failures.append("voiceFloat start frame not silent: %r"
                            % (c.get("float_wave_start_max"),))
        if float(c.get("float_wave_mid_max") or 0.0) <= 0.2:
            failures.append("voiceFloat mid frame did not rise with level: %r"
                            % (c.get("float_wave_mid_max"),))
        if float(c.get("float_wave_mid_level") or 0.0) <= 0.1:
            failures.append("voiceFloat smoothed level did not rise: %r"
                            % (c.get("float_wave_mid_level"),))
        if not (float(c.get("float_wave_end_max") or 0.0)
                < float(c.get("float_wave_mid_max") or 0.0)):
            failures.append("voiceFloat end frame did not decay after silence: %r -> %r"
                            % (c.get("float_wave_mid_max"), c.get("float_wave_end_max")))
        if float(c.get("float_wave_hot_max") or 0.0) <= 0.3:
            failures.append("voiceFloat hot frame did not rise: %r"
                            % (c.get("float_wave_hot_max"),))
        if float(c.get("float_wave_cold_max") or 0.0) >= 0.05:
            failures.append("voiceFloat did not decay after 250ms without level: %r"
                            % (c.get("float_wave_cold_max"),))
        if c.get("float_wave_spin_active") is not True:
            failures.append("voiceFloat spin arc not active on recognizing")
        if c.get("float_wave_waveform_during_spin") is not False:
            failures.append("voiceFloat waveform active while recognizing")
        if c.get("float_wave_spin_running") is not True:
            failures.append("voiceFloat glyph timer not running while recognizing")
        if c.get("float_wave_spin_phase_advanced") is not True:
            failures.append("voiceFloat spin phase did not advance")
        if c.get("float_wave_idle_active") is not False:
            failures.append("voiceFloat glyph still active after idle")
        if c.get("float_wave_idle_timer_running") is not False:
            failures.append("voiceFloat glyph timer still running after idle")
        if float(c.get("float_wave_idle_level") or 0.0) != 0.0:
            failures.append("voiceFloat level not reset after idle: %r"
                            % (c.get("float_wave_idle_level"),))
        if float(c.get("float_wave_idle_history_max") or 0.0) != 0.0:
            failures.append("voiceFloat history not reset after idle: %r"
                            % (c.get("float_wave_idle_history_max"),))

        # ---- P3c-1 设置三页签 ----
        if not c.get("settings_func_found"):
            failures.append("settingsFuncTab objectName not found in QML tree")
        if c.get("settings_func_game_on") != c.get("settings_game_before"):
            failures.append("func tab gameOn=%r != state.enabled.game=%r"
                            % (c.get("settings_func_game_on"), c.get("settings_game_before")))
        if int(c.get("settings_func_device_count") or 0) < 1:
            failures.append("func tab deviceList empty")
        if not isinstance(c.get("settings_toggle_off"), dict) or \
                c["settings_toggle_off"].get("ok") is not True:
            failures.append("set_mode_enabled(game)=%r" % (c.get("settings_toggle_off"),))
        if c.get("settings_game_after_toggle") == c.get("settings_game_before"):
            failures.append("set_mode_enabled did not flip state.enabled.game (%r)"
                            % (c.get("settings_game_after_toggle"),))
        if c.get("settings_func_game_on_after") != c.get("settings_game_after_toggle"):
            failures.append("func tab gameOn did not follow state: %r != %r"
                            % (c.get("settings_func_game_on_after"),
                               c.get("settings_game_after_toggle")))
        if c.get("settings_game_restored") != c.get("settings_game_before"):
            failures.append("state.enabled.game not restored: %r != %r"
                            % (c.get("settings_game_restored"),
                               c.get("settings_game_before")))
        if not isinstance(c.get("settings_nested_write"), dict) or \
                c["settings_nested_write"].get("ok") is not True:
            failures.append("set_config_nested=%r" % (c.get("settings_nested_write"),))
        if c.get("settings_nested_readback") != c.get("settings_nested_value"):
            failures.append("ocr.func3.stable_frames readback=%r != %r"
                            % (c.get("settings_nested_readback"),
                               c.get("settings_nested_value")))

        if not c.get("settings_voice_found"):
            failures.append("settingsVoiceTab objectName not found in QML tree")
        if c.get("settings_voice_backend") != c.get("settings_voice_state_backend"):
            failures.append("voice tab backend=%r != state.tts.backend=%r"
                            % (c.get("settings_voice_backend"),
                               c.get("settings_voice_state_backend")))
        if int(c.get("settings_voice_roles") or 0) < 1:
            failures.append("voice tab roles empty")
        if c.get("settings_voice_backend") == "sapi" and \
                c.get("settings_voice_rows") != c.get("settings_voice_sapi_count"):
            failures.append("voice tab rows=%r != state.voices.sapi=%r"
                            % (c.get("settings_voice_rows"),
                               c.get("settings_voice_sapi_count")))

        if not c.get("settings_hotkey_found"):
            failures.append("settingsHotkeyTab objectName not found in QML tree")
        if int(c.get("settings_hotkey_rows") or 0) < 1:
            failures.append("hotkey tab has no hotkeys loaded")
        for name in ("settings_capture_start", "settings_capture_end"):
            if not isinstance(c.get(name), dict) or c[name].get("ok") is not True:
                failures.append("%s=%r" % (name, c.get(name)))
        if c.get("settings_hotkey_occupied"):
            conflict = c.get("settings_hotkey_conflict")
            if not isinstance(conflict, dict) or conflict.get("ok") is not False:
                failures.append("occupied key was not rejected: %r" % (conflict,))
            elif "冲突" not in str(conflict.get("error") or ""):
                failures.append("conflict error=%r" % (conflict.get("error"),))
        if c.get("settings_hotkey_free"):
            if not isinstance(c.get("settings_hotkey_set"), dict) or \
                    c["settings_hotkey_set"].get("ok") is not True:
                failures.append("set_hotkey(free)=%r" % (c.get("settings_hotkey_set"),))
            if c.get("settings_hotkey_after_set") != c.get("settings_hotkey_free"):
                failures.append("hotkeys.stop_speak=%r != %r"
                                % (c.get("settings_hotkey_after_set"),
                                   c.get("settings_hotkey_free")))
            if not isinstance(c.get("settings_hotkey_restore"), dict) or \
                    c["settings_hotkey_restore"].get("ok") is not True:
                failures.append("set_hotkey(restore)=%r"
                                % (c.get("settings_hotkey_restore"),))
            if c.get("settings_hotkey_restored") != c.get("settings_hotkey_original"):
                failures.append("hotkeys.stop_speak not restored: %r != %r"
                                % (c.get("settings_hotkey_restored"),
                                   c.get("settings_hotkey_original")))

        # ---- P3c-2a：翻译设置 / 识别设置 ----
        if not c.get("settings_trans_found"):
            failures.append("settingsTransTab not found")
        else:
            if c.get("settings_trans_local_count") != c.get("settings_trans_local_state"):
                failures.append("localCount=%r != state.models.local=%r"
                                % (c.get("settings_trans_local_count"),
                                   c.get("settings_trans_local_state")))
            if c.get("settings_trans_online_count") != c.get("settings_trans_online_state"):
                failures.append("onlineCount=%r != state.models.online=%r"
                                % (c.get("settings_trans_online_count"),
                                   c.get("settings_trans_online_state")))
            if c.get("settings_trans_source") != c.get("settings_trans_source_state"):
                failures.append("sourceLang=%r != state.translation.source_lang=%r"
                                % (c.get("settings_trans_source"),
                                   c.get("settings_trans_source_state")))
            if c.get("settings_trans_target") != c.get("settings_trans_target_state"):
                failures.append("targetLang=%r != state.translation.target_lang=%r"
                                % (c.get("settings_trans_target"),
                                   c.get("settings_trans_target_state")))
            if c.get("settings_trans_switches") != 5:
                failures.append("trans switchCount=%r != 5"
                                % (c.get("settings_trans_switches"),))
            if not isinstance(c.get("settings_trans_same_write"), dict) or \
                    c["settings_trans_same_write"].get("ok") is not True:
                failures.append("set_config(translation.func1_enabled)=%r"
                                % (c.get("settings_trans_same_write"),))
            if c.get("settings_trans_same_readback") is not True:
                failures.append("translation.func1_enabled readback=%r"
                                % (c.get("settings_trans_same_readback"),))

        if not c.get("settings_recog_found"):
            failures.append("settingsRecogTab not found")
        else:
            if c.get("settings_recog_switches") != 4:
                failures.append("recog switchCount=%r != 4"
                                % (c.get("settings_recog_switches"),))
            props = c.get("settings_recog_props") or {}
            state = c.get("settings_recog_state") or {}
            for key in ("func1Copy", "func1Read", "func2Copy", "func2Read"):
                if bool(props.get(key)) != bool(state.get(key)):
                    failures.append("recog %s=%r != state %r"
                                    % (key, props.get(key), state.get(key)))
            if not isinstance(c.get("settings_recog_same_write"), dict) or \
                    c["settings_recog_same_write"].get("ok") is not True:
                failures.append("set_config(recognition.func2_copy)=%r"
                                % (c.get("settings_recog_same_write"),))
            if c.get("settings_recog_same_readback") is not True:
                failures.append("recognition.func2_copy readback=%r"
                                % (c.get("settings_recog_same_readback"),))

        # ---- P3c-2b：个人词库 + state.tts 导出字段 ----
        if not c.get("settings_hw_found"):
            failures.append("settingsHotwordTab not found")
        else:
            if c.get("settings_hw_text") != c.get("settings_hw_expected_text"):
                failures.append("hotword tab text differs from config asr.hotwords")
            if c.get("settings_hw_total") != c.get("settings_hw_expected_total"):
                failures.append("hotword totalCount=%r != %r"
                                % (c.get("settings_hw_total"),
                                   c.get("settings_hw_expected_total")))
            if c.get("settings_hw_candidates") != c.get("settings_hw_expected_candidates"):
                failures.append("hotword candidateCount=%r != %r"
                                % (c.get("settings_hw_candidates"),
                                   c.get("settings_hw_expected_candidates")))
            if c.get("settings_hw_fake_candidates") != 1:
                failures.append("fake candidate not rendered: candidateCount=%r != 1"
                                % (c.get("settings_hw_fake_candidates"),))
            if c.get("settings_hw_fake_qml_warnings"):
                failures.append("candidate row render produced %r QML messages"
                                % (c.get("settings_hw_fake_qml_warnings"),))
            if c.get("settings_hw_candidates_restored") != c.get("settings_hw_expected_candidates"):
                failures.append("candidateCount after restoring list_candidates=%r != %r"
                                % (c.get("settings_hw_candidates_restored"),
                                   c.get("settings_hw_expected_candidates")))
            if not isinstance(c.get("settings_hw_save"), dict) or \
                    c["settings_hw_save"].get("ok") is not True:
                failures.append("hotwords_save=%r" % (c.get("settings_hw_save"),))
            if c.get("settings_hw_saved_ok") is not True:
                failures.append("asr.hotwords changed after same-value save (count=%r)"
                                % (c.get("settings_hw_saved_count"),))
        if c.get("tts_state_has_export_dir") is not True or \
                c.get("tts_state_has_filename_pattern") is not True:
            failures.append("state.tts missing export fields: export_dir=%r filename_pattern=%r"
                            % (c.get("tts_state_has_export_dir"),
                               c.get("tts_state_has_filename_pattern")))

        # ---- 文本框顶部对齐 / 首页结果复制 / InfoTip 悬停 ----
        if c.get("textarea_count") != 6:
            failures.append("textarea count=%r != 6" % (c.get("textarea_count"),))
        if c.get("home_result_area_found") is not True:
            failures.append("homeResultArea not found")
        else:
            if c.get("home_result_area_readonly") is not True:
                failures.append("homeResultArea is not readOnly")
            if c.get("home_result_area_select_by_mouse") is not True:
                failures.append("homeResultArea selectByMouse is not enabled")
        for key in ("home_result_area_valign", "translate_input_valign",
                    "translate_output_valign", "tts_textarea_valign",
                    "voice_output_valign", "hotword_list_valign"):
            if c.get(key) != 32:  # Qt.AlignTop
                failures.append("%s=%r != Text.AlignTop(32)" % (key, c.get(key)))
        if c.get("home_result_area_text") != "复制校验第一行\n复制校验第二行":
            failures.append("homeResultArea text=%r"
                            % (c.get("home_result_area_text"),))
        if c.get("home_copy_clipboard") != c.get("home_copy_expected"):
            failures.append("home copy clipboard=%r != expected %r"
                            % (c.get("home_copy_clipboard"), c.get("home_copy_expected")))
        if c.get("home_copy_status") != "已复制识别结果到剪贴板" or \
                c.get("home_copy_status_kind") != "ok":
            failures.append("home copy status=%r kind=%r"
                            % (c.get("home_copy_status"), c.get("home_copy_status_kind")))
        if c.get("page_tip_found") is not True:
            failures.append("pageDescTip not found")
        else:
            if c.get("page_tip_text") != "选择一种识别方式开始朗读":
                failures.append("pageDescTip text=%r" % (c.get("page_tip_text"),))
            if c.get("page_tip_visible_initial") is not False:
                failures.append("pageDescTip visible before hover")
            if c.get("page_tip_visible_hover") is not True:
                failures.append("pageDescTip not visible on hover")
            if c.get("page_tip_visible_after_leave") is not False:
                failures.append("pageDescTip did not hide after pointer leave")
        if c.get("scope_tip_found") is not True or \
                c.get("scope_tip_text") != "所有功能共用此结果区，显示最近一次识别结果":
            failures.append("resultScopeTip missing/text=%r" % (c.get("scope_tip_text"),))
        if c.get("copy_btn_found") is not True:
            failures.append("homeCopyBtn not found")
        else:
            if c.get("copy_btn_tip") != "复制":
                failures.append("homeCopyBtn tip=%r" % (c.get("copy_btn_tip"),))
            if c.get("copy_btn_tip_initial") is not False:
                failures.append("homeCopyBtn tip visible before hover")
            if c.get("copy_btn_tip_visible_hover") is not True:
                failures.append("homeCopyBtn tip not visible on hover")
            if c.get("copy_btn_tip_visible_after_leave") is not False:
                failures.append("homeCopyBtn tip did not hide after pointer leave")

        # ---- 设置页配置管理条（导入 / 导出 / 恢复全部默认） ----
        if c.get("config_bar_found") is not True:
            failures.append("configBar not found")
        else:
            if c.get("config_bar_hidden_on_home") is not True:
                failures.append("configBar visible on home page")
            if c.get("config_bar_visible_settings") is not True:
                failures.append("configBar not visible on settings page")
            if c.get("config_buttons_found") is not True:
                failures.append("config import/export/reset buttons missing")
            else:
                if c.get("config_export_exists") is not True:
                    failures.append("config export file not created")
                if c.get("config_export_matches_config") is not True:
                    failures.append("exported config does not match current config")
                if c.get("config_export_kind") != "ok" or \
                        c.get("config_export_status") != "已导出当前配置":
                    failures.append("config export status=%r kind=%r"
                                    % (c.get("config_export_status"),
                                       c.get("config_export_kind")))
                if not str(c.get("config_export_path") or "").endswith("exported.yaml"):
                    failures.append("config export path=%r" % (c.get("config_export_path"),))
                if c.get("config_reset_dialog_open") is not True:
                    failures.append("reset defaults confirm dialog did not open")
                if c.get("config_reset_dialog_kind") != "reset":
                    failures.append("reset confirm kind=%r" % (c.get("config_reset_dialog_kind"),))
                if c.get("config_reset_dialog_title") != "恢复全部默认设置":
                    failures.append("reset confirm title=%r" % (c.get("config_reset_dialog_title"),))
                if "defaults.yaml" not in str(c.get("config_reset_dialog_message") or ""):
                    failures.append("reset confirm message=%r"
                                    % (c.get("config_reset_dialog_message"),))
                if c.get("config_reset_dialog_accept_label") != "确认恢复":
                    failures.append("reset confirm accept label=%r"
                                    % (c.get("config_reset_dialog_accept_label"),))
                if c.get("config_reset_not_run_yet") is not True:
                    failures.append("reset defaults ran before confirm")
                if c.get("config_dialog_cancel_btn_found") is not True:
                    failures.append("confirm dialog cancel button not found")
                if c.get("config_reset_cancelled_closed") is not True:
                    failures.append("reset confirm dialog not closed after cancel")
                if c.get("config_reset_cancelled_not_run") is not True:
                    failures.append("reset defaults ran after cancel")
                if c.get("config_reset_dialog_reopened") is not True:
                    failures.append("reset confirm dialog did not reopen")
                if c.get("config_dialog_ok_btn_found") is not True:
                    failures.append("confirm dialog ok button not found")
                if c.get("config_reset_dialog_closed_after_ok") is not True:
                    failures.append("reset confirm dialog not closed after confirm")
                if c.get("config_reset_status") != "已恢复全部默认配置" or \
                        c.get("config_reset_kind") != "ok":
                    failures.append("config reset status=%r kind=%r"
                                    % (c.get("config_reset_status"),
                                       c.get("config_reset_kind")))
                if c.get("config_reset_hotkeys_default") is not True:
                    failures.append("reset defaults did not restore default hotkeys")
                if c.get("config_reset_kept_hotwords") is not True:
                    failures.append("reset defaults dropped asr.hotwords")
                if c.get("config_reset_changed") is not True:
                    failures.append("reset defaults did not change config")
                if c.get("config_import_dialog_open") is not True:
                    failures.append("import confirm dialog did not open after picking file")
                if c.get("config_import_dialog_kind") != "import":
                    failures.append("import confirm kind=%r"
                                    % (c.get("config_import_dialog_kind"),))
                if c.get("config_import_dialog_title") != "导入配置":
                    failures.append("import confirm title=%r"
                                    % (c.get("config_import_dialog_title"),))
                if not str(c.get("config_import_pending") or "").endswith("exported.yaml"):
                    failures.append("import pending path=%r"
                                    % (c.get("config_import_pending"),))
                if c.get("config_import_not_run_yet") is not True:
                    failures.append("import ran before confirm")
                if c.get("config_import_cancelled_closed") is not True:
                    failures.append("import confirm dialog not closed after cancel")
                if c.get("config_import_cancelled_not_run") is not True:
                    failures.append("import ran after cancel")
                if c.get("config_import_dialog_reopened") is not True:
                    failures.append("import confirm dialog did not reopen")
                if c.get("config_import_dialog_closed_after_ok") is not True:
                    failures.append("import confirm dialog not closed after confirm")
                if c.get("config_import_status") != "已导入并应用配置" or \
                        c.get("config_import_kind") != "ok":
                    failures.append("config import status=%r kind=%r"
                                    % (c.get("config_import_status"),
                                       c.get("config_import_kind")))
                if c.get("config_import_restored") is not True:
                    failures.append("import config did not restore exported config")

        if len(c.get("shots") or {}) != 23:
            failures.append("shots count=%r != 23" % (len(c.get("shots") or {}),))
        for name, shot in (c.get("shots") or {}).items():
            if not shot.get("ok") or shot.get("colors", 0) <= 50:
                failures.append("shot %s: ok=%r colors=%r size=%r"
                                % (name, shot.get("ok"), shot.get("colors"), shot.get("size")))
        if c.get("slider_found") is not True:
            failures.append("ttsRateSlider not found")
        else:
            if c.get("slider_hovered") is not True:
                failures.append("slider hover state not triggered")
            if c.get("slider_bubble_visible") is not True:
                failures.append("slider value bubble not visible on hover")
            if c.get("slider_display_value") != "5":
                failures.append("slider displayValue=%r != '5'"
                                % (c.get("slider_display_value"),))
            if c.get("slider_bubble_hidden_after_leave") is not True:
                failures.append("slider value bubble did not hide after pointer leave")
        if c.get("qt_messages"):
            failures.append("qt messages: %r" % (c.get("qt_messages"),))
        if not c.get("closing"):
            failures.append("shell not closing after shutdown")

    stderr_tail = (proc.stderr or "")[-3000:]
    if proc.returncode == 0 and child is not None:
        for bad in ("TypeError", "ReferenceError", "Unable to assign", "Cannot assign",
                    "is not defined"):
            if bad in stderr_tail:
                failures.append("stderr contains %s" % bad)

    report = {
        "ok": not failures,
        "failures": failures,
        "child_returncode": proc.returncode,
        "stderr_tail": stderr_tail,
        "checks": child["checks"] if child else None,
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if not failures:
        print("QML_PROBE_OK")
    return 0 if not failures else 1


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "--child":
        sys.exit(run_child(sys.argv[2]))
    sys.exit(main())
