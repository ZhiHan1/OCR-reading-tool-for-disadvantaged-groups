"""
历史记录管理器
用于漫画模式和游戏模式的文本去重和新增检测

**为什么不用 NumPy**（KB-PERF-029）：
本文件早期标榜「NumPy 矢量化优化版」，但实测是**假向量化、反而更慢**：

- `self._text_hashes = np.append(self._text_hashes, hash(text))`
  —— 每加一条就**重分配整个数组**（而 `max_history` 默认只有 6）；
- `self._text_hashes = self._text_hashes[1:]`
  —— 超限时又整份复制一次；
- `np.any(self._text_hashes == text_hash)`
  —— 对 ≤6 个元素做 NumPy 比较，比逐条比较慢一个量级；
- `_batch_find_common_prefix_length` 逐字符串 `np.frombuffer` + 布尔比较，
  只为求公共前缀长度——字符串本身就很短，纯 Python 逐字符比较更快更直观；
- 模块级 `import numpy` 还会让「只想用个 6 条历史队列」的模块被迫拖入 numpy。
- 另有两处裸 `except:` 会吞掉一切异常。

**并行验证过**：旧实现的字节比较结果与逐字符比较**完全等价**
（`tools/verify_prefix_bug.py` 六组多字节用例 + `tools/bench_history.py`
随机用例），所以本次改写**不改变任何行为**，只是去掉 numpy 与冗余拷贝。

改为纯 Python 后：更快、不依赖 numpy、代码更短。
"""
from typing import List, Optional


class TextHistory:
    """文本历史记录项"""
    def __init__(self, text: str, timestamp: float):
        self.text = text
        self.timestamp = timestamp
        self._hash = hash(text)


def common_prefix_length(a: str, b: str) -> int:
    """两个字符串的公共前缀长度（**字符数**，不是字节数）。"""
    n = 0
    for x, y in zip(a, b):
        if x != y:
            break
        n += 1
    return n


class HistoryManager:
    """历史记录管理器"""

    def __init__(self, max_history: int = 6):
        """
        初始化历史记录管理器

        Args:
            max_history: 最大保存的历史记录数量（默认6次）
        """
        self.max_history = max_history
        self.history: List[TextHistory] = []

    def add(self, text: str) -> None:
        """添加新的文本到历史记录"""
        import time
        self.history.append(TextHistory(text, time.time()))
        # 保持历史记录在限制范围内
        while len(self.history) > self.max_history:
            self.history.pop(0)

    def get_last_text(self) -> Optional[str]:
        """获取最近一次的文本"""
        if self.history:
            return self.history[-1].text
        return None

    def clear(self) -> None:
        """清空历史记录"""
        self.history.clear()

    def is_duplicate(self, text: str) -> bool:
        """检查文本是否在历史记录中已存在（完全匹配）。

        直接逐条比较文本：条目数 ≤ 6，比建哈希数组更快，也没有哈希碰撞风险。
        """
        for item in self.history:
            if item.text == text:
                return True
        return False

    def find_new_content(self, current_text: str) -> Optional[str]:
        """
        智能检测新增内容（漫画模式核心算法）

        算法逻辑：
        1. 如果历史为空，返回全部文本（第一次扫描）
        2. 如果当前文本与最近一次完全相同，返回None（无新增）
        3. 如果当前文本包含最近一次文本作为前缀，返回新增部分
        4. 遍历历史记录（从最近到最旧），找到最长的公共前缀
        5. 如果找到公共前缀，返回新增部分
        6. 如果没有公共前缀，返回全部（可能是翻页了）

        Args:
            current_text: 当前识别的文本

        Returns:
            新增的文本，如果没有新增则返回None
        """
        current_text = current_text.strip()

        # 1. 第一次扫描，返回全部
        if not self.history:
            return current_text

        # 2. 与最近一次完全相同
        last_text = self.get_last_text()
        if current_text == last_text:
            return None

        # 3. 当前文本包含最近一次文本作为前缀
        if current_text.startswith(last_text):
            new_part = current_text[len(last_text):].strip()
            if new_part:
                return new_part
            return None

        # 4. 当前文本更短（可能是对话框刷新）
        if last_text and last_text.startswith(current_text):
            return current_text

        # 5. 计算所有历史记录的公共前缀长度（从最近到最旧）
        history_texts = [h.text for h in reversed(self.history)]
        prefix_lengths = self._batch_find_common_prefix_length(
            history_texts, current_text)

        # 找到最佳匹配
        best_match_idx = -1
        best_match_prefix_len = 0

        for i, (history_text, prefix_len) in enumerate(zip(history_texts, prefix_lengths)):
            # 如果公共前缀长度超过历史文本的80%，认为是延续
            if prefix_len > len(history_text) * 0.8 and prefix_len > best_match_prefix_len:
                best_match_prefix_len = prefix_len
                best_match_idx = i

        # 6. 如果找到了较好的匹配
        if best_match_idx >= 0 and best_match_prefix_len > 0:
            new_part = current_text[best_match_prefix_len:].strip()
            if new_part:
                return new_part
            return None

        # 7. 没有找到匹配，可能是新的一页，返回全部
        return current_text

    def _batch_find_common_prefix_length(self, texts: List[str],
                                         target: str) -> List[int]:
        """批量计算多个文本与目标文本的公共前缀长度（字符数）。"""
        return [common_prefix_length(t, target) for t in texts]

    def get_history_summary(self) -> str:
        """获取历史记录摘要（用于调试）"""
        if not self.history:
            return "历史记录为空"

        lines = [f"历史记录数量: {len(self.history)}/{self.max_history}"]
        for i, h in enumerate(self.history, 1):
            preview = h.text[:30] + "..." if len(h.text) > 30 else h.text
            lines.append(f"  {i}. {preview}")
        return "\n".join(lines)