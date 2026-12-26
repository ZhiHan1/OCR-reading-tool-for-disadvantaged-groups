"""热词纠错三个缺陷的回归测试（KB-ASR-021）。

**背景**：用合成语料实测 SenseVoice 发现三类稳定错字：
`GPE`→`TP1`、`质朴清盐`→`智谱清言`、`细胞线`→`漆包线`。
修之前只有 1 类能救，修之后三类全部救回（CER 22.5% → 12.5%）。

**三个缺陷**：

1. **显式映射被守卫误杀**
   用户写 `GPE=TP1`（纯字母）时，`_to_pinyin_key('GPE')` 原样返回，
   拼音判据必然失败 → 显式映射形同虚设。
   修法：显式映射无条件放行。

2. **重叠替换拼出乱码**
   `细胞线->漆包线` 与模糊池的 `包线->绕包线` 在同一区间重叠，
   两个都应用得到 `漆绕包线`。
   修法：按区间去重，长匹配优先。

3. **`applied` 为空时坐标错乱风险**
   旧代码在 `applied` 非空但 `len(applied) != len(matches)` 时，
   按原文坐标倒序替换。等长替换下恰好安全，但语义脆弱——
   现在明确处理「空则原样返回」并注明坐标语义。
"""
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent


class ExplicitMappingTest(unittest.TestCase):
    """守门 1：显式映射必须无条件放行。"""

    def setUp(self):
        from core import hotwords
        self.hw = hotwords

    def _with_hotwords(self, words):
        from core.config_manager import get_config
        cfg = get_config()
        old = list(cfg.get('asr', 'hotwords', default=[]) or [])
        cfg.set('asr', 'hotwords', value=list(words))
        self.hw.reload_hotwords()
        self.addCleanup(lambda: (cfg.set('asr', 'hotwords', value=old),
                                 self.hw.reload_hotwords()))

    def test_ascii_explicit_mapping_applies(self):
        """纯字母映射 `GPE=TP1` 必须生效（拼音判据对它无效）。"""
        self._with_hotwords(['GPE=TP1'])
        out = self.hw.apply_hotwords('用GPE子铜做样品')
        self.assertIn('TP1', out, f'显式映射未生效: {out}')
        self.assertNotIn('GPE', out)

    def test_cjk_explicit_mapping_applies(self):
        """中文显式映射也必须在守卫阶段放行。"""
        self._with_hotwords(['细胞线=漆包线'])
        out = self.hw.apply_hotwords('细胞线的绕包工艺')
        self.assertIn('漆包线', out, f'显式映射未生效: {out}')

    def test_explicit_pairs_parsed(self):
        self._with_hotwords(['GPE=TP1', '细胞线->漆包线', '阴极铜'])
        pairs = self.hw._explicit_pairs()
        self.assertIn(('GPE', 'TP1'), pairs)
        self.assertIn(('细胞线', '漆包线'), pairs)
        self.assertNotIn(('阴极铜', '阴极铜'), pairs,
                         '非显式条目不应进显式表')


class OverlapTest(unittest.TestCase):
    """守门 2：重叠替换不能拼出乱码。

    ⚠️ 必须走**真实** `apply_hotwords` 路径（配真实热词表），
    不能只测 `_drop_overlaps` 这个纯函数——那样把
    `_guard_matches` 末尾的 `return _drop_overlaps(kept)` 改成
    `return kept` 时，单元测试照样通过（反向验证抓到过）。
    """

    def setUp(self):
        from core import hotwords
        self.hw = hotwords

    def _with_hotwords(self, words):
        from core.config_manager import get_config
        cfg = get_config()
        old = list(cfg.get('asr', 'hotwords', default=[]) or [])
        cfg.set('asr', 'hotwords', value=list(words))
        self.hw.reload_hotwords()
        self.addCleanup(lambda: (cfg.set('asr', 'hotwords', value=old),
                                 self.hw.reload_hotwords()))

    def test_drop_overlaps_keeps_longer(self):
        matches = [
            {'original': '细胞线', 'replacement': '漆包线', 'start': 0, 'end': 3},
            {'original': '包线', 'replacement': '绕包线', 'start': 1, 'end': 3},
        ]
        kept = self.hw._drop_overlaps(matches)
        self.assertEqual(len(kept), 1, '重叠项只应保留一个')
        self.assertEqual(kept[0]['original'], '细胞线', '应保留更长的匹配')

    def test_non_overlapping_all_kept(self):
        matches = [
            {'original': '甲', 'replacement': 'A', 'start': 0, 'end': 1},
            {'original': '乙', 'replacement': 'B', 'start': 2, 'end': 3},
        ]
        self.assertEqual(len(self.hw._drop_overlaps(matches)), 2)

    def test_no_garbled_output_end_to_end(self):
        """端到端（真实匹配器）：不能出现 `漆绕包线` 这种拼接乱码。"""
        self._with_hotwords(['细胞线=漆包线', '绕包线'])
        out = self.hw.apply_hotwords('细胞线的绕包工艺')
        self.assertNotIn('漆绕包', out, f'出现拼接乱码: {out}')
        self.assertIn('漆包线', out)   # 长匹配必须赢

    def test_guard_pipeline_drops_overlap(self):
        """`_guard_matches` 出口不应返回互相重叠的替换。

        ⚠️ 诚实说明（反向验证的结论）：这条**不是当前行为修复的守门**。
        实测发现 `包线->绕包线` 会**先**被守卫的长度检查拒绝，
        所以 `_drop_overlaps` 目前是「双重保险」，去掉它不会产生
        可观测差异。本测试保留作为**契约声明**：
        出口不允许重叠，将来若有新的匹配路径绕过长度检查，它仍会拦住。
        """
        self._with_hotwords(['细胞线=漆包线', '绕包线'])
        raw = [
            {'original': '细胞线', 'replacement': '漆包线', 'start': 0, 'end': 3},
            {'original': '包线', 'replacement': '绕包线', 'start': 1, 'end': 3},
        ]
        out = self.hw._guard_matches('细胞线的绕包工艺', raw)
        self.assertEqual(len(out), 1,
                         '_guard_matches 出口不应返回重叠项')
        for a in out:
            for b in out:
                if a is b:
                    continue
                self.assertTrue(
                    a['end'] <= b['start'] or a['start'] >= b['end'],
                    f'出口存在重叠: {a} vs {b}')


