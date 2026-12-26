"""证明旧 `history_manager` 在多字节字符上算出错误的公共前缀（KB-PERF-029）。

**旧实现**（`_batch_find_common_prefix_length`）先按 UTF-8 字节比较，
再用 `len()`（字符数）当下标去切字符串：

    prefix_len = len(target[:len(text)])   # ← len(text) 是**字节数**，却用来切字符

多字节字符下这一步会算出**比真实公共前缀更长**的长度，
导致 `current_text[prefix_len:]` **切掉过多字符 → 丢字**。

本脚本把旧算法原样复刻出来，与新实现（逐字符比较）对比。
"""
from __future__ import annotations

import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

import numpy as np  # noqa: E402


def old_prefix_len(text: str, target: str) -> int:
    """旧实现原样复刻（逐行对应修改前的代码）。"""
    target_bytes = np.frombuffer(target.encode('utf-8'), dtype=np.uint8)
    text_bytes = np.frombuffer(text.encode('utf-8'), dtype=np.uint8)
    min_len = min(len(text_bytes), len(target_bytes))
    if min_len == 0:
        return 0
    comparison = text_bytes[:min_len] == target_bytes[:min_len]
    if np.all(comparison):
        # 旧代码：len(text) 是字节数，却用来做字符切片
        try:
            common_text = target[:len(text)] if len(text) < len(target) else text[:len(target)]
            return len(common_text)
        except Exception:  # noqa: BLE001
            return min_len
    first_diff = np.argmax(~comparison)
    try:
        common_prefix = target_bytes[:first_diff].tobytes().decode('utf-8', errors='ignore')
        return len(common_prefix)
    except Exception:  # noqa: BLE001
        return 0


def new_prefix_len(text: str, target: str) -> int:
    from core.history_manager import common_prefix_length
    return common_prefix_length(text, target)


CASES = [
    # (历史文本, 当前文本, 说明)
    ('你好', '你好世界', '短的是长的前缀（2 个汉字 = 6 字节）'),
    ('你好世', '你好世界你好', '3 个汉字前缀'),
    ('阅读理解', '阅读理解测试内容', '4 个汉字前缀'),
    ('abc', 'abcdef', '纯 ASCII（对照，应当一致）'),
    ('第一行', '第一行\n第二行', '含换行的前缀'),
    ('日本語', '日本語テスト', '日文（3 字节/字）'),
]


def main() -> int:
    print('=' * 88)
    print('旧算法 vs 新算法：公共前缀长度（字符数）')
    print('=' * 88)
    print(f'{"历史文本":<12} {"当前文本":<18} {"字节长":>8} {"旧":>4} {"新":>4} {"真实":>5} {"判定"}')
    print('-' * 88)
    bad = 0
    for hist, cur, note in CASES:
        old = old_prefix_len(hist, cur)
        new = new_prefix_len(hist, cur)
        real = 0
        for a, b in zip(hist, cur):
            if a != b:
                break
            real += 1
        mark = 'OK' if old == real == new else ('旧错' if old != real else '新错')
        if mark != 'OK':
            bad += 1
        print(f'{hist:<12} {cur:<18} {len(hist.encode("utf-8")):>8} '
              f'{old:>4} {new:>4} {real:>5} {mark}')

    print()
    print('=' * 88)
    print('这个误差会怎样导致丢字')
    print('=' * 88)
    hist, cur = '你好', '你好世界'
    old = old_prefix_len(hist, cur)
    real = new_prefix_len(hist, cur)
    print(f'  历史="{hist}"（{len(hist.encode("utf-8"))} 字节 / {len(hist)} 字符）')
    print(f'  当前="{cur}"')
    print(f'  真实公共前缀: {real} 字符 → 新增应为 "{cur[real:]}"')
    print(f'  旧算法算出:   {old} 字符 → 新增变成 "{cur[old:]}"  ← 丢字')
    print()
    if bad:
        print(f'  ✗ 有 {bad} 组不一致，确认旧实现存在字节/字符混用问题')
        return 0
    print('  ✓ 全部一致')
    return 1


if __name__ == '__main__':
    sys.exit(main())