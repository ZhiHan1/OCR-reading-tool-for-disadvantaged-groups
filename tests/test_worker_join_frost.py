"""worker 降频、join 超时、CSS 毛玻璃覆盖的守门测试（KB-PERF-035/036/037）。

**三项改动都先测后改**

### KB-PERF-035 worker 空闲降频
主循环 `time.sleep(0.01)` = 100 Hz 常驻唤醒。实测
（`tools/bench_worker_tickrate.py`，真实音频按真实节奏喂帧，真实 Silero VAD + TurnDetector）：

```
100 Hz: 语音段 [(0, 49280)]   首段提交 3.871 s   无积压
 20 Hz: 语音段 [(0, 49280)]   首段提交 3.862 s   无积压
```

切分**逐毫秒相同**、延迟差 -10~44 ms（不到一个音频块 64 ms）。
但采取**最保守方案**：录音中保持 100 Hz 一点不动，**只在空闲时**降到 20 Hz。

### KB-PERF-036 主线程 join 1.5 s
扫描线程在循环里检查 `stop_event`，真正要等的是「当前这一帧 OCR 跑完」。
实测单帧 CPU 19~101 ms / CUDA 19~48 ms，1.5 s 是 15~75 倍白等 → 降到 0.5 s。

### KB-PERF-037 CSS 毛玻璃
实测（`tools/bench_frost_frames.py`，rAF 采样切页）：

```
毛玻璃开: p95 33.4 ms  最大 66.7 ms  >32ms 占 37.9%
no-frost: p95 33.4 ms  最大 33.4 ms  >32ms 占 29.3%
```

**开销真实存在，但不改视觉**（KB 记过"去掉修饰会糊成一片"），
改为让 `no-frost` 开关**全局生效**：`.modal-mask` 与 `.config-footer`
原来写死 `blur(6px)` / `blur(10px)`，用户关了毛玻璃它们仍在付代价。
"""
import ast
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _read(*parts) -> str:
    return (ROOT.joinpath(*parts)).read_text(encoding='utf-8')


class WorkerIdleTickTest(unittest.TestCase):
    """守门 1：录音中 100 Hz 不变，空闲才降频。"""

    def test_constants_defined(self):
        src = _read('qt_web/voice_worker.py')
        self.assertIn('ACTIVE_TICK_SECONDS', src)
        self.assertIn('IDLE_TICK_SECONDS', src)

    def test_active_rate_unchanged(self):
        """录音中必须仍是 0.01（历史行为，改它会碰 VAD 时序）。"""
        src = _read('qt_web/voice_worker.py')
        m = re.search(r'ACTIVE_TICK_SECONDS\s*=\s*([\d.]+)', src)
        self.assertIsNotNone(m, '必须有 ACTIVE_TICK_SECONDS 常量')
        self.assertEqual(float(m.group(1)), 0.01,
                         '录音中 tick 必须保持 0.01（100 Hz）——'
                         'VAD 时序领域，改动须重新做真实音频验证')

    def test_idle_rate_relaxed(self):
        src = _read('qt_web/voice_worker.py')
        m = re.search(r'IDLE_TICK_SECONDS\s*=\s*([\d.]+)', src)
        self.assertIsNotNone(m)
        self.assertGreater(float(m.group(1)), 0.01,
                           '空闲频率必须比录音中更松')
        self.assertLessEqual(float(m.group(1)), 0.1,
                             '空闲也不能太松，否则停止响应变慢')

    def test_sleep_switches_on_active(self):
        src = _read('qt_web/voice_worker.py')
        idx = src.find('pipeline.tick()')
        self.assertGreaterEqual(idx, 0)
        block = src[idx:idx + 900]
        self.assertIn('pipeline.active', block,
                      '必须按 pipeline.active 选择间隔')
        self.assertIn('IDLE_TICK_SECONDS', block)
        self.assertIn('ACTIVE_TICK_SECONDS', block)

    def test_no_bare_constant_sleep(self):
        """不得再出现写死间隔的 time.sleep(0.01/0.05) 调用。

        ⚠ 判据注意：常量定义行里就有 `= 0.01`，所以只检查
        **`time.sleep(` 调用实参**，不检查全文（否则会命中常量定义）。
        """
        src = _read('qt_web/voice_worker.py')
        calls = re.findall(r'time\.sleep\(([^)]*)\)', src)
        for arg in calls:
            self.assertFalse(
                arg.strip().replace('.', '').isdigit(),
                f'主循环不能写死 time.sleep({arg.strip()})，必须走常量分支')
        self.assertTrue(calls, '应至少有一处 time.sleep 调用')


