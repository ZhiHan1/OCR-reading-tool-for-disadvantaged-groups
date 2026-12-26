"""反向验证配置输出修复（KB-GOT-017）。

回退修复后，`tests.test_config_output` 必须失败。
特别注意两个方向：
- 把 `logger.debug` 改回 `print` → 刷屏测试必须失败；
- 把**失败路径**的 print 也换成 logger → 失败可见性测试必须失败
  （修刷屏时一刀切会丢掉错误提示）。
"""
import pathlib
import subprocess
import sys

CM = pathlib.Path('core/config_manager.py')

CASES = [
    ('① 成功加载改回 print（复现刷屏）',
     '        logger.debug("[配置] 已加载配置文件: %s", self.config_path)',
     '        print(f"[配置] 已加载配置文件: {self.config_path}")'),

    ('② 文件不存在也不再提示（一刀切丢错误）',
     '            print(f"[配置] 配置文件不存在: {self.config_path}")',
     '            logger.debug("配置文件不存在: %s", self.config_path)'),

    ('③ 加载失败也不再提示',
     '            print(f"[配置] 加载配置文件失败: {e}")',
     '            logger.debug("加载配置文件失败: %s", e)'),
]

TEST = 'tests.test_config_output'


def run():
    out = subprocess.run([sys.executable, '-m', 'unittest', TEST, '-q'],
                         capture_output=True, text=True, encoding='utf-8', errors='replace')
    return out.returncode


def main():
    original = CM.read_bytes()
    ok = True
    try:
        for label, old, new in CASES:
            text = original.decode('utf-8')
            if old not in text:
                print(f'{label}: [跳过] 锚点未找到')
                ok = False
                continue
            CM.write_bytes(text.replace(old, new, 1).encode('utf-8'))
            code = run()
            verdict = 'PASS（测试如预期失败）' if code != 0 else 'FAIL（回退后仍通过 = 守门无效）'
            if code == 0:
                ok = False
            print(f'{label}: {verdict}')
            CM.write_bytes(original)
    finally:
        CM.write_bytes(original)
        print('源文件已还原。')
    code = run()
    print('还原后复测:', 'OK' if code == 0 else 'FAILED')
    return 0 if ok and code == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
