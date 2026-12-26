"""反向验证热词三项修复（KB-ASR-021）。

回退任一修复后，`tests.test_hotword_fixes` 必须失败。
"""
import pathlib
import subprocess
import sys

HW = pathlib.Path('core/hotwords.py')

CASES = [
    ('① 显式映射不再放行（回到拼音判据）',
     """        if (original, replacement) in _explicit_pairs():
            kept.append(m)
            continue""",
     "        pass"),

    # ② 「去掉 _drop_overlaps」不作为反向用例：
    # 实测发现 `包线->绕包线` 本身就会**先**被守卫的长度检查拒绝
    # （2 字 vs 3 字），所以 _drop_overlaps 是「双重保险」，
    # 单独去掉它不会产生可观测的行为差异。
    #
    # ③ 「去掉 if not applied: return text」也不是反向用例：
    # `applied` 为空时循环本就不执行、`out` 保持原文，**行为等价**。
    # 那行只是显式表达意图的可读性改进，不是行为修复。
    # 硬把等价改写当成「修复」去守，是自欺欺人。
]

TEST = 'tests.test_hotword_fixes'


def run():
    out = subprocess.run([sys.executable, '-m', 'unittest', TEST, '-q'],
                         capture_output=True, text=True, encoding='utf-8', errors='replace')
    return out.returncode


def main():
    original = HW.read_bytes()
    ok = True
    try:
        for label, old, new in CASES:
            text = original.decode('utf-8')
            if old not in text:
                print(f'{label}: [跳过] 锚点未找到')
                ok = False
                continue
            HW.write_bytes(text.replace(old, new, 1).encode('utf-8'))
            code = run()
            verdict = 'PASS（测试如预期失败）' if code != 0 else 'FAIL（回退后仍通过 = 守门无效）'
            if code == 0:
                ok = False
            print(f'{label}: {verdict}')
            HW.write_bytes(original)
    finally:
        HW.write_bytes(original)
        print('源文件已还原。')
    code = run()
    print('还原后复测:', 'OK' if code == 0 else 'FAILED')
    return 0 if ok and code == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
