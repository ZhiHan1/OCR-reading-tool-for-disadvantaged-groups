# OCR 线程上限、推送记录上限与死信推送（KB-PERF-026 / KB-PERF-027）

> 日期：2026-11-17/18。架构评审发现，本轮已实施。

---

## 一、OCR 线程上限条件写反（KB-PERF-026）

### 1.1 问题

`core/ocr_engine.py::_build_params`：

```python
# 线程数只对 CPU 有意义：GPU 推理时开多线程反而会和 CUDA 抢调度
if device_id != "cpu" and self.intra_op_num_threads > 0:   # ← 与注释完全相反
    params["EngineConfig.onnxruntime.intra_op_num_threads"] = self.intra_op_num_threads
    params["EngineConfig.onnxruntime.inter_op_num_threads"] = 1
```

注释说「线程数只对 CPU 有意义」，条件却**排除了 CPU**。后果：

- **CPU 模式从不设置** `intra_op_num_threads` → rapidocr 走默认 `-1` = 开满所有核心；
- GPU 模式反而被设置了（而那里根本不需要）。

`defaults.yaml` 里 `ocr.device: cpu` 是默认值，所以**绝大多数用户从没享受过这个优化**。

### 1.2 键名核实（关键，不能想当然）

修复前必须先证明参数路径有效，否则改了也是白改（这正是本轮在修的那类 bug）。
查 rapidocr 2.x 源码：

```
rapidocr/inference_engine/onnxruntime/main.py:67
    sess_opt = self._init_sess_opts(cfg.engine_cfg)
rapidocr/inference_engine/onnxruntime/main.py:85-87
    intra_op_num_threads = cfg.get("intra_op_num_threads", -1)
    if intra_op_num_threads != -1 and 1 <= intra_op_num_threads <= cpu_nums:
        sess_opt.intra_op_num_threads = intra_op_num_threads
rapidocr/main.py:69
    cfg.Det.engine_cfg = cfg.EngineConfig[cfg.Det.engine_type.value]
```

`engine_cfg` 就是 `EngineConfig[engine_type]`，所以
**`EngineConfig.onnxruntime.intra_op_num_threads` 是正确路径**。已实测确认（见 1.4）。

### 1.3 修法

```python
if device_id == "cpu" and self.intra_op_num_threads > 0:
```

### 1.4 实测结果：**收益几乎为零（必须如实记录）**

`tools/bench_ocr_threads.py`（CPU 模式，Win32 `GetProcessMemoryInfo` 取真实 WS/commit）：

| 线程数 | 峰值 WS | 峰值 commit | 加载 | 单帧中位 |
|---|---|---|---|---|
| 4 | 203 MB | 658 MB | 0.95 s | 97.1 ms |
| 默认(-1) | 204 MB | 660 MB | 0.86 s | 101.1 ms |

**省 1 MB 内存、快 4 ms**——都在噪声范围内。

> ⚠ **KB-PERF-005 声称「限制到 4 线程后峰值 CPU/内存明显下降」，
> 在当前 rapidocr + onnxruntime 版本上复现不出来。**
> 原因推测：现代 ORT 的线程池是按需创建的，不像旧版 OpenBLAS 那样
> 一开始就按核数预留工作区（那个 500 MB 的现象是真实存在过的，见 KB-PERF-005，
> 但那是 numpy/OpenBLAS，不是 ORT 的 intra_op 线程池）。

**那为什么还保留这个修复？**

1. 条件是**客观上写错的**，与它自己的注释矛盾——不修就是留一个「说的和做的不一样」；
2. 在多核机器 + 大图场景下，限制 intra_op 线程仍可能有意义（本轮没测这个场景）；
3. 实测没有变差（4 ms 属噪声）。

**但绝不声称这是性能优化。** 它是「修正一个从未生效的配置」。

---

## 二、`_pushed` 无界增长（KB-PERF-027）

```python
# 修复前
_pushed = []
def _push(self, msg):
    _pushed.append(msg)          # 每条推送永久留一份 dict
    self.event.emit(...)
```

扫描模式下 `push_status` **每帧一条**（0.3~0.4 s/帧），长时间扫描持续增长。
它只用于调试观察，没有任何消费方（唯一引用它的测试还自己 monkeypatch 了 `_push`）。

**修法**：

```python
_PUSH_HISTORY_MAX = 200
_pushed = collections.deque(maxlen=_PUSH_HISTORY_MAX)
```

