"""反向验证：热词链路不拉 torch（KB-PERF-022）。

回退修复后，`tests.test_hotword_no_torch` 必须失败。
"""
import pathlib
import subprocess
import sys

HW = pathlib.Path('core/hotwords.py')

CASES = [
    ('① 恢复 funasr 包内导入（`_build` 里）',
     "    module = _matcher_module()\n"
     "    if module is None:\n"
     "        return None\n"
     "    build_postprocess_hotword_matcher = getattr(\n"
     "        module, 'build_postprocess_hotword_matcher', None)",
     "    from funasr.utils.postprocess_hotwords import build_postprocess_hotword_matcher"),

    ('② 恢复 funasr 包内导入（`_similar_head` 里）',
     "    module = _matcher_module()\n"
     "    if module is None:\n"
     "        return True\n"
     "    _to_pinyin_key = getattr(module, '_to_pinyin_key', None)",
     "    from funasr.utils.postprocess_hotwords import _to_pinyin_key"),

    ('③ 去掉按路径加载，改成普通包导入',
     "        spec = importlib.util.spec_from_file_location(\n"
     "            \"_ocr_hotword_matcher\", str(target))",
     "        from funasr.utils import postprocess_hotwords as _m\n"
     "        return _m"),
]

TEST = 'tests.test_hotword_no_torch'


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
