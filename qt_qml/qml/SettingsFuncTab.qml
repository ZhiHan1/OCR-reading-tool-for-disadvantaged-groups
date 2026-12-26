import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "."

/* 设置 · 功能设置页签：信息架构照搬 qt_web/web/js/pages/settings.js:131-264。
   七张卡：功能开关 / 队列模式 / 去重设置 / 相似度检测 / 漫画模式 / 游戏模式 / 推理设备。

   写入协议（controllers/app_actions.py:604-671）：
   - 开关 → set_mode_enabled{mode,enabled}（推 enabled-changed，state 跟着变）；
   - 队列模式 → set_config{section:"tts", key:"<mode>_queue_mode"}；
   - OCR 数值 → set_config_nested{section:"ocr", sub, key, value}；
   - 推理设备 → set_config{section:"ocr", key:"device"}。

   数值与滑杆一律 **300 ms 防抖**（与 settings.js:66 的 INPUT_DEBOUNCE_MS 同值）：
   拖一次滑杆会触发几十次 change，每次 set_config 都要整份 YAML + fsync + reload。
   写失败（ok:false）显示在本页顶部一行 12px danger 文本，不写主窗口状态栏。 */
Item {
    id: page

    objectName: "settingsFuncTab"
    implicitHeight: col.implicitHeight
    width: parent ? parent.width : 0

    /* ---- 后端状态 ---- */
    readonly property var st: (typeof api !== "undefined" && api.state) ? api.state : ({})

    /* ---- 页内状态（写入失败的错误行） ---- */
    property string errorText: ""

    /* ---- 开关的本地副本（初值来自 api.state，写入后按返回结果刷新） ---- */
    property bool func1On: true
    property bool func2On: true
    property bool func3On: true
    property bool mangaOn: true
    property bool gameOn: true
    property bool queueFunc1On: false
    property bool queueFunc2On: true

    /* ---- 推理设备 ---- */
    property var deviceList: []
    property string deviceValue: "cpu"

    /* ---- 相似度滑杆（70~95，提交时 /100） ---- */
    property int simValue: 85

    /* 探针用计数（守门测试与 GUI 探针核对控件数量） */
    readonly property int switchCount: 7
    readonly property int numberFieldCount: 9

    readonly property string deviceHintText: page.deviceHint(page.deviceValue)

    function callAction(name, payload) {
        if (typeof api === "undefined")
            return null
        return api.call(name, payload || {})
    }

    function setError(text) {
        page.errorText = String(text || "")
    }

    function submitResult(res) {
        if (!res || !res.ok) {
            page.setError((res && res.error) || "保存失败")
            return false
        }
        page.setError("")
        return true
    }

    /* 读取 OCR 子配置（settings.js:14-18 的同款兜底） */
    function ocrNum(sub, key, dft) {
        var sec = (page.st.ocr && page.st.ocr[sub]) ? page.st.ocr[sub] : ({})
        var v = sec[key]
        return (v !== undefined && v !== null) ? Number(v) : dft
    }

    function deviceHint(value) {
        return String(value) === "cpu"
            ? "当前使用 CPU 推理；有可用 NVIDIA 显卡时可切到 GPU 提速。"
            : "已选择 GPU 推理，大区域识别更快。"
    }

    function indexOfDevice(value) {
        var want = String(value || "")
        for (var i = 0; i < page.deviceList.length; i++) {
            if (String(page.deviceList[i].value) === want)
                return i
        }
        return 0
    }

    /* 开关 / 下拉每次按 state 重算；数值输入框只在初始化时写一次
       （否则用户正在输入的数字会被 stateChanged 抢着改掉） */
    function syncToggles() {
        var e = page.st.enabled || ({})
        page.func1On = e.func1 !== false
        page.func2On = e.func2 !== false
        page.func3On = e.func3 !== false
        page.mangaOn = e.manga !== false
        page.gameOn = e.game !== false

        var q = page.st.queueModes || ({})
        page.queueFunc1On = q.func1 === true
        /* web 是 q.func2 !== false（默认排队），照它的默认语义 */
        page.queueFunc2On = q.func2 !== false

        var oc = page.st.ocr || ({})
        var raw = oc.devices || []
        var out = []
        for (var i = 0; i < raw.length; i++) {
            var d = raw[i]
            out.push({ value: String(d.value || ""), label: String(d.label || d.value || "") })
        }
        if (!out.length)
            out.push({ value: "cpu", label: "CPU（处理器）" })
        page.deviceList = out
        page.deviceValue = String(oc.device || "cpu")
        deviceCombo.currentIndex = page.indexOfDevice(page.deviceValue)
    }

    function loadState() {
        page.syncToggles()
        cooldownRow.text = String(page.ocrNum("func3", "repeat_cooldown", 3.0))
        f3FramesRow.text = String(page.ocrNum("func3", "stable_frames", 2))
        f3ShortRow.text = String(page.ocrNum("func3", "short_text_max_len", 2))
        mangaIntervalRow.text = String(page.ocrNum("manga_mode", "scan_interval", 0.4))
        mangaFramesRow.text = String(page.ocrNum("manga_mode", "stable_frames", 2))
        mangaHistoryRow.text = String(page.ocrNum("manga_mode", "history_size", 6))
        gameIntervalRow.text = String(page.ocrNum("game_mode", "scan_interval", 0.3))
        gameFramesRow.text = String(page.ocrNum("game_mode", "stable_frames", 2))
        gameHistoryRow.text = String(page.ocrNum("game_mode", "history_size", 5))
        page.simValue = Math.round(page.ocrNum("func3", "similarity_threshold", 0.85) * 100)
    }

    /* ---- 功能开关：立即写配置（settings.js:214-226） ---- */
    function setMode(mode, on, row) {
        var res = page.callAction("set_mode_enabled", { mode: mode, enabled: !!on })
        if (!page.submitResult(res)) {
            /* 写失败：把开关拨回 state 里的真实值 */
            page.syncToggles()
            if (row)
                row.setOn(page[mode + "On"])
            return
        }
        page[mode + "On"] = !!on
    }

    /* ---- 队列模式：tts.<mode>_queue_mode ---- */
    function setQueueMode(mode, on, row) {
        var res = page.callAction("set_config", {
            section: "tts", key: mode + "_queue_mode", value: !!on
        })
        if (!page.submitResult(res)) {
            page.syncToggles()
            if (row)
                row.setOn(page["queue" + (mode === "func1" ? "Func1" : "Func2") + "On"])
            return
        }
        page["queue" + (mode === "func1" ? "Func1" : "Func2") + "On"] = !!on
    }

    /* ---- OCR 数值：300 ms 防抖后 set_config_nested ---- */
    function submitNested(sub, key, raw, isInt) {
        var text = String(raw).trim()
        if (text === "")
            return
        var value = isInt ? parseInt(text, 10) : Number(text)
        if (isNaN(value) || !isFinite(value))
            return
        var res = page.callAction("set_config_nested", {
            section: "ocr", sub: sub, key: key, value: value
        })
        page.submitResult(res)
    }

    /* ---- 相似度阈值：滑杆 70~95 → 0.70~0.95 ---- */
    function submitSimilarity() {
        var value = Math.round(page.simValue) / 100
        var res = page.callAction("set_config_nested", {
            section: "ocr", sub: "func3", key: "similarity_threshold", value: value
        })
        page.submitResult(res)
    }

    function setDevice(value) {
        var res = page.callAction("set_config", {
            section: "ocr", key: "device", value: String(value || "")
        })
        if (!page.submitResult(res)) {
            page.syncToggles()
            return
        }
        page.deviceValue = String(value || "")
    }

    Component.onCompleted: page.loadState()

    /* state 变化（enabled-changed / ocr-devices / 写入后的 config-current）→ 刷新开关 */
    Connections {
        target: (typeof api !== "undefined") ? api : null
        function onStateChanged() { page.syncToggles() }
    }

    Column {
        id: col
        width: parent.width
        spacing: 18

        /* ---- 写失败提示（只有失败时才占据空间） ---- */
        Text {
            visible: page.errorText !== ""
            width: col.width
            text: page.errorText
            font.family: Theme.fontText
            font.pixelSize: 12
            color: Theme.danger
            wrapMode: Text.Wrap
        }

        /* ================= 卡 1：功能开关 ================= */
        Rectangle {
            width: col.width
            implicitHeight: body1.implicitHeight + 36
            radius: Theme.rCard
            color: Theme.cardFill
            border.width: 1
            border.color: Theme.cardStroke

            ColumnLayout {
                id: body1
                x: 18
                y: 18
                width: parent.width - 36
                spacing: 8

                Row {
                    spacing: 7

                    Text {
                        anchors.verticalCenter: parent.verticalCenter
                        text: "\uE7E8"
                        font.family: Theme.fontIcons
                        font.pixelSize: 14
                        color: Theme.accent
                    }

                    Text {
                        anchors.verticalCenter: parent.verticalCenter
                        text: "功能开关"
                        font.family: Theme.fontText
                        font.pixelSize: 13
                        font.weight: Font.DemiBold
                        color: Theme.textSecondary
                    }
                }

                SettingSwitch {
                    id: func1Row
                    Layout.fillWidth: true
                    Layout.topMargin: 4
                    label: "功能1 · 框选朗读"
                    checked: page.func1On
                    onToggled: function (next) { page.setMode("func1", next, func1Row) }
                }

                SettingSwitch {
                    id: func2Row
                    Layout.fillWidth: true
                    label: "功能2 · 固定区域朗读"
                    checked: page.func2On
                    onToggled: function (next) { page.setMode("func2", next, func2Row) }
                }

                SettingSwitch {
                    id: func3Row
                    Layout.fillWidth: true
                    label: "功能3 · 实时扫描朗读"
                    checked: page.func3On
                    onToggled: function (next) { page.setMode("func3", next, func3Row) }
                }

                SettingSwitch {
                    id: mangaRow
                    Layout.fillWidth: true
                    label: "漫画模式"
                    checked: page.mangaOn
                    onToggled: function (next) { page.setMode("manga", next, mangaRow) }
                }

                SettingSwitch {
                    id: gameRow
                    Layout.fillWidth: true
                    label: "游戏模式"
                    checked: page.gameOn
                    onToggled: function (next) { page.setMode("game", next, gameRow) }
                }
            }
        }

        /* ================= 卡 2：队列模式 ================= */
        Rectangle {
            width: col.width
            implicitHeight: body2.implicitHeight + 36
            radius: Theme.rCard
            color: Theme.cardFill
            border.width: 1
            border.color: Theme.cardStroke

            ColumnLayout {
                id: body2
                x: 18
                y: 18
                width: parent.width - 36
                spacing: 8

                Row {
                    spacing: 7

                    Text {
                        anchors.verticalCenter: parent.verticalCenter
                        text: "\uE8AB"
                        font.family: Theme.fontIcons
                        font.pixelSize: 14
                        color: Theme.accent
                    }

                    Text {
                        anchors.verticalCenter: parent.verticalCenter
                        text: "队列模式"
                        font.family: Theme.fontText
                        font.pixelSize: 13
                        font.weight: Font.DemiBold
                        color: Theme.textSecondary
                    }

                    InfoTip {
                        anchors.verticalCenter: parent.verticalCenter
                        text: "关闭队列模式后，新的朗读请求会立即打断当前正在进行的朗读\n功能3 / 漫画 / 游戏模式始终使用队列模式（不打断）"
                    }
                }

                SettingSwitch {
                    id: queue1Row
                    Layout.fillWidth: true
                    Layout.topMargin: 4
                    label: "功能1 启用队列模式"
                    checked: page.queueFunc1On
                    onToggled: function (next) { page.setQueueMode("func1", next, queue1Row) }
                }

                SettingSwitch {
                    id: queue2Row
                    Layout.fillWidth: true
                    label: "功能2 启用队列模式"
                    checked: page.queueFunc2On
                    onToggled: function (next) { page.setQueueMode("func2", next, queue2Row) }
                }
            }
        }

        /* ================= 卡 3：去重设置 ================= */
        Rectangle {
            width: col.width
            implicitHeight: body3.implicitHeight + 36
            radius: Theme.rCard
            color: Theme.cardFill
            border.width: 1
            border.color: Theme.cardStroke

            ColumnLayout {
                id: body3
                x: 18
                y: 18
                width: parent.width - 36
                spacing: 8

                Row {
                    spacing: 7

                    Text {
                        anchors.verticalCenter: parent.verticalCenter
                        text: "\uE895"
                        font.family: Theme.fontIcons
                        font.pixelSize: 14
                        color: Theme.accent
                    }

                    Text {
                        anchors.verticalCenter: parent.verticalCenter
                        text: "去重设置（仅功能3）"
                        font.family: Theme.fontText
                        font.pixelSize: 13
                        font.weight: Font.DemiBold
                        color: Theme.textSecondary
                    }

                    InfoTip {
                        anchors.verticalCenter: parent.verticalCenter
                        text: "功能1 / 功能2 为手动触发的一次性朗读，不走去重，点击即朗读"
                    }
                }

                SettingNumber {
                    id: cooldownRow
                    Layout.fillWidth: true
                    Layout.topMargin: 4
                    label: "功能3 冷却时间（秒）"
                    validator: DoubleValidator { bottom: 0; top: 3600 }
                    onEdited: cooldownTimer.restart()
                }
            }
        }

        /* ================= 卡 4：功能3 相似度检测 ================= */
        Rectangle {
            width: col.width
            implicitHeight: body4.implicitHeight + 36
            radius: Theme.rCard
            color: Theme.cardFill
            border.width: 1
            border.color: Theme.cardStroke

            ColumnLayout {
                id: body4
                x: 18
                y: 18
                width: parent.width - 36
                spacing: 8

                Row {
                    spacing: 7

                    Text {
                        anchors.verticalCenter: parent.verticalCenter
                        text: "\uE9D9"
                        font.family: Theme.fontIcons
                        font.pixelSize: 14
                        color: Theme.accent
                    }

                    Text {
                        anchors.verticalCenter: parent.verticalCenter
                        text: "功能3 相似度检测"
                        font.family: Theme.fontText
                        font.pixelSize: 13
                        font.weight: Font.DemiBold
                        color: Theme.textSecondary
                    }

                    InfoTip {
                        anchors.verticalCenter: parent.verticalCenter
                        text: "相似度阈值只对 11 字以上的文本生效；10 字以内固定按 0.75 判定，不受此滑块影响"
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    Layout.topMargin: 4
                    spacing: 14

                    Text {
                        Layout.preferredWidth: 210
                        text: "相似度阈值"
                        font.family: Theme.fontText
                        font.pixelSize: 13
                        font.weight: Font.DemiBold
                        color: Theme.textSecondary
                    }

                    AppSlider {
                        id: simSlider
                        objectName: "funcSimSlider"
                        Layout.fillWidth: true
                        glyph: "\uE9E9"
                        valueFormatter: function(v) { return (v / 100).toFixed(2) }
                        from: 70
                        to: 95
                        stepSize: 1
                        value: page.simValue
                        onMoved: {
                            page.simValue = Math.round(value)
                            simTimer.restart()
                        }
                    }
                }

                SettingNumber {
                    id: f3FramesRow
                    Layout.fillWidth: true
                    label: "确认帧数（1-10）"
                    validator: IntValidator { bottom: 1; top: 10 }
                    onEdited: f3FramesTimer.restart()
                }

                SettingNumber {
                    id: f3ShortRow
                    Layout.fillWidth: true
                    label: "短句即读字数阈值（0-10）"
                    validator: IntValidator { bottom: 0; top: 10 }
                    onEdited: f3ShortTimer.restart()
                }
            }
        }

        /* ================= 卡 5：漫画模式设置 ================= */
        Rectangle {
            width: col.width
            implicitHeight: body5.implicitHeight + 36
            radius: Theme.rCard
            color: Theme.cardFill
            border.width: 1
            border.color: Theme.cardStroke

            ColumnLayout {
                id: body5
                x: 18
                y: 18
                width: parent.width - 36
                spacing: 8

                Row {
                    spacing: 7

                    Text {
                        anchors.verticalCenter: parent.verticalCenter
                        text: "\uE82D"
                        font.family: Theme.fontIcons
                        font.pixelSize: 14
                        color: Theme.accent
                    }

                    Text {
                        anchors.verticalCenter: parent.verticalCenter
                        text: "漫画模式设置"
                        font.family: Theme.fontText
                        font.pixelSize: 13
                        font.weight: Font.DemiBold
                        color: Theme.textSecondary
                    }

                    InfoTip {
                        anchors.verticalCenter: parent.verticalCenter
                        text: "手动下滑页面时，只朗读最新出现的新增文字（滚动中间态会被过滤）"
                    }
                }

                SettingNumber {
                    id: mangaIntervalRow
                    Layout.fillWidth: true
                    Layout.topMargin: 4
                    label: "扫描间隔（秒）"
                    validator: DoubleValidator { bottom: 0.05; top: 60 }
                    onEdited: mangaIntervalTimer.restart()
                }

                SettingNumber {
                    id: mangaFramesRow
                    Layout.fillWidth: true
                    label: "确认帧数（1-10）"
                    validator: IntValidator { bottom: 1; top: 10 }
                    onEdited: mangaFramesTimer.restart()
                }

                SettingNumber {
                    id: mangaHistoryRow
                    Layout.fillWidth: true
                    label: "历史记录数量（1-20）"
                    validator: IntValidator { bottom: 1; top: 20 }
                    onEdited: mangaHistoryTimer.restart()
                }
            }
        }

        /* ================= 卡 6：游戏模式设置 ================= */
        Rectangle {
            width: col.width
            implicitHeight: body6.implicitHeight + 36
            radius: Theme.rCard
            color: Theme.cardFill
            border.width: 1
            border.color: Theme.cardStroke

            ColumnLayout {
                id: body6
                x: 18
                y: 18
                width: parent.width - 36
                spacing: 8

                Row {
                    spacing: 7

                    Text {
                        anchors.verticalCenter: parent.verticalCenter
                        text: "\uE7FC"
                        font.family: Theme.fontIcons
                        font.pixelSize: 14
                        color: Theme.accent
                    }

                    Text {
                        anchors.verticalCenter: parent.verticalCenter
                        text: "游戏模式设置"
                        font.family: Theme.fontText
                        font.pixelSize: 13
                        font.weight: Font.DemiBold
                        color: Theme.textSecondary
                    }

                    InfoTip {
                        anchors.verticalCenter: parent.verticalCenter
                        text: "等待打字机式文字输出结束后再朗读整句，避免读一半"
                    }
                }

                SettingNumber {
                    id: gameIntervalRow
                    Layout.fillWidth: true
                    Layout.topMargin: 4
                    label: "扫描间隔（秒）"
                    validator: DoubleValidator { bottom: 0.05; top: 60 }
                    onEdited: gameIntervalTimer.restart()
                }

                SettingNumber {
                    id: gameFramesRow
                    Layout.fillWidth: true
                    label: "确认帧数（1-10）"
                    validator: IntValidator { bottom: 1; top: 10 }
                    onEdited: gameFramesTimer.restart()
                }

                SettingNumber {
                    id: gameHistoryRow
                    Layout.fillWidth: true
                    label: "历史记录数量（1-20）"
                    validator: IntValidator { bottom: 1; top: 20 }
                    onEdited: gameHistoryTimer.restart()
                }
            }
        }

        /* ================= 卡 7：推理设备 ================= */
        Rectangle {
            width: col.width
            implicitHeight: body7.implicitHeight + 36
            radius: Theme.rCard
            color: Theme.cardFill
            border.width: 1
            border.color: Theme.cardStroke

            ColumnLayout {
                id: body7
                x: 18
                y: 18
                width: parent.width - 36
                spacing: 8

                Row {
                    spacing: 7

                    Text {
                        anchors.verticalCenter: parent.verticalCenter
                        text: "\uE945"
                        font.family: Theme.fontIcons
                        font.pixelSize: 14
                        color: Theme.accent
                    }

                    Text {
                        anchors.verticalCenter: parent.verticalCenter
                        text: "推理设备"
                        font.family: Theme.fontText
                        font.pixelSize: 13
                        font.weight: Font.DemiBold
                        color: Theme.textSecondary
                    }

                    InfoTip {
                        anchors.verticalCenter: parent.verticalCenter
                        text: "选择文字识别（OCR）使用的计算设备：CPU 兼容性最好，GPU 在大区域识别时更快\n"
                              + page.deviceHintText
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    Layout.topMargin: 4
                    spacing: 14

                    Text {
                        Layout.preferredWidth: 210
                        text: "计算设备"
                        font.family: Theme.fontText
                        font.pixelSize: 13
                        font.weight: Font.DemiBold
                        color: Theme.textSecondary
                    }

                    ComboBox {
                        id: deviceCombo
                        Layout.preferredWidth: 240
                        model: page.deviceList
                        textRole: "label"
                        font.family: Theme.fontText
                        font.pixelSize: 13
                        onActivated: function (index) {
                            var item = page.deviceList[index]
                            if (!item)
                                return
                            page.setDevice(item.value)
                        }
                    }

                    Item {
                        Layout.fillWidth: true
                    }
                }
            }
        }
    }

    /* ================= 300 ms 防抖 Timer（每项一个，restart() 即合并连发） ================= */
    Timer {
        id: cooldownTimer
        interval: 300
        onTriggered: page.submitNested("func3", "repeat_cooldown", cooldownRow.text, false)
    }

    Timer {
        id: simTimer
        interval: 300
        onTriggered: page.submitSimilarity()
    }

    Timer {
        id: f3FramesTimer
        interval: 300
        onTriggered: page.submitNested("func3", "stable_frames", f3FramesRow.text, true)
    }

    Timer {
        id: f3ShortTimer
        interval: 300
        onTriggered: page.submitNested("func3", "short_text_max_len", f3ShortRow.text, true)
    }

    Timer {
        id: mangaIntervalTimer
        interval: 300
        onTriggered: page.submitNested("manga_mode", "scan_interval", mangaIntervalRow.text, false)
    }

    Timer {
        id: mangaFramesTimer
        interval: 300
        onTriggered: page.submitNested("manga_mode", "stable_frames", mangaFramesRow.text, true)
    }

    Timer {
        id: mangaHistoryTimer
        interval: 300
        onTriggered: page.submitNested("manga_mode", "history_size", mangaHistoryRow.text, true)
    }

    Timer {
        id: gameIntervalTimer
        interval: 300
        onTriggered: page.submitNested("game_mode", "scan_interval", gameIntervalRow.text, false)
    }

    Timer {
        id: gameFramesTimer
        interval: 300
        onTriggered: page.submitNested("game_mode", "stable_frames", gameFramesRow.text, true)
    }

    Timer {
        id: gameHistoryTimer
        interval: 300
        onTriggered: page.submitNested("game_mode", "history_size", gameHistoryRow.text, true)
    }
}
