"""history_manager 去 NumPy 与分组布局的守门测试（KB-PERF-028 / 029）。

**KB-PERF-029：`history_manager` 的「NumPy 矢量化」是假的**
- `np.append(self._text_hashes, hash(text))` 每加一条就重分配整个数组（队列只有 6 条！）
- `self._text_hashes[1:]` 超限时再整份复制
- `np.any(self._text_hashes == text_hash)` 对 ≤6 个元素做 NumPy 比较
- `_batch_find_common_prefix_length` 逐字符串 `np.frombuffer` + 布尔比较

实测（`tools/bench_history.py`）：
    旧（NumPy 版）  72.4 ms
    新（纯 Python）   7.5 ms   → **快 9.66 倍**
且 12000 个随机对比点**行为完全等价**。

> 说明：我一开始误判旧实现有「多字节丢字 bug」，实测证明**是我算错了**
> （Python 的 `len(str)` 是字符数，旧代码自洽）。所以这里只能声称
> 「去掉冗余 + 更快」，不能声称「修了 bug」。

**KB-PERF-028：`groupRows` 的排序比较器反复触发强制布局**
每次比较调 2 次 `getBoundingClientRect()`，之后每个元素再取一次，
n 个元素 → O(n log n) 次强制同步布局，且紧跟 `innerHTML` 之后（布局最脏）。
"""
import ast
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _history_src() -> str:
    return (ROOT / 'core/history_manager.py').read_text(encoding='utf-8')


def _router_src() -> str:
    return (ROOT / 'qt_web/web/js/router.js').read_text(encoding='utf-8')


class NoNumpyInHistoryTest(unittest.TestCase):
    """守门 1：history_manager 不得再依赖 numpy。"""

    def test_no_numpy_import(self):
        """用 AST 检查真实 import 节点（文本匹配会命中注释里的 `np.` 示例）。"""
        tree = ast.parse(_history_src())
        mods = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                mods.extend(a.name for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                mods.append(node.module)
        self.assertNotIn('numpy', mods,
                         'history_manager 不应再 import numpy'
                         '（6 条队列不需要向量化，且会拖累导入它的模块）')

    def test_no_text_hashes_array(self):
        """不应保留哈希数组。

        ⚠ 必须用 AST 检查真实的属性访问，不能 `assertNotIn('_text_hashes', src)`：
        文件**文档字符串里**就有 `self._text_hashes = np.append(...)` 的说明文字，
        文本匹配会命中注释而误报（本次实测被抓到，同类问题第 16 次）。
        """
        tree = ast.parse(_history_src())
        hits = [n.attr for n in ast.walk(tree)
                if isinstance(n, ast.Attribute) and n.attr == '_text_hashes']
        self.assertEqual(hits, [],
                         '不应再维护 _text_hashes 数组：直接比较文本更快，'
                         '也没有哈希碰撞风险')

    def test_no_bare_except(self):
        """裸 except 会吞掉一切异常（连 KeyboardInterrupt 都吞）。"""
        tree = ast.parse(_history_src())
        bare = []
        for node in ast.walk(tree):
            if isinstance(node, ast.ExceptHandler) and node.type is None:
                bare.append(node.lineno)
        self.assertEqual(bare, [], f'不应有裸 except（行号：{bare}）')

    def test_common_prefix_helper_exists(self):
        src = _history_src()
        self.assertIn('def common_prefix_length', src,
                      '公共前缀应提成可单独测试的纯函数')


class HistoryBehaviorTest(unittest.TestCase):
    """守门 2：行为契约（改写前后必须一致）。"""

    def setUp(self):
        from core.history_manager import HistoryManager
        self.h = HistoryManager(max_history=3)

    def test_first_scan_returns_all(self):
        self.assertEqual(self.h.find_new_content('  第一段  '), '第一段')

    def test_identical_returns_none(self):
        self.h.add('同样的内容')
        self.assertIsNone(self.h.find_new_content('同样的内容'))

    def test_prefix_extension_returns_tail(self):
        self.h.add('前半段')
        self.assertEqual(self.h.find_new_content('前半段后半段'), '后半段')

    def test_shrunk_text_returns_current(self):
        self.h.add('很长的一段话')
        self.assertEqual(self.h.find_new_content('很长'), '很长')

    def test_max_history_enforced(self):
        for i in range(10):
            self.h.add(f'第{i}段')
        self.assertEqual(len(self.h.history), 3,
                         'max_history 必须生效（旧实现依赖数组切片同步，易失配）')
        self.assertEqual(self.h.get_last_text(), '第9段')

    def test_multibyte_prefix(self):
        """多字节字符的前缀计算：字符数而非字节数。"""
        from core.history_manager import common_prefix_length
        self.assertEqual(common_prefix_length('你好', '你好世界'), 2)
        self.assertEqual(common_prefix_length('日本語', '日本語テスト'), 3)
        self.assertEqual(common_prefix_length('abc', 'abd'), 2)
        self.assertEqual(common_prefix_length('', 'x'), 0)

    def test_is_duplicate(self):
        self.h.add('重复项')
        self.assertTrue(self.h.is_duplicate('重复项'))
        self.assertFalse(self.h.is_duplicate('别的'))

    def test_clear(self):
        self.h.add('x')
        self.h.clear()
        self.assertEqual(len(self.h.history), 0)
        self.assertIsNone(self.h.get_last_text())


class GroupRowsLayoutTest(unittest.TestCase):
    """守门 3：groupRows 只读一次布局。"""

    def test_measures_once(self):
        src = _router_src()
        idx = src.find('function groupRows')
        self.assertGreaterEqual(idx, 0, '必须找到 groupRows')
        block = src[idx:idx + 900]
        # 必须先把 rect 取进数组
        self.assertIn('.map(', block,
                      '必须先把 top 取进数组，再排序')
        # 排序比较器里不能再调 getBoundingClientRect
        sort_idx = block.find('.sort(')
        self.assertGreaterEqual(sort_idx, 0)
        sort_block = block[sort_idx:sort_idx + 200]
        self.assertNotIn('getBoundingClientRect', sort_block,
                         '排序比较器里不得调 getBoundingClientRect'
                         '（每次比较都是强制同步布局）')

    def test_layout_read_count(self):
        """整个 groupRows 里的布局读取次数应为常数（1 次 map）。"""
        src = _router_src()
        idx = src.find('function groupRows')
        end = src.find('\n  }', idx)
        block = src[idx:end]
        n = block.count('getBoundingClientRect')
        self.assertEqual(n, 1,
                         f'groupRows 里只应有 1 处布局读取，实际 {n} 处')


if __name__ == '__main__':
    unittest.main()