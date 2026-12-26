/* ============================================================
   可复用 UI 组件
   统一产出与参考模板一致的 HTML 片段与 class 名，保证样式零差异。
   所有页面都通过这些工厂拼装，避免重复手写结构。
   ============================================================ */
(function () {
  "use strict";

  const A = window.APP;
  const esc = A.esc;

  /* ---------- 基础按钮 ---------- */
  /* btn("触发", { tone:"primary", size:"sm", id:"x", attrs:'data-a="1"', disabled:true }) */
  function btn(label, o) {
    o = o || {};
    const cls = ["btn"];
    if (o.tone) cls.push(o.tone);
    if (o.size) cls.push(o.size);
    if (o.cls) cls.push(o.cls);
    let attrs = "";
    if (o.id) attrs += ' id="' + esc(o.id) + '"';
    if (o.attrs) attrs += " " + o.attrs;
    if (o.disabled) attrs += " disabled";
    if (o.title) attrs += ' title="' + esc(o.title) + '"';
    return "<button class=\"" + cls.join(" ") + "\"" + attrs + ">" + label + "</button>";
  }

  /* ---------- 分区标题 ---------- */
  function sectionHead(title, desc, style) {
    return (
      '<div class="section-head"' +
      (style ? ' style="' + style + '"' : "") +
      '><span class="st">' +
      esc(title) +
      "</span>" +
      (desc ? '<span class="sd">' + esc(desc) + "</span>" : "") +
      "</div>"
    );
  }

  /* ---------- 玻璃卡片 ---------- */
  function card(title, hint, body, o) {
    o = o || {};
    let html = '<div class="card' + (o.cls ? " " + o.cls : "") + '"' + (o.id ? ' id="' + esc(o.id) + '"' : "") + ">";
    if (title) html += '<div class="card-title">' + title + "</div>";
    if (hint) html += '<div class="card-hint">' + hint + "</div>";
    html += body || "";
    html += "</div>";
    return html;
  }

  /* ---------- 字段行 ---------- */
  /* field("语音来源", ctlHtml, { labelSmall:"支持 %Y%m%d", style:"..." }) */
  function field(label, ctl, o) {
    o = o || {};
    const small = o.labelSmall ? " <small>" + o.labelSmall + "</small>" : "";
    return (
      '<div class="field"' +
      (o.style ? ' style="' + o.style + '"' : "") +
      (o.id ? ' id="' + esc(o.id) + '"' : "") +
      ">" +
      '<span class="field-label">' +
      label +
      small +
      "</span>" +
      '<div class="field-ctl">' +
      ctl +
      "</div></div>"
    );
  }

  /* ---------- 开关行 ---------- */
  /* switchRow("功能1", true, { id:"sw-func1", key:"func1" }) */
  function switchRow(label, on, o) {
    o = o || {};
    return field(
      label,
      '<div class="switch' +
        (on ? " on" : "") +
        '"' +
        (o.id ? ' id="' + esc(o.id) + '"' : "") +
        (o.key ? ' data-switch-key="' + esc(o.key) + '"' : "") +
        "></div>"
    );
  }

  /* ---------- 数值输入行 ---------- */
  function inputRow(label, val, width, o) {
    o = o || {};
    return field(
      label,
      '<input class="select" style="width:' +
        (width || 100) +
        'px;min-width:0;text-align:center" value="' +
        esc(val) +
        '"' +
        (o.id ? ' id="' + esc(o.id) + '"' : "") +
        (o.type ? ' type="' + esc(o.type) + '"' : "") +
        (o.step ? ' step="' + esc(o.step) + '"' : "") +
        ">"
    );
  }

  /* ---------- 滑块行 ---------- */
  /* sliderRow("语速", -10, 10, 0, "0", { id:"sl-speed", dec:false }) */
  function sliderRow(label, min, max, val, display, o) {
    o = o || {};
    return field(
      label,
      '<input type="range" min="' +
        min +
        '" max="' +
        max +
        '" value="' +
        val +
        '"' +
        (o.id ? ' id="' + esc(o.id) + '"' : "") +
        (o.dec ? ' data-dec="1"' : "") +
        '><span class="range-val">' +
        esc(display == null ? val : display) +
        "</span>"
    );
  }

  /* ---------- 键帽行（热键设置） ---------- */
  /* keyRow("功能1 · 框选朗读", "F7", { key:"func1_trigger" }) */
  function keyRow(label, key, o) {
    o = o || {};
    return field(
      label,
      '<kbd class="cap"' +
        (o.key ? ' data-hotkey="' + esc(o.key) + '"' : "") +
        (o.id ? ' id="' + esc(o.id) + '"' : "") +
        ">" +
        esc(key) +
        "</kbd>"
    );
  }

  /* ---------- 徽章 ---------- */
  function badge(text, cls, id) {
    return (
      '<span class="badge ' +
      (cls || "idle") +
      '"' +
      (id ? ' id="' + esc(id) + '"' : "") +
      ">" +
      esc(text) +
      "</span>"
    );
  }

  /* ---------- 功能卡片（首页五个 OCR 卡片） ---------- */
  /* funcCard({ icon, tone, glow, name, desc, badge, badgeClass, badgeId, actions, hotkey }) */
  function funcCard(o) {
    return (
      '<div class="func-card" style="--glow:' +
      (o.glow || "var(--cyan)") +
      '">' +
      '<div class="func-top">' +
      '<div class="func-icon ' +
      (o.tone || "c") +
      '">' +
      (o.icon || "") +
      "</div>" +
      '<div class="func-meta">' +
      '<div class="func-name">' +
      esc(o.name) +
      "</div>" +
      '<div class="func-desc">' +
      esc(o.desc) +
      "</div>" +
      "</div>" +
      (o.badge ? badge(o.badge, o.badgeClass, o.badgeId) : "") +
      "</div>" +
      '<div class="func-foot">' +
      (o.actions || "") +
      '<span class="spacer"></span>' +
      (o.hotkey ? '<span class="hotkey-hint"><kbd>' + esc(o.hotkey) + "</kbd></span>" : "") +
      "</div></div>"
    );
  }

  /* ---------- 设置子分区 ---------- */
  function subsec(emoji, title, body, hint) {
    return (
      '<div class="subsec">' +
      '<div class="subsec-title"><span class="em">' +
      emoji +
      "</span>" +
      title +
      "</div>" +
      (hint ? '<div class="subsec-hint">' + hint + "</div>" : "") +
      body +
      "</div>"
    );
  }

  /* ---------- 说明图标（自绘 tooltip 触发器） ----------
     真实可聚焦按钮：鼠标悬停 400ms 显示、键盘聚焦立即显示；Esc 关闭。
     label 用于 aria-label（缺省用 text 或「说明」）。 */
  function info(text, label, o) {
    o = o || {};
    const aria = label || text || "说明";
    return (
      '<button type="button" class="info-btn"' +
      (o.id ? ' id="' + esc(o.id) + '"' : "") +
      ' data-tip="' + esc(text == null ? "" : text) + '"' +
      ' aria-label="' + esc(aria) + '">ⓘ</button>'
    );
  }

  /* ---------- 自绘 tooltip 机制（WCAG 1.4.13） ----------
     - 事件委托只挂 document（一次性、幂等）：router/modal 会整块替换 innerHTML；
     - 浮层 #tip-pop 懒创建并挂在 document.body，z-index 高于弹窗(200)与 toast(9999)；
     - 指针可移入浮层不消失（pointer-events:auto + mouseenter 保持）；
     - 不自动消失，Esc / 点击 / 滚动 / 切页时隐藏；focus 立即显示。 */
  const TIP_DELAY_MS = 400;
  const TIP_LEAVE_MS = 140;
  let tipsBound = false;
  let tipTimer = null;
  let tipHideTimer = null;

  function reduceMotion() {
    return !!(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
  }

  function clearTipTimer() {
    if (tipTimer !== null) {
      clearTimeout(tipTimer);
      tipTimer = null;
    }
  }

  function clearHideTimer() {
    if (tipHideTimer !== null) {
      clearTimeout(tipHideTimer);
      tipHideTimer = null;
    }
  }

  /* 清掉旧触发元素上的 aria-describedby，不长期持有 DOM 节点引用
     （router / modal 会整块替换 innerHTML，缓存节点会指向已脱离的旧 DOM）。 */
  function clearDescribed() {
    const old = document.querySelectorAll('[aria-describedby="tip-pop"]');
    for (let i = 0; i < old.length; i++) old[i].removeAttribute("aria-describedby");
  }

  /* 浮层懒创建：首次显示时才建并挂到 document.body，切页重建页面时不会丢。 */
  function tipPop() {
    let pop = document.getElementById("tip-pop");
    if (pop) return pop;
    pop = document.createElement("div");
    pop.id = "tip-pop";
    pop.setAttribute("role", "tooltip");
    pop.hidden = true;
    /* 指针移入浮层时保持显示，移出才隐藏（WCAG 1.4.13 hoverable） */
    pop.addEventListener("mouseenter", function () {
      clearHideTimer();
    });
    pop.addEventListener("mouseleave", function () {
      clearHideTimer();
      hideTip();
    });
    document.body.appendChild(pop);
    return pop;
  }

  function hideTip() {
    clearTipTimer();
    clearHideTimer();
    clearDescribed();
    const pop = document.getElementById("tip-pop");
    if (pop) {
      pop.classList.remove("show");
      pop.hidden = true;
    }
  }

  function placeTip(pop, el) {
    const r = el.getBoundingClientRect();
    const pr = pop.getBoundingClientRect();
    const margin = 8;
    const gap = 8;
    const vw = window.innerWidth || document.documentElement.clientWidth || 0;
    const vh = window.innerHeight || document.documentElement.clientHeight || 0;
    let left = r.left + (r.width - pr.width) / 2;
    left = Math.max(margin, Math.min(left, vw - pr.width - margin));
    let top = r.bottom + gap;
    if (top + pr.height > vh - margin && r.top - pr.height - gap >= margin) {
      top = r.top - pr.height - gap;
    }
    if (top < margin) top = margin;
    pop.style.left = Math.round(left) + "px";
    pop.style.top = Math.round(top) + "px";
  }

  function showTip(el) {
    if (!el || !el.isConnected) return;
    const text = el.dataset.tip;
    if (!text) return;
    clearTipTimer();
    clearHideTimer();
    const pop = tipPop();
    clearDescribed();
    pop.textContent = text;
    pop.hidden = false;
    pop.classList.remove("show");
    el.setAttribute("aria-describedby", "tip-pop");
    placeTip(pop, el);
    if (reduceMotion()) {
      pop.classList.add("show");
    } else {
      requestAnimationFrame(function () {
        if (!pop.hidden) pop.classList.add("show");
      });
    }
  }

  function scheduleTip(el) {
    clearTipTimer();
    tipTimer = setTimeout(function () {
      tipTimer = null;
      showTip(el);
    }, TIP_DELAY_MS);
  }

  function bindTips() {
    if (tipsBound) return;
    tipsBound = true;

    document.addEventListener("mouseover", function (e) {
      const el = e.target && e.target.closest ? e.target.closest("[data-tip]") : null;
      if (!el) return;
      if (e.relatedTarget && el.contains(e.relatedTarget)) return;
      clearHideTimer();
      const pop = document.getElementById("tip-pop");
      if (pop && !pop.hidden && el.getAttribute("aria-describedby") === "tip-pop") return;
      scheduleTip(el);
    });
    document.addEventListener("mouseout", function (e) {
      const el = e.target && e.target.closest ? e.target.closest("[data-tip]") : null;
      if (!el) return;
      const pop = document.getElementById("tip-pop");
      if (e.relatedTarget && (el.contains(e.relatedTarget) || (pop && pop.contains(e.relatedTarget)))) return;
      clearTipTimer();
      clearHideTimer();
      tipHideTimer = setTimeout(function () {
        tipHideTimer = null;
        hideTip();
      }, TIP_LEAVE_MS);
    });
    document.addEventListener("focusin", function (e) {
      const el = e.target && e.target.closest ? e.target.closest("[data-tip]") : null;
      if (!el) return;
      clearTipTimer();
      showTip(el);
    });
    document.addEventListener("focusout", function (e) {
      const el = e.target && e.target.closest ? e.target.closest("[data-tip]") : null;
      if (!el) return;
      if (e.relatedTarget && el.contains(e.relatedTarget)) return;
      hideTip();
    });
    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape") hideTip();
    });
    document.addEventListener("scroll", function () {
      hideTip();
    }, true);
    document.addEventListener("click", function () {
      hideTip();
    });
    if (A.bridge && A.bridge.on) {
      A.bridge.on("page-changed", function () {
        hideTip();
      });
    }
  }

  /* 第二个参数两种写法都支持：
     - 字符串：直接当 style（历史写法，保持兼容）
     - 对象：{ id, style, cls } —— 需要后续用 A.qs("#xxx") 改文字的提示必须给 id，
       否则会渲染出一个没有 id 的 div，页面里 A.qs("#xxx") 拿到 null，
       后面一句 textContent 赋值就会抛异常，把整个回调（含后续刷新逻辑）打断。 */
  function hintInline(text, o) {
    let id = "";
    let style = "";
    let cls = "";
    if (typeof o === "string") {
      style = o;
    } else if (o && typeof o === "object") {
      id = o.id || "";
      style = o.style || "";
      cls = o.cls || "";
    }
    return (
      '<div class="hint-inline' +
      (cls ? " " + esc(cls) : "") +
      '"' +
      (id ? ' id="' + esc(id) + '"' : "") +
      (style ? ' style="' + style + '"' : "") +
      ">" +
      text +
      "</div>"
    );
  }

  /* 底部操作行（保存/恢复默认） */
  function actionRow(html) {
    return '<div class="row mt-4" style="padding-top:16px;border-top:1px solid var(--line)">' + html + "</div>";
  }

  /* ---------- 语言下拉 ---------- */
  const LANGS = ["自动检测", "英语", "中文", "日语", "韩语", "法语", "德语", "西班牙语", "俄语"];

  /* 显示名 → 语言代码（与后端 core/language_utils.py 的 LANG_NAMES 一致）。
     **单一来源**（KB-PERF-030）：这张表原来在 translate.js（`CODES`）和
     settings.js（`LANG_CODES`）各抄一份，两处都得跟着后端一起改，
     漏改一处就会出现「设置页能选、翻译页不认」这类漂移。
     现在放在 LANGS 旁边——显示名列表与代码映射同源，改一处即可。 */
  const LANG_CODES = {
    自动检测: "auto",
    英语: "en",
    中文: "zh",
    日语: "ja",
    韩语: "ko",
    法语: "fr",
    德语: "de",
    西班牙语: "es",
    俄语: "ru",
  };

  /** 语言代码 → 显示名（未知代码回退「自动检测」）。 */
  function langName(code) {
    const hit = Object.keys(LANG_CODES).filter(function (k) {
      return LANG_CODES[k] === code;
    });
    return hit.length ? hit[0] : "自动检测";
  }

  /** 显示名 → 语言代码（未知回退 auto）。 */
  function langCode(name) {
    return LANG_CODES[name] || "auto";
  }

  function langOptions(selected) {
    return LANGS.map(function (l) {
      return '<option' + (l === selected ? " selected" : "") + ">" + esc(l) + "</option>";
    }).join("");
  }

  /* 状态文字的统一上色（KB-PERF-030）。
     `kind` 取值：ok / err / 其他（不上色）。
     原来 translate.js 与 tts.js 各写了一份**逐字相同**的 setStatus，
     settings.js 还有多处内联 `style.color = "var(--ink-green)"`。 */
  const STATUS_COLORS = {
    ok: "var(--ink-green)",
    err: "var(--ink-rose)",
  };

  /** 给状态元素设文字并按 kind 上色；el 为空时静默返回。 */
  function paintStatus(el, text, kind) {
    if (!el) return;
    el.textContent = text == null ? "" : String(text);
    el.style.color = STATUS_COLORS[kind] || "";
  }

  /* ---------- 通用行为绑定 ---------- */
  /* 开关点击切换、滑块数值显示、键帽点击反馈。
     页面若需要真实业务逻辑，自行监听 switchchange / rangechange 事件。 */
  function bindCommon(root) {
    root = root || document;

    A.qsa(".switch", root).forEach(function (sw) {
      if (sw.dataset.bound) return;
      sw.dataset.bound = "1";
      sw.addEventListener("click", function () {
        sw.classList.toggle("on");
        sw.dispatchEvent(
          new CustomEvent("switchchange", {
            bubbles: true,
            detail: { on: sw.classList.contains("on"), key: sw.dataset.switchKey || "" },
          })
        );
      });
    });

    A.qsa('input[type="range"]', root).forEach(function (r) {
      if (r.dataset.bound) return;
      r.dataset.bound = "1";
      const valEl = r.parentElement ? r.parentElement.querySelector(".range-val") : null;
      const fmt = function () {
        if (!valEl) return;
        let v = r.value;
        if (r.dataset.dec) v = (v / 100).toFixed(2);
        valEl.textContent = v;
      };
      fmt();
      r.addEventListener("input", function () {
        fmt();
        r.dispatchEvent(
          new CustomEvent("rangechange", { bubbles: true, detail: { value: Number(r.value) } })
        );
      });
    });

    /* 键帽默认只做视觉反馈；带 data-hotkey 的键帽由页面调用
       A.keys.bindCapture() 接管（见 pages/settings.js、pages/voice.js） */
    A.qsa("kbd.cap", root).forEach(function (k) {
      if (k.dataset.bound) return;
      if (k.dataset.hotkey) return; /* 真实录制键帽，跳过纯视觉反馈 */
      k.dataset.bound = "1";
      k.addEventListener("click", function () {
        if (k.dataset.capturing) return;
        const old = k.textContent;
        k.textContent = "按键…";
        setTimeout(function () {
          k.textContent = old;
        }, 900);
      });
    });
  }

  A.components = {
    btn: btn,
    sectionHead: sectionHead,
    card: card,
    field: field,
    switchRow: switchRow,
    inputRow: inputRow,
    sliderRow: sliderRow,
    keyRow: keyRow,
    badge: badge,
    funcCard: funcCard,
    subsec: subsec,
    info: info,
    bindTips: bindTips,
    hintInline: hintInline,
    actionRow: actionRow,
    langOptions: langOptions,
    LANG_CODES: LANG_CODES,
    langName: langName,
    langCode: langCode,
    paintStatus: paintStatus,
    STATUS_COLORS: STATUS_COLORS,
    LANGS: LANGS,
    bindCommon: bindCommon,
  };
})();
