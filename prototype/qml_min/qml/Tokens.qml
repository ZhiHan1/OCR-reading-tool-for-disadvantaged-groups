pragma Singleton
import QtQuick

/* tokens.css 的 QML 副本（只抄用得到的变量，数值一致）。
   Qt 的 Text 不接受小数 pixelSize，所以字号统一走 pt(px)：96dpi 下 px * 0.75 = pt。 */
QtObject {
    function pt(px) { return px * 0.75 }

    /* ===== 底色 ===== */
    readonly property color bg0: "#0b0d16"
    readonly property color bg1: "#111527"
    readonly property color bg2: "#171c33"

    /* ===== 玻璃 ===== */
    readonly property color glass: Qt.rgba(1, 1, 1, 0.05)
    readonly property color glass2: Qt.rgba(1, 1, 1, 0.075)
    readonly property color glassHover: Qt.rgba(1, 1, 1, 0.12)
    readonly property color line: Qt.rgba(1, 1, 1, 0.09)
    readonly property color lineStrong: Qt.rgba(1, 1, 1, 0.16)
    readonly property color hi: Qt.rgba(1, 1, 1, 0.30)

    /* ===== 文字层级 ===== */
    readonly property color t1: "#f2f5fb"
    readonly property color t2: "#c2c9da"
    readonly property color t3: "#8b93a8"
    readonly property color t4: "#5d6478"

    /* ===== 霓虹 ===== */
    readonly property color cyan: "#4dd8e0"
    readonly property color violet: "#8b7bff"
    readonly property color green: "#3ce0a0"
    readonly property color amber: "#ffb454"
    readonly property color rose: "#ff6b8a"

    readonly property color cyanS: Qt.rgba(77 / 255, 216 / 255, 224 / 255, 0.15)
    readonly property color violetS: Qt.rgba(139 / 255, 123 / 255, 1, 0.16)
    readonly property color greenS: Qt.rgba(60 / 255, 224 / 255, 160 / 255, 0.15)
    readonly property color amberS: Qt.rgba(1, 180 / 255, 84 / 255, 0.15)
    readonly property color roseS: Qt.rgba(1, 107 / 255, 138 / 255, 0.15)

    /* ===== 圆角 / 间距 ===== */
    readonly property int rSm: 10
    readonly property int r: 16
    readonly property int rLg: 22
    readonly property int sp1: 4
    readonly property int sp2: 8
    readonly property int sp3: 12
    readonly property int sp4: 16
    readonly property int sp5: 24
    readonly property int sp6: 32

    /* ===== 毛玻璃 / 渐变按钮 ===== */
    readonly property int gb: 22
    readonly property color btnInk: "#06121a"
    readonly property color glow1: Qt.rgba(139 / 255, 123 / 255, 1, 0.20)
    readonly property color glow2: Qt.rgba(77 / 255, 216 / 255, 224 / 255, 0.16)
    readonly property color glow3: Qt.rgba(60 / 255, 224 / 255, 160 / 255, 0.06)
    readonly property real orbOpacity: 0.55

    /* ===== 彩色墨字 ===== */
    readonly property color inkCyan: "#4dd8e0"
    readonly property color inkGreen: "#3ce0a0"
    readonly property color inkAmber: "#ffb454"
    readonly property color inkRose: "#ff6b8a"

    /* ===== 描边环 ===== */
    readonly property color ringC: Qt.rgba(77 / 255, 216 / 255, 224 / 255, 0.38)
    readonly property color ringV: Qt.rgba(139 / 255, 123 / 255, 1, 0.38)
    readonly property color ringG: Qt.rgba(60 / 255, 224 / 255, 160 / 255, 0.38)
    readonly property color ringA: Qt.rgba(1, 180 / 255, 84 / 255, 0.38)
    readonly property color ringR: Qt.rgba(1, 107 / 255, 138 / 255, 0.38)

    /* ===== 卡片细节 ===== */
    readonly property color cardHi: Qt.rgba(1, 1, 1, 0.055)
    readonly property color insetLine: Qt.rgba(1, 1, 1, 0.07)
    readonly property color track: Qt.rgba(1, 1, 1, 0.12)
    readonly property color shadow: "#000000"

    /* ===== 字体 ===== */
    readonly property string fontFamily: "Microsoft YaHei"

    /* tone 映射：func-icon 的 c/v/g/a/r */
    function toneBg(tone) {
        if (tone === "c") return cyanS
        if (tone === "v") return violetS
        if (tone === "g") return greenS
        if (tone === "a") return amberS
        return roseS
    }
    function toneRing(tone) {
        if (tone === "c") return ringC
        if (tone === "v") return ringV
        if (tone === "g") return ringG
        if (tone === "a") return ringA
        return ringR
    }
    function toneInk(tone) {
        if (tone === "c") return inkCyan
        if (tone === "v") return violet
        if (tone === "g") return inkGreen
        if (tone === "a") return inkAmber
        return inkRose
    }
    function toneColor(tone) {
        if (tone === "c") return cyan
        if (tone === "v") return violet
        if (tone === "g") return green
        if (tone === "a") return amber
        return rose
    }
}
