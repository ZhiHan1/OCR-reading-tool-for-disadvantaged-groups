# 项目知识库 · 索引

> 本目录是 OCR 朗读工具项目的**长期维护知识库**，供人和 Codex 检索引用。
> 所有路径相对项目根目录；所有文件为 UTF-8（无 BOM）。
> 条目 ID 规则：`KB-<域>-<三位序号>`，域见下表。引用时写 ID + 文件 + 小节，
> 例如「见 KB-SEL-003（screenshot-selector.md §4）」。

## 一、怎么用这份知识库

**给 Codex 的开场提示词**：`KNOWLEDGE/PROMPT.md`
（2026-11-05 起唯一有效副本；原根目录 `PROMPT_OCR_READER_KB.md` 已归档到
`KNOWLEDGE/archive/PROMPT_OCR_READER_KB_根目录旧副本.md`，内容过时，勿引用）。
它给出角色、架构骨架、10 条硬约束和检索顺序；细节来本目录按 ID 查。

**检索策略**

| 想知道什么 | 先看 |
| --- | --- |
| 某个功能按钮点下去走哪条路 | `architecture.md` §4 调用链 + `backend-api.md` 对应动作 |
| 某个前端页面怎么组织 | `frontend.md` |
| 某个 `do_xxx` 干什么、返回什么 | `backend-api.md` |
| 框选 / 多屏 / 混合 DPI 问题 | `screenshot-selector.md` |
| 功能1 框选后识别的不是框里的内容（下拉框选不中） | `selection-frame.md`（KB-SEL-007） |
| 语音识别漏字、幻听、模式 | `asr.md` §1–8 |
| 休眠唤醒后语音「未检测到说话」/ 麦克风没声音 | `asr.md` §7.2（KB-ASR-012） |
| 发布包为什么这么大 / 想缩体积 / 哪些 DLL 能删 | `performance.md` §13（KB-PERF-013，2026-11-15 最新账单） |
| CUDA 到底有没有在用、`gpu_runtime` 里哪些文件能删 | `performance.md` §11（KB-PERF-011） |
| 要不要把模型量化成 INT8 ONNX、能省多少、会丢什么 | `asr.md` §8（KB-ASR-008/009，本机实测） |
| 识别错了专有名词，怎么加/排查热词 | `asr.md` §9.8（KB-ASR-010）+ `core/hotwords.py` |
| DSH（DeepSeek-Harness）语音为什么准 / 能不能移植过来 / 要不要换 SenseVoice | `voice-model-comparison.md`（KB-ASR-013，2026-11-16） |
| 语音输入自己重启 / 卡死 / 选了「常驻」还是被关 | `asr-keepalive-restart.md`（KB-ASR-014） |
| **全局快捷键突然失效** / 待机唤醒后按了没反应 / 长时间不用失灵 | `hotkey-self-heal.md`（KB-HK-001） |
| **悬浮麦克风小窗被压到最底下、点了回不来** / 始终置顶怎么实现 | `float-topmost.md`（KB-WEB-011） |
| 怎么切 SenseVoice、为什么加载快、API 怎么调 | `asr-sensevoice.md`（KB-ASR-015/016） |
| 控制台信息刷屏 / 看不到扫描结果 / 译文没输出 | `console-output.md`（KB-GOT-016） |
| `[配置] 已加载配置文件` 一直重复打印 | `console-output.md` §8（KB-GOT-017，每 5 秒热重载） |
| 业界（微信/豆包/输入法）用什么方案、我们差在哪 | `asr.md` §9（KB-ASR-007，外部调研） |
| 翻译怎么调参、为什么翻错、能不能用 GPU | `translation.md`（KB-TR-001~009） |
| 内存占用、启动速度、线程数 | `performance.md` |
| 想优化启动/关闭耗时、或继续做架构小减法 | `performance.md` §15（KB-PERF-043）+ `optimization-plan.md`（KB-PERF-044） |
| 模型放哪个文件夹、为什么不进安装包、换盘符会不会失效 | `gotchas.md` §9（KB-GOT-012） |
| 不带模型/`--no-cuda` 打包却报「发布版自检失败」 | `gotchas.md` §9（KB-GOT-018，自检要 `--expect-models`） |
| 改了代码/测试「没生效」、反向验证结果自相矛盾 | `gotchas.md` §6.2.1（KB-GOT-013，先清 `__pycache__`） |
| 删了一个方法/接口，怎么确认没有漏掉的调用方 | `gotchas.md` §6.2.2（KB-GOT-014，打包自检是测试死角） |
| 反向验证脚本中途崩溃，把源文件留在了破坏状态 | `gotchas.md` §6.2.3（KB-GOT-015，必须 `try/finally` 还原） |
| 哪个 Qt DLL 能删、`opengl32sw`/`cufft`/`cv2` 为什么必须留 | `performance.md` §13（KB-PERF-013）+ `WEB_RELEASE.md` |
| 两个控制器/两个工具看着像重复，能不能合并 | `performance.md` §14（KB-PERF-014，实际合并了哪几处、哪几处不该动） |
| 「这里为什么这么写，看着像 Bug」 | `gotchas.md`（默认答案：不是 Bug） |

