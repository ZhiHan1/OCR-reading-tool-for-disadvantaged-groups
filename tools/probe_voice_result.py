"""真实 QWebEngine 探针：语音结果框「保选区 / 条件滚动 / 复制反馈 / 取消待发送自动输入」。

覆盖 P2 的四个契约：

1. 结果框收到新识别结果时，若焦点在框内且选区 `(1,1)`，追加后选区保持不变；
   若用户当时没滚到底，滚动位置保持原值（不跳到底）。
2. 若用户光标在末尾且滚在底部，追加后跟随滚到底。
3. 点「复制结果」→ Python 剪贴板内容等于结果框文本，近处 `#asr-copy-msg`
   显示成功提示。
4. 复制瞬间存在待发送的自动输入队列项（`win.cursor_input.queue`）时，
   `do_copy_text` 会调用 `cancel_pending()` 清空队列并清掉剪贴板快照；
   注入 `asr-result` 后立刻点复制、等 800ms，剪贴板仍是刚复制的内容。

写法纪律（与 tools/probe_voice_readonly.py 一致，见 KNOWLEDGE/frontend.md §11.1）：
- 全局只有 `window.APP`，JS 开头 `const A = window.APP`；
- 导航与断言分两次 `runJavaScript`（KB-PERF-009）；
- 返回值统一 `JSON.stringify` 包一层；用 `processEvents` 等回调；**不点击两次**。

运行：py -3.14 tools/probe_voice_result.py
"""
import json
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PySide6.QtWidgets import QApplication  # noqa: E402

NAV_JS = (
    "(()=>{const A=window.APP;"
    "A.router.go('voice_input',{animate:false});A.router.refresh();"
    "return 'navigated';})()"
)

# 用例 1a：多行文本撑出滚动条；光标在 (1,1)、滚动位置停在中间（非顶端非底部），
# 追加后选区与 scrollTop 都应保持。
CARET_NOT_BOTTOM_JS = (
    "JSON.stringify((function(){"
    "const A=window.APP;"
    "var o=document.getElementById('asr-output');"
    "if(!o) return {error:'no #asr-output'};"
    "o.readOnly=false;"
    "o.value=Array(30).join('第一段\\n')+'第一段';"
    "o.focus();"
    "o.setSelectionRange(1,1);"
    "o.scrollTop=24;"
    "var prevTop=o.scrollTop, maxScroll=o.scrollHeight-o.clientHeight;"
    "var focused=document.activeElement===o;"
    "A.bridge.emit('asr-result',{text:'第二段'});"
    "var lines=o.value.split('\\n');"
    "return {focused:focused,prevTop:prevTop,maxScroll:maxScroll,"
    "selStart:o.selectionStart,selEnd:o.selectionEnd,scrollTop:o.scrollTop,"
    "lineCount:lines.length,lastLine:lines[lines.length-1]};"
    "})())"
)

# 用例 1b：光标在末尾、滚在底部；追加后应跟随滚到底。
CARET_AT_BOTTOM_JS = (
    "JSON.stringify((function(){"
    "const A=window.APP;"
    "var o=document.getElementById('asr-output');"
    "if(!o) return {error:'no #asr-output'};"
    "o.readOnly=false;"
    "o.value=Array(30).join('第一段\\n')+'第一段';"
    "o.focus();"
    "o.setSelectionRange(o.value.length,o.value.length);"
    "o.scrollTop=o.scrollHeight;"
    "var beforeMax=o.scrollHeight-o.clientHeight;"
    "var beforeTop=o.scrollTop;"
    "A.bridge.emit('asr-result',{text:'第二段'});"
    "return {beforeTop:beforeTop,beforeMax:beforeMax,"
    "scrollTop:o.scrollTop,maxScroll:o.scrollHeight-o.clientHeight,"
    "selStart:o.selectionStart,selEnd:o.selectionEnd,"
    "lastLine:o.value.split('\\n').pop()};"
    "})())"
)

SET_OUTPUT_AND_COPY_JS = (
    "JSON.stringify((function(){"
    "var o=document.getElementById('asr-output');"
    "var b=document.getElementById('asr-copy-btn');"
    "var m=document.getElementById('asr-copy-msg');"
    "if(!o||!b) return {error:'no #asr-output or #asr-copy-btn'};"
    "o.readOnly=true;"
    "o.value='复制测试文字\\n第二行';"
    "b.click();"
    "return {text:o.value};"
    "})())"
)

