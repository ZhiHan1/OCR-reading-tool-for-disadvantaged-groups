import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "."

/* 主窗口：沿用 web 版的信息架构（侧边栏 236 | 主区域；顶栏 / 内容 / 结果区 / 状态栏），
   皮肤换成 Windows 11：Mica 底、Segoe UI Variable、4/8 圆角、系统强调色。 */
ApplicationWindow {
    id: win

    visible: true
    width: 1100
    height: 680
    minimumWidth: 860
    minimumHeight: 560
    title: "OCR 文字朗读工具"
    color: "transparent"          // 透明客户区 → 透出 DWM Mica

    property string page: "home"
    property string settingsTab: "theme"

    readonly property var pageMeta: ({
        home: { title: "首页", desc: "选择一种识别方式开始朗读" },
        translate: { title: "翻译", desc: "识别或输入文字，翻译为指定语言" },
        tts: { title: "文字转语音", desc: "输入文字，试听或导出为 MP3" },
        voice_input: { title: "语音输入", desc: "选择识别方式 · 悬浮麦克风按所选模式工作" },
        settings: { title: "设置", desc: "全局配置管理" },
        about: { title: "关于", desc: "版本与信息" }
    })

    function goPage(p) {
        page = p
    }

    /* 供 probe.py 等外部脚本切深浅色用（正常交互走右上角按钮 Theme.setDark） */
    function setThemeDark(v) {
        Theme.setDark(v)
    }

    /* 主题变化 → 同步 Qt 调色板 / 标题栏深色 / Fluent 控件 colorScheme */
    Connections {
        target: Theme
        function onDarkChanged() {
            if (typeof system !== "undefined")
                system.applyAppTheme(Theme.dark)
        }
        function onBackdropOnChanged() {
            if (typeof system !== "undefined")
                system.setBackdrop(Theme.backdropOn)
        }
    }

    /* Mica 关闭时的纯色兜底（SolidBackgroundFillColorBase） */
    Rectangle {
        anchors.fill: parent
        color: Theme.solidBase
        visible: !Theme.backdropOn
    }

    /* ================= 侧边栏（x=14，宽 222，上下留 14） ================= */
    Rectangle {
        id: sidebar
        x: 14
        y: 14
        width: 222
        height: win.height - 28
        radius: Theme.rCard
        color: Theme.layerFill
        border.width: 1
        border.color: Theme.cardStroke

        Item {
            id: sidebarInner
            anchors.fill: parent
            anchors.topMargin: 20
            anchors.bottomMargin: 20
            anchors.leftMargin: 14
            anchors.rightMargin: 14

            /* 品牌区：padding 4 8 22 */
            Row {
                id: brand
                x: 8
                y: 4
                spacing: 11

                Rectangle {
                    width: 40
                    height: 40
                    radius: 8
                    color: Theme.accent

                    Text {
                        anchors.centerIn: parent
                        text: "读"
                        color: "#FFFFFF"
                        font.family: Theme.fontDisplay
                        font.pixelSize: 19
                        font.weight: Font.DemiBold
                    }
                }

                Column {
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: 1

                    Text {
                        text: "OCR 朗读工具"
                        font.family: Theme.fontText
                        font.pixelSize: 14
                        font.weight: Font.DemiBold
                        color: Theme.textPrimary
                    }

                    Text {
                        text: "文字 · 朗读 · 翻译"
                        font.family: Theme.fontText
                        font.pixelSize: 12
                        color: Theme.textTertiary
                    }
                }
            }

            /* 导航：识别 / 处理 / 系统（与 sidebar.js 的分组、顺序一致） */
            Column {
                id: nav
                x: 0
                y: 4 + 40 + 22
                width: parent.width
                spacing: 2

                Item {
                    width: parent.width
                    height: 36

                    Text {
                        x: 12
                        y: 16
                        text: "识别"
                        font.family: Theme.fontText
                        font.pixelSize: 12
                        font.weight: Font.DemiBold
                        font.letterSpacing: 1.2
                        color: Theme.textTertiary
                    }
                }

                NavItem {
                    width: parent.width
                    glyph: "\uE80F"
                    label: "首页"
                    active: win.page === "home"
                    onClicked: win.goPage("home")
                }

                Item {
                    width: parent.width
                    height: 36

                    Text {
                        x: 12
                        y: 16
                        text: "处理"
                        font.family: Theme.fontText
                        font.pixelSize: 12
                        font.weight: Font.DemiBold
                        font.letterSpacing: 1.2
                        color: Theme.textTertiary
                    }
                }

                NavItem {
                    width: parent.width
                    glyph: "\uE8C1"
                    label: "翻译"
                    active: win.page === "translate"
                    onClicked: win.goPage("translate")
                }

                NavItem {
                    width: parent.width
                    glyph: "\uE767"
                    label: "文字转语音"
                    active: win.page === "tts"
                    onClicked: win.goPage("tts")
                }

                NavItem {
                    width: parent.width
                    glyph: "\uE720"
                    label: "语音输入"
                    active: win.page === "voice_input"
                    onClicked: win.goPage("voice_input")
                }

                Item {
                    width: parent.width
                    height: 36

                    Text {
                        x: 12
                        y: 16
                        text: "系统"
                        font.family: Theme.fontText
                        font.pixelSize: 12
                        font.weight: Font.DemiBold
                        font.letterSpacing: 1.2
                        color: Theme.textTertiary
                    }
                }

                NavItem {
                    width: parent.width
                    glyph: "\uE713"
                    label: "设置"
                    active: win.page === "settings"
                    onClicked: win.goPage("settings")
                }

                NavItem {
                    width: parent.width
                    glyph: "\uE946"
                    label: "关于"
                    active: win.page === "about"
                    onClicked: win.goPage("about")
                }
            }

            /* 底部引擎胶囊：padding 10 12、圆角 4、无呼吸光晕 */
            Rectangle {
                id: enginePill
                anchors.bottom: parent.bottom
                width: parent.width
                height: 38
                radius: Theme.rCtrl
                color: Theme.controlFill
                border.width: 1
                border.color: Theme.cardStroke

                Row {
                    anchors.verticalCenter: parent.verticalCenter
                    x: 12
                    spacing: 9

                    Rectangle {
                        anchors.verticalCenter: parent.verticalCenter
                        width: 7
                        height: 7
                        radius: 3.5
                        color: Theme.success
                    }

                    Text {
                        anchors.verticalCenter: parent.verticalCenter
                        text: "引擎运行中"
                        font.family: Theme.fontText
                        font.pixelSize: 12
                        color: Theme.textSecondary
                    }
                }
            }
        }
    }

    /* ================= 内容层（Win11 LayerFill，左上圆角 8） ================= */
    Rectangle {
        id: contentLayer
        x: 250
        y: 14
        width: win.width - 250
        height: win.height - 14
        radius: 0
        topLeftRadius: Theme.rCard
        color: Theme.layerFill
    }

    Item {
        id: mainCol
        anchors.fill: contentLayer
        anchors.topMargin: 18
        anchors.leftMargin: 22
        anchors.rightMargin: 22
        anchors.bottomMargin: 14

        ColumnLayout {
            anchors.fill: parent
            spacing: 14

            /* ---- 顶栏 ---- */
            Item {
                Layout.fillWidth: true
                implicitHeight: 52

                Column {
                    x: 4
                    y: 2
                    spacing: 3

                    Text {
                        text: win.pageMeta[win.page] ? win.pageMeta[win.page].title : ""
                        font.family: Theme.fontText
                        font.pixelSize: 25
                        font.weight: Font.DemiBold
                        color: Theme.textPrimary
                    }

                    Text {
                        text: win.pageMeta[win.page] ? win.pageMeta[win.page].desc : ""
                        font.family: Theme.fontText
                        font.pixelSize: 12
                        color: Theme.textTertiary
                    }
                }

                Btn {
                    anchors.right: parent.right
                    anchors.top: parent.top
                    anchors.topMargin: 4
                    glyph: Theme.dark ? "\uE706" : "\uE708"
                    text: Theme.dark ? "亮色" : "深色"
                    fontSize: 13
                    onClicked: Theme.setDark(!Theme.dark)
                }
            }

            /* ---- 内容区 ---- */
            Flickable {
                id: contentFlick
                Layout.fillWidth: true
                Layout.fillHeight: true
                clip: true
                contentWidth: width
                contentHeight: Math.max(height, contentColumn.implicitHeight)
                boundsBehavior: Flickable.StopAtBounds
                flickableDirection: Flickable.VerticalFlick

                ScrollBar.vertical: ScrollBar {}

                Column {
                    id: contentColumn
                    width: Math.min(contentFlick.width - 4, 1180)
                    x: Math.max(0, (contentFlick.width - width) / 2)

                    HomePage {
                        width: parent.width
                        visible: win.page === "home"
                    }

                    ThemePage {
                        width: parent.width
                        visible: win.page === "settings"
                        tab: win.settingsTab
                    }

                    Text {
                        width: parent.width
                        visible: win.page !== "home" && win.page !== "settings"
                        topPadding: 24
                        text: "本原型只实现「首页」与「设置 · 主题」两页。"
                        font.family: Theme.fontText
                        font.pixelSize: 12
                        color: Theme.textTertiary
                    }
                }
            }

            /* ---- 结果区（仅首页显示） ---- */
            Rectangle {
                Layout.fillWidth: true
                visible: win.page === "home"
                implicitHeight: 114
                radius: Theme.rCard
                color: Theme.cardFill
                border.width: 1
                border.color: Theme.cardStroke

                Item {
                    id: resultHead
                    x: 16
                    y: 12
                    width: parent.width - 32
                    height: 20

                    Row {
                        spacing: 8
                        anchors.verticalCenter: parent.verticalCenter

                        Text {
                            anchors.verticalCenter: parent.verticalCenter
                            text: "识别结果"
                            font.family: Theme.fontText
                            font.pixelSize: 13
                            font.weight: Font.DemiBold
                            color: Theme.textSecondary
                        }

                        Rectangle {
                            anchors.verticalCenter: parent.verticalCenter
                            implicitWidth: resultTag.width + 14
                            implicitHeight: 18
                            radius: Theme.rCtrl
                            color: Theme.controlFill
                            border.width: 1
                            border.color: Theme.controlStroke

                            Text {
                                id: resultTag
                                anchors.centerIn: parent
                                text: "所有功能共用"
                                font.family: Theme.fontText
                                font.pixelSize: 12
                                color: Theme.textTertiary
                            }
                        }
                    }

                    Row {
                        anchors.right: parent.right
                        anchors.verticalCenter: parent.verticalCenter
                        spacing: 6

                        IconBtn {
                            glyph: "\uE8C8"
                            tip: "复制"
                        }

                        IconBtn {
                            glyph: "\uE74D"
                            tip: "清空"
                        }
                    }
                }

                Text {
                    x: 16
                    y: 40
                    width: parent.width - 32
                    height: 62
                    text: "识别结果将显示在这里…"
                    font.family: Theme.fontText
                    font.pixelSize: 13
                    color: Theme.textTertiary
                    wrapMode: Text.Wrap
                    lineHeight: 1.65
                }
            }

            /* ---- 状态栏 ---- */
            Item {
                Layout.fillWidth: true
                implicitHeight: 32

                Row {
                    x: 4
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: 7

                    Rectangle {
                        anchors.verticalCenter: parent.verticalCenter
                        width: 6
                        height: 6
                        radius: 3
                        color: Theme.success
                    }

                    Text {
                        anchors.verticalCenter: parent.verticalCenter
                        text: "就绪"
                        font.family: Theme.fontText
                        font.pixelSize: 12
                        color: Theme.textTertiary
                    }
                }

                Btn {
                    anchors.right: parent.right
                    anchors.verticalCenter: parent.verticalCenter
                    glyph: "\uE71A"
                    text: "停止朗读"
                    tone: "danger"
                }
            }
        }
    }
}