## 二、文档清单

| 文件 | 域 | 内容 |
| --- | --- | --- |
| [architecture.md](architecture.md) | ARC | 分层、目录职责、调用链、线程模型、启动流程 |
| [frontend.md](frontend.md) | WEB | 19 JS / 6 CSS、路由、状态、动画、交互约定 |
| [backend-api.md](backend-api.md) | API | `WebApi` 全部 `do_*` 转发薄壳、推送通道、配置动作、模型管理；54 个动作实现位于 `controllers/app_actions.py` |
| [screenshot-selector.md](screenshot-selector.md) | SEL | 截图语义、多屏框选、坐标换算、踩坑记录 |
| [selection-frame.md](selection-frame.md) | SEL | **框选朗读识别到下一帧**：复用框选期间原图（KB-SEL-007） |
| [dsh-voice-why-fast.md](dsh-voice-why-fast.md) | ASR | **DSH 语音为什么快/省内存**：四层原因 + 本机实测（KB-ASR-019） |
| [default-engine.md](default-engine.md) | ASR | **默认引擎切到 SenseVoice** 的决策、实测依据与回退保护（KB-ASR-018） |
| [memory-optimization.md](memory-optimization.md) | ASR | **内存优化**：移植 DSH worker 资源纪律、实测数据、哪些没照抄及理由（KB-ASR-020） |
| [hotword-fixes.md](hotword-fixes.md) | ASR | **热词三处修复**：显式映射放行、重叠剔除、CER 22.5%→12.5%（KB-ASR-021） |
| [cold-start.md](cold-start.md) | PERF | **首次加载慢的真凶是 VAD**：funasr 导入 10.5s、改 Silero 后 11.75s→1.86s（KB-PERF-016） |
| [perf-memory-tiers.md](perf-memory-tiers.md) | PERF | **内存分档**：298MB 是模型压不下去、暖进程档 60MB、切换不杀进程（KB-PERF-017） |
| [perf-memory-footprint.md](perf-memory-footprint.md) | PERF | **完整内存账单**：应用 389MB + worker 344MB 的构成；两次测量错误（KB-PERF-018） |
| [build-modes-redundancy.md](build-modes-redundancy.md) | PERF | **两种打包方式**（含/不含 CUDA）+ 产物体积与冗余审计（KB-PERF-020/021） |
| [hotword-torch-leak.md](hotword-torch-leak.md) | PERF | **热词把 torch 拖进 ONNX 路径**：首次识别 +9.4s、+1.5GB；按路径加载后 0.35s（KB-PERF-022） |
| [settings-perf.md](settings-perf.md) | PERF | **设置页每像素写盘 + 测试连接冻结主线程**：防抖与异步化（KB-PERF-023） |
| [bridge-scope.md](bridge-scope.md) | PERF | **bridge 加固 + 监听泄漏 + 首页 7 次重绘**：作用域栈、`onScoped`、rAF 合并（KB-PERF-024） |
| [oneshot-race.md](oneshot-race.md) | PERF | **一次性识别竞态 + 「假成功」返回**：守卫提到主线程、`ok:False` 契约；守卫已抽为可注入的 `OneShotGuard`（KB-PERF-025） |
| [ocr-threads-push.md](ocr-threads-push.md) | PERF | **OCR 线程上限条件写反 + 推送无界/死信**：修正 KB-PERF-005 被证伪的结论（KB-PERF-026/027） |
| [layout-history.md](layout-history.md) | PERF | **强制布局 + 假向量化**：`groupRows` 单次测量、`history_manager` 去 NumPy（快 9.66×）（KB-PERF-028/029） |
| [frontend-dedupe.md](frontend-dedupe.md) | PERF | **前端重复实现收敛**：toast/alert 合一、状态上色共享、语言码表单一来源（KB-PERF-030） |
| [device-warmup.md](device-warmup.md) | PERF | **设备探测阻塞主线程**：332ms→0.001ms 缓存读取 + 后台预热（KB-PERF-031） |
| [worker-reload.md](worker-reload.md) | PERF | **worker 每 5 秒解析两遍 YAML**：合并 + mtime 短路（40→0 次读盘）（KB-PERF-032） |
| [translation-stuck-fix.md](translation-stuck-fix.md) | BUG | **翻译卡在「翻译中…」**：重构漏改引用致 ReferenceError；悬空引用扫描 + 真实点击验证（KB-PERF-033） |
| [settings-pane-cache.md](settings-pane-cache.md) | PERF | **设置页窗格缓存**：切页签不再重建 1~7 个 pane；修既有 `setText` 作用域 bug（KB-PERF-034） |
| [final-batch.md](final-batch.md) | PERF | **worker 降频 + join 超时 + 毛玻璃覆盖**：架构评审 20 项收尾（KB-PERF-035/036/037） |
| [refactor-batch.md](refactor-batch.md) | PERF | **评审剩余 6 项 + 1 次前端全瘫事故**：命名/超时/空转/缓存上界（KB-PERF-038~042） |
| [optimization-plan.md](optimization-plan.md) | PERF | **架构优化方案**：小减法 / 启动与关闭延迟 / 模式表域建模；含实施顺序、守门测试与反向验证清单（KB-PERF-044） |
| [qml-prototype.md](qml-prototype.md) | PERF | **QML 替换 HTML 前端的最小验证**：启动 ~1.9×、内存 -58%、但代码量不减反增；视觉差距与坑清单（KB-PERF-045） |
| [dual-ui-qml.md](dual-ui-qml.md) | PERF | **双 UI + 双打包方案**：老 Web UI 保留，新增 Win11 Fluent QML；动作层抽取 + 两个 spec + 分阶段（KB-PERF-046） |
| [asr.md](asr.md) | ASR | 语音进程、VAD 分段、首字与幻觉修复、三种模式；§9 业界方案对照（外部调研） |
| [voice-model-comparison.md](voice-model-comparison.md) | ASR | **DSH 语音输入 vs 本项目**逐项对比、接入可行性、并存分级方案（方案未实测） |
| [asr-sensevoice.md](asr-sensevoice.md) | ASR | **SenseVoice 接入实施记录**：实测数据、API 坑、双后端共用后处理、打包注意 |
| [asr-keepalive-restart.md](asr-keepalive-restart.md) | ASR | **语音输入无谓重启 / 卡死**的根因与修法（KB-ASR-014） |
| [hotkey-self-heal.md](hotkey-self-heal.md) | HK | **全局快捷键被系统静默摘钩**：自建钩子 + F24 探针 + 唤醒重建（KB-HK-001） |
| [float-topmost.md](float-topmost.md) | WEB | **悬浮麦克风窗始终置顶**：为什么轮询是错方向、WinEvent 事件驱动修法、同进程弹层放行（KB-WEB-011） |
| [console-output.md](console-output.md) | GOT | **控制台输出纪律**：决策用 logger、扫描结果打印识别文字、译文输出（KB-GOT-016） |
| [translation.md](translation.md) | TR | 翻译后端架构、官方推理参数、提示词/采样实测、`max_tokens` 截断、GPU 现状与路径 |
| [performance.md](performance.md) | PERF | 内存优化实测、懒构造、闲置退出、BLAS 线程、显卡渲染 |
| [gotchas.md](gotchas.md) | GOT | 已知取舍、历史事故、验证纪律 |
| [PROMPT.md](PROMPT.md) | — | 提示词（唯一有效副本，2026-11-05 起） |
| archive/ | — | 已归档的一次性文档：`PERF_PLAN_2026-11-04.md`、`QT_MIGRATION.md`、`Logo图标最终修复方案_2026.md`、`PROMPT_OCR_READER_KB_根目录旧副本.md`（过时，勿引用） |

