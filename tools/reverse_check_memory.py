"""反向验证内存与资源上限（KB-ASR-020）。

回退修复后，`tests.test_memory_limits` 必须失败。
"""
import pathlib
import subprocess
import sys

SV = pathlib.Path('core/asr_sensevoice.py')

CASES = [
    ('① 去掉超长音频校验', 
     '        seconds = x.size / SAMPLE_RATE\n'
     '        if seconds > MAX_AUDIO_SECONDS:',
     '        seconds = x.size / SAMPLE_RATE\n'
     '        if False:'),

    ('② 去掉 finally 里的主动释放',
     '        finally:\n'
     '            # 主动断开引用，让大对象在返回前就可回收（而不是等帧退出）\n'
     '            del stream\n'
     '            del x',
     '        finally:\n'
     '            pass'),

    ('③ stream 改成实例缓存（会常驻）',
     '            stream = recognizer.create_stream()',
     '            stream = self._stream = recognizer.create_stream()'),

    ('④ 默认线程数改成 8',
     '                 threads: int = 2,',
     '                 threads: int = 8,'),
]

TEST = 'tests.test_memory_limits'


def run():
    out = subprocess.run([sys.executable, '-m', 'unittest', TEST, '-q'],
                         capture_output=True, text=True, encoding='utf-8', errors='replace')
    return out.returncode


def main():
    original = SV.read_bytes()
    ok = True
    try:
        for label, old, new in CASES:
            text = original.decode('utf-8')
            if old not in text:
                print(f'{label}: [跳过] 锚点未找到')
                ok = False
                continue
            SV.write_bytes(text.replace(old, new, 1).encode('utf-8'))
            code = run()
            verdict = 'PASS（测试如预期失败）' if code != 0 else 'FAIL（回退后仍通过 = 守门无效）'
            if code == 0:
                ok = False
            print(f'{label}: {verdict}')
            SV.write_bytes(original)
    finally:
        SV.write_bytes(original)
        print('源文件已还原。')
    code = run()
    print('还原后复测:', 'OK' if code == 0 else 'FAILED')
    return 0 if ok and code == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
