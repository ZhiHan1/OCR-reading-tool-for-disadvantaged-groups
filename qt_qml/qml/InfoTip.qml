import QtQuick
import QtQuick.Controls
import QtQuick.Window
import "."

/* 功能说明的悬浮提示图标：
   - 默认只显示 18px 的 Segoe Fluent Icons 信息图标（\uE946）；
   - 鼠标悬停或 Tab 聚焦后，用独立 Popup 显示说明并自动换行；
   - 视觉沿用滑块的 WinUI ToolTip token，不随卡片 / Flickable 被裁剪；
   - text 为空时宽高为 0，不占布局空间。 */
Item {
    id: root

    property string text: ""
    readonly property bool tipVisible: tip.visible

    implicitWidth: text !== "" ? 18 : 0
    implicitHeight: text !== "" ? 18 : 0
    width: implicitWidth
    height: implicitHeight
    visible: text !== ""
    activeFocusOnTab: text !== ""

    property bool _tipShown: false

    function _sync() {
        if (text === "") {
            showTimer.stop()
            _tipShown = false
            return
        }
        if (hover.hovered || root.activeFocus) {
            if (!_tipShown && !showTimer.running)
                showTimer.start()
        } else {
            showTimer.stop()
            _tipShown = false
        }
    }

    HoverHandler {
        id: hover
        cursorShape: Qt.PointingHandCursor
        onHoveredChanged: root._sync()
    }

    onActiveFocusChanged: _sync()
    onTextChanged: {
        if (text === "") {
            showTimer.stop()
            _tipShown = false
        }
    }

    Timer {
        id: showTimer
        interval: 150
        repeat: false
        onTriggered: root._tipShown = true
    }

    Text {
        anchors.centerIn: parent
        text: "\uE946"
        font.family: Theme.fontIcons
        font.pixelSize: 13
        color: hover.hovered || root.activeFocus ? Theme.textSecondary : Theme.textTertiary
    }

    Text {
        id: measure
        visible: false
        text: root.text
        font.family: Theme.fontText
        font.pixelSize: 12
    }

    Popup {
        id: tip
        parent: root
        width: Math.min(320, Math.max(72, measure.implicitWidth + 20))
        height: label.implicitHeight + 16
        padding: 0
        margins: 0
        closePolicy: Popup.NoAutoClose
        focus: false
        modal: false
        visible: root._tipShown && root.text !== ""
                 && (hover.hovered || root.activeFocus)
        x: {
            var scene = root.mapToItem(null, 0, 0)
            var winW = root.Window.width
            var left = Math.max(4, Math.min(scene.x + root.width / 2 - width / 2,
                                           winW - width - 4))
            return left - scene.x
        }
        y: {
            var sceneY = root.mapToItem(null, 0, 0).y
            return sceneY - height - 8 < 4 ? root.height + 8 : -height - 8
        }

        background: Rectangle {
            radius: Theme.rCtrl
            color: Theme.tooltipFill
            border.width: 1
            border.color: Theme.tooltipStroke

            Text {
                id: label
                x: 10
                y: 8
                width: tip.width - 20
                text: root.text
                font.family: Theme.fontText
                font.pixelSize: 12
                color: Theme.tooltipText
                wrapMode: Text.Wrap
                lineHeight: 1.35
            }
        }
    }
}
