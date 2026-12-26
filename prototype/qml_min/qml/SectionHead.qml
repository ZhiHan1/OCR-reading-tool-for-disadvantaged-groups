import QtQuick
import "."

/* layout.css .section-head：标题 + 说明 + 渐变细线（::after，translateY(-3px)） */
Item {
    id: root

    property string title: ""
    property string desc: ""

    implicitHeight: 20

    Text {
        id: st
        text: root.title
        color: Tokens.t2
        font.family: Tokens.fontFamily
        font.pointSize: Tokens.pt(13)
        font.weight: Font.Bold
        font.letterSpacing: 0.3
    }

    Text {
        id: sd
        text: root.desc
        anchors.left: st.right
        anchors.leftMargin: 10
        anchors.baseline: st.baseline
        color: Tokens.t4
        font.family: Tokens.fontFamily
        font.pointSize: Tokens.pt(11.5)
    }

    Rectangle {
        anchors.left: sd.right
        anchors.leftMargin: 10
        anchors.right: parent.right
        y: st.baseline - 3
        height: 1
        gradient: Gradient {
            orientation: Gradient.Horizontal
            GradientStop { position: 0.0; color: Tokens.line }
            GradientStop { position: 1.0; color: "transparent" }
        }
    }
}
