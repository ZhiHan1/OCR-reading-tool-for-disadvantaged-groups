"""真实 QWebEngine 探针：自绘 tooltip 机制（P3）。

验证：
1. 初始没有 #tip-pop（懒创建），页面上有真实可聚焦的 .info-btn[data-tip]；
2. focus 立即显示：浮层挂 body、role=tooltip、textContent=dataset.tip、
   计算样式字号 ≥12.5px / fixed / z-index 10000 / pointer-events auto /
   user-select none / 位置在视口内且不压住触发按钮；
3. hover 延迟 400ms：mouseover 后 200ms 内仍隐藏，总时长 500ms 后显示；
4. Escape 隐藏；
5. scroll（capture）、click、page-changed 时隐藏。

写法纪律（KNOWLEDGE/frontend.md §11.1）：
- JS 开头 `const A = window.APP`；
- 等 `A.router.current()` 非空再导航；导航与断言分两次 runJavaScript；
- 返回值统一 JSON.stringify 包一层；用 processEvents 等回调。

运行：py -3.14 tools/probe_tooltip.py
"""
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PySide6.QtWidgets import QApplication  # noqa: E402

NAV_VOICE_JS = (
    "(()=>{const A=window.APP;"
    "A.router.go('voice_input',{animate:false});A.router.refresh();"
    "return 'navigated';})()"
)

PAGE_INFO_JS = (
    "JSON.stringify((function(){"
    "var btns=document.querySelectorAll('.info-btn[data-tip]');"
    "return {count:btns.length,"
    "hasPop:!!document.getElementById('tip-pop'),"
    "engineBtn:!!document.getElementById('asr-engine-info'),"
    "engineTip:document.getElementById('asr-engine-info')"
    "?document.getElementById('asr-engine-info').dataset.tip:''};"
    "})())"
)

FOCUS_AND_READ_JS = (
    "JSON.stringify((function(){"
    "var el=document.getElementById('asr-engine-info');"
    "if(!el) return {error:'no #asr-engine-info'};"
    "el.focus();"
    "var pop=document.getElementById('tip-pop');"
    "var focused=document.activeElement===el;"
    "if(!focused){el.dispatchEvent(new FocusEvent('focusin',{bubbles:true}));}"
    "if(!pop) return {error:'no #tip-pop after focus',focused:focused};"
    "var cs=getComputedStyle(pop);"
    "var r=pop.getBoundingClientRect();"
    "var tr=el.getBoundingClientRect();"
    "var desc=el.getAttribute('aria-describedby');"
    "return {focused:focused,hidden:pop.hidden,role:pop.getAttribute('role'),"
    "text:pop.textContent,expected:el.dataset.tip,"
    "ariaDescribedby:desc,"
    "parentIsBody:pop.parentElement===document.body,"
    "position:cs.position,zIndex:cs.zIndex,pointerEvents:cs.pointerEvents,"
    "fontSize:cs.fontSize,lineHeight:cs.lineHeight,maxWidth:cs.maxWidth,"
    "whiteSpace:cs.whiteSpace,userSelect:cs.userSelect,"
    "rect:{left:r.left,right:r.right,top:r.top,bottom:r.bottom},"
    "trigger:{left:tr.left,right:tr.right,top:tr.top,bottom:tr.bottom},"
    "vw:window.innerWidth,vh:window.innerHeight};"
    "})())"
)

READ_POP_JS = (
    "JSON.stringify((function(){"
    "var pop=document.getElementById('tip-pop');"
    "if(!pop) return {error:'no #tip-pop'};"
    "return {hidden:pop.hidden,text:pop.textContent,"
    "showClass:pop.classList.contains('show')};"
    "})())"
)

BLUR_JS = (
    "JSON.stringify((function(){"
    "if(document.activeElement&&document.activeElement.blur) document.activeElement.blur();"
    "var pop=document.getElementById('tip-pop');"
    "return {hidden:pop?pop.hidden:null};"
    "})())"
)

