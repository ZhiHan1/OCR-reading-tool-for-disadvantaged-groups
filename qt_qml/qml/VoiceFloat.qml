import QtQuick
import QtQuick.Window
import "."

/* 置顶麦克风悬浮窗：从 qt_web/main.py:163-215 的 ``VoiceFloatWindow``（QWidget）
   迁到独立 QML ``Window``，尺寸/布局对齐老版 88×100（58×58 图标区 + 11px 状态字）。
   保留的行为：
   - 点按开/停、小字状态、屏幕右下角就近摆放、可拖动；
   - 置顶守卫（``qt_web/window_topmost.py`` 的 WinEvent 钩子，KB-WEB-011）
     由 ``qt_qml/shell.py`` 持有：shell 绑定本窗口的 ``visibleChanged`` /
     ``screenChanged`` / 鼠标抬起，复用 ``ForegroundWatcher`` 与
     ``ensure_visible_on_top`` / ``raise_topmost``，唤醒时强制重申；
   - 不用 QWidget 的 ``WA_ShowWithoutActivating``，改由
     ``Qt.WindowDoesNotAcceptFocus`` 保证点击不抢焦点。

   视觉状态照搬老版 ``VoiceGlyph``：待机带斜线麦克风，启动/停止/识别/加载旋转弧线，
   录音时 5 根声波竖条跟随真实输入电平（``VoiceSession.level`` → shell 的
   ``asr-level`` 事件）波动，250 ms 无新电平时衰减，静音收为 5 个点。
   录音阶段不限定发起来源：主窗口发起录音时也会波动。

   可见性由 Main.qml 的两个来源合并后绑定到 ``visible``：
   ``api.state.asr.floating_window`` 为真，或收到 ``voice-float`` 事件
   （shell.show_voice_float / hide_voice_float 推送）。 */
