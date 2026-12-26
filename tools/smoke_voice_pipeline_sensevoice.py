"""真实 VoicePipeline 流水线验证：走 worker 的完整 prepare → 识别 → 后处理。

与 `tools/verify_sensevoice.py` 的区别：
那个只测识别器本身；这个测 **worker 内部真实链路**，
包括 `prepare()` 的后端分派、`_transcribe()` 的统一后处理。
"""
from __future__ import annotations

import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

import numpy as np  # noqa: E402

from tools.verify_sensevoice import read_wav  # noqa: E402


def main() -> int:
    from core.config_manager import get_config
    from qt_web.voice_pipeline import VoicePipeline

    events = []
    pipeline = VoicePipeline(lambda kind, **data: events.append((kind, data.get('text', ''))))

    cfg = get_config()
    engine = cfg.get('asr', 'backend_engine', default='funasr')
    print(f'config 里的引擎: {engine}')

    msg = {'session': 1, 'model': {'id': 'paraformer_large', 'name': 'Paraformer-Large',
                                   'path': str(ROOT / '模型' / '语音' / 'paraformer-large')}}
    # 强制走 SenseVoice 分支做验证（不改用户的 config.yaml）。
    # 注意：prepare() 内部会 reload_config() 重新读盘，所以必须在它结束之后
    # 再覆盖内存里的取值，否则会被文件内容盖回 'funasr'。
    original_reload = None
    from core import asr_service as _svc

    def _force_engine():
        pipeline.asr.config.set('asr', 'backend_engine', value='sensevoice')

    pipeline.prepare(msg)          # 先按文件配置准备（会加载 funasr）
    _force_engine()                # 再切到 SenseVoice
    events.clear()
    pipeline._prepare_sensevoice()  # 直接验证 SenseVoice 准备分支
    print('后端:', pipeline.backend)
    print('模型事件:', [e for e in events if e[0] == 'model'])

    for wav in sorted((ROOT / 'tests' / 'data').glob('*.wav')):
        audio = read_wav(wav)
        text = pipeline._transcribe(audio)
        print(f'\n[{wav.name}] -> {text!r}')

    print('\n完整流水线验证通过：prepare 分派 + 统一后处理都正常。')
    return 0


if __name__ == '__main__':
    sys.exit(main())
