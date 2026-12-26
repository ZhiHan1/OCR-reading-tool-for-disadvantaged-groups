/* ============================================================
   DOM 工具
   轻量封装：查询、转义、事件绑定、HTML 片段拼接。
   ============================================================ */
(function () {
  "use strict";

  const A = window.APP;

  A.qs = function (sel, root) {
    return (root || document).querySelector(sel);
  };

  A.qsa = function (sel, root) {
    return Array.prototype.slice.call((root || document).querySelectorAll(sel));
  };

  /* HTML 转义：所有来自后端/用户输入的文本进模板前必须过一遍 */
  const ESC_MAP = {
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;",
  };
  A.esc = function (s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return ESC_MAP[c];
    });
  };

  A.on = function (node, ev, fn) {
    if (node) node.addEventListener(ev, fn);
    return node;
  };

  /* 带作用域的监听（KB-PERF-024）。
     `A.on` 只是裸 addEventListener，**注册不到页面作用域里**，
     所以挂在 window / document 上的监听（例如语音页的 blur、
     visibilitychange）在切页后永远留着，闭包还扣着整页 DOM ——
     每进一次页面就泄漏一份，而且一次 blur 会触发多次 stopRec。

     `A.onScoped` 在登记监听的同时把 removeEventListener 压进
     当前页面作用域，切页时由 bridge 的作用域统一释放。 */
  A.onScoped = function (node, ev, fn, options) {
    if (!node) return node;
    node.addEventListener(ev, fn, options);
    const off = function () {
      try {
        node.removeEventListener(ev, fn, options);
      } catch (e) {
        /* 节点已销毁时忽略 */
      }
    };
    if (A.bridge && typeof A.bridge.registerCleanup === "function") {
      A.bridge.registerCleanup(off);
    }
    return node;
  };

  /* 数值格式化 */
  A.fixed = function (v, n) {
    const num = Number(v);
    return isNaN(num) ? "0" : num.toFixed(n == null ? 2 : n);
  };

  /* 选中滑块：把 pill 平移到目标元素（侧边栏导航 / 设置页签共用） */
  A.movePill = function (pill, el, animate) {
    if (!pill || !el) return;
    if (animate === false) pill.style.transition = "none";
    pill.style.transform = "translate(" + el.offsetLeft + "px, " + el.offsetTop + "px)";
    pill.style.width = el.offsetWidth + "px";
    pill.style.height = el.offsetHeight + "px";
    if (animate === false) {
      void pill.offsetWidth; // 强制回流，避免首次定位出现滑动
      pill.style.transition = "";
    }
  };
})();
