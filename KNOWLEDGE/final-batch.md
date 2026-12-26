# worker 降频、join 超时、毛玻璃覆盖（KB-PERF-035 / 036 / 037）

> 日期：2026-11-18。架构评审最后三项，**全部先测后改**。

---

## 一、worker 空闲降频（KB-PERF-035）

### 1.1 先测：降频会不会改变切分？

主循环 `time.sleep(0.01)` = 100 Hz 常驻唤醒。降频前必须回答：
**tick 变慢会不会让帧排空不及时、改变 VAD 切分、丢字？**

`tools/bench_worker_tickrate.py`：真实音频按**真实播放节奏**喂帧
（1024 样本/块 @16k = 64 ms），**真实 Silero VAD + 真实 TurnDetector**，
只把 `_transcribe` 换成桩（识别结果不影响切分）。

```
100 Hz:  语音段 [(0, 49280)]   首段提交 3.871 s   队列残留 0   溢出 False
 20 Hz:  语音段 [(0, 49280)]   首段提交 3.862 s   队列残留 0   溢出 False
```

- **切分逐毫秒相同**（都是 `[(0, 49280)]`）；
- 首段提交延迟差 **-10 ~ +44 ms**，不到一个音频块（64 ms）；
- 无队列积压、无溢出。

安全性推算也能印证：`tick()` 每次最多排空 **8 块**，20 Hz 时排空能力
= 160 块/秒，远大于 8~16 块/秒的产出量。

### 1.2 但采用**最保守方案**：只空闲降频

```python
ACTIVE_TICK_SECONDS = 0.01   # 录音中：100 Hz，与历史行为完全一致
IDLE_TICK_SECONDS = 0.05     # 空闲：20 Hz，唤醒次数降到 1/5

time.sleep(IDLE_TICK_SECONDS if not pipeline.active else ACTIVE_TICK_SECONDS)
```

虽然数据显示全时段降频也安全，但**录音路径一点不动**：
本项目两次因 VAD 时序改动丢字（KB-ASR-015/016），
"活跃路径零改动 + 空闲收益已拿到"是更好的取舍。

---

## 二、主线程 join 1.5 s（KB-PERF-036）

`controllers/scan_mode_controller._wait_for_thread_stop(timeout=1.5)`
在 `reselect_region` / `clear_region` 里被调用，而这两个入口来自
主线程的 `do_reselect_scan` / `do_clear_scan` → **可能卡界面 1.5 秒**。

**超时取值的依据**（而不是拍脑袋）：
扫描线程在循环里检查 `stop_event`，真正要等的是「当前这一帧 OCR 跑完」。
实测单帧（`tools/bench_ocr_device.py`）：

| 设备 | 单帧耗时 |
|---|---|
| CPU | 19 ~ 101 ms |
| CUDA | 19 ~ 48 ms |

1.5 s 相当于 **15~75 倍余量**，纯属白等。改为 **0.5 s**（仍有 5~25 倍余量），
超过 0.5 s 还没停的线程基本都是真卡住，再等也不会自己好。

### 2.1 明确**没有**改的一处

`qt_web/voice_session.py` 的 `p.waitForFinished(1500)` **保持不变**：

```python
# 不启动第二个采集进程，直到旧进程确认结束。
p.kill()
if not p.waitForFinished(1500) and p.state() != QProcess.NotRunning:
    self.process = p
    self._state('error', '旧录音未能结束，请再次按住说话重试')
```

它等的是**被 kill 的子进程真正退出**。缩短会导致两个采集进程同时打开麦克风
——比 1.5 秒等待严重得多。而且 1500 只是上限，被 kill 的进程通常几十毫秒就退出。

---

## 三、CSS 毛玻璃（KB-PERF-037）

### 3.1 先测：毛玻璃到底有多少开销

`tools/bench_frost_frames.py`：真实 QWebEngine，`requestAnimationFrame`
采样帧间隔，对比「默认」与「`html.no-frost`」下的切页：

| 模式 | 帧数 | p50 | p95 | 最大 | >32ms 占比 |
|---|---|---|---|---|---|
| 毛玻璃开（默认） | 66 | 16.7 ms | 33.4 ms | **66.7 ms** | **37.9%** |
| no-frost 关 | 75 | 16.7 ms | 33.4 ms | 33.4 ms | 29.3% |

**开销真实存在**（最大帧间隔 67 → 33 ms）。

### 3.2 但**不改视觉**——改成让开关全局生效

