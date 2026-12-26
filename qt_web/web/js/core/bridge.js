/* ============================================================
   Python 桥接层
   - 前端 → 后端：APP.bridge.call(action, payload) 返回 Promise
   - 后端 → 前端：APP.bridge.on(event, fn) 订阅推送
   通过 QWebChannel 通信；若在普通浏览器里打开（无 QWebChannel），
   自动降级为 mock 模式，方便单独调样式。
   ============================================================ */
(function () {
  "use strict";

  const A = window.APP;

  const handlers = {};   // event -> [fn]
  let api = null;        // QWebChannel 暴露的 Python 对象
  let readyResolve;
  let offline = false;

  /* 订阅作用域：页面每次 mount 都新建一个，切页时统一释放，
     避免反复进出页面累积重复处理器（否则一次事件会触发多次）。

     **必须用栈而不是单变量**（KB-PERF-024）：旧实现 `activeScope = scope`
     是覆盖写，第二次 `beginScope()` 会让第一次的作用域「孤儿化」——
     它的订阅再也无法被释放，正是内存泄漏的一个来源。
     栈底是最外层，栈顶是当前页面。 */
  const scopeStack = [];

  function currentScope() {
    return scopeStack.length ? scopeStack[scopeStack.length - 1] : null;
  }

  /** 把一个退订函数登记进当前作用域（桥订阅与 DOM 监听共用这一条通道）。 */
  function registerCleanup(off) {
    const scope = currentScope();
    if (scope) scope.push(off);
  }

  /* 各动作的超时（毫秒）。
     **为什么不再统一 20 s**（KB-PERF-038）：下面这些动作实测可能远超 20 秒，
     超时后前端已判失败，而后端完成时的回调被 `done` 静默丢弃——
     用户看到「失败」，配置其实已经生效了。属于最误导人的一类反馈。
       - 文件/目录选择：用户在对话框里想多久就想多久（null = 不超时）
       - 模型重新扫描：后端要**连扫两轮**才能发现新目录
       - 在线测试：真实网络请求（自定义 OpenAI 兼容接口可能很慢）
       - 导出 TTS：要合成整段音频并写文件
     其余动作保持 20 s。
     ⚠ 这两个常量必须放在**模块作用域**：写进 `bridge` 对象字面量里
     会变成 SyntaxError（对象字面量内不能声明 const），
     整个前端随之瘫痪——已在 KB-PERF-038 记录这次事故。 */
  const TIMEOUTS = {
    pick_folder: null,
    pick_file: null,
    export_config: null,
    scan_model_folders: 60000,
    test_online_model: 60000,
    test_online_config: 60000,
    tts_export: 60000,
    transcribe_file: 60000,
  };
  const DEFAULT_TIMEOUT = 20000;

  const bridge = {
    ready: new Promise(function (res) {
      readyResolve = res;
    }),

    isOffline: function () {
      return offline;
    },

    /* 开始一个订阅作用域，返回释放函数 */
    beginScope: function () {
      const scope = [];
      scopeStack.push(scope);
      return function () {
        for (let i = 0; i < scope.length; i++) {
          try {
            scope[i]();
          } catch (e) {
            /* 忽略 */
          }
        }
        const idx = scopeStack.indexOf(scope);
        if (idx >= 0) scopeStack.splice(idx, 1);
      };
    },

    /** 供 dom.js 的 A.onScoped 复用：把 DOM 监听的移除函数登记进当前作用域。 */
    registerCleanup: registerCleanup,

    /* ---- 事件订阅 ----
       返回值改为**退订函数**（KB-PERF-024）。
       旧实现返回 bridge 本身，调用方无法单独退订，只能靠页面作用域整体释放；
       改回 off 后既兼容「不用返回值」的既有代码，也让局部退订成为可能。 */
    on: function (evt, fn) {
      const list = (handlers[evt] = handlers[evt] || []);
      list.push(fn);

      const off = function () {
        const i = list.indexOf(fn);
        if (i >= 0) list.splice(i, 1);
      };
      registerCleanup(off);
      return off;
    },

    /* ---- 事件派发 ----
       **必须遍历快照**（KB-PERF-024）：旧实现直接遍历活数组，
       而 off() 用 splice 原地删除——若某个 handler 在回调里触发退订
       （例如回调里调 router.refresh() → disposeCurrent()），
       后面的 handler 会被跳过一格，表现为「某次事件少触发了一个订阅者」。 */
    emit: function (evt, payload) {
      const list = handlers[evt] || [];
      const snapshot = list.slice();
      for (let i = 0; i < snapshot.length; i++) {
        try {
          snapshot[i](payload);
        } catch (e) {
          console.error("[bridge] handler error on " + evt, e);
        }
      }
    },

    call: function (action, payload, opts) {
      return bridge.ready.then(function () {
        if (offline) return mock(action, payload);
        return new Promise(function (resolve, reject) {
          let done = false;
          /* 按动作取超时：`opts.timeout` 可覆盖，null = 不超时（选择器类）。 */
          const configured = (opts && opts.timeout !== undefined)
            ? opts.timeout
            : (Object.prototype.hasOwnProperty.call(TIMEOUTS, action)
              ? TIMEOUTS[action]
              : DEFAULT_TIMEOUT);
          const timer = configured == null ? null : setTimeout(function () {
            if (!done) {
              done = true;
              reject(new Error("后端超时: " + action));
            }
          }, configured);

          try {
            api.request(
              String(action),
              JSON.stringify(payload == null ? {} : payload),
              function (resultJson) {
                if (done) return;
                done = true;
                clearTimeout(timer);
                let data = null;
                try {
                  data = resultJson ? JSON.parse(resultJson) : null;
                } catch (e) {
                  data = { ok: false, error: "返回内容不是 JSON: " + resultJson };
                }
                resolve(data);
              }
            );
          } catch (e) {
            done = true;
            clearTimeout(timer);
            reject(e);
          }
        });
      });
    },
  };

  A.bridge = bridge;

  /* ---- mock：仅用于浏览器预览样式 ---- */
  function mock(action, payload) {
    console.log("[bridge:mock]", action, payload);
    if (action === "state") return Promise.resolve({ ok: true, state: {} });
    return Promise.resolve({ ok: true });
  }

  /* ---- 连接 ---- */
  function connect() {
    if (typeof QWebChannel === "undefined" || typeof qt === "undefined" || !qt.webChannelTransport) {
      offline = true;
      console.warn("[bridge] 未检测到 QWebChannel，进入离线预览模式");
      readyResolve();
      bridge.emit("offline");
      return;
    }

    new QWebChannel(qt.webChannelTransport, function (channel) {
      api = channel.objects.api;
      /* 路由通道：切页时告诉后端当前页（调节模型目录扫描频率） */
      if (channel.objects.nav) {
        try {
          A.nav = channel.objects.nav;
          if (A.nav.page) A.nav.page(A.router.current() || "home");
        } catch (e) {
          console.warn("[bridge] nav 通道不可用", e);
        }
      }
      if (!api) {
        offline = true;
        readyResolve();
        bridge.emit("offline");
        return;
      }

      /* 后端推送：统一走 event 信号，payload 是 JSON 字符串 */
      if (api.event) {
        api.event.connect(function (payloadJson) {
          let msg = null;
          try {
            msg = JSON.parse(payloadJson);
          } catch (e) {
            return;
          }
          if (msg && msg.type) bridge.emit(msg.type, msg);
        });
      }

      readyResolve();
      bridge.emit("ready");
    });
  }

  connect();
})();
