import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "."

/* 设置 · 识别设置页签：信息架构照搬 qt_web/web/js/pages/settings.js:1097-1137。
    一张卡，两个小节（功能1 · 框选朗读 / 功能2 · 固定区域朗读），各两个开关。

    写入协议（controllers/app_actions.py:604-647）：
    - 四个开关一律 set_config{section:"recognition", key, value}；
    - key ∈ func1_copy / func1_read / func2_copy / func2_read。

    默认值与 web 一致（settings.js:1106-1122）：
    - *_copy 默认 false（`=== true` 才算开）；
    - *_read 默认 true（`!== false` 才算开，缺键即开）。
    写失败把开关拨回原值并显示本页一行 danger 文本，不写主窗口状态栏。 */
Item {
    id: page

    objectName: "settingsRecogTab"
    implicitHeight: col.implicitHeight
    width: parent ? parent.width : 0

    /* ---- 后端状态 ---- */
    readonly property var st: (typeof api !== "undefined" && api.state) ? api.state : ({})
    readonly property var recog: st.recognition || ({})

    /* ---- 开关的本地副本（初值来自 api.state，写入后按返回结果刷新） ---- */
    property bool func1Copy: false
    property bool func1Read: true
    property bool func2Copy: false
    property bool func2Read: true

    /* ---- 写入失败提示 ---- */
    property string errorText: ""

    /* 探针用计数（守门测试与 GUI 探针核对控件数量） */
    readonly property int switchCount: 4

    function callAction(name, payload) {
        if (typeof api === "undefined")
            return null
        return api.call(name, payload || {})
    }

    /* 按 state 重算四个开关（不在写入中途重算，避免抢掉乐观更新的值） */
    function syncFromState() {
        page.func1Copy = page.recog.func1_copy === true
        page.func1Read = page.recog.func1_read !== false
        page.func2Copy = page.recog.func2_copy === true
        page.func2Read = page.recog.func2_read !== false
    }

    /* 写一个键；失败时 caller 负责把开关拨回（传进来的 revert 回调） */
    function submit(key, value, revert) {
        var res = page.callAction("set_config", {
            section: "recognition",
            key: key,
            value: value
        })
        if (!res || !res.ok) {
            page.errorText = (res && res.error) || "保存失败"
            if (revert)
                revert()
            return false
        }
        page.errorText = ""
        return true
    }

    Component.onCompleted: page.syncFromState()

    Connections {
        target: (typeof api !== "undefined") ? api : null
        function onStateChanged() { page.syncFromState() }
    }

    Column {
        id: col
        width: parent.width
        spacing: 18

        /* ---- 写失败提示 ---- */
        Text {
            visible: page.errorText !== ""
            width: col.width
            text: page.errorText
            font.family: Theme.fontText
            font.pixelSize: 12
            color: Theme.danger
            wrapMode: Text.Wrap
        }

        /* ================= 卡：识别设置 ================= */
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
                spacing: 10

                Row {
                    spacing: 7

                    Text {
                        anchors.verticalCenter: parent.verticalCenter
                        text: "\uE8B7"
                        font.family: Theme.fontIcons
                        font.pixelSize: 15
                        color: Theme.toneC
                    }

                    Text {
                        anchors.verticalCenter: parent.verticalCenter
                        text: "识别设置"
                        font.family: Theme.fontText
                        font.pixelSize: 14
                        font.weight: Font.DemiBold
                        color: Theme.textPrimary
                    }

                    InfoTip {
                        anchors.verticalCenter: parent.verticalCenter
                        text: "控制功能1 / 功能2 识别后的剪贴板复制与朗读行为"
                    }
                }

                Item { Layout.preferredHeight: 2; implicitHeight: 2 }

                /* ---- 小节：功能1 ---- */
                Text {
                    text: "功能1 · 框选朗读"
                    font.family: Theme.fontText
                    font.pixelSize: 13
                    font.weight: Font.DemiBold
                    color: Theme.toneC
                }

                SettingSwitch {
                    objectName: "recogFunc1Copy"
                    Layout.fillWidth: true
                    label: "剪贴板复制"
                    tip: "开启后，功能1 识别到的原文自动复制到系统剪贴板"
                    checked: page.func1Copy
                    onToggled: function (next) {
                        var prev = page.func1Copy
                        page.func1Copy = next
                        page.submit("func1_copy", next, function () {
                            page.func1Copy = prev
                        })
                    }
                }

                SettingSwitch {
                    objectName: "recogFunc1Read"
                    Layout.fillWidth: true
                    label: "朗读原文"
                    tip: "关闭后，功能1 识别结果只复制/显示，不朗读（含译文）"
                    checked: page.func1Read
                    onToggled: function (next) {
                        var prev = page.func1Read
                        page.func1Read = next
                        page.submit("func1_read", next, function () {
                            page.func1Read = prev
                        })
                    }
                }

                Item { Layout.preferredHeight: 2; implicitHeight: 2 }

                /* ---- 小节：功能2 ---- */
                Text {
                    text: "功能2 · 固定区域朗读"
                    font.family: Theme.fontText
                    font.pixelSize: 13
                    font.weight: Font.DemiBold
                    color: Theme.toneC
                }

                SettingSwitch {
                    objectName: "recogFunc2Copy"
                    Layout.fillWidth: true
                    label: "剪贴板复制"
                    tip: "开启后，功能2 识别到的原文自动复制到系统剪贴板"
                    checked: page.func2Copy
                    onToggled: function (next) {
                        var prev = page.func2Copy
                        page.func2Copy = next
                        page.submit("func2_copy", next, function () {
                            page.func2Copy = prev
                        })
                    }
                }

                SettingSwitch {
                    objectName: "recogFunc2Read"
                    Layout.fillWidth: true
                    label: "朗读原文"
                    tip: "关闭后，功能2 识别结果只复制/显示，不朗读（含译文）"
                    checked: page.func2Read
                    onToggled: function (next) {
                        var prev = page.func2Read
                        page.func2Read = next
                        page.submit("func2_read", next, function () {
                            page.func2Read = prev
                        })
                    }
                }

                Item { Layout.preferredHeight: 2; implicitHeight: 2 }
            }
        }
    }
}
