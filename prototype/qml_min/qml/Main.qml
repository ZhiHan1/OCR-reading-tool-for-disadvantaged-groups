import QtQuick
import QtQuick.Shapes
import QtQuick.Effects
import "."

/* 外壳：index.html 的 .orbs / .app(.sidebar + .main) 结构，1:1 复刻尺寸与配色。
   毛玻璃：CSS 用 backdrop-filter，QML 没有；这里把整张背景（底色 + 光球）渲染到
   ShaderEffectSource，再用 MultiEffect 模糊后铺在最底层。面板保持半透明 --glass，
   视觉上等价于「面板背后被模糊」，区别是模糊是全局的（不是逐面板采样）。 */
Window {
    id: win

    visible: true
    width: 1100
    height: 680
    minimumWidth: 860
    minimumHeight: 560
    title: "OCR 文字朗读工具"
    color: Tokens.bg0

    property bool frostOn: true
    property string page: "home"      // home | settings

    /* ================= 背景 ================= */
    Item {
        id: bgLayer
        anchors.fill: parent

        /* body 的 linear-gradient(158deg, --bg-1, --bg-0 58%, --bg-2) —— 用竖直近似 */
        Rectangle {
            anchors.fill: parent
            gradient: Gradient {
                GradientStop { position: 0.0; color: Tokens.bg1 }
                GradientStop { position: 0.58; color: Tokens.bg0 }
                GradientStop { position: 1.0; color: Tokens.bg2 }
            }
        }

        /* body 的三个 radial-gradient 光晕（CSS 线性渐隐） */
        Glow {
            x: win.width * 0.84 - width / 2
            y: -win.height * 0.14 - height / 2
            width: 1100
            height: 720
            glowColor: Tokens.glow1
            fadeStop: 0.56
            midAlpha: 1.0
        }
        Glow {
            x: -win.width * 0.10 - width / 2
            y: win.height * 1.10 - height / 2
            width: 940
            height: 640
            glowColor: Tokens.glow2
            fadeStop: 0.52
            midAlpha: 1.0
        }
        Glow {
            x: win.width * 0.46 - width / 2
            y: win.height * 0.54 - height / 2
            width: 760
            height: 520
            glowColor: Tokens.glow3
            fadeStop: 0.62
            midAlpha: 1.0
        }

        /* .orb.o1 / .o2 / .o3（blur(60px) 用更长的渐变尾巴近似） */
        Glow {
            x: win.width - win.width * 0.08 - width
            y: -80
            width: 420
            height: 420
            glowColor: Tokens.violet
            fadeStop: 0.95
            opacity: Tokens.orbOpacity
        }
        Glow {
            x: win.width * 0.04
            y: win.height - 280
            width: 380
            height: 380
            glowColor: Tokens.cyan
            fadeStop: 0.95
            opacity: Tokens.orbOpacity
        }
        Glow {
            x: win.width * 0.52
            y: win.height * 0.46
            width: 300
            height: 300
            glowColor: Tokens.green
            fadeStop: 0.97
            opacity: Tokens.orbOpacity
        }
    }

    ShaderEffectSource {
        id: bgShade
        anchors.fill: parent
        sourceItem: bgLayer
        live: true
        hideSource: win.frostOn
    }

    MultiEffect {
        anchors.fill: parent
        visible: win.frostOn
        source: bgShade
        blurEnabled: true
        blur: 0.34            /* blurMax 64 * 0.34 ≈ 22px = --gb */
        blurMax: 64
    }

    /* ================= 应用层 ================= */
    Item {
        id: appRoot
        anchors.fill: parent

        /* ---------- 侧边栏 ---------- */
        Item {
            id: sidebar
            x: 14
            y: 14
            width: 222
            height: appRoot.height - 28

            Rectangle {
                anchors.fill: parent
                radius: Tokens.rLg
                color: Tokens.glass
                border.width: 1
                border.color: Tokens.line
            }
            /* inset 0 1px 0 var(--hi) */
            Rectangle {
                x: sidebar.width * 0.2
                y: 1
                width: sidebar.width * 0.6
                height: 1
                gradient: Gradient {
                    orientation: Gradient.Horizontal
                    GradientStop { position: 0.0; color: "transparent" }
                    GradientStop { position: 0.5; color: Qt.rgba(1, 1, 1, 0.28) }
                    GradientStop { position: 1.0; color: "transparent" }
                }
            }

            /* brand */
            Item {
                id: brand
                x: 14
                y: 20
                width: sidebar.width - 28
                height: 66

                Shape {
                    x: 8
                    y: 4
                    width: 40
                    height: 40
                    ShapePath {
                        fillGradient: LinearGradient {
                            x1: 0; y1: 0; x2: 40; y2: 40
                            GradientStop { position: 0.0; color: Tokens.cyan }
                            GradientStop { position: 1.0; color: Tokens.violet }
                        }
                        startX: 0; startY: 0
                        PathRectangle { x: 0; y: 0; width: 40; height: 40; radius: 12 }
                    }
                }

                Text {
                    x: 8
                    y: 4
                    width: 40
                    height: 40
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                    text: "读"
                    color: Tokens.btnInk
                    font.family: Tokens.fontFamily
                    font.pointSize: Tokens.pt(19)
                    font.weight: Font.ExtraBold
                }

                Text {
                    x: 59
                    y: 4
                    text: "OCR 朗读工具"
                    color: Tokens.t1
                    font.family: Tokens.fontFamily
                    font.pointSize: Tokens.pt(14.5)
                    font.weight: Font.Bold
                    font.letterSpacing: 0.2
                }

                Text {
                    x: 59
                    y: 4 + 21
                    text: "文字 · 朗读 · 翻译"
                    color: Tokens.t4
                    font.family: Tokens.fontFamily
                    font.pointSize: Tokens.pt(11)
                }
            }

            /* nav */
            Item {
                id: navBox
                x: 14
                y: 86
                width: sidebar.width - 28
                height: navCol.height

                /* .nav-pill 选中滑块 */
                Item {
                    id: navPill
                    x: 0
                    width: navBox.width
                    height: 38
                    y: navBox.activeIndex >= 0 ? navBox.activeIndex * 40 : 0
                    visible: navBox.activeIndex >= 0

                    Rectangle {
                        anchors.fill: parent
                        radius: Tokens.rSm
                        gradient: Gradient {
                            orientation: Gradient.Horizontal
                            GradientStop { position: 0.0; color: Tokens.cyanS }
                            GradientStop { position: 1.0; color: Tokens.violetS }
                        }
                        border.width: 1
                        border.color: Tokens.insetLine
                    }

                    /* ::before 左侧竖条 */
                    Rectangle {
                        x: -14
                        y: parent.height * 0.22
                        width: 3
                        height: parent.height * 0.56
                        radius: 3
                        gradient: Gradient {
                            GradientStop { position: 0.0; color: Tokens.cyan }
                            GradientStop { position: 1.0; color: Tokens.violet }
                        }
                    }

                    Behavior on y { NumberAnimation { duration: 300; easing.type: Easing.OutCubic } }
                    Behavior on height { NumberAnimation { duration: 300; easing.type: Easing.OutCubic } }
                }

                Column {
                    id: navCol
                    objectName: "navCol"
                    width: parent.width
                    spacing: 2

                    Repeater {
                        id: navRep
                        model: navBox.navModel
                        delegate: Item {
                            id: navDelegate
                            width: navCol.width
                            height: 38

                            readonly property bool isItem: modelData.type === "item"

                            /* 分组标题 */
                            Text {
                                visible: !navDelegate.isItem
                                x: 12
                                y: 16
                                text: modelData.text || ""
                                color: Tokens.t4
                                font.family: Tokens.fontFamily
                                font.pointSize: Tokens.pt(10)
                                font.weight: Font.DemiBold
                                font.letterSpacing: 1.4
                            }

                            /* 导航项 */
                            Rectangle {
                                anchors.fill: parent
                                visible: navDelegate.isItem
                                radius: Tokens.rSm
                                color: navDelegate.isItem && navHover.containsMouse && win.page !== modelData.key
                                       ? Tokens.glass2 : "transparent"
                            }

                            Text {
                                visible: navDelegate.isItem
                                x: 12
                                width: 20
                                anchors.verticalCenter: parent.verticalCenter
                                horizontalAlignment: Text.AlignHCenter
                                text: modelData.icon || ""
                                font.family: Tokens.fontFamily
                                font.pointSize: Tokens.pt(15)
                            }

                            Text {
                                visible: navDelegate.isItem
                                x: 12 + 20 + 11
                                anchors.verticalCenter: parent.verticalCenter
                                text: modelData.text || ""
                                color: win.page === modelData.key ? Tokens.t1 : Tokens.t3
                                font.family: Tokens.fontFamily
                                font.pointSize: Tokens.pt(13)
                                font.weight: win.page === modelData.key ? Font.DemiBold : Font.Medium
                            }

                            MouseArea {
                                id: navHover
                                anchors.fill: parent
                                enabled: navDelegate.isItem
                                hoverEnabled: true
                                cursorShape: Qt.PointingHandCursor
                                onClicked: win.page = modelData.key
                            }
                        }
                    }
                }

                readonly property int activeIndex: {
                    for (var i = 0; i < navBox.navModel.length; i++) {
                        if (navBox.navModel[i].type === "item" && navBox.navModel[i].key === win.page)
                            return i
                    }
                    return -1
                }

                property var navModel: [
                    { type: "group", text: "识别" },
                    { type: "item", text: "首页", icon: "📋", key: "home" },
                    { type: "group", text: "处理" },
                    { type: "item", text: "翻译", icon: "🌐", key: "translate" },
                    { type: "item", text: "文字转语音", icon: "🔊", key: "tts" },
                    { type: "item", text: "语音输入", icon: "🎤", key: "voice" },
                    { type: "group", text: "系统" },
                    { type: "item", text: "设置", icon: "⚙️", key: "settings" },
                    { type: "item", text: "关于", icon: "ℹ️", key: "about" }
                ]
            }

            /* 底部引擎 pill */
            Item {
                id: enginePill
                x: 14
                y: sidebar.height - 20 - 38
                width: sidebar.width - 28
                height: 38

                Rectangle {
                    anchors.fill: parent
                    radius: Tokens.rSm
                    color: Tokens.glass2
                    border.width: 1
                    border.color: Tokens.line
                }

                Rectangle {
                    x: 12
                    anchors.verticalCenter: parent.verticalCenter
                    width: 15
                    height: 15
                    radius: 7.5
                    color: Tokens.green
                    opacity: 0.22
                }

                Rectangle {
                    x: 16
                    anchors.verticalCenter: parent.verticalCenter
                    width: 7
                    height: 7
                    radius: 3.5
                    color: Tokens.green
                }

                Text {
                    x: 12 + 7 + 9
                    anchors.verticalCenter: parent.verticalCenter
                    text: "引擎运行中"
                    color: Tokens.t3
                    font.family: Tokens.fontFamily
                    font.pointSize: Tokens.pt(11.5)
                }
            }
        }

        /* ---------- 主区域 ---------- */
        Item {
            id: mainArea
            x: 236
            y: 0
            width: appRoot.width - 236
            height: appRoot.height

            /* 顶栏 */
            Item {
                id: topbar
                x: 22 + 4
                y: 18 + 2
                width: mainArea.width - 44 - 8
                height: 31 + 3 + descText.implicitHeight

                Item {
                    id: titleRow
                    width: parent.width
                    height: 31

                    Text {
                        visible: win.page !== "home"
                        text: win.page === "settings" ? "设置" : "首页"
                        color: Tokens.t1
                        font.family: Tokens.fontFamily
                        font.pointSize: Tokens.pt(25)
                        font.weight: Font.ExtraBold
                        font.letterSpacing: 0.2
                        lineHeight: 1.25
                        lineHeightMode: Text.ProportionalHeight
                    }

                    AccentTitle {
                        visible: win.page === "home"
                        text: "首页"
                        px: 25
                    }
                }

                Text {
                    id: descText
                    y: titleRow.height + 3
                    text: win.page === "settings" ? "全局配置管理" : "选择一种识别方式开始朗读"
                    color: Tokens.t4
                    font.family: Tokens.fontFamily
                    font.pointSize: Tokens.pt(12.5)
                }

                Btn {
                    id: themeBtn
                    text: "☀️ 亮色"
                    tone: "ghost"
                    small: true
                    x: topbar.width - width
                    y: 4
                }
            }

            /* 内容区 */
            Item {
                id: content
                x: 22
                y: topbar.y + topbar.height + 14
                width: mainArea.width - 44
                height: (resultArea.visible ? resultArea.y : statusBar.y) - 14 - y
                clip: true

                HomePage {
                    anchors.fill: parent
                    visible: win.page === "home"
                }

                ThemePage {
                    anchors.fill: parent
                    visible: win.page === "settings"
                    frost: win.frostOn
                    onFrostToggled: function (on) { win.frostOn = on }
                }
            }

            /* 结果区（仅首页） */
            Item {
                id: resultArea
                x: 22
                y: statusBar.y - 14 - 122
                width: mainArea.width - 44
                height: 122
                visible: win.page === "home"

                Rectangle {
                    anchors.fill: parent
                    radius: Tokens.r
                    color: Tokens.glass
                    border.width: 1
                    border.color: Tokens.line
                }
                Rectangle {
                    anchors.fill: parent
                    radius: Tokens.r
                    gradient: Gradient {
                        GradientStop { position: 0.0; color: Tokens.cardHi }
                        GradientStop { position: 0.3; color: "transparent" }
                    }
                }

                Item {
                    x: 16
                    y: 12
                    width: resultArea.width - 32
                    height: 28

                    Text {
                        id: resultTitle
                        anchors.verticalCenter: parent.verticalCenter
                        text: "识别结果"
                        color: Tokens.t2
                        font.family: Tokens.fontFamily
                        font.pointSize: Tokens.pt(12.5)
                        font.weight: Font.Bold
                    }

                    Item {
                        id: resultTag
                        anchors.left: resultTitle.right
                        anchors.leftMargin: 8
                        anchors.verticalCenter: parent.verticalCenter
                        width: tagText.implicitWidth + 16
                        height: 17

                        Rectangle {
                            anchors.fill: parent
                            radius: 20
                            color: Tokens.glass2
                            border.width: 1
                            border.color: Tokens.line
                        }
                        Text {
                            id: tagText
                            anchors.centerIn: parent
                            text: "所有功能共用"
                            color: Tokens.t4
                            font.family: Tokens.fontFamily
                            font.pointSize: Tokens.pt(10)
                            font.weight: Font.DemiBold
                        }
                    }

                    Row {
                        anchors.right: parent.right
                        anchors.verticalCenter: parent.verticalCenter
                        spacing: 6

                        IconBtn { glyph: "📋" }
                        IconBtn { glyph: "🗑️" }
                    }
                }

                Text {
                    x: 16
                    y: 12 + 28
                    width: resultArea.width - 32
                    height: 62
                    text: "识别结果将显示在这里…"
                    color: Tokens.t4
                    font.family: Tokens.fontFamily
                    font.pointSize: Tokens.pt(12.5)
                    wrapMode: Text.WrapAnywhere
                }
            }

            /* 状态栏 */
            Item {
                id: statusBar
                x: 22 + 4
                y: mainArea.height - 14 - 32
                width: mainArea.width - 44 - 8
                height: 32

                Rectangle {
                    x: 0
                    anchors.verticalCenter: parent.verticalCenter
                    width: 6
                    height: 6
                    radius: 3
                    color: Tokens.green
                }

                Text {
                    x: 7 + 7
                    anchors.verticalCenter: parent.verticalCenter
                    text: "就绪"
                    color: Tokens.t4
                    font.family: Tokens.fontFamily
                    font.pointSize: Tokens.pt(12)
                }

                Btn {
                    text: "⏹ 停止朗读"
                    tone: "danger"
                    small: true
                    x: statusBar.width - width
                    anchors.verticalCenter: parent.verticalCenter
                }
            }
        }
    }

    /* ================= 内联组件 ================= */

    /* 径向光晕（radial-gradient 到 transparent 的圆/椭圆） */
    component Glow: Item {
        id: gl
        property color glowColor: Tokens.violet
        property real fadeStop: 0.7
        property real midAlpha: 0.42

        /* 内部画一个正方形渐变，再按目标宽高比压成椭圆
           （QtQuick.Shapes 的 RadialGradient 只有圆形） */
        Shape {
            anchors.centerIn: parent
            width: Math.max(gl.width, gl.height)
            height: width
            transformOrigin: Item.Center
            transform: Scale {
                xScale: gl.width / Math.max(gl.width, gl.height)
                yScale: gl.height / Math.max(gl.width, gl.height)
            }

            ShapePath {
                strokeColor: "transparent"
                strokeWidth: 0
                fillGradient: RadialGradient {
                    centerX: gl.width / 2
                    centerY: gl.height / 2
                    centerRadius: gl.width / 2
                    focalX: gl.width / 2
                    focalY: gl.height / 2
                    GradientStop { position: 0.0; color: gl.glowColor }
                    GradientStop {
                        position: 0.4
                        color: Qt.rgba(gl.glowColor.r, gl.glowColor.g, gl.glowColor.b, gl.glowColor.a * gl.midAlpha)
                    }
                    GradientStop { position: gl.fadeStop; color: "transparent" }
                }
                startX: gl.width / 2
                startY: 0
                PathAngleArc {
                    centerX: gl.width / 2
                    centerY: gl.height / 2
                    radiusX: gl.width / 2
                    radiusY: gl.width / 2
                    startAngle: 0
                    sweepAngle: 360
                }
            }
        }
    }

    /* 渐变文字（CSS 的 background-clip: text）：渐变底 + 文字 alpha 遮罩 */
    component AccentTitle: Item {
        id: acc
        property string text: ""
        property real px: 25

        width: maskT.implicitWidth
        height: maskT.implicitHeight

        Rectangle {
            id: gradFill
            width: acc.width
            height: acc.height
            visible: false
            layer.enabled: true
            gradient: Gradient {
                orientation: Gradient.Horizontal
                GradientStop { position: 0.0; color: Tokens.cyan }
                GradientStop { position: 1.0; color: Tokens.violet }
            }
        }

        Text {
            id: maskT
            text: acc.text
            color: "white"
            visible: false
            layer.enabled: true
            font.family: Tokens.fontFamily
            font.pointSize: Tokens.pt(acc.px)
            font.weight: Font.ExtraBold
            font.letterSpacing: 0.2
            lineHeight: 1.25
            lineHeightMode: Text.ProportionalHeight
        }

        MultiEffect {
            width: acc.width
            height: acc.height
            source: gradFill
            maskEnabled: true
            maskSource: maskT
        }
    }

    /* 结果区的小图标按钮 */
    component IconBtn: Item {
        id: ib
        property string glyph: ""

        width: 28
        height: 28

        Rectangle {
            anchors.fill: parent
            radius: 8
            color: Tokens.glass2
            border.width: 1
            border.color: Tokens.line
        }
        Text {
            anchors.centerIn: parent
            text: ib.glyph
            font.family: Tokens.fontFamily
            font.pointSize: Tokens.pt(13)
        }
    }
}
