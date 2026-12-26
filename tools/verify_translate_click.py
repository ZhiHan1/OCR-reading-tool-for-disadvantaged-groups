"""真实点击验证：翻译页点「翻译」必须真的发出请求（KB-PERF-033）。

**为什么必须有这个测试**：
上一轮的语言表收敛把 `CODES` 删了却没改引用，导致点击时抛 ReferenceError，
`bridge.call` 从未执行，界面永远停在「翻译中…」。而当时的：
- 静态守门测试：只查「没有本地定义」，没查「引用能解析」→ 没拦住
- GUI 冒烟：只查渲染成功，**不点按钮** → 没拦住

所以必须真的起 QWebEngine、真的点按钮、真的看状态文字有没有推进。

判定：
- 点完之后状态不能停在「翻译中…」
- 且页面必须真的向后端发了 `translate` 请求（用桩替换 api.request 记录）
"""
from __future__ import annotations

import io
import json
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

# 注入到页面的探针：
# 1) 包住 bridge.call，记录被调用的 action
# 2) 把「翻译中…」状态记下来，点击后检查是否推进
PROBE_INSTALL = r"""
(function () {
  window.__calls = [];
  window.__errors = [];
  const orig = window.APP.bridge.call.bind(window.APP.bridge);
  window.APP.bridge.call = function (action, payload) {
    window.__calls.push(String(action));
    // translate 直接返回 pending，模拟后端已接手；同时推一条结果
    if (action === 'translate') {
      setTimeout(function () {
        window.APP.bridge.emit('translate-result', {ok: true, text: 'MOCK-TRANSLATED'});
      }, 50);
      return Promise.resolve({ok: true, pending: true});
    }
    return orig(action, payload);
  };
  window.addEventListener('error', function (e) { window.__errors.push(String(e.message)); });
  return 'installed';
})();
"""

CLICK_AND_READ = r"""
(function () {
  try {
    const input = document.querySelector('#tr-input');
    if (input) { input.value = 'hello world'; }
    const btn = document.querySelector('#tr-go');
    if (!btn) return JSON.stringify({error: '找不到 #tr-go'});
    btn.click();
    return JSON.stringify({
      clicked: true,
      statusRightAfter: (document.querySelector('#tr-status') || {}).textContent || '',
      calls: window.__calls || [],
      errors: window.__errors || [],
    });
  } catch (e) {
    return JSON.stringify({error: String(e && e.message || e)});
  }
})();
"""

READ_FINAL = r"""
JSON.stringify({
  status: (document.querySelector('#tr-status') || {}).textContent || '',
  output: (document.querySelector('#tr-output') || {}).value || '',
  calls: window.__calls || [],
  errors: window.__errors || [],
})
"""


def main() -> int:
    from PySide6.QtCore import QTimer, QUrl
    from PySide6.QtWebEngineWidgets import QWebEngineView
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    view = QWebEngineView()
    view.resize(1100, 800)
    view.show()

    results = {}
    page = ROOT / 'qt_web' / 'web' / 'index.html'
    if not page.is_file():
        print('找不到页面:', page)
        return 1
    view.load(QUrl.fromLocalFile(str(page)))

    def run_js(js, key):
        done = {'v': False}

        def cb(value):
            results[key] = value
            done['v'] = True

        view.page().runJavaScript(js, cb)
        t0 = time.time()
        while not done['v'] and time.time() - t0 < 10:
            app.processEvents()
            time.sleep(0.01)

    def step_install():
        run_js(PROBE_INSTALL, 'install')
        QTimer.singleShot(300, step_click)

    def step_click():
        run_js("APP.router.go('translate'); 'ok'", 'nav')
        QTimer.singleShot(900, step_click2)

    def step_click2():
        run_js(CLICK_AND_READ, 'click')
        QTimer.singleShot(900, step_final)

    def step_final():
        run_js(READ_FINAL, 'final')
        QTimer.singleShot(200, app.quit)

    def on_loaded(ok):
        results['loaded'] = ok
        # 等 app.js / 页面脚本全部就绪再装探针
        QTimer.singleShot(1500, step_install)

    view.loadFinished.connect(on_loaded)
    QTimer.singleShot(30000, app.quit)      # 兜底，防止挂死
    app.exec()

    click = {}
    final = {}
    try:
        if isinstance(results.get('click'), str):
            click = json.loads(results['click'])
        if isinstance(results.get('final'), str):
            final = json.loads(results['final'])
    except (ValueError, TypeError):
        pass

    print('=' * 74)
    print('真实点击「翻译」按钮')
    print('=' * 74)
    print(f"  点击时状态:   {click.get('statusRightAfter', '?')!r}")
    print(f"  点击后状态:   {final.get('status', '?')!r}")
    print(f"  输出框内容:   {final.get('output', '?')!r}")
    print(f"  发出的请求:   {final.get('calls', click.get('calls', []))}")
    print(f"  页面 JS 错误: {final.get('errors', click.get('errors', []))}")
    print()

    calls = final.get('calls') or click.get('calls') or []
    errors = final.get('errors') or click.get('errors') or []
    status = final.get('status') or click.get('statusRightAfter') or ''

    print('=' * 74)
    ok = True
    if errors:
        print(f'  ✗ 页面出现 JS 错误（正是卡死的原因）: {errors}')
        ok = False
    if 'translate' not in calls:
        print('  ✗ 没有真的发出 translate 请求 —— 界面会永远停在「翻译中」')
        ok = False
    else:
        print('  ✓ 真的发出了 translate 请求')
    if '翻译中' in status:
        print(f'  ✗ 状态卡在「翻译中」: {status!r}')
        ok = False
    else:
        print(f'  ✓ 状态已推进: {status!r}')
    if 'MOCK-TRANSLATED' in (final.get('output') or ''):
        print('  ✓ 结果正确回填到输出框')
    else:
        print(f'  ⚠ 输出框未回填（可能是选择器名不同）: {final.get("output")!r}')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())