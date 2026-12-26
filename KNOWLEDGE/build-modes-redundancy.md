# 两种打包方式与冗余审计（KB-PERF-020 / KB-PERF-021）

> 日期：2026-11-17。用户需求：**「可以弄两种打包方式。再看一下哪里还有冗余的地方。」**

---

## 一、两种打包方式（KB-PERF-020）

### 1.1 为什么要分两种

实测（本机 RTX 3060 Ti，`tools/bench_ocr_device.py`）：

| 图片 | CPU | CUDA | 加速比 |
|---|---|---|---|
| 一行字 | 61 ms | 19 ms | **3.29×** |
| 一段文字 | 138 ms | 31 ms | **4.51×** |
| 表格 4 行 | 233 ms | 48 ms | **4.83×** |

**文本结果三项完全一致**。所以 GPU 对 OCR 是真实收益，不是心理作用。

但 CUDA 构件的体积代价是：

| 构件 | 体积 |
|---|---|
| `_internal/gpu_runtime/`（11 个 DLL） | 1843.8 MB |
| `_internal/onnxruntime/capi/onnxruntime_providers_cuda.dll` | 298.1 MB |
| **合计** | **≈ 2142 MB** |

**结论**：有 NVIDIA 显卡的用户值得留（3~5 倍提速）；没有显卡的用户那 2.1 GB
是纯浪费——他们的机器本来也会回退 CPU（`core/ocr_engine._build_ocr()` 已有回退）。

### 1.2 用法

```powershell
py -3.14 build_web.py                # 完整版（含 CUDA），产物 Web-<时间戳>
py -3.14 build_web.py --no-cuda      # CPU 精简版，产物 Web-<时间戳>-cpu
```

CPU 版产物名**自动带 `-cpu` 后缀**，两种产物不会互相覆盖或混淆。

### 1.3 CPU 版做了什么

`build_web.py` 的 step 4/6 新增分支：

```python
if args.no_cuda:
    say('CPU 精简版：跳过 CUDA 运行库 staging（省约 2.1 GB）')
    (out / 'gpu-runtime-manifest.json').unlink(missing_ok=True)
    # 删掉 CUDA EP
    for dll in (out / '_internal').rglob('onnxruntime_providers_cuda.dll'):
        removed += dll.stat().st_size
        dll.unlink()
    # 清空 gpu_runtime 目录并移除空目录
    ...
    assert_cpu_only_config(out)     # 把随包 config.yaml 的 ocr.device 固定为 cpu
```

**为什么要把 `ocr.device` 固定成 cpu**：若随包带着 `device: cuda:0` 而体内没有
CUDA 运行库，首次 OCR 会先尝试 CUDA、失败后才回退 CPU——每次都白等一次失败，
用户还会困惑。直接写 cpu 既省掉这次失败，也避免误解。

写入用**字节级 + 无 BOM**（符合项目写作纪律）：

```python
new, n = re.subn(r'^(\s*device:\s*)\S+', r'\g<1>cpu', text, count=1, flags=re.M)
path.write_bytes(new.encode('utf-8'))   # 始终写成无 BOM
```

### 1.4 自检脚本要能区分两种产物

`tools/verify_web_release.py` 原来**硬要求** CUDA，CPU 版会全线失败。现在按模式分流：

```python
cpu_only = bool(list(out.rglob('gpu-runtime-manifest.json'))) is False and \
    not bool(list((out / '_internal').rglob('onnxruntime_providers_cuda.dll')))
```

| 检查项 | 完整版 | CPU 版 |
|---|---|---|
| `gpu_runtime_assets` | 清单存在且每个 DLL 大小匹配 | **断言清单与目录都不存在** |
| `cuda_provider` | CUDA EP 在、TensorRT 不在 | **断言 CUDA EP 不存在** |
| `expect_gpu` | `True` | `False` |
| `gpu_inference` | `== 'CUDAExecutionProvider passed'` | **改为证明 OCR 能跑（不崩）** |
| PATH 注入 | 前置 `_internal/gpu_runtime` | **目录不存在就不加**（否则 PATH 里多个坏路径） |

### 1.5 实测结果（本机 2026-11-17）

| 产物 | 程序体积 | gpu_runtime | CUDA EP | 清单 |
|---|---|---|---|---|
| `Web-20261117-153809-**cpu**` | **1.21 GiB** | 0 MB | 0 MB | 无 |
| `Web-20261115-194508`（完整） | 5.55 GiB | 1844 MB | 298 MB | 有 |

**CUDA 构件差值 2142 MB，CPU 版已确认清空。**

> ⚠️ 4.34 GiB 的总差值**不能全算 CUDA 的功劳**——对比的完整版是 2026-11-15 的旧产物，
> 依赖版本、其它改动都不同。**可信的只有「CUDA 构件 2142 MB」这一项。**

### 1.6 验证（已闭环）

CPU 版自检**最终 25 项全部通过 `ok = true`**（同步外置权重后）：

```
cpu_only = True | ok = True
检查项 25，未通过 0
  gpu_runtime_assets = True    ← 反向断言：CUDA 构件确实不存在
  cuda_provider      = True    ← 同上
  gpu_inference      = True    ← 改为证明 OCR 真的加载并推理成功
  gui_inference      = True
  worker_inference   = True
```

**过程中踩的两个坑（都值得记）**：

