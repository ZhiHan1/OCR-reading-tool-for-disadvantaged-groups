"""反向验证 SenseVoice 接入（KB-GOT-005/015）。

对每处修复/接入点做「回退 → 测试必须失败 → 还原」。
约定：try/finally 还原，中途崩溃也不能留下坏状态。
"""
import pathlib
import subprocess
import sys

PIPELINE = pathlib.Path('qt_web/voice_pipeline.py')
SENSEVOICE = pathlib.Path('core/asr_sensevoice.py')

CASES = [
    (PIPELINE, '① 打乱后处理顺序（先热词再清理）',
     '        text = _clean_text(raw)\n        text = apply_hotwords(text)\n'
     '        return filter_hallucination(text, len(audio) / 16, active_ms(audio))',
     '        text = apply_hotwords(raw)\n        text = _clean_text(text)\n'
     '        return filter_hallucination(text, len(audio) / 16, active_ms(audio))'),

    (PIPELINE, '② 去掉 _transcribe 的后端分派（只剩 FunASR）',
     "        if self.backend == 'sensevoice':\n"
     "            raw = self.sv.transcribe(audio) if self.sv is not None else ''\n"
     '        else:',
     '        if False:\n'
     "            raw = ''\n"
     '        else:'),

    (SENSEVOICE, '③ 让运行期解析重新依赖 DSH 目录',
     '    # 2) 本项目目录\n    local = model_dir(root)',
     '    # 2) 本项目目录\n    from core import asr_model_locator\n'
     '    local = model_dir(root)'),

    (PIPELINE, '④ 缺模型时静默降级（不抛错）',
     "        if not sources.get('ok'):\n            raise RuntimeError(",
     "        if not sources.get('ok'):\n            self.sv = None\n            return\n        if False:\n            raise RuntimeError("),
]

TEST = 'tests.test_sensevoice_backend'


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
