import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "."

/* 翻译页：信息架构照搬 qt_web/web/js/pages/translate.js
   （上卡「原文」：多行输入 + 源/目标语言 + 翻译·朗读译文·清空 + 页内状态；
    下卡「译文」：只读多行，占位「翻译结果将显示在这里…」）。

   协议：translate 动作同步返回 {ok, pending}，**不带译文**；
   译文由后端翻译线程处理完，经 translate-result 事件推回（见页内 Connections）。
   页内状态文字是页面自己的 property，与 Main 窗口状态栏互不影响。 */
Item {
    id: page

    objectName: "translatePage"
    implicitHeight: col.implicitHeight
    width: parent ? parent.width : 0

    /* 探针用：PySide6 读不出 QQuickTextEdit 的枚举属性，这里转成 int 暴露 */
    readonly property int inputVerticalAlignment: input.verticalAlignment
    readonly property int outputVerticalAlignment: output.verticalAlignment

    /* 语言表照抄 qt_web/web/js/ui/components.js 的 LANGS + LANG_CODES
       （components.js:415-432，同步日期 2026-12-23；改语言列表两处都要动）。 */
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

    /* ---- 后端状态（api 未注入或快照为空时用空对象兜底） ---- */
    readonly property var st: (typeof api !== "undefined" && api.state) ? api.state : ({})
    readonly property var trState: st.translation || ({})

    /* ---- 页内状态（不写回配置，与 web 一致） ---- */
    property string outputText: ""
    property string statusText: "就绪"
    property string statusKind: ""

    function setStatus(text, kind) {
        page.statusText = text || ""
        page.statusKind = kind || ""
    }

    function callAction(name, payload) {
        if (typeof api === "undefined")
            return null
        return api.call(name, payload || {})
    }

    function indexOfCode(code) {
        var want = String(code || "")
        for (var i = 0; i < page.languages.length; i++) {
            if (page.languages[i].code === want)
                return i
        }
        return 0
    }

    /* 初始值取 api.state.translation（缺省 auto / zh） */
    function syncLangs() {
        var s = String(page.trState.source_lang || "auto")
        var t = String(page.trState.target_lang || "zh")
        srcCombo.currentIndex = page.indexOfCode(s)
        dstCombo.currentIndex = page.indexOfCode(t)
    }

    function codeAt(index, fallback) {
        var item = page.languages[index]
        return (item && item.code) ? String(item.code) : fallback
    }

    function doTranslate() {
        var text = input.text ? input.text.trim() : ""
        if (text === "") {
            page.setStatus("请先输入要翻译的文字", "err")
            return
        }
        page.setStatus("翻译中…")
        var res = page.callAction("translate", {
            text: text,
            source: page.codeAt(srcCombo.currentIndex, "auto"),
            target: page.codeAt(dstCombo.currentIndex, "zh") || "zh"
        })
        if (!res || !res.ok) {
            page.setStatus((res && res.error) || "翻译失败", "err")
            return
        }
        /* 后端把请求交给翻译工作线程，结果通过 translate-result 事件推回 */
        if (res.pending)
            return
        page.outputText = String(res.text || "")
        page.setStatus("翻译完成", "ok")
    }

    function speakOutput() {
        var text = page.outputText.trim()
        if (text === "") {
            page.setStatus("还没有译文可朗读", "err")
            return
        }
        page.callAction("speak", { text: text })
        page.setStatus("正在朗读译文", "ok")
    }

    function clearAll() {
        input.text = ""
        page.outputText = ""
        page.setStatus("就绪")
    }

    Component.onCompleted: page.syncLangs()

    /* 手动翻译结果（后端主线程轮询结果队列后推送） */
    Connections {
        target: (typeof api !== "undefined") ? api : null

        function onEvent(msg) {
            if (!msg || msg.type !== "translate-result")
                return
            if (msg.ok && msg.text) {
                page.outputText = String(msg.text)
                page.setStatus("翻译完成", "ok")
            } else {
                page.setStatus(msg.error || "翻译失败：没有返回结果", "err")
            }
        }
    }

    Column {
        id: col
        width: parent.width
        spacing: 16

        /* ---- 卡 1：原文 ---- */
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
                    text: "原文"
                    font.family: Theme.fontText
                    font.pixelSize: 14
                    font.weight: Font.DemiBold
                    color: Theme.textPrimary
                }

                TextArea {
                    id: input
                    Layout.fillWidth: true
                    Layout.preferredHeight: 120
                    placeholderText: "在此输入或粘贴要翻译的内容…"
                    /* 文字色与占位色交给 Fluent 样式（Palette.text / PlaceholderText，
                       qt_qml/main.py::_palette 已按深浅色设好），不在这里抢绑定。 */
                    font.family: Theme.fontText
                    font.pixelSize: 13
                    wrapMode: TextArea.Wrap
                    verticalAlignment: Text.AlignTop
                }

                /* 源/目标语言：web 用 grid 100px 1fr 100px 1fr */
                RowLayout {
                    Layout.fillWidth: true
                    Layout.topMargin: 2
                    spacing: 14

                    Text {
                        Layout.preferredWidth: 52
                        text: "源语言"
                        font.family: Theme.fontText
                        font.pixelSize: 13
                        font.weight: Font.DemiBold
                        color: Theme.textSecondary
                    }

                    ComboBox {
                        id: srcCombo
                        Layout.preferredWidth: 200
                        model: page.langNames
                        font.family: Theme.fontText
                        font.pixelSize: 13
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
                        id: dstCombo
                        Layout.fillWidth: true
                        model: page.langNames
                        font.family: Theme.fontText
                        font.pixelSize: 13
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    Layout.topMargin: 4
                    spacing: 8

                    Btn {
                        glyph: "\uE8C1"
                        text: "翻译"
                        tone: "primary"
                        fontSize: 13
                        onClicked: page.doTranslate()
                    }

                    Btn {
                        glyph: "\uE767"
                        text: "朗读译文"
                        tone: "success"
                        fontSize: 13
                        onClicked: page.speakOutput()
                    }

                    Btn {
                        glyph: "\uE74D"
                        text: "清空"
                        tone: "warn"
                        fontSize: 13
                        onClicked: page.clearAll()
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
            }
        }

        /* ---- 卡 2：译文（只读） ---- */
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
                spacing: 12

                Text {
                    text: "译文"
                    font.family: Theme.fontText
                    font.pixelSize: 14
                    font.weight: Font.DemiBold
                    color: Theme.textPrimary
                }

                TextArea {
                    id: output
                    Layout.fillWidth: true
                    Layout.preferredHeight: 120
                    readOnly: true
                    text: page.outputText
                    placeholderText: "翻译结果将显示在这里…"
                    font.family: Theme.fontText
                    font.pixelSize: 13
                    wrapMode: TextArea.Wrap
                    verticalAlignment: Text.AlignTop
                }
            }
        }
    }
}