**坑 1：没同步权重时 3 项失败，容易误判成自己的改动坏了。**
`ocr_runtime_assets` / `voice_models_external` / `voice_registry` 失败，
实为「权重一律外置」的必然结果——打包没加 `--sync-models`，
产物里 `models/ocr`、`模型/语音` 为空、`registry.json` 是 `[]`
（自检要求 `len(registry) >= 1`）。**先排查“是不是缺权重”，再怀疑代码。**

**坑 2：CPU 版的 `gpu_inference` 断言用了不存在的字段。**
GUI 自检报告的顶层键是
`imports / ui_file / icon / folders / config_created / sapi_voices /
mp3_encoding / auto_discovery / ocr_text_recognition / cpu_providers /
cpu_inference / external_model_tests / pages / voice_models /
translation_models / ok`
——**没有顶层 `ocr`，也没有顶层 `gpu_inference`**。
OCR 的证据在 `external_model_tests['ocr'] == 'loaded_and_inferred'`。
写成 `data.get('ocr') is not None` 会**恒为 False**，自检永远不过。

**坑 3（测试写法）：反向断言不能用源码原文匹配。**
我写 `assertNotIn("data.get('ocr')", cpu_block)` 想守住坑 2，
结果匹配到了**自己注释里**的「写成 `data.get('ocr')` 会恒为 False」，
测试自己失败。改用 `ast.unparse` 后的代码（注释已被剥掉）才可靠。
——这是本项目第 7 次踩同类假阳性。

**要闭环必须带权重打包**：
```powershell
py -3.14 build_web.py --no-cuda --sync-models
```

### 1.7 守门测试

`tests/test_build_modes.py`（15 项）：开关存在、`-cpu` 后缀、跳过 staging、
删 CUDA EP、删清单、固定 device、写盘无 BOM、自检分流、完整版行为不变。

反向验证 `tools/reverse_check_build_modes.py`（5 项，全部 PASS）。

---

## 二、冗余审计（KB-PERF-021）

`py -3.14 tools/audit_redundancy.py` 扫描产物 6460 个文件 / 3247 MB 的结果：

### 2.1 真正的冗余：很少

| 项 | 体积 | 判断 |
|---|---|---|
| **OpenBLAS 双份**（`numpy.libs` 19.6 MB + `scipy.libs` 19.3 MB） | **38.9 MB** | 两个包各带一份，PyInstaller 按路径保存，无法自动去重。放弃 funasr→scipy 可省 19.3 MB |
| `.dist-info` 元数据（attrs/click/cryptography/fastapi/funasr…） | 5.4 MB | 可裁，但 `importlib.metadata.version()` 会失效（部分库依赖），风险中等 |
| `msvcp140.dll` 三份（根目录 + PySide6 + shiboken6） | 1.6 MB | Windows 运行库，PyInstaller 行为，删了可能启动失败，**不建议动** |
| `jieba/prob_emit.p` 两份 | 4.3 MB | `finalseg` 与 `posseg` 各用一套，**不是冗余** |
| rapidocr 包内残留配置 | 0.2 MB | spec 的 `no_weights()` 已排除其 models，只剩 yaml |

**合计可争空间约 45 MB**，相比 3247 MB 不足 1.5%。

### 2.2 大头不是冗余，是「按功能可选」

| 模块 | 体积 | 用途 | 能否去掉 |
|---|---|---|---|
| `transformers` | 41.3 MB | 仅 OPUS-MT **在线**翻译后端 | 只用本地 GGUF 时可去 |
| `scipy`（含 scipy.libs） | 85.8 MB | funasr 依赖（`scipy.signal`） | 放弃 funasr 档可去 |
| `jieba` | 29.6 MB | 分词（文本修正） | 需评估 |
| `hf_xet` | 9.1 MB | HuggingFace 下载加速 | 发布版不联网下模型可去 |
| `llama_cpp` | 6.4 MB | 本地 GGUF 翻译 | 只用在线翻译可去 |
| `opengl32sw.dll` | 19.7 MB | 软件 OpenGL 回退 | **无显卡/远程桌面必需，勿删** |

### 2.3 结论

- **没有「装错地方」的模型**：5 个模型权重全在 `模型/` 或 `models/` 内（已逐个核对）。
- **没有大块冗余**：真实重复约 45 MB，且多数不敢动（系统 DLL、同包多用途数据）。
- **体积真正的杠杆是「功能取舍」**：
  - 去 CUDA：**省 2142 MB**（已做成开关）
  - 去 funasr 档：再省 torch 373 + scipy 85.8 + paraformer-large 模型 859 ≈ **1.3 GB**
  - 去在线翻译：省 transformers 41.3 + hf_xet 9.1
  - 去本地翻译：省 llama_cpp 6.4 + 翻译 GGUF 1406 MB（GGUF 本来就外置）

---

## 三、复现

```powershell
py -3.14 tools\bench_ocr_device.py          # OCR CPU vs CUDA 实测
py -3.14 tools\audit_internal_breakdown.py  # _internal 分目录体积
py -3.14 tools\audit_redundancy.py          # 冗余审计
py -3.14 -m unittest tests.test_build_modes -v
py -3.14 tools\reverse_check_build_modes.py
```

构建验证（需要时）：
```powershell
py -3.14 build_web.py --no-cuda --skip-tests   # 先只出包看体积
```
