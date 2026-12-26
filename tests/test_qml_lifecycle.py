"""QML 关闭生命周期与事件接线的离屏集成测试。

在隔离子进程里真加载一次 ``qt_qml.main.load_window()``（``QT_QPA_PLATFORM=offscreen``，
临时配置，不碰仓库 ``config.yaml``），验证：

1. QML 入口装上了休眠唤醒原生事件过滤器；
2. 找到 ``voiceFloat`` 顶层窗口并挂上置顶守卫；尺寸回到 88×100，
   真实电平驱动录音波形（起始/中间/结束帧）、旋转弧线、隐藏/待机停表清零；
3. ``asr-delivery`` 事件送达 ``VoicePage`` 与悬浮窗（P0-2）；
4. 关闭主窗只隐藏主窗，**不关闭悬浮窗**、不触发收尾（用户要求：除非退出软件）；
5. 托盘「显示主窗口」能恢复主窗；显式 ``shutdown()`` 才隐藏悬浮窗并卸载置顶钩子。

运行：py -3.14 -m unittest tests.test_qml_lifecycle -v
"""
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

_CHILD_SCRIPT = textwrap.dedent(
    r'''
    import os
    import shutil
    import sys
    import time
    from pathlib import Path

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    root = Path(sys.argv[1])
    run_dir = Path(sys.argv[2])

    for name in ("config.yaml", "defaults.yaml"):
        src = root / name
        if src.exists():
            shutil.copyfile(src, run_dir / name)

    import core.config_manager as cm

    cm._config = cm.Config(str(run_dir / "config.yaml"))
    from qt_web.hotkeys import HOTKEY_KEYS

    for key in HOTKEY_KEYS:
        cm._config.set("hotkeys", key, value="")
    cm._config.set("asr", "floating_window", value=False)
    cm._config.set("asr", "auto_input", value=True)
    cm._config.save()

    from PySide6.QtCore import QEventLoop, QObject
    from qt_qml.main import load_window, make_app
    from qt_qml.shell import QmlWindowShell

    app = make_app([])
    engine, win = load_window()
    shell = next(c for c in engine.children() if isinstance(c, QmlWindowShell))

    def pump(ms=150):
        end = time.perf_counter() + ms / 1000.0
        while time.perf_counter() < end:
            app.processEvents(QEventLoop.AllEvents, 10)
            time.sleep(0.005)

    pump(150)
    assert shell._power_filter is not None, "QML 休眠唤醒过滤器未安装"
    assert shell._float_window is not None, "没有找到 voiceFloat 窗口"
    assert not app.quitOnLastWindowClosed(), "关闭主窗不应因 lastWindowClosed 退出"

    win.show()
    pump(150)
    shell.show_voice_float()
    pump(200)
    float_win = shell._float_window
    assert float_win.isVisible(), "voice-float 事件后悬浮窗不可见"
    assert shell._float_topmost_watcher.installed, "悬浮窗显示后置顶守卫未启动"

    def prop(name):
        value = float_win.property(name)
        return value.toVariant() if hasattr(value, "toVariant") else value

    # 尺寸回到老版 88×100；待机时动画计时器不跑
    assert int(float_win.width()) == 88 and int(float_win.height()) == 100, (
        f"悬浮窗尺寸不是 88×100: {float_win.width()}×{float_win.height()}")
    # 独立顶层窗口：不能有主窗做 transientParent（否则 Windows 最小化主窗会连它一起隐藏）
    assert float_win.transientParent() is None, (
        f"悬浮窗仍挂在主窗 transientParent 下: {float_win.transientParent()}")
    # 背景必须是透明的（老版只有圆形按钮 + 文字，卡片不填黑底）
    float_img = float_win.grabWindow()
    assert float_img.hasAlphaChannel(), "悬浮窗抓图没有 alpha 通道"
    dpr = float_win.devicePixelRatio()
    top_px = float_img.pixelColor(int(44 * dpr), int(5 * dpr))
    assert top_px.alpha() == 0, (
        f"悬浮窗顶部空白区应透明（老版背景透明），实际 alpha={top_px.alpha()}")
    circle_px = float_img.pixelColor(int(44 * dpr), int(12 * dpr))
    assert circle_px.alpha() == 255, (
        f"圆形麦克风底座应不透明，实际 alpha={circle_px.alpha()}")
    card_obj = float_win.findChild(QObject, "voiceFloatCard")
    assert card_obj is not None, "找不到 voiceFloatCard"
    card_color = card_obj.property("color")
    if hasattr(card_color, "alpha"):
        assert card_color.alpha() == 0, f"voiceFloatCard 不是透明: {card_color}"
    assert prop("waveformActive") is False, "待机时不应进入波形状态"
    assert prop("glyphTimerRunning") is False, "待机时动画计时器不应运行"

    # 主窗最小化时悬浮窗也要独立保留（不能被当作 owned window 一起隐藏）
    win.showMinimized()
    pump(120)
    assert float_win.isVisible(), "主窗最小化后悬浮窗被一起隐藏"
    win.showNormal()
    pump(120)

    # 录音阶段不限定来源：主窗口发起（source=button）也要驱动波形
    shell.api.push({"type": "asr-state", "phase": "recording", "source": "button",
                    "busy": True, "session": 1, "recording": True})
    pump(80)
    assert prop("waveformActive") is True, "recording 阶段未进入波形"
    assert prop("spinActive") is False, "recording 阶段不应画旋转弧线"
    assert prop("glyphTimerRunning") is True, "recording 阶段动画计时器未启动"
    start_frame = list(prop("levelHistory") or [])
    assert len(start_frame) == 5 and max(start_frame) == 0.0, (
        f"未收到电平前起始帧应为 5 个零点: {start_frame}")

    shell.voice.level.emit(0.9)
    pump(120)
    mid_frame = list(prop("levelHistory") or [])
    assert len(mid_frame) == 5 and max(mid_frame) > 0.2, (
        f"真实电平未推到悬浮窗波形中间帧: {mid_frame}")
    assert float(prop("level")) > 0.1, "平滑后的电平没有升高"

    shell.voice.level.emit(0.0)
    pump(180)
    end_frame = list(prop("levelHistory") or [])
    assert max(end_frame) < max(mid_frame), (
        f"电平归零后波形未衰减: {mid_frame} -> {end_frame}")

    # 250ms 没有新电平也要向 0 衰减（老 VoiceGlyph 的超时语义）
    shell.voice.level.emit(0.9)
    pump(100)
    hot_frame = list(prop("levelHistory") or [])
    assert max(hot_frame) > 0.3, f"重新输入高电平后波形未升高: {hot_frame}"
    pump(650)
    cold_frame = list(prop("levelHistory") or [])
    assert max(cold_frame) < 0.05, f"250ms 无新电平后波形应衰减到近 0: {cold_frame}"

    # 隐藏悬浮窗：计时器停止且电平/历史清零
    shell.api.push({"type": "voice-float", "visible": False})
    pump(150)
    assert not float_win.isVisible(), "voice-float{false} 后悬浮窗仍可见"
    assert prop("glyphTimerRunning") is False, "隐藏悬浮窗后动画计时器未停止"
    assert float(prop("level")) == 0.0, "隐藏悬浮窗后电平未清零"
    assert max(list(prop("levelHistory") or [0.0])) == 0.0, "隐藏悬浮窗后波形历史未清零"
    shell.api.push({"type": "voice-float", "visible": True})
    pump(200)
    assert float_win.isVisible(), "重新显示悬浮窗失败"

    # starting/stopping/recognizing/loading：旋转弧线 + 相位推进；回到 idle 停表清零
    shell.api.push({"type": "asr-state", "phase": "recognizing", "source": "button",
                    "busy": True, "session": 1, "recording": False})
    pump(120)
    assert prop("spinActive") is True, "recognizing 阶段未进入旋转弧线"
    assert prop("waveformActive") is False, "recognizing 阶段不应显示波形"
    assert prop("glyphTimerRunning") is True, "recognizing 阶段动画计时器未启动"
    step_before = int(prop("phaseStep"))
    pump(120)
    assert int(prop("phaseStep")) != step_before, "旋转弧线相位没有推进"
    shell.api.push({"type": "asr-state", "phase": "idle", "source": "",
                    "busy": False, "session": 1, "recording": False})
    pump(120)
    assert prop("glyphActive") is False, "idle 后仍处于活跃图形状态"
    assert prop("glyphTimerRunning") is False, "idle 后动画计时器未停止"
    assert float(prop("level")) == 0.0, "idle 后电平未清零"
    assert max(list(prop("levelHistory") or [0.0])) == 0.0, "idle 后波形历史未清零"

    page = win.findChild(QObject, "voicePage")
    assert page is not None, "没有找到 voicePage"
    delivery_text = "未选定输入窗口；请先在目标应用点好光标"
    shell.api.push({"type": "asr-delivery", "ok": False, "text": delivery_text})
    pump(120)
    assert page.property("deliveryMsg") == delivery_text, "VoicePage 未显示 asr-delivery 提示"
    assert page.property("deliveryOk") is False, "VoicePage 未标记投递失败"
    assert page.property("deliveryKind") == "warn", "VoicePage 失败提示配色不是 warning"
    assert str(float_win.property("hint") or "") != "", "悬浮窗未显示投递失败提示"

    # 关闭主窗：只隐藏主窗，悬浮窗继续可见，进程不进入收尾
    win.close()
    pump(150)
    assert not win.isVisible(), "关闭主窗后主窗仍可见"
    assert not shell._closing, "关闭主窗不应触发 shutdown"
    assert float_win.isVisible(), "关闭主窗不应关闭麦克风悬浮窗"

    # 托盘「显示主窗口」可恢复
    shell.show_main_window()
    pump(150)
    assert win.isVisible(), "显示主窗口未恢复主窗"

    # 显式退出（托盘「退出软件」走 quit_app）：才隐藏悬浮窗并卸载置顶钩子
    shell.quit_app()
    pump(150)
    assert shell._quitting, "quit_app 未标记显式退出"
    assert shell._closing, "quit_app 未触发 shutdown"
    assert not float_win.isVisible(), "退出后悬浮窗仍可见"
    assert prop("glyphTimerRunning") is False, "退出后悬浮窗动画计时器未停止"
    assert not shell._float_topmost_watcher.installed, "退出后置顶钩子未卸载"
    print("QML_LIFECYCLE_OK")
    '''
).strip()


class QmlLifecycleIntegrationTest(unittest.TestCase):
    """真加载 QML 窗口验证关闭生命周期（子进程隔离，临时配置）。"""

    def test_close_main_keeps_float_until_explicit_shutdown(self):
        if os.name != "nt":
            self.skipTest("QML 离屏集成测试依赖 Windows 平台")
        env = dict(os.environ)
        env["QT_QPA_PLATFORM"] = "offscreen"
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        with tempfile.TemporaryDirectory(prefix="qml_lifecycle_") as tmp:
            proc = subprocess.run(
                [sys.executable, "-B", "-c", _CHILD_SCRIPT, str(ROOT), tmp],
                cwd=str(ROOT),
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=90,
            )
        self.assertEqual(proc.returncode, 0,
                         f"子进程失败\nstdout:\n{proc.stdout[-2000:]}\nstderr:\n{proc.stderr[-3000:]}")
        self.assertIn("QML_LIFECYCLE_OK", proc.stdout)
        for bad in ("TypeError", "ReferenceError", "Unable to assign", "Cannot assign", "is not defined"):
            self.assertNotIn(bad, proc.stderr, f"子进程 stderr 含 {bad}:\n{proc.stderr[-2000:]}")


if __name__ == "__main__":
    unittest.main()
