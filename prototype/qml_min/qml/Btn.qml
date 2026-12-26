import QtQuick
import QtQuick.Shapes
import "."

/* components.css .btn
   只用 QtQuick 原语：渐变用 Shape + PathRectangle（可获得真正的 135° 渐变圆角），
   其余色调用 Rectangle（纯色 + 1px 内描边环）。
   未实现：hover 变色、:active 缩放、box-shadow 外发光。 */
Item {
    id: root

    property string text: ""
    property string tone: "ghost"      // primary | success | danger | warn | ghost
    property bool small: true
    property bool available: true
    signal clicked()

    readonly property int btnH: small ? 32 : 38
    readonly property int btnR: small ? 9 : 11
    readonly property real padH: small ? 13 : 16
    readonly property real fpx: small ? 12 : 13
    readonly property bool isPrimary: tone === "primary" && available

    readonly property color ink: !available ? Tokens.t4
        : tone === "primary" ? Tokens.btnInk
        : tone === "success" ? Tokens.inkGreen
        : tone === "danger" ? Tokens.inkRose
        : tone === "warn" ? Tokens.inkAmber
        : Tokens.t2

    readonly property color faceColor: !available ? Tokens.glass2
        : tone === "success" ? Tokens.greenS
        : tone === "danger" ? Tokens.roseS
        : tone === "warn" ? Tokens.amberS
        : Tokens.glass2

    readonly property color ringColor: !available ? Tokens.line
        : tone === "success" ? Tokens.ringG
        : tone === "danger" ? Tokens.ringR
        : tone === "warn" ? Tokens.ringA
        : Tokens.line

    implicitHeight: btnH
    implicitWidth: Math.round(lbl.implicitWidth) + padH * 2

    /* primary：linear-gradient(135deg, cyan, violet) */
    Shape {
        anchors.fill: parent
        visible: root.isPrimary
        ShapePath {
            fillGradient: LinearGradient {
                x1: 0; y1: 0
                x2: root.width; y2: root.height
                GradientStop { position: 0.0; color: Tokens.cyan }
                GradientStop { position: 1.0; color: Tokens.violet }
            }
            startX: 0; startY: 0
            PathRectangle {
                x: 0; y: 0
                width: root.width; height: root.height
                radius: root.btnR
            }
        }
    }

    Rectangle {
        anchors.fill: parent
        visible: !root.isPrimary
        radius: root.btnR
        color: root.faceColor
        border.width: 1
        border.color: root.ringColor
    }

    Text {
        id: lbl
        anchors.centerIn: parent
        text: root.text
        color: root.ink
        font.family: Tokens.fontFamily
        font.pointSize: Tokens.pt(root.fpx)
        font.weight: Font.DemiBold
    }

    MouseArea {
        anchors.fill: parent
        enabled: root.available
        cursorShape: root.available ? Qt.PointingHandCursor : Qt.ArrowCursor
        onClicked: root.clicked()
    }
}
