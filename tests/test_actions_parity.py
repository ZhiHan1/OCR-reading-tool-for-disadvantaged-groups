"""P1 搬家守门测试：动作层 ``controllers/app_actions.py`` 与两套 UI 转发。

覆盖六类：
1. 动作集合三方一致（``WebApi.do_*`` / ``AppActions.ACTION_NAMES`` /
   ``QmlBridge.ACTION_NAMES``）；
2. ``WebApi.do_*`` 确实只是转发薄壳；
3. 分层隔离：``controllers/`` 不得导入 Qt；
4. ``snapshot()`` 形状与 ``state`` 动作返回契约；
5. 经最小 ``WebApi.__new__`` 实例调用 ``do_speak`` / ``do_copy_text`` 的行为等价；
6. QML 侧 ``callAction("...")`` / ``api.call("...")`` 写的动作名必须在白名单内。
"""
import ast
import re
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
API_PY = ROOT / "qt_web" / "api.py"
ACTIONS_PY = ROOT / "controllers" / "app_actions.py"
CONTROLLERS_DIR = ROOT / "controllers"
QML_DIR = ROOT / "qt_qml" / "qml"

#: QML 里真正在用的动作（P2 首页/主题 + P3a 翻译/文字转语音/关于 + P3b 语音输入/悬浮窗）。
#: 集合变化必须同步这里，防止悄悄扩面。
EXPECTED_QML_ACTIONS = {
    "trigger_func1", "func2_select", "func2_read", "func2_clear",
    "toggle_scan", "reselect_scan", "clear_scan",
    "set_theme", "set_frost", "copy_text", "stop_speak",
    # P3a（qt_qml/qml/TranslatePage.qml / TtsPage.qml）
    "translate", "speak", "tts_preview", "tts_export", "pick_folder", "open_folder",
    # P3b（qt_qml/qml/VoicePage.qml / VoiceFloat.qml）
    "asr_start", "asr_stop", "asr_state", "asr_load_model", "asr_devices",
    "hotwords_learn", "set_config",
    # P3c-1（qt_qml/qml/SettingsFuncTab.qml / SettingsVoiceTab.qml / SettingsHotkeyTab.qml）
    "set_mode_enabled", "set_config_nested",
    "set_hotkey", "reset_hotkeys", "hotkey_capture_start", "hotkey_capture_end",
    # P3c-2a（qt_qml/qml/SettingsTransTab.qml / SettingsRecogTab.qml）
    "scan_model_folders", "open_model_folder", "pick_file",
    "add_local_model", "enable_local_model", "disable_local_model",
    "add_online_model", "enable_online_model", "remove_online_model",
    "test_online_model", "test_online_config",
    # P3c-2b（qt_qml/qml/SettingsHotwordTab.qml）
    "hotwords", "hotwords_save", "hotwords_add", "hotwords_export",
    "hotwords_accept", "hotwords_dismiss",
    # 设置页底部配置管理条（qt_qml/qml/ConfigBar.qml）
    "reset_defaults", "import_config", "export_config",
}

#: QML 调用动作的两种写法：辅助函数 ``callAction("x")`` 与直连 ``api.call("x")``。
QML_CALL_PATTERNS = (
    re.compile(r'callAction\(\s*"([A-Za-z0-9_]+)"'),
    re.compile(r'api\.call\(\s*"([A-Za-z0-9_]+)"'),
)

EXPECTED_ACTION_NAMES = (
    "scan_model_folders", "open_model_folder", "state", "set_theme",
    "set_frost", "clear_result", "stop_speak", "trigger_func1",
    "func2_select", "func2_read", "func2_clear", "toggle_scan",
    "reselect_scan", "clear_scan", "translate", "speak",
    "copy_text", "tts_preview", "tts_export", "pick_folder",
    "open_folder", "pick_file", "asr_start", "asr_stop",
    "asr_state", "asr_load_model", "asr_models", "asr_devices",
    "hotwords", "hotwords_add", "hotwords_save", "hotwords_accept",
    "hotwords_dismiss", "hotwords_learn", "hotwords_export",
    "set_config", "set_config_nested", "set_mode_enabled",
    "reset_defaults", "import_config", "export_config",
    "set_hotkey", "reset_hotkeys", "hotkey_capture_start",
    "hotkey_capture_end", "enable_local_model", "disable_local_model",
    "remove_local_model", "add_local_model", "enable_online_model",
    "remove_online_model", "add_online_model", "test_online_model",
    "test_online_config",
)

