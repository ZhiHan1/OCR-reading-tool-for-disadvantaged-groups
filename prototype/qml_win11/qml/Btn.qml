import QtQuick
import QtQuick.Controls
import "."

/* 包装 FluentWinUI3 的 Button：背景/悬停/按下/禁用全部沿用样式自带实现，
   只替换 contentItem 以支持 Segoe Fluent Icons 字形和按 tone 给文字上色。
   tone: "default" | "primary"（强调按钮 highlighted）| "success" | "warn" | "danger" */
Button {
    id: c

    property string glyph: ""
    property string tone: "default"
    property int fontSize: 12

    font.family: Theme.fontText
    font.pixelSize: fontSize
    font.weight: Font.Normal
    leftPadding: 13
    rightPadding: 13
    /* FluentWinUI3 的 Button 背景自带 minWidth 98（Config 里的 figma 尺寸），
       对 2 个汉字的紧凑按钮太宽，三连按钮会把卡片撑破；这里以内容宽度为准。 */
    implicitWidth: contentItem.implicitWidth + leftPadding + rightPadding
    implicitHeight: 32
    /* FluentWinUI3 的 ButtonBackground 对 highlighted 无视 enabled 一律画强调色，
       禁用态会变成一颗"亮蓝但点不动"的按钮；按 Win11 语义，禁用时退回普通禁用控件。 */
    highlighted: tone === "primary" && enabled

    readonly property color labelColor: {
        if (!enabled)
            return Theme.textDisabled
        if (tone === "primary")
            return Theme.textOnAccent
        if (tone === "success")
            return Theme.success
        if (tone === "warn")
            return Theme.warning
        if (tone === "danger")
            return Theme.danger
        return palette.buttonText
    }

    contentItem: Item {
        implicitWidth: row.implicitWidth
        implicitHeight: 20
        Row {
            id: row
            anchors.centerIn: parent
            spacing: 6
            Text {
                visible: c.glyph !== ""
                anchors.verticalCenter: parent.verticalCenter
                text: c.glyph
                font.family: Theme.fontIcons
                font.pixelSize: 14
                color: c.labelColor
            }
            Text {
                anchors.verticalCenter: parent.verticalCenter
                text: c.text
                font: c.font
                color: c.labelColor
            }
        }
    }
}