import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "."

/* 设置 · 翻译设置页签：信息架构照搬 qt_web/web/js/pages/settings.js:493-573。
    三张卡：翻译模型（本地/在线两个面板）/ 语言设置 / OCR 翻译集成。

    写入与动作协议（controllers/app_actions.py）：
    - 启停与增删模型：enable_local_model{id}@813 / disable_local_model{id}@836 /
      add_local_model{path,name}@858 / enable_online_model{name}@874 /
      remove_online_model{name}@889 / add_online_model@904 / test_online_model{name}@931；
    - 重新扫描：scan_model_folders{}@88（同步连扫两轮，**必须用返回值刷新下拉**：
      推送按签名去重，列表没变时收不到事件，用户点下去就是「没反应」）；
    - 打开目录：open_model_folder{kind:"translation"}@112；
    - 选文件：pick_file{filter}@428 → {ok,path}；
    - 语言与集成开关：set_config{section:"translation", key, value}@604。

    事件（页内 Connections.onEvent）：
    - model-folders-changed{models} → 重建两个下拉，保留当前选择；
    - online-test-result{ok,message,error} → 结果行 + 可复制的错误信息。

    与 web 的已知差异：新增在线模型在 web 是 modal 弹窗（settings.js:1009-1012），
    QML 侧没有 modal 基建，这里用卡内可展开的行内表单代替。 */
