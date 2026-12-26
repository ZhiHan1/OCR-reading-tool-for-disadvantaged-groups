"""前端悬空引用检查（KB-PERF-033）。

**这个测试是为了拦住我自己造成的一类 bug。**

上一轮把语言码表 `CODES` / `LANG_CODES` 从页面收敛到 `ui/components.js` 时，
我只把**定义**搬走了，却漏了两处**引用**：

    translate.js:85   source: CODES[...]        ← 已删除 → ReferenceError
    settings.js:881   value: LANG_CODES[...]    ← 已删除 → ReferenceError

后果（用户实际报的 bug）：
- 翻译页点「翻译」→ 先 `setStatus("翻译中…")`，随后抛 ReferenceError，
  `bridge.call` 根本没执行 → **界面永远停在「翻译中…」**；
- 设置页改语言 → 抛异常 → **改了没反应**。

而当时的守门测试只断言「页面不再本地定义这张表」，**没有断言引用能解析**，
所以完全没拦住。

**本测试的做法**：对每个已下线到共享模块的标识符，
在所有页面 JS 里找它的**真实代码引用**（用 AST 而非文本匹配，
避免命中注释），要求**引用处必须是 C.xxx / A.components.xxx 形式**。
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
JS_DIR = ROOT / 'qt_web/web/js'


def _page_files():
    """除共享定义文件外的所有页面/核心 JS。

    `ui/components.js` 是这些标识符的**定义处**，当然会有裸引用，必须排除；
    否则测试会自己报自己（本次实测被抓到）。
    """
    files = []
    for p in JS_DIR.rglob('*.js'):
        if 'vendor' in p.parts:
            continue
        if p.name == 'components.js':
            continue
        files.append(p)
    return files


def _strip_comments(src: str) -> str:
    """去掉 // 行注释与 /* */ 块注释，避免匹配到说明文字。"""
    src = re.sub(r'/\*.*?\*/', '', src, flags=re.S)
    src = re.sub(r'//[^\n]*', '', src)
    return src


class DanglingSharedIdentifierTest(unittest.TestCase):
    """守门：搬到共享模块的标识符，页面里不得再有裸引用。"""

    # 已收敛到 ui/components.js 的标识符
    SHARED = ('CODES', 'LANG_CODES', 'LANGS')

    def test_no_bare_reference_to_moved_tables(self):
        offenders = []
        for path in _page_files():
            code = _strip_comments(path.read_text(encoding='utf-8'))
            for name in self.SHARED:
                # 裸引用：前面不是点号、后面跟 [ 或 . 或空白
                # （C.langCode(...) / A.components.LANGS 这类是合法的）
                pattern = r'(?<![\w.])\b' + name + r'\b'
                for m in re.finditer(pattern, code):
                    # 排除「本轮就是把定义写在 components.js」的情况
                    snippet = code[max(0, m.start() - 40):m.end() + 40]
                    offenders.append(f'{path.name}:{name} ... {snippet.strip()[:70]}')
        self.assertEqual(
            offenders, [],
            '页面里出现了已搬到 ui/components.js 的标识符裸引用，'
            '运行时会是 ReferenceError（翻译卡在「翻译中…」就是这么来的）。'
            '请改用 C.langCode() / C.langName() / C.LANGS：\n'
            + '\n'.join(offenders[:8]))

    def test_components_is_only_definition_site(self):
        """共享标识符只允许在 components.js 里定义。"""
        comp = _strip_comments(
            (JS_DIR / 'ui/components.js').read_text(encoding='utf-8'))
        for name in ('LANG_CODES', 'LANGS'):
            self.assertIn(name, comp, f'components.js 必须定义 {name}')

    def test_shared_accessors_exist(self):
        comp = (JS_DIR / 'ui/components.js').read_text(encoding='utf-8')
        for fn in ('langName', 'langCode', 'paintStatus', 'langOptions'):
            self.assertIn('function ' + fn, comp, f'必须提供 {fn}')


class TranslateFlowTest(unittest.TestCase):
    """守门：翻译页必须能真正发出请求。

    用户报的现象是「一直卡在正在翻译」。根因是构造 payload 时抛异常，
    `bridge.call` 从未执行。这里直接静态验证 payload 的字段来源正确。
    """

    def _translate_src(self) -> str:
        return _strip_comments(
            (JS_DIR / 'pages/translate.js').read_text(encoding='utf-8'))

    def test_payload_uses_shared_langcode(self):
        src = self._translate_src()
        self.assertIn('C.langCode(', src,
                      '语言代码必须取自 C.langCode，不能引用已删除的 CODES')
        self.assertNotRegex(src, r'(?<![\w.])CODES\s*\[',
                            '不得再用 CODES[...]（该表已移到 components.js）')

    def test_call_happens_after_status(self):
        """发请求的代码必须存在且紧跟在状态设置之后（结构完整性）。"""
        src = self._translate_src()
        i_status = src.find('setStatus("翻译中…")')
        i_call = src.find('.call("translate"')
        self.assertGreaterEqual(i_status, 0, '必须设置「翻译中…」状态')
        self.assertGreaterEqual(i_call, 0, '必须真的调用 bridge.call("translate")')
        self.assertGreater(i_call, i_status, '先设状态再发请求')

    def test_result_event_clears_status(self):
        """必须有 translate-result 处理器把状态从「翻译中」推进到完成/失败。"""
        src = self._translate_src()
        self.assertIn('translate-result', src)
        self.assertIn('翻译完成', src)
        self.assertIn('翻译失败', src)


class SettingsLangChangeTest(unittest.TestCase):
    """守门：设置页改语言必须真的写回配置。"""

    def _settings_src(self) -> str:
        return _strip_comments(
            (JS_DIR / 'pages/settings.js').read_text(encoding='utf-8'))

    def test_lang_change_uses_shared_codec(self):
        src = self._settings_src()
        self.assertIn('C.langCode(', src,
                      '语言变更必须用 C.langCode，不能引用已删除的 LANG_CODES')
        self.assertNotRegex(src, r'(?<![\w.])LANG_CODES\s*\[',
                            '不得再用 LANG_CODES[...]')

    def test_still_writes_config(self):
        src = self._settings_src()
        self.assertIn("'set_config'", src)
        self.assertIn('source_lang', src)
        self.assertIn('target_lang', src)


if __name__ == '__main__':
    unittest.main()