EXPECTED_STATE_KEYS = {
    "theme", "frost", "enabled", "queueModes", "regions", "running",
    "hotkeys", "asr", "translation", "tts", "voices", "models",
    "recognition", "ocr",
}


def _class_node(path: Path, name: str):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == name:
            return node
    return None


class ActionSetParityTest(unittest.TestCase):
    """守门 1：三方动作集合必须一致。"""

    def test_action_names_match_webapi_and_qml(self):
        from controllers.app_actions import AppActions
        from qt_qml.bridge import QmlBridge

        webapi = _class_node(API_PY, "WebApi")
        self.assertIsNotNone(webapi)
        do_names = {
            node.name[3:]
            for node in webapi.body
            if isinstance(node, ast.FunctionDef) and node.name.startswith("do_")
        }
        names = tuple(AppActions.ACTION_NAMES)
        self.assertEqual(len(names), 54, f"动作数应为 54，实际 {len(names)}")
        self.assertEqual(names, EXPECTED_ACTION_NAMES, "ACTION_NAMES 顺序/清单被改动")
        self.assertEqual(do_names, set(names),
                         "WebApi.do_* 与 AppActions.ACTION_NAMES 不一致")
        self.assertEqual(tuple(QmlBridge.ACTION_NAMES), names,
                         "QmlBridge.ACTION_NAMES 与 AppActions.ACTION_NAMES 不一致")
        for name in names:
            self.assertTrue(
                callable(getattr(AppActions, name, None)),
                f"AppActions.{name} 必须是公开可调用方法",
            )
            self.assertFalse(name.startswith("_"), f"{name} 不应是私有方法")


class ForwarderTest(unittest.TestCase):
    """守门 2：WebApi.do_* 只转发到 self.actions.<action>(p)。"""

    def test_every_do_method_is_a_thin_forwarder(self):
        from controllers.app_actions import AppActions

        webapi = _class_node(API_PY, "WebApi")
        funcs = {
            node.name[3:]: node
            for node in webapi.body
            if isinstance(node, ast.FunctionDef) and node.name.startswith("do_")
        }
        for name in AppActions.ACTION_NAMES:
            node = funcs.get(name)
            self.assertIsNotNone(node, f"WebApi 缺少 do_{name}")
            body = [
                stmt for stmt in node.body
                if not (isinstance(stmt, ast.Expr)
                        and isinstance(stmt.value, ast.Constant)
                        and isinstance(stmt.value.value, str))
            ]
            self.assertEqual(len(body), 1,
                             f"do_{name} 应只有一条转发语句，实际 {len(body)} 条")
            stmt = body[0]
            self.assertIsInstance(stmt, ast.Return, f"do_{name} 应直接 return 转发结果")
            call = stmt.value
            self.assertIsInstance(call, ast.Call, f"do_{name} 应调用 AppActions 方法")
            self.assertIsInstance(call.func, ast.Attribute, f"do_{name} 转发目标必须是属性访问")
            self.assertEqual(call.func.attr, name, f"do_{name} 转发到了错误的方法")
            owner = call.func.value
            is_actions_attr = (
                isinstance(owner, ast.Attribute)
                and owner.attr == "actions"
                and isinstance(owner.value, ast.Name)
                and owner.value.id == "self"
            )
            is_getattr = (
                isinstance(call.func, ast.Attribute)
                and isinstance(owner, ast.Call)
                and isinstance(owner.func, ast.Name)
                and owner.func.id == "getattr"
            )
            self.assertTrue(is_actions_attr or is_getattr,
                            f"do_{name} 必须经 self.actions 转发，不得重写业务逻辑")


