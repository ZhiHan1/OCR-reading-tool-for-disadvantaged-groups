"""模拟一次扫描，看控制台实际输出（KB-GOT-016）。

**修复前**每帧输出：`[功能3] 历史记录数量: 1/20` + `[功能1控制器] 翻译未启用，朗读原文`
**修复后**应只输出扫描结果；有翻译时再输出译文。
"""
from __future__ import annotations

import io
import sys
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')


def main() -> int:
    from controllers.base_controller import BaseController

    print('=' * 64)
    print('场景 A：翻译未启用（用户反馈的场景）')
    print('=' * 64)
    print('修复前应看到：每帧刷一行「翻译未启用，朗读原文」')
    print('修复后应看到：什么都没有（决策走 logger.debug）')
    print('-' * 64)

    class Fake(BaseController):
        MODE = 'func1'
        LABEL = '功能1'

    tts = mock.Mock()
    c = Fake(None, tts, None, mock.Mock())
    c.config.get = lambda *a, **k: True
    c.on_result = lambda *a, **k: False

    buf = io.StringIO()
    with mock.patch('sys.stdout', buf):
        for i in range(3):
            c._speak_or_translate(f'第 {i + 1} 句测试文字')
    out = buf.getvalue()
    print(f'实际输出: {out!r}' if out else '实际输出: （空，符合预期）')

    print()
    print('=' * 64)
    print('场景 B：扫描到文字（功能3 路径）')
    print('=' * 64)

    # 用真实的去重/历史对象跑 _speak
    from controllers.func3_controller import Func3Controller
    from core.history_manager import HistoryManager

    ctrl = object.__new__(Func3Controller)
    ctrl.history = HistoryManager()
    ctrl.dedup = mock.Mock()
    ctrl.dedup.should_skip = lambda t: False
    ctrl.tts = mock.Mock()
    ctrl.on_result = lambda *a, **k: False
    ctrl.on_status_update = None
    ctrl.config = mock.Mock()
    ctrl.config.get = lambda *a, **k: False

    buf = io.StringIO()
    with mock.patch('sys.stdout', buf):
        ctrl._speak('今天天气不错')
        ctrl._speak('我们去公园吧')
    print(buf.getvalue().rstrip() or '（无输出）')

    print()
    print('=' * 64)
    print('场景 C：有翻译时（扫描结果 + 译文）')
    print('=' * 64)

    from controllers.translation_manager import TranslationManager

    tm = object.__new__(TranslationManager)
    import queue
    tm.request_queue = queue.Queue()
    tm.result_queue = queue.Queue()
    tm.ensure_model_loaded = lambda: True
    tm.generate = lambda text, src, tgt: f'[译文] {text}'
    tm._report_manual_failure = lambda mode: None

    buf = io.StringIO()
    with mock.patch('sys.stdout', buf):
        print('[功能3] 扫描结果: 今天天气不错', flush=True)
        tm._translate_and_queue('今天天气不错', 'zh', 'en', 'func3')
    print(buf.getvalue().rstrip() or '（无输出）')
    results = list(tm.result_queue.queue)
    print(f'结果队列: {results}')

    print()
    print('结论：控制台应只有「扫描结果」与「翻译 结果」两类用户可见内容。')
    return 0


if __name__ == '__main__':
    sys.exit(main())
