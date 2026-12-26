# 语音 worker 配置热重载优化（KB-PERF-032）

> 日期：2026-11-18。架构评审发现，本轮**只做零风险部分**。

---

## 一、问题：每 5 秒解析两遍同一份 YAML

`qt_web/voice_worker.py` 主循环里：

```python
if now >= next_idle_refresh:
    next_idle_refresh = now + IDLE_REFRESH_SECONDS
    updated = _idle_exit_seconds(reload=True, fallback=idle_exit)        # reload_config() ①
    ...
    unload_updated = _idle_release_seconds(reload=True, fallback=idle_release)  # reload_config() ②
```

两个函数各自内部调 `reload_config()`，**把整份 config.yaml 读盘 + 解析一遍**，
而目的只是取两个整数（`asr.idle_exit_seconds` / `asr.idle_release_seconds`）。

配置**大多数时间根本没变**，这两次解析是纯浪费。

---

## 二、修法：合并读取 + mtime 短路

```python
_IDLE_MTIME = None

def _config_mtime():
    """当前 config.yaml 的 mtime（拿不到时返回 None）。"""
    path = getattr(get_config(), 'config_path', None)
    return path.stat().st_mtime_ns if path else None

def _reload_idle_settings(fallback_exit=300, fallback_release=0):
    """**一次**读取配置，返回 (idle_exit, idle_release)，文件未变时直接用内存值。"""
    global _IDLE_MTIME
    try:
        mtime = _config_mtime()
        if mtime is not None and _IDLE_MTIME == mtime:
            cfg = get_config()          # 内存里的已是最新，无需读盘
        else:
            cfg = reload_config()
            _IDLE_MTIME = mtime
        exit_s = max(0, int(cfg.get("asr", "idle_exit_seconds", default=fallback_exit)))
        release_s = max(0, int(cfg.get("asr", "idle_release_seconds", default=fallback_release)))
        return exit_s, release_s
    except Exception:
        return fallback_exit, fallback_release
```

主循环改为一次调用拿两个值。

**为什么用 `st_mtime_ns` 而不是秒级**：用户在设置页快速连续保存两次，
秒级 mtime 可能相同 → 漏掉第二次改动。

---

## 三、实测收益（`tools/bench_idle_reload.py`，20 轮轮询）

| | reload_config 调用 | 耗时 |
|---|---|---|
| 原实现 | **40 次** | 40.19 ms |
| 新实现 | **0 次**（mtime 未变） | **0.33 ms** |

取值完全一致：原 `(0, 0)` / 新 `(0, 0)`。
即**稳态下完全不读盘**，只有用户真的改了配置才读。

---

## 四、为什么这算「零风险」

它只改变**多久读一次盘**，**不碰**以下任何一项：

- `pipeline.tick()` 的调度粒度
- `time.sleep(0.01)`（主循环仍是 100 Hz，一字未改）
- VAD 边界判定（`DELAYED_OUTPUT` / `_vad_is_delayed()`）
- 帧排空（每次最多 8 块）
- 静音自检、1 s heartbeat

**这几项才是会丢字的地方**，本项目已经因为 VAD 时序问题丢过两次字
（KB-ASR-015/016）。所以降频（`sleep(0.01) → 0.05`）**没有做**——
那必须配真实录音测「首字延迟」与「句尾丢字」，`verify_worker_e2e.py`
只覆盖识别正确性，覆盖不了这两个。

---

## 五、验证

- `tests/test_idle_reload.py`（12 项）
- `tools/reverse_check_idle_reload.py`（4 项，全 PASS）
- 全量 **452 项测试通过**
- **真实音频端到端**（`tools/verify_worker_e2e.py`）：
  ```
  首次识别 0.34 s | 二次识别 0.15 s | torch 未加载 | 峰值 WS 406 MB
  识别结果：'你好，今天天气很不错。'
  ```
  → 确认没有碰坏识别链路。

### 5.1 顺带调整了一条既有守门测试

`tests/test_config_output.py::test_voice_worker_refreshes_periodically`
原来断言源码里有字面量 `reload=True`（用来证明"确实在热重载"）。
本次重构后这个字面量消失了，但**机制仍在**，所以把判据改成：

```python
self.assertIn('_reload_idle_settings', source)
self.assertIn('reload_config', source, '必须真的重新读盘（不是只读内存缓存）')
```

新判据更准确——它守的是「会重新读盘」这个事实，而不是某段字面量。

---

## 六、主循环降频与遗留项（2026-12-23 复核：已清零）

> 2026-12-23 复核：下表条目均已落地或有意保留（见各条括号内 KB 编号与文件:行号）。

| 项 | 状态 | 为什么 |
|---|---|---|
| `sleep(0.01) → 0.05`（100 Hz → 20 Hz） | 已修（KB-PERF-032/035，`qt_web/voice_worker.py:100-104,112-153`；仅空闲期 20 Hz，活动期 100 Hz 有意保留） | 影响 tick 调度粒度，需真实音频测首字延迟/丢字 |
| 主线程 `join` 最长 1.5 s | 扫描线程 join 已 1.5→0.5 s（KB-PERF-036，`controllers/scan_mode_controller.py:272,314`）；`qt_web/voice_session.py:89` 的 `waitForFinished(1500)` 有意保留 | 需评估重选语义（改错会双线程） |
| 设置页切页签重建 pane | 已修（KB-PERF-034，`qt_web/web/js/pages/settings.js:1370,1392-1398`） | 需按 KB-WEB-009 回归动画 |
| CSS 模糊层 / `no-frost` | 已修（KB-PERF-037，`tokens.css:205`、`pages.css:11`、`panels.css:147-148`、`light-overrides.css:43`） | 必须先采样帧时间 |

---

## 七、进度

架构评审 20 项，**已修 18 项**（本轮为 worker 零风险部分）。
剩余 4 项都带前置依赖，需要单独一轮实测或动画回归。