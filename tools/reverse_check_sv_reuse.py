"""反向验证 SenseVoice 模型复用（KB-ASR-017）。

回退修复后，`tests.test_sensevoice_reuse` 必须失败。
约定：try/finally 还原（KB-GOT-015）。
"""
import pathlib
import subprocess
import sys

PIPELINE = pathlib.Path('qt_web/voice_pipeline.py')

CASES = [
    ('① 恢复「每次都新建识别器」',
     "        if self.sv is not None and self._sv_key == key and self.sv.is_loaded():\n"
     "            # 已加载且参数一致：直接复用，不再构造 native 识别器。\n"
     "            self.emit('model', text=self._describe_sv(sources, cached=True))\n"
     "            return\n",
     ''),

    ('② 指纹不含语言（改语言不重建）',
     "        if self.sv is not None and self._sv_key == key and self.sv.is_loaded():",
     "        if self.sv is not None and self._sv_key == key[:2] and self.sv.is_loaded():"),

    ('③ __init__ 不再初始化 _sv_key',
     "        self._sv_key = None\n",
     ''),
]

TEST = 'tests.test_sensevoice_reuse'


def run():
    out = subprocess.run([sys.executable, '-m', 'unittest', TEST, '-q'],
                         capture_output=True, text=True, encoding='utf-8', errors='replace')
    return out.returncode


def main():
    original = PIPELINE.read_bytes()
    ok = True
    try:
        for label, old, new in CASES:
            text = original.decode('utf-8')
            if old not in text:
                print(f'{label}: [跳过] 锚点未找到')
                ok = False
                continue
            PIPELINE.write_bytes(text.replace(old, new, 1).encode('utf-8'))
            code = run()
            verdict = 'PASS（测试如预期失败）' if code != 0 else 'FAIL（回退后仍通过 = 守门无效）'
            if code == 0:
                ok = False
            print(f'{label}: {verdict}')
            PIPELINE.write_bytes(original)
    finally:
        PIPELINE.write_bytes(original)
        print('源文件已还原。')
    code = run()
    print('还原后复测:', 'OK' if code == 0 else 'FAILED')
    return 0 if ok and code == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
