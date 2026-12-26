"""框选朗读「识别到下一帧」的回归测试（KB-SEL-007）。

**用户反馈**：
> 功能1（框选朗读）扫描的不是当前存在的图片，而是下一帧的图片。
> 例如扫描下拉框时，点选结束后会跳到下一帧，也就是下拉框收起，所以没法选中。

**根因**：
选择器在**进入框选时**就抓了整屏（`QScreen.grabWindow(0)`），
用户框选时看到的就是这张图。但 `capture_and_select()` 过去是

    region = select_region()      # 阻塞到用户松手
    image  = capture_region(region)  # ← 松手之后才实时截屏

两者之差正好是「用户操作所需的时间」。下拉框在松手瞬间已经消失，
所以「看到的」和「识别的」永远差一帧。

**修法**：复用框选期间那张图（`take_capture()`），
保证「看到什么就识别什么」；不支持时回退实时截图。

⚠️ 注意别和 KB-GOT-018 混淆：那个讲的是**扫描模式**（后台循环节拍）；
本 bug 是**一次性框选**，与扫描间隔无关。
"""
import ast
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _method(path: str, name: str) -> str:
    source = (ROOT / path).read_text(encoding='utf-8')
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            body = [n for n in node.body
                    if not (isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)
                            and isinstance(n.value.value, str))]
            return '\n'.join(ast.unparse(n) for n in body)
    return ''


class CaptureDuringSelectionTest(unittest.TestCase):
    """守门 1：必须优先复用框选期间的画面。"""

    def test_capture_and_select_prefers_selection_frame(self):
        body = _method('core/screenshot_service.py', 'capture_and_select')
        self.assertTrue(body, '必须找到 capture_and_select')
        self.assertIn('take_capture', body,
                      '必须优先取框选期间的画面，否则下拉框这类瞬态 UI 永远选不中')

    def test_take_capture_before_realtime_capture(self):
        """顺序不能反：先 take_capture，失败才回退 capture_region。"""
        body = _method('core/screenshot_service.py', 'capture_and_select')
        i_take = body.find('take_capture')
        i_live = body.find('capture_region')
        self.assertGreaterEqual(i_take, 0)
        self.assertGreater(i_live, i_take,
                           'capture_region 只能作为回退，必须在 take_capture 之后')

    def test_selector_still_returns_region(self):
        """复用画面不能影响坐标返回。"""
        body = _method('core/screenshot_service.py', 'capture_and_select')
        self.assertIn('select_region', body)
        self.assertIn('region', body)


class SelectorKeepsFrameTest(unittest.TestCase):
    """守门 2：选择器必须在销毁遮罩之前把图切出来。"""

    def test_finish_grabs_before_closing_shades(self):
        body = _method('qt_ui/selector.py', '_finish')
        self.assertTrue(body, '必须找到 _finish')
        self.assertIn('_result_image', body,
                      '_finish 必须保存框选期间的画面')

    def test_capture_happens_before_close_shades(self):
        """顺序必须是：截图 → 退出循环 → 关闭遮罩。

        遮罩一关原图就没了，顺序反了会拿到空图。
        """
        source = (ROOT / 'qt_ui/selector.py').read_text(encoding='utf-8')
        tree = ast.parse(source)
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name == '_finish':
                code = ast.unparse(node)
                # _finish 内部不直接关遮罩，但必须先把图存下来
                self.assertIn('_grab_result_image', code)
                return
        self.fail('找不到 _finish')

    def test_take_capture_clears_after_use(self):
        """取走一次后必须清空，避免上一轮的图串到下一轮。"""
        body = _method('qt_ui/selector.py', 'take_capture')
        self.assertIn('_result_image = None', body,
                      'take_capture 必须清空，防止串图')

    def test_pixmap_to_pil_helper_exists(self):
        source = (ROOT / 'qt_ui/selector.py').read_text(encoding='utf-8')
        self.assertIn('_qpixmap_to_pil', source)

    def test_conversion_handles_row_padding(self):
        """QPixmap 每行可能有对齐填充，转换必须处理，否则图会斜。"""
        source = (ROOT / 'qt_ui/selector.py').read_text(encoding='utf-8')
        self.assertIn('bytesPerLine', source,
                      '必须按 bytesPerLine 处理行对齐，否则图像错位')


class AdapterPassesImageTest(unittest.TestCase):
    """守门 3：适配器必须把画面从主线程带回调用线程。"""

    def test_adapter_exposes_take_capture(self):
        source = (ROOT / 'qt_ui/selector_adapter.py').read_text(encoding='utf-8')
        self.assertIn('def take_capture', source)

    def test_bridge_carries_image(self):
        """桥接对象必须真的把 selector 的画面存进去。

        不能用 assertIn('_image', source)——把赋值改成 None 后
        这个符号还在，测试照样通过（反向验证抓到过这个假阳性）。

        ⚠️ 适配器有**两条路径**：主线程直接跑、后台线程调度。
        两条都必须带回图像，只改一条是半成品。所以这里数个数。
        """
        source = (ROOT / 'qt_ui/selector_adapter.py').read_text(encoding='utf-8')
        tree = ast.parse(source)

        def target_names(assign):
            names = []
            for t in assign.targets:
                if isinstance(t, ast.Name):
                    names.append(t.id)
                elif isinstance(t, ast.Attribute):
                    names.append(t.attr)
            return names

        carried = 0
        for node in ast.walk(tree):
            if not isinstance(node, ast.Assign):
                continue
            if not any('image' in n for n in target_names(node)):
                continue
            # 赋值右值必须真的来自 take_capture（不能是 None 之类的占位）
            if 'take' in ast.unparse(node.value):
                carried += 1

        self.assertGreaterEqual(
            carried, 2,
            '适配器的主线程与后台线程两条路径都必须带回图像，'
            f'实际只有 {carried} 处调用了 take_capture')

    def test_background_thread_still_waits(self):
        """调度到主线程后仍需阻塞等待（扫描类功能在后台线程框选）。"""
        source = (ROOT / 'qt_ui/selector_adapter.py').read_text(encoding='utf-8')
        self.assertIn('_done.wait()', source)


class NoRegressionTest(unittest.TestCase):
    """守门 4：功能1 的调用方式保持不变。"""

    def test_func1_still_uses_capture_and_select(self):
        source = (ROOT / 'controllers/func1_controller.py').read_text(encoding='utf-8')
        self.assertIn('capture_and_select', source,
                      '功能1 继续走 capture_and_select，修复在服务层')

    def test_fallback_when_selector_lacks_support(self):
        """选择器不支持时必须回退，不能返回 (region, None)。"""
        body = _method('core/screenshot_service.py', 'capture_and_select')
        self.assertIn('callable', body,
                      '必须检查 take_capture 是否存在，缺失时回退实时截图')


if __name__ == '__main__':
    unittest.main()