## 三、条目总览

### ARC · 架构

| ID | 标题 | 位置 |
| --- | --- | --- |
| KB-ARC-001 | 分层总览（UI / 壳层 / 控制器 / 内核 / 工具） | architecture.md §2 |
| KB-ARC-002 | 目录职责对照表 | architecture.md §3 |
| KB-ARC-003 | 一次点击的完整调用链 | architecture.md §4 |
| KB-ARC-004 | 线程模型（主线程 / 扫描线程 / 语音子进程 / 翻译线程） | architecture.md §5 |
| KB-ARC-005 | 启动流程与懒构造装配 | architecture.md §6 |
| KB-ARC-006 | 结果路由（`QtResultRouter`）与翻译接管规则 | architecture.md §7 |

### WEB · 前端

| ID | 标题 | 位置 |
| --- | --- | --- |
| KB-WEB-001 | 文件清单与加载顺序 | frontend.md §2 |
| KB-WEB-002 | 页面注册与侧边栏自动生成 | frontend.md §3 |
| KB-WEB-003 | `bridge.call` / `bridge.on` 与作用域释放 | frontend.md §4 |
| KB-WEB-004 | 状态同步模型（`APP.state`） | frontend.md §5 |
| KB-WEB-005 | 路由过渡动画（退场反转 / 分两阶段弹入） | frontend.md §6 |
| KB-WEB-006 | 主题圆形扩散与设置页滚动切换 | frontend.md §7 |
| KB-WEB-007 | 版本号 `?v=` 与缓存 | frontend.md §8 |
| KB-WEB-008 | 文本可选性：只有文本框可复制（`user-select` 规则与例外） | frontend.md §10 |
| KB-WEB-009 | 设置页向左切换「闪旧页」：轨道按阅读顺序铺、视口只由 `translateX` 控制 | frontend.md §7 |
| KB-WEB-010 | 语音识别结果框默认只读 + 「编辑」临时解锁；编辑中不能更新 diff 基准；**写 DOM 探针的四个坑**（`A` 非全局、`router.go` 异步、`loadFinished` 会错过、同一同步块连点两次） | frontend.md §11 |
| KB-WEB-011 | **悬浮麦克风窗始终置顶**：丢的是 z 序位置不是样式；轮询是错方向（会与别的置顶软件拉锯、压住自家菜单）；`SetWinEventHook` 事件驱动 + `SKIPOWNPROCESS` + 唤醒/换屏重申 | float-topmost.md |
| KB-WEB-012 | **自绘 tooltip 机制**：`C.info`/`C.bindTips` + 懒创建 `#tip-pop`；hover 400ms、focus 立即、Esc/滚动/点击/切页隐藏；低视力 12.5px/320px 约束；说明 vs 状态/后果常显边界；`?v=20261223b` | frontend.md §11.3 |

