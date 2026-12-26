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
    property string settingsTab: "func"
    /* 关闭主窗默认只隐藏（保留悬浮窗与托盘）；只有托盘「退出软件」把
       allowClose 置真后才真正关闭。 */
    property bool allowClose: false
    /* 悬浮麦克风窗是否显示：api.state.asr.floating_window 为真，或收到
       voice-float{visible:true}（两个来源合并，shell 的 hide_voice_float 会推 false） */
    property bool floatWanted: false

    /* ---- 结果区与状态栏（由 api.event 推送驱动） ---- */
    property string resultText: ""
    property string statusText: "就绪"
    property string statusKind: ""

    /* 探针用：PySide6 读不出 QQuickTextEdit 的枚举属性，这里转成 int 暴露 */
    readonly property int resultAreaVerticalAlignment: resultArea.verticalAlignment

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

    function callAction(name, payload) {
        if (typeof api === "undefined")
            return null
        return api.call(name, payload || {})
    }

    /* api.state → Theme（后端配置是唯一来源；本地 Theme 只做即时绑定） */
    function syncFromState() {
        if (typeof api === "undefined")
            return
        var st = api.state
        if (!st)
            return
        if (st.theme !== undefined)
            Theme.setDark(st.theme !== "light")
        if (st.frost !== undefined)
            Theme.setBackdrop(st.frost !== false)
        /* 配置开着悬浮窗就显示；关闭由 voice-float{visible:false} 事件负责 */
        if (st.asr && st.asr.floating_window === true)
            floatWanted = true
    }

    function setStatus(text, kind) {
        statusText = text || ""
        statusKind = kind || ""
    }

    /* 与 web 版 app.js / result.js 的事件语义一致 */
    function handleEvent(msg) {
        if (!msg || !msg.type)
            return
        if (msg.type === "result") {
            if (msg.text === undefined || msg.text === null)
                return
            var text = String(msg.text)
            if (msg.append && resultText !== "")
                resultText = resultText + "\n" + text
            else
                resultText = text
            setStatus(msg.status || "识别完成", "ok")
        } else if (msg.type === "status") {
            setStatus(msg.text || "", msg.kind || "")
        } else if (msg.type === "theme") {
            if (msg.theme !== undefined)
                Theme.setDark(msg.theme !== "light")
            if (msg.frost !== undefined)
                Theme.setBackdrop(msg.frost !== false)
        } else if (msg.type === "translate-result") {
            if (msg.ok)
                setStatus("翻译完成", "ok")
            else
                setStatus(msg.error || "翻译失败", "err")
        } else if (msg.type === "voice-float") {
            /* 悬浮麦克风窗的显隐（shell.show_voice_float / hide_voice_float 推送） */
            floatWanted = !!msg.visible
        }
    }

    function copyResult() {
        if (resultText === "")
            return
        var res = callAction("copy_text", { text: resultText })
        if (res && res.ok === false)
            setStatus(res.error || "复制失败", "err")
        else
            setStatus("已复制识别结果到剪贴板", "ok")
    }

    function clearResult() {
        /* 只清本页结果区：结果文本由界面自己持有；后端 clear_result 现在只取消
           尚未发送的自动输入，不再把 voice.session 置 None（旧的 TypeError 已修）。 */
        resultText = ""
    }

    function stopSpeak() {
        callAction("stop_speak", {})
        setStatus("已停止朗读", "")
    }

    /* 供 probe.py 等外部脚本切深浅色用（正常交互走右上角按钮 / 主题设置页） */
    function setThemeDark(v) {
        Theme.setDark(v)
    }

    Component.onCompleted: win.syncFromState()

    /* 关闭主窗（右上角叉号 / Alt+F4）只隐藏到托盘，不关闭麦克风悬浮窗；
       显式退出走托盘「退出软件」→ shell.quit_app() 置 allowClose=true。 */
    onClosing: function (close) {
        if (!win.allowClose) {
            close.accepted = false
            win.visible = false
        }
    }

    /* api.state 变化 / 后端事件 → 界面 */
    Connections {
        target: (typeof api !== "undefined") ? api : null
        function onStateChanged() { win.syncFromState() }
        function onEvent(msg) { win.handleEvent(msg) }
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

                Row {
                    x: 4
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: 6

                    Text {
                        text: win.pageMeta[win.page] ? win.pageMeta[win.page].title : ""
                        font.family: Theme.fontText
                        font.pixelSize: 25
                        font.weight: Font.DemiBold
                        color: Theme.textPrimary
                        anchors.verticalCenter: parent.verticalCenter
                    }

                    InfoTip {
                        objectName: "pageDescTip"
                        text: win.pageMeta[win.page] ? win.pageMeta[win.page].desc : ""
                        anchors.verticalCenter: parent.verticalCenter
                    }
                }

                Btn {
                    anchors.right: parent.right
                    anchors.top: parent.top
                    anchors.topMargin: 4
                    glyph: Theme.dark ? "\uE706" : "\uE708"
                    text: Theme.dark ? "亮色" : "深色"
                    fontSize: 13
                    onClicked: win.callAction("set_theme", { theme: Theme.dark ? "light" : "dark" })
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

                    TranslatePage {
                        width: parent.width
                        visible: win.page === "translate"
                    }

                    TtsPage {
                        width: parent.width
                        visible: win.page === "tts"
                    }

                    AboutPage {
                        width: parent.width
                        visible: win.page === "about"
                    }

                    VoicePage {
                        width: parent.width
                        visible: win.page === "voice_input"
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

                        InfoTip {
                            objectName: "resultScopeTip"
                            text: "所有功能共用此结果区，显示最近一次识别结果"
                            anchors.verticalCenter: parent.verticalCenter
                        }
                    }

                    Row {
                        anchors.right: parent.right
                        anchors.verticalCenter: parent.verticalCenter
                        spacing: 6

                        IconBtn {
                            objectName: "homeCopyBtn"
                            glyph: "\uE8C8"
                            tip: "复制"
                            onClicked: win.copyResult()
                        }

                        IconBtn {
                            objectName: "homeClearBtn"
                            glyph: "\uE74D"
                            tip: "清空"
                            onClicked: win.clearResult()
                        }
                    }
                }

                ScrollView {
                    id: resultScroll
                    x: 16
                    y: 40
                    width: parent.width - 32
                    height: 62
                    clip: true
                    contentWidth: availableWidth
                    ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
                    background: Rectangle { color: "transparent" }

                    TextArea {
                        id: resultArea
                        objectName: "homeResultArea"
                        width: resultScroll.availableWidth
                        readOnly: true
                        selectByMouse: true
                        text: win.resultText
                        placeholderText: "识别结果将显示在这里…"
                        color: Theme.textPrimary
                        placeholderTextColor: Theme.textTertiary
                        font.family: Theme.fontText
                        font.pixelSize: 13
                        wrapMode: TextArea.Wrap
                        verticalAlignment: Text.AlignTop
                        padding: 0
                        leftPadding: 0
                        rightPadding: 0
                        topPadding: 0
                        bottomPadding: 0
                        background: Rectangle { color: "transparent" }
                    }
                }
            }

            /* ---- 配置管理条（仅设置页；对应 web 的 config-footer，切页签常驻） ---- */
            ConfigBar {
                Layout.fillWidth: true
                visible: win.page === "settings"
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
                        color: win.statusKind === "warn" ? Theme.warning
                            : win.statusKind === "err" ? Theme.danger
                            : Theme.success
                    }

                    Text {
                        anchors.verticalCenter: parent.verticalCenter
                        text: win.statusText
                        font.family: Theme.fontText
                        font.pixelSize: 12
                        color: win.statusKind === "ok" ? Theme.success
                            : win.statusKind === "warn" ? Theme.warning
                            : win.statusKind === "err" ? Theme.danger
                            : Theme.textTertiary
                    }
                }

                Btn {
                    anchors.right: parent.right
                    anchors.verticalCenter: parent.verticalCenter
                    glyph: "\uE71A"
                    text: "停止朗读"
                    tone: "danger"
                    onClicked: win.stopSpeak()
                }
            }
        }
    }

    /* 置顶麦克风悬浮窗（独立 Window，由 QML 引擎持有；不要放进 Loader 反复销毁，
       否则状态与位置会丢）。可见性只由 win.floatWanted 驱动。 */
    VoiceFloat {
        id: voiceFloat
        visible: win.floatWanted
        anchorScreen: win.screen
    }
}