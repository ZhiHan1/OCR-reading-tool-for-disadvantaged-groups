"""前端重复实现收敛的守门测试（KB-PERF-030）。

**收敛了三处真实重复**

1. `toast` / `alert`（app.js）——两段约 90% 相同的代码，
   只有「颜色 / 停留时长 / 是否换行」三处不同。
2. `setStatus`（translate.js 与 tts.js）——**逐字相同**的三行；
   settings.js 还有多处内联 `style.color = "var(--ink-green)"`。
3. 语言码表——translate.js 的 `CODES` 与 settings.js 的 `LANG_CODES`
   是同一张表的两份副本，两处都得跟着后端 `language_utils.py` 一起改。

**不是重复、没动的**
- voice.js 的 `setTalkStatus(text, recording)`：还要切按钮 class，语义不同；
- settings.js 的 `setText(sel, text)`：按选择器取元素、无 kind，语义不同。
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
JS = ROOT / 'qt_web/web/js'


def _read(*parts) -> str:
    return (JS.joinpath(*parts)).read_text(encoding='utf-8')


class ToastMergedTest(unittest.TestCase):
    """守门 1：toast 与 alert 共用一份实现。"""

    def test_single_implementation(self):
        src = _read('app.js')
        # 只有一个地方在拼 toast 的样式
        self.assertEqual(src.count("id = \"toast-box\""), 1,
                         'toast 容器只能创建一处（原来 toast/alert 各写一遍）')

    def test_show_toast_exists(self):
        src = _read('app.js')
        self.assertIn('function showToast', src, '必须有统一的 showToast')

    def test_both_wrappers_delegate(self):
        src = _read('app.js')
        for name in ('function toast', 'function alert'):
            idx = src.find(name)
            self.assertGreaterEqual(idx, 0, f'必须保留 {name}')
            block = src[idx:idx + 260]
            self.assertIn('showToast', block,
                          f'{name} 必须委托给 showToast，不能再自己实现一遍')

    def test_alert_keeps_long_duration_and_wrap(self):
        src = _read('app.js')
        idx = src.find('function alert')
        block = src[idx:idx + 300]
        self.assertIn('12000', block, 'alert 必须保留 12 秒停留')
        self.assertIn('wrap', block, 'alert 必须保留长文本换行')

    def test_public_api_unchanged(self):
        """调用方不能被迫改动。"""
        src = _read('app.js')
        self.assertIn('A.toast = toast', src, 'A.toast 公开接口必须保留')


class StatusPaintTest(unittest.TestCase):
    """守门 2：状态上色只有一份实现。"""

    def test_paint_status_exists(self):
        src = _read('ui/components.js')
        self.assertIn('function paintStatus', src)
        self.assertIn('STATUS_COLORS', src)

    def test_paint_status_exported(self):
        src = _read('ui/components.js')
        self.assertIsNotNone(
            re.search(r'paintStatus:\s*paintStatus', src),
            '必须导出 paintStatus 给页面用')

    def test_pages_use_shared(self):
        for page in ('pages/translate.js', 'pages/tts.js'):
            src = _read(page)
            self.assertIn('paintStatus', src, f'{page} 必须用共享实现')

    def test_no_duplicated_color_ternary(self):
        """不得再有 `kind === "err" ? ... : kind === "ok" ? ...` 这种重复三元。"""
        for page in ('pages/translate.js', 'pages/tts.js'):
            src = _read(page)
            self.assertNotIn('kind === "err" ? "var(--ink-rose)"', src,
                             f'{page} 里不应再内联上色三元表达式')

    def test_no_inline_ink_green_in_settings(self):
        src = _read('pages/settings.js')
        self.assertNotIn('style.color = "var(--ink-green)"', src,
                         'settings.js 的内联上色应改走 C.paintStatus')
        self.assertNotIn("style.color = 'var(--ink-green)'", src)
        self.assertNotIn('style.color = "var(--ink-rose)"', src)
        self.assertNotIn("style.color = 'var(--ink-rose)'", src)


class LangTableSingleSourceTest(unittest.TestCase):
    """守门 3：语言码表只有一份。"""

    def test_defined_once(self):
        """LANG_CODES 只能在 components.js 定义一次。

        ⚠ 不能用 `src.count('const LANG_CODES') == 1`：把定义改名成
        `const LANG_CODES_DISABLED = {` 后，字符串**仍含该前缀**，断言照样通过
        （反向验证抓到过，同类前缀假阳性第 18 次）。
        必须用**词边界**正则：`\\b` 在 `S` 与 `_` 之间不成立。
        """
        src = _read('ui/components.js')
        hits = re.findall(r'\bconst LANG_CODES\b', src)
        self.assertEqual(len(hits), 1,
                         'LANG_CODES 只能在 components.js 定义一次（共享单一来源）')

    def test_pages_do_not_redefine(self):
        for page in ('pages/translate.js', 'pages/settings.js'):
            src = _read(page)
            self.assertNotIn('const CODES = {', src,
                             f'{page} 不应再自带语言表副本')
            self.assertNotIn('const LANG_CODES = {', src,
                             f'{page} 不应再自带语言表副本')

    def test_pages_use_shared(self):
        self.assertIn('C.langName', _read('pages/translate.js'))
        self.assertIn('A.components.langName', _read('pages/settings.js'))

    def test_table_covers_backend_languages(self):
        """与后端 LANG_NAMES 对齐（后端加语言时这里会提醒一起改）。"""
        src = _read('ui/components.js')
        for name in ('自动检测', '英语', '中文', '日语', '韩语',
                     '法语', '德语', '西班牙语', '俄语'):
            self.assertIn(name, src, f'语言表缺少 {name}')

    def test_lang_options_still_works(self):
        """下拉框渲染依赖它，别改坏了。"""
        src = _read('ui/components.js')
        self.assertIn('function langOptions', src)
        self.assertIn('LANGS.map', src)


if __name__ == '__main__':
    unittest.main()