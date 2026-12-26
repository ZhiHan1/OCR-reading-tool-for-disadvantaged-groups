import QtQuick
import QtQuick.Layouts
import "."

/* 功能卡片。
   结构沿用 components.css 的 .func-card：padding 18、内部 gap 14、
   func-top（图标 44 + 名称/说明 + 徽章）、func-foot（按钮行 + 热键）。
   Win11 皮肤：圆角 8、CardBackgroundFill + 1px 描边，没有光晕/渐变。 */
Rectangle {
    id: card

    property string glyph: ""
    property string tone: "c"
    property string name: ""
    property string desc: ""
    property string badge: ""
    property bool badgeReady: false
    property bool badgeRun: false
    property var actions: []
    property string hotkey: ""

    /* 卡片内第 index 个动作按钮被点击（HomePage 据此调用 api.call） */
    signal actionTriggered(int index)

    readonly property color toneColor: tone === "g" ? Theme.toneG
        : tone === "v" ? Theme.toneV
        : tone === "a" ? Theme.toneA
        : tone === "r" ? Theme.toneR
        : Theme.toneC

    implicitHeight: body.implicitHeight + 36
    implicitWidth: 240
    clip: true
    radius: Theme.rCard
    color: hover.hovered ? Theme.cardFillHover : Theme.cardFill
    border.width: 1
    border.color: Theme.cardStroke

    HoverHandler {
        id: hover
    }

    ColumnLayout {
        id: body
        x: 18
        y: 18
        width: parent.width - 36
        spacing: 14

        RowLayout {
            Layout.fillWidth: true
            spacing: 12

            Rectangle {
                Layout.alignment: Qt.AlignTop
                width: 44
                height: 44
                radius: 8
                color: Qt.rgba(card.toneColor.r, card.toneColor.g, card.toneColor.b, 0.14)
                border.width: 1
                border.color: Qt.rgba(card.toneColor.r, card.toneColor.g, card.toneColor.b, 0.30)

                Text {
                    anchors.centerIn: parent
                    text: card.glyph
                    font.family: Theme.fontIcons
                    font.pixelSize: 20
                    color: card.toneColor
                }
            }

            ColumnLayout {
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                spacing: 3

                Text {
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    Layout.preferredWidth: 1
                    text: card.name
                    font.family: Theme.fontText
                    font.pixelSize: 14
                    font.weight: Font.DemiBold
                    color: Theme.textPrimary
                    wrapMode: Text.Wrap
                }
            }

            /* 右上角纵向排：说明悬浮图标 + 状态徽章（横向只占徽章宽度，
               窄卡片里不再挤压功能名称） */
            ColumnLayout {
                Layout.alignment: Qt.AlignTop | Qt.AlignRight
                spacing: 4

                InfoTip {
                    Layout.alignment: Qt.AlignRight
                    text: card.desc
                }

                Rectangle {
                    id: badgeBox
                    Layout.alignment: Qt.AlignRight
                    visible: card.badge !== ""
                    implicitWidth: badgeRow.implicitWidth + 18
                    implicitHeight: 22
                    radius: Theme.rCtrl
                    color: card.badgeRun ? Qt.rgba(Theme.success.r, Theme.success.g, Theme.success.b, 0.16)
                        : card.badgeReady ? Theme.accentSubtle
                        : Theme.controlFill
                    border.width: 1
                    border.color: card.badgeRun ? Qt.rgba(Theme.success.r, Theme.success.g, Theme.success.b, 0.34)
                        : card.badgeReady ? Qt.rgba(Theme.accent.r, Theme.accent.g, Theme.accent.b, 0.40)
                        : Theme.controlStroke

                    Row {
                        id: badgeRow
                        anchors.centerIn: parent
                        spacing: 5

                        Rectangle {
                            anchors.verticalCenter: parent.verticalCenter
                            width: 6
                            height: 6
                            radius: 3
                            color: card.badgeRun ? Theme.success
                                : card.badgeReady ? Theme.accent
                                : Theme.textTertiary
                        }

                        Text {
                            anchors.verticalCenter: parent.verticalCenter
                            text: card.badge
                            font.family: Theme.fontText
                            font.pixelSize: 12
                            color: card.badgeRun ? Theme.success
                                : card.badgeReady ? Theme.accent
                                : Theme.textSecondary
                        }
                    }
                }
            }
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: 8

            Repeater {
                model: card.actions

                delegate: Btn {
                    text: modelData.text
                    tone: modelData.tone || "default"
                    glyph: modelData.glyph || ""
                    enabled: modelData.enabled !== false
                    onClicked: card.actionTriggered(index)
                }
            }

            Item {
                Layout.fillWidth: true
            }

            Rectangle {
                visible: card.hotkey !== ""
                Layout.alignment: Qt.AlignVCenter
                implicitWidth: hotkeyText.implicitWidth + 14
                implicitHeight: 22
                radius: Theme.rCtrl
                color: Theme.controlFill
                border.width: 1
                border.color: Theme.controlStroke

                Text {
                    id: hotkeyText
                    anchors.centerIn: parent
                    text: card.hotkey
                    font.family: Theme.fontText
                    font.pixelSize: 12
                    font.weight: Font.DemiBold
                    color: Theme.textSecondary
                }
            }
        }
    }
}
