import io
import statistics
import sys
import timeit

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
sys.path.insert(0, '.')

from core.deduplication_service import DeduplicationService as D  # noqa: E402

QUOTES = '!！?？。,.，、 \t\n'
data = ['你好，世界！这是一段测试文本。' * 5] * 50


def old_exact():
    """完全复刻原实现：每次调用都重建转换表。"""
    for x in data:
        table = str.maketrans('', '', QUOTES)
        x.translate(table)


def new_way():
    """复用类级转换表。"""
    for x in data:
        D._fast_clean_text(x)


r_old, r_new = [], []
for _ in range(7):
    r_old.append(timeit.timeit(old_exact, number=100))
    r_new.append(timeit.timeit(new_way, number=100))

mo = statistics.median(r_old) * 1000
mn = statistics.median(r_new) * 1000
verdict = '改善' if mn < mo else '无改善'

print('should_skip 档（50 段 × 1 次清理，重复 100 遍）:')
print(f'  旧（每调用建表）: {mo:8.1f} ms')
print(f'  新（复用类级表）: {mn:8.1f} ms')
print(f'  比值: {mo / mn:.2f}x  {verdict}')
print(f'  单次清理差: {(mo - mn) / (100 * 50) * 1000:.2f} us/次')
print()
print('注：should_skip 每次调 2 次清理，实际单帧收益 ≈ 上面数值 × 2')