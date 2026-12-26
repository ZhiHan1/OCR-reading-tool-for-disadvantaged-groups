"""设置页窗格缓存与动画约定的守门测试（KB-PERF-034）。

**原问题**
每次切页签都重建「旧标签到新标签之间」的**全部** pane：

```js
track.innerHTML = "";
order.forEach(function (key) { track.appendChild(makePane(key)); });
```

从标签 0 切到 6 → **7 次** `render()` + `bindCommon()` + `mount()`。

更严重的是 `mount` 里的 `A.bridge.on(...)`：页面作用域由 router 在**页面**
提交时创建一次（不是 pane 级），所以每切一次页签就**多累积一个订阅**，
旧闭包还扣着已脱离的 DOM。`mountHotwords` 每次还会多发一次 `hotwords` 请求。

**修法**：pane 建一次存进 `paneCache`，之后只重新摆进轨道。

**必须保住的 KB-WEB-009 约定**（这些是踩过坑的）：
1. 轨道里按**阅读顺序**铺 pane（min(old,new) .. max(old,new)）；
2. 视口位置**只由 translateX 决定**，不靠 DOM 顺序；
3. `onfinish` **先提交 DOM 再 cancel**（顺序反了会露出旧页归零的一帧）；
4. 中间掠过的 pane 带 `blur(2px)` + `opacity:0.8`，首尾清晰；
5. 向左切不能「先闪一下之前选中的页面」。
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _src() -> str:
    return (ROOT / 'qt_web/web/js/pages/settings.js').read_text(encoding='utf-8')


def _code() -> str:
    """去掉注释后的源码。

    ⚠ 结构断言必须用这个：本文件的改法说明里会引用被替换掉的旧代码
    （例如「原来 `order.forEach(makePane)`」或「不能用 `track.innerHTML = ""`」），
    直接搜原文会命中注释而误判（同类问题第 20 次）。
    """
    src = _src()
    src = re.sub(r'/\*.*?\*/', '', src, flags=re.S)
    src = re.sub(r'//[^\n]*', '', src)
    return src


class PaneCacheTest(unittest.TestCase):
    """守门 1：窗格必须缓存复用。"""

    def test_cache_declared(self):
        self.assertIn('paneCache', _src(), '必须声明 paneCache')

    def test_get_pane_reuses(self):
        src = _src()
        idx = src.find('function getPane')
        self.assertGreaterEqual(idx, 0, '必须有 getPane')
        block = src[idx:idx + 400]
        self.assertIn('paneCache.get', block, '必须先查缓存')
        self.assertIn('paneCache.set', block, '新建后必须存缓存')

    def test_show_tab_uses_cache(self):
        """showTab 里不能再用 makePane 直接造（那样缓存就白做了）。"""
        src = _src()
        idx = src.find('function showTab')
        end = src.find('anim.onfinish', idx)
        block = src[idx:end]
        self.assertIn('getPane(', block, 'showTab 必须走 getPane')
        self.assertNotIn('makePane(', block,
                         'showTab 不应直接调 makePane（会绕过缓存）')

    def test_first_pane_also_cached(self):
        """首次挂载也要走 getPane，否则会多造一份再被覆盖。"""
        src = _src()
        self.assertIn('track.appendChild(getPane(', src)

    def test_middle_pane_styles_reset(self):
        """复用的中间页必须重置上次遗留的模糊/透明度。"""
        code = _code()
        idx = code.find('order.forEach')
        self.assertGreaterEqual(idx, 0, '必须有 order.forEach 铺轨道')
        block = code[idx:idx + 600]
        self.assertIn('pane.style.filter = ""', block,
                      '每次摆进轨道都要清掉上次的 blur')
        self.assertIn('pane.style.opacity = ""', block)

    def test_onfinish_does_not_clobber_cache(self):
        """onfinish 不能用 innerHTML="" —— 那会丢 DOM 但缓存仍持有引用。"""
        code = _code()
        idx = code.find('anim.onfinish')
        self.assertGreaterEqual(idx, 0)
        block = code[idx:idx + 900]
        self.assertNotIn('track.innerHTML = ""', block,
                         'onfinish 不能清空 innerHTML（会让缓存节点变孤儿）')
        self.assertIn('removeChild', block,
                      '应逐个移除非目标 pane，节点仍由 paneCache 持有')


class Web009AnimationContractTest(unittest.TestCase):
    """守门 2：KB-WEB-009 的动画约定一条都不能变。"""

    def test_reading_order_layout(self):
        src = _src()
        idx = src.find('function showTab')
        block = src[idx:idx + 1600]
        self.assertIn('Math.min(oldIdx, newIdx)', block, '必须按阅读顺序取 lo')
        self.assertIn('Math.max(oldIdx, newIdx)', block, '必须按阅读顺序取 hi')
        self.assertIn('order.push(TABS[i].key)', block)

    def test_viewport_only_by_transform(self):
        src = _src()
        idx = src.find('function showTab')
        block = src[idx:idx + 2600]
        self.assertIn('translateX(', block, '视口必须只由 translateX 决定')
        self.assertIn('track.style.transform = from', block,
                      '动画启动前必须先同步设到起始偏移（防闪帧）')

    def test_commit_before_cancel(self):
        src = _src()
        idx = src.find('anim.onfinish')
        block = src[idx:idx + 900]
        i_transform = block.find('track.style.transform = "none"')
        i_cancel = block.find('anim.cancel()')
        self.assertGreaterEqual(i_transform, 0)
        self.assertGreaterEqual(i_cancel, 0)
        self.assertLess(i_transform, i_cancel,
                        '必须先提交 DOM（归零 transform）再 cancel')

    def test_middle_panes_blurred(self):
        src = _src()
        self.assertIn('blur(2px)', src, '中间掠过的 pane 仍要模糊')
        self.assertIn('opacity', src)

    def test_duration_formula_unchanged(self):
        """时长为 260 + 距离*70，解锁兜底 320 + 距离*70（改错会闪帧）。"""
        src = _src()
        self.assertIn('260 + dist * 70', src, '动画时长公式不得改')
        self.assertIn('320 + dist * 70', src, '切换解锁兜底不得改')

    def test_left_switch_no_flash(self):
        """向左切的关键：from 是旧页所在格（oldIdx-lo），不是 0。"""
        src = _src()
        idx = src.find('const from = "translateX')
        self.assertGreaterEqual(idx, 0, '必须有起始偏移计算')
        block = src[idx:idx + 160]
        self.assertIn('fromIdx', block,
                      '起始偏移必须用 fromIdx（= oldIdx - lo），'
                      '否则向左切会闪目标页')


class MountSubscriptionTest(unittest.TestCase):
    """守门 3：缓存后 mount 只跑一次，订阅不再累积。"""

    def test_mount_inside_make_pane_only(self):
        """def.mount 只应出现在 makePane（构建时）里一处。"""
        src = _src()
        self.assertEqual(src.count('def.mount(pane)'), 1,
                         'mount 只能在 makePane 里调用一次；'
                         '出现在别处意味着切换时又重挂了一遍')

    def test_get_pane_guards_rebuild(self):
        """getPane 命中缓存时不能再走 makePane（否则订阅照样累积）。"""
        src = _src()
        idx = src.find('function getPane')
        block = src[idx:idx + 320]
        # 结构：if (!pane) { pane = makePane(...); }
        self.assertRegex(block.replace(' ', ''),
                         r'if\(!pane\)',
                         'getPane 必须以「缓存为空才新建」为条件')


class SetTextScopeTest(unittest.TestCase):
    """守门 4：`setText` 的作用域缺陷（KB-PERF-034，既有 bug）。

    **问题**：`setText` 只定义在 `mountTrans` 内部，但
    `refreshHotwords` / `bindCandidateButtons` / `mountHotwords` 都在
    **其它作用域**调用它 → `ReferenceError: setText is not defined`。
    后果：个人词库页的「共 N 条」、保存/导入/导出/加入/忽略的提示全部静默失效。

    **修法**：模块级 `setTextIn(root, sel, text)`，各作用域都用它。
    """

    def test_module_level_helper_exists(self):
        self.assertIn('function setTextIn(', _code(),
                      '必须有模块级 setTextIn(root, sel, text)')

    def test_hotwords_scope_uses_root_helper(self):
        """个人词库相关调用必须带 root 走共享实现。"""
        code = _code()
        self.assertNotIn('setText("#hw-', code,
                         "个人词库不能用不带 root 的 setText（作用域里没有它）")
        self.assertIn('setTextIn(root, "#hw-', code,
                      '必须用 setTextIn(root, "#hw-...")')

    def test_mount_trans_delegates(self):
        """mountTrans 的本地 setText 必须委托，不能自己再写一份。"""
        code = _code()
        idx = code.find('function setText(sel, text)')
        self.assertGreaterEqual(idx, 0)
        block = code[idx:idx + 200]
        self.assertIn('setTextIn(', block,
                      '本地 setText 应委托给 setTextIn，实现只留一份')

    def test_no_cross_scope_bare_settext(self):
        """除 mountTrans 作用域外，不得出现裸 setText( 调用。

        做法：把 mountHotwords 之后的部分单独取出检查
        （个人词库整段都在 mountTrans 之后）。
        """
        code = _code()
        i_hw = code.find('function renderHotwords')
        self.assertGreaterEqual(i_hw, 0)
        tail = code[i_hw:]
        self.assertNotRegex(tail, r'(?<!In)\bsetText\(',
                            '个人词库段不得出现裸 setText（会 ReferenceError）')


if __name__ == '__main__':
    unittest.main()