Window {
    id: root

    objectName: "voiceFloat"
    title: "麦克风悬浮窗"
    flags: Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
           | Qt.WindowDoesNotAcceptFocus
    /* 独立顶层窗口：不能挂在主窗的 transientParent 下，否则 Windows 在主窗
       最小化/隐藏时会连同所属（owned）窗口一起隐藏，悬浮窗就跟着消失了。 */
    transientParent: null
    color: "transparent"
    width: 88
    height: 100
    visible: false

    property bool positioned: false
    /* 多屏：跟随主窗口所在屏幕首次定位（Main.qml 传入 win.screen；独立使用时回退自身屏幕） */
    property var anchorScreen: null
    /* 小字里临时显示的错误 / 接管 / 投递提示（空 = 按录音状态显示） */
    property string hint: ""
    property bool busy: false
    property string phase: "idle"
    property string source: ""
    property string mode: "manual"

    /* 自己通过悬浮窗发起的录音（决定提示文案 / 点按接管语义） */
    readonly property bool recording: source === "float"
        && (phase === "starting" || phase === "recording" || phase === "stopping"
            || phase === "recognizing")

    /* 波形跟随全局录音阶段，不限定来源（主窗口发起录音时也提示「正在识别」） */
    readonly property bool waveformActive: phase === "recording"
    /* 启动 / 停止 / 识别 / 加载模型：旋转弧线（与老 Web VoiceGlyph 的 phase 一致） */
    readonly property bool spinActive: phase === "starting" || phase === "stopping"
        || phase === "recognizing" || phase === "loading"
    readonly property bool glyphActive: phase === "recording" || phase === "starting"
        || phase === "stopping" || phase === "recognizing" || phase === "loading"

    /* ---- 真实电平（shell 把 VoiceSession.level 转成 asr-level 事件） ---- */
    property real level: 0.0
    property real targetLevel: 0.0
    property double lastLevelAt: 0.0
    property var levelHistory: [0.0, 0.0, 0.0, 0.0, 0.0]
    property int phaseStep: 0
    readonly property bool glyphTimerRunning: glyphTimer.running

    readonly property string labelText: {
        if (hint !== "")
            return hint
        if (phase === "idle")
            return "点按开始"
        if (recording)
            return "录音中"
        return "主窗口可接管"
    }

    function callAction(name, payload) {
        if (typeof api === "undefined")
            return null
        return api.call(name, payload || {})
    }

    function applyState(msg) {
        if (!msg)
            return
        phase = String(msg.phase || "idle")
        source = String(msg.source || "")
        busy = !!msg.busy
        if (msg.mode !== undefined && msg.mode !== null && String(msg.mode) !== "")
            mode = String(msg.mode)
        /* 只在「自己这边真的要开录音」时清掉提示，别的来源在录时不覆盖「主窗口可接管」 */
        if (source === "float" && (phase === "starting" || phase === "recording"))
            hint = ""
    }

    /* 点按：idle → 开始；自己在录 → 停止；别的来源在录 → 提示可接管 */
    function toggle() {
        if (phase === "idle") {
            hint = ""
            var res = callAction("asr_start", { source: "float" })
            if (!res || !res.ok) {
                var err = String((res && res.error) || "启动失败")
                hint = err.indexOf("模型") >= 0 ? "请先选择模型" : err
            }
            return
        }
        if (source === "float" && (phase === "starting" || phase === "recording")) {
            var stopped = callAction("asr_stop", { source: "float" })
            if (!stopped || !stopped.ok)
                hint = String((stopped && stopped.error) || "停止失败")
            return
        }
        hint = "主窗口可接管"
    }

    /* 右下角就近摆放：按主窗口所在屏幕（不是虚拟桌面右下角），只在首次显示时定位一次，
       之后保留用户拖动的位置。 */
    function placeNearCorner() {
        if (positioned)
            return
        var scr = anchorScreen || root.screen
        var w = scr ? Number(scr.desktopAvailableWidth || scr.width || 0) : 0
        var h = scr ? Number(scr.desktopAvailableHeight || scr.height || 0) : 0
        var ox = scr ? Number(scr.virtualX || 0) : 0
        var oy = scr ? Number(scr.virtualY || 0) : 0
        if (!w || w <= 0) {
            w = Screen.desktopAvailableWidth || Screen.width
            ox = 0
        }
        if (!h || h <= 0) {
            h = Screen.desktopAvailableHeight || Screen.height
            oy = 0
        }
        root.x = ox + Math.max(0, w - root.width - 24)
        root.y = oy + Math.max(0, h - root.height - 80)
        positioned = true
    }

    /* 自动输入失败时的短提示（悬浮窗宽度只放得下 5~6 个汉字） */
    function shortDeliveryHint(text) {
        var t = String(text || "")
        if (t.indexOf("光标") >= 0)
            return "先点输入光标"
        if (t.indexOf("控件") >= 0)
            return "控件已切换"
        if (t.indexOf("窗口") >= 0)
            return "窗口已切换"
        return "未自动输入"
    }

    /* 收到真实电平（0..1）：只记录目标值，平滑/历史由 33 ms 计时器推进 */
    function setLevel(value) {
        if (!waveformActive)
            return
        var v = Number(value)
        if (isNaN(v))
            return
        targetLevel = Math.max(0.0, Math.min(1.0, v))
        lastLevelAt = Date.now()
    }

    function resetGlyph() {
        level = 0.0
        targetLevel = 0.0
        lastLevelAt = 0.0
        levelHistory = [0.0, 0.0, 0.0, 0.0, 0.0]
        phaseStep = 0
        glyphCanvas.requestPaint()
    }

    function tickGlyph() {
        phaseStep = (phaseStep + 1) % 24
        if (waveformActive) {
            /* 250 ms 没收到新电平就向 0 衰减；上升快、下降慢（VoiceGlyph._tick） */
            var target = (Date.now() - lastLevelAt < 250) ? targetLevel : 0.0
            level += (target - level) * (target > level ? 0.65 : 0.3)
            levelHistory = [levelHistory[1], levelHistory[2], levelHistory[3],
                            levelHistory[4], level]
        }
        glyphCanvas.requestPaint()
    }

    /* 58×58 图标区绘制（照搬老 Web VoiceGlyph.paintEvent 的坐标与算法） */
    function paintGlyph(ctx) {
        var w = glyphCanvas.width
        var h = glyphCanvas.height
        var cx = w / 2
        var cy = h / 2
        if (spinActive) {
            /* 识别/启动/停止/加载：旋转弧线，相位每 33 ms +15° */
            ctx.save()
            ctx.strokeStyle = Theme.accent
            ctx.lineWidth = 2.8
            ctx.lineCap = "round"
            var start = -phaseStep * 15 * Math.PI / 180
            ctx.beginPath()
            ctx.arc(cx, cy, 15, start, start - 240 * Math.PI / 180, true)
            ctx.stroke()
            ctx.restore()
            return
        }
        if (!waveformActive) {
            /* 待机：麦克风 + 斜线（VoiceGlyph idle 分支） */
            var idle = Theme.textSecondary
            ctx.save()
            ctx.lineCap = "round"
            ctx.lineJoin = "round"
            ctx.strokeStyle = idle
            ctx.lineWidth = 2.6
            ctx.beginPath()
            ctx.moveTo(23, 16)
            ctx.arc(29, 16, 6, Math.PI, 0, false)
            ctx.lineTo(35, 29)
            ctx.arc(29, 29, 6, 0, Math.PI, false)
            ctx.closePath()
            ctx.stroke()
            ctx.beginPath()
            ctx.arc(29, 31.5, 12.25, Math.PI, 0, true)
            ctx.stroke()
            ctx.beginPath()
            ctx.moveTo(29, 44)
            ctx.lineTo(29, 49)
            ctx.moveTo(23, 49)
            ctx.lineTo(35, 49)
            ctx.stroke()
            /* 用 destination-out 擦出斜线空隙，透出下面的圆形底座；
               卡片背景现在是透明，不能再拿 card.color 当擦除色。 */
            ctx.globalCompositeOperation = "destination-out"
            ctx.lineWidth = 6
            ctx.beginPath()
            ctx.moveTo(13, 13)
            ctx.lineTo(45, 45)
            ctx.stroke()
            ctx.globalCompositeOperation = "source-over"
            ctx.strokeStyle = idle
            ctx.lineWidth = 2.4
            ctx.beginPath()
            ctx.moveTo(13, 13)
            ctx.lineTo(45, 45)
            ctx.stroke()
            ctx.restore()
            return
        }
        /* 录音：5 根声波竖条，跟随真实电平历史，静音收为 5 个点 */
        ctx.save()
        ctx.strokeStyle = Theme.accent
        ctx.lineWidth = 4
        ctx.lineCap = "round"
        for (var i = 0; i < 5; i++) {
            var value = Number(levelHistory[i] || 0)
            var amplitude = Math.pow(Math.max(0, (value - 0.025) / 0.975), 0.55)
            var barHeight = 2 + 30 * amplitude
            var x = 13 + i * 8
            ctx.beginPath()
            ctx.moveTo(x, h / 2 - barHeight / 2)
            ctx.lineTo(x, h / 2 + barHeight / 2)
            ctx.stroke()
        }
        ctx.restore()
    }

    onVisibleChanged: {
        if (visible)
            placeNearCorner()
    }

    onScreenChanged: {
        if (!positioned)
            placeNearCorner()
    }

    Component.onCompleted: {
        /* 首次定位推迟到 onVisibleChanged：主窗可能先被拖到副屏再打开悬浮窗，
           此时 anchorScreen（win.screen）才指向用户真正在用的屏幕。 */
        /* 打开时就已有一轮录音（例如从设置里刚打开悬浮窗）：同步一次当前状态 */
        var res = callAction("asr_state", {})
        if (res && res.ok !== false)
            root.applyState(res)
    }

    Connections {
        target: (typeof api !== "undefined") ? api : null

        function onEvent(msg) {
            if (!msg)
                return
            if (msg.type === "asr-state") {
                root.applyState(msg)
                return
            }
            if (msg.type === "asr-level") {
                root.setLevel(msg.value)
                return
            }
            if (msg.type === "asr-delivery") {
                /* 只提示失败且不在录音中：别盖住「录音中 / 主窗口可接管」 */
                if (msg.ok === false && !root.recording)
                    root.hint = root.shortDeliveryHint(msg.text)
                return
            }
        }
    }

    /* 动画只在可见且处于活跃阶段时运行：待机/隐藏自动停止并清零 */
    Timer {
        id: glyphTimer
        interval: 33
        repeat: true
        running: root.visible && root.glyphActive
        onTriggered: root.tickGlyph()
        onRunningChanged: {
            if (!running)
                root.resetGlyph()
        }
    }

    /* ---- 透明底板（老版 QWidget 悬浮窗的卡片底色/描边实际未绘制，只显示
       圆形麦克风按钮与下方文字；QML 这里保持透明，避免变成一块黑底方块） ---- */
    Rectangle {
        id: card
        objectName: "voiceFloatCard"
        anchors.fill: parent
        color: "transparent"
        border.width: 0

        /* 58×58 圆形图标底座（老版 VoiceFloatButton 的 58px 圆形） */
        Rectangle {
            id: circle
            anchors.horizontalCenter: parent.horizontalCenter
            y: 8
            width: 58
            height: 58
            radius: 29
            color: Theme.dark ? "#293139" : Qt.rgba(0, 0, 0, 0.04)
            border.width: 1
            border.color: Theme.dark ? "#4d5a62" : Qt.rgba(0, 0, 0, 0.12)

            Canvas {
                id: glyphCanvas
                objectName: "voiceFloatGlyph"
                anchors.fill: parent
                renderTarget: Canvas.Image
                antialiasing: true
                onPaint: {
                    var ctx = getContext("2d")
                    ctx.clearRect(0, 0, width, height)
                    root.paintGlyph(ctx)
                }
            }
        }

        Text {
            anchors.horizontalCenter: parent.horizontalCenter
            y: 69
            height: 22
            width: root.width - 12
            text: root.labelText
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignVCenter
            font.family: Theme.fontText
            font.pixelSize: 11
            color: root.hint !== "" ? Theme.warning : Theme.textSecondary
            elide: Text.ElideRight
        }

        MouseArea {
            id: dragArea
            anchors.fill: parent
            cursorShape: Qt.PointingHandCursor

            property real pressX: 0
            property real pressY: 0
            property bool moved: false

            onPressed: function (mouse) {
                pressX = mouse.x
                pressY = mouse.y
                moved = false
            }

            onPositionChanged: function (mouse) {
                if (!pressed)
                    return
                var dx = mouse.x - pressX
                var dy = mouse.y - pressY
                if (!moved && Math.abs(dx) + Math.abs(dy) < 4)
                    return
                moved = true
                /* 窗口跟着指针走，本地坐标随之回到按下点，因此增量法不会漂 */
                root.x = root.x + dx
                root.y = root.y + dy
            }

            onReleased: {
                if (!moved)
                    root.toggle()
                moved = false
            }
        }
    }
}
