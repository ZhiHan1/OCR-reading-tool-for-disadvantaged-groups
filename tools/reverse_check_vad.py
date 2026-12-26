"""反向验证 Silero VAD 两个 bug 的守门（KB-PERF-016）。

回退任一修复后，`tests.test_vad_selection` 必须失败。
这两个都是**真会导致丢字**的 bug：
- 坐标偏移重复加 base → 区间越界 → 整段被丢弃
- 延迟输出 + 提前裁窗 → 段落到来时起点已丢
"""
import pathlib
import subprocess
import sys

VAD = pathlib.Path('core/asr_vad.py')
PIPE = pathlib.Path('qt_web/voice_pipeline.py')

CASES = [
    (VAD, '① 重新加 base 偏移（区间越界 → 丢字）',
     '                start = int(seg.start)',
     '                start = int(seg.start) + self._fed'),

    (PIPE, '② feed() 不再区分延迟型 VAD（提前裁窗 → 丢字）',
     '''        if self._vad_is_delayed():
            retain = 0
        else:
            retain = (self.pending_start if self.pending_start is not None
                      else self.processed_samples - 32000)''',
     '''        retain = (self.pending_start if self.pending_start is not None
                  else self.processed_samples - 32000)'''),

    (VAD, '③ 去掉 DELAYED_OUTPUT 标记',
     '    DELAYED_OUTPUT = True',
     '    DELAYED_OUTPUT = False'),
]

TEST = 'tests.test_vad_selection'


def run():
    out = subprocess.run([sys.executable, '-m', 'unittest', TEST, '-q'],
                         capture_output=True, text=True, encoding='utf-8', errors='replace')
    return out.returncode


def main():
    backups = {p: p.read_bytes() for p in {c[0] for c in CASES}}
    ok = True
    try:
        for path, label, old, new in CASES:
            text = backups[path].decode('utf-8')
            if old not in text:
                print(f'{label}: [跳过] 锚点未找到')
                ok = False
                continue
            path.write_bytes(text.replace(old, new, 1).encode('utf-8'))
            code = run()
            verdict = 'PASS（测试如预期失败）' if code != 0 else 'FAIL（回退后仍通过 = 守门无效）'
            if code == 0:
                ok = False
            print(f'{label}: {verdict}')
            path.write_bytes(backups[path])
    finally:
        for path, data in backups.items():
            path.write_bytes(data)
        print('源文件已还原。')
    code = run()
    print('还原后复测:', 'OK' if code == 0 else 'FAILED')
    return 0 if ok and code == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
