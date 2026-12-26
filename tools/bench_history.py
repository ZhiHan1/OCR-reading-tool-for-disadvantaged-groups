"""证明改写前后 `HistoryManager` 行为完全等价，并测性能（KB-PERF-029）。

**为什么要这个脚本**：我在改写时一度声称旧实现有多字节「丢字 bug」，
实测证明**是我算错了**（Python 的 `len(str)` 是字符数，旧代码自洽）。
既然误会是自己造成的，就必须用严格等价性验证来兜底——
不能靠"看起来一样"就宣布行为不变。

做法：
1. 把旧实现（NumPy 版）原样复刻成 `OldHistory`；
2. 用**随机生成**的中英混合文本，逐步对比两个实现的每一个输出；
3. 顺带测两者性能。
"""
from __future__ import annotations

import io
import random
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

import numpy as np  # noqa: E402

from core.history_manager import HistoryManager  # noqa: E402


class OldHistory:
    """修改前的实现，原样复刻（用于等价性对照）。"""

    def __init__(self, max_history: int = 6):
        self.max_history = max_history
        self.history = []          # [(text, timestamp)]
        self._text_hashes = np.array([], dtype=np.int64)

    def add(self, text):
        self.history.append(text)
        self._text_hashes = np.append(self._text_hashes, hash(text))
        if len(self.history) > self.max_history:
            self.history.pop(0)
            self._text_hashes = self._text_hashes[1:]

    def get_last_text(self):
        return self.history[-1] if self.history else None

    def is_duplicate(self, text):
        if len(self._text_hashes) == 0:
            return False
        return bool(np.any(self._text_hashes == hash(text)))

    def _batch(self, texts, target):
        if not texts:
            return []
        target_bytes = np.frombuffer(target.encode('utf-8'), dtype=np.uint8)
        out = []
        for text in texts:
            text_bytes = np.frombuffer(text.encode('utf-8'), dtype=np.uint8)
            min_len = min(len(text_bytes), len(target_bytes))
            if min_len == 0:
                out.append(0)
                continue
            comparison = text_bytes[:min_len] == target_bytes[:min_len]
            if np.all(comparison):
                common_text = (target[:len(text)] if len(text) < len(target)
                               else text[:len(target)])
                out.append(len(common_text))
            else:
                first_diff = np.argmax(~comparison)
                common_prefix = (target_bytes[:first_diff].tobytes()
                                 .decode('utf-8', errors='ignore'))
                out.append(len(common_prefix))
        return out

    def find_new_content(self, current_text):
        current_text = current_text.strip()
        if not self.history:
            return current_text
        last_text = self.get_last_text()
        if current_text == last_text:
            return None
        if current_text.startswith(last_text):
            new_part = current_text[len(last_text):].strip()
            return new_part or None
        if last_text and last_text.startswith(current_text):
            return current_text
        history_texts = list(reversed(self.history))
        prefix_lengths = self._batch(history_texts, current_text)
        best_idx, best_len = -1, 0
        for i, (ht, pl) in enumerate(zip(history_texts, prefix_lengths)):
            if pl > len(ht) * 0.8 and pl > best_len:
                best_len, best_idx = pl, i
        if best_idx >= 0 and best_len > 0:
            new_part = current_text[best_len:].strip()
            return new_part or None
        return current_text


ALPHABET = '你好世界阅读理解测试内容第一行第二行abc日本語テキスト，。！ \n起源'


def rand_text(rng, lo=0, hi=40):
    return ''.join(rng.choice(ALPHABET) for _ in range(rng.randint(lo, hi)))


def main() -> int:
    rng = random.Random(20261118)
    old = OldHistory(max_history=6)
    new = HistoryManager(max_history=6)

    mismatches = []
    checks = 0
    for step in range(4000):
        # 一半概率生成"上一句的延续"，逼出前缀/重叠分支
        if step and rng.random() < 0.5:
            base = old.get_last_text() or ''
            cut = rng.randint(0, len(base))
            text = base[:cut] + rand_text(rng, 0, 12)
        else:
            text = rand_text(rng)

        # 对比 find_new_content
        a = old.find_new_content(text)
        b = new.find_new_content(text)
        checks += 1
        if a != b:
            mismatches.append(('find_new_content', text, a, b))

        # 对比 is_duplicate（在 add 之前）
        da = old.is_duplicate(text)
        db = new.is_duplicate(text)
        checks += 1
        if da != db:
            mismatches.append(('is_duplicate', text, da, db))

        old.add(text)
        new.add(text)
        if old.get_last_text() != new.get_last_text():
            mismatches.append(('get_last_text', text, old.get_last_text(),
                               new.get_last_text()))
        checks += 1

    print('=' * 74)
    print('等价性验证（4000 步随机输入，含延续/重叠/多字节/空串）')
    print('=' * 74)
    print(f'  对比点: {checks}')
    print(f'  不一致: {len(mismatches)}')
    if mismatches:
        for kind, text, a, b in mismatches[:5]:
            print(f'    {kind}: text={text!r}  旧={a!r}  新={b!r}')
        print('  ✗ 行为不等价，不能上线')
        return 1
    print('  ✓ 行为完全等价')

    # ---- 性能 ----
    print()
    print('=' * 74)
    print('性能对比（各 2000 轮 add + find_new_content）')
    print('=' * 74)
    corpus = [rand_text(rng, 20, 300) for _ in range(400)]

    def bench(cls):
        h = cls(max_history=6)
        t0 = time.perf_counter()
        for _ in range(2000):
            t = corpus[rng.randrange(len(corpus))]
            h.is_duplicate(t)
            h.find_new_content(t)
            h.add(t)
        return (time.perf_counter() - t0) * 1000

    t_old = statistics.median(bench(OldHistory) for _ in range(3))
    t_new = statistics.median(bench(HistoryManager) for _ in range(3))
    print(f'  旧（NumPy 版）: {t_old:8.1f} ms')
    print(f'  新（纯 Python）: {t_new:8.1f} ms')
    speed = t_old / t_new if t_new else 0
    print(f'  → {"快" if t_new < t_old else "慢"} {abs(t_old - t_new):.1f} ms '
          f'（{speed:.2f}×）')
    return 0


if __name__ == '__main__':
    sys.exit(main())