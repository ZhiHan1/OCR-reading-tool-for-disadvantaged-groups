import QtQuick
import "."

/* 分区标题行：标题 + 副标题（基线对齐）+ 右侧一条细分隔线。
   尺寸取 layout.css 的 .section-head：st 13px、sd 12px。 */
Item {
    id: root

    property string title: ""
    property string desc: ""

    implicitWidth: 400
    implicitHeight: 20

    Text {
        id: st
        text: root.title
        font.family: Theme.fontText
        font.pixelSize: 13
        font.weight: Font.DemiBold
        color: Theme.textSecondary
        anchors.left: parent.left
        anchors.baseline: parent.top
        anchors.baselineOffset: 16
    }

    Text {
        id: sd
        text: root.desc
        font.family: Theme.fontText
        font.pixelSize: 12
        color: Theme.textTertiary
        anchors.baseline: st.baseline
        anchors.left: st.right
        anchors.leftMargin: 10
    }

    Rectangle {
        height: 1
        color: Theme.cardStroke
        anchors.left: sd.right
        anchors.leftMargin: 10
        anchors.right: parent.right
        anchors.verticalCenter: st.verticalCenter
        anchors.verticalCenterOffset: 2
    }
}