# 设备探测阻塞主线程（KB-PERF-031）

> 日期：2026-11-18。架构评审发现，本轮已实施。

---

## 一、问题：首次打开设置页卡 0.33 秒

`core/device_manager.probe_devices()` 首次调用会在**调用线程**里做：

1. `import onnxruntime`（约 245 ms）
2. 起 `nvidia-smi` 子进程（约 55 ms，`timeout=6s`）
3. 解析输出、组装设备列表

而它的调用点在 `qt_web/api.py::_build_state()`——**跑在 Qt 主线程上**。
`_build_state()` 在启动时（`_later(0, ...)`）和配置替换时都会走。

### 1.1 实测（`tools/bench_device_probe.py`，干净进程）

| 场景 | 耗时 |
|---|---|
| **进程内无 onnxruntime** → `probe_devices()` 首次 | **332 ms** |
| 先 `import onnxruntime` → 之后 probe | 63 ms |
| 只跑 `nvidia-smi` | 55 ms |

**332 ms 在 Qt 主线程上就是可感知的卡顿。**

### 1.2 ⚠ 第一次测量測错了（必须记录）

我第一版探针在 `probe_devices()` 之前就 `import onnxruntime` 了，
于是 probe 复用了已导入的模块，只测到 **63 ms**，结论还写成「不值得异步化」。

**错在哪**：要测「首次调用的真实成本」，探针本身就不能提前付掉那部分成本。
修正后必须在**干净进程里先调 `probe_devices()`**。

> 教训：**测"首次开销"时，探针的所有前置 import 都会污染结果。**
> 分段计时要在同一个干净进程里按真实调用顺序走。

---

## 二、修法：缓存读取 + 后台预热 + 事件补推

### 2.1 core 层新增非阻塞读取

```python
def cached_selectable_devices() -> Optional[List[Dict]]:
    """**不触发探测**地取已缓存的设备列表；尚未探测过时返回 None。"""
    cache = _probe_cache
    if cache is None:
        return None
    devices = [cache["cpu"]]
    devices.extend(cache["gpus"])
    return devices
```

实测：**0.001 ms**，且不触发 `onnxruntime` 导入。

### 2.2 界面层只读缓存

```python
devices = [{"value": "cpu", "label": "CPU（处理器）"}]
cached = device_manager.cached_selectable_devices()
for d in (cached or [])[1:]:
    devices.append(...)
```

未预热时下拉框只有 CPU——**不是错误状态**，预热完成后会补上 GPU。

### 2.3 后台预热 + 事件补推

```python
_later(1500, self._warm_devices_async)   # 延后到界面立起来之后

def _warm_devices_async(self):
    def worker():
        from core import device_manager
        if device_manager.cached_selectable_devices() is not None:
            return                      # 已预热过（OCR 引擎先加载了）
        devices = device_manager.list_selectable_devices()
        payload = [...]
        _later(0, lambda: self._push({'type': 'ocr-devices', 'devices': payload}))
    threading.Thread(target=worker, name='DeviceWarmup', daemon=True).start()
```

**为什么要延后 1.5 s**：`tools/bench_warmup_interference.py` 实测，
后台 `import onnxruntime` 会因 **Python 导入锁**给主线程导 Qt 栈带来
**+41 ms（+20%）** 干扰。数值不大，但启动期本来就在抢时间，等界面立起来更稳。

### 2.4 前端只刷新下拉框，不动用户选择

```js
A.bridge.on('ocr-devices', function (msg) {
  const sel = A.qs('#set-device', root);
  if (!sel || !sel.isConnected || !Array.isArray(msg.devices)) return;
  const current = sel.value;
  sel.innerHTML = msg.devices.map(...).join('');
  // 保持用户已选设备；若已不可用（拔了显卡）则回落 CPU
  const stillThere = msg.devices.some(function (d) { return d.value === current; });
  sel.value = stillThere ? current : "cpu";
});
```

---

## 三、验证明细

- `tests/test_device_warmup.py`（12 项）+ `tools/reverse_check_device_warmup.py`（5 项，全 PASS）
- `cached_selectable_devices()` 实测 **0.001 ms**，`sys.modules` 里无 `onnxruntime`
- 连续 3 次 GUI 冒烟：`window_init_ms` = **760 / 893 / 782 ms**，9 项 `ok`

### 3.1 一次虚惊：启动变成 2273 ms

改完后第一次冒烟看到 `window_init_ms = 2273`（此前约 950），
我一度怀疑是预热线程拖慢了启动。

查证：
1. `tools/bench_warmup_interference.py` → 导入锁干扰只有 **+41 ms**，不足以解释；
2. 同一轮测试套件耗时从 42 s 涨到 **105 s**（机器明显在负载中）；
3. 负载消退后连测 3 次 → **760 / 893 / 782 ms**，比改动前还略快。

**结论：那次 2273 ms 是机器负载，不是代码问题。**
但为了稳妥仍然把预热延后到 1.5 s——**在没有证据证明无害时，保守选择延迟。**

### 3.2 又一次文档字符串假阳性（第 19 次）

`test_pushes_event` 最初写 `assertIn('ocr-devices', ast.unparse(func))`，
反向验证时把推送代码整段删掉，测试**仍然通过**——因为
`ast.unparse` **保留文档字符串**，而该函数的 docstring 里就写着
「完成后推 `ocr-devices`」。

改用 AST 提取真实 `_push({...})` 调用的 `'type'` 字段值再断言。

> 累计 19 次。**`ast.unparse` 不是"纯代码"——它保留 docstring。
> 要判断"有没有这个调用"，必须遍历 AST 的 `Call` 节点。**

---

## 四、语音 worker 降频：本轮**未做**（需要单独一轮实测）

评审里还有一项：语音 worker 主循环 `time.sleep(0.01)`（100 Hz 空转），
且每 5 秒用**两次** `reload_config()` 读同一个文件取两个值。

**没有动的原因**：
- 降频（`0.01 → 0.05`）会影响 `pipeline.tick()` 的调度粒度
  （帧排空每次最多 8 块、VAD 边界判定、静音自检、1 s heartbeat）；
- 本项目历史上**两次因为 VAD 时序改动丢字**（KB-ASR-015/016），
  这类改动必须配真实音频端到端验证（`tools/verify_worker_e2e.py` 只能覆盖识别，
  覆盖不了"首字延迟"和"边界丢字"）；
- 一次 `reload_config()` 取两个值、按 `st_mtime_ns` 决定是否重载——
  这两条是**零风险**的，可以单独先做。

**建议拆成两步**：
1. 先做零风险部分：合并两次 `reload_config()` + 用 mtime 短路；
2. 降频单独一轮，用真实录音测「首字延迟」与「句尾丢字」再决定。

---

## 五、进度

架构评审 20 项，已修 **17 项**。剩余 3 项：

| 项 | 前置条件 |
|---|---|
| 设置页切页签重建 1~7 个 pane + 订阅累积 | 需按 KB-WEB-009 回归动画（**风险最高**） |
| 语音 worker 降频 | 需真实音频测首字延迟/丢字（见 §4） |
| 主线程 `join` 最长 1.5 s | 需评估重选语义 |
| CSS 模糊层 / `no-frost` 覆盖不全 | **必须先采样帧时间** |