### HK · 全局快捷键

| ID | 标题 | 位置 |
| --- | --- | --- |
| KB-HK-001 | **快捷键长时间不用 / 休眠后失灵**：`WH_KEYBOARD_LL` 被系统静默摘钩；`keyboard` 库句柄藏局部变量不可重装；自建钩子 + F24 存活探针 + 唤醒重建 + 清幽灵按键 | hotkey-self-heal.md |
| KB-HK-002 | **到点不熄屏 / 机器不休眠**：探针本身是 `SendInput`，每次注入都会重置系统空闲计时器（降频到 30s 也没用）；新增空闲闸门，用户离开后停发探针、回来再补一次确认 | hotkey-self-heal.md §8 |

### API · 后端接口

| ID | 标题 | 位置 |
| --- | --- | --- |
| KB-API-001 | 唯一入口 `request()` 与动作分发 | backend-api.md §2 |
| KB-API-002 | 动作清单（按功能分组） | backend-api.md §3 |
| KB-API-003 | 推送通道（后端 → 前端事件） | backend-api.md §4 |
| KB-API-004 | 状态快照 `_build_state()` 字段 | backend-api.md §5 |
| KB-API-005 | 配置写入、导入导出与恢复默认（整份替换 + 热词保护 + 55 项覆盖审计） | backend-api.md §6 |
| KB-API-006 | 模型管理动作 | backend-api.md §7 |

### SEL · 截图与框选

| ID | 标题 | 位置 |
| --- | --- | --- |
| KB-SEL-001 | 坐标语义：物理像素与 `(x1,y1,x2,y2)` | screenshot-selector.md §2 |
| KB-SEL-002 | 后端线程 → 主线程的框选调度 | screenshot-selector.md §3 |
| KB-SEL-003 | 多屏遮罩：每屏一窗 + 逐屏抓图 | screenshot-selector.md §4 |
| KB-SEL-004 | 物理原点的获取（禁止推算） | screenshot-selector.md §5 |
| KB-SEL-005 | 事件循环收尾顺序 | screenshot-selector.md §6 |
| KB-SEL-006 | 框选踩坑与验证方法 | screenshot-selector.md §7 |
| KB-SEL-007 | **框选朗读识别到「下一帧」**：松手后才重截屏，下拉框等瞬态 UI 永远选不中；修法：复用框选期间 `grabWindow` 的原图 | selection-frame.md |

### ASR · 语音识别

