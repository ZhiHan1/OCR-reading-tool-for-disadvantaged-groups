"""实测毛玻璃对帧时间的影响（KB-PERF-037）。

**用途**：判断「要不要动装饰模糊层」这个决定。KB 明确记过
「去掉修饰会糊成一片」的教训，所以**只有数据能证明有收益时才考虑**。

做法：起真实 QWebEngine，用 `requestAnimationFrame` 采样帧间隔，
分别测：
1. 默认（毛玻璃开）切页
2. `html.no-frost`（关毛玻璃）切页
对比最大帧间隔与 >32ms 帧占比（>32ms 即掉到 30fps 以下）。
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

SAMPLE_AND_SWITCH = r"""
(function () {
  window.__frames = [];
  const t0 = performance.now();
  function loop(t) {
    window.__frames.push(t);
    if (t - t0 < 1600) requestAnimationFrame(loop);
  }
  requestAnimationFrame(loop);
  setTimeout(function () { try { APP.router.go('settings'); } catch (e) {} }, 100);
  setTimeout(function () {
    try {
      const t = document.querySelector('.tab[data-tab="theme"]');
      if (t) t.click();
    } catch (e) {}
  }, 700);
  return 'started';
})();
"""

COLLECT = r"""
(function () {
  const f = window.__frames || [];
  const d = [];
  for (let i = 1; i < f.length; i++) d.push(f[i] - f[i - 1]);
  d.sort(function (a, b) { return a - b; });
  const p = function (q) { return d.length ? d[Math.floor(d.length * q)] : 0; };
  const over = d.filter(function (x) { return x > 32; }).length;
  return JSON.stringify({
    frames: d.length,
    p50: p(0.5), p95: p(0.95), max: d.length ? d[d.length - 1] : 0,
    over32: over,
    over32_ratio: d.length ? over / d.length : 0,
  });
})();
"""


def measure(view, app, no_frost: bool) -> dict:
    if no_frost:
        view.page().runJavaScript(
            "document.documentElement.classList.add('no-frost'); 'ok'", lambda _: None)
    else:
        view.page().runJavaScript(
            "document.documentElement.classList.remove('no-frost'); 'ok'", lambda _: None)

    res = {}

    def run(js, key):
        done = {'v': False}

        def cb(v):
            res[key] = v
            done['v'] = True

        view.page().runJavaScript(js, cb)
        t = time.time()
        while not done['v'] and time.time() - t < 8:
            app.processEvents()
            time.sleep(0.01)

    # 回到首页再切设置，保证每次都从同一个状态开始
    run("APP.router.go('home'); 'ok'", 'home')
    time.sleep(0.6)
    run(SAMPLE_AND_SWITCH, 'go')
    # 等采样窗口结束（1600ms + 余量）
    deadline = time.time() + 2.6
    while time.time() < deadline:
        app.processEvents()
        time.sleep(0.01)
    run(COLLECT, 'data')
    d = res.get('data')
    if isinstance(d, str):
        try:
            return json.loads(d)
        except ValueError:
            pass
    return {}


def main() -> int:
    from PySide6.QtCore import QUrl
    from PySide6.QtWebEngineWidgets import QWebEngineView
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    view = QWebEngineView()
    view.resize(1280, 900)
    view.show()
    page = ROOT / 'qt_web' / 'web' / 'index.html'
    view.load(QUrl.fromLocalFile(str(page)))

    loaded = {'v': False}
    view.loadFinished.connect(lambda ok: loaded.update(v=True))
    t = time.time()
    while not loaded['v'] and time.time() - t < 20:
        app.processEvents()
        time.sleep(0.01)
    # 等页面脚本就绪
    for _ in range(60):
        app.processEvents()
        time.sleep(0.02)

    print('=' * 76)
    print('毛玻璃对切页帧时间的影响')
    print('=' * 76)
    print(f'{"模式":<14} {"帧数":>6} {"p50":>8} {"p95":>8} {"最大":>8} {">32ms占比":>10}')
    print('-' * 76)

    rows = []
    for label, nf in (('毛玻璃开（默认）', False), ('no-frost 关', True)):
        d = measure(view, app, nf)
        rows.append((label, d))
        if not d:
            print(f'{label:<14} 采样失败')
            continue
        print(f'{label:<14} {d["frames"]:>6} {d["p50"]:>7.1f} '
              f'{d["p95"]:>7.1f} {d["max"]:>7.1f} {d["over32_ratio"] * 100:>9.1f}%')

    print()
    print('=' * 76)
    ok, nf = rows[0][1], rows[1][1]
    if not ok or not nf:
        print('  采样不足，无法结论')
        return 1
    gain = ok['max'] - nf['max']
    print(f"  关闭毛玻璃后：最大帧间隔 {ok['max']:.0f} → {nf['max']:.0f} ms "
          f"（省 {gain:.0f} ms）")
    print(f"                >32ms 帧占比 {ok['over32_ratio'] * 100:.1f}% → "
          f"{nf['over32_ratio'] * 100:.1f}%")
    print()
    if gain >= 20 or (ok['over32_ratio'] - nf['over32_ratio']) >= 0.1:
        print('  结论：毛玻璃确有可测开销 —— 但**不改视觉**，')
        print('        改为确保 no-frost 开关全局生效（用户可自行关闭）。')
    else:
        print('  结论：毛玻璃开销不显著，不需要动视觉。')
    return 0


if __name__ == '__main__':
    sys.exit(main())