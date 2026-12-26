import QtQuick
import QtQuick.Layouts
import "."

/* 首页：五张 OCR 功能卡片，文案与 home.js 的 META / 按钮 / 徽章一致。
   状态全部来自 api.state（enabled / regions / running / hotkeys），
   点击按钮走 api.call(...)，与 Web 版共用 controllers/app_actions.py。
   间距沿用 layout.css：content-inner gap 16、section-head 负下边距（净 2px）、
   分区之间多 18px。 */
Item {
    id: page

    implicitHeight: col.implicitHeight

    /* ---- 后端状态（api 未注入或快照为空时用空对象兜底） ---- */
    readonly property var st: (typeof api !== "undefined" && api.state) ? api.state : ({})
    readonly property var enabledMap: st.enabled || ({})
    readonly property var regionsMap: st.regions || ({})
    readonly property var runningMap: st.running || ({})
    readonly property var hotkeyMap: st.hotkeys || ({})

    /* 与 web 版 DEFAULT_HOTKEYS 一致：配置里没有值时用于显示兜底 */
    readonly property var defaultHotkeys: ({
        func1_trigger: "F7",
        func2_select: "F9",
        func2_read: "F8",
        func3_toggle: "F4",
        func3_reselect: "F5",
        stop_speak: "F6"
    })

    function isEnabled(mode) {
        return enabledMap[mode] !== false
    }

    function hasRegion(mode) {
        return !!regionsMap[mode]
    }

    function isRunning(mode) {
        return !!runningMap[mode]
    }

    function hotkeyOf(key) {
        if (!key)
            return ""
        var v = hotkeyMap[key]
        if (v === undefined || v === null || v === "")
            v = defaultHotkeys[key] || ""
        return String(v).toUpperCase()
    }

    function callAction(name, payload) {
        if (typeof api === "undefined")
            return
        api.call(name, payload || {})
    }

    function trigger(mode, index) {
        if (mode === "func1") {
            if (index === 0)
                callAction("trigger_func1", {})
        } else if (mode === "func2") {
            if (index === 0)
                callAction("func2_select", {})
            else if (index === 1)
                callAction("func2_read", {})
            else if (index === 2)
                callAction("func2_clear", {})
        } else {
            if (index === 0)
                callAction("toggle_scan", { mode: mode })
            else if (index === 1)
                callAction("reselect_scan", { mode: mode })
            else if (index === 2)
                callAction("clear_scan", { mode: mode })
        }
    }

    Column {
        id: col
        width: parent.width
        spacing: 2

        SectionHead {
            width: parent.width
            title: "即时朗读"
            desc: "手动触发，识别一次读一次"
        }

        RowLayout {
            width: parent.width
            spacing: 16

            FuncCard {
                Layout.fillWidth: true
                Layout.fillHeight: true
                glyph: "\uE962"
                tone: "c"
                name: "功能1 · 框选朗读"
                desc: "框选屏幕任意区域，立即识别并朗读，每次触发都响应。"
                badge: page.isEnabled("func1") ? "待命" : "已禁用"
                hotkey: page.hotkeyOf("func1_trigger")
                actions: [
                    { text: "触发", tone: "primary", enabled: page.isEnabled("func1") }
                ]
                onActionTriggered: function (index) { page.trigger("func1", index) }
            }

            FuncCard {
                Layout.fillWidth: true
                Layout.fillHeight: true
                glyph: "\uE7A8"
                tone: "g"
                name: "功能2 · 固定区域朗读"
                desc: "先框选一个固定区域，之后随时按键读取该区域内容。"
                badge: !page.isEnabled("func2") ? "已禁用"
                    : page.hasRegion("func2") ? "已就绪"
                    : "未选区域"
                badgeReady: page.isEnabled("func2") && page.hasRegion("func2")
                hotkey: page.hotkeyOf("func2_select")
                actions: [
                    { text: "选择", tone: "success", enabled: page.isEnabled("func2") },
                    { text: "朗读", tone: "primary",
                      enabled: page.isEnabled("func2") && page.hasRegion("func2") },
                    { text: "清除", tone: "danger",
                      enabled: page.isEnabled("func2") && page.hasRegion("func2") }
                ]
                onActionTriggered: function (index) { page.trigger("func2", index) }
            }
        }

        Item {
            width: 1
            height: 18
        }

        SectionHead {
            width: parent.width
            title: "实时扫描"
            desc: "持续监控区域，出现新文字即朗读（三者互斥）"
        }

        RowLayout {
            width: parent.width
            spacing: 16

            FuncCard {
                Layout.fillWidth: true
                Layout.fillHeight: true
                glyph: "\uE8FE"
                tone: "v"
                name: "功能3 · 实时扫描朗读"
                desc: "持续监控区域内容变化，出现新文字立即朗读。"
                badge: !page.isEnabled("func3") ? "已禁用"
                    : page.isRunning("func3") ? "运行中"
                    : "已停止"
                badgeRun: page.isEnabled("func3") && page.isRunning("func3")
                hotkey: page.hotkeyOf("func3_toggle")
                actions: [
                    { text: page.isRunning("func3") ? "暂停" : "启动",
                      tone: page.isRunning("func3") ? "warn" : "success",
                      enabled: page.isEnabled("func3") },
                    { text: "重选", tone: "primary",
                      enabled: page.isEnabled("func3")
                          && (page.isRunning("func3") || page.hasRegion("func3")) },
                    { text: "清除", tone: "danger",
                      enabled: page.isEnabled("func3")
                          && (page.isRunning("func3") || page.hasRegion("func3")) }
                ]
                onActionTriggered: function (index) { page.trigger("func3", index) }
            }

            FuncCard {
                Layout.fillWidth: true
                Layout.fillHeight: true
                glyph: "\uE8BD"
                tone: "a"
                name: "漫画实时识别"
                desc: "框选区域实时识别，只显示最新出现的对话文字。"
                badge: !page.isEnabled("manga") ? "已禁用"
                    : page.isRunning("manga") ? "运行中"
                    : "已停止"
                badgeRun: page.isEnabled("manga") && page.isRunning("manga")
                actions: [
                    { text: page.isRunning("manga") ? "暂停" : "启动",
                      tone: page.isRunning("manga") ? "warn" : "success",
                      enabled: page.isEnabled("manga") },
                    { text: "重选", tone: "primary",
                      enabled: page.isEnabled("manga")
                          && (page.isRunning("manga") || page.hasRegion("manga")) },
                    { text: "清除", tone: "danger",
                      enabled: page.isEnabled("manga")
                          && (page.isRunning("manga") || page.hasRegion("manga")) }
                ]
                onActionTriggered: function (index) { page.trigger("manga", index) }
            }

            FuncCard {
                Layout.fillWidth: true
                Layout.fillHeight: true
                glyph: "\uE7FC"
                tone: "r"
                name: "游戏实时识别"
                desc: "智能去重相同文字，适合文字冒险 / 视觉小说类游戏。"
                badge: !page.isEnabled("game") ? "已禁用"
                    : page.isRunning("game") ? "运行中"
                    : "已停止"
                badgeRun: page.isEnabled("game") && page.isRunning("game")
                actions: [
                    { text: page.isRunning("game") ? "暂停" : "启动",
                      tone: page.isRunning("game") ? "warn" : "success",
                      enabled: page.isEnabled("game") },
                    { text: "重选", tone: "primary",
                      enabled: page.isEnabled("game")
                          && (page.isRunning("game") || page.hasRegion("game")) },
                    { text: "清除", tone: "danger",
                      enabled: page.isEnabled("game")
                          && (page.isRunning("game") || page.hasRegion("game")) }
                ]
                onActionTriggered: function (index) { page.trigger("game", index) }
            }
        }
    }
}
