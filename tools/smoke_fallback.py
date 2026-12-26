"""真机验证：SenseVoice 缺失时是否真的回退到 Paraformer（KB-ASR-018）。

做法：临时把模型目录改名，模拟「换机器 / 清了磁盘 / 模型被挪走」，
观察语音流水线是否：
1. 回退到 funasr；
2. emit 出带原因的提示；
3. 真的能用 Paraformer 识别出文字。

⚠️ 必须在 finally 里把目录名改回来（KB-GOT-015）。
"""
from __future__ import annotations

import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

MODEL_DIR = ROOT / '模型' / '语音' / 'sensevoice-onnx'
HIDDEN = ROOT / '模型' / '语音' / '_sensevoice-onnx.bak'


def main() -> int:
    if not MODEL_DIR.is_dir():
        print(f'模型目录不存在，跳过: {MODEL_DIR}')
        return 0
    if HIDDEN.exists():
        print(f'残留的备份目录，请先处理: {HIDDEN}')
        return 1

    print('=' * 66)
    print('场景：SenseVoice 模型被挪走（模拟换机器/清磁盘）')
    print('=' * 66)

    ok = True
    try:
        MODEL_DIR.rename(HIDDEN)
        print(f'已临时隐藏: {MODEL_DIR.name}')

        from core import asr_sensevoice
        src = asr_sensevoice.resolve_sources(str(ROOT))
        print(f'resolve_sources -> ok={src.get("ok")}  reason={src.get("reason")}')
        if src.get('ok'):
            print('✗ 模型已隐藏却仍解析成功')
            ok = False

        # 走真实 prepare 流程
        from qt_web.voice_pipeline import VoicePipeline
        events = []
        pipeline = VoicePipeline(
            lambda kind, **data: events.append((kind, data.get('text', ''))))
        pipeline.asr.config = asr_sensevoice_import_config()
        msg = {'session': 1, 'model': {'id': 'paraformer_large', 'name': 'Paraformer-Large',
                                       'path': str(ROOT / '模型' / '语音' / 'paraformer-large')}}

        # 直接走 SenseVoice 分支
        pipeline.backend = 'sensevoice'
        pipeline._prepare_sensevoice()

        print(f'\n回退后的后端: {pipeline.backend}')
        print('事件:')
        for kind, text in events:
            if kind in ('model', 'preparing') and text:
                print(f'  [{kind}] {text}')

        if pipeline.backend != 'funasr':
            print('✗ 没有回退到 funasr')
            ok = False

        joined = ' '.join(t for _, t in events)
        if 'Paraformer' not in joined:
            print('✗ 没有告知用户回退到了 Paraformer')
            ok = False
        else:
            print('✓ 已明确告知回退')

        # 真识别一句，确认回退后可用
        from tools.verify_sensevoice import read_wav
        audio = read_wav(ROOT / 'tests' / 'data' / 'asr_zh_a.wav')
        text = pipeline._transcribe(audio)
        print(f'\n回退后识别: {text!r}')
        if not text:
            print('✗ 回退后无法识别')
            ok = False
        else:
            print('✓ 回退后能正常识别')

    finally:
        if HIDDEN.exists():
            HIDDEN.rename(MODEL_DIR)
            print(f'\n已恢复: {MODEL_DIR.name}')

    print()
    print('结论:', 'PASS' if ok else 'FAIL')
    return 0 if ok else 1


def asr_sensevoice_import_config():
    from core.config_manager import get_config
    cfg = get_config()
    cfg.set('asr', 'backend_engine', value='sensevoice')
    return cfg


if __name__ == '__main__':
    sys.exit(main())
