import QtQuick
import QtQuick.Controls
import "."

/* 设置 · 主题页签：页签行 + 两个政策块（外观模式 / 窗口效果）。
   文案与 settings.js 的 renderTheme 一致；页签为 Win11 SelectorBar 形态
   （无外框卡片，选中项下方 3px 强调色指示条），横向滚动不换行。 */
Item {
    id: page

    property string tab: "func"
    property var tabs: [
        { key: "func", label: "功能设置" },
        { key: "voice", label: "语音设置" },
        { key: "hotkey", label: "按键设置" },
        { key: "trans", label: "翻译设置" },
        { key: "recog", label: "识别设置" },
        { key: "hotwords", label: "个人词库" },
        { key: "theme", label: "主题" }
    ]

    implicitHeight: col.implicitHeight

    Column {
        id: col
        width: parent.width
        spacing: 18

        /* ---- 页签 ---- */
        Flickable {
            width: parent.width
            height: 44
            clip: true
            contentWidth: tabRow.width
            contentHeight: height
            boundsBehavior: Flickable.StopAtBounds
            flickableDirection: Flickable.HorizontalFlick

            Row {
                id: tabRow
                spacing: 4

                Repeater {
                    model: page.tabs

                    delegate: Item {
                        width: tabLabel.implicitWidth + 32
                        height: 44

                        readonly property bool active: page.tab === modelData.key

                        Text {
                            id: tabLabel
                            anchors.centerIn: parent
                            text: modelData.label
                            font.family: Theme.fontText
                            font.pixelSize: 13
                            font.weight: parent.active ? Font.DemiBold : Font.Normal
                            color: parent.active ? Theme.textPrimary : Theme.textSecondary
                        }

                        Rectangle {
                            visible: parent.active
                            anchors.bottom: parent.bottom
                            x: 10
                            width: parent.width - 20
                            height: 3
                            radius: 1.5
                            color: Theme.accent
                        }

                        MouseArea {
                            anchors.fill: parent
                            cursorShape: Qt.PointingHandCursor
                            onClicked: page.tab = modelData.key
                        }
                    }
                }
            }
        }

        /* ---- 政策块：外观模式 ---- */
        Column {
            width: parent.width
            spacing: 8
            visible: page.tab === "theme"

            Row {
                spacing: 7

                Text {
                    anchors.verticalCenter: parent.verticalCenter
                    text: "\uE790"
                    font.family: Theme.fontIcons
                    font.pixelSize: 14
                    color: Theme.accent
                }

                Text {
                    anchors.verticalCenter: parent.verticalCenter
                    text: "外观模式"
                    font.family: Theme.fontText
                    font.pixelSize: 13
                    font.weight: Font.DemiBold
                    color: Theme.textSecondary
                }
            }

            Text {
                x: 21
                text: "切换后立即生效"
                font.family: Theme.fontText
                font.pixelSize: 12
                color: Theme.textTertiary
            }

            Row {
                x: 21
                y: 4
                spacing: 12

                ThemeModeCard {
                    label: "深色"
                    glyph: "\uE708"
                    darkPreview: true
                    active: Theme.dark
                    onClicked: Theme.setDark(true)
                }

                ThemeModeCard {
                    label: "亮色"
                    glyph: "\uE706"
                    darkPreview: false
                    active: !Theme.dark
                    onClicked: Theme.setDark(false)
                }
            }
        }

        /* ---- 政策块：窗口效果 ---- */
        Column {
            width: parent.width
            spacing: 8
            visible: page.tab === "theme"

            Rectangle {
                width: parent.width
                height: 1
                color: Theme.cardStroke
            }

            Item {
                width: 1
                height: 6
            }

            Row {
                spacing: 7

                Text {
                    anchors.verticalCenter: parent.verticalCenter
                    text: "\uE81E"
                    font.family: Theme.fontIcons
                    font.pixelSize: 14
                    color: Theme.accent
                }

                Text {
                    anchors.verticalCenter: parent.verticalCenter
                    text: "窗口效果"
                    font.family: Theme.fontText
                    font.pixelSize: 13
                    font.weight: Font.DemiBold
                    color: Theme.textSecondary
                }
            }

            Row {
                width: parent.width
                spacing: 14

                Item {
                    width: 148
                    height: 40

                    Text {
                        anchors.verticalCenter: parent.verticalCenter
                        text: "毛玻璃效果"
                        font.family: Theme.fontText
                        font.pixelSize: 13
                        font.weight: Font.DemiBold
                        color: Theme.textSecondary
                    }
                }

                Switch {
                    anchors.verticalCenter: parent.verticalCenter
                    checked: Theme.backdropOn
                    onToggled: Theme.setBackdrop(checked)
                }

                Item {
                    width: 1
                    height: 1
                }
            }

            Text {
                x: 21
                text: "开启后卡片会模糊底层的光球与背景，呈现通透的磨砂质感"
                font.family: Theme.fontText
                font.pixelSize: 12
                color: Theme.textTertiary
            }
        }

        /* ---- 其他页签的占位说明 ---- */
        Text {
            visible: page.tab !== "theme"
            x: 4
            text: "本原型只实现「主题」页签，其余页签见设置页的 web 版。"
            font.family: Theme.fontText
            font.pixelSize: 12
            color: Theme.textTertiary
        }
    }
}