READ_COPY_MSG_JS = (
    "JSON.stringify((function(){"
    "var m=document.getElementById('asr-copy-msg');"
    "var o=document.getElementById('asr-output');"
    "return {msg:m?m.textContent:'',color:m?m.style.color:'',"
    "output:o?o.value:''};"
    "})())"
)

INJECT_AND_COPY_JS = (
    "JSON.stringify((function(){"
    "const A=window.APP;"
    "var o=document.getElementById('asr-output');"
    "var b=document.getElementById('asr-copy-btn');"
    "if(!o||!b) return {error:'no #asr-output or #asr-copy-btn'};"
    "o.readOnly=true;"
    "A.bridge.emit('asr-result',{text:'追加段'});"
    "b.click();"
    "return {text:o.value};"
    "})())"
)


def _norm(text):
    return str(text or "").replace("\r\n", "\n")


def main():
    app = QApplication.instance() or QApplication(sys.argv)
    from PySide6.QtGui import QGuiApplication
    from qt_web.main import WebMainWindow

    win = WebMainWindow()
    win.show()
    win.raise_()
    win.activateWindow()

    def pump(seconds):
        deadline = time.time() + seconds
        while time.time() < deadline:
            app.processEvents()
            time.sleep(0.02)

    def call_js(js, timeout=8.0):
        box = {}
        win.view.page().runJavaScript(js, 0, lambda r: box.setdefault("v", r))
        deadline = time.time() + timeout
        while "v" not in box and time.time() < deadline:
            app.processEvents()
            time.sleep(0.02)
        return box.get("v")

    # 等 app.js 初始化（bridge.connect + 首次路由都是异步的）。
    # 只看 router 存在不够：启动瞬间 router 对象已在、current() 仍为 null，
    # 此时导航会被随后完成的首次路由覆盖回首页。
    for _ in range(60):
        try:
            ready = json.loads(call_js(
                "JSON.stringify({r:!!(window.APP&&window.APP.router&&window.APP.router.current())})",
                3,
            ) or "{}").get("r")
            if ready:
                break
        except Exception:
            pass
        app.processEvents()
        time.sleep(0.25)

    # 第 1 次：切页；之后：断言（见 KB-PERF-009）
    call_js(NAV_JS)
    pump(1.0)
    has_output = json.loads(call_js(
        "JSON.stringify({has:!!document.getElementById('asr-output')})"
    ) or "{}").get("has")
    if not has_output:
        # 首次路由若晚于导航，再切一次（仍分两次 runJavaScript）
        call_js(NAV_JS)
        pump(0.8)

    details = {}
    checks = []

    # ---- 用例 1a：光标/选区与滚动位置保持 ----
    case1a = json.loads(call_js(CARET_NOT_BOTTOM_JS) or "{}")
    details["caretNotBottom"] = case1a
    if "error" in case1a:
        print("PROBE FAILED:", case1a["error"])
        return 1
    checks += [
        ("1a 结果框获得焦点（activeElement === output）",
         case1a["focused"] is True, case1a["focused"]),
        ("1a 测试前提：能滚动且初始位置不在底部",
         case1a["maxScroll"] > 0 and case1a["prevTop"] < case1a["maxScroll"],
         f"prevTop={case1a['prevTop']} maxScroll={case1a['maxScroll']}"),
        ("1a 追加后选区仍是 (1,1)",
         (case1a["selStart"], case1a["selEnd"]) == (1, 1),
         (case1a["selStart"], case1a["selEnd"])),
        ("1a 追加后 scrollTop 保持原值（未跳到底）",
         case1a["scrollTop"] == case1a["prevTop"]
         and case1a["scrollTop"] < case1a["maxScroll"],
         f"scrollTop={case1a['scrollTop']} prevTop={case1a['prevTop']} maxScroll={case1a['maxScroll']}"),
        ("1a 追加了第二段",
         case1a["lastLine"] == "第二段" and case1a["lineCount"] >= 31,
         f"lines={case1a['lineCount']} last={case1a['lastLine']!r}"),
    ]

    # ---- 用例 1b：光标在末尾 + 已滚到底 → 跟随到底 ----
    case1b = json.loads(call_js(CARET_AT_BOTTOM_JS) or "{}")
    details["caretAtBottom"] = case1b
    if "error" in case1b:
        print("PROBE FAILED:", case1b["error"])
        return 1
    checks += [
        ("1b 测试前提：初始已在底部",
         case1b["beforeMax"] > 0 and case1b["beforeTop"] >= case1b["beforeMax"] - 2,
         f"beforeTop={case1b['beforeTop']} beforeMax={case1b['beforeMax']}"),
        ("1b 追加后仍跟随滚到底",
         case1b["maxScroll"] > 0
         and case1b["scrollTop"] >= case1b["maxScroll"] - 2,
         f"scrollTop={case1b['scrollTop']} maxScroll={case1b['maxScroll']}"),
        ("1b 追加了第二段", case1b["lastLine"] == "第二段", case1b["lastLine"]),
    ]

    # ---- 用例 2a：复制结果写入剪贴板 + 近处提示 ----
    prepared = json.loads(call_js(SET_OUTPUT_AND_COPY_JS) or "{}")
    details["copySetup"] = prepared
    if "error" in prepared:
        print("PROBE FAILED:", prepared["error"])
        return 1
    pump(0.3)
    clip = QGuiApplication.clipboard()
    clip_text = _norm(clip.text())
    expected = _norm(prepared["text"])
    msg_after_copy = json.loads(call_js(READ_COPY_MSG_JS) or "{}")
    details["copy"] = {
        "expected": expected, "clipboard": clip_text, "msg": msg_after_copy,
    }
    checks += [
        ("2a 剪贴板内容等于结果框文本", clip_text == expected,
         f"clipboard={clip_text!r} expected={expected!r}"),
        ("2a 近处提示显示「已复制识别结果」",
         msg_after_copy.get("msg") == "已复制识别结果",
         msg_after_copy.get("msg")),
        ("2a 近处提示用成功色", msg_after_copy.get("color") in ("rgb(99, 201, 177)", "#63c9b1"),
         msg_after_copy.get("color")),
    ]

    # ---- 用例 2b：有待发送自动输入时，复制后 800ms 剪贴板仍不被覆盖 ----
    ci = win.cursor_input
    ci.timer.stop()  # 避免 80ms 定时器抢先把队列项弹掉（也让断言可复现）
    ci.queue.append(dict(text="不应自动输入", deadline=time.monotonic() + 2.5, restore=False))
    ci.backend._clipboard_original = "旧剪贴板快照"
    ci.backend._clipboard_sequence = 123456
    queue_before = len(ci.queue)

    injected = json.loads(call_js(INJECT_AND_COPY_JS) or "{}")
    details["injectCopy"] = injected
    if "error" in injected:
        print("PROBE FAILED:", injected["error"])
        return 1
    pump(0.8)
    clip_after = _norm(QGuiApplication.clipboard().text())
    expected_after = _norm(injected["text"])
    queue_after = len(ci.queue)
    origin_after = ci.backend._clipboard_original
    seq_after = ci.backend._clipboard_sequence
    msg_after = json.loads(call_js(READ_COPY_MSG_JS) or "{}")
    details["afterPendingCopy"] = {
        "expected": expected_after, "clipboard": clip_after,
        "queueBefore": queue_before, "queueAfter": queue_after,
        "originalCleared": origin_after is None, "sequenceCleared": seq_after is None,
        "msg": msg_after.get("msg"),
    }
    checks += [
        ("2b 测试前提：复制前队列有 1 项待发送", queue_before == 1, queue_before),
        ("2b 注入 asr-result 后复制，剪贴板为最新结果框文本（含追加段）",
         clip_after == expected_after and "追加段" in clip_after,
         f"clipboard={clip_after!r} expected={expected_after!r}"),
        ("2b 等 800ms 后剪贴板未被自动输入覆盖", clip_after == expected_after,
         f"clipboard={clip_after!r}"),
        ("2b 待发送队列已被 cancel_pending 清空", queue_after == 0, queue_after),
        ("2b 剪贴板快照/序号已清空（不再恢复旧剪贴板）",
         origin_after is None and seq_after is None,
         f"original={origin_after!r} sequence={seq_after!r}"),
        ("2b 复制成功后近处提示仍为成功",
         msg_after.get("msg") == "已复制识别结果", msg_after.get("msg")),
    ]

    print(json.dumps(details, ensure_ascii=False, indent=2))
    print()
    ok = True
    for name, passed, detail in checks:
        mark = "PASS" if passed else "FAIL"
        extra = "" if passed else "   got=" + str(detail)
        print("  " + mark + "  " + name + extra)
        ok = ok and passed
    print()
    print("ALL PASS" if ok else "SOME FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
