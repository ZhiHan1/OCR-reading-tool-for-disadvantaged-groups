# 语音输入被无谓重启 / 卡死（KB-ASR-014）

> 用户反馈日期：2026-11-16。状态：**已修复**。

## 1. 症状

用户原话：

> 在语音输入那里显示量太大的时候，好像会卡死重启语音输入。
> 不是一次性。而且也不是很确定，也有可能是长时间待机会重启。
> 但是**我明明选中了不关闭模型**。

拆成三个可验证的现象：

1. 语音输入**卡住不动**，没有报错，只能等或重启；
2. 语音工作进程被**反复重启**；
3. 即使 `asr.idle_exit_seconds = 0`（常驻）也一样。

## 2. 根因：三个缺陷叠加

### 缺陷 1：空唤醒事件就杀进程

`VoiceSession.handle_system_resume()` 在 `phase == 'idle'` 时**无条件** `_discard()`，
而 `_discard()` 会 `p.kill()` 掉语音工作进程。

`WM_POWERBROADCAST` 并不只来自真休眠：

- `PBT_APMRESUMECRITICAL`（从严重错误恢复）
- 部分驱动重载
- RDP 连接、电源计划切换

**任意一次**都会让空闲中的语音进程被杀。下次说话要重新加载模型
（Paraformer 实测 **13.9 秒**），用户感知就是「重启了 / 卡了」。

**这与「常驻」设置直接冲突**：用户选了不退出，程序却因为一条电源消息退出。

### 缺陷 2：旧进程的 error 被会话号过滤吞掉 → 表现为「卡死」

这是「卡死」的直接来源。

```
VoicePipeline.emit()  →  用 self.session 给每条消息盖号
VoiceSession._read()  →  if msg.get('session') != self.session: continue   ← 统一丢弃
```

触发链：

1. 用户在识别中改选模型 → `switch_model` 让 `session += 1`，
   并按 KB-ASR-006 的纪律**杀掉进程**以释放内存；
2. 旧进程退出前发出的 `error` 消息带着**旧会话号**；
3. `_read()` 把它丢掉 → 前端永远收不到失败通知；
4. 界面只能干等看门狗超时（120 秒）→ **看起来就是卡死**。

**「报错」被吞成了「卡死」**，这是最恶劣的一类缺陷：错误信息明明存在。

### 缺陷 3：补做重连同样杀进程

唤醒时正在录音 → 记 `_resume_pending`，回到 idle 后 `_reconnect_if_pending()`
又调 `_discard()`。常驻模型在每次唤醒后都被重启一次。

## 3. 修法

**原则**：「常驻」的语义是**用户没让模型退出，就不要让模型退出**。
重启语音进程必须由「是否需要重建音频设备表」这个真实理由驱动，
而不是由任何一次事件到来驱动。

| 缺陷 | 修法 |
|---|---|
| 1 | `handle_system_resume()` 改为**只记标记** `_needs_reconnect`，不杀进程 |
| 2 | 抽出 `_receive_voice_event()`；**`error` 无条件投递**，其余事件才按会话号过滤 |
| 3 | `_reconnect_if_pending()` 只记标记；真正重建推迟到 `start()` |

重建音频设备表的时机改为**下一次开录音之前**（`start()` 消费 `_needs_reconnect`）：

```python
if getattr(self, '_needs_reconnect', False):
    self._needs_reconnect = False
    if not self._discard():
        return dict(ok=False, error=self.text)
```

**为什么这个时机是对的**：
- 重建本身要重启进程（PortAudio 设备表固化的唯一解，见 KB-ASR-012）；
- 放在 `start()` 之前，用户看不到延迟（本来就要等模型加载）；
- 空闲时不再无谓重启，常驻模型得以真正常驻。

## 4. 守门测试

`tests/test_keepalive_restart.py`（6 项）：

| 测试 | 守住的契约 |
|---|---|
| `test_resume_does_not_discard_when_idle` | 空闲唤醒不得调 `_discard` |
| `test_resume_reconnects_lazily` | 必须标记 `_needs_reconnect` |
| `test_start_honours_pending_reconnect` | `start()` 消费标记，且**不读** `idle_exit` |
| `test_deferred_reconnect_does_not_discard` | 补做重连不得杀进程 |
| `test_error_from_dead_process_is_not_dropped` | `error` 必须单独处理 |
| `test_no_global_session_filter_before_dispatch` | 禁止在 `_read` 里统一按 session 拦截 |