class LayeringIsolationTest(unittest.TestCase):
    """守门 3：动作层与 controllers/ 不感知界面（不得导入 Qt）。"""

    FORBIDDEN = ("PySide6", "QtCore", "QtGui", "QtWidgets")

    def _assert_no_qt_import(self, path: Path):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    for bad in self.FORBIDDEN:
                        self.assertNotIn(bad, alias.name,
                                         f"{path.name} 不得导入 {alias.name}")
            elif isinstance(node, ast.ImportFrom):
                module = node.module or ""
                for bad in self.FORBIDDEN:
                    self.assertNotIn(bad, module,
                                     f"{path.name} 不得从 {module} 导入")
                for alias in node.names:
                    for bad in self.FORBIDDEN:
                        self.assertNotIn(bad, alias.name,
                                         f"{path.name} 不得导入 {alias.name}")

    def test_app_actions_has_no_qt_imports(self):
        self._assert_no_qt_import(ACTIONS_PY)
        src = ACTIONS_PY.read_text(encoding="utf-8")
        for bad in self.FORBIDDEN:
            self.assertNotIn(bad, src, f"app_actions.py 不得出现 {bad}")

    def test_all_controllers_have_no_pyside6_imports(self):
        for path in sorted(CONTROLLERS_DIR.glob("*.py")):
            self._assert_no_qt_import(path)


class SnapshotShapeTest(unittest.TestCase):
    """守门 4：snapshot() 顶层形状与 state 动作返回契约。"""

    class _Config:
        data = {}

        def get(self, *keys, default=None):
            return default

    def _host(self):
        return SimpleNamespace(
            config=self._Config(),
            app=SimpleNamespace(_lazy={}),
            win=SimpleNamespace(
                _enabled={"func1": True, "func2": True},
                _queue_mode={"func1": False, "func2": True},
                voice=SimpleNamespace(
                    model_status="idle",
                    registry=SimpleNamespace(list=lambda: []),
                ),
            ),
            input_devices=[],
            push=lambda msg: None,
            later=lambda ms, fn: None,
        )

    def test_snapshot_keys_and_state_action(self):
        from controllers.app_actions import AppActions

        actions = AppActions(self._host())
        fake_mm = SimpleNamespace(get_all_models=lambda: [])
        with mock.patch.object(actions, "_model_manager", return_value=fake_mm), \
                mock.patch.object(actions, "_sensevoice_ready", return_value=False), \
                mock.patch("core.tts.get_available_voices", return_value=[]), \
                mock.patch("core.edge_tts_backend.get_voices", return_value=[]):
            state = actions.snapshot()
            result = actions.state({})
        self.assertEqual(set(state), EXPECTED_STATE_KEYS)
        self.assertEqual(result.get("ok"), True)
        self.assertEqual(set(result.get("state") or {}), EXPECTED_STATE_KEYS)

    def test_snapshot_tts_export_fields(self):
        """state.tts 必须带 export_dir / filename_pattern（web tts.js:87,96 读这两个键）。

        两套 UI 都不写这两个键，所以默认值必须是空串而不是 None
        （TtsPage 的 TextField 与 web 的 A.esc 都直接吃它）。
        """
        from controllers.app_actions import AppActions

        actions = AppActions(self._host())
        fake_mm = SimpleNamespace(get_all_models=lambda: [])
        with mock.patch.object(actions, "_model_manager", return_value=fake_mm), \
                mock.patch.object(actions, "_sensevoice_ready", return_value=False), \
                mock.patch("core.tts.get_available_voices", return_value=[]), \
                mock.patch("core.edge_tts_backend.get_voices", return_value=[]):
            tts = actions.snapshot()["tts"]
        self.assertIn("export_dir", tts)
        self.assertIn("filename_pattern", tts)
        self.assertEqual(tts["export_dir"], "")
        self.assertEqual(tts["filename_pattern"], "")

        class _ExportConfig:
            """只回答导出相关的两个键，其余退回 default（与真 Config.get 同签名）。"""

            def get(self, *keys, default=None):
                return {
                    "export_dir": "D:/语音导出",
                    "filename_pattern": "稿_%Y%m%d",
                }.get(keys[-1] if keys else "", default)

        host = self._host()
        host.config = _ExportConfig()
        actions2 = AppActions(host)
        with mock.patch.object(actions2, "_model_manager", return_value=fake_mm), \
                mock.patch.object(actions2, "_sensevoice_ready", return_value=False), \
                mock.patch("core.tts.get_available_voices", return_value=[]), \
                mock.patch("core.edge_tts_backend.get_voices", return_value=[]):
            tts2 = actions2.snapshot()["tts"]
        self.assertEqual(tts2["export_dir"], "D:/语音导出")
        self.assertEqual(tts2["filename_pattern"], "稿_%Y%m%d")