| ID | 标题 | 位置 |
| --- | --- | --- |
| KB-ASR-001 | 语音进程架构（独立子进程 + JSON 行协议） | asr.md §2 |
| KB-ASR-002 | 音频窗口与 VAD 分段 | asr.md §3 |
| KB-ASR-003 | 首字被吞的修复（预滚） | asr.md §4 |
| KB-ASR-004 | 幻觉过滤的 6 条规则 | asr.md §5 |
| KB-ASR-005 | 三种识别模式与轮次判定 | asr.md §6 |
| KB-ASR-006 | 闲置退出与模型加载成本；UI 6 档下拉（常驻在最后）、5 秒热重载 | asr.md §7 |
| KB-ASR-007 | 业界手机语音方案对照（微信 / 豆包 / 输入法，外部调研） | asr.md §9 |
| KB-ASR-008 | INT8 ONNX 量化实测：体积、精度 6/6、特征/CIF 三个坑、会丢热词 | asr.md §8 |
| KB-ASR-009 | SenseVoice-Small 量化对比（CTC 解码、中文路径坑、体积几乎相同） | asr.md §8.10 |
| KB-ASR-010 | 热词已实施：L1 文本层（三个坑、0.80 阈值、能力边界） | asr.md §9.8 |
| KB-ASR-011 | 麦克风设备选择：按名字、四套 host API 归并、启动枚举 + 手动刷新、失败不回退 | asr.md §10 |
| KB-ASR-012 | 休眠唤醒后「未检测到说话」：PortAudio 设备表固化、电源事件重建、静音自检 | asr.md §7.2 |
| KB-ASR-013 | **DSH 语音输入方案对比与接入评估**：SenseVoice ONNX + Silero VAD、两边都独立收敛到 300ms 首字补偿、DSH 几乎无后处理、sherpa-onnx 有 Python 包（未实测） | voice-model-comparison.md |
| KB-ASR-014 | **语音输入被无谓重启 / 卡死**：唤醒消息无条件杀进程、旧进程 error 被 session 过滤吞成卡死、补做重连也杀进程；修法：唤醒只记标记 + error 无条件投递 | asr-keepalive-restart.md |
| KB-ASR-015 | **SenseVoice 已接入**：sherpa-onnx Python API 三个坑、双后端共用后处理、实测加载 13.9s→1.5s、推理快约 2× | asr-sensevoice.md |
| KB-ASR-016 | **模型不重复下载**：DSH 与本项目资产相同但不共享路径；按「已有就复制、没有才联网」获取 | asr-sensevoice.md §3.1 |
| KB-ASR-017 | **SenseVoice 每点一次麦克风就重载**：缓存挂在「每次新建的识别器」上，等于没有缓存；修法：缓存 + 参数指纹挂到 pipeline；实测 1366ms → 0.2ms | asr-keepalive-restart.md §7 |
| KB-ASR-018 | **默认引擎切到 SenseVoice**：用户实测更准；配套自动回退（模型缺失→回退 Paraformer 并明确告知）；`idle_exit_seconds` 仍由用户选 | default-engine.md |
| KB-ASR-021 | **热词三处修复**：显式映射被拼音判据误杀（`GPE→TP1`）、重叠替换拼乱码（`漆绕包线`）；实测 CER 22.5%→12.5% | hotword-fixes.md |
| KB-ASR-019 | **DSH 为什么内存小、打开快**：不碰 PyTorch + INT8 + sherpa-onnx 免特征工程；实测 334MB/1.5s vs 2261MB/11.9s | dsh-voice-why-fast.md |
| KB-ASR-020 | **内存优化（移植 DSH worker 纪律）**：超长音频拒绝、显式释放大对象、线程数非内存杠杆（实测差 1MB）；无泄漏（30 次 +0.1MB） | memory-optimization.md |
| KB-PERF-015 | **Paraformer 也走 ONNX**：sherpa-onnx `from_paraformer`，859MB→217MB INT8，1426MB→322MB、12s→1.9s；**代价是丢标点**（补标点 +304MB 不划算，改推 SenseVoice） | memory-optimization.md §4.2 |
| KB-PERF-016 | **首次加载慢的真凶是 VAD**：`import funasr` 10.5 秒把 SenseVoice 的 1.4 秒全吃了；改 Silero VAD 后 11.75s→1.86s；含两个丢字 bug（seg.start 重复偏移、延迟型 VAD 提前裁窗） | cold-start.md |
| KB-PERF-017 | **内存分档与切换优化**：344MB 里 298MB 是模型（压不下去）；新增「暖进程」档 60MB/1.27s；切换引擎不再杀进程省 0.7s；sherpa-onnx 无 unload() 但 del+gc 能释放 277MB | perf-memory-tiers.md |
| KB-PERF-018 | **完整内存账单**：应用自身就 389MB（Chromium 196MB + NVIDIA 驱动 236MB 映像）、worker 344MB；**两次测量错误的教训**（psutil private=vms、wrapper 绕过 BLAS 限制） | perf-memory-footprint.md |
| KB-PERF-020 | **两种打包方式**：`build_web.py --no-cuda` 出 CPU 精简版（省 2142MB，OCR 慢 3~5 倍）；自检按模式反向断言；产物带 `-cpu` 后缀 | build-modes-redundancy.md §1 |
| KB-PERF-021 | **打包产物体积与冗余审计**：无模型装错位置；真实重复仅 ~45MB；杠杆在功能取舍（去 CUDA 2.1GB、去 funasr 档再 1.3GB） | build-modes-redundancy.md §2 |
| KB-PERF-022 | **热词把 torch 拖进 ONNX 路径**：`from funasr.utils...` 触发包 `__init__` 递归导入 → 首次识别 +9.4s、+1.5GB；改按路径加载后 **0.35s / 406MB**；**修正了 KB-PERF-016 的不完整结论** | hotword-torch-leak.md |
| KB-PERF-023 | **设置页每像素写盘 + 测试连接冻结主线程**：`bindImmediate` 无防抖（注释与实现相反）；`_test_provider` 主线程网络+改写全局 config；已修 | settings-perf.md |
| KB-PERF-024 | **bridge 三缺陷 + 监听泄漏 + 首页 7 次重绘**：作用域改栈、`on()` 返回 off、`emit` 遍历快照、新增 `A.onScoped`、`requestRefresh` 用 rAF 合并；**运行时行为仍需真机验证** | bridge-scope.md |
| KB-PERF-025 | **一次性识别竞态 + 3 处「假成功」**：互斥标志判断/置位都在子线程 → 快速连点并发两帧 OCR；守卫提到主线程。`open_folder`/`toggle_scan`/`clear_result` 改为诚实返回 | oneshot-race.md |
| KB-PERF-026 | **OCR 线程上限条件写反**（`!= "cpu"` 应为 `== "cpu"`）→ CPU 模式从未限线程；**但实测收益仅 1MB/4ms，KB-PERF-005 的旧结论被证伪** | ocr-threads-push.md §1 |
| KB-PERF-027 | **`_pushed` 无界增长 + 2 条死信推送**（`running`/`regions` 前端 0 处订阅）；改 `deque(maxlen=200)` 并删死信 | ocr-threads-push.md §2-3 |
| KB-PERF-028 | **`groupRows` 排序比较器反复强制布局**：O(n log n)×2 次 `getBoundingClientRect`；改为先量一次再排序（读取次数 → 1） | layout-history.md §1 |
| KB-PERF-029 | **`history_manager` 的 NumPy 是假向量化**：6 条队列用 `np.append`/`np.any`；改纯 Python 后**快 9.66×**且 12000 对比点行为等价（**注意：曾误判有 bug，实为算错**） | layout-history.md §2 |
| KB-PERF-030 | **前端三处真实重复**：`toast`/`alert` 90% 相同、`setStatus` 两份逐字相同、语言码表两份副本；收敛到 `ui/components.js`（`showToast`/`paintStatus`/`LANG_CODES`） | frontend-dedupe.md |
| KB-PERF-031 | **设备探测阻塞主线程 332ms**（`probe_devices` 内含 `import onnxruntime` 245ms + `nvidia-smi` 55ms）；改缓存读取(0.001ms)+后台预热+`ocr-devices` 事件；**含"测首次开销"探针污染教训** | device-warmup.md |
| KB-PERF-032 | **worker 每 5 秒解析两遍同一份 YAML**：合并读取 + `st_mtime_ns` 短路 → 40 次读盘降为 **0 次**（40.19→0.33ms）；**降频未做**（需真实音频测丢字） | worker-reload.md |
| KB-PERF-033 | **翻译卡在「翻译中…」**：上一轮把语言表搬到 components.js 却漏改引用 → `ReferenceError` → `bridge.call` 从未执行。**根因是我自己的重构**；新增悬空引用扫描 + 真实点击验证 | translation-stuck-fix.md |
| KB-PERF-034 | **设置页切页签重建 1~7 窗格 + 订阅累积**：pane 缓存复用（运行时验证二次切换 0 新建）；顺手修**既有 `setText` 跨作用域 ReferenceError**（个人词库 7 处提示全部失效） | settings-pane-cache.md |
| KB-PERF-035/036/037 | **worker 空闲降频 + join 超时 1.5s→0.5s + 毛玻璃 no-frost 全局生效**；三项均先测后改（切分逐毫秒相同/单帧 19~101ms/最大帧 67→33ms） | final-batch.md |
| KB-PERF-038~042 | **评审剩余 6 项**：SCAN_ATTRS 同名反义、热键 4 份、20s 超时、启动枚举麦克风、TTS 缓存无字节上界、翻译每句建 Timer；**含我造成的前端全瘫事故（const 写进对象字面量）** | refactor-batch.md |
| KB-PERF-044 | **架构优化方案（matt + poteto）**：B/C/X/F/A + S1–S5 启动 + Q1–Q5/Q4b 关闭 + D/E/G；全部完成，H 按决定不做 | optimization-plan.md §2/§8/§10 |
| KB-PERF-045 | **QML 最小验证**：首帧 1.12 s / 205 MB（复刻旧视觉版）；**Win11 Fluent 版（保留旧版排版）首帧 1,048.7 ms / WS 193.5 MB / Mica 回读 2 / 1,622 行**（qml+main.py，较复刻版 1,743 行 -6.9%），深浅色均实测；HTML 对照 2.08–2.25 s / 471–494 MB | qml-prototype.md |
| KB-PERF-046 | **双 UI + 双打包**：老 Web UI 冻结保留、新增 Win11 Fluent QML（**排版沿用旧版、视觉换 Win11**）；先抽 `AppActions`（54 动作 / `snapshot()`）再谈 UI；`build_web.py --ui web\|qml\|both` + 两个 spec 白名单互斥（**P1 动作层抽取已完成 2026-12-23**；**P2 `qt_qml/` 骨架已完成 2026-12-23**：首页 + 设置·主题接真实动作，750 项测试 OK） | dual-ui-qml.md |

