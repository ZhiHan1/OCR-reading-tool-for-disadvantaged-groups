import QtQuick
import QtQuick.Layouts
import "."

/* 关于页：内容与 qt_web/web/js/pages/about.js 一致
   （logo「读」+ 名称 + 副标题 + 四组特性卡 + 版权行）。
   视觉换成 Win11：logo 用强调色圆角块，特性卡用 ControlFill + 1px 描边。 */
Item {
    id: page

    objectName: "aboutPage"
    implicitHeight: col.implicitHeight
    width: parent ? parent.width : 0

    /* 与 about.js:10-15 的 FEATS 一致（标题 + 三行说明） */
    readonly property var features: [
        { title: "朗读模式", lines: "框选朗读\n固定区域朗读\n实时扫描朗读" },
        { title: "智能处理", lines: "智能去重检测\n相似度过滤\n多模式互斥" },
        { title: "效率工具", lines: "全局快捷键\n系统托盘\n自动翻译集成" },
        { title: "技术架构", lines: "前后端分离\n服务层模块化\n控制器协调" }
    ]

    Column {
        id: col
        width: parent.width
        spacing: 16

        Rectangle {
            width: col.width
            implicitHeight: hero.implicitHeight + 56
            radius: Theme.rCard
            color: Theme.cardFill
            border.width: 1
            border.color: Theme.cardStroke

            ColumnLayout {
                id: hero
                x: 24
                y: 28
                width: parent.width - 48
                spacing: 0

                Rectangle {
                    Layout.alignment: Qt.AlignHCenter
                    width: 64
                    height: 64
                    radius: 14
                    color: Theme.accent

                    Text {
                        anchors.centerIn: parent
                        text: "读"
                        color: Theme.textOnAccent
                        font.family: Theme.fontDisplay
                        font.pixelSize: 26
                        font.weight: Font.DemiBold
                    }
                }

                Text {
                    Layout.alignment: Qt.AlignHCenter
                    Layout.topMargin: 14
                    text: "OCR 文字朗读工具"
                    font.family: Theme.fontText
                    font.pixelSize: 20
                    font.weight: Font.DemiBold
                    color: Theme.textPrimary
                }

                Text {
                    Layout.alignment: Qt.AlignHCenter
                    Layout.topMargin: 6
                    text: "版本 2.0 · 模块化架构 · 本地识别 · 文字朗读"
                    font.family: Theme.fontText
                    font.pixelSize: 12
                    color: Theme.textTertiary
                }

                RowLayout {
                    Layout.fillWidth: true
                    Layout.topMargin: 26
                    spacing: 12

                    Repeater {
                        model: page.features

                        delegate: Rectangle {
                            Layout.fillWidth: true
                            Layout.fillHeight: true
                            Layout.preferredHeight: featCol.implicitHeight + 28
                            implicitHeight: featCol.implicitHeight + 28
                            radius: Theme.rCard
                            color: Theme.controlFill
                            border.width: 1
                            border.color: Theme.cardStroke

                            ColumnLayout {
                                id: featCol
                                x: 14
                                y: 14
                                width: parent.width - 28
                                spacing: 6

                                Text {
                                    Layout.fillWidth: true
                                    text: modelData.title
                                    font.family: Theme.fontText
                                    font.pixelSize: 12
                                    font.weight: Font.DemiBold
                                    color: Theme.textSecondary
                                }

                                Text {
                                    Layout.fillWidth: true
                                    text: modelData.lines
                                    font.family: Theme.fontText
                                    font.pixelSize: 12
                                    color: Theme.textTertiary
                                    lineHeight: 1.8
                                    wrapMode: Text.Wrap
                                }
                            }
                        }
                    }
                }

                Text {
                    Layout.alignment: Qt.AlignHCenter
                    Layout.topMargin: 24
                    text: "© 2024 OCR 朗读工具"
                    font.family: Theme.fontText
                    font.pixelSize: 12
                    color: Theme.textTertiary
                }
            }
        }
    }
}
