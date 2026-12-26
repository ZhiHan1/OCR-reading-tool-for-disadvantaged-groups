import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "."

/* 设置 · 语音设置页签：信息架构照搬 qt_web/web/js/pages/settings.js:266-434。
   一张卡：语音来源 / 角色筛选 + 选择语音（SAPI）/ 在线语音（Edge）/
   音色 · 语速 · 音量 / 测试文本 + 测试按钮。

   写入协议（controllers/app_actions.py:604-647）：
   - 来源 → set_config{section:"tts", key:"backend", value:"edge"|"sapi"}；
   - 本机语音 → set_config{... key:"voice_name"}；在线语音 → key:"edge_voice"；
   - 音色 / 语速 / 音量 → key:pitch / rate / volume（音量 0~100 显示，提交 /100）；
   - 测试 → speak{text}。

   滑杆与测试文本都是 **300 ms 防抖**（settings.js:60-93 的同款意图）：
   拖动一次会触发几十次 change，每次都要整份 YAML + fsync + reload。
   角色筛选项按真实语音的「性别 - 年龄」动态生成，不写死中文（settings.js:297-304）。 */
Item {
    id: page

    objectName: "settingsVoiceTab"
    implicitHeight: col.implicitHeight
    width: parent ? parent.width : 0

    /* ---- 后端状态 ---- */
    readonly property var st: (typeof api !== "undefined" && api.state) ? api.state : ({})
    readonly property var ttsState: st.tts || ({})
    readonly property var sapiVoices: (st.voices && st.voices.sapi) ? st.voices.sapi : []
    readonly property var edgeVoices: (st.voices && st.voices.edge) ? st.voices.edge : []

    /* 探针用（GUI 探针核对与 state.voices 数量一致） */
    readonly property int sapiVoiceCount: sapiVoices.length
    readonly property int edgeVoiceCount: edgeVoices.length

    /* ---- 页内状态 ---- */
    property string backend: "sapi"          // "edge" | "sapi"
    property var roles: ["全部"]              // 角色筛选（"性别 - 年龄"）
    property var voiceList: []                // 当前角色下的本机语音 [{value,display}]
    property string voiceName: ""
    property string edgeVoice: ""
    property int pitchValue: 0
    property int rateValue: 0
    property int volumePct: 100
    property string testText: ""
    property string errorText: ""
    property string statusText: ""

    readonly property string sourceHint: backend === "edge"
        ? "需要联网，首次合成稍有延迟；失败会自动回退到本机语音"
        : "使用系统已安装的语音，无需联网"

    /* 空列表也要能显示：占位文案与 web 的 sapiOptions / edgeOptions 一致 */
    readonly property var voiceModel: voiceList.length
        ? voiceList : [{ value: "", display: "无匹配语音" }]
    readonly property var edgeModel: edgeVoices.length
        ? edgeVoices : [{ value: "", display: "（暂无在线语音）" }]

    function callAction(name, payload) {
        if (typeof api === "undefined")
            return null
        return api.call(name, payload || {})
    }

    function setError(text) {
        page.errorText = String(text || "")
    }

    function submitResult(res, okText) {
        if (!res || !res.ok) {
            page.setError((res && res.error) || "保存失败")
            page.statusText = ""
            return false
        }
        page.setError("")
        if (okText !== undefined)
            page.statusText = String(okText)
        return true
    }

    /* ---- 角色清单：由 state.voices.sapi 的 gender - age 去重排序生成 ---- */
    function rebuildRoles() {
        var seen = ({})
        var list = []
        for (var i = 0; i < page.sapiVoices.length; i++) {
            var v = page.sapiVoices[i]
            var gender = String(v.gender || "未知")
            var age = String(v.age || "未知")
            var label = gender + " - " + age
            if (!seen[label]) {
                seen[label] = true
                list.push(label)
            }
        }
        list.sort()
        page.roles = ["全部"].concat(list)
        if (page.roleIndex >= page.roles.length)
            page.roleIndex = 0
    }

    function voicesOfRole(role) {
        var out = []
        var want = String(role || "全部")
        var parts = want.split(" - ")
        for (var i = 0; i < page.sapiVoices.length; i++) {
            var v = page.sapiVoices[i]
            if (want !== "全部") {
                if (String(v.gender || "") !== parts[0] || String(v.age || "") !== parts[1])
                    continue
            }
            out.push({
                value: String(v.value || ""),
                display: String(v.display || v.value || "")
            })
        }
        return out
    }

    function indexOfVoice(list, value) {
        var want = String(value || "")
        for (var i = 0; i < list.length; i++) {
            if (String(list[i].value) === want)
                return i
        }
        return -1
    }

    /* 角色切换后重建列表，并把第一个语音写进配置（settings.js:392-400：
       否则下拉显示 A、实际还在用 B） */
    function applyRole(index) {
        page.roleIndex = index
        page.voiceList = page.voicesOfRole(page.roles[index] || "全部")
        var idx = page.indexOfVoice(page.voiceList, page.voiceName)
        voiceCombo.currentIndex = page.voiceList.length ? (idx >= 0 ? idx : 0) : 0
        if (page.voiceList.length) {
            var first = String(page.voiceList[voiceCombo.currentIndex].value || "")
            page.voiceName = first
            page.saveTts("voice_name", first)
        }
    }

    function rebuildVoiceList() {
        page.voiceList = page.voicesOfRole(page.roles[page.roleIndex] || "全部")
        var idx = page.indexOfVoice(page.voiceList, page.voiceName)
        voiceCombo.currentIndex = page.voiceList.length ? (idx >= 0 ? idx : 0) : 0
    }

    function init() {
        var t = page.ttsState
        page.backend = String(t.backend || "sapi") === "edge" ? "edge" : "sapi"
        sourceCombo.currentIndex = page.backend === "edge" ? 0 : 1
        page.pitchValue = (t.pitch !== undefined && t.pitch !== null) ? Number(t.pitch) : 0
        page.rateValue = (t.rate !== undefined && t.rate !== null) ? Number(t.rate) : 0
        page.volumePct = Math.round(((t.volume !== undefined && t.volume !== null)
                                     ? Number(t.volume) : 1.0) * 100)
        page.testText = String(t.test_text || "")
        testField.text = page.testText
        page.voiceName = String(t.voice_name || "")
        page.edgeVoice = String(t.edge_voice || "")
        page.rebuildRoles()
        page.rebuildVoiceList()
        edgeCombo.currentIndex = Math.max(0, page.indexOfVoice(page.edgeModel, page.edgeVoice))
    }

    /* state 变化（写入后的 config-current / 后端推送）→ 只刷新语音清单与角色，
       不动滑杆与输入框（否则用户正在拖的滑杆会被弹回） */
    function syncVoices() {
        page.rebuildRoles()
        page.rebuildVoiceList()
        edgeCombo.currentIndex = Math.max(0, page.indexOfVoice(page.edgeModel, page.edgeVoice))
    }

    function saveTts(key, value) {
        var res = page.callAction("set_config", { section: "tts", key: key, value: value })
        return page.submitResult(res)
    }

    /* ---- 来源切换 ---- */
    function setBackend(name) {
        var target = String(name) === "edge" ? "edge" : "sapi"
        if (target === page.backend)
            return
        page.backend = target
        sourceCombo.currentIndex = target === "edge" ? 0 : 1
        page.saveTts("backend", target)
        if (target === "sapi")
            page.rebuildVoiceList()
    }

    /* ---- 测试（speak 会真出声，只有用户点按钮才走这里） ---- */
    function runTest() {
        var text = String(page.testText).trim()
        if (text === "")
            text = "你好，这是语音测试。"
        var res = page.callAction("speak", { text: text })
        page.submitResult(res, "正在试听")
    }

    Component.onCompleted: page.init()

    Connections {
        target: (typeof api !== "undefined") ? api : null
        function onStateChanged() { page.syncVoices() }
    }

    Column {
        id: col
        width: parent.width
        spacing: 18

        /* ---- 写失败提示 ---- */
        Text {
            visible: page.errorText !== ""
            width: col.width
            text: page.errorText
            font.family: Theme.fontText
            font.pixelSize: 12
            color: Theme.danger
            wrapMode: Text.Wrap
        }

        /* ================= 卡：语音设置 ================= */
        Rectangle {
            width: col.width
            implicitHeight: body.implicitHeight + 36
            radius: Theme.rCard
            color: Theme.cardFill
            border.width: 1
            border.color: Theme.cardStroke

            ColumnLayout {
                id: body
                x: 18
                y: 18
                width: parent.width - 36
                spacing: 10

                Row {
                    spacing: 7

                    Text {
                        anchors.verticalCenter: parent.verticalCenter
                        text: "\uE720"
                        font.family: Theme.fontIcons
                        font.pixelSize: 14
                        color: Theme.accent
                    }

                    Text {
                        anchors.verticalCenter: parent.verticalCenter
                        text: "语音设置"
                        font.family: Theme.fontText
                        font.pixelSize: 13
                        font.weight: Font.DemiBold
                        color: Theme.textSecondary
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
                        Layout.preferredWidth: 240
                        model: ["Microsoft Edge 在线语音", "Windows 本机语音"]
                        font.family: Theme.fontText
                        font.pixelSize: 13
                        onActivated: function (index) {
                            page.setBackend(index === 0 ? "edge" : "sapi")
                        }
                    }

                    Item {
                        Layout.fillWidth: true
                    }
                }

                /* ---- SAPI 块（来源=本机语音时显示） ---- */
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 10
                    visible: page.backend === "sapi"

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 14

                        Text {
                            Layout.preferredWidth: 148
                            text: "角色筛选"
                            font.family: Theme.fontText
                            font.pixelSize: 13
                            font.weight: Font.DemiBold
                            color: Theme.textSecondary
                        }

                        ComboBox {
                            id: roleCombo
                            Layout.preferredWidth: 240
                            model: page.roles
                            font.family: Theme.fontText
                            font.pixelSize: 13
                            onActivated: function (index) { page.applyRole(index) }
                        }

                        Item {
                            Layout.fillWidth: true
                        }
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 14

                        Text {
                            Layout.preferredWidth: 148
                            text: "选择语音"
                            font.family: Theme.fontText
                            font.pixelSize: 13
                            font.weight: Font.DemiBold
                            color: Theme.textSecondary
                        }

                        ComboBox {
                            id: voiceCombo
                            Layout.fillWidth: true
                            model: page.voiceModel
                            textRole: "display"
                            enabled: page.voiceList.length > 0
                            font.family: Theme.fontText
                            font.pixelSize: 13
                            onActivated: function (index) {
                                var item = page.voiceList[index]
                                if (!item)
                                    return
                                page.voiceName = String(item.value || "")
                                page.saveTts("voice_name", page.voiceName)
                            }
                        }

                        Item {
                            Layout.preferredWidth: 1
                            Layout.preferredHeight: 1
                        }
                    }
                }

                /* ---- Edge 块（来源=在线语音时显示） ---- */
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 6
                    visible: page.backend === "edge"

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 14

                        RowLayout {
                            Layout.preferredWidth: 148
                            spacing: 4

                            Text {
                                Layout.alignment: Qt.AlignVCenter
                                text: "在线语音"
                                font.family: Theme.fontText
                                font.pixelSize: 13
                                font.weight: Font.DemiBold
                                color: Theme.textSecondary
                            }

                            InfoTip {
                                Layout.alignment: Qt.AlignVCenter
                                text: "需要联网，首次合成稍有延迟；失败会自动回退到本机语音"
                            }

                            Item { Layout.fillWidth: true }
                        }

                        ComboBox {
                            id: edgeCombo
                            Layout.fillWidth: true
                            model: page.edgeModel
                            textRole: "display"
                            enabled: page.edgeVoices.length > 0
                            font.family: Theme.fontText
                            font.pixelSize: 13
                            onActivated: function (index) {
                                var item = page.edgeVoices[index]
                                if (!item)
                                    return
                                page.edgeVoice = String(item.value || "")
                                page.saveTts("edge_voice", page.edgeVoice)
                            }
                        }

                        Item {
                            Layout.preferredWidth: 1
                            Layout.preferredHeight: 1
                        }
                    }
                }

                /* ---- 音色 ---- */
                RowLayout {
                    Layout.fillWidth: true
                    Layout.topMargin: 2
                    spacing: 14

                    Text {
                        Layout.preferredWidth: 148
                        text: "音色（-10 到 10）"
                        font.family: Theme.fontText
                        font.pixelSize: 13
                        font.weight: Font.DemiBold
                        color: Theme.textSecondary
                    }

                    AppSlider {
                        id: pitchSlider
                        objectName: "voicePitchSlider"
                        Layout.fillWidth: true
                        glyph: "\uE8D6"
                        valueFormatter: function(v) { return String(Math.round(v)) }
                        from: -10
                        to: 10
                        stepSize: 1
                        value: page.pitchValue
                        onMoved: {
                            page.pitchValue = Math.round(value)
                            pitchTimer.restart()
                        }
                    }
                }

                /* ---- 语速 ---- */
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 14

                    Text {
                        Layout.preferredWidth: 148
                        text: "语速（-10 到 10）"
                        font.family: Theme.fontText
                        font.pixelSize: 13
                        font.weight: Font.DemiBold
                        color: Theme.textSecondary
                    }

                    AppSlider {
                        id: rateSlider
                        objectName: "voiceRateSlider"
                        Layout.fillWidth: true
                        glyph: "\uEC4A"
                        valueFormatter: function(v) { return String(Math.round(v)) }
                        from: -10
                        to: 10
                        stepSize: 1
                        value: page.rateValue
                        onMoved: {
                            page.rateValue = Math.round(value)
                            rateTimer.restart()
                        }
                    }
                }

                /* ---- 音量（0~100 显示，提交 /100） ---- */
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 14

                    Text {
                        Layout.preferredWidth: 148
                        text: "音量（0.0 到 1.0）"
                        font.family: Theme.fontText
                        font.pixelSize: 13
                        font.weight: Font.DemiBold
                        color: Theme.textSecondary
                    }

                    AppSlider {
                        id: volumeSlider
                        objectName: "voiceVolumeSlider"
                        Layout.fillWidth: true
                        glyph: "\uE767"
                        valueFormatter: function(v) { return (v / 100).toFixed(2) }
                        from: 0
                        to: 100
                        stepSize: 1
                        value: page.volumePct
                        onMoved: {
                            page.volumePct = Math.round(value)
                            volumeTimer.restart()
                        }
                    }
                }

                /* ---- 测试文本 + 测试按钮 ---- */
                RowLayout {
                    Layout.fillWidth: true
                    Layout.topMargin: 2
                    spacing: 14

                    RowLayout {
                        Layout.preferredWidth: 148
                        spacing: 4

                        Text {
                            Layout.alignment: Qt.AlignVCenter
                            text: "测试文本"
                            font.family: Theme.fontText
                            font.pixelSize: 13
                            font.weight: Font.DemiBold
                            color: Theme.textSecondary
                        }

                        InfoTip {
                            Layout.alignment: Qt.AlignVCenter
                            text: "选择语音后会立即生效，可以点击测试按钮试听"
                        }

                        Item { Layout.fillWidth: true }
                    }

                    TextField {
                        id: testField
                        Layout.fillWidth: true
                        placeholderText: "你好，这是语音测试，今天的天气非常不错。"
                        font.family: Theme.fontText
                        font.pixelSize: 13
                        onTextEdited: {
                            page.testText = text
                            testTextTimer.restart()
                        }
                    }

                    Btn {
                        glyph: "\uE768"
                        text: "测试"
                        tone: "primary"
                        fontSize: 12
                        onClicked: page.runTest()
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 0
                    visible: page.statusText !== ""

                    Item {
                        Layout.preferredWidth: 148
                        Layout.preferredHeight: 1
                    }

                    Text {
                        Layout.fillWidth: true
                        text: page.statusText
                        font.family: Theme.fontText
                        font.pixelSize: 12
                        color: Theme.success
                        wrapMode: Text.Wrap
                    }
                }
            }
        }
    }

    /* ================= 300 ms 防抖 Timer ================= */
    Timer {
        id: pitchTimer
        interval: 300
        onTriggered: page.saveTts("pitch", page.pitchValue)
    }

    Timer {
        id: rateTimer
        interval: 300
        onTriggered: page.saveTts("rate", page.rateValue)
    }

    Timer {
        id: volumeTimer
        interval: 300
        onTriggered: page.saveTts("volume", page.volumePct / 100)
    }

    Timer {
        id: testTextTimer
        interval: 300
        onTriggered: page.saveTts("test_text", String(page.testText))
    }
}