### PERF · 性能

| ID | 标题 | 位置 |
| --- | --- | --- |
| KB-PERF-001 | 优化总账（做了 / 没做 / 原因） | performance.md §2 |
| KB-PERF-002 | BLAS 线程实测与取舍 | performance.md §3 |
| KB-PERF-003 | 懒构造控制器（启动 1340ms → 278ms） | performance.md §4 |
| KB-PERF-004 | 进程内卸载无效的证据 | performance.md §5 |
| KB-PERF-005 | 按需加载与轮询节流 | performance.md §6 |
| KB-PERF-006 | 测量方法（mem_report / smoke_gui） | performance.md §8 |
| KB-PERF-007 | 显卡渲染与内存（外接显卡、WARP 取舍） | performance.md §7 |
| KB-PERF-008 | 磁盘占用与 ct-punc 词表裁剪（282→20 MB）；翻译 Q5_K_M 实测弃用 | performance.md §9 |
| KB-PERF-009 | 代码精简：删 `legacy/`（−8145 行）、合并三个下载脚本、归档 4 份根目录文档；哪些「无 import」模块其实在用；UI 层 3 套→1 套（再删 1739 行）；`smoke_gui` `radios` 假阴性 | performance.md §10 |
| KB-PERF-010 | 后端整体审查：去重（base_controller、`_read_stable_frames`、13 个 property、TTS 等待循环、翻译后端表）、`CSafeLoader` 快 7~8 倍、删 20 个无用 import；8 条 pyflakes 为何保留；全量回归结果 | performance.md §10.9 |
| KB-PERF-011 | 发布包 CUDA 运行时裁剪：**不能用 torch 是 CPU 版推断 CUDA 没用**、必须用真实模型枚举已加载 DLL、删 5 个省 354 MB、`stage_gpu_runtime.py` 白名单化 | performance.md §11 |
| KB-PERF-012 | 模型目录体检：`tools/model_audit.py` 四类结果、可删的缓存/`.bak`/空目录、`models/ocr` 与 rapidocr 包内 30.3 MB 重复副本、`do_*`/`_make_*` 动态分发的粗筛陷阱 | performance.md §12 |
| KB-PERF-013 | 发布包体积账单与瘦身：CUDA 不能瞎删、torch 无法移除、PySide6 按 DLL 依赖闭包裁剪（449→305 MiB）、`opengl32sw` 必须留、`sklearn/numba/llvmlite` 可去、`cv2` 不能去 | performance.md §13 |
| KB-PERF-014 | 重复实现审查：AST 指纹 + 归一化相似度 + 名词干三种扫描、809 个函数只合了 4 组、合并时发现两处异常捕获范围不同、死代码里藏着的回调签名 bug、**9 类看似重复但不该合并**及 4 条判断标准 | performance.md §14 |
| KB-PERF-043 | **启动/关闭延迟基线**：import 全链 0.96 s、大头是 `ready.wait(1.0)` 与 Chromium 初始化；关闭串行上界约 14.5 s | performance.md §15 |
| KB-PERF-044 | **架构优化方案（已实施）**：B/C/X 小减法、F 默认值收口、A 翻译成败结构、S 启动（S1–S5）、Q 关闭（Q1–Q5 + Q4b）、D 模式清单唯一来源、E 朗读出口收口、G 守卫注入；H 不做 | optimization-plan.md |

