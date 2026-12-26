"""证明 ASR 与 OCR 的「清理空格」是两套不同需求，不能合并（KB-PERF-042）。

评审建议「抽 core/text_utils.py 合并两套实现」。本脚本用真实用例验证
**合并会改变用户可见输出**，因此结论是「不合并，只记录差异」。

两套实现：
- `core/asr_service._clean_text`：给 **ASR 模型输出**用，
  要去 SenseVoice 标签、合并中文 token 间空格、把分开的字母牌号（B F e 1 0）接起来。
- `core/text_corrector._clean_spaces`：给 **OCR 文本**用，
  中文/标点之间去空格，并把**所有连续空白折叠成一个空格**（保留英文词间距）。
"""
from __future__ import annotations

import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

from utils.env_limits import apply_runtime_limits  # noqa: E402

apply_runtime_limits()

CASES = [
    ('<|zh|>你好 世界', 'SenseVoice 标签 + 中文间空格'),
    ('阴极 铜 价格 上涨', '中文 token 间空格'),
    ('牌号 B F e 1 0 - 1 - 1 的 铜 管', '分开的字母数字牌号'),
    ('Hello world 这是 中文', '英文词间距需要保留'),
    ('中文  多个   空格', '连续空白'),
    ('括号 ）内 容（ 前面', '中文括号'),
    ('温度 25 . 5 度', '数字与标点'),
]


def main() -> int:
    from core.asr_service import _clean_text
    from core.text_corrector import TextCorrector

    corrector = TextCorrector()

    print('=' * 92)
    print('ASR 清理 vs OCR 清理（同一输入，两种结果）')
    print('=' * 92)
    print(f'{"输入":<30} {"ASR _clean_text":<26} {"OCR _clean_spaces":<24} {"一致":>4}')
    print('-' * 92)

    diffs = 0
    for text, note in CASES:
        a = _clean_text(text)
        b = corrector._clean_spaces(text)
        same = a == b
        if not same:
            diffs += 1
        print(f'{text:<30} {a!r:<26} {b!r:<24} {"是" if same else "否":>4}')

    print()
    print('=' * 92)
    print(f'  共 {len(CASES)} 组，差异 {diffs} 组')
    print()

    # 指出关键行为差异
    print('  关键差异：')
    t = 'Hello world 这是 中文'
    print(f"    - 英文词间距：ASR 保留 {_clean_text(t)!r}；OCR 保留 "
          f"{corrector._clean_spaces(t)!r}（都保留英文空格，但整体策略不同）")
    t2 = '中文  多个   空格'
    print(f"    - 连续空白：ASR {_clean_text(t2)!r}；OCR {corrector._clean_spaces(t2)!r}")
    t3 = '牌号 B F e 1 0 - 1 - 1 的 铜 管'
    print(f"    - 字母牌号：ASR {_clean_text(t3)!r}")
    print(f"                OCR {corrector._clean_spaces(t3)!r}")

    print()
    print('=' * 92)
    print('  结论：两者面向**不同来源**（ASR 模型输出 / OCR 识别文本），')
    print('        行为差异是有意的。强行合并会改变用户可见文本，')
    print('        属于「重构引起的功能变化」，不做。')
    print('        只把差异记录在 knowledge 里，避免以后有人再提同样建议。')
    return 0


if __name__ == '__main__':
    sys.exit(main())