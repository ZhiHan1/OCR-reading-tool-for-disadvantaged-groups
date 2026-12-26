import QtQuick
import "."

/* 外观模式选择小卡（settings.js renderTheme 里的 .theme-mode）：
   预览条 58px 高 + 名称；选中态用强调色描边（WinUI 选中卡片语义）。 */
Rectangle {
    id: card

    property string label: ""
    property string glyph: ""
    property bool darkPreview: true
    property bool active: false

    signal clicked()

    width: 152
    height: 108
    radius: Theme.rCard
    color: active ? Theme.controlFillHover : Theme.controlFill
    border.width: active ? 2 : 1
    border.color: active ? Theme.accent : Theme.cardStroke

    MouseArea {
        anchors.fill: parent
        cursorShape: Qt.PointingHandCursor
        onClicked: card.clicked()
    }

    Column {
        anchors.fill: parent
        anchors.margins: 10
        spacing: 8

        Rectangle {
            width: parent.width
            height: 58
            radius: Theme.rCtrl
            color: card.darkPreview ? "#1C1C1C" : "#F3F3F3"
            border.width: 1
            border.color: card.darkPreview ? Qt.rgba(1, 1, 1, 0.08) : Qt.rgba(0, 0, 0, 0.08)

            Column {
                x: 7
                y: 7
                width: parent.width - 14
                spacing: 5

                Rectangle {
                    width: parent.width * 0.62
                    height: 8
                    radius: 2
                    color: Theme.accent
                }

                Rectangle {
                    width: parent.width * 0.86
                    height: 8
                    radius: 2
                    color: card.darkPreview ? Qt.rgba(1, 1, 1, 0.16) : Qt.rgba(0, 0, 0, 0.13)
                }

                Rectangle {
                    width: parent.width * 0.72
                    height: 8
                    radius: 2
                    color: card.darkPreview ? Qt.rgba(1, 1, 1, 0.16) : Qt.rgba(0, 0, 0, 0.13)
                }
            }
        }

        Item {
            width: parent.width
            height: 18

            Row {
                anchors.centerIn: parent
                spacing: 6

                Text {
                    anchors.verticalCenter: parent.verticalCenter
                    text: card.glyph
                    font.family: Theme.fontIcons
                    font.pixelSize: 14
                    color: card.active ? Theme.textPrimary : Theme.textSecondary
                }

                Text {
                    anchors.verticalCenter: parent.verticalCenter
                    text: card.label
                    font.family: Theme.fontText
                    font.pixelSize: 13
                    font.weight: Font.DemiBold
                    color: card.active ? Theme.textPrimary : Theme.textSecondary
                }
            }
        }
    }
}
