import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "."

/* 语音输入页：信息架构照搬 qt_web/web/js/pages/voice.js
   （卡 1「按住说话」→ 卡 2「识别结果」→ 卡 3「识别设置」可折叠）。

   与后端的分工（controllers/app_actions.py:438-466）：
   - asr_start / asr_stop / asr_state / asr_load_model / asr_devices 同步返回 dict；
   - 录音状态走 asr-state 事件（录音期间约 1 Hz 心跳，voice_session.snapshot() 自带
     type='asr-state'），每段识别结果走 asr-result 事件（**追加**语义）；
   - 所有设置项都写 set_config {section:'asr'}（写盘 + 刷新 state）。

   卡 1 的主按钮是 MouseArea：按下 asr_start{source:'button'}、松开/取消
   asr_stop{source:'button', session:<本次 start 的 session>}，与 web 的
   pointerdown / pointerup 语义一致（悬浮窗卡住时按住可结束旧任务并接管）。 */
Item {
    id: page

    objectName: "voicePage"
    implicitHeight: col.implicitHeight
    width: parent ? parent.width : 0

    /* 探针用：PySide6 读不出 QQuickTextEdit 的枚举属性，这里转成 int 暴露 */
    readonly property int outputAreaVerticalAlignment: outputArea.verticalAlignment

    /* ================= 常量表（voice.js:11-53，逐字照抄） ================= */

    readonly property var inputModes: [
        { value: "manual", label: "手动结束",
          text: "点一次悬浮麦克风开始持续录音；再点一次停止并统一输出文字。" },
        { value: "realtime", label: "实时分段",
          text: "每说完一段就追加文字，继续监听下一段；点击停止后暂停。" },
        { value: "auto", label: "说完自动结束",
          text: "可以连续说多句话，中途短暂停顿不结束；较长静音后整轮结束。" }
    ]

    /* 分段/整轮静音档位与标签照抄 voice.js:98-99 */
    readonly property var segmentOptions: [
        { value: 400, label: "0.4 秒" },
        { value: 600, label: "0.6 秒" },
        { value: 800, label: "0.8 秒（默认）" },
        { value: 1200, label: "1.2 秒" },
        { value: 2000, label: "2 秒" }
    ]
    readonly property var turnOptions: [
        { value: 2000, label: "2 秒" },
        { value: 3000, label: "3 秒（默认）" },
        { value: 4000, label: "4 秒" },
        { value: 5000, label: "5 秒" },
        { value: 8000, label: "8 秒" },
        { value: 10000, label: "10 秒" }
    ]

    /* 闲置退出（voice.js:18-25）：0 = 常驻不退出，固定档位，常驻放最后 */
    readonly property var idleExitOptions: [
        { value: 60, label: "1 分钟" },
        { value: 120, label: "2 分钟" },
        { value: 300, label: "5 分钟（默认）" },
        { value: 600, label: "10 分钟" },
        { value: 1800, label: "30 分钟" },
        { value: 0, label: "常驻（不退出）" }
    ]

    /* 闲置释放模型（voice.js:30-35，暖进程档，KB-PERF-017） */
    readonly property var idleReleaseOptions: [
        { value: 60, label: "1 分钟后释放（3 分钟以上推荐）" },
        { value: 120, label: "2 分钟后释放" },
        { value: 300, label: "5 分钟后释放" },
        { value: 0, label: "不释放（模型常驻内存）" }
    ]

    /* 识别引擎三档（voice.js:39-43） */
    readonly property var engineOptions: [
        { value: "sensevoice", label: "SenseVoice（推荐，自带标点）" },
        { value: "paraformer_onnx", label: "Paraformer-ONNX（省内存，无标点）" },
        { value: "funasr", label: "Paraformer-PyTorch（完整标点，占内存）" }
    ]

    /* ---- 后端状态（api 未注入时用空对象兜底） ---- */
    readonly property var st: (typeof api !== "undefined" && api.state) ? api.state : ({})
    readonly property var asrState: st.asr || ({})

    /* ================= 页内状态（探针按名字读这些属性） ================= */

    property string statusText: "就绪 · 松开自动识别"
    property string statusKind: ""
    property string outputText: ""
    property bool editing: false
    property bool busy: false
    property string phase: "idle"
    property string source: ""
    property int session: 0
    property string modelStatus: "模型尚未加载"

    /* 卡 2 的近处反馈（复制/学习结果），不写状态栏也看得见 */
    property string copyMsg: ""
    property bool copyOk: true

    /* 自动输入投递状态（asr-delivery 事件）：失败原因与引导必须让用户看见 */
    property string deliveryMsg: ""
    property bool deliveryOk: true
    property string deliveryKind: ""   /* "hint" 引导 / "ok" 成功 / "warn" 失败 */

    /* 最近一次模型原文：编辑态下不更新，供「保存修改」做 diff */
    property string lastRaw: ""

    property bool settingsOpen: true

    /* ---- 设置项的本地副本（从 state.asr 起步，用户改动后以本地为准） ---- */
    property string inputMode: "manual"
    property string backendEngine: "funasr"
    property string localModel: ""
    property string deviceName: ""
    property int segmentSilence: 800
    property int turnSilence: 3000
    property int idleExit: 300
    property int idleRelease: 0
    property bool copyToClipboard: true
    property bool autoInput: true
    property bool floatingWindow: false

    /* 麦克风下拉：首项是「跟随系统默认输入」（值空） */
    property var deviceItems: [{ name: "", label: "跟随系统默认输入" }]
    /* 识别模型下拉：[{id, name, path, available, label}] */
    property var modelItems: []

    property string engineCaption: backendEngine === "sensevoice"
        ? "SenseVoice INT8：约 230 MB，加载约 1.4 秒，自带标点与数字规整；热词与幻觉过滤照常生效。"
        : backendEngine === "paraformer_onnx"
            ? "Paraformer ONNX：约 217 MB，加载约 1.9 秒，内存从 1426 MB 降到 322 MB；「不」带标点（补标点需另加 294 MB，不划算）。"
            : "Paraformer + PyTorch：完整标点（ct-punc），但常驻 1426 MB、加载约 12 秒；仅在需要完整标点且内存充裕时使用。"

    readonly property string engineBadge: backendEngine === "sensevoice" ? "推荐"
        : backendEngine === "paraformer_onnx" ? "省内存" : "完整标点"

    readonly property string modeText: {
        for (var i = 0; i < inputModes.length; i++) {
            if (inputModes[i].value === page.inputMode)
                return inputModes[i].text
        }
        return inputModes[0].text
    }

    readonly property string deviceStatusText: deviceItems.length > 1
        ? "共 " + (deviceItems.length - 1) + " 个在线设备"
        : "未检测到在线麦克风"

    readonly property string modelPathText: {
        for (var i = 0; i < modelItems.length; i++) {
            if (modelItems[i].id === page.localModel)
                return String(modelItems[i].path || "")
        }
        return "把语音模型文件夹放进程序目录的 模型/语音/ 下，会自动识别"
    }

    /* ================= 小工具 ================= */

    function setStatus(text, kind) {
        page.statusText = text || ""
        page.statusKind = kind || ""
    }

    function callAction(name, payload) {
        if (typeof api === "undefined")
            return null
        return api.call(name, payload || {})
    }

    function indexOf(items, field, value) {
        for (var i = 0; i < items.length; i++) {
            if (String(items[i][field]) === String(value))
                return i
        }
        return -1
    }

    /* 下拉模型：ComboBox 只认显示名 + textRole，"value" 仍留在原数组里按 index 取 */
    function labels(items) {
        var out = []
        for (var i = 0; i < items.length; i++)
            out.push(String(items[i].label || ""))
        return out
    }

    /* ================= 初始化 ================= */

    function rebuildDevices(devices, selected) {
        var list = devices || []
        var items = [{ name: "", label: "跟随系统默认输入" }]
        var duplicatedNames = {}
        for (var i = 0; i < list.length; i++) {
            var n = String(list[i].name || "")
            duplicatedNames[n] = (duplicatedNames[n] || 0) + 1
        }
        for (var j = 0; j < list.length; j++) {
            var d = list[j]
            var name = String(d.name || "")
            var hostapi = String(d.hostapi || "")
            /* 同名设备（同一支麦克风走 WASAPI/WDM-KS）加 hostapi 区分 */
            var label = name + ((duplicatedNames[name] > 1 && hostapi) ? " · " + hostapi : "")
            items.push({ name: name, label: label })
        }
        page.deviceItems = items
        page.deviceName = String(selected !== undefined && selected !== null
                                 ? selected : page.deviceName)
    }

    function rebuildModels(models, selected) {
        var list = models || []
        var items = []
        for (var i = 0; i < list.length; i++) {
            var m = list[i]
            var name = String(m.name || "")
            var available = m.available !== false
            items.push({
                id: String(m.id || ""),
                name: name,
                path: String(m.path || ""),
                available: available,
                label: name + (available ? "" : "（路径失效）")
            })
        }
        page.modelItems = items
        if (selected !== undefined && selected !== null && String(selected) !== "")
            page.localModel = String(selected)
        else if (page.localModel === "" && items.length > 0)
            page.localModel = String(items[0].id || "")
    }

    function init() {
        var a = page.asrState
        var mode = String(a.input_mode || "manual")
        page.inputMode = (mode === "realtime" || mode === "auto") ? mode : "manual"

        var engine = String(a.backend_engine || "funasr")
        page.backendEngine = (engine === "sensevoice" || engine === "paraformer_onnx")
            ? engine : "funasr"

        page.localModel = String(a.local_model || "")
        page.deviceName = String(a.device_name || "")
        page.segmentSilence = int_or(a.segment_silence_ms, 800)
        page.turnSilence = int_or(a.turn_silence_ms, 3000)
        page.idleExit = int_or(a.idle_exit_seconds, 300)
        page.idleRelease = int_or(a.idle_release_seconds, 0)
        page.copyToClipboard = a.copy_to_clipboard !== false
        page.autoInput = a.auto_input !== false
        page.floatingWindow = a.floating_window === true
        page.modelStatus = String(a.model_status || "模型尚未加载")

        page.rebuildDevices(a.devices || [], page.deviceName)
        page.rebuildModels(a.models || [], page.localModel)
        page.syncCombos()
        /* 后端启动时不一定枚举过麦克风（与 web 的 900 ms 后异步刷新等价），
           列表只有占位项时补一次，别把「未检测到」当成结论。 */
        if (page.deviceItems.length <= 1)
            deviceTimer.start()
    }

    function int_or(v, fallback) {
        if (v === undefined || v === null || v === "")
            return fallback
        var n = Number(v)
        return isNaN(n) ? fallback : Math.round(n)
    }

    function syncCombos() {
        segmentCombo.currentIndex = Math.max(0, page.indexOf(page.segmentOptions,
                                                              "value", page.segmentSilence))
        turnCombo.currentIndex = Math.max(0, page.indexOf(page.turnOptions,
                                                           "value", page.turnSilence))
        idleExitCombo.currentIndex = Math.max(0, page.indexOf(page.idleExitOptions,
                                                              "value", page.idleExit))
        idleReleaseCombo.currentIndex = Math.max(0, page.indexOf(page.idleReleaseOptions,
                                                                  "value", page.idleRelease))
        engineCombo.currentIndex = Math.max(0, page.indexOf(page.engineOptions,
                                                             "value", page.backendEngine))
        deviceCombo.currentIndex = Math.max(0, page.indexOf(page.deviceItems,
                                                             "name", page.deviceName))
        modelCombo.currentIndex = Math.max(0, page.indexOf(page.modelItems,
                                                           "id", page.localModel))
        if (page.modelItems.length === 0)
            modelCombo.currentIndex = 0
    }

    Component.onCompleted: page.init()

    /* 启动后补一次麦克风枚举（不进 Component.onCompleted，避免拖慢首帧） */
    Timer {
        id: deviceTimer
        interval: 900
        repeat: false
        running: false
        onTriggered: page.refreshDevices()
    }

    /* ================= 设置项写入 ================= */

    /* 统一的 set_config 包装：失败把控件还原成旧值并报到页内状态 */
    function saveOption(key, value, revert) {
        var res = page.callAction("set_config", { section: "asr", key: key, value: value })
        if (!res || !res.ok) {
            if (revert)
                revert()
            page.setStatus((res && res.error) || "保存失败", "err")
            return false
        }
        return true
    }

    function selectMode(value) {
        if (page.busy || value === page.inputMode)
            return
        var old = page.inputMode
        page.inputMode = String(value)
        page.saveOption("input_mode", page.inputMode, function () { page.inputMode = old })
    }

    /* 开关专用：失败就把 Switch 拨回旧值（程序赋值只发 toggled，不会再触发 clicked） */
    function saveSwitch(key, value, control, prop) {
        var res = page.callAction("set_config", { section: "asr", key: key, value: value })
        if (!res || !res.ok) {
            page[prop] = !value
            control.checked = !value
            page.setStatus((res && res.error) || "保存失败", "err")
            return false
        }
        page[prop] = value
        return true
    }

    function refreshDevices() {
        var res = page.callAction("asr_devices", {})
        if (!res || !res.ok) {
            page.setStatus("麦克风列表刷新失败", "err")
            return
        }
        page.rebuildDevices(res.devices || [], res.selected)
        page.syncCombos()
        page.setStatus("麦克风列表已刷新")
    }

    function loadModel() {
        page.modelStatus = "正在加载…"
        var res = page.callAction("asr_load_model", {})
        var text = (res && (res.status || res.error)) || "加载完成"
        page.modelStatus = String(text)
        if (res && res.ok === false)
            page.setStatus(String(res.error || "加载失败"), "err")
        else
            page.setStatus(String(text), "ok")
    }

    /* 「开始所选模式」走 source:'float'（web 同款：与悬浮窗共用一套模式状态） */
    function modeStart() {
        var res = page.callAction("asr_start", { source: "float" })
        if (!res || !res.ok)
            page.setStatus((res && res.error) || "当前任务进行中", "err")
        else
            page.beginDeliveryHint()
    }

    function modeStop() {
        var res = page.callAction("asr_stop", { source: page.source, session: page.session })
        if (!res || !res.ok)
            page.setStatus((res && res.error) || "没有进行中的录音", "err")
    }

    /* ================= 卡 1：按住说话 ================= */

    property bool holdActive: false
    property var holdSession: null

    function startHold() {
        page.holdActive = true
        page.holdSession = null
        page.setStatus("正在启动录音；旧任务将被清理…")
        var res = page.callAction("asr_start", { source: "button" })
        if (!res || !res.ok) {
            page.holdActive = false
            page.setStatus((res && res.error) || "麦克风未启动，可重试", "err")
            return
        }
        page.holdSession = res.session
        page.beginDeliveryHint()
    }

    function endHold() {
        if (!page.holdActive)
            return
        page.holdActive = false
        /* 本次 start 返回的 session 优先；拿不到就退回最近一次 asr-state 的 session */
        var session = (page.holdSession !== null && page.holdSession !== undefined)
            ? page.holdSession : page.session
        page.holdSession = null
        var res = page.callAction("asr_stop", { source: "button", session: session })
        if (!res || !res.ok)
            page.setStatus("停止失败，可再次按住说话接管" + (res && res.error ? "：" + res.error : ""), "err")
    }

    /* ================= 卡 2：编辑 / 保存 / 复制 / 清空 ================= */

    function toggleEditing() {
        page.editing = !page.editing
        if (page.editing) {
            outputArea.forceActiveFocus()
            page.setStatus("编辑中 · 改完点「保存修改」学习词库")
        } else {
            page.setStatus("已锁定 · 结果框只读，可复制")
        }
    }

    function saveEdits() {
        if (!page.lastRaw) {
            page.setStatus("还没有可学习的识别结果", "err")
            return
        }
        var final = outputArea.text ? outputArea.text.trim() : ""
        if (!final || final === page.lastRaw) {
            /* 只读状态下没改过是正常情况，顺手引导去编辑 */
            page.setStatus(page.editing
                           ? "内容未修改，无需学习"
                           : "内容未修改 · 如需纠正请先点「编辑」")
            return
        }
        var res = page.callAction("hotwords_learn", { raw: page.lastRaw, final: final })
        if (!res || !res.ok) {
            page.setStatus((res && res.error) || "学习失败", "err")
            return
        }
        var pairs = res.pairs || []
        var n = pairs.length
        if (n > 0)
            page.setStatus("已提取 " + n + " 处改动，去「词库」页确认后生效", "ok")
        else
            page.setStatus("没有可学习的改动（可能只是补标点或改措辞）")
        page.lastRaw = final
    }

    function copyResult() {
        var text = outputArea.text ? outputArea.text : ""
        if (text === "") {
            page.copyMsg = "没有可复制的识别结果"
            page.copyOk = false
            page.setStatus("没有可复制的识别结果", "err")
            return
        }
        var res = page.callAction("copy_text", { text: text })
        if (res && res.ok) {
            page.copyMsg = "已复制识别结果"
            page.copyOk = true
            page.setStatus("已复制识别结果")
        } else {
            var err = (res && res.error) || "未知原因"
            page.copyMsg = "复制失败：" + err
            page.copyOk = false
            page.setStatus("复制失败：" + err, "err")
        }
    }

    function clearOutput() {
        outputArea.text = ""
        page.outputText = ""
        page.copyMsg = ""
        page.deliveryMsg = ""
        page.deliveryKind = ""
    }

    /* 开始新一轮录音时先给出可见引导：自动输入要求目标应用保持前台并已点好光标
       （cursor_input.begin() 收紧后，从本窗口开始录音时不会回退到上次外部窗口）。 */
    function beginDeliveryHint() {
        page.deliveryOk = true
        page.deliveryKind = "hint"
        page.deliveryMsg = page.autoInput
            ? "自动输入需先让目标应用在前台并点好输入光标；从本窗口开始录音时文字会保留在结果框，可复制粘贴"
            : ""
    }

    /* 自动输入结果（qt_web/cursor_input.py 的 asr-delivery 事件） */
    function applyDelivery(msg) {
        if (!msg)
            return
        var text = String(msg.text || "")
        page.deliveryOk = !!msg.ok
        page.deliveryKind = page.deliveryOk ? "ok" : "warn"
        page.deliveryMsg = text !== ""
            ? text
            : (page.deliveryOk ? "已向目标光标发送文字" : "本次未自动输入；文字已保留在结果框，可复制粘贴")
        page.setStatus(page.deliveryMsg, page.deliveryOk ? "ok" : "warn")
    }

    /* ================= 事件：asr-state / asr-result ================= */

    function applyVoiceState(msg) {
        if (!msg)
            return
        page.busy = !!msg.busy
        page.phase = String(msg.phase || "idle")
        page.source = String(msg.source || "")
        page.session = int_or(msg.session, 0)
        if (msg.model_status !== undefined && msg.model_status !== null
                && String(msg.model_status) !== "")
            page.modelStatus = String(msg.model_status)
        page.statusKind = (msg.recording && msg.source === "button") ? "ok" : ""
        /* 状态文字规则照抄 voice.js:544 */
        page.statusText = (msg.source === "float" && msg.busy)
            ? "悬浮窗任务进行中 · 按住此按钮可接管"
            : (String(msg.text || "") || "就绪 · 松开自动识别")
    }

    function appendResult(text) {
        if (text === undefined || text === null)
            return
        var piece = String(text)
        var cur = outputArea.text ? outputArea.text : ""
        var next = cur === "" ? piece : cur + "\n" + piece
        outputArea.text = next
        page.outputText = next
        /* 编辑中不能动 lastRaw，否则 diff 基准被冲掉、已改的词学不到 */
        if (!page.editing)
            page.lastRaw = piece
        if (!page.busy) {
            page.setStatus(page.editing
                           ? "识别完成 · 已追加（编辑中，保存修改仍按上次原文比对）"
                           : "识别完成")
        }
    }

    Connections {
        target: (typeof api !== "undefined") ? api : null

        function onEvent(msg) {
            if (!msg || !msg.type)
                return
            if (msg.type === "asr-state") {
                page.applyVoiceState(msg)
                return
            }
            if (msg.type === "asr-result") {
                page.appendResult(msg.text)
                return
            }
            if (msg.type === "asr-delivery") {
                page.applyDelivery(msg)
                return
            }
            if (msg.type === "asr-devices") {
                page.rebuildDevices(msg.devices || [], page.deviceName)
                page.syncCombos()
                return
            }
            if (msg.type === "model-folders-changed") {
                if (msg.asr && msg.asr.models) {
                    page.rebuildModels(msg.asr.models, msg.asr.selected)
                    page.syncCombos()
                }
            }
        }
    }

    /* ================= 界面 ================= */

    Column {
        id: col
        width: parent.width
        spacing: 16

        /* ================= 卡 1：按住说话 ================= */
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
                spacing: 10

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 14

                    /* 大按钮：MouseArea 管按下/松开（Btn 自带 pressed 会被它抢走） */
                    Rectangle {
                        id: talkBtn
                        Layout.preferredWidth: 190
                        Layout.preferredHeight: 44
                        radius: Theme.rCtrl
                        color: talkArea.pressed ? Theme.accentHover : Theme.accent
                        border.width: page.holdActive ? 2 : 0
                        border.color: Theme.accentSubtle

                        Row {
                            anchors.centerIn: parent
                            spacing: 6

                            Text {
                                anchors.verticalCenter: parent.verticalCenter
                                text: "\uE720"
                                font.family: Theme.fontIcons
                                font.pixelSize: 16
                                color: Theme.textOnAccent
                            }

                            Text {
                                anchors.verticalCenter: parent.verticalCenter
                                text: "按住说话"
                                font.family: Theme.fontText
                                font.pixelSize: 14
                                font.weight: Font.DemiBold
                                color: Theme.textOnAccent
                            }
                        }

                        MouseArea {
                            id: talkArea
                            anchors.fill: parent
                            cursorShape: Qt.PointingHandCursor
                            onPressed: page.startHold()
                            onReleased: page.endHold()
                            onCanceled: page.endHold()
                        }
                    }

                    InfoTip {
                        Layout.alignment: Qt.AlignVCenter
                        text: "悬浮麦克风卡住时，按住此按钮将结束旧任务并重新录音。"
                    }

                    Text {
                        Layout.fillWidth: true
                        text: page.statusText
                        font.family: Theme.fontText
                        font.pixelSize: 12
                        color: page.statusKind === "ok" ? Theme.success
                            : page.statusKind === "warn" ? Theme.warning
                            : page.statusKind === "err" ? Theme.danger
                            : Theme.textTertiary
                        elide: Text.ElideRight
                    }
                }
            }
        }

        /* ================= 卡 2：识别结果 ================= */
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
                        text: "识别结果"
                        font.family: Theme.fontText
                        font.pixelSize: 14
                        font.weight: Font.DemiBold
                        color: Theme.textPrimary
                    }

                    InfoTip {
                        Layout.alignment: Qt.AlignVCenter
                        text: "结果框默认只读，避免误触改字；需要纠正错误时点「编辑」"
                    }
                }

                TextArea {
                    id: outputArea
                    Layout.fillWidth: true
                    Layout.preferredHeight: 96
                    readOnly: !page.editing
                    placeholderText: "识别结果将显示在这里，只能复制…"
                    /* 文字色/占位色交给 Fluent 样式（qt_qml/main.py::_palette） */
                    font.family: Theme.fontText
                    font.pixelSize: 13
                    wrapMode: TextArea.Wrap
                    verticalAlignment: Text.AlignTop
                    onTextChanged: page.outputText = text
                }

                RowLayout {
                    Layout.fillWidth: true
                    Layout.topMargin: 2
                    spacing: 8

                    Btn {
                        glyph: page.editing ? "\uE72E" : "\uE70F"
                        text: page.editing ? "结束编辑" : "编辑"
                        tone: "warn"
                        fontSize: 12
                        onClicked: page.toggleEditing()
                    }

                    Btn {
                        glyph: "\uE74E"
                        text: "保存修改"
                        tone: "primary"
                        fontSize: 12
                        onClicked: page.saveEdits()
                    }

                    Btn {
                        glyph: "\uE8C8"
                        text: "复制结果"
                        tone: "success"
                        fontSize: 12
                        onClicked: page.copyResult()
                    }

                    Btn {
                        glyph: "\uE74D"
                        text: "清空"
                        tone: "warn"
                        fontSize: 12
                        onClicked: page.clearOutput()
                    }

                    Item {
                        Layout.fillWidth: true
                    }
                }

                /* 复制/保存的就近反馈（状态栏离得远，失败必须让用户看见） */
                Text {
                    Layout.fillWidth: true
                    visible: page.copyMsg !== ""
                    text: page.copyMsg
                    font.family: Theme.fontText
                    font.pixelSize: 12
                    color: page.copyOk ? Theme.success : Theme.warning
                    elide: Text.ElideRight
                }

                /* 自动输入投递结果（成功/失败原因都落在结果框下方） */
                Text {
                    Layout.fillWidth: true
                    visible: page.deliveryMsg !== ""
                    text: page.deliveryMsg
                    font.family: Theme.fontText
                    font.pixelSize: 12
                    color: page.deliveryKind === "ok" ? Theme.success
                        : page.deliveryKind === "warn" ? Theme.warning
                        : Theme.textSecondary
                    wrapMode: Text.Wrap
                }
            }
        }

        /* ================= 卡 3：识别设置（默认展开、可折叠） ================= */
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
                spacing: 12

                /* ---- 标题行：识别设置 / 本地离线识别 · 无快捷键 / ▾ ---- */
                Rectangle {
                    Layout.fillWidth: true
                    Layout.preferredHeight: 26
                    color: "transparent"

                    RowLayout {
                        id: settingsTitleRow
                        anchors.fill: parent
                        spacing: 4
                        z: 2

                        Text {
                            Layout.alignment: Qt.AlignVCenter
                            text: "识别设置"
                            font.family: Theme.fontText
                            font.pixelSize: 14
                            font.weight: Font.DemiBold
                            color: Theme.textPrimary
                        }

                        InfoTip {
                            objectName: "voiceSettingsTitleTip"
                            Layout.alignment: Qt.AlignVCenter
                            text: "本地离线识别 · 无快捷键"
                        }

                        Item {
                            Layout.fillWidth: true
                        }

                        Text {
                            Layout.alignment: Qt.AlignVCenter
                            text: page.settingsOpen ? "▾" : "▸"
                            font.family: Theme.fontText
                            font.pixelSize: 13
                            color: Theme.textTertiary
                        }
                    }

                    MouseArea {
                        anchors.fill: parent
                        cursorShape: Qt.PointingHandCursor
                        onClicked: page.settingsOpen = !page.settingsOpen
                    }
                }

                ColumnLayout {
                    id: settingsBody
                    Layout.fillWidth: true
                    visible: page.settingsOpen
                    spacing: 12

                    /* ---- 识别方式 ---- */
                    RowLayout {
                        spacing: 4

                        Text {
                            Layout.alignment: Qt.AlignVCenter
                            text: "识别方式"
                            font.family: Theme.fontText
                            font.pixelSize: 13
                            font.weight: Font.DemiBold
                            color: Theme.textSecondary
                        }

                        InfoTip {
                            Layout.alignment: Qt.AlignVCenter
                            text: page.modeText
                        }
                    }

                    Row {
                        spacing: 8

                        Repeater {
                            model: page.inputModes

                            delegate: Rectangle {
                                id: modeOption
                                required property var modelData

                                width: modeLabel.implicitWidth + 26
                                height: 30
                                radius: Theme.rCtrl
                                color: page.inputMode === modelData.value
                                    ? Theme.accent : Theme.controlFill
                                border.width: 1
                                border.color: page.inputMode === modelData.value
                                    ? Theme.accent : Theme.controlStroke
                                opacity: page.busy ? 0.55 : 1.0

                                Text {
                                    id: modeLabel
                                    anchors.centerIn: parent
                                    text: modelData.label
                                    font.family: Theme.fontText
                                    font.pixelSize: 13
                                    color: page.inputMode === modelData.value
                                        ? Theme.textOnAccent : Theme.textSecondary
                                }

                                MouseArea {
                                    anchors.fill: parent
                                    enabled: !page.busy
                                    cursorShape: Qt.PointingHandCursor
                                    onClicked: page.selectMode(modelData.value)
                                }
                            }
                        }
                    }

                    /* ---- 分段停顿 / 整轮结束静音 / 开始 · 停止 ---- */
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 14

                        RowLayout {
                            spacing: 8

                            RowLayout {
                                spacing: 4

                                Text {
                                    Layout.alignment: Qt.AlignVCenter
                                    text: "分段停顿"
                                    font.family: Theme.fontText
                                    font.pixelSize: 13
                                    font.weight: Font.DemiBold
                                    color: Theme.textSecondary
                                }

                                InfoTip {
                                    Layout.alignment: Qt.AlignVCenter
                                    text: "分段停顿不会结束整轮发言；自动模式先等您开口，再按整轮静音判定，15 秒未开口会暂停。"
                                }
                            }

                            ComboBox {
                                id: segmentCombo
                                Layout.preferredWidth: 132
                                enabled: !page.busy
                                model: page.labels(page.segmentOptions)
                                font.family: Theme.fontText
                                font.pixelSize: 13
                                onActivated: function (index) {
                                    var old = page.segmentSilence
                                    var oldIndex = segmentCombo.currentIndex
                                    var item = page.segmentOptions[index]
                                    page.segmentSilence = Number(item.value)
                                    page.saveOption("segment_silence_ms", page.segmentSilence,
                                                    function () {
                                                        page.segmentSilence = old
                                                        segmentCombo.currentIndex = oldIndex
                                                    })
                                }
                            }
                        }

                        RowLayout {
                            spacing: 8

                            Text {
                                text: "整轮结束静音"
                                font.family: Theme.fontText
                                font.pixelSize: 13
                                font.weight: Font.DemiBold
                                color: Theme.textSecondary
                            }

                            ComboBox {
                                id: turnCombo
                                Layout.preferredWidth: 132
                                enabled: !page.busy
                                model: page.labels(page.turnOptions)
                                font.family: Theme.fontText
                                font.pixelSize: 13
                                onActivated: function (index) {
                                    var old = page.turnSilence
                                    var oldIndex = turnCombo.currentIndex
                                    var item = page.turnOptions[index]
                                    page.turnSilence = Number(item.value)
                                    page.saveOption("turn_silence_ms", page.turnSilence,
                                                    function () {
                                                        page.turnSilence = old
                                                        turnCombo.currentIndex = oldIndex
                                                    })
                                }
                            }
                        }

                        Item {
                            Layout.fillWidth: true
                        }

                        Btn {
                            text: "开始所选模式"
                            tone: "primary"
                            fontSize: 12
                            enabled: !page.busy
                            onClicked: page.modeStart()
                        }

                        Btn {
                            text: "停止"
                            tone: "warn"
                            fontSize: 12
                            enabled: page.phase === "starting" || page.phase === "recording"
                            onClicked: page.modeStop()
                        }
                    }

                    Rectangle {
                        Layout.fillWidth: true
                        height: 1
                        color: Theme.cardStroke
                    }

                    /* ---- 模型组 ---- */
                    Text {
                        text: "模型"
                        font.family: Theme.fontText
                        font.pixelSize: 13
                        font.weight: Font.DemiBold
                        color: Theme.textSecondary
                    }

                    /* 麦克风 */
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 8

                        RowLayout {
                            Layout.preferredWidth: 74
                            spacing: 4

                            Text {
                                Layout.alignment: Qt.AlignVCenter
                                text: "麦克风"
                                font.family: Theme.fontText
                                font.pixelSize: 13
                                font.weight: Font.DemiBold
                                color: Theme.textSecondary
                            }

                            InfoTip {
                                Layout.alignment: Qt.AlignVCenter
                                text: "只列出 Windows 判定为「在线」的麦克风（与系统设置一致）；插拔设备后点「刷新」。留空则跟随 Windows 默认输入。"
                            }
                        }

                        ComboBox {
                            id: deviceCombo
                            Layout.preferredWidth: 300
                            enabled: !page.busy
                            model: page.labels(page.deviceItems)
                            font.family: Theme.fontText
                            font.pixelSize: 13
                            onActivated: function (index) {
                                var old = page.deviceName
                                var oldIndex = deviceCombo.currentIndex
                                var item = page.deviceItems[index]
                                page.deviceName = String(item.name || "")
                                page.saveOption("device_name", page.deviceName,
                                                function () {
                                                    page.deviceName = old
                                                    deviceCombo.currentIndex = oldIndex
                                                })
                            }
                        }

                        Btn {
                            text: "刷新"
                            fontSize: 12
                            onClicked: page.refreshDevices()
                        }

                        Text {
                            Layout.fillWidth: true
                            text: page.deviceStatusText
                            font.family: Theme.fontText
                            font.pixelSize: 12
                            color: Theme.textTertiary
                            elide: Text.ElideRight
                        }
                    }

                    /* 识别引擎 */
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 8

                        RowLayout {
                            Layout.preferredWidth: 74
                            spacing: 4

                            Text {
                                Layout.alignment: Qt.AlignVCenter
                                text: "识别引擎"
                                font.family: Theme.fontText
                                font.pixelSize: 13
                                font.weight: Font.DemiBold
                                color: Theme.textSecondary
                            }

                            InfoTip {
                                Layout.alignment: Qt.AlignVCenter
                                text: page.engineCaption
                            }
                        }

                        ComboBox {
                            id: engineCombo
                            Layout.preferredWidth: 300
                            model: page.labels(page.engineOptions)
                            font.family: Theme.fontText
                            font.pixelSize: 13
                            onActivated: function (index) {
                                var old = page.backendEngine
                                var oldIndex = engineCombo.currentIndex
                                var item = page.engineOptions[index]
                                page.backendEngine = String(item.value)
                                if (!page.saveOption("backend_engine", page.backendEngine,
                                                     function () {
                                                         page.backendEngine = old
                                                         engineCombo.currentIndex = oldIndex
                                                     }))
                                    return
                                page.modelStatus = "已切换引擎，下次开始时加载"
                                page.setStatus("已切换到 " + item.label.split("（")[0], "ok")
                            }
                        }

                        Text {
                            Layout.fillWidth: true
                            text: page.engineBadge
                            font.family: Theme.fontText
                            font.pixelSize: 12
                            color: Theme.textTertiary
                            elide: Text.ElideRight
                        }
                    }

                    /* 识别模型 */
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 8

                        Text {
                            Layout.preferredWidth: 74
                            text: "识别模型"
                            font.family: Theme.fontText
                            font.pixelSize: 13
                            font.weight: Font.DemiBold
                            color: Theme.textSecondary
                        }

                        ComboBox {
                            id: modelCombo
                            Layout.preferredWidth: 300
                            enabled: !page.busy && page.modelItems.length > 0
                            model: page.modelItems.length
                                ? page.labels(page.modelItems) : ["未找到语音模型"]
                            font.family: Theme.fontText
                            font.pixelSize: 13
                            onActivated: function (index) {
                                if (page.modelItems.length === 0)
                                    return
                                var old = page.localModel
                                var oldIndex = modelCombo.currentIndex
                                var item = page.modelItems[index]
                                page.localModel = String(item.id || "")
                                if (!page.saveOption("local_model", page.localModel,
                                                     function () {
                                                         page.localModel = old
                                                         modelCombo.currentIndex = oldIndex
                                                     }))
                                    return
                                page.modelStatus = "已切换，等待加载"
                            }
                        }

                        Btn {
                            text: "加载"
                            tone: "primary"
                            fontSize: 12
                            enabled: !page.busy
                            onClicked: page.loadModel()
                        }

                        Text {
                            Layout.fillWidth: true
                            text: page.modelStatus
                            font.family: Theme.fontText
                            font.pixelSize: 12
                            color: Theme.textTertiary
                            elide: Text.ElideRight
                        }
                    }

                    Text {
                        Layout.fillWidth: true
                        text: page.modelPathText
                        font.family: Theme.fontText
                        font.pixelSize: 12
                        color: Theme.textTertiary
                        wrapMode: Text.Wrap
                    }

                    /* 闲置退出 */
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 8

                        RowLayout {
                            Layout.preferredWidth: 74
                            spacing: 4

                            Text {
                                Layout.alignment: Qt.AlignVCenter
                                text: "闲置退出"
                                font.family: Theme.fontText
                                font.pixelSize: 13
                                font.weight: Font.DemiBold
                                color: Theme.textSecondary
                            }

                            InfoTip {
                                Layout.alignment: Qt.AlignVCenter
                                text: "超时后释放全部内存：闲置超时后语音进程退出以释放内存，下次识别需重新加载（约 2 秒）；选「常驻」则一直驻留到关闭程序。"
                            }
                        }

                        ComboBox {
                            id: idleExitCombo
                            Layout.preferredWidth: 300
                            model: page.labels(page.idleExitOptions)
                            font.family: Theme.fontText
                            font.pixelSize: 13
                            onActivated: function (index) {
                                var old = page.idleExit
                                var oldIndex = idleExitCombo.currentIndex
                                var item = page.idleExitOptions[index]
                                page.idleExit = Number(item.value)
                                page.saveOption("idle_exit_seconds", page.idleExit,
                                                function () {
                                                    page.idleExit = old
                                                    idleExitCombo.currentIndex = oldIndex
                                                })
                            }
                        }

                        Item {
                            Layout.fillWidth: true
                        }
                    }

                    /* 闲置释放模型 */
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 8

                        RowLayout {
                            Layout.preferredWidth: 74
                            spacing: 4

                            Text {
                                Layout.alignment: Qt.AlignVCenter
                                text: "闲置释放模型"
                                font.family: Theme.fontText
                                font.pixelSize: 13
                                font.weight: Font.DemiBold
                                color: Theme.textSecondary
                            }

                            InfoTip {
                                Layout.alignment: Qt.AlignVCenter
                                text: "进程保留，占用降到约 60 MB：闲置后先卸载模型、保留语音进程，下次识别约 1.3 秒（比进程重启快约 0.7 秒）。设得比「闲置退出」更短才有意义。"
                            }
                        }

                        ComboBox {
                            id: idleReleaseCombo
                            Layout.preferredWidth: 300
                            model: page.labels(page.idleReleaseOptions)
                            font.family: Theme.fontText
                            font.pixelSize: 13
                            onActivated: function (index) {
                                var old = page.idleRelease
                                var oldIndex = idleReleaseCombo.currentIndex
                                var item = page.idleReleaseOptions[index]
                                page.idleRelease = Number(item.value)
                                page.saveOption("idle_release_seconds", page.idleRelease,
                                                function () {
                                                    page.idleRelease = old
                                                    idleReleaseCombo.currentIndex = oldIndex
                                                })
                            }
                        }

                        Item {
                            Layout.fillWidth: true
                        }
                    }

                    Rectangle {
                        Layout.fillWidth: true
                        height: 1
                        color: Theme.cardStroke
                    }

                    /* ---- 输出与显示 ---- */
                    Text {
                        text: "输出与显示"
                        font.family: Theme.fontText
                        font.pixelSize: 13
                        font.weight: Font.DemiBold
                        color: Theme.textSecondary
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 26

                        RowLayout {
                            spacing: 8

                            Text {
                                text: "识别后复制到剪贴板"
                                font.family: Theme.fontText
                                font.pixelSize: 13
                                color: Theme.textSecondary
                            }

                            Switch {
                                id: copySwitch
                                checked: page.copyToClipboard
                                onClicked: page.saveSwitch("copy_to_clipboard", checked,
                                                           copySwitch, "copyToClipboard")
                            }
                        }

                        RowLayout {
                            spacing: 8

                            RowLayout {
                                spacing: 4

                                Text {
                                    Layout.alignment: Qt.AlignVCenter
                                    text: "识别后自动输入到光标"
                                    font.family: Theme.fontText
                                    font.pixelSize: 13
                                    color: Theme.textSecondary
                                }

                                InfoTip {
                                    Layout.alignment: Qt.AlignVCenter
                                    text: "自动输入前先在目标应用点好输入光标；识别结果不会自动回车发送。"
                                }
                            }

                            Switch {
                                id: autoInputSwitch
                                checked: page.autoInput
                                onClicked: page.saveSwitch("auto_input", checked,
                                                           autoInputSwitch, "autoInput")
                            }
                        }

                        RowLayout {
                            spacing: 8

                            Text {
                                text: "显示置顶麦克风悬浮窗"
                                font.family: Theme.fontText
                                font.pixelSize: 13
                                color: Theme.textSecondary
                            }

                            Switch {
                                id: floatingSwitch
                                checked: page.floatingWindow
                                onClicked: page.saveSwitch("floating_window", checked,
                                                           floatingSwitch, "floatingWindow")
                            }
                        }

                        Item {
                            Layout.fillWidth: true
                        }
                    }
                }
            }
        }
    }
}