class WebApiBehaviorSampleTest(unittest.TestCase):
    """守门 5：最小 WebApi.__new__ 实例经懒 actions 仍满足原行为契约。"""

    def _speak_api(self):
        from qt_web.api import WebApi

        api = WebApi.__new__(WebApi)
        api.app = mock.Mock()
        api.app.tts_service = mock.Mock()
        return api

    def test_speak_uses_manual_mode_and_reports_errors(self):
        api = self._speak_api()
        result = api.do_speak({"text": "你好，这是语音测试。"})
        api.app.tts_service.speak.assert_called_once_with(
            "你好，这是语音测试。", interrupt=True, dedup=False)
        self.assertEqual(result, {"ok": True})

        empty = api.do_speak({"text": ""})
        self.assertFalse(empty.get("ok"))
        self.assertIn("测试文本", empty.get("error", ""))
        self.assertEqual(api.app.tts_service.speak.call_count, 1)

        api.app.tts_service.speak.side_effect = RuntimeError("SAPI 初始化失败")
        failed = api.do_speak({"text": "你好。"})
        self.assertFalse(failed.get("ok"))
        self.assertIn("SAPI", failed.get("error", ""))

    def test_copy_text_writes_clipboard_and_cancels_pending(self):
        from qt_web.api import WebApi

        class FakeClipboard:
            def __init__(self, readback=None):
                self.calls = []
                self.stored = ""
                self._readback = readback

            def setText(self, text):
                self.calls.append(text)
                self.stored = text

            def text(self):
                return self.stored if self._readback is None else self._readback

        api = WebApi.__new__(WebApi)
        api.app = SimpleNamespace(cursor_input=mock.Mock())
        clip = FakeClipboard()
        with mock.patch("PySide6.QtGui.QGuiApplication.clipboard", return_value=clip):
            result = api.do_copy_text({"text": "你好，世界"})
        self.assertEqual(result, {"ok": True})
        self.assertEqual(clip.calls, ["你好，世界"])
        api.app.cursor_input.cancel_pending.assert_called_once_with()

        bad = FakeClipboard(readback="其他程序写入")
        with mock.patch("PySide6.QtGui.QGuiApplication.clipboard", return_value=bad):
            failed = api.do_copy_text({"text": "要复制的文字"})
        self.assertFalse(failed.get("ok"))
        self.assertIn("剪贴板", failed.get("error", ""))


class ClearResultSessionSafetyTest(unittest.TestCase):
    """P1-3：clear_result 不得把 voice.session 置 None（否则后续 voice.close 抛 TypeError）。"""

    def test_clear_result_keeps_voice_session_and_cancels_pending(self):
        from controllers.app_actions import AppActions

        voice = SimpleNamespace(session=7)
        cursor = mock.Mock()
        host = SimpleNamespace(
            win=SimpleNamespace(voice=voice, cursor_input=cursor),
            app=None,
        )
        actions = AppActions(host)
        result = actions.clear_result({})
        self.assertEqual(result, {"ok": True})
        self.assertEqual(voice.session, 7, 'clear_result 不能清掉录音会话号 voice.session')
        cursor.cancel_pending.assert_called_once_with()


class QmlActionUsageTest(unittest.TestCase):
    """守门 6：QML 里写的动作名必须在动作白名单内，且清单与预期一致。"""

    def _qml_texts(self):
        files = sorted(QML_DIR.glob("*.qml"))
        self.assertGreaterEqual(len(files), 5, "qt_qml/qml/ 下 .qml 文件数量异常")
        return {path.name: path.read_text(encoding="utf-8") for path in files}

    def test_qml_called_actions_are_whitelisted(self):
        from controllers.app_actions import AppActions

        allowed = set(AppActions.ACTION_NAMES)
        bad = []
        for name, text in self._qml_texts().items():
            for pattern in QML_CALL_PATTERNS:
                for action in pattern.findall(text):
                    if action not in allowed:
                        bad.append(f"{name}: {action}")
        self.assertEqual(bad, [], "QML 调用了不存在的动作: " + ", ".join(bad))

    def test_qml_action_set_matches_expected(self):
        used = set()
        for text in self._qml_texts().values():
            for pattern in QML_CALL_PATTERNS:
                used.update(pattern.findall(text))
        self.assertEqual(used, EXPECTED_QML_ACTIONS,
                         "QML 实际动作集合变化，需同步 EXPECTED_QML_ACTIONS")


if __name__ == "__main__":
    unittest.main()
