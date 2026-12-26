"""反向验证「SenseVoice 成为默认档 + 回退保护」（KB-ASR-018）。

回退修复后，`tests.test_default_engine` 必须失败。
覆盖两个方向：
- 默认档改回 funasr → 默认值测试失败；
- 去掉回退 / 去掉告知 → 回退测试失败。
"""
import pathlib
import subprocess
import sys

DEFAULTS = pathlib.Path('defaults.yaml')
PIPE = pathlib.Path('qt_web/voice_pipeline.py')

CASES = [
    (DEFAULTS, '① 默认档改回 funasr',
     '  backend_engine: sensevoice',
     '  backend_engine: funasr'),

    (PIPE, '② 去掉回退（模型缺失直接报错）',
     """        if not sources.get('ok') or not asr_sensevoice.is_available():
            reason = sources.get('reason') if not sources.get('ok') else '未安装 sherpa-onnx'
            if self._fallback_to_funasr(reason):
                return""",
     """        if not sources.get('ok') or not asr_sensevoice.is_available():
            reason = sources.get('reason') if not sources.get('ok') else '未安装 sherpa-onnx'"""),

    (PIPE, '③ 回退但不告知（静默降级）',
     "            self.emit('model', text=f'已回退：Paraformer（SenseVoice 不可用：{reason}）')",
     "            pass"),

    (PIPE, '④ 回退后不清理 sensevoice 状态',
     "            self.backend = 'funasr'\n            self.sv = None\n            self._sv_key = None",
     "            self.backend = 'funasr'"),
]

TEST = 'tests.test_default_engine'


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
