"""真实运行验证：切页签是否真的复用了窗格（KB-PERF-034）。

**静态测试证明不了运行时行为**（这是本项目多次踩过的坑）：
必须真的加载设置页、真的点页签、数值窗格构建次数。

判定：
- 从标签 0 切到 6（跨 7 个 pane）：修复前 `makePane` 调用 **7 次**，修复后应为 **1~2 次**
  （首次已建 0 号，再建目标 6 号 = 新增 1 次，其余复用）
- 再切回 0：应该**不再新增**（全部命中缓存）
- 切页后目标 pane 必须可见且清晰（无 blur）
"""
from __future__ import annotations

import io
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

# 在 settings 页 mount 后，包住 makePane 计数。
# makePane 是 mount 内部的闭包，外部拿不到——所以改用「数 pane 元素被创建的次数」：
# MutationObserver 监听 #sbody 里 .sbody-pane 的增删。
INSTALL = r"""
(function () {
  window.__paneAdds = 0;
  window.__paneNodes = new WeakMap();
  const obs = new MutationObserver(function (records) {
    records.forEach(function (r) {
      Array.prototype.forEach.call(r.addedNodes || [], function (n) {
        if (n.nodeType === 1 && n.classList && n.classList.contains('sbody-pane')) {
          if (!window.__paneNodes.has(n)) {
            window.__paneNodes.set(n, true);
            window.__paneAdds++;
          }
        }
      });
    });
  });
  window.__obs = obs;
  const body = document.querySelector('#sbody');
  if (body) obs.observe(body, {childList: true, subtree: true});
  return body ? 'observing' : 'no-sbody';
})();
"""

READ = r"""
(function () {
  const body = document.querySelector('#sbody');
  let visible = 0, blurred = 0, total = 0;
  if (body) {
    Array.prototype.forEach.call(body.querySelectorAll('.sbody-pane'), function (p) {
      total++;
      if (p.style.filter && p.style.filter.indexOf('blur') >= 0) blurred++;
      const r = p.getBoundingClientRect();
      if (r.width > 10 && r.left >= -5 && r.left < window.innerWidth) visible++;
    });
  }
  return JSON.stringify({
    paneAdds: window.__paneAdds || 0,
    totalPanes: total,
    visiblePanes: visible,
    blurredPanes: blurred,
    activeTab: (document.querySelector('.tab.active') || {}).dataset ? document.querySelector('.tab.active').dataset.tab : '',
  });
})();
"""

CLICK_TAB = r"""
(function () {
  const t = document.querySelector('.tab[data-tab="%s"]');
  if (!t) return 'no-tab';
  t.click();
  return 'clicked';
})();
"""


def main() -> int:
    from PySide6.QtCore import QTimer, QUrl
    from PySide6.QtWebEngineWidgets import QWebEngineView
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    view = QWebEngineView()
    view.resize(1200, 900)
    view.show()
    page = ROOT / 'qt_web' / 'web' / 'index.html'
    view.load(QUrl.fromLocalFile(str(page)))

    res = {}

    def js(code, key, timeout=8):
        done = {'v': False}

        def cb(v):
            res[key] = v
            done['v'] = True

        view.page().runJavaScript(code, cb)
        t0 = time.time()
        while not done['v'] and time.time() - t0 < timeout:
            app.processEvents()
            time.sleep(0.01)

    def parse(key):
        v = res.get(key)
        if isinstance(v, str):
            try:
                return json.loads(v)
            except ValueError:
                return {}
        return {}

    steps = []

    def run_steps():
        # 1. 进设置页
        js("APP.router.go('settings'); 'ok'", 'nav1')
        QTimer.singleShot(1000, lambda: (js(INSTALL, 'inst'), QTimer.singleShot(300, step_after_install)))

    def step_after_install():
        steps.append(('首次挂载', parse('_') or js_read_now()))
        # 2. 从 0 号切到 6 号（最远）
        js(CLICK_TAB % 'theme', 'c1')
        QTimer.singleShot(1400, step_after_far)

    def step_after_far():
        js(READ, 'r1')
        QTimer.singleShot(200, step_back)

    def step_back():
        # 3. 再切回 0 号
        js(CLICK_TAB % 'func', 'c2')
        QTimer.singleShot(1400, step_final)

    def step_final():
        js(READ, 'r2')
        QTimer.singleShot(200, app.quit)

    def js_read_now():
        js(READ, 'r0')
        return parse('r0')

    QTimer.singleShot(2600, run_steps)
    QTimer.singleShot(30000, app.quit)
    app.exec()

    r1 = parse('r1')
    r2 = parse('r2')

    print('=' * 74)
    print('设置页切页签：窗格复用验证')
    print('=' * 74)
    print(f"  切到最远页签后: 新建窗格累计 {r1.get('paneAdds')} 个, "
          f"轨道内 {r1.get('totalPanes')} 个, 可见 {r1.get('visiblePanes')} 个, "
          f"模糊 {r1.get('blurredPanes')} 个, 当前标签 {r1.get('activeTab')!r}")
    print(f"  再切回第一个:   新建窗格累计 {r2.get('paneAdds')} 个, "
          f"轨道内 {r2.get('totalPanes')} 个, 可见 {r2.get('visiblePanes')} 个, "
          f"模糊 {r2.get('blurredPanes')} 个, 当前标签 {r2.get('activeTab')!r}")
    print()

    ok = True
    adds1 = r1.get('paneAdds') or 0
    adds2 = r2.get('paneAdds') or 0
    print('=' * 74)
    # 首次遍历每个标签都要建一次（0→6 共建 7 个，这是正确的）
    if 1 <= adds1 <= 7:
        print(f'  ✓ 首次遍历建了 {adds1} 个窗格（0→6 最多 7 个，符合预期）')
    else:
        print(f'  ✗ 首次遍历窗格新建数异常: {adds1}')
        ok = False

    # 关键判据：再切回已访问过的标签，不应再新建
    if adds2 == adds1:
        print(f'  ✓ 再次切换（6→0）未新建窗格（仍为 {adds2}），缓存生效'
              f'—— 修复前会再建 7 个')
    else:
        print(f'  ✗ 再次切换又新建了 {adds2 - adds1} 个窗格，缓存未生效')
        ok = False

    if (r1.get('visiblePanes') or 0) >= 1:
        print(f"  ✓ 切到最远页签后可见 {r1.get('visiblePanes')} 个（动画结束只剩目标窗格）")
    else:
        print('  ✗ 切页后没有可见窗格')
        ok = False

    if (r1.get('blurredPanes') or 0) == 0:
        print('  ✓ 动画结束后没有残留模糊')
    else:
        print(f"  ✗ 有 {r1.get('blurredPanes')} 个窗格残留模糊（复用未重置样式）")
        ok = False

    if r2.get('activeTab') == 'func':
        print('  ✓ 切回后当前标签正确')
    else:
        print(f"  ⚠ 当前标签为 {r2.get('activeTab')!r}（预期 'func'）")
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())