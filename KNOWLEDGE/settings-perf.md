# 设置页写盘与主线程阻塞（KB-PERF-023）

> 日期：2026-11-17。架构评审（3 个子代理）发现，本节记录已实施的两个修复。

---

## 一、滑杆拖动 = 每个像素写一次盘

### 1.1 问题

`qt_web/web/js/pages/settings.js::bindImmediate` 同时监听 `input` 与 `change`，
却**没有任何防抖**——而它上方的注释写着「带防抖，避免每个像素都写一次配置文件」。

```js
// 修复前
function bindImmediate(el, action, payload) {
  let last = el.value;
  const send = function () { ... applySetting(action, data); };
  A.on(el, 'input', send);    // ← 拖动 range 时每个像素触发
  A.on(el, 'change', send);
}
```

一次 `set_config` 在后端的完整成本：

```
2 次 copy.deepcopy(config.data)
→ validate_config（内部再 deepcopy 整份 defaults）
→ config.save()（整份 yaml.dump + flush + os.fsync + os.replace）
→ _apply_current()：reload_config()（**再读一次盘并解析**）
                   + _push({'config-current', config: 整份 JSON})
```

**拖一次音量滑杆（0~100）= 最多 100 次 fsync + 100 次 YAML 读盘 + 100 份全量 JSON 推送。**
试听文本框绑的也是 `input`——**每敲一个字符写一次盘**。

### 1.2 修法

```js
const INPUT_DEBOUNCE_MS = 300;   // 手感察觉不到，又能把上百次合并成个位数

function bindImmediate(el, action, payload) {
  let last = el.value;
  let timer = null;
  const flush = function () {
    if (timer !== null) { clearTimeout(timer); timer = null; }
    if (el.value === last || el.value.trim() === '') return;
    ...
  };
  // input：连续输入/拖动 → 防抖，只有停下来才落盘
  A.on(el, 'input', function () {
    if (timer !== null) clearTimeout(timer);
    timer = setTimeout(flush, INPUT_DEBOUNCE_MS);
  });
  // change：松手/失焦 → 立即落盘（保证最后一次值一定生效）
  A.on(el, 'change', function () {
    if (timer !== null) { clearTimeout(timer); timer = null; }
    flush();
  });
}
```

**关键点**：`change` 必须立即 flush。只做 `input` 防抖会让「拖着滑杆直接切页」
丢失最后一次值。两类事件分工明确。

---

## 二、「测试连接」在主线程发网络请求

### 2.1 问题（两个，一个是性能一个是竞态）

```python
# 修复前：_test_provider
self.config.set("translation", "model", value="custom_openai")   # ← 改写全局 config
try:
    self.app.translation.switch_model("custom_openai")
    result = self.app.translation_service.translate("Hello, world.")  # ← 主线程同步
finally:
    self.config.set(..., value=saved_model)                       # ← 再还原
```

1. `urlopen(timeout=20)` 在 **Qt 主线程**执行 → 点一下按钮界面假死到超时，
   而前端超时也是 20 s，所以常见表现是「等到超时才判失败」。
2. 为了复用 `translation_service`，临时把**全局 config** 指向测试服务商再还原。
   那段窗口里**后台翻译线程读的是被改写过的配置** → 竞态；还原失败还会污染用户配置。

### 2.2 修法

**（a）用独立实例，不动全局状态**

`CustomOpenAITranslationModel.__init__` 接受全部显式参数
（`base_url / api_key / model / request_body / response_path / auth_header /
preset / appid / secret / region`），而 `_ensure_config()` 只回填 `None` 的字段。
所以可以直接构造一个实例、用完即弃：

```python
model = CustomOpenAITranslationModel(
    base_url=pick('base_url') or None,      # 空串必须转 None，否则不会回填配置
    api_key=pick('api_key') or None,
    model=pick('model') or None,
    request_body=pick('body_template', 'request_body') or None,
    ...
)
result = model.translate("Hello, world.")
```

**（b）放到后台线程，结果经事件推回**

```python
def _start_online_test(self, provider):
    if getattr(self, '_online_test_running', False):
        return {"ok": False, "error": "上一次测试还在进行中，请稍候"}
    self._online_test_running = True
    def worker():
        try:
            result = self._test_provider(provider)
        finally:
            self._online_test_running = False
        _later(0, lambda: self._push({'type': 'online-test-result', ...}))
    threading.Thread(target=worker, name='OnlineTest', daemon=True).start()
    return {"ok": True, "pending": True, "name": name}
```

前端拿着 `pending` 保持「正在测试连接…」，由 `online-test-result` 事件更新结果框
（两处入口都接：`#online-msg` 与弹窗的 `#om-test-msg`）。

---

## 三、守门测试与一处既有测试的调整

`tests/test_settings_perf.py`（12 项）+ `tools/reverse_check_settings_perf.py`（4 项，全 PASS）。

### 3.1 调整了既有的 `test_no_duplicate_impl` 某条断言

原断言：`api.py` 里 `app.translation.switch_model` **≥4 处**。
本次有意删掉 2 处（正是上面 (a) 消掉的临时切换），于是改成：

- `≥2 处`（启用本地 / 启用在线这两条合法路径）；
- **且** `translation_service.switch_model` 不得出现（必须经控制器，不能直连 service）；
- **且** `_test_provider` 内部不得出现 `switch_model`。

比原来更精确——原来只数数量，现在连"哪些路径可以切、哪些不许切"都锁住了。

### 3.2 又一次同类假阳性（第 9 次）

`test_frontend_subscribes` 最初写 `assertIn('online-test-result', src)`，
把订阅名改成 `online-test-result-REMOVED` 后仍是前缀、断言照样通过。
改用 `re.search(r"A\.bridge\.on\(\s*['\"]online-test-result['\"]", src)` 精确匹配。

> 本项目第 9 次踩「用 `assertIn` 验证代码存在/不存在」的坑。
> **`assertIn` 只配用于「用户可见输出里含某串」，验证代码结构一律用 AST 或精确正则。**

---

## 四、版本号

改了 `settings.js` → `index.html` 里 **24 处** `?v=` 统一 bump：`20261117c` → **`20261117d`**。

---

## 五、还没做的（同批评审里确认但未实施）

| 项 | 说明 | 建议 |
|---|---|---|
| 首页一次点击 7 次全量重绘 | 后端发 9 条推送，前端逐条 `router.refresh()` | 用 `requestAnimationFrame` 合并，不改协议 |
| `window`/`document` 监听泄漏 | `beginScope` 只管 `bridge.on`，不管裸 `addEventListener` | 加 `A.onScoped` 并接进作用域 |
| bridge 三缺陷 | `on()` 不返回 off、`activeScope` 单例、`emit()` 遍历活数组 | 各 1~3 行 |
| 一次性 OCR 每次点击建线程 | 互斥标志在子线程内判断（竞态） | 改单线程池 + 主线程置位 |
| 错误处理不一致 | 三处「看起来成功、其实没做」 | 落实 `ok:False` 契约 |
| CSS 模糊层 / 强制布局 | 需先采样帧时间 | **先测后改** |

---

## 六、复现

```powershell
py -3.14 -m unittest tests.test_settings_perf -v
py -3.14 tools\reverse_check_settings_perf.py
py -3.14 tools\render_check_voice_page.py
```