class EmptyGuardResultTest(unittest.TestCase):
    """守门 3：所有替换都被守卫拒绝时必须原样返回。

    ⚠️ 必须用**真实**守卫逻辑（构造会被拒的匹配），
    不能 mock 掉 `_guard_matches`——mock 掉之后，把 `if not applied: return text`
    删掉测试也照样过（反向验证抓到过）。
    """

    def setUp(self):
        from core import hotwords
        self.hw = hotwords

    def _with_hotwords(self, words):
        from core.config_manager import get_config
        cfg = get_config()
        old = list(cfg.get('asr', 'hotwords', default=[]) or [])
        cfg.set('asr', 'hotwords', value=list(words))
        self.hw.reload_hotwords()
        self.addCleanup(lambda: (cfg.set('asr', 'hotwords', value=old),
                                 self.hw.reload_hotwords()))

    def test_guard_rejects_alignment_mismatch(self):
        """错位窗口在真实守卫下必须被拒。"""
        raw = [{'original': '朴清颜', 'replacement': '智谱清言', 'start': 0, 'end': 3}]
        kept = self.hw._guard_matches('质朴清颜', raw)
        self.assertEqual(kept, [], '错位窗口必须被真实守卫拒绝')

    def test_apply_returns_original_when_all_rejected(self):
        """全部被拒时，apply_hotwords 必须原样返回（真实路径）。"""
        self._with_hotwords(['智谱清言'])
        # 「质朴清颜」是错位匹配：首字「质/朴」与目标首字「智」读音不符
        text = '质朴清颜'
        out = self.hw.apply_hotwords(text)
        self.assertEqual(out, text,
                         '守卫拒绝全部替换时必须原样返回')

    def test_partial_reject_applies_only_valid(self):
        """部分被拒时只应用通过的那些。"""
        self._with_hotwords(['阴极铜', '昆仑万象'])
        text = '因极铜和昆仑万象'
        out = self.hw.apply_hotwords(text)
        self.assertIn('阴极铜', out, '同音错写应被纠正')
        self.assertIn('昆仑万象', out, '正确写法不应被改动')


class NoRegressionTest(unittest.TestCase):
    """守门 4：原有防误伤行为不能被改坏。"""

    def test_alignment_guard_still_works(self):
        """错位窗口（`质朴清颜` 被切成 `朴清颜`）仍须拒绝。"""
        from core import hotwords
        # 首字读音不符 → 拒绝
        self.assertFalse(hotwords._similar_head('朴', '智'))
        # 同音字 → 通过
        self.assertTrue(hotwords._similar_head('阴', '阴'))
        self.assertTrue(hotwords._similar_head('因', '阴'))

    def test_code_like_still_excluded_from_fuzzy(self):
        """牌号仍不进模糊池（会互相篡改）。"""
        from core import hotwords
        explicit, fuzzy = hotwords._split_for_fuzzy(
            ['BFe10-1-1', 'BFe30-1-1', '阴极铜', 'TP1'])
        self.assertNotIn('BFe10-1-1', fuzzy)
        self.assertNotIn('TP1', fuzzy)
        self.assertIn('阴极铜', fuzzy)

    def test_short_words_still_excluded_from_fuzzy(self):
        """两字词不进模糊池（会大量误伤）。"""
        from core import hotwords
        _explicit, fuzzy = hotwords._split_for_fuzzy(['铜线', '阴极铜'])
        self.assertNotIn('铜线', fuzzy)
        self.assertIn('阴极铜', fuzzy)

    def test_normal_text_untouched(self):
        """正常句子不能被误改。"""
        from core import hotwords
        for text in ('今天天气不错', '请把这份文档翻译成英文', '会议定在明天下午三点半'):
            self.assertEqual(hotwords.apply_hotwords(text), text,
                             f'正常文本被改动: {text}')


if __name__ == '__main__':
    unittest.main()