### TR · 翻译

| ID | 标题 | 位置 |
| --- | --- | --- |
| KB-TR-001 | 本地模型与官方推荐参数（HY-MT1.5-1.8B，四项取值与官方一致） | translation.md §2 |
| KB-TR-002 | 提示词模板：官方 5 类模板与产品实际使用情况；措辞差异不影响结果 | translation.md §3 |
| KB-TR-003 | 已确认缺陷：`max_tokens` 在 447 字截断（**已修复**，真机 888 字从 length→stop）、`n_ctx=2048` 余量约 1600 字、日→英用错模板、`n_gpu_layers` 硬编码 | translation.md §4 |
| KB-TR-004 | 准确度 A/B 实测：**套对话模板会让质量下降**，不要改成 `create_chat_completion` | translation.md §5 |
| KB-TR-005 | 术语固定错误清单（镀锡→镀镍等）；术语干预方案，**用户已决定暂缓** | translation.md §6 |
| KB-TR-006 | GPU 加速：本机为纯 CPU 版；官方无 CUDA wheel，仅 Vulkan；**用户已决定后续再议** | translation.md §7 |
| KB-TR-007 | 本地模型下拉出现「不存在的模型」：`_load_config` 文件缺失仍入列；`scan()` 只加不删所以记录一直不动；修法三处（丢弃+写回+运行期兜底）；测试双补丁陷阱 | translation.md §9 |
| KB-TR-008 | **打包后翻译失效**：`scan()` 新增模型不设 active + 记录表空时不做首次发现；`translation_usable()` 返回 False 导致静默失效；排查先看 `models_config.json` | translation.md §10 |
| KB-TR-009 | 翻译设置页模型操作区：「移除记录」已删、打开文件夹/重新扫描移到禁用右边；重新扫描曾点了没效果的两个原因；探针必须先切 `data-tab="trans"` | translation.md §11 |

