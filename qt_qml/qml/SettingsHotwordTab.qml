import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "."

/* 设置 · 个人词库页签：信息架构照搬 qt_web/web/js/pages/settings.js:1140-1267。
    两张卡：正式词表 / 候选词（待确认）。

    读写协议（controllers/app_actions.py:468-596）：
    - 读取：`hotwords` 动作 → {ok, hotwords[], candidates[], threshold, fuzzy}；
    - 保存：`hotwords_save` {hotwords: [...]} —— 整表替换，后端去空行/去重；
    - 导入：`hotwords_add` {text} —— 按「错=对 / 错->对 / 单词」并入现有词表；
    - 导出：`hotwords_export` {} → {ok, path}（走 host.save_text_file 原生另存为）；
    - 候选确认 / 拒绝：`hotwords_accept` / `hotwords_dismiss`，参数 rights: [正确写法]。

    为什么两个动作（save / add）都要保留：
    web 的「保存词表」= 用文本域内容整体替换；「导入」= 把文本域内容并入现有词表。
    两者的去重语义不同（save 会删掉用户删掉的行），不能合并成一个动作。

    与 web 一致的取舍：候选区每条一个「加入 / 忽略」，不做二次确认。
    dismiss 会记进候选文件（models/asr/hotword_candidates.json 的 dismissed），
    误点后不会自动复活，需要在文件里手工删除——所以文案里把「忽略」写成常驻小按钮，
    不放在悬停才出现的菜单里。

    刷新时机：本页在 ThemePage.qml 里常驻实例化（visible 切换），
    因此用 onVisibleChanged 触发读取；api.state 里没有词表字段，
    `hotwords` 是唯一数据来源。 */
