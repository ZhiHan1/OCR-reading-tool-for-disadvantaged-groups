import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "."

/* 设置 · 按键设置页签：照 qt_web/web/js/pages/settings.js:436-488 与
   qt_web/web/js/core/keys.js:96-223（键帽显示 + 录制流程）。

   六个热键的顺序与文案与 web 的 HOTKEY_ITEMS 完全一致。

   录制协议（controllers/app_actions.py:757-790）：
   - 点键帽 → hotkey_capture_start{}（暂停全局热键，避免按 F7 触发功能1）；
   - 拿到键 → hotkey_capture_end{} **必须** 调（成功 / 取消 / 失焦都算），
     否则全局热键会一直处于暂停状态；
   - set_hotkey{key, value} → {ok, value, hotkeys}；value 是后端键名（"f8" / "ctrl+f7"）。

   与 web 的差异（有意）：web 按 ESC 会清空绑定（keys.js:196-201），
   这里按 ESC 只取消、不写配置（用户期望「退出录制」而不是「删掉快捷键」）；
   恢复默认不用弹窗，改成「点一次变确认态，3 秒内再点才执行」。 */
Item {
    id: page

    objectName: "settingsHotkeyTab"
    implicitHeight: col.implicitHeight
    width: parent ? parent.width : 0

    readonly property var st: (typeof api !== "undefined" && api.state) ? api.state : ({})

    /* 六个热键（顺序即展示顺序，见 settings.js:439-446） */
    readonly property var items: [
        { key: "func1_trigger", label: "功能1 · 框选朗读" },
        { key: "func2_select", label: "功能2 · 选择区域" },
        { key: "func2_read", label: "功能2 · 朗读" },
        { key: "func3_toggle", label: "功能3 · 启动/暂停" },
        { key: "func3_reselect", label: "功能3 · 重新选择" },
        { key: "stop_speak", label: "全局 · 停止朗读" }
    ]
    readonly property int rowCount: 6

    /* 本地副本：初值来自 api.state.hotkeys，写入后按返回的 hotkeys 刷新 */
    property var hotkeys: ({})
    /* 正在录制的键名（"" = 未录制） */
    property string capturing: ""
    property string errorText: ""
    property string statusText: ""
    /* 恢复默认的两步确认态 */
    property bool resetArmed: false

    function callAction(name, payload) {
        if (typeof api === "undefined")
            return null
        return api.call(name, payload || {})
    }

    function setError(text) {
        page.errorText = String(text || "")
    }

    function hotkeyValue(key) {
        var map = page.hotkeys || ({})
        var v = map[key]
        return (v === undefined || v === null) ? "" : String(v)
    }

    function applyHotkeys(map) {
        if (!map)
            return
        page.hotkeys = map
    }

    /* 键帽显示：逐字照 keys.js:96-112（ctrl+f1 → Ctrl+F1、esc → Esc、
       space → Space、单字符大写、其它首字母大写；空值 → 未绑定快捷键） */
    function displayKey(value) {
        var v = String(value || "")
        if (v === "")
            return "未绑定快捷键"
        var parts = v.split("+")
        var out = []
        for (var i = 0; i < parts.length; i++) {
            var p = parts[i]
            if (p === "ctrl")
                out.push("Ctrl")
            else if (p === "alt")
                out.push("Alt")
            else if (p === "shift")
                out.push("Shift")
            else if (p === "windows")
                out.push("Win")
            else if (p === "esc")
                out.push("Esc")
            else if (p === "space")
                out.push("Space")
            else if (p.length <= 3 && /^f\d+$/i.test(p))
                out.push(p.toUpperCase())
            else if (p.length === 1)
                out.push(p.toUpperCase())
            else
                out.push(p.charAt(0).toUpperCase() + p.slice(1))
        }
        return out.join("+")
    }

    /* ---- 录制 ---- */

    function startCapture(key) {
        if (page.capturing === key) {          /* 再点同一个键帽 = 取消 */
            page.endCapture()
            return
        }
        if (page.capturing !== "")
            page.endCapture()
        var res = page.callAction("hotkey_capture_start", {})
        if (!res || !res.ok) {
            page.setError((res && res.error) || "无法开始录制")
            return
        }
        page.setError("")
        page.statusText = ""
        page.capturing = key
        captureArea.forceActiveFocus()
    }

    /* 结束录制：无论成功、取消还是失焦都必须调 hotkey_capture_end，
       否则全局热键会一直暂停（pause_hotkeys(True) 之后再没人恢复）。 */
    function endCapture() {
        if (page.capturing === "")
            return
        page.capturing = ""
        page.callAction("hotkey_capture_end", {})
    }

    function cancelCapture() {
        page.endCapture()
        page.statusText = ""
    }

    function commitKey(value) {
        var key = page.capturing
        if (key === "" || value === "")
            return
        page.endCapture()                       /* 先恢复全局热键，再写配置 */
        var res = page.callAction("set_hotkey", { key: key, value: value })
        if (!res || !res.ok) {
            page.setError((res && res.error) || "该按键已被占用")
            return
        }
        page.setError("")
        page.applyHotkeys(res.hotkeys)
        page.statusText = "已设置：" + page.displayKey(res.value || value)
    }

    function isModifierKey(key) {
        return key === Qt.Key_Control || key === Qt.Key_Shift
            || key === Qt.Key_Alt || key === Qt.Key_Meta
            || key === Qt.Key_CapsLock
    }

    /* 除字母/数字/F1-F12/空格之外的具名键（与 keys.js:14-42 的 KEY_MAP 对齐） */
    function namedKey(key) {
        switch (key) {
        case Qt.Key_Tab: return "tab"
        case Qt.Key_Return: return "enter"
        case Qt.Key_Enter: return "enter"
        case Qt.Key_Backspace: return "backspace"
        case Qt.Key_Delete: return "delete"
        case Qt.Key_Insert: return "insert"
        case Qt.Key_Home: return "home"
        case Qt.Key_End: return "end"
        case Qt.Key_PageUp: return "page up"
        case Qt.Key_PageDown: return "page down"
        case Qt.Key_Up: return "up"
        case Qt.Key_Down: return "down"
        case Qt.Key_Left: return "left"
        case Qt.Key_Right: return "right"
        }
        return ""
    }

    /* 键盘事件 → 后端键名（与 keys.js:47-93 同序：ctrl/alt/shift/windows + 主键） */
    function keyValue(event) {
        var k = event.key
        var base = ""
        if (k >= Qt.Key_F1 && k <= Qt.Key_F12)
            base = "f" + (k - Qt.Key_F1 + 1)
        else if (k >= Qt.Key_A && k <= Qt.Key_Z)
            base = String.fromCharCode(k).toLowerCase()
        else if (k >= Qt.Key_0 && k <= Qt.Key_9)
            base = String(k - Qt.Key_0)
        else if (k === Qt.Key_Space)
            base = "space"
        else
            base = page.namedKey(k)

        if (base === "") {
            /* 其余用 event.text 小写；拿不到（控制键 / 纯符号键在部分键盘上为空）就忽略 */
            var text = String(event.text || "").toLowerCase()
            if (text === "")
                return ""
            base = text
        }

        var mods = []
        if (event.modifiers & Qt.ControlModifier)
            mods.push("ctrl")
        if (event.modifiers & Qt.AltModifier)
            mods.push("alt")
        if (event.modifiers & Qt.ShiftModifier)
            mods.push("shift")
        if (event.modifiers & Qt.MetaModifier)
            mods.push("windows")
        mods.push(base)
        return mods.join("+")
    }

    function handleKey(event) {
        if (page.capturing === "")
            return
        if (event.key === Qt.Key_Escape) {
            event.accepted = true
            page.cancelCapture()
            return
        }
        if (page.isModifierKey(event.key)) {
            event.accepted = true                 /* 纯修饰键：继续等真正的键 */
            return
        }
        var value = page.keyValue(event)
        event.accepted = true
        if (value === "")
            return
        page.commitKey(value)
    }

    /* ---- 恢复默认（两步确认，不用 QML 弹窗） ---- */
    function onResetClicked() {
        if (!page.resetArmed) {
            page.resetArmed = true
            page.statusText = ""
            page.setError("")
            resetTimer.restart()
            return
        }
        resetTimer.stop()
        page.resetArmed = false
        var res = page.callAction("reset_hotkeys", { confirmed: true })
        if (!res || !res.ok) {
            page.setError((res && res.error) || "恢复失败")
            return
        }
        page.setError("")
        page.applyHotkeys(res.hotkeys)
        page.statusText = "已恢复默认按键"
    }

    function loadState() {
        page.hotkeys = page.st.hotkeys || ({})
    }

    Component.onCompleted: page.loadState()

    Connections {
        target: (typeof api !== "undefined") ? api : null
        function onStateChanged() { page.loadState() }
    }

    Column {
        id: col
        width: parent.width
        spacing: 18

        Text {
            visible: page.errorText !== ""
            width: col.width
            text: page.errorText
            font.family: Theme.fontText
            font.pixelSize: 12
            color: Theme.danger
            wrapMode: Text.Wrap
        }

        /* ================= 卡：快捷键设置 ================= */
        Rectangle {
            width: col.width
            implicitHeight: body.implicitHeight + 36
            radius: Theme.rCard
            color: Theme.cardFill
            border.width: 1
            border.color: Theme.cardStroke

            ColumnLayout {
                id: body
                x: 18
                y: 18
                width: parent.width - 36
                spacing: 8

                Row {
                    spacing: 7

                    Text {
                        anchors.verticalCenter: parent.verticalCenter
                        text: "\uE765"
                        font.family: Theme.fontIcons
                        font.pixelSize: 14
                        color: Theme.accent
                    }

                    Text {
                        anchors.verticalCenter: parent.verticalCenter
                        text: "快捷键设置"
                        font.family: Theme.fontText
                        font.pixelSize: 13
                        font.weight: Font.DemiBold
                        color: Theme.textSecondary
                    }

                    InfoTip {
                        anchors.verticalCenter: parent.verticalCenter
                        text: "支持单键、Ctrl/Alt/Shift/Win 组合键；按 ESC 取消，设置后自动保存"
                    }
                }

                Column {
                    Layout.fillWidth: true
                    Layout.topMargin: 4
                    spacing: 4

                    Repeater {
                        model: page.items

                        delegate: Item {
                            id: hkRow
                            width: parent.width
                            height: 36

                            readonly property bool capturingThis: page.capturing === modelData.key

                            Text {
                                anchors.left: parent.left
                                anchors.verticalCenter: parent.verticalCenter
                                text: modelData.label
                                font.family: Theme.fontText
                                font.pixelSize: 13
                                font.weight: Font.DemiBold
                                color: Theme.textSecondary
                            }

                            Rectangle {
                                id: cap
                                anchors.right: parent.right
                                anchors.verticalCenter: parent.verticalCenter
                                width: Math.max(104, capText.implicitWidth + 24)
                                height: 28
                                radius: Theme.rCtrl
                                color: hkRow.capturingThis ? Theme.accentSubtle : Theme.controlFill
                                border.width: 1
                                border.color: hkRow.capturingThis ? Theme.accent : Theme.controlStroke

                                Text {
                                    id: capText
                                    anchors.centerIn: parent
                                    text: hkRow.capturingThis
                                        ? "按下新按键…"
                                        : page.displayKey(page.hotkeyValue(modelData.key))
                                    font.family: "Consolas"
                                    font.pixelSize: 12
                                    color: hkRow.capturingThis ? Theme.textPrimary : Theme.textSecondary
                                }

                                MouseArea {
                                    anchors.fill: parent
                                    cursorShape: Qt.PointingHandCursor
                                    onClicked: page.startCapture(modelData.key)
                                }
                            }
                        }
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    Layout.topMargin: 8
                    spacing: 12

                    Btn {
                        glyph: page.resetArmed ? "\uE711" : "\uE777"
                        text: page.resetArmed ? "确认恢复？" : "恢复默认按键"
                        tone: page.resetArmed ? "warn" : "default"
                        fontSize: 12
                        onClicked: page.onResetClicked()
                    }

                    Item {
                        Layout.fillWidth: true
                    }

                    Text {
                        Layout.fillWidth: true
                        horizontalAlignment: Text.AlignRight
                        text: page.statusText
                        font.family: Theme.fontText
                        font.pixelSize: 12
                        color: Theme.success
                        elide: Text.ElideRight
                    }
                }
            }
        }
    }

    /* 键盘捕获区：点键帽时 forceActiveFocus()，失焦即视为取消（同样收尾
       hotkey_capture_end），保证不会把全局热键永久留在暂停状态。 */
    Item {
        id: captureArea
        width: 1
        height: 1

        onActiveFocusChanged: {
            if (!activeFocus && page.capturing !== "")
                page.cancelCapture()
        }

        Keys.onPressed: function (event) { page.handleKey(event) }
    }

    /* 恢复默认的二步确认：3 秒内没再点就自动还原 */
    Timer {
        id: resetTimer
        interval: 3000
        onTriggered: page.resetArmed = false
    }
}