class ScanJoinTimeoutTest(unittest.TestCase):
    """守门 2：扫描线程 join 超时按实测 OCR 时长收紧。"""

    def test_timeout_is_reasonable(self):
        src = _read('controllers/scan_mode_controller.py')
        hits = [float(x) for x in re.findall(
            r'_wait_for_thread_stop\(timeout=([\d.]+)\)', src)]
        self.assertGreaterEqual(len(hits), 2, '应有 2 处调用')
        for t in hits:
            self.assertLessEqual(t, 0.6,
                                 f'join 超时 {t}s 过长：实测单帧 OCR 仅 19~101ms，'
                                 f'1.5s 是 15~75 倍白等')
            self.assertGreaterEqual(t, 0.3,
                                    f'join 超时 {t}s 太短：需覆盖一帧最慢 OCR')

    def test_rationale_documented(self):
        src = _read('controllers/scan_mode_controller.py')
        self.assertIn('bench_ocr_device', src,
                      '超时取值应注明实测依据，避免以后被随意改')

    def test_voice_session_not_changed(self):
        """语音那个 1500ms **不能动**：它等的是被 kill 的子进程真正退出，
        缩短会导致两个采集进程同时开麦克风。"""
        src = _read('qt_web/voice_session.py')
        self.assertIn('waitForFinished(1500)', src,
                      'voice_session 的 1500ms 是防止双进程采集的保险，不得缩短')


class FrostCoverageTest(unittest.TestCase):
    """守门 3：no-frost 必须全局生效（不能有写死的 blur）。"""

    def test_no_hardcoded_blur(self):
        offenders = []
        for name in ('pages.css', 'panels.css', 'components.css',
                     'layout.css', 'tokens.css'):
            src = _read('qt_web/web/css/' + name)
            for m in re.finditer(r'backdrop-filter:\s*blur\((\d+)px\)', src):
                offenders.append(f'{name}: blur({m.group(1)}px)')
        self.assertEqual(
            offenders, [],
            '不得写死 blur(Npx)：用户关了毛玻璃（--gb=0）这些仍在付代价。'
            '应统一用 blur(var(--gb))：\n' + '\n'.join(offenders))

    def test_uses_gb_variable(self):
        for name in ('pages.css', 'panels.css'):
            src = _read('qt_web/web/css/' + name)
            self.assertIn('blur(var(--gb))', src,
                          f'{name} 的模糊应跟随 --gb，才能被 no-frost 关掉')

    def test_no_frost_defines_gb_zero(self):
        src = _read('qt_web/web/css/tokens.css')
        self.assertIn('html.no-frost', src)
        self.assertRegex(src.replace(' ', ''),
                         r'html\.no-frost\{--gb:0px',
                         'no-frost 必须把 --gb 归零')

    def test_no_dead_talk_btn_selector(self):
        """`.talk-btn` 这个 class 在 DOM 里不存在（只有 #talk-btn）。"""
        src = _read('qt_web/web/css/light-overrides.css')
        self.assertNotIn('html[data-theme="light"] .talk-btn', src,
                         '.talk-btn class 不存在，该选择器永不生效（死规则）')

    def test_talk_btn_recording_uses_id(self):
        src = _read('qt_web/web/css/light-overrides.css')
        self.assertIn('#talk-btn.recording', src,
                      '录音中的亮色特例应挂在 #talk-btn.recording 上')


if __name__ == '__main__':
    unittest.main()