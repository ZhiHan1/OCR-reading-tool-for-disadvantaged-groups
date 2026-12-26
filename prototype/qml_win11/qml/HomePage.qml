import QtQuick
import QtQuick.Layouts
import "."

/* 首页：五张 OCR 功能卡片，文案与 home.js 的 META / 按钮 / 徽章完全一致。
   间距沿用 layout.css：content-inner gap 16、section-head 负下边距（净 2px）、
   分区之间多 18px。 */
Item {
    id: page

    implicitHeight: col.implicitHeight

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
                badge: "待命"
                hotkey: "F7"
                actions: [
                    { text: "触发", tone: "primary", enabled: true }
                ]
            }

            FuncCard {
                Layout.fillWidth: true
                Layout.fillHeight: true
                glyph: "\uE7A8"
                tone: "g"
                name: "功能2 · 固定区域朗读"
                desc: "先框选一个固定区域，之后随时按键读取该区域内容。"
                badge: "未选区域"
                hotkey: "F9"
                actions: [
                    { text: "选择", tone: "success", enabled: true },
                    { text: "朗读", tone: "primary", enabled: false },
                    { text: "清除", tone: "danger", enabled: false }
                ]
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
                badge: "已停止"
                hotkey: "F4"
                actions: [
                    { text: "启动", tone: "success", enabled: true },
                    { text: "重选", tone: "primary", enabled: false },
                    { text: "清除", tone: "danger", enabled: false }
                ]
            }

            FuncCard {
                Layout.fillWidth: true
                Layout.fillHeight: true
                glyph: "\uE8BD"
                tone: "a"
                name: "漫画实时识别"
                desc: "框选区域实时识别，只显示最新出现的对话文字。"
                badge: "已停止"
                actions: [
                    { text: "启动", tone: "success", enabled: true },
                    { text: "重选", tone: "primary", enabled: false },
                    { text: "清除", tone: "danger", enabled: false }
                ]
            }

            FuncCard {
                Layout.fillWidth: true
                Layout.fillHeight: true
                glyph: "\uE7FC"
                tone: "r"
                name: "游戏实时识别"
                desc: "智能去重相同文字，适合文字冒险 / 视觉小说类游戏。"
                badge: "已停止"
                actions: [
                    { text: "启动", tone: "success", enabled: true },
                    { text: "重选", tone: "primary", enabled: false },
                    { text: "清除", tone: "danger", enabled: false }
                ]
            }
        }
    }
}
