import QtQuick
import "."

/* 首页：两个分区 + 5 张功能卡（home.js 的 META / badgeOf / actionsOf 照抄首屏状态） */
Item {
    id: page

    implicitHeight: col.implicitHeight

    Column {
        id: col
        width: parent.width
        spacing: 0

        /* .section-head 的 margin-top: 4px */
        Item { width: col.width; height: 4 }

        SectionHead {
            width: col.width
            title: "即时朗读"
            desc: "手动触发，识别一次读一次"
        }

        /* flex gap 16 - 10（section-head 负的下边距）= 6 */
        Item { width: col.width; height: 6 }

        Item {
            id: grid2
            width: col.width
            height: Math.max(cardFunc1.implicitHeight, cardFunc2.implicitHeight)

            FuncCard {
                id: cardFunc1
                x: 0
                width: (grid2.width - 16) / 2
                height: grid2.height
                icon: "🖱️"
                tone: "c"
                glow: Tokens.cyan
                name: "功能1 · 框选朗读"
                desc: "框选屏幕任意区域，立即识别并朗读，每次触发都响应。"
                badgeText: "待命"
                badgeKind: "idle"
                hotkey: "F7"
                actions: [
                    { text: "触发", tone: "primary", enabled: true }
                ]
            }

            FuncCard {
                id: cardFunc2
                x: cardFunc1.width + 16
                width: cardFunc1.width
                height: grid2.height
                icon: "📐"
                tone: "g"
                glow: Tokens.green
                name: "功能2 · 固定区域朗读"
                desc: "先框选一个固定区域，之后随时按键读取该区域内容。"
                badgeText: "未选区域"
                badgeKind: "idle"
                hotkey: "F9"
                actions: [
                    { text: "选择", tone: "success", enabled: true },
                    { text: "朗读", tone: "primary", enabled: false },
                    { text: "清除", tone: "danger", enabled: false }
                ]
            }
        }

        /* gap 16 + section-head margin-top 8 = 24 */
        Item { width: col.width; height: 24 }

        SectionHead {
            width: col.width
            title: "实时扫描"
            desc: "持续监控区域，出现新文字即朗读（三者互斥）"
        }

        Item { width: col.width; height: 6 }

        Item {
            id: grid3
            width: col.width
            height: Math.max(cardFunc3.implicitHeight,
                             Math.max(cardManga.implicitHeight, cardGame.implicitHeight))

            FuncCard {
                id: cardFunc3
                x: 0
                width: (grid3.width - 32) / 3
                height: grid3.height
                icon: "📡"
                tone: "v"
                glow: Tokens.violet
                name: "功能3 · 实时扫描朗读"
                desc: "持续监控区域内容变化，出现新文字立即朗读。"
                badgeText: "已停止"
                badgeKind: "idle"
                hotkey: "F4"
                actions: [
                    { text: "启动", tone: "success", enabled: true },
                    { text: "重选", tone: "primary", enabled: false },
                    { text: "清除", tone: "danger", enabled: false }
                ]
            }

            FuncCard {
                id: cardManga
                x: cardFunc3.width + 16
                width: cardFunc3.width
                height: grid3.height
                icon: "💬"
                tone: "a"
                glow: Tokens.amber
                name: "漫画实时识别"
                desc: "框选区域实时识别，只显示最新出现的对话文字。"
                badgeText: "已停止"
                badgeKind: "idle"
                hotkey: ""
                actions: [
                    { text: "启动", tone: "success", enabled: true },
                    { text: "重选", tone: "primary", enabled: false },
                    { text: "清除", tone: "danger", enabled: false }
                ]
            }

            FuncCard {
                id: cardGame
                x: (cardFunc3.width + 16) * 2
                width: cardFunc3.width
                height: grid3.height
                icon: "🎮"
                tone: "r"
                glow: Tokens.rose
                name: "游戏实时识别"
                desc: "智能去重相同文字，适合文字冒险 / 视觉小说类游戏。"
                badgeText: "已停止"
                badgeKind: "idle"
                hotkey: ""
                actions: [
                    { text: "启动", tone: "success", enabled: true },
                    { text: "重选", tone: "primary", enabled: false },
                    { text: "清除", tone: "danger", enabled: false }
                ]
            }
        }

        Item { width: col.width; height: 4 }
    }
}
