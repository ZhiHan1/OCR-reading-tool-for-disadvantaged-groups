import QtQuick
import QtQuick.Shapes
import "."

/* components.css .func-card
   padding 18 / gap 14 / radius 16 / --glass 底 + --line 边 + 顶部高光 + 右上角 tone 光晕
   ::after 的 blur(46px) 用 RadialGradient 近似（Qt 里只有 MultiEffect 能真模糊，
   这里为了 5 张卡不多开 5 个 FBO，用渐变代替）。 */
Item {
    id: root

    property string icon: ""
    property string tone: "c"          // c | v | g | a | r
    property color glow: Tokens.cyan
    property string name: ""
    property string desc: ""
    property string badgeText: ""
    property string badgeKind: "idle"  // idle | ready | run
    property var actions: []
    property string hotkey: ""

    implicitHeight: col.implicitHeight
    clip: true

    /* 光晕近似：150x150 圆，右上角 -46,-46 */
    Shape {
        x: root.width - 150 + 46
        y: -46
        width: 150
        height: 150
        opacity: 0.35
        ShapePath {
            strokeColor: "transparent"
            strokeWidth: 0
            fillGradient: RadialGradient {
                centerX: 75; centerY: 75
                centerRadius: 75
                focalX: 75; focalY: 75
                GradientStop { position: 0.0; color: Qt.rgba(root.glow.r, root.glow.g, root.glow.b, 0.55) }
                GradientStop { position: 0.5; color: Qt.rgba(root.glow.r, root.glow.g, root.glow.b, 0.20) }
                GradientStop { position: 0.95; color: "transparent" }
            }
            startX: 75; startY: 0
            PathAngleArc {
                centerX: 75; centerY: 75
                radiusX: 75; radiusY: 75
                startAngle: 0; sweepAngle: 360
            }
        }
    }

    Rectangle {
        id: pane
        anchors.fill: parent
        radius: Tokens.r
        color: Tokens.glass
        border.width: 1
        border.color: Tokens.line
    }

    /* ::before  linear-gradient(180deg, --card-hi, transparent 34%) */
    Rectangle {
        anchors.fill: parent
        radius: Tokens.r
        gradient: Gradient {
            GradientStop { position: 0.0; color: Tokens.cardHi }
            GradientStop { position: 0.34; color: "transparent" }
        }
    }

    Column {
        id: col
        anchors.top: parent.top
        anchors.left: parent.left
        anchors.right: parent.right
        topPadding: 18
        bottomPadding: 18
        leftPadding: 18
        rightPadding: 18
        spacing: 14

        Item {
            id: topRow
            width: col.width - 36
            height: Math.max(44, meta.implicitHeight)

            Rectangle {
                id: iconBox
                width: 44; height: 44
                radius: 13
                color: Tokens.toneBg(root.tone)
                border.width: 1
                border.color: Tokens.toneRing(root.tone)
            }

            Text {
                anchors.centerIn: iconBox
                text: root.icon
                font.family: Tokens.fontFamily
                font.pointSize: Tokens.pt(21)
            }

            /* 状态徽章（右对齐，不收缩） */
            Item {
                id: badgeBox
                visible: root.badgeText !== ""
                anchors.right: parent.right
                anchors.top: parent.top
                width: badgeRow.implicitWidth + 18
                height: 21

                Rectangle {
                    anchors.fill: parent
                    radius: 20
                    color: root.badgeKind === "ready" ? Tokens.cyanS
                         : root.badgeKind === "run" ? Tokens.greenS
                         : Tokens.glass2
                    border.width: 1
                    border.color: root.badgeKind === "ready" ? Tokens.ringC
                                : root.badgeKind === "run" ? Tokens.ringG
                                : Tokens.line
                }

                Row {
                    id: badgeRow
                    anchors.centerIn: parent
                    spacing: 5

                    Rectangle {
                        anchors.verticalCenter: parent.verticalCenter
                        width: 6; height: 6
                        radius: 3
                        color: root.badgeKind === "ready" ? Tokens.inkCyan
                             : root.badgeKind === "run" ? Tokens.inkGreen
                             : Tokens.t4
                    }

                    Text {
                        text: root.badgeText
                        color: root.badgeKind === "ready" ? Tokens.inkCyan
                             : root.badgeKind === "run" ? Tokens.inkGreen
                             : Tokens.t4
                        font.family: Tokens.fontFamily
                        font.pointSize: Tokens.pt(11)
                        font.weight: Font.DemiBold
                    }
                }
            }

            Column {
                id: meta
                x: 44 + 12
                width: topRow.width - 56 - (badgeBox.visible ? badgeBox.width + 12 : 0)
                spacing: 3

                Text {
                    width: meta.width
                    text: root.name
                    color: Tokens.t1
                    font.family: Tokens.fontFamily
                    font.pointSize: Tokens.pt(14.5)
                    font.weight: Font.Bold
                    elide: Text.ElideNone
                    wrapMode: Text.WordWrap
                }

                Text {
                    width: meta.width
                    text: root.desc
                    color: Tokens.t3
                    font.family: Tokens.fontFamily
                    font.pointSize: Tokens.pt(12)
                    lineHeight: 1.5
                    lineHeightMode: Text.ProportionalHeight
                    wrapMode: Text.WordWrap
                }
            }
        }

        Item {
            id: footRow
            width: col.width - 36
            height: 32

            Row {
                anchors.left: parent.left
                anchors.verticalCenter: parent.verticalCenter
                spacing: 8

                Repeater {
                    model: root.actions
                    delegate: Btn {
                        text: modelData.text || ""
                        tone: modelData.tone || "ghost"
                        small: true
                        available: modelData.enabled !== false
                    }
                }
            }

            /* 热键徽章 */
            Item {
                id: kbdBox
                visible: root.hotkey !== ""
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                width: kbdText.implicitWidth + 16
                height: 21

                Rectangle {
                    anchors.fill: parent
                    radius: 6
                    color: Tokens.glass2
                    border.width: 1
                    border.color: Tokens.line
                }
                Rectangle {
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.bottom: parent.bottom
                    anchors.leftMargin: 1
                    anchors.rightMargin: 1
                    height: 1
                    color: Tokens.line
                }
                Text {
                    id: kbdText
                    anchors.centerIn: parent
                    text: root.hotkey
                    color: Tokens.t3
                    font.family: Tokens.fontFamily
                    font.pointSize: Tokens.pt(10.5)
                    font.weight: Font.DemiBold
                }
            }
        }
    }
}