`deque.append` 与 `list.append` 兼容，测试里 `api._pushed.append(payload)` 不用改。

---

## 三、两条死信推送（KB-PERF-027）

```python
# 修复前
def _push_running(self):
    flags = self._mode_flags("is_running", SCAN_ATTRS)
    self._push({"type": "running", **flags})              # ← 前端 0 处订阅
    for mode, running in flags.items():
        self._push({"type": "scan-state", "mode": mode, "running": running})

def _push_regions(self):
    flags = self._mode_flags("has_region")
    self._push({"type": "regions", **flags})              # ← 前端 0 处订阅
    for mode, has_region in flags.items():
        self._push({"type": "region-changed", ...})
```

全仓 `bridge.on('running')` / `bridge.on('regions')` **命中 0 处**（已用测试锁住这个前提）。
一次「启动」原本发 **9 条**推送，其中 2 条白走一次 QWebChannel 序列化 + `JSON.parse`。

**修法**：删掉两条聚合推送，保留逐模式推送（前端只吃后者）。

---

## 四、守门测试与反向验证

`tests/test_ocr_threads_and_push.py`（10 项）+ `tools/reverse_check_ocr_push.py`（4 项，全 PASS）。

另有两个实测脚本：
- `tools/verify_ocr_threads.py` —— 证明参数在 CPU 时真的写入、GPU 时不写、`threads=0` 时不写；
- `tools/bench_ocr_threads.py` —— 内存/耗时实测（结论见 1.4）。

### 4.1 两个测试写法坑（第 14、15 次）

**坑 1：断言「函数里不出现 'running'」会误伤合法字段**
`scan-state` 的负载里本来就有 `{'running': running}`。改为 **AST 取出所有
`_push({...})` 的 `'type'` 值**再判断。

**坑 2：按字符窗口搜条件会定位到别处**
`intra_op_num_threads` 在 `__init__` 的注释里也出现，`src[idx-1200:idx]`
截到的是构造函数。改为 **AST 找到「给该参数赋值的 if 语句」再取 `test` 表达式**。

> 累计第 15 次踩「验证代码结构用文本匹配」的坑。
> **要判断"代码做了什么"，一律用 AST；文本匹配只配用于用户可见输出。**

---

## 五、对既有结论的修正

| 文档 | 原结论 | 修正 |
|---|---|---|
| KB-PERF-005 | 限制 OCR 到 4 线程后「峰值 CPU/内存明显下降」 | 实测 **204→203 MB、101→97 ms**，收益在噪声内。旧结论在当前 rapidocr 版本上**不成立**；且该优化因条件写反**从未在 CPU 上生效过** |

---

## 六、遗留项（2026-12-23 复核：已清零）

> 2026-12-23 复核：下表条目均已落地或有意保留（KB-PERF-026/027 见 §一~§三，已实施）。

| 项 | 说明 |
|---|---|
| 设置页切页签重建 1~7 个 pane + 订阅累积 | 已修（KB-PERF-034，`qt_web/web/js/pages/settings.js:1370,1392-1398`） |
| `groupRows` 排序反复 `getBoundingClientRect` | 已修（KB-PERF-028，`qt_web/web/js/router.js:60-66`） |
| CSS 模糊层 / `no-frost` 覆盖不全 / `.talk-btn` 死规则 | 已修（KB-PERF-037，`tokens.css:205`、`pages.css:11`、`panels.css:147-148`、`light-overrides.css:43`） |
| 前端重复实现约 120~150 行 | 部分已修（KB-PERF-030）；剩余 `<option>` 构建 4 处有意不做（`refactor-batch.md` §七） |
| 语音 worker 100 Hz 空转 + 每 5 秒两次 `reload_config` | 已修（KB-PERF-032/035，`qt_web/voice_worker.py:100-104,112-153`；活动期 100 Hz 有意保留） |
| 主线程 `join` / `waitForFinished` 最长 1.5 s | 扫描线程 join 已 1.5→0.5 s（KB-PERF-036，`controllers/scan_mode_controller.py:272,314`）；`qt_web/voice_session.py:89` 的 `waitForFinished(1500)` 有意保留 |
| `history_manager` 用 NumPy 做假向量化 | 已修（KB-PERF-029，`core/history_manager.py:5-24`） |
| `device_manager` 在调用线程跑 `nvidia-smi` | 主线程路径已绕开（KB-PERF-031，`qt_web/api.py:115-134,1250-1264`，`core/device_manager.py:278-295`） |
