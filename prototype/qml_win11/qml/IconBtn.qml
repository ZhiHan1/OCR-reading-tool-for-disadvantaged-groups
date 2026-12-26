import QtQuick
import "."

/* 结果区小图标按钮（28x28、圆角 4、ControlFill 填充 + 描边），
   图标用 Segoe Fluent Icons 字形，替代原来的 📋 / 🗑️。 */
Rectangle {
    id: btn

    property string glyph: ""
    property string tip: ""

    width: 28
    height: 28
    radius: Theme.rCtrl
    color: mouse.containsMouse ? Theme.controlFillHover : Theme.controlFill
    border.width: 1
    border.color: Theme.controlStroke

    Text {
        anchors.centerIn: parent
        text: btn.glyph
        font.family: Theme.fontIcons
        font.pixelSize: 14
        color: mouse.containsMouse ? Theme.textPrimary : Theme.textSecondary
    }

    MouseArea {
        id: mouse
        anchors.fill: parent
        hoverEnabled: true
        cursorShape: Qt.PointingHandCursor
    }
}