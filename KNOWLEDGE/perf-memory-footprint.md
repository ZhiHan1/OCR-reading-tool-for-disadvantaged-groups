# 完整内存账单与两次测量错误（KB-PERF-018）

> 日期：2026-11-17。用户反馈：**「实际内存占用不止 300 多 MB，应该还拉起了其他东西。」**
>
> **用户是对的。** 本文给出完整账单，并记录我在测量中犯的两个错误。

---

## 1. 完整账单（Win32 `GetProcessMemoryInfo` 口径）

### 1.1 应用自身（不含语音）

| 进程 | 工作集 WS | 提交 |
|---|---|---|
| 主进程（Python + PySide6 + QtWebEngine + onnxruntime） | 304 MB | 434 MB |
| `QtWebEngineProcess.exe`（Chromium 渲染子进程） | 84 MB | 28 MB |
| **合计** | **389 MB** | **464 MB** |

### 1.2 语音 worker（真实启动 `python -m qt_web.voice_worker`）

| 状态 | WS | 提交 |
|---|---|---|
| 刚启动（未加载模型） | 42 MB | **121 MB** |
| 模型已加载（SenseVoice） | 344 MB | **416 MB** |
| `release` 后（暖进程档） | 68 MB | 524 MB※ |

※ release 后提交不降反升是 pagefile 记账现象，真正要看的 WS 降了 276 MB。

### 1.3 总计

| | WS | 提交 |
|---|---|---|
| 应用 + 语音（模型加载态） | **733 MB** | **880 MB** |

**所以「不止 300 多 MB」是对的：应用自己就 389 MB。**

---

## 2. 「其他东西」到底是什么

### 2.1 主进程加载的模块（216 个，映像合计 686 MB）

| 模块 | 映像大小 | 说明 |
|---|---|---|
| `Qt6WebEngineCore.dll` | **195.9 MB** | Chromium 引擎，界面是 QWebEngineView |
| `nvgpucomp64.dll` | **94.1 MB** | NVIDIA GPU 编译器 |
| `nvwgf2umx.dll` | **85.6 MB** | NVIDIA D3D 驱动 |
| `nvd3dumx.dll` | 41.4 MB | NVIDIA D3D 用户态 |
| `libscipy_openblas64_*.dll` | 19.7 MB | numpy 的 BLAS |
| `onnxruntime_pybind11_state.pyd` | 15.7 MB | OCR 用的推理运行时 |

**按来源**：NVIDIA 相关 **236 MB**（与 KB-PERF-007 记录的 232.7 MB 吻合）、
Qt/PySide6 239 MB、Windows 系统 41 MB。

> 这些是**映像大小**（映射到地址空间），不等于全部驻留内存；
> 实际 WS 只有 304 MB，因为大部分页是共享/按需载入。

### 2.2 结论

- **Chromium（QtWebEngine）** 与 **NVIDIA 驱动**是主进程内存的两大来源；
- 它们是「界面用网页做」和「用独立显卡合成窗口」的固有成本，
  不是 bug，也不是本项目加载了多余的东西。

---

## 3. 这两个压不下去（都实测过）

### 3.1 Chromium 参数：全部无效

| 参数 | 合计 WS | 与默认差 |
|---|---|---|
| 默认 | 389 MB | — |
| V8 堆限 64MB | 387 MB | −2 MB |
| 限制渲染进程数=1 | 386 MB | −2 MB |
| 关后台网络+扩展 | 390 MB | +1 MB |
| 组合 | 387 MB | −2 MB |

**±2 MB，等于没有效果。** 复现：`tools/test_chromium_flags.py`

### 3.2 渲染后端：KB-PERF-007 早已测过，默认最优

| 方案 | 主进程 WS | 提交 | 闲置 CPU | 结论 |
|---|---|---|---|---|
| **默认（D3D11 / NVIDIA）** | 304 MB | 436 MB | 32% | **采用** |
| WARP（软件渲染） | 311 MB | 266 MB | **114%** | 不划算 |
| `--disable-gpu` | 300 MB | 317 MB | — | 仍有 191 MB NVIDIA |