Item {
    id: page

    objectName: "settingsHotwordTab"
    implicitHeight: col.implicitHeight
    width: parent ? parent.width : 0

    /* 探针用：PySide6 读不出 QQuickTextEdit 的枚举属性，这里转成 int 暴露 */
    readonly property int listVerticalAlignment: listArea.verticalAlignment

    /* ---- 页内状态 ---- */
    property string hotwordText: ""          // 正式词表（每行一条），与文本域同步
    property var candidateList: []           // 候选池（后端已按权重降序）
    property int totalCount: 0               // 服务端正式词表条数（web 的「共 N 条」）
    property string statusText: ""
    property string statusKind: ""           // "" | "ok" | "err"
    property bool busy: false                // 导出会弹原生对话框，期间禁用按钮
    property bool dirty: false               // 文本域有未保存编辑（stateChanged 刷新时不覆盖）
    property bool _stateRefreshing: false    // 防止 refresh 触发的 stateChanged 递归调用

    readonly property int candidateCount: page.candidateList.length

    function callAction(name, payload) {
        if (typeof api === "undefined")
            return null
        return api.call(name, payload || {})
    }

    function setStatus(text, kind) {
        page.statusText = String(text || "")
        page.statusKind = String(kind || "")
    }

    /* 文本域 → 词表数组（与 settings.js:1243-1245 同一套清洗：trim + 丢空行） */
    function words() {
        var out = []
        var lines = String(page.hotwordText || "").split("\n")
        for (var i = 0; i < lines.length; i++) {
            var w = lines[i].trim()
            if (w !== "")
                out.push(w)
        }
        return out
    }

    /* 用后端返回的完整 payload 刷新页面（词表 + 候选 + 计数） */
    function applyPayload(res) {
        if (!res || !res.ok)
            return
        page.hotwordText = (res.hotwords || []).join("\n")
        /* TextArea 的 text 绑定一旦被用户输入打断就不会再跟着属性走，
           所以这里显式回写一次（web 也是直接改 textarea.value）。
           光标归零：否则长词表的 TextArea 会跟着旧光标滚到中间，一打开看不到开头。 */
        listArea.text = page.hotwordText
        listArea.cursorPosition = 0
        /* TextArea 自己不做滚动（外面包了一层 Flickable 控制滚动），
           长词表刷新后回到顶部，一打开看到开头而不是跟着旧光标滚到中间。 */
        listFlick.contentY = 0
        page.candidateList = res.candidates || []
        page.totalCount = (res.hotwords || []).length
        page.dirty = false
    }

    function refresh() {
        var res = page.callAction("hotwords", {})
        if (!res || !res.ok) {
            page.setStatus(((res && res.error) || "读取词库失败"), "err")
            return
        }
        page.setStatus("", "")
        page.applyPayload(res)
    }

    function saveWords() {
        var res = page.callAction("hotwords_save", { hotwords: page.words() })
        if (!res || !res.ok) {
            page.setStatus(((res && res.error) || "保存失败"), "err")
            return
        }
        page.setStatus(String(res.message || "已保存"), "ok")
        page.applyPayload(res)
    }

    function importWords() {
        var res = page.callAction("hotwords_add", { text: String(page.hotwordText || "") })
        if (!res || !res.ok) {
            page.setStatus(((res && res.error) || "导入失败"), "err")
            return
        }
        page.setStatus(String(res.message || "已导入"), "ok")
        page.applyPayload(res)
    }

    function exportWords() {
        if (page.busy)
            return
        page.busy = true
        var res = page.callAction("hotwords_export", {})
        page.busy = false
        if (!res || !res.ok) {
            page.setStatus(((res && res.error) || "导出失败"), "err")
            return
        }
        page.setStatus("已导出到 " + String(res.path || ""), "ok")
    }

    function acceptCandidate(right) {
        var word = String(right || "")
        if (word === "")
            return
        var res = page.callAction("hotwords_accept", { rights: [word] })
        if (!res || !res.ok) {
            page.setStatus(((res && res.error) || "加入失败"), "err")
            return
        }
        page.setStatus(String(res.message || "已加入"), "ok")
        page.applyPayload(res)
    }

    function dismissCandidate(right) {
        var word = String(right || "")
        if (word === "")
            return
        var res = page.callAction("hotwords_dismiss", { rights: [word] })
        if (!res || !res.ok) {
            page.setStatus(((res && res.error) || "忽略失败"), "err")
            return
        }
        page.setStatus(String(res.message || "已忽略"), "ok")
        page.applyPayload(res)
    }

    /* 页签常驻实例化，只有切到本页才读一次（避免启动时多一次配置读取） */
    function syncFromVisible() {
        if (!page.visible || page._stateRefreshing)
            return
        page._stateRefreshing = true
        page.refresh()
        page._stateRefreshing = false
    }

    Component.onCompleted: page.syncFromVisible()
    onVisibleChanged: page.syncFromVisible()

    /* 导入配置 / 恢复默认等整份替换配置后刷新；有未保存编辑时不覆盖文本域。
       refresh() 自身会调 api.call 并触发 stateChanged，用 _stateRefreshing 防递归。 */
    Connections {
        target: (typeof api !== "undefined") ? api : null
        function onStateChanged() {
            if (!page.visible || page.dirty || page._stateRefreshing)
                return
            page._stateRefreshing = true
            page.refresh()
            page._stateRefreshing = false
        }
    }

    Column {
        id: col
        width: parent.width
        spacing: 18

        /* ---- 状态行（成功/失败都落在页内，不写主窗口状态栏） ---- */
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

        /* ================= 卡 1：正式词表 ================= */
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
                        text: "\uE82D"
                        font.family: Theme.fontIcons
                        font.pixelSize: 15
                        color: Theme.toneC
                    }

                    Text {
                        anchors.verticalCenter: parent.verticalCenter
                        text: "正式词表"
                        font.family: Theme.fontText
                        font.pixelSize: 14
                        font.weight: Font.DemiBold
                        color: Theme.textPrimary
                    }

                    InfoTip {
                        anchors.verticalCenter: parent.verticalCenter
                        text: "这些词在每次识别后自动纠错。两字词（如 TP1）建议写成「错误=正确」显式映射；三字以上才参与拼音模糊纠错\n"
                              + "每行一条。写成「错词=正确词」可强制替换，例如：音机铜=阴极铜"
                    }
                }

                /* 长词表（上百行）：自己包 Flickable 才能把滚动位置归零；
                   单用 TextArea 时程序化改写 text 后内容会停在旧光标处，
                   且 TextArea 没有可写的 contentY。
                   文字色/占位色交给 Fluent 样式（qt_qml/main.py::_palette）。 */
                Flickable {
                    id: listFlick
                    Layout.fillWidth: true
                    Layout.preferredHeight: 150
                    clip: true
                    contentWidth: width
                    contentHeight: listArea.implicitHeight
                    boundsBehavior: Flickable.StopAtBounds
                    flickableDirection: Flickable.VerticalFlick

                    TextArea {
                        id: listArea
                        objectName: "hwList"
                        width: listFlick.width
                        placeholderText: "每行一条"
                        text: page.hotwordText
                        font.family: Theme.fontText
                        font.pixelSize: 13
                        wrapMode: TextArea.Wrap
                        verticalAlignment: Text.AlignTop
                        onTextEdited: {
                            page.hotwordText = listArea.text
                            page.dirty = true
                        }
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 8

                    Btn {
                        objectName: "hwSave"
                        glyph: "\uE74E"
                        text: "保存词表"
                        tone: "primary"
                        fontSize: 12
                        onClicked: page.saveWords()
                    }

                    Btn {
                        objectName: "hwImport"
                        glyph: "\uE710"
                        text: "导入"
                        fontSize: 12
                        onClicked: page.importWords()
                    }

                    Btn {
                        objectName: "hwExport"
                        text: "导出"
                        fontSize: 12
                        enabled: !page.busy
                        onClicked: page.exportWords()
                    }

                    Item { Layout.fillWidth: true }

                    Text {
                        objectName: "hwCount"
                        Layout.alignment: Qt.AlignVCenter
                        text: "共 " + page.totalCount + " 条"
                        font.family: Theme.fontText
                        font.pixelSize: 12
                        color: Theme.textTertiary
                    }
                }
            }
        }

        /* ================= 卡 2：候选词（待确认） ================= */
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
                        text: "\uE9D9"
                        font.family: Theme.fontIcons
                        font.pixelSize: 15
                        color: Theme.toneG
                    }

                    Text {
                        anchors.verticalCenter: parent.verticalCenter
                        text: "候选词（待确认）"
                        font.family: Theme.fontText
                        font.pixelSize: 14
                        font.weight: Font.DemiBold
                        color: Theme.textPrimary
                    }

                    InfoTip {
                        anchors.verticalCenter: parent.verticalCenter
                        text: "从你修改识别结果时自动学习，确认后才会并入正式词表"
                    }
                }

                Text {
                    Layout.fillWidth: true
                    visible: page.candidateCount === 0
                    text: "暂无候选。在语音页识别后修改结果并点「保存修改」，改动会自动出现在这里。"
                    font.family: Theme.fontText
                    font.pixelSize: 12
                    color: Theme.textTertiary
                    wrapMode: Text.Wrap
                }

                Repeater {
                    model: page.candidateList

                    Rectangle {
                        Layout.fillWidth: true
                        implicitHeight: candRow.implicitHeight + 16
                        radius: Theme.rCtrl
                        color: Theme.controlFill
                        border.width: 1
                        border.color: Theme.controlStroke

                        RowLayout {
                            id: candRow
                            x: 10
                            y: 8
                            width: parent.width - 20
                            spacing: 8

                            Text {
                                Layout.fillWidth: true
                                /* wrong 为空表示候选来自词表变体挖掘（没有错误写法） */
                                text: (modelData.wrong
                                       ? String(modelData.wrong) + " → " : "")
                                      + String(modelData.right || "")
                                font.family: Theme.fontText
                                font.pixelSize: 13
                                font.weight: Font.DemiBold
                                color: Theme.textSecondary
                                elide: Text.ElideRight
                            }

                            Text {
                                visible: Number(modelData.weight || 1) > 1
                                text: "×" + Number(modelData.weight || 1)
                                font.family: Theme.fontText
                                font.pixelSize: 11
                                color: Theme.textTertiary
                            }

                            Btn {
                                glyph: "\uE73E"
                                text: "加入"
                                tone: "success"
                                fontSize: 12
                                onClicked: page.acceptCandidate(modelData.right)
                            }

                            Btn {
                                glyph: "\uE711"
                                text: "忽略"
                                fontSize: 12
                                onClicked: page.dismissCandidate(modelData.right)
                            }
                        }
                    }
                }
            }
        }
    }
}