**反向验证**：`tools/reverse_check_keepalive.py`（4 项，全部 PASS —— 回退后测试均失败）。

## 5. 测试写法上的一个坑

断言「不许调用 `_discard()`」时，**不能用源码原文匹配**：
本文件的注释里写明了「不能调用 `_discard()`」这个反例说明，
用 `assertNotIn('_discard()', source)` 会匹配到**注释**而误报。

正确做法是用 AST 剔除 docstring，只取可执行代码：

```python
body = [n for n in node.body
        if not (isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant))]
return '\n'.join(ast.unparse(n) for n in body)
```

见 `tests/test_keepalive_restart.py::_method_code_only`。

## 6. 用户可感知的变化

| 场景 | 修复前 | 修复后 |
|---|---|---|
| 长时间待机后回到软件 | 语音进程可能已被杀，重载 13.9 s | 模型仍在，立即可用 |
| 唤醒后第一次说话 | 重启 + 重载 | 开录音前静默重建，沿用已有模型缓存 |
| 识别中被切换模型 | **卡死 120 s 后超时** | 立即显示错误信息 |
| 选了「常驻」 | 仍会被断电消息重启 | 真正常驻 |

---

## 7. 同族缺陷：SenseVoice 每点一次麦克风就重新加载（KB-ASR-017）

修完 KB-ASR-014 之后用户又报：

> SenseVoice INT8 **每次点击麦克风都得重新加载一次**。

**根因**：`VoicePipeline._prepare_sensevoice()` 每次调用都 `new` 一个
`SenseVoiceRecognizer`。而「已加载就复用」的判断写在
`SenseVoiceRecognizer.load()` 里（`if self._recognizer is not None: return`），
**对象是新的，`_recognizer` 必为 None，复用永远命中不了**。

对比 FunASR 路径为什么不犯这个错：`ASRService._load_local_model()` 的缓存挂在
**service 实例**上，而 service 由 `VoicePipeline.__init__` 创建一次，天然复用。
SenseVoice 的缓存挂在了「每次新建的识别器」上，等于没有缓存。

**这两个 bug 是同一类**：**缓存挂错了生命周期**。
- KB-ASR-014：缓存该由「用户意图」控制，却由「事件到达」控制；
- KB-ASR-017：缓存该由「进程」控制，却由「一次调用」控制。

**修法**：把缓存与参数指纹挂到 pipeline 上：

```python
key = (sources['model'], sources['tokens'], language, use_itn, threads)
if self.sv is not None and self._sv_key == key and self.sv.is_loaded():
    return            # 参数一致 → 直接复用
self.sv = SenseVoiceRecognizer(...); self._sv_key = key
```

**指纹必须包含语言/ITN/线程**：只比路径不够——用户改了
`sensevoice_language` 却仍按旧语言识别，同样是 bug。

**实测（模拟连续点 5 次麦克风）**：

| 次数 | 耗时 | 行为 |
|---|---|---|
| 第 1 次 | 1366 ms | 加载 |
| 第 2~5 次 | **0.2~0.5 ms** | 复用 |

native 识别器构造次数 **1**（修复前是 5）。

守门测试：`tests/test_sensevoice_reuse.py`（5 项，含端到端构造计数）。
反向验证：`tools/reverse_check_sv_reuse.py`（3 项全 PASS）。

### 7.1 测试写法上的第二个坑

`test_init_declares_cache_fields` 一度误报：用 `ast.walk` 裸找 `FunctionDef`
且 `name == '__init__'`，**先命中了同文件的 `LiveCapture.__init__`**。

必须按类名定位：

```python
for node in ast.walk(tree):
    if isinstance(node, ast.ClassDef) and node.name == 'VoicePipeline':
        for item in node.body:
            if isinstance(item, ast.FunctionDef) and item.name == '__init__':
```

同类坑还有：断言「不许调用 `_discard()`」不能用源码原文匹配，
会命中**注释里的反例说明**，必须用 AST 剔除 docstring（见 §5）。