**不要重复试**——细节见 `performance.md` §7。

---

## 4. 我犯的两个测量错误（重要）

### 4.1 错误一：用了 `psutil.memory_info().private`

我一度报告 worker「私有提交 810 MB」。

**KB-PERF-007 早已写明**：

> **不要用 `psutil.memory_info().private`**：psutil 7.x 上它等于 `vms`
> （虚拟地址空间），会随启动预读一路涨，看着像泄漏其实不是。

`private` ≈ 810 MB 是**虚拟地址空间**。真实数字要用 Win32
`GetProcessMemoryInfo`（`tools/mem_report.py` 就是这么做的）。

### 4.2 错误二：测试 wrapper 绕过了 BLAS 限制

我写测量脚本时这样启动 worker：

```python
import qt_web.voice_pipeline   # ← 这里先 import 了 numpy
from qt_web.voice_worker import main   # ← 此时才应用 BLAS 限制，太晚
```

**OpenBLAS 只在第一次初始化线程池时读环境变量**，
numpy 先导入就已经按 16 核预留了。于是测出「刚启动提交 507 MB」。

真实入口 `python -m qt_web.voice_worker` 在第 12-13 行就调
`apply_runtime_limits()`，早于任何 numpy 导入：

| 启动方式 | 刚启动提交 | 加载模型后提交 |
|---|---|---|
| 真实入口 | **121 MB** | **416 MB** |
| 我的 wrapper（先 import numpy） | 507 MB | 803 MB |
| 强制 `OCR_BLAS_THREADS=16` | 507 MB | 803 MB |

**差了 387 MB，全是测试脚本的锅。**

> 教训：**测进程内存必须用真实启动路径**。
> 任何「为了测量方便」的 wrapper 都可能改变被测对象的行为。

---

## 5. OpenBLAS 是提交量的大头（本项目已处理）

`import numpy` 单独就提交 500 MB（WS 只有 27 MB）：

| 设置 | WS | 提交 |
|---|---|---|
| 默认（16 核） | 27 MB | **500 MB** |
| `OPENBLAS_NUM_THREADS=4` | 26 MB | 114 MB |
| `OPENBLAS_NUM_THREADS=2` | 26 MB | 49 MB |
| `OPENBLAS_NUM_THREADS=1` | 26 MB | **17 MB** |

OpenBLAS 按 CPU 核数预留线程缓冲。本项目 `utils/env_limits.py` 已把默认限制到 4
（KB-PERF-002），GUI 与 worker 都正确调用了。

**如果系统提示「提交内存不足」，把 `performance.blas_threads` 调到 2 能再省 65 MB**
（纯提交，不影响推理速度——推理不走 BLAS）。

---

## 6. 真正能优化的（已做）

| 项 | 效果 |
|---|---|
| 语音引擎换 SenseVoice（不碰 torch） | 加载 11.75s → 1.86s，WS 2263 → 344 MB |
| VAD 换 Silero（不 import funasr） | 同上，去掉了 10.5 秒导入 |
| **暖进程档**（闲置释放模型） | WS 344 → **68 MB**，恢复 1.31s |
| BLAS 限 4（项目原有，已验证生效） | 提交 507 → 121 MB |

---

## 7. 复现

```powershell
py -3.14 tools\mem_report.py                  # 项目自带的正确口径报告
py -3.14 tools\measure_worker_real.py         # 真实入口的 worker 内存
py -3.14 tools\probe_openblas.py              # OpenBLAS 线程 vs 提交量
py -3.14 tools\probe_python_baseline.py       # 各导入组合的 WS/提交
py -3.14 tools\check_loaded_dlls.py           # 主进程加载的大 DLL
py -3.14 tools\test_chromium_flags.py         # Chromium 参数是否有效
py -3.14 tools\measure_app_processes.py       # 应用进程树
```
