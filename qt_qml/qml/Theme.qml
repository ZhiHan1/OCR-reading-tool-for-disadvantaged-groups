pragma Singleton
import QtQuick

/* WinUI 3 语义色（深浅各一套）。
   深色里 Layer/Card 是半透明白，叠在 DWM Mica 上；亮色反过来叠半透明白。
   数值取 WinUI 3 的 LayerFillColorDefault / CardBackgroundFillColorDefault /
   ControlFillColorDefault / ControlStrokeColorDefault / TextFillColor* 的近似值。 */
QtObject {
    id: theme

    property bool dark: true
    property color accent: dark ? "#0078D4" : "#005FB8"
    property bool backdropOn: true

    /* 字体：Windows 11 用 Segoe UI Variable，图标用 Segoe Fluent Icons */
    readonly property string fontText: "Segoe UI Variable Text"
    readonly property string fontDisplay: "Segoe UI Variable Display"
    readonly property string fontIcons: "Segoe Fluent Icons"

    /* 圆角：顶层容器 8，页内控件 4 */
    readonly property int rCard: 8
    readonly property int rCtrl: 4

    /* 底色（Mica 关掉时的兜底，WinUI SolidBackgroundFillColorBase） */
    readonly property color solidBase: dark ? "#202020" : "#F3F3F3"

    /* 内容层 / 卡片 */
    readonly property color layerFill: dark ? Qt.rgba(1, 1, 1, 0.0508) : Qt.rgba(1, 1, 1, 0.50)
    readonly property color cardFill: dark ? Qt.rgba(1, 1, 1, 0.0824) : Qt.rgba(1, 1, 1, 0.70)
    readonly property color cardFillHover: dark ? Qt.rgba(1, 1, 1, 0.114) : Qt.rgba(1, 1, 1, 0.84)
    readonly property color cardStroke: dark ? Qt.rgba(1, 1, 1, 0.0706) : Qt.rgba(0, 0, 0, 0.0578)

    /* 控件（导航项、徽章、键帽、图标按钮、滑块轨道） */
    readonly property color controlFill: dark ? Qt.rgba(1, 1, 1, 0.0605) : Qt.rgba(1, 1, 1, 0.72)
    readonly property color controlFillHover: dark ? Qt.rgba(1, 1, 1, 0.0941) : Qt.rgba(1, 1, 1, 0.50)   /* ControlFillColorSecondary light */
    readonly property color controlStroke: dark ? Qt.rgba(1, 1, 1, 0.0837) : Qt.rgba(0, 0, 0, 0.0578)
    readonly property color controlStrokeStrong: dark ? Qt.rgba(1, 1, 1, 0.14) : Qt.rgba(0, 0, 0, 0.10)
    readonly property color controlStrongFill: dark ? Qt.rgba(1, 1, 1, 0.545) : Qt.rgba(0, 0, 0, 0.447)  /* ControlStrongFillColorDefault */
    readonly property color navSelectedFill: dark ? Qt.rgba(1, 1, 1, 0.0605) : Qt.rgba(0, 0, 0, 0.055)  /* NavigationView 选中态填充 */
    readonly property color navHoverFill: dark ? Qt.rgba(1, 1, 1, 0.0941) : Qt.rgba(0, 0, 0, 0.03)     /* NavigationView 悬停态填充 */

    /* 文本层级（TextFillColorPrimary / Secondary / Tertiary / Disabled） */
    readonly property color textPrimary: dark ? "#FFFFFF" : "#E4000000"
    readonly property color textSecondary: dark ? Qt.rgba(1, 1, 1, 0.70) : Qt.rgba(0, 0, 0, 0.62)
    readonly property color textTertiary: dark ? Qt.rgba(1, 1, 1, 0.52) : Qt.rgba(0, 0, 0, 0.45)
    readonly property color textDisabled: dark ? Qt.rgba(1, 1, 1, 0.36) : Qt.rgba(0, 0, 0, 0.36)
    readonly property color textOnAccent: "#FFFFFF"

    /* 滑块数值气泡（WinUI ToolTip 风格，不透明以保证压在卡片/文字上仍清晰） */
    readonly property color tooltipFill: dark ? "#2B2B2B" : "#FFFFFF"
    readonly property color tooltipStroke: dark ? Qt.rgba(1, 1, 1, 0.08) : Qt.rgba(0, 0, 0, 0.08)
    readonly property color tooltipText: dark ? "#FFFFFF" : "#E4000000"

    /* 模态确认框（WinUI ContentDialog 风格，不透明底色避免透出下层文字） */
    readonly property color dialogFill: dark ? "#2B2B2B" : "#FFFFFF"
    readonly property color dialogStroke: dark ? Qt.rgba(1, 1, 1, 0.10) : Qt.rgba(0, 0, 0, 0.10)

    /* 强调色派生（AccentFillColorSecondary / Tertiary） */
    readonly property color accentHover: Qt.tint(accent, dark ? Qt.rgba(0, 0, 0, 0.10) : Qt.rgba(1, 1, 1, 0.10))
    readonly property color accentSubtle: Qt.rgba(accent.r, accent.g, accent.b, dark ? 0.18 : 0.12)

    /* 状态色：WinUI SystemFillColor 的柔和版，不做霓虹 */
    readonly property color success: dark ? "#6CCB5F" : "#0F7B0F"
    readonly property color warning: dark ? "#F0B429" : "#9A6400"
    readonly property color danger: dark ? "#FF99A4" : "#C42B1C"

    /* 功能卡图标色调（保留原来五张卡的色相，但压掉荧光感） */
    readonly property color toneC: dark ? "#4CB4C4" : "#0A7F8C"
    readonly property color toneG: dark ? "#3FBE8E" : "#0D7A52"
    readonly property color toneV: dark ? "#8A7ED8" : "#5B4CC4"
    readonly property color toneA: dark ? "#D9A24A" : "#8A5C00"
    readonly property color toneR: dark ? "#D07286" : "#A02A45"

    /* 主题切换入口：只改属性，Qt 调色板 / 标题栏 / Fluent colorScheme
       由 Main.qml 的 Connections 同步到 Python 桥（system）。 */
    function setDark(on) {
        dark = !!on
    }

    function setBackdrop(on) {
        backdropOn = !!on
    }
}