KB 明确记过「去掉修饰会糊成一片」的教训，毛玻璃是本项目核心视觉。
正确做法不是偷偷削弱它，而是让「关闭毛玻璃」这个**已有开关真正全局生效**。

原来有两处**写死**模糊，用户关了毛玻璃它们仍在付代价：

```css
/* pages.css:11  .modal-mask */
backdrop-filter: blur(6px);                     /* ← 写死 */
/* panels.css:147  .config-footer */
backdrop-filter: blur(10px);                    /* ← 写死 */
```

改成跟随 `--gb`（`html.no-frost` 会把 `--gb` 归零）：

```css
backdrop-filter: blur(var(--gb));
-webkit-backdrop-filter: blur(var(--gb));
```

### 3.3 顺手清理失效选择器

`light-overrides.css` 有 3 条 `.talk-btn` 规则，但 DOM 里**没有这个 class**
（语音按钮是 `C.btn(... id:'talk-btn')` → `class="btn primary"`，
JS 只 `classList.toggle("recording")`）：

- 前两条（base / `:hover`）与上面的 `.btn.primary` **完全重复且永不生效** → 删除；
- 第三条是「录音中」的亮色特例，语义明确 → 改成 `#talk-btn.recording` 让它真正生效。

---

## 四、验证

- `tests/test_worker_join_frost.py`（13 项，本轮新增）
- `tests/test_idle_reload.py` 的 `test_tick_granularity_untouched` **判据更新**：
  原来断言字面量 `time.sleep(0.01)`，现在循环用常量 →
  改为断言 `ACTIVE_TICK_SECONDS == 0.01` 且 sleep 受 `pipeline.active` 控制。
  **保护意图不变**（录音中不得降频）。
- `tools/reverse_check_final_batch.py`（7 项，全 PASS）：

```
① 录音中也降频（会碰 VAD 时序）        PASS
② 主循环写死 0.01（空闲不降频）        PASS
③ join 超时改回 1.5s                   PASS
④ 缩短语音子进程等待（会双进程采集）   PASS
⑤ modal-mask 改回写死 blur(6px)        PASS
⑥ config-footer 改回写死 blur(10px)    PASS
⑦ 恢复死规则 .talk-btn                 PASS
```

- 全量 **491 项测试通过**
- **真实音频端到端**：首次识别 0.29 s、无 torch、峰值 405 MB、
  识别结果 `'你好，今天天气很不错。'` → 降频没有碰坏识别链路
- GUI 冒烟通过（`window_init_ms` 850）、前端渲染 PASS
- 24 处 `?v=` bump：`20261118e` → **`20261118f`**

---

## 五、架构评审 20 项 — 全部完成

| 批次 | 内容 | 状态 |
|---|---|---|
| 1 | 热词拖入 torch（首次识别 9~11 s → 0.29~0.35 s，1.5 GB → 405 MB） | ✅ |
| 2 | 滑杆每像素写盘 + 测试连接冻结主线程 | ✅ |
| 3 | bridge 三缺陷 + 监听泄漏 + 首页 7 次重绘 | ✅ |
| 4 | 一次性识别竞态 + 3 处假成功 | ✅ |
| 5 | OCR 线程条件写反 + 推送无界/死信 | ✅ |
| 6 | 强制布局 + 假向量化（快 9.66×） | ✅ |
| 7 | 前端重复实现收敛 | ✅ |
| 8 | 设备探测阻塞（332 ms → 0.001 ms 缓存路径） | ✅ |
| 9 | worker 每 5 秒解析两遍 YAML（40 次读盘 → 0） | ✅ |
| 10 | 翻译卡「翻译中…」（重构漏改引用） | ✅ |
| 11 | 设置页窗格缓存 + 既有 `setText` 作用域 bug | ✅ |
| 12 | worker 空闲降频 + join 超时 + 毛玻璃覆盖 | ✅ |

**另有 3 个在过程中被发现的既有缺陷**（不在原评审清单里）：
`setText` 跨作用域 ReferenceError、`.talk-btn` 死 CSS 规则、
`history_manager` 假向量化。

### 全部 20+ 项改动的共同纪律

1. **先测后改**：每项都有 `tools/bench_*` 或 `tools/verify_*` 的实测数字；
2. **守门测试 + 反向验证**：回退修复后测试必须失败（共 40+ 项反向用例）；
3. **诚实记录**：测错的（OCR 线程收益、history 的"丢字 bug"）、
   不是问题的（定时器开销）、自己造成的（翻译卡死）都如实写进知识库。*