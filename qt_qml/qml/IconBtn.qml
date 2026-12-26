import QtQuick
import QtQuick.Controls
import "."

/* 结果区小图标按钮（28x28、圆角 4、ControlFill 填充 + 描边），
   图标用 Segoe Fluent Icons 字形，替代原来的彩色 emoji；
   悬停时用与 InfoTip 同风格的 Popup 展示 tip。 */
Rectangle {
    id: btn

    property string glyph: ""
    property string tip: ""
    readonly property bool tipVisible: tipPopup.visible

    signal clicked()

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
        onClicked: btn.clicked()
    }

    Text {
        id: tipMeasure
        visible: false
        text: btn.tip
        font.family: Theme.fontText
        font.pixelSize: 12
    }

    Popup {
        id: tipPopup
        parent: btn
        width: Math.min(320, Math.max(60, tipMeasure.implicitWidth + 20))
        height: tipLabel.implicitHeight + 16
        padding: 0
        margins: 0
        closePolicy: Popup.NoAutoClose
        focus: false
        modal: false
        visible: btn.tip !== "" && mouse.containsMouse
        x: {
            var scene = btn.mapToItem(null, 0, 0)
            var winW = btn.Window.width
            var left = Math.max(4, Math.min(scene.x + btn.width / 2 - width / 2,
                                           winW - width - 4))
            return left - scene.x
        }
        y: {
            var sceneY = btn.mapToItem(null, 0, 0).y
            return sceneY - height - 8 < 4 ? btn.height + 8 : -height - 8
        }

        background: Rectangle {
            radius: Theme.rCtrl
            color: Theme.tooltipFill
            border.width: 1
            border.color: Theme.tooltipStroke

            Text {
                id: tipLabel
                x: 10
                y: 8
                width: tipPopup.width - 20
                text: btn.tip
                font.family: Theme.fontText
                font.pixelSize: 12
                color: Theme.tooltipText
                wrapMode: Text.Wrap
                lineHeight: 1.35
            }
        }
    }
}