HOVER_JS = (
    "JSON.stringify((function(){"
    "if(document.activeElement&&document.activeElement.blur) document.activeElement.blur();"
    "var el=document.getElementById('asr-engine-info');"
    "if(!el) return {error:'no #asr-engine-info'};"
    "el.dispatchEvent(new MouseEvent('mouseover',{bubbles:true,cancelable:true,view:window,relatedTarget:document.body}));"
    "var pop=document.getElementById('tip-pop');"
    "return {hiddenNow:pop?pop.hidden:null,exists:!!pop};"
    "})())"
)

ESCAPE_JS = (
    "JSON.stringify((function(){"
    "document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true,cancelable:true}));"
    "var pop=document.getElementById('tip-pop');"
    "return {hidden:pop?pop.hidden:null};"
    "})())"
)

SCROLL_JS = (
    "JSON.stringify((function(){"
    "var el=document.getElementById('asr-engine-info');"
    "if(!el) return {error:'no #asr-engine-info'};"
    "if(document.activeElement&&document.activeElement.blur) document.activeElement.blur();"
    "el.focus();"
    "var before=document.getElementById('tip-pop');"
    "var shown=before?!before.hidden:false;"
    "document.dispatchEvent(new Event('scroll'));"
    "var pop=document.getElementById('tip-pop');"
    "return {shownBefore:shown,hiddenAfter:pop?pop.hidden:null};"
    "})())"
)

CLICK_JS = (
    "JSON.stringify((function(){"
    "var el=document.getElementById('asr-engine-info');"
    "if(!el) return {error:'no #asr-engine-info'};"
    "if(document.activeElement&&document.activeElement.blur) document.activeElement.blur();"
    "el.focus();"
    "var before=document.getElementById('tip-pop');"
    "var shown=before?!before.hidden:false;"
    "document.body.click();"
    "var pop=document.getElementById('tip-pop');"
    "return {shownBefore:shown,hiddenAfter:pop?pop.hidden:null};"
    "})())"
)

PAGE_CHANGED_JS = (
    "(()=>{const A=window.APP;"
    "A.router.go('settings',{animate:false});A.router.refresh();"
    "return 'navigated';})()"
)


