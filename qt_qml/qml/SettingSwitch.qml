import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "."

/* 设置页的开关行：左侧固定 210px 标签 + 右侧 Switch（与 web 的
   C.switchRow 排版一致）。点击只上报新值，写配置由页面负责；
   写失败时页面调 setOn() 拨回。

   为什么 setOn() 要直接赋值 sw.checked：只改 row.checked（值没变）不会触发
   任何重新绑定，开关会停在写失败的那个位置（VoicePage 的 saveSwitch
   也是直接改 control.checked，见 qt_qml/qml/VoicePage.qml:312-323）。 */
RowLayout {
    id: row

    property string label: ""
    property bool checked: false
    property string tip: ""

    signal toggled(bool next)

    function setOn(value) {
        row.checked = !!value
        sw.checked = row.checked
    }

    spacing: 14

    RowLayout {
        Layout.preferredWidth: 210
        Layout.maximumWidth: 210
        spacing: 4

        Text {
            Layout.alignment: Qt.AlignVCenter
            Layout.maximumWidth: 188
            text: row.label
            font.family: Theme.fontText
            font.pixelSize: 13
            font.weight: Font.DemiBold
            color: Theme.textSecondary
            elide: Text.ElideRight
        }

        InfoTip {
            Layout.alignment: Qt.AlignVCenter
            text: row.tip
        }

        Item { Layout.fillWidth: true }
    }

    Switch {
        id: sw
        checked: row.checked
        onClicked: row.toggled(sw.checked)
    }

    Item {
        Layout.fillWidth: true
    }
}
