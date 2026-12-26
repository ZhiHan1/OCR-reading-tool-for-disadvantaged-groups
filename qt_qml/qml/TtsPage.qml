import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "."

/* 文字转语音页：信息架构照搬 qt_web/web/js/pages/tts.js
   （输入文字 / 语音参数 / 试听与导出 三张卡）。

   与后端的分工（controllers/app_actions.py:365-401）：
   - tts_preview 同步起播，返回 {ok}；
   - tts_export 立即返回 {ok, pending}，进度经 tts-progress（0..1）、
     结果经 tts-export-done 事件推回；
   - 本页参数只在本页生效（_apply_tts_params 不改全局配置）。 */
Item {
    id: page

    objectName: "ttsPage"
    implicitHeight: col.implicitHeight
    width: parent ? parent.width : 0

    /* 探针用：PySide6 读不出 QQuickTextEdit 的枚举属性，这里转成 int 暴露 */
    readonly property int textAreaVerticalAlignment: textArea.verticalAlignment

    /* ---- 后端状态 ---- */
    readonly property var st: (typeof api !== "undefined" && api.state) ? api.state : ({})
    readonly property var ttsState: st.tts || ({})
    readonly property var voicesState: st.voices || ({})

    /* ---- 页内状态 ---- */
    property string backend: "sapi"          // "edge" | "sapi"
    property var voiceModel: []              // [{value, display}]
    property int rateValue: 0
    property int pitchValue: 0
    property real progress: 0
    property string progressText: "0:00 / 0:00"
    property string exportDir: ""
    property string fileName: ""
    property bool exporting: false
    property string statusText: "就绪"
    property string statusKind: ""

    readonly property string sourceHint: backend === "edge"
        ? "需要联网，首次合成稍有延迟；失败会自动回退到本机语音"
        : "使用系统已安装的语音，无需联网"

    /* 空列表显示占位项（web 的 voiceOptions 同款文案） */
    readonly property var voiceModelDisplay: voiceModel.length
        ? voiceModel
        : [{ value: "", display: "（暂无可用语音）" }]

    function setStatus(text, kind) {
        page.statusText = text || ""
        page.statusKind = kind || ""
    }

    /* 导出目录的唯一写入口：property 与输入框一起改。
       不能只靠 `text: page.exportDir` 绑定——用户手打过一次，绑定就断了。 */
    function setExportDir(path) {
        page.exportDir = String(path || "")
        dirField.text = page.exportDir
    }

    function setBar(ratio, text) {
        var r = Number(ratio)
        if (isNaN(r))
            r = 0
        page.progress = Math.max(0, Math.min(1, r))
        if (text !== undefined && text !== null)
            page.progressText = String(text)
    }

    function callAction(name, payload) {
        if (typeof api === "undefined")
            return null
        return api.call(name, payload || {})
    }

    /* 语音来源从 state.voices 取（两套完全不同的列表），display 显示、value 提交 */
    function rebuildVoices(selected) {
        var raw = (page.voicesState && page.voicesState[page.backend])
            ? page.voicesState[page.backend] : []
        var out = []
        for (var i = 0; i < raw.length; i++) {
            var v = raw[i]
            var value = (typeof v === "string") ? v : String(v.value || "")
            var display = (typeof v === "string") ? v : String(v.display || v.value || "")
            out.push({ value: value, display: display })
        }
        page.voiceModel = out
        var want = String(selected || "")
        var idx = -1
        for (var j = 0; j < out.length; j++) {
            if (out[j].value === want) {
                idx = j
                break
            }
        }
        voiceCombo.currentIndex = out.length ? (idx >= 0 ? idx : 0) : 0
    }

    function currentVoice() {
        if (!page.voiceModel.length)
            return ""
        var i = voiceCombo.currentIndex
        if (i < 0 || i >= page.voiceModel.length)
            return ""
        return String(page.voiceModel[i].value || "")
    }

    function payload() {
        return {
            text: textArea.text ? textArea.text.trim() : "",
            source: page.backend,
            voice: page.currentVoice(),
            rate: page.rateValue,
            pitch: page.pitchValue
        }
    }

    function init() {
        var t = page.ttsState
        page.backend = String(t.backend || "sapi") === "edge" ? "edge" : "sapi"
        sourceCombo.currentIndex = page.backend === "edge" ? 0 : 1
        page.rateValue = (t.rate !== undefined && t.rate !== null) ? Number(t.rate) : 0
        page.pitchValue = (t.pitch !== undefined && t.pitch !== null) ? Number(t.pitch) : 0
        /* export_dir / filename_pattern 来自 snapshot()（controllers/app_actions.py:1073-1078）；
           两套 UI 都不把它们落盘，这里读到的是 config.yaml 里手工配置的值（缺键即空串）。 */
        page.exportDir = String(t.export_dir || "")
        page.fileName = String(t.filename_pattern || "")
        dirField.text = page.exportDir
        nameField.text = page.fileName
        page.rebuildVoices(page.backend === "edge"
                           ? String(t.edge_voice || "") : String(t.voice_name || ""))
    }

    function preview() {
        var p = page.payload()
        if (p.text === "") {
            page.setStatus("请先输入要朗读的文字", "err")
            return
        }
        page.setStatus("合成中…")
        var res = page.callAction("tts_preview", p)
        if (res && res.ok)
            page.setStatus("正在试听", "ok")
        else
            page.setStatus((res && res.error) || "合成失败", "err")
    }

    function stop() {
        page.callAction("stop_speak", {})
        page.setStatus("已停止")
    }

    function exportMp3() {
        if (page.exporting) {
            page.setStatus("已有导出任务正在进行", "err")
            return
        }
        var p = page.payload()
        if (p.text === "") {
            page.setStatus("请先输入要朗读的文字", "err")
            return
        }
        p.dir = page.exportDir.trim()
        p.filename = page.fileName.trim()

        page.exporting = true
        page.setStatus("导出中…")
        page.setBar(0.02, "准备中…")
        var res = page.callAction("tts_export", p)
        if (!res || !res.ok) {
            page.exporting = false
            page.setBar(0, "0:00 / 0:00")
            page.setStatus((res && res.error) || "导出失败", "err")
            return
        }
        /* 成功时等 tts-export-done 事件回来再收尾 */
    }

    function pickDir() {
        var res = page.callAction("pick_folder", {})
        if (res && res.ok && res.path)
            page.setExportDir(res.path)
    }

    function openDir() {
        var path = page.exportDir.trim()
        if (path === "") {
            page.setStatus("请先选择导出文件夹", "err")
            return
        }
        var res = page.callAction("open_folder", { path: path })
        if (res && res.ok === false)
            page.setStatus(res.error || "无法打开目录", "err")
    }

    Component.onCompleted: page.init()

    /* 试听/导出进度与导出结果（后端线程推送） */
    Connections {
        target: (typeof api !== "undefined") ? api : null

        function onEvent(msg) {
            if (!msg || !msg.type)
                return
            if (msg.type === "tts-progress") {
                if (msg.ratio !== undefined && msg.ratio !== null)
                    page.setBar(msg.ratio, msg.text)
                return
            }
            if (msg.type !== "tts-export-done")
                return
            page.exporting = false
            if (msg.ok) {
                page.setBar(1, "导出完成")
                var size = Number(msg.size || 0)
                var kb = size > 0 ? "（" + Math.round(size / 1024) + " KB）" : ""
                var path = String(msg.path || "")
                page.setStatus("已导出" + kb + "：" + path, "ok")
                /* 顺手把导出目录回填成路径的父目录，方便下次直接用 */
                var idx = Math.max(path.lastIndexOf("\\"), path.lastIndexOf("/"))
                if (idx > 0)
                    page.setExportDir(path.substring(0, idx))
            } else {
                page.setBar(0, "0:00 / 0:00")
                page.setStatus(String(msg.error || "导出失败"), "err")
            }
        }
    }

    Column {
        id: col
        width: parent.width
        spacing: 16

        /* ================= 卡 1：输入文字 ================= */
        Rectangle {
            width: col.width
            implicitHeight: body1.implicitHeight + 40
            radius: Theme.rCard
            color: Theme.cardFill
            border.width: 1
            border.color: Theme.cardStroke

            ColumnLayout {
                id: body1
                x: 20
                y: 20
                width: parent.width - 40
                spacing: 12

                Text {
                    text: "输入文字"
                    font.family: Theme.fontText
                    font.pixelSize: 14
                    font.weight: Font.DemiBold
                    color: Theme.textPrimary
                }

                TextArea {
                    id: textArea
                    Layout.fillWidth: true
                    Layout.preferredHeight: 120
                    placeholderText: "在此输入要朗读的文字…"
                    /* 文字色/占位色交给 Fluent 样式（Qt 调色板，深浅色都已在
                       qt_qml/main.py::_palette 设好） */
                    font.family: Theme.fontText
                    font.pixelSize: 13
                    wrapMode: TextArea.Wrap
                    verticalAlignment: Text.AlignTop
                }
            }
        }

        /* ================= 卡 2：语音参数 ================= */
        Rectangle {
            width: col.width
            implicitHeight: body2.implicitHeight + 40
            radius: Theme.rCard
            color: Theme.cardFill
            border.width: 1
            border.color: Theme.cardStroke

            ColumnLayout {
                id: body2
                x: 20
                y: 20
                width: parent.width - 40
                spacing: 10

                RowLayout {
                    spacing: 4

                    Text {
                        Layout.alignment: Qt.AlignVCenter
                        text: "语音参数"
                        font.family: Theme.fontText
                        font.pixelSize: 14
                        font.weight: Font.DemiBold
                        color: Theme.textPrimary
                    }

                    InfoTip {
                        Layout.alignment: Qt.AlignVCenter
                        text: "本页设置仅对本页生效，不影响朗读功能"
                    }
                }

                /* ---- 语音来源 ---- */
                RowLayout {
                    Layout.fillWidth: true
                    Layout.topMargin: 4
                    spacing: 14

                    RowLayout {
                        Layout.preferredWidth: 148
                        spacing: 4

                        Text {
                            Layout.alignment: Qt.AlignVCenter
                            text: "语音来源"
                            font.family: Theme.fontText
                            font.pixelSize: 13
                            font.weight: Font.DemiBold
                            color: Theme.textSecondary
                        }

                        InfoTip {
                            Layout.alignment: Qt.AlignVCenter
                            text: page.sourceHint
                        }

                        Item { Layout.fillWidth: true }
                    }

                    ComboBox {
                        id: sourceCombo
                        Layout.preferredWidth: 220
                        model: ["Microsoft Edge 在线语音", "Windows 本机语音"]
                        font.family: Theme.fontText
                        font.pixelSize: 13
                        onActivated: function (index) {
                            page.backend = index === 0 ? "edge" : "sapi"
                            page.rebuildVoices("")
                        }
                    }

                    Item {
                        Layout.fillWidth: true
                    }
                }

                /* ---- 语音 ---- */
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 14

                    Text {
                        Layout.preferredWidth: 148
                        text: "语音"
                        font.family: Theme.fontText
                        font.pixelSize: 13
                        font.weight: Font.DemiBold
                        color: Theme.textSecondary
                    }

                    ComboBox {
                        id: voiceCombo
                        Layout.fillWidth: true
                        model: page.voiceModelDisplay
                        textRole: "display"
                        enabled: page.voiceModel.length > 0
                        font.family: Theme.fontText
                        font.pixelSize: 13
                    }
                }

                /* ---- 语速 ---- */
                RowLayout {
                    Layout.fillWidth: true
                    Layout.topMargin: 2
                    spacing: 14

                    Text {
                        Layout.preferredWidth: 148
                        text: "语速"
                        font.family: Theme.fontText
                        font.pixelSize: 13
                        font.weight: Font.DemiBold
                        color: Theme.textSecondary
                    }

                    AppSlider {
                        id: rateSlider
                        objectName: "ttsRateSlider"
                        Layout.fillWidth: true
                        glyph: "\uEC4A"
                        valueFormatter: function(v) { return String(Math.round(v)) }
                        from: -10
                        to: 10
                        stepSize: 1
                        value: page.rateValue
                        onMoved: page.rateValue = Math.round(value)
                    }
                }

                /* ---- 语调 ---- */
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 14

                    Text {
                        Layout.preferredWidth: 148
                        text: "语调"
                        font.family: Theme.fontText
                        font.pixelSize: 13
                        font.weight: Font.DemiBold
                        color: Theme.textSecondary
                    }

                    AppSlider {
                        id: pitchSlider
                        objectName: "ttsPitchSlider"
                        Layout.fillWidth: true
                        glyph: "\uE9E9"
                        valueFormatter: function(v) { return String(Math.round(v)) }
                        from: -10
                        to: 10
                        stepSize: 1
                        value: page.pitchValue
                        onMoved: page.pitchValue = Math.round(value)
                    }
                }
            }
        }

        /* ================= 卡 3：试听与导出 ================= */
        Rectangle {
            width: col.width
            implicitHeight: body3.implicitHeight + 40
            radius: Theme.rCard
            color: Theme.cardFill
            border.width: 1
            border.color: Theme.cardStroke

            ColumnLayout {
                id: body3
                x: 20
                y: 20
                width: parent.width - 40
                spacing: 10

                RowLayout {
                    spacing: 4

                    Text {
                        Layout.alignment: Qt.AlignVCenter
                        text: "试听与导出"
                        font.family: Theme.fontText
                        font.pixelSize: 14
                        font.weight: Font.DemiBold
                        color: Theme.textPrimary
                    }

                    InfoTip {
                        Layout.alignment: Qt.AlignVCenter
                        text: "试听与导出共用同一份合成结果"
                    }
                }

                /* ---- 进度条 + 时间 ---- */
                RowLayout {
                    Layout.fillWidth: true
                    Layout.topMargin: 6
                    spacing: 12

                    Rectangle {
                        Layout.fillWidth: true
                        Layout.preferredHeight: 5
                        Layout.alignment: Qt.AlignVCenter
                        radius: 4
                        color: Theme.controlFill

                        Rectangle {
                            anchors.verticalCenter: parent.verticalCenter
                            height: parent.height
                            width: parent.width * page.progress
                            radius: 4
                            color: Theme.accent
                        }
                    }

                    Text {
                        Layout.preferredWidth: 80
                        horizontalAlignment: Text.AlignRight
                        text: page.progressText
                        font.family: Theme.fontText
                        font.pixelSize: 12
                        color: Theme.textTertiary
                    }
                }

                /* ---- 按钮行 ---- */
                RowLayout {
                    Layout.fillWidth: true
                    Layout.topMargin: 4
                    spacing: 8

                    Btn {
                        glyph: "\uE768"
                        text: "试听"
                        tone: "primary"
                        fontSize: 13
                        onClicked: page.preview()
                    }

                    Btn {
                        glyph: "\uE71A"
                        text: "停止"
                        tone: "danger"
                        fontSize: 13
                        onClicked: page.stop()
                    }

                    Btn {
                        glyph: "\uE74E"
                        text: "导出 MP3"
                        tone: "warn"
                        fontSize: 13
                        enabled: !page.exporting
                        onClicked: page.exportMp3()
                    }

                    Item {
                        Layout.fillWidth: true
                    }

                    Text {
                        Layout.fillWidth: true
                        horizontalAlignment: Text.AlignRight
                        text: page.statusText
                        font.family: Theme.fontText
                        font.pixelSize: 12
                        color: page.statusKind === "ok" ? Theme.success
                            : page.statusKind === "err" ? Theme.danger
                            : Theme.textTertiary
                        elide: Text.ElideRight
                    }
                }

                Rectangle {
                    Layout.fillWidth: true
                    Layout.topMargin: 2
                    height: 1
                    color: Theme.cardStroke
                }

                /* ---- 导出文件夹 ---- */
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 8

                    Text {
                        Layout.preferredWidth: 148
                        text: "导出文件夹"
                        font.family: Theme.fontText
                        font.pixelSize: 13
                        font.weight: Font.DemiBold
                        color: Theme.textSecondary
                    }

                    TextField {
                        id: dirField
                        Layout.fillWidth: true
                        placeholderText: "默认保存到文档目录"
                        font.family: Theme.fontText
                        font.pixelSize: 13
                        onTextEdited: page.exportDir = text
                    }

                    Btn {
                        text: "选择"
                        fontSize: 12
                        onClicked: page.pickDir()
                    }

                    Btn {
                        text: "打开"
                        fontSize: 12
                        onClicked: page.openDir()
                    }
                }

                /* ---- 文件名 ---- */
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 8

                    RowLayout {
                        Layout.preferredWidth: 148
                        spacing: 4

                        Text {
                            Layout.alignment: Qt.AlignVCenter
                            text: "文件名"
                            font.family: Theme.fontText
                            font.pixelSize: 13
                            font.weight: Font.DemiBold
                            color: Theme.textSecondary
                        }

                        InfoTip {
                            Layout.alignment: Qt.AlignVCenter
                            text: "支持 %Y%m%d 等日期占位符"
                        }

                        Item { Layout.fillWidth: true }
                    }

                    TextField {
                        id: nameField
                        Layout.fillWidth: true
                        placeholderText: "留空则自动命名"
                        font.family: Theme.fontText
                        font.pixelSize: 13
                        onTextEdited: page.fileName = text
                    }
                }
            }
        }
    }
}
