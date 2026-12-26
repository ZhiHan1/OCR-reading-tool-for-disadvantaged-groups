import QtQuick
import "."

/* 设置 → 主题（settings.js renderTheme）
   外面包一层设置页的卡片（tabs + 主题页签内容）+ 底部配置管理卡片。 */
Item {
    id: page

    property bool frost: true
    signal frostToggled(bool on)

    implicitHeight: card1.height + 16 + 50

    /* ===== 设置卡片 ===== */
    Rectangle {
        id: card1
        width: parent.width
        height: body.implicitHeight + 40
        radius: Tokens.r
        color: Tokens.glass
        border.width: 1
        border.color: Tokens.line

        Rectangle {
            anchors.fill: parent
            radius: Tokens.r
            gradient: Gradient {
                GradientStop { position: 0.0; color: Tokens.cardHi }
                GradientStop { position: 0.32; color: "transparent" }
            }
        }
    }

    Column {
        id: body
        x: 20
        y: 20
        width: parent.width - 40
        spacing: 0

        /* ---------- 页签栏 ---------- */
        Item {
            id: tabs
            width: body.width
            height: 44

            Rectangle {
                anchors.fill: parent
                radius: 12
                color: Tokens.glass
                border.width: 1
                border.color: Tokens.line
            }

            Row {
                x: 4
                y: 4
                spacing: 3

                Repeater {
                    model: [
                        { label: "功能设置", active: false },
                        { label: "语音设置", active: false },
                        { label: "按键设置", active: false },
                        { label: "翻译设置", active: false },
                        { label: "识别设置", active: false },
                        { label: "个人词库", active: false },
                        { label: "主题", active: true }
                    ]

                    delegate: Item {
                        width: tabLabel.implicitWidth + 32
                        height: 34

                        Rectangle {
                            anchors.fill: parent
                            radius: 9
                            visible: modelData.active
                            gradient: Gradient {
                                orientation: Gradient.Horizontal
                                GradientStop { position: 0.0; color: Tokens.cyanS }
                                GradientStop { position: 1.0; color: Tokens.violetS }
                            }
                        }

                        Text {
                            id: tabLabel
                            anchors.centerIn: parent
                            text: modelData.label
                            color: modelData.active ? Tokens.t1 : Tokens.t3
                            font.family: Tokens.fontFamily
                            font.pointSize: Tokens.pt(12.5)
                            font.weight: Font.DemiBold
                        }
                    }
                }
            }
        }

        Item { width: body.width; height: 18 }

            /* ---------- 外观模式 ---------- */
        Item { width: body.width; height: 4 }

        Item {
            width: body.width
            height: 20

            Text {
                id: s1em
                text: "外观模式"
                color: Tokens.t2
                font.family: Tokens.fontFamily
                font.pointSize: Tokens.pt(12.5)
                font.weight: Font.Bold
            }
        }

        Item { width: body.width; height: 6 }

        Text {
            text: "切换后立即生效"
            color: Tokens.t4
            font.family: Tokens.fontFamily
            font.pointSize: Tokens.pt(11.5)
        }

        Item { width: body.width; height: 8 }

        Item {
            width: body.width
            height: 109

            Row {
                y: 4
                spacing: 12

                ThemeMode { active: true; kind: "dark"; label: "🌙 深色" }
                ThemeMode { active: false; kind: "light"; label: "☀️ 亮色" }
            }
        }

        Item { width: body.width; height: 4 }

        /* ---------- 窗口效果 ---------- */
        Item { width: body.width; height: 8 }
        Rectangle { width: body.width; height: 1; color: Tokens.line }
        Item { width: body.width; height: 14 }

        Item {
            width: body.width
            height: 20

            Text {
                id: s2em
                text: "窗口效果"
                color: Tokens.t2
                font.family: Tokens.fontFamily
                font.pointSize: Tokens.pt(12.5)
                font.weight: Font.Bold
            }
        }

        Item { width: body.width; height: 6 }

        Item {
            width: body.width
            height: 47

            Text {
                x: 0
                anchors.verticalCenter: parent.verticalCenter
                text: "毛玻璃效果"
                color: Tokens.t2
                font.family: Tokens.fontFamily
                font.pointSize: Tokens.pt(13)
                font.weight: Font.DemiBold
            }

            Switch {
                x: 162
                anchors.verticalCenter: parent.verticalCenter
                on: page.frost
                onToggled: function (v) { page.frostToggled(v) }
            }
        }

        Item { width: body.width; height: 4 }

        Text {
            width: body.width
            text: "开启后卡片会模糊底层的光球与背景，呈现通透的磨砂质感"
            color: Tokens.t4
            font.family: Tokens.fontFamily
            font.pointSize: Tokens.pt(11)
            wrapMode: Text.WordWrap
        }

        Item { width: body.width; height: 4 }
    }

    /* ===== 底部配置管理卡片 ===== */
    Rectangle {
        y: card1.height + 16
        width: parent.width
        height: 50
        radius: Tokens.r
        color: Tokens.glass2
        border.width: 1
        border.color: Tokens.line

        Row {
            anchors.right: parent.right
            anchors.rightMargin: 12
            anchors.verticalCenter: parent.verticalCenter
            spacing: 8

            Btn { text: "导入配置"; tone: "ghost"; small: true }
            Btn { text: "导出配置"; tone: "ghost"; small: true }
            Btn { text: "恢复全部默认设置"; tone: "ghost"; small: true }
        }
    }

    /* ---------- 外观模式可选卡（panels.css .theme-mode） ---------- */
    component ThemeMode: Item {
        id: tm

        property bool active: false
        property string kind: "dark"
        property string label: ""

        width: 152
        height: 105

        Rectangle {
            anchors.fill: parent
            radius: 12
            color: Tokens.glass2
            border.width: 1
            border.color: tm.active ? Tokens.cyan : Tokens.line
        }

        Rectangle {
            x: 10
            y: 10
            width: 132
            height: 58
            radius: 8
            color: tm.kind === "dark" ? "#0e1320" : "#eef1f8"

            Column {
                x: 7
                y: 7
                spacing: 5

                Rectangle {
                    width: 73
                    height: 8
                    radius: 3
                    gradient: Gradient {
                        orientation: Gradient.Horizontal
                        GradientStop { position: 0.0; color: Tokens.cyan }
                        GradientStop { position: 1.0; color: Tokens.violet }
                    }
                }
                Rectangle {
                    width: 118; height: 8; radius: 3
                    color: tm.kind === "dark" ? Qt.rgba(1, 1, 1, 0.16) : Qt.rgba(16 / 255, 24 / 255, 45 / 255, 0.13)
                }
                Rectangle {
                    width: 118; height: 8; radius: 3
                    color: tm.kind === "dark" ? Qt.rgba(1, 1, 1, 0.16) : Qt.rgba(16 / 255, 24 / 255, 45 / 255, 0.13)
                }
            }
        }

        Text {
            anchors.horizontalCenter: parent.horizontalCenter
            y: 10 + 58 + 8
            text: tm.label
            color: Tokens.t2
            font.family: Tokens.fontFamily
            font.pointSize: Tokens.pt(12.5)
            font.weight: Font.DemiBold
        }
    }
}