Item {
    id: page

    objectName: "settingsTransTab"
    implicitHeight: col.implicitHeight
    width: parent ? parent.width : 0

    /* ---- 后端状态 ---- */
    readonly property var st: (typeof api !== "undefined" && api.state) ? api.state : ({})
    readonly property var trState: st.translation || ({})
    readonly property var modelState: st.models || ({})

    /* 语言表照抄 qt_qml/qml/TranslatePage.qml:22-33（源头是
       qt_web/web/js/ui/components.js 的 LANGS + LANG_CODES；改语言列表两处都要动）。 */
    readonly property var languages: [
        { code: "auto", name: "自动检测" },
        { code: "en", name: "英语" },
        { code: "zh", name: "中文" },
        { code: "ja", name: "日语" },
        { code: "ko", name: "韩语" },
        { code: "fr", name: "法语" },
        { code: "de", name: "德语" },
        { code: "es", name: "西班牙语" },
        { code: "ru", name: "俄语" }
    ]
    readonly property var langNames: languages.map(function (l) { return l.name })
    readonly property var langCodes: languages.map(function (l) { return l.code })

    /* ---- 模型面板切换 + 列表 ---- */
    property string nav: "local"
    property var localModels: []
    property var onlineModels: []
    property int localIndex: -1
    property int onlineIndex: -1
    property bool scanBusy: false

    readonly property var localOptions: {
        if (!page.localModels.length)
            return ["（暂无本地模型）"]
        return page.localModels.map(function (m) {
            return (m.active ? "● " : "○ ") + m.name
        })
    }
    readonly property var onlineOptions: {
        if (!page.onlineModels.length)
            return ["（暂无在线模型，请点上方添加）"]
        return page.onlineModels.map(function (m) { return m.name })
    }
    readonly property string localSelectedId: {
        if (page.localIndex < 0 || page.localIndex >= page.localModels.length)
            return ""
        return String(page.localModels[page.localIndex].id || "")
    }
    readonly property string onlineSelectedName: {
        if (page.onlineIndex < 0 || page.onlineIndex >= page.onlineModels.length)
            return ""
        return String(page.onlineModels[page.onlineIndex].name || "")
    }
    readonly property bool localSelectedActive: {
        if (page.localIndex < 0 || page.localIndex >= page.localModels.length)
            return false
        return page.localModels[page.localIndex].active === true
    }
    /* 本地下拉的索引：空列表时固定 0 显示占位文案（语义上不是「选中某个模型」） */
    readonly property int localComboIndex: page.localModels.length ? page.localIndex : 0

    readonly property int localCount: page.localModels.length
    readonly property int onlineCount: page.onlineModels.length

    /* ---- 状态行 ---- */
    property string statusText: ""
    property string statusKind: ""      /* "" | "ok" | "err" */
    property string errorText: ""       /* 「复制错误信息」的来源 */

    /* ---- 语言 ---- */
    property int sourceIndex: 0
    property int targetIndex: 2
    readonly property string sourceLang: String(page.langCodes[page.sourceIndex] || "auto")
    readonly property string targetLang: String(page.langCodes[page.targetIndex] || "zh")

    /* ---- OCR 翻译集成 ---- */
    property bool func1Enabled: false
    property bool func2Enabled: false
    property bool func3Enabled: false
    property bool mangaEnabled: false
    property bool gameEnabled: false

    /* ---- 在线模型新增表单（替代 web 的 modal） ---- */
    property bool formOpen: false
    property string formPreset: ""
    property string formName: ""
    property string formUrl: ""
    property string formKey: ""
    property string formModel: ""

    /* 探针用计数（守门测试与 GUI 探针核对控件数量） */
    readonly property int switchCount: 5

    function callAction(name, payload) {
        if (typeof api === "undefined")
            return null
        return api.call(name, payload || {})
    }

    function setStatus(text, kind) {
        page.statusText = String(text || "")
        page.statusKind = String(kind || "")
    }

    function indexOfCode(code) {
        for (var i = 0; i < page.langCodes.length; i++) {
            if (String(page.langCodes[i]) === code)
                return i
        }
        return 0
    }

    /* 重建本地下拉：优先保留 keepId，否则落到当前启用的那个（web 的 selected 语义） */
    function rebuildLocal(list, keepId) {
        var raw = list || []
        var out = []
        var idx = -1
        for (var i = 0; i < raw.length; i++) {
            var x = raw[i] || ({})
            var id = String(x.id || "")
            out.push({ id: id, name: String(x.name || "未命名"), active: x.active === true })
            if (keepId && id === String(keepId))
                idx = i
        }
        if (idx < 0 && out.length) {
            idx = 0
            for (var j = 0; j < out.length; j++) {
                if (out[j].active) {
                    idx = j
                    break
                }
            }
        }
        if (!out.length)
            idx = -1
        page.localModels = out
        page.localIndex = idx
    }

    function rebuildOnline(list, keepName) {
        var raw = list || []
        var out = []
        var idx = -1
        for (var i = 0; i < raw.length; i++) {
            var x = raw[i] || ({})
            var name = String(x.name || "")
            out.push({ name: name, active: x.active === true })
            if (keepName && name === String(keepName))
                idx = i
        }
        if (idx < 0 && out.length)
            idx = 0
        page.onlineModels = out
        page.onlineIndex = idx
    }

    function syncModels() {
        page.rebuildLocal(page.modelState.local || [], page.localSelectedId)
        page.rebuildOnline(page.modelState.online || [], page.onlineSelectedName)
    }

    function syncLangs() {
        page.sourceIndex = page.indexOfCode(String(page.trState.source_lang || "auto"))
        var t = page.indexOfCode(String(page.trState.target_lang || "zh"))
        /* 目标语言不接受 auto（翻译页的「自动检测」只对源语言有意义） */
        if (page.langCodes[t] === "auto")
            t = page.indexOfCode("zh")
        page.targetIndex = t
    }

    function syncToggles() {
        page.func1Enabled = page.trState.func1_enabled === true
        page.func2Enabled = page.trState.func2_enabled === true
        page.func3Enabled = page.trState.func3_enabled === true
        page.mangaEnabled = page.trState.manga_enabled === true
        page.gameEnabled = page.trState.game_enabled === true
    }

    function syncAll() {
        page.syncModels()
        page.syncLangs()
        page.syncToggles()
    }

    /* ---- 动作 ---- */

    function doScan() {
        if (page.scanBusy)
            return
        page.scanBusy = true
        page.setStatus("正在扫描 模型/翻译/ …", "")
        var res = page.callAction("scan_model_folders", {})
        page.scanBusy = false
        if (!res || !res.ok) {
            page.setStatus(((res && res.error) || "扫描失败"), "err")
            return
        }
        var m = res.models || ({})
        var locals = m.local || []
        page.rebuildLocal(locals, page.localSelectedId)
        page.rebuildOnline(m.online || [], page.onlineSelectedName)
        if (locals.length)
            page.setStatus("扫描完成，共 " + locals.length + " 个本地模型", "ok")
        else
            page.setStatus("扫描完成，但 模型/翻译/ 里没有找到 GGUF 文件", "")
    }

    function doAddLocal() {
        var pick = page.callAction("pick_file", { filter: "GGUF 模型 (*.gguf)" })
        if (!pick || !pick.ok) {
            if (pick && String(pick.error || "") === "未选择")
                return
            page.setStatus(((pick && pick.error) || "选择文件失败"), "err")
            return
        }
        var res = page.callAction("add_local_model", { path: String(pick.path || "") })
        if (!res || !res.ok) {
            page.setStatus(((res && res.error) || "添加失败"), "err")
            return
        }
        var wantId = String(res.id || "")
        page.syncModels()
        for (var i = 0; i < page.localModels.length; i++) {
            if (page.localModels[i].id === wantId) {
                page.localIndex = i
                break
            }
        }
        page.nav = "local"
        page.setStatus("已添加「" + String(res.name || wantId) + "」", "ok")
    }

    function doDisableLocal() {
        if (!page.localSelectedId)
            return
        var res = page.callAction("disable_local_model", { id: page.localSelectedId })
        if (!res || !res.ok) {
            page.setStatus(((res && res.error) || "禁用失败"), "err")
            return
        }
        page.setStatus("已禁用本地模型", "ok")
        page.syncModels()
    }

    function doOpenFolder() {
        var res = page.callAction("open_model_folder", { kind: "translation" })
        if (!res || !res.ok)
            page.setStatus(((res && res.error) || "打开文件夹失败"), "err")
        else
            page.setStatus("已打开 模型/翻译/ 文件夹", "")
    }

    function doApply() {
        if (page.nav === "local") {
            if (!page.localSelectedId)
                return
            var lres = page.callAction("enable_local_model", { id: page.localSelectedId })
            if (!lres || !lres.ok) {
                page.setStatus(((lres && lres.error) || "启用失败"), "err")
                return
            }
            page.setStatus("已启用「" + String(lres.name || page.localSelectedId) + "」", "ok")
        } else {
            if (!page.onlineSelectedName)
                return
            var ores = page.callAction("enable_online_model", { name: page.onlineSelectedName })
            if (!ores || !ores.ok) {
                page.setStatus(((ores && ores.error) || "启用失败"), "err")
                return
            }
            page.setStatus("已启用「" + String(ores.name || page.onlineSelectedName) + "」", "ok")
        }
        page.syncModels()
    }

    function doDeleteOnline() {
        if (!page.onlineSelectedName)
            return
        var res = page.callAction("remove_online_model", { name: page.onlineSelectedName })
        if (!res || !res.ok) {
            page.setStatus(((res && res.error) || "删除失败"), "err")
            return
        }
        page.errorText = ""
        page.onlineIndex = -1
        page.setStatus("已删除在线模型", "ok")
        page.syncModels()
    }

    function doTestOnline() {
        if (!page.onlineSelectedName)
            return
        var res = page.callAction("test_online_model", { name: page.onlineSelectedName })
        if (!res || !res.ok) {
            page.setStatus(((res && res.error) || "无法开始测试"), "err")
            return
        }
        page.setStatus("正在测试连接…（结果在后台跑完再回来）", "")
    }

    function doCopyError() {
        if (!page.errorText)
            return
        var res = page.callAction("copy_text", { text: page.errorText })
        if (!res || !res.ok)
            page.setStatus(((res && res.error) || "复制失败"), "err")
        else
            page.setStatus("错误信息已复制到剪贴板", "ok")
    }

    function resetForm() {
        page.formPreset = ""
        page.formName = ""
        page.formUrl = ""
        page.formKey = ""
        page.formModel = ""
    }

    function formPayload() {
        return {
            name: String(page.formName || "").trim(),
            preset: String(page.formPreset || ""),
            base_url: String(page.formUrl || ""),
            api_key: String(page.formKey || ""),
            model: String(page.formModel || "")
        }
    }

    function doTestFormConfig() {
        var p = page.formPayload()
        if (!p.name) {
            page.setStatus("名称不能为空", "err")
            return
        }
        var res = page.callAction("test_online_config", p)
        if (!res || !res.ok) {
            page.setStatus(((res && res.error) || "无法开始测试"), "err")
            return
        }
        page.setStatus("正在测试这份配置…", "")
    }

    function doSaveOnline() {
        var p = page.formPayload()
        if (!p.name) {
            page.setStatus("名称不能为空", "err")
            return
        }
        var res = page.callAction("add_online_model", p)
        if (!res || !res.ok) {
            page.setStatus(((res && res.error) || "保存失败"), "err")
            return
        }
        var wantName = p.name
        page.formOpen = false
        page.resetForm()
        page.nav = "online"
        page.syncModels()
        for (var i = 0; i < page.onlineModels.length; i++) {
            if (page.onlineModels[i].name === wantName) {
                page.onlineIndex = i
                break
            }
        }
        page.setStatus("已保存并启用「" + wantName + "」", "ok")
    }

    function setTranslation(key, value) {
        var res = page.callAction("set_config", {
            section: "translation",
            key: key,
            value: value
        })
        if (!res || !res.ok) {
            page.setStatus(((res && res.error) || "保存失败"), "err")
            return false
        }
        page.setStatus("", "")
        return true
    }

    function setToggle(key, next, revert) {
        var res = page.callAction("set_config", {
            section: "translation",
            key: key,
            value: next
        })
        if (!res || !res.ok) {
            page.setStatus(((res && res.error) || "保存失败"), "err")
            if (revert)
                revert()
            return false
        }
        page.statusText = ""
        page.statusKind = ""
        return true
    }

    Component.onCompleted: page.syncAll()

    Connections {
        target: (typeof api !== "undefined") ? api : null

        function onStateChanged() { page.syncAll() }

        function onEvent(msg) {
            if (!msg)
                return
            if (msg.type === "model-folders-changed") {
                var m = msg.models || ({})
                page.rebuildLocal(m.local || [], page.localSelectedId)
                page.rebuildOnline(m.online || [], page.onlineSelectedName)
                return
            }
            if (msg.type === "online-test-result") {
                if (msg.ok) {
                    page.setStatus(String(msg.message || "连接成功"), "ok")
                } else {
                    var text = String(msg.error || "连接失败")
                    page.setStatus(text, "err")
                    page.errorText = text
                }
            }
        }
    }

    Column {
        id: col
        width: parent.width
        spacing: 18

        /* ---- 状态行 ---- */
        Text {
            visible: page.statusText !== ""
            width: col.width
            text: page.statusText
            font.family: Theme.fontText
            font.pixelSize: 12
            color: page.statusKind === "ok" ? Theme.success
                 : (page.statusKind === "err" ? Theme.danger : Theme.textTertiary)
            wrapMode: Text.Wrap
        }

        /* ================= 卡 1：翻译模型 ================= */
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
                spacing: 10

                Row {
                    spacing: 7

                    Text {
                        anchors.verticalCenter: parent.verticalCenter
                        text: "\uE8F4"
                        font.family: Theme.fontIcons
                        font.pixelSize: 15
                        color: Theme.toneV
                    }

                    Text {
                        anchors.verticalCenter: parent.verticalCenter
                        text: "翻译模型"
                        font.family: Theme.fontText
                        font.pixelSize: 14
                        font.weight: Font.DemiBold
                        color: Theme.textPrimary
                    }

                    InfoTip {
                        anchors.verticalCenter: parent.verticalCenter
                        text: "本地 GGUF 模型与在线翻译服务二选一，点上方按钮切换"
                    }
                }

                Item { Layout.preferredHeight: 2; implicitHeight: 2 }

                /* ---- 面板切换 + 启用按钮 ---- */
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 8

                    Btn {
                        objectName: "transNavLocal"
                        glyph: "\uE7F4"
                        text: "本地模型"
                        fontSize: 12
                        tone: page.nav === "local" ? "primary" : "default"
                        onClicked: page.nav = "local"
                    }

                    Btn {
                        objectName: "transNavOnline"
                        glyph: "\uE774"
                        text: "在线模型"
                        fontSize: 12
                        tone: page.nav === "online" ? "primary" : "default"
                        onClicked: page.nav = "online"
                    }

                    Item { Layout.fillWidth: true }

                    Btn {
                        objectName: "transApply"
                        glyph: "\uE73E"
                        text: page.nav === "local" ? "启用本地模型" : "启用在线模型"
                        tone: "success"
                        fontSize: 12
                        enabled: page.nav === "local"
                                 ? (page.localSelectedId !== "" && !page.localSelectedActive)
                                 : (page.onlineSelectedName !== "")
                        onClicked: page.doApply()
                    }
                }

                /* ---- 本地面板 ---- */
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 8
                    visible: page.nav === "local"

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 10

                        RowLayout {
                            Layout.preferredWidth: 78
                            spacing: 4

                            Text {
                                Layout.alignment: Qt.AlignVCenter
                                text: "本地模型"
                                font.family: Theme.fontText
                                font.pixelSize: 13
                                font.weight: Font.DemiBold
                                color: Theme.textSecondary
                            }

                            InfoTip {
                                Layout.alignment: Qt.AlignVCenter
                                text: "投放位置：模型/翻译/。放入 GGUF 文件后自动加入列表，选择并启用即可。"
                            }

                            Item { Layout.fillWidth: true }
                        }

                        ComboBox {
                            objectName: "transLocalCombo"
                            Layout.fillWidth: true
                            enabled: page.localModels.length > 0
                            model: page.localOptions
                            currentIndex: page.localComboIndex
                            font.family: Theme.fontText
                            font.pixelSize: 13
                            onActivated: function (index) {
                                page.localIndex = index
                                page.errorText = ""
                            }
                        }
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 8

                        Btn {
                            objectName: "transAddLocal"
                            glyph: "\uE710"
                            text: "添加模型"
                            tone: "success"
                            fontSize: 12
                            onClicked: page.doAddLocal()
                        }

                        Btn {
                            objectName: "transDisableLocal"
                            glyph: "\uE711"
                            text: "禁用"
                            tone: "warn"
                            fontSize: 12
                            enabled: page.localSelectedActive
                            onClicked: page.doDisableLocal()
                        }

                        Btn {
                            objectName: "transOpenFolder"
                            glyph: "\uE838"
                            text: "打开翻译模型文件夹"
                            fontSize: 12
                            onClicked: page.doOpenFolder()
                        }

                        Btn {
                            objectName: "transScan"
                            glyph: "\uE72C"
                            text: page.scanBusy ? "扫描中…" : "重新扫描"
                            fontSize: 12
                            enabled: !page.scanBusy
                            onClicked: page.doScan()
                        }

                        Item { Layout.fillWidth: true }
                    }
                }

                /* ---- 在线面板 ---- */
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 8
                    visible: page.nav === "online"

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 8

                        Btn {
                            objectName: "transAddOnline"
                            glyph: "\uE710"
                            text: page.formOpen ? "收起添加表单" : "添加在线模型"
                            tone: "success"
                            fontSize: 12
                            onClicked: {
                                page.formOpen = !page.formOpen
                                if (!page.formOpen)
                                    page.resetForm()
                            }
                        }

                        Item { Layout.fillWidth: true }
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 10

                        Text {
                            Layout.preferredWidth: 78
                            text: "在线模型"
                            font.family: Theme.fontText
                            font.pixelSize: 13
                            font.weight: Font.DemiBold
                            color: Theme.textSecondary
                        }

                        ComboBox {
                            objectName: "transOnlineCombo"
                            Layout.fillWidth: true
                            enabled: page.onlineModels.length > 0
                            model: page.onlineOptions
                            currentIndex: page.onlineModels.length ? page.onlineIndex : 0
                            font.family: Theme.fontText
                            font.pixelSize: 13
                            onActivated: function (index) {
                                page.onlineIndex = index
                                page.errorText = ""
                            }
                        }
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 8

                        Btn {
                            objectName: "transDeleteOnline"
                            glyph: "\uE74D"
                            text: "删除"
                            tone: "warn"
                            fontSize: 12
                            enabled: page.onlineSelectedName !== ""
                            onClicked: page.doDeleteOnline()
                        }

                        Btn {
                            objectName: "transTestOnline"
                            glyph: "\uE703"
                            text: "测试连接"
                            fontSize: 12
                            enabled: page.onlineSelectedName !== ""
                            onClicked: page.doTestOnline()
                        }

                        Btn {
                            objectName: "transCopyError"
                            glyph: "\uE8C8"
                            text: "复制错误信息"
                            fontSize: 12
                            enabled: page.errorText !== ""
                            onClicked: page.doCopyError()
                        }

                        Item { Layout.fillWidth: true }
                    }

                    /* ---- 行内新增表单（替代 web 的 modal） ---- */
                    Rectangle {
                        Layout.fillWidth: true
                        visible: page.formOpen
                        implicitHeight: formBody.implicitHeight + 24
                        radius: Theme.rCtrl
                        color: Theme.controlFill
                        border.width: 1
                        border.color: Theme.controlStroke

                        ColumnLayout {
                            id: formBody
                            x: 12
                            y: 12
                            width: parent.width - 24
                            spacing: 8

                            Text {
                                text: "新增在线模型"
                                font.family: Theme.fontText
                                font.pixelSize: 13
                                font.weight: Font.DemiBold
                                color: Theme.textSecondary
                            }

                            GridLayout {
                                Layout.fillWidth: true
                                columns: 2
                                columnSpacing: 10
                                rowSpacing: 8

                                Text {
                                    Layout.preferredWidth: 78
                                    text: "名称"
                                    font.family: Theme.fontText
                                    font.pixelSize: 12
                                    color: Theme.textSecondary
                                }
                                TextField {
                                    objectName: "transFormName"
                                    Layout.fillWidth: true
                                    placeholderText: "必填，用于在列表里区分"
                                    text: page.formName
                                    font.family: Theme.fontText
                                    font.pixelSize: 13
                                    onTextEdited: page.formName = text
                                }

                                Text {
                                    Layout.preferredWidth: 78
                                    text: "预设"
                                    font.family: Theme.fontText
                                    font.pixelSize: 12
                                    color: Theme.textSecondary
                                }
                                TextField {
                                    Layout.fillWidth: true
                                    placeholderText: "preset（可选，如 openai / deepl）"
                                    text: page.formPreset
                                    font.family: Theme.fontText
                                    font.pixelSize: 13
                                    onTextEdited: page.formPreset = text
                                }

                                Text {
                                    Layout.preferredWidth: 78
                                    text: "Base URL"
                                    font.family: Theme.fontText
                                    font.pixelSize: 12
                                    color: Theme.textSecondary
                                }
                                TextField {
                                    Layout.fillWidth: true
                                    placeholderText: "https://…/v1/chat/completions"
                                    text: page.formUrl
                                    font.family: Theme.fontText
                                    font.pixelSize: 13
                                    onTextEdited: page.formUrl = text
                                }

                                Text {
                                    Layout.preferredWidth: 78
                                    text: "API Key"
                                    font.family: Theme.fontText
                                    font.pixelSize: 12
                                    color: Theme.textSecondary
                                }
                                TextField {
                                    Layout.fillWidth: true
                                    echoMode: TextInput.Password
                                    placeholderText: "sk-…"
                                    text: page.formKey
                                    font.family: Theme.fontText
                                    font.pixelSize: 13
                                    onTextEdited: page.formKey = text
                                }

                                Text {
                                    Layout.preferredWidth: 78
                                    text: "模型名"
                                    font.family: Theme.fontText
                                    font.pixelSize: 12
                                    color: Theme.textSecondary
                                }
                                TextField {
                                    Layout.fillWidth: true
                                    placeholderText: "如 gpt-4o-mini / deepseek-chat"
                                    text: page.formModel
                                    font.family: Theme.fontText
                                    font.pixelSize: 13
                                    onTextEdited: page.formModel = text
                                }
                            }

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 8

                                Btn {
                                    objectName: "transFormSave"
                                    glyph: "\uE74E"
                                    text: "保存并启用"
                                    tone: "success"
                                    fontSize: 12
                                    onClicked: page.doSaveOnline()
                                }

                                Btn {
                                    objectName: "transFormTest"
                                    glyph: "\uE703"
                                    text: "测试此配置"
                                    fontSize: 12
                                    onClicked: page.doTestFormConfig()
                                }

                                Btn {
                                    objectName: "transFormCancel"
                                    text: "取消"
                                    fontSize: 12
                                    onClicked: {
                                        page.formOpen = false
                                        page.resetForm()
                                    }
                                }

                                Item { Layout.fillWidth: true }
                            }
                        }
                    }
                }

                Item { Layout.preferredHeight: 2; implicitHeight: 2 }
            }
        }

        /* ================= 卡 2：语言设置 ================= */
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
                spacing: 10

                Row {
                    spacing: 7

                    Text {
                        anchors.verticalCenter: parent.verticalCenter
                        text: "\uE774"
                        font.family: Theme.fontIcons
                        font.pixelSize: 15
                        color: Theme.toneG
                    }

                    Text {
                        anchors.verticalCenter: parent.verticalCenter
                        text: "语言设置"
                        font.family: Theme.fontText
                        font.pixelSize: 14
                        font.weight: Font.DemiBold
                        color: Theme.textPrimary
                    }

                    InfoTip {
                        anchors.verticalCenter: parent.verticalCenter
                        text: "仅用于 OCR 识别后的自动翻译（翻译页面有独立的语言选择）"
                    }
                }

                Item { Layout.preferredHeight: 2; implicitHeight: 2 }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 10

                    Text {
                        Layout.preferredWidth: 78
                        text: "源语言"
                        font.family: Theme.fontText
                        font.pixelSize: 13
                        font.weight: Font.DemiBold
                        color: Theme.textSecondary
                    }

                    ComboBox {
                        objectName: "transSourceCombo"
                        Layout.preferredWidth: 200
                        model: page.langNames
                        currentIndex: page.sourceIndex
                        font.family: Theme.fontText
                        font.pixelSize: 13
                        onActivated: function (index) {
                            page.sourceIndex = index
                            page.setTranslation("source_lang", String(page.langCodes[index] || "auto"))
                        }
                    }

                    Text {
                        Layout.preferredWidth: 60
                        text: "目标语言"
                        font.family: Theme.fontText
                        font.pixelSize: 13
                        font.weight: Font.DemiBold
                        color: Theme.textSecondary
                    }

                    ComboBox {
                        objectName: "transTargetCombo"
                        Layout.fillWidth: true
                        model: page.langNames.slice(1)
                        currentIndex: Math.max(0, page.targetIndex - 1)
                        font.family: Theme.fontText
                        font.pixelSize: 13
                        onActivated: function (index) {
                            /* 目标语言列表去掉了「自动检测」，所以真实索引 +1 */
                            page.targetIndex = index + 1
                            page.setTranslation("target_lang", String(page.langCodes[index + 1] || "zh"))
                        }
                    }
                }

                Item { Layout.preferredHeight: 2; implicitHeight: 2 }
            }
        }

        /* ================= 卡 3：OCR 翻译集成 ================= */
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
                spacing: 10

                Row {
                    spacing: 7

                    Text {
                        anchors.verticalCenter: parent.verticalCenter
                        text: "\uE71B"
                        font.family: Theme.fontIcons
                        font.pixelSize: 15
                        color: Theme.toneA
                    }

                    Text {
                        anchors.verticalCenter: parent.verticalCenter
                        text: "OCR 翻译集成"
                        font.family: Theme.fontText
                        font.pixelSize: 14
                        font.weight: Font.DemiBold
                        color: Theme.textPrimary
                    }

                    InfoTip {
                        anchors.verticalCenter: parent.verticalCenter
                        text: "设置各功能识别出的文字是否自动翻译"
                    }
                }

                Item { Layout.preferredHeight: 2; implicitHeight: 2 }

                SettingSwitch {
                    objectName: "transFunc1"
                    Layout.fillWidth: true
                    label: "功能1 启用翻译"
                    checked: page.func1Enabled
                    onToggled: function (next) {
                        var prev = page.func1Enabled
                        page.func1Enabled = next
                        page.setToggle("func1_enabled", next, function () {
                            page.func1Enabled = prev
                        })
                    }
                }

                SettingSwitch {
                    objectName: "transFunc2"
                    Layout.fillWidth: true
                    label: "功能2 启用翻译"
                    checked: page.func2Enabled
                    onToggled: function (next) {
                        var prev = page.func2Enabled
                        page.func2Enabled = next
                        page.setToggle("func2_enabled", next, function () {
                            page.func2Enabled = prev
                        })
                    }
                }

                SettingSwitch {
                    objectName: "transFunc3"
                    Layout.fillWidth: true
                    label: "功能3 启用翻译"
                    checked: page.func3Enabled
                    onToggled: function (next) {
                        var prev = page.func3Enabled
                        page.func3Enabled = next
                        page.setToggle("func3_enabled", next, function () {
                            page.func3Enabled = prev
                        })
                    }
                }

                SettingSwitch {
                    objectName: "transManga"
                    Layout.fillWidth: true
                    label: "漫画模式 启用翻译"
                    checked: page.mangaEnabled
                    onToggled: function (next) {
                        var prev = page.mangaEnabled
                        page.mangaEnabled = next
                        page.setToggle("manga_enabled", next, function () {
                            page.mangaEnabled = prev
                        })
                    }
                }

                SettingSwitch {
                    objectName: "transGame"
                    Layout.fillWidth: true
                    label: "游戏模式 启用翻译"
                    checked: page.gameEnabled
                    onToggled: function (next) {
                        var prev = page.gameEnabled
                        page.gameEnabled = next
                        page.setToggle("game_enabled", next, function () {
                            page.gameEnabled = prev
                        })
                    }
                }

                Item { Layout.preferredHeight: 2; implicitHeight: 2 }
            }
        }
    }
}