def main():
    app = QApplication.instance() or QApplication(sys.argv)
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

    # 等 app.js 初始化完成（router.current() 非空再导航，见 §11.2）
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

    # 第 1 次：切页；之后：断言（KB-PERF-009）
    call_js(NAV_VOICE_JS)
    pump(1.0)
    page = json.loads(call_js(PAGE_INFO_JS) or "{}")
    if not page.get("engineBtn"):
        call_js(NAV_VOICE_JS)
        pump(0.8)
        page = json.loads(call_js(PAGE_INFO_JS) or "{}")
    if not page.get("engineBtn"):
        print("PROBE FAILED: no #asr-engine-info")
        return 1

    details = {"page": page}
    checks = [
        ("页面上存在真实 .info-btn[data-tip]", page["count"] > 0, page["count"]),
        ("初始未创建 #tip-pop（懒创建）", page["hasPop"] is False, page["hasPop"]),
        ("识别引擎 ⓘ 有 data-tip",
         "SenseVoice INT8" in (page.get("engineTip") or ""), page.get("engineTip")),
    ]

    # ---- focus 立即显示 ----
    focused = json.loads(call_js(FOCUS_AND_READ_JS) or "{}")
    details["focus"] = focused
    if "error" in focused:
        print("PROBE FAILED:", focused["error"])
        return 1
    rect = focused["rect"]
    trigger = focused["trigger"]
    vw, vh = focused["vw"], focused["vh"]
    checks += [
        ("focus 后按钮获得焦点", focused["focused"] is True, focused["focused"]),
        ("focus 立即显示（hidden=false）", focused["hidden"] is False, focused["hidden"]),
        ("浮层 role=tooltip", focused["role"] == "tooltip", focused["role"]),
        ("浮层挂在 document.body", focused["parentIsBody"] is True, focused["parentIsBody"]),
        ("textContent 等于 dataset.tip", focused["text"] == focused["expected"],
         (focused["text"], focused["expected"])),
        ("设置了 aria-describedby=tip-pop", focused["ariaDescribedby"] == "tip-pop",
         focused["ariaDescribedby"]),
        ("position=fixed", focused["position"] == "fixed", focused["position"]),
        ("z-index=10000", focused["zIndex"] == "10000", focused["zIndex"]),
        ("pointer-events=auto", focused["pointerEvents"] == "auto", focused["pointerEvents"]),
        ("正文 font-size ≥ 12.5px", float(focused["fontSize"].replace("px", "")) >= 12.5,
         focused["fontSize"]),
        ("line-height=1.5", focused["lineHeight"] in ("1.5", "18.75px"), focused["lineHeight"]),
        ("max-width=320px", focused["maxWidth"] == "320px", focused["maxWidth"]),
        ("white-space=normal", focused["whiteSpace"] == "normal", focused["whiteSpace"]),
        ("user-select=none（不放开文本选择）", focused["userSelect"] == "none",
         focused["userSelect"]),
        ("浮层在视口内（左右 8px 边距）",
         rect["left"] >= 8 - 1 and rect["right"] <= vw - 8 + 1,
         (rect["left"], rect["right"], vw)),
        ("浮层在视口内（上边 ≥ 0、下边 ≤ 视口）",
         rect["top"] >= 0 and rect["bottom"] <= vh + 1,
         (rect["top"], rect["bottom"], vh)),
        ("浮层位于触发按钮下方或上方（不压住按钮）",
         rect["top"] >= trigger["bottom"] - 1 or rect["bottom"] <= trigger["top"] + 1,
         (rect, trigger)),
    ]

    # ---- Escape 隐藏 ----
    call_js(BLUR_JS)
    focused2 = json.loads(call_js(FOCUS_AND_READ_JS) or "{}")
    before_escape = focused2.get("hidden") is False
    esc = json.loads(call_js(ESCAPE_JS) or "{}")
    details["escape"] = {"shownBefore": before_escape, "after": esc}
    checks.append(("Escape 后隐藏",
                   before_escape and esc.get("hidden") is True,
                   (before_escape, esc)))

    # ---- hover 延迟 400ms ----
    call_js(BLUR_JS)
    hover = json.loads(call_js(HOVER_JS) or "{}")
    details["hover"] = {"start": hover}
    if "error" in hover:
        print("PROBE FAILED:", hover["error"])
        return 1
    pump(0.2)
    at200 = json.loads(call_js(READ_POP_JS) or "{}")
    pump(0.3)
    at500 = json.loads(call_js(READ_POP_JS) or "{}")
    details["hover"]["at200"] = at200
    details["hover"]["at500"] = at500
    checks += [
        ("hover 初始不立即显示", hover.get("hiddenNow") is True, hover),
        ("hover 200ms 时仍隐藏（延迟 400ms）", at200.get("hidden") is True, at200),
        ("hover 500ms 后显示并带 show 类",
         at500.get("hidden") is False and at500.get("showClass") is True, at500),
        ("hover 显示文本为 data-tip",
         "SenseVoice INT8" in (at500.get("text") or ""), at500.get("text")),
    ]

    # ---- scroll（capture）隐藏 ----
    scroll = json.loads(call_js(SCROLL_JS) or "{}")
    details["scroll"] = scroll
    checks.append(("scroll 后隐藏",
                   scroll.get("shownBefore") is True and scroll.get("hiddenAfter") is True,
                   scroll))

    # ---- click 隐藏 ----
    click = json.loads(call_js(CLICK_JS) or "{}")
    details["click"] = click
    checks.append(("click 后隐藏",
                   click.get("shownBefore") is True and click.get("hiddenAfter") is True,
                   click))

    # ---- page-changed 隐藏 ----
    call_js(BLUR_JS)
    focus_before_nav = json.loads(call_js(FOCUS_AND_READ_JS) or "{}")
    shown_before_nav = focus_before_nav.get("hidden") is False
    call_js(PAGE_CHANGED_JS)
    pump(0.6)
    after_nav = json.loads(call_js(READ_POP_JS) or "{}")
    details["pageChanged"] = {"shownBefore": shown_before_nav, "after": after_nav}
    checks.append(("page-changed 后隐藏",
                   shown_before_nav and after_nav.get("hidden") is True,
                   (shown_before_nav, after_nav)))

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
