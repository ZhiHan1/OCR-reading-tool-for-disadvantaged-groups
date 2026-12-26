import QtQuick
import "."

/* components.css .switch：44x25，开=cyan→violet 渐变，关=--track */
Item {
    id: root

    property bool on: false
    signal toggled(bool on)

    width: 44
    height: 25

    Rectangle {
        anchors.fill: parent
        radius: 14
        visible: !root.on
        color: Tokens.track
    }

    Rectangle {
        anchors.fill: parent
        radius: 14
        visible: root.on
        gradient: Gradient {
            orientation: Gradient.Horizontal
            GradientStop { position: 0.0; color: Tokens.cyan }
            GradientStop { position: 1.0; color: Tokens.violet }
        }
    }

    Rectangle {
        id: knob
        width: 19; height: 19
        radius: 9.5
        y: 3
        x: root.on ? 22 : 3
        color: "#ffffff"
        Behavior on x { NumberAnimation { duration: 180; easing.type: Easing.OutQuad } }
    }

    MouseArea {
        anchors.fill: parent
        cursorShape: Qt.PointingHandCursor
        onClicked: {
            root.on = !root.on
            root.toggled(root.on)
        }
    }
}
