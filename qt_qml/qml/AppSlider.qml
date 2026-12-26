import QtQuick
import QtQuick.Controls
import "."

/* WinUI 3 滑块（数据展示与 Windows 11 设置页对齐）：
   - 左侧固定宽列：可选 Fluent 图标 + 当前值（始终显示，右对齐）
   - 右侧：4px 圆角轨道 + 强调色已填充段 + 20px 圆点，无刻度
   - 悬停 / 按住拖动 / 键盘聚焦时，拇指正上方显示同值气泡（Popup，避免被裁剪）
   接口保持 Slider 的 from/to/stepSize/value/onMoved，并新增
   glyph / valueWidth / valueFormatter / showValueBubble。 */
Slider {
    id: c

    property int trackHeight: 4
    property int thumbSize: 20
    property string glyph: ""
    property int valueWidth: 40
    property bool showValueBubble: true
    /* 默认整数显示；页面按自己的语义覆盖（如 0.70–0.95、0.00–1.00）。 */
    property var valueFormatter: function(v) { return String(Math.round(v)) }
    readonly property string displayValue: valueFormatter(value)
    readonly property bool valueBubbleVisible: valueBubble.visible

    /* 左侧 [图标][数值] 预留区；轨道从其后开始，数值列宽度固定避免拖动时抖动。 */
    readonly property real valueGap: 10
    readonly property real iconWidth: glyph.length > 0 ? 18 : 0
    readonly property real iconGap: glyph.length > 0 ? 6 : 0
    readonly property real reservedWidth: iconWidth + iconGap + valueWidth + valueGap

    implicitWidth: 200
    implicitHeight: 20
    leftPadding: reservedWidth
    rightPadding: 0
    topPadding: 0
    bottomPadding: 0
    hoverEnabled: true

    /* 内联数据：图标 + 数值 */
    Row {
        anchors.left: parent.left
        anchors.verticalCenter: parent.verticalCenter
        spacing: c.iconGap
        z: 1

        Text {
            visible: c.glyph.length > 0
            width: c.iconWidth
            anchors.verticalCenter: parent.verticalCenter
            horizontalAlignment: Text.AlignHCenter
            text: c.glyph
            font.family: Theme.fontIcons
            font.pixelSize: 16
            color: c.enabled ? Theme.textPrimary : Theme.textDisabled
        }

        Text {
            width: c.valueWidth
            anchors.verticalCenter: parent.verticalCenter
            horizontalAlignment: Text.AlignRight
            text: c.displayValue
            font.family: Theme.fontText
            font.pixelSize: 12
            color: c.enabled ? Theme.textPrimary : Theme.textDisabled
        }
    }

    background: Item {
        x: c.leftPadding + c.thumbSize / 2
        y: (c.height - c.trackHeight) / 2
        width: Math.max(0, c.width - c.leftPadding - c.thumbSize)
        height: c.trackHeight

        Rectangle {
            anchors.fill: parent
            radius: height / 2
            color: Theme.controlStrongFill
        }

        Rectangle {
            anchors.left: parent.left
            anchors.verticalCenter: parent.verticalCenter
            width: parent.width * c.visualPosition
            height: parent.height
            radius: height / 2
            color: c.enabled ? Theme.accent : Theme.textDisabled
        }
    }

    handle: Rectangle {
        x: c.leftPadding + c.visualPosition * (c.width - c.leftPadding - width)
        y: (c.height - height) / 2
        width: c.thumbSize
        height: c.thumbSize
        radius: width / 2
        color: "#FFFFFF"
        border.width: c.activeFocus ? 2 : 1
        border.color: c.activeFocus ? Theme.accent
            : (Theme.dark ? Qt.rgba(0, 0, 0, 0.16) : Qt.rgba(0, 0, 0, 0.06))

        Rectangle {
            anchors.centerIn: parent
            width: !c.enabled ? 10 : c.pressed ? 8 : c.hovered ? 14 : 12
            height: width
            radius: width / 2
            color: c.enabled ? Theme.accent : Theme.textDisabled
            Behavior on width {
                NumberAnimation { duration: 167; easing.type: Easing.OutCubic }
            }
        }
    }

    /* 拇指上方数值气泡：用 Popup 独立于父布局，避免被卡片/行裁剪或遮挡。 */
    Popup {
        id: valueBubble
        parent: c
        width: bubbleText.implicitWidth + 16
        height: 24
        padding: 0
        margins: 0
        closePolicy: Popup.NoAutoClose
        focus: false
        modal: false
        visible: c.showValueBubble && (c.pressed || c.hovered || c.activeFocus)
        x: {
            var thumbX = c.leftPadding + c.visualPosition * (c.width - c.leftPadding - c.thumbSize)
            var center = thumbX + c.thumbSize / 2
            return Math.max(0, Math.min(c.width - width, center - width / 2))
        }
        y: -height - 8

        background: Rectangle {
            radius: Theme.rCtrl
            color: Theme.tooltipFill
            border.width: 1
            border.color: Theme.tooltipStroke

            Text {
                id: bubbleText
                anchors.centerIn: parent
                text: c.displayValue
                font.family: Theme.fontText
                font.pixelSize: 12
                color: Theme.tooltipText
            }
        }
    }
}
