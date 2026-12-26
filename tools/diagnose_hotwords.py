"""诊断：为什么这些错字没被热词救回（KB-ASR-021）。

对每个没救回的用例，逐步打印热词模块的判定过程：
- 拼音序列是否匹配
- 触发了哪条守卫（等长 / 首字读音 / 逐字校验 / 最短字数）
"""
from __future__ import annotations

import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

CASES = [
    ('用GPE子铜做样品，注意退火温度。', 'TP1', '紫铜'),
    ('热词表里要加上昆仑万象和质朴清盐。', '智谱清言', '质朴清盐'),
    ('细胞线的绕包工艺需要严格控制张力。', '漆包线', '细胞线'),
]


def main() -> int:
    from pypinyin import lazy_pinyin
    from rapidfuzz import fuzz

    from core import hotwords as hw

    print('=== 热词模块的内部判据 ===')
    print(f'FUZZY_MIN_CHARS = {hw.FUZZY_MIN_CHARS}（模糊池最短字数）')
    print()

    for text, target, wrong in CASES:
        print('=' * 70)
        print(f'文本: {text}')
        print(f'目标热词: {target}   实际错写: {wrong}')
        print('-' * 70)

        py_t = lazy_pinyin(target)
        py_w = lazy_pinyin(wrong)
        print(f'拼音 目标: {py_t}')
        print(f'拼音 错写: {py_w}')

        if len(target) != len(wrong):
            print(f'  ✗ 长度不同（{len(target)} vs {len(wrong)}）→ _guard_matches 直接拒绝')
        else:
            scores = [fuzz.ratio(a, b) / 100.0 for a, b in zip(py_t, py_w)]
            print(f'  逐字相似度: {[round(s, 2) for s in scores]}')
            bad = sum(1 for s in scores if s < 0.6)
            print(f'  对不上的字数: {bad}（_is_plausible_typo 要求 ≤1）')
            head = fuzz.ratio(py_t[0], py_w[0]) / 100.0 if py_t and py_w else 0
            print(f'  首字相似度: {head:.2f}（_similar_head 要求 ≥0.5 且首字母相同）')

        whole = fuzz.ratio(''.join(py_t), ''.join(py_w)) / 100.0
        print(f'  整串相似度: {whole:.4f}（阈值 0.80）')

        if hw._is_code_like(target):
            print(f'  ✗ {target} 被判为牌号，不进模糊池（只能显式映射）')

        # 实际调用
        matcher = hw._matcher()
        if matcher is None:
            print('  matcher 为 None（未配置热词）')
        else:
            fixed, matches = matcher.apply_text(text)
            kept = hw._guard_matches(text, [m.as_dict() for m in matches])
            print(f'  原始匹配: {[m.as_dict() for m in matches]}')
            print(f'  守卫后保留: {kept}')
            print(f'  最终输出: {fixed!r}')
        print()

    return 0


if __name__ == '__main__':
    sys.exit(main())
