"""Windows 11 Fluent（Qt Quick / QML）界面：与 Web UI 并列的第二套壳。

本包只做界面适配，业务动作与状态全部来自 `controllers/app_actions.py`。
约定：`qt_qml` 不得导入 QtWebEngine / QtWebChannel（守门见
`tests/test_ui_isolation.py`），因此两套 UI 可以各自独立打包。
"""