### GOT · 坑与取舍

| ID | 标题 | 位置 |
| --- | --- | --- |
| KB-GOT-001 | 已知取舍清单（不要修） | gotchas.md §2 |
| KB-GOT-002 | 文件编码事故与字节级写入纪律 | gotchas.md §3 |
| KB-GOT-003 | 版本号与缓存 | gotchas.md §4 |
| KB-GOT-004 | 配置文件乱码，勿整文件重写 | gotchas.md §5 |
| KB-GOT-005 | 验证纪律（守门测试 + 反向验证） | gotchas.md §6 |
| KB-GOT-006 | 本机环境与测试技巧 | gotchas.md §7 |
| KB-GOT-007 | 运行中手改 `config.yaml` 会被关窗覆盖 | gotchas.md §5.1 |
| KB-GOT-008 | 打包与发布（`build_web.py`、自适应模型 staging、自检项） | gotchas.md §9 |
| KB-GOT-009 | 动画 bug 的三帧采样法（起始必须是旧页） | gotchas.md §6.5 |
| KB-GOT-010 | 仓库与 Git：远程地址、不入库清单、dubious ownership、代理 | gotchas.md §10 |
| KB-GOT-011 | 提交信息绝不能带 BOM（PowerShell `-Encoding utf8` 陷阱） | gotchas.md §10.4 |
| KB-GOT-012 | 权重完全外置：模型在 EXE 同级 `模型/`+`models/`、按 `sys.executable` 解析、打包只出程序本体、启动检测与 `models-missing` 推送 | gotchas.md §9 |
| KB-GOT-013 | 反向验证必须清 `__pycache__`：同秒 mtime 会复用坏字节码，导致「已还原却仍报错」 | gotchas.md §6.2.1 |
| KB-GOT-014 | 删方法要全局搜调用方：`release_gui_check.py` 是测试死角，单元测试全绿但打包才炸 | gotchas.md §6.2.2 |
| KB-GOT-015 | 反向验证脚本必须 `try/finally` 还原：脚本中途崩溃会把源文件留在破坏状态、PowerShell 打印中文可能抛编码错误 | gotchas.md §6.2.3 |
| KB-GOT-016 | **控制台输出纪律**：决策过程用 `logger.debug` 不用 `print`；扫描结果要打印识别文字而非历史摘要；译文在产生处打印 | console-output.md |
| KB-GOT-017 | **`[配置] 已加载配置文件` 每 5 秒刷屏**：`voice_worker` 每 5 秒热重载配置；成功路径降为 logger，失败路径必须保留 print | console-output.md §8 |
| KB-GOT-018 | **`--no-cuda` + 不带模型的产物被判失败**：自检要看 `--expect-models`，缺模型记 `deferred_checks` 不判失败 | gotchas.md §9 |
| KB-GOT-019 | **助手输出纪律**：可见回复只放成品，过程叙述不进消息；长流程交给子代理避免上下文污染（打断落在工具调用间会导致该轮失败） | gotchas.md §11 |

## 四、维护约定

1. 改代码时若改变了**契约**（动作名、返回结构、坐标语义、配置键），
   必须同步改对应条目，并在条目末尾加「变更记录」一行（日期 + 一句话）。
2. 新增条目一律追加在对应文件末尾，ID 顺延，不重排旧 ID。
3. 每条结论要能落到 `文件:行号` 或实测数据，否则标注「待验证」。
4. 本目录只放结论与方法，不放截图、日志、模型二进制。
5. 仓库：`https://github.com/ZhiHan1/OCR-reading-tool-for-disadvantaged-groups`，
   `main` 分支，GPL v3 许可。提交信息用中文 Conventional Commits，
   编码约定见 KB-GOT-010 / KB-GOT-011。

## 五、仓库信息（速查）

| 项 | 值 |
| --- | --- |
| 远程 | `https://github.com/ZhiHan1/OCR-reading-tool-for-disadvantaged-groups.git` |
| 分支 | `main` |
| 许可证 | GPL v3（`LICENSE`） |
| 面向文档 | `README.md`（功能/安装/开发约定）、`CHANGELOG.md`、`WEB_RELEASE.md`、`CONFIGURATION.md` |
| 仓库政策 | `.gitignore`（排除模型与 `config.yaml`）、`.gitattributes`（统一 LF） |
| 首次提交 | 2026-11-06 · 159 文件 · 26904 行 |

**不入库**：模型权重（2.3 GB）、`config.yaml`、`models/asr/registry.json`、
`dist/`、`build/`、`logs/`、`__pycache__/`。

**本机注意**：
- 目录属旧 SID，需 `git config --global --add safe.directory <本目录>`
- GitHub 需代理 `127.0.0.1:7890`（已配在仓库本地 `http.proxy`）
