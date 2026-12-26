import QtQuick
import "."

/* 侧边栏导航项：36px 高、圆角 4；选中态 = 淡填充 + 左侧 3px 强调色指示条
   （Win11 NavigationView 语义），没有滑动胶囊和发光。 */
Item {
    id: item

    property string glyph: ""
    property string label: ""
    property bool active: false

    signal clicked()

    implicitHeight: 36

    Rectangle {
        anchors.fill: parent
        radius: Theme.rCtrl
        color: item.active ? Theme.controlFill
            : mouse.containsMouse ? Theme.controlFillHover
            : "transparent"
    }

    Rectangle {
        visible: item.active
        x: -14
        anchors.verticalCenter: parent.verticalCenter
        width: 3
        height: 16
        radius: 1.5
        color: Theme.accent
    }

    Text {
        x: 12
        width: 20
        anchors.verticalCenter: parent.verticalCenter
        horizontalAlignment: Text.AlignHCenter
        text: item.glyph
        font.family: Theme.fontIcons
        font.pixelSize: 16
        color: item.active ? Theme.accent : Theme.textSecondary
    }

    Text {
        x: 12 + 20 + 11
        anchors.verticalCenter: parent.verticalCenter
        text: item.label
        font.family: Theme.fontText
        font.pixelSize: 13
        font.weight: item.active ? Font.DemiBold : Font.Normal
        color: item.active ? Theme.textPrimary : Theme.textSecondary
    }

    MouseArea {
        id: mouse
        anchors.fill: parent
        hoverEnabled: true
        cursorShape: Qt.PointingHandCursor
        onClicked: item.clicked()
    }
}