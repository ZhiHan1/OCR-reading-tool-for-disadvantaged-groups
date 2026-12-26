import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "."

/* 设置页的数值行：左侧固定 210px 标签 + 96px 输入框（与 web 的
   C.inputRow 排版一致）。只上报「用户编辑过了」（edited），
   真正落盘由页面做 300 ms 防抖后调 set_config_nested。

   text 走 alias，页面初始化时直接赋值（初值来自 api.state）。 */
RowLayout {
    id: row

    property string label: ""
    property alias text: field.text
    property var validator: null

    signal edited()

    spacing: 14

    Text {
        Layout.preferredWidth: 210
        text: row.label
        font.family: Theme.fontText
        font.pixelSize: 13
        font.weight: Font.DemiBold
        color: Theme.textSecondary
        elide: Text.ElideRight
    }

    TextField {
        id: field
        Layout.preferredWidth: 96
        font.family: Theme.fontText
        font.pixelSize: 13
        validator: row.validator
        /* onTextEdited 只在用户输入时发（程序赋值不会触发），
           所以初始化写 text 不会连带写一次配置 */
        onTextEdited: row.edited()
    }

    Item {
        Layout.fillWidth: true
    }
}
