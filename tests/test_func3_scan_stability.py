# -*- coding: utf-8 -*-
"""守门测试：功能3 实时扫描的候选稳定、完整识别与翻译不被打断。

2026-12-22 用户反馈：
> 使用功能3实时扫描朗读时，翻译功能有时候会直接被打断，然后直接读下一句；
> 而且扫描不全，特别是英文，翻译成中文容易漏字，导致翻译语句不对。
> 后续反馈：翻译模式下仍然漏句——OCR 已经扫到，但走到翻译时被「挤掉」。

根因是几条叠加：
1. 视频背景变化会让同一句字幕的 OCR 结果逐帧抖动（多一个背景符号块、
   少一个词、英文空格粘连）。功能3 过去要求逐字完全一致，永远攒不满
   `stable_frames`；切走时又「补读」未确认候选，于是半句/乱码被送去翻译。
2. 翻译请求一入队就调用 `tts.stop_current()`，新译文还没生成就把上一句
   正在播放的译文拦腰截断。
3. 实时翻译队列曾用「只保留最新请求」+ generation 作废旧结果：下一条字幕
   在上一句翻译完成前到来时，上一句会被直接丢弃，表现为 OCR 已扫描但
   没有译文/漏句。现已改为按 FIFO 顺序翻译全部已确认句子。

运行：py -3.14 -m unittest tests.test_func3_scan_stability -v
"""
import sys
import queue
import threading
import time
import types
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PIL import Image  # noqa: E402

import controllers.func3_controller as func3_module  # noqa: E402
import controllers.scan_mode_controller as scan_module  # noqa: E402
from controllers.func3_controller import Func3Controller  # noqa: E402
from controllers.game_mode_controller import GameModeController  # noqa: E402
from controllers.manga_controller import MangaController  # noqa: E402
from controllers.translation_manager import TranslationManager  # noqa: E402
from controllers.translation_manager import MANUAL_MODE  # noqa: E402
from controllers.translation_manager import TranslationResult  # noqa: E402
from core.tts import TTSManager  # noqa: E402
from core.deduplication_service import DeduplicationService  # noqa: E402
from core.ocr_engine import OCREngine  # noqa: E402


class _Config:
    """支持 config.get(*keys, default=...) 的嵌套字典配置。"""

    def __init__(self, data):
        self.data = data

    def get(self, *keys, default=None):
        value = self.data
        for key in keys:
            if isinstance(value, dict) and key in value:
                value = value[key]
            else:
                return default
        return value


def _func3_config():
    return _Config({
        "ocr": {
            "skip_unchanged": True,
            "func3": {
                "scan_interval": 0.01,
                "repeat_cooldown": 3.0,
                "similarity_threshold": 0.85,
                "min_length_for_similarity": 3,
                "stable_frames": 2,
                "short_text_max_len": 2,
            },
        },
        "translation": {
            "func3_enabled": True,
            "source_lang": "auto",
            "target_lang": "zh",
        },
    })


@contextmanager
def _patch_config(config):
    with mock.patch.object(func3_module, "get_config", return_value=config), \
            mock.patch.object(scan_module, "get_config", return_value=config):
        yield


class _FakeTTS:
    def __init__(self):
        self.spoken = []
        self.stop_calls = 0
        self.lock = threading.Lock()

    def speak(self, text, interrupt=False, dedup=True, realtime=False):
        with self.lock:
            self.spoken.append(text)

    def stop_current(self):
        with self.lock:
            self.stop_calls += 1

    def restart(self):
        pass


class _FakeScreenshot:
    def __init__(self, image):
        self.image = image
        self.calls = 0

    def capture_region(self, region):
        self.calls += 1
        return self.image


class _FakeOCR:
    def __init__(self, text):
        self.text = text
        self.calls = 0

    def recognize(self, image):
        self.calls += 1
        return self.text


class Func3CandidateTest(unittest.TestCase):
    """候选确认必须抗 OCR 抖动，且绝不朗读未确认的中间态。"""

    def _make_controller(self, config=None):
        cfg = config or _func3_config()
        tts = _FakeTTS()
        ctrl = Func3Controller(
            None, tts, None,
            DeduplicationService(repeat_cooldown=3.0, similarity_threshold=0.85),
        )
        ctrl.on_result = lambda *args, **kwargs: False
        return ctrl, tts, cfg

    def test_jitter_cluster_speaks_best_complete_text_once(self):
        ctrl, tts, cfg = self._make_controller()
        partial = "The quick brown fox"
        full = "The quick brown fox jumps over the lazy dog."
        with _patch_config(cfg):
            ctrl._on_text(partial)   # 单帧半句：不能读
            ctrl._on_text(full)      # 与候选相似且更完整：确认并读完整版
            ctrl._on_text(full)
        self.assertEqual(tts.spoken, [full])

    def test_spacing_variant_prefers_properly_spaced_text(self):
        ctrl, tts, cfg = self._make_controller()
        merged = "Please remember to save yourwork before closing the application."
        spaced = "Please remember to save your work before closing the application."
        with _patch_config(cfg):
            ctrl._on_text(merged)
            ctrl._on_text(spaced)
        self.assertEqual(tts.spoken, [spaced])

    def test_unconfirmed_candidate_discarded_on_switch_and_disappear(self):
        ctrl, tts, cfg = self._make_controller()
        fragment = "The quick brown"
        next_sentence = "Completely different sentence here."
        with _patch_config(cfg):
            ctrl._on_text(fragment)
            ctrl._on_text(next_sentence)
            self.assertEqual(tts.spoken, [], "切换时不得补读未确认候选")
            ctrl._on_text(next_sentence)
            self.assertEqual(tts.spoken, [next_sentence])

            ctrl._on_text("Another fragment")
            ctrl._on_text("")
            self.assertEqual(tts.spoken, [next_sentence], "消失时不得补读未确认候选")
            ctrl._on_text("Another fragment")
            ctrl._on_text("Another fragment")
            self.assertEqual(tts.spoken, [next_sentence, "Another fragment"])

    def test_single_garbled_frame_does_not_break_confirmation(self):
        ctrl, tts, cfg = self._make_controller()
        full = "Please remember to save your work before closing the application."
        garbled = "Plead e ster o ore otr e ere oton"
        with _patch_config(cfg):
            ctrl._on_text(full)
            ctrl._on_text(garbled)
            self.assertEqual(tts.spoken, [], "乱码单帧不能确认")
            ctrl._on_text(full)
            ctrl._on_text(full)
        self.assertEqual(tts.spoken, [full])

    def test_similar_new_sentence_is_not_swallowed_after_previous_read(self):
        """相似度 0.8~0.85 的新字幕不能被当成已读旧候选吞掉。"""
        ctrl, tts, cfg = self._make_controller()
        first = "I love playing football."
        second = "I love playing basketball."
        with _patch_config(cfg):
            ctrl._on_text(first)
            ctrl._on_text(first)
            self.assertEqual(tts.spoken, [first])

            ctrl._on_text(second)
            ctrl._on_text(second)
            self.assertEqual(tts.spoken, [first, second])

    def test_ocr_jitter_does_not_resubmit_partial_translation(self):
        """复现旧流程：半句候选切走时被补读，触发两次翻译请求。"""
        cfg = _func3_config()
        tts = _FakeTTS()
        service = _RecordingTranslationService()
        tm = TranslationManager(cfg, tts, translation_service=service)
        tm.start_worker()
        self.addCleanup(tm.stop_worker)

        ctrl = Func3Controller(
            None, tts, None,
            DeduplicationService(repeat_cooldown=3.0, similarity_threshold=0.85),
        )
        ctrl.on_result = lambda mode, text, status=False, display=None: (
            tm.auto_translate_if_enabled(text, mode) if not status else False
        )
        partial = "The quick brown fox"
        full = "The quick brown fox jumps over the lazy dog."
        with _patch_config(cfg):
            ctrl._on_text(partial)
            ctrl._on_text(full)
            ctrl._on_text(full)

        results = self._wait_results(tm, count=1)
        self.assertEqual([(r.text, r.mode) for r in results], [(f"译:{full}", "func3")])
        self.assertEqual(service.calls, [full], "只应翻译确认后的完整句")
        self.assertEqual(tts.stop_calls, 0, "入队翻译不得打断当前朗读")

    @staticmethod
    def _wait_results(tm, count, timeout=2.0):
        deadline = time.time() + timeout
        results = []
        while time.time() < deadline:
            results.extend(tm.drain_results())
            if len(results) >= count:
                return results
            time.sleep(0.01)
        return results


class ScanModeNoBackfillTest(unittest.TestCase):
    """漫画 / 游戏模式同样不得在切换或消失时补读未确认候选。"""

    def test_manga_does_not_speak_unconfirmed_candidate(self):
        tts = _FakeTTS()
        ctrl = MangaController(None, tts, None)
        ctrl.on_result = lambda *args, **kwargs: False
        with _patch_config(_func3_config()):
            ctrl._on_text("First line")      # 只出现一帧，未确认
            ctrl._on_text("")                # 消失：不得补读
            self.assertEqual(tts.spoken, [])
            ctrl._on_text("Second line")
            ctrl._on_text("Second line")     # 连续两帧才确认
        self.assertEqual(tts.spoken, ["Second line"])

    def test_game_does_not_speak_unconfirmed_candidate(self):
        tts = _FakeTTS()
        ctrl = GameModeController(None, tts, None)
        ctrl.on_result = lambda *args, **kwargs: False
        with _patch_config(_func3_config()):
            ctrl._on_text("You walk")        # 打字机中间态，未确认
            ctrl._on_text("")                # 画面切走：不得补读
            self.assertEqual(tts.spoken, [])
            ctrl._on_text("You walk in")
            ctrl._on_text("You walk in")     # 连续两帧才确认
        self.assertEqual(tts.spoken, ["You walk in"])


class _RecordingTranslationService:
    """同步返回、记录调用顺序的假翻译后端。"""

    def __init__(self):
        self.current_model = object()
        self.model_name = "fake"
        self.calls = []
        self.lock = threading.Lock()

    def _ensure_model_loaded(self):
        return True

    def translate_with_lang(self, text, source_lang="auto", target_lang="zh"):
        with self.lock:
            self.calls.append(text)
        return "译:" + text


def _lag_config(max_lag, modes=("func3",)):
    """带实时翻译滞后预算的配置（按需打开若干模式的自动翻译）。"""
    cfg = _func3_config()
    cfg.data["translation"]["max_lag_seconds"] = max_lag
    for mode in modes:
        cfg.data["translation"][f"{mode}_enabled"] = True
    return cfg


class _BlockingTranslationService(_RecordingTranslationService):
    """按文本阻塞翻译，用来稳定复现「翻译中又来了新请求」的竞态。"""

    def __init__(self, texts):
        super().__init__()
        self.started = {text: threading.Event() for text in texts}
        self.release = {text: threading.Event() for text in texts}

    def translate_with_lang(self, text, source_lang="auto", target_lang="zh"):
        with self.lock:
            self.calls.append(text)
        self.started[text].set()
        if not self.release[text].wait(timeout=3.0):
            raise TimeoutError(f"测试未释放翻译: {text}")
        return "译:" + text


class TranslationManagerTest(unittest.TestCase):
    def test_enqueue_does_not_interrupt_current_speech(self):
        cfg = _func3_config()
        tts = _FakeTTS()
        tm = TranslationManager(cfg, tts, translation_service=_RecordingTranslationService())
        tm.start_worker()
        self.addCleanup(tm.stop_worker)

        self.assertTrue(tm.auto_translate_if_enabled("First sentence.", "func3"))
        self.assertTrue(tm.auto_translate_if_enabled("Second sentence.", "func3"))
        self.assertEqual(tts.stop_calls, 0,
                         "翻译请求入队时不能 stop_current，否则会截断上一句译文")

    def test_inflight_and_pending_sentences_are_all_translated_in_order(self):
        """新字幕不能挤掉正在翻译或排队中的旧字幕（功能3 漏句根因）。"""
        texts = ["First sentence.", "Second sentence.", "Third sentence."]
        cfg = _func3_config()
        tts = _FakeTTS()
        service = _BlockingTranslationService(texts)
        tm = TranslationManager(cfg, tts, translation_service=service)
        tm.start_worker()
        self.addCleanup(tm.stop_worker)

        self.assertTrue(tm.auto_translate_if_enabled(texts[0], "func3"))
        self.assertTrue(service.started[texts[0]].wait(timeout=2.0),
                        "工作线程应已开始翻译第一句")

        # 第一句还在翻译时又来了第二、三句：三句都必须按顺序翻译，不能互相挤掉。
        self.assertTrue(tm.auto_translate_if_enabled(texts[1], "func3"))
        self.assertTrue(tm.auto_translate_if_enabled(texts[2], "func3"))

        results = []
        for index, text in enumerate(texts):
            service.release[text].set()
            results.extend(self._wait_results(tm, count=len(results) + 1))
            if index + 1 < len(texts):
                next_text = texts[index + 1]
                self.assertTrue(service.started[next_text].wait(timeout=2.0),
                                f"应继续处理下一句: {next_text}")

        self.assertEqual([(r.text, r.mode) for r in results],
                         [(f"译:{text}", "func3") for text in texts])

    def test_manual_failure_is_explicit_not_inferred_from_empty_text(self):
        """手动翻译失败必须显式 ``ok=False``，不能靠「文本为空」反推（KB-PERF-044 A）。

        旧实现往结果队列塞 ``("", MANUAL_MODE)``，调用方唯一能用的判据是
        「文本为空」——可空串本身也可能是合法的空译文，两种含义挤在一个字段里。
        """
        tm = TranslationManager(_func3_config(), _FakeTTS(),
                                translation_service=_RecordingTranslationService())
        tm.ensure_model_loaded = lambda: True
        tm.generate = lambda text, src, tgt: ""   # 模型无响应

        tm._translate_and_queue("无法翻译的文本", "auto", "zh", MANUAL_MODE)

        results = tm.drain_results()
        self.assertEqual(len(results), 1)
        self.assertFalse(results[0].ok, "失败必须由 ok=False 表达")
        self.assertEqual(results[0].text, "")
        self.assertEqual(results[0].mode, MANUAL_MODE)
        self.assertTrue(results[0].error, "失败要带一句可显示的失败原因")

    def test_successful_translation_is_marked_ok(self):
        """成功结果 ``ok=True`` 且 error 为空——界面不必再猜。"""
        tm = TranslationManager(_func3_config(), _FakeTTS(),
                                translation_service=_RecordingTranslationService())
        tm._translate_and_queue("Hello", "auto", "zh", MANUAL_MODE)

        results = tm.drain_results()
        self.assertEqual(len(results), 1)
        self.assertTrue(results[0].ok)
        self.assertEqual(results[0].text, "译:Hello")
        self.assertEqual(results[0].error, "")

    @staticmethod
    def _wait_results(tm, count, timeout=2.0):
        deadline = time.time() + timeout
        results = []
        while time.time() < deadline:
            results.extend(tm.drain_results())
            if len(results) >= count:
                return results
            time.sleep(0.01)
        return results


class _SlowTranslationService(_RecordingTranslationService):
    """每句固定耗时，用来构造「排队中已有更新请求」的稳定时序。"""

    def __init__(self, delay=0.15):
        super().__init__()
        self.delay = delay

    def translate_with_lang(self, text, source_lang="auto", target_lang="zh"):
        with self.lock:
            self.calls.append(text)
        time.sleep(self.delay)
        return "译:" + text


class TranslationLagBoundTest(unittest.TestCase):
    """实时字幕必须有滞后上界，否则 FIFO 队列会把延迟越拖越远（「卡住」）。

    根因（2026-12-22 实测）：处理速度天然低于字幕速度——
    翻译 0.27~5.0s、朗读 1.0~20s，而字幕最快 0.8s 一句。
    FIFO 又删掉了旧版唯一的上界（入队时 stop_current）。现在的契约是：
    只有「已经有更新请求在排队」且本句超过 max_lag_seconds 时才丢弃，
    从而保证静态文档 / 只有一句时永不截断。
    """

    def _manager(self, cfg, service):
        tm = TranslationManager(cfg, _FakeTTS(), translation_service=service)
        tm.start_worker()
        self.addCleanup(tm.stop_worker)
        return tm

    @staticmethod
    def _wait_results(tm, count, timeout=3.0):
        deadline = time.time() + timeout
        results = []
        while time.time() < deadline:
            results.extend(tm.drain_results())
            if len(results) >= count:
                return results
            time.sleep(0.01)
        return results

    def test_stale_sentence_is_dropped_when_newer_one_is_queued(self):
        """中间句过期且有更新句排队 → 丢弃，算力留给最新句。"""
        texts = ["Old sentence.", "Middle sentence.", "Newest sentence."]
        service = _BlockingTranslationService(texts)
        tm = self._manager(_lag_config(0.05), service)

        tm.auto_translate_if_enabled(texts[0], "func3")
        self.assertTrue(service.started[texts[0]].wait(timeout=2.0))
        tm.auto_translate_if_enabled(texts[1], "func3")
        time.sleep(0.08)  # 越过 0.05s 预算
        tm.auto_translate_if_enabled(texts[2], "func3")

        service.release[texts[0]].set()
        self.assertTrue(service.started[texts[2]].wait(timeout=3.0),
                        "过期中间句应被跳过，直接处理最新句")
        service.release[texts[2]].set()

        results = self._wait_results(tm, count=2)
        self.assertEqual([(r.text, r.mode) for r in results],
                         [(f"译:{texts[0]}", "func3"), (f"译:{texts[2]}", "func3")])
        self.assertEqual(service.calls, [texts[0], texts[2]],
                         "过期句不能再消耗一次模型推理")
        self.assertEqual(tm.skipped_stale_count(), 1)

    def test_newest_sentence_is_never_dropped(self):
        """没有更新请求时必须读完——静态文档不能被拦腰截断。"""
        texts = ["First sentence.", "Second sentence."]
        service = _BlockingTranslationService(texts)
        tm = self._manager(_lag_config(0.05), service)

        tm.auto_translate_if_enabled(texts[0], "func3")
        self.assertTrue(service.started[texts[0]].wait(timeout=2.0))
        tm.auto_translate_if_enabled(texts[1], "func3")
        time.sleep(0.08)

        service.release[texts[0]].set()
        self.assertTrue(service.started[texts[1]].wait(timeout=3.0),
                        "最后一句即使已过期也必须翻译")
        service.release[texts[1]].set()
        results = self._wait_results(tm, count=2)
        self.assertEqual([(r.text, r.mode) for r in results],
                         [(f"译:{texts[0]}", "func3"), (f"译:{texts[1]}", "func3")])
        self.assertEqual(tm.skipped_stale_count(), 0)

    def test_max_lag_zero_never_drops_anything(self):
        """max_lag_seconds=0 = 宁可滞后也要全读（用户可选策略）。"""
        texts = ["First.", "Second.", "Third."]
        service = _SlowTranslationService(delay=0.15)
        tm = self._manager(_lag_config(0), service)

        for text in texts:
            self.assertTrue(tm.auto_translate_if_enabled(text, "func3"))

        results = self._wait_results(tm, count=3, timeout=5.0)
        self.assertEqual([(r.text, r.mode) for r in results],
                         [(f"译:{text}", "func3") for text in texts])
        self.assertEqual(service.calls, texts, "0 预算时每一句都必须翻译")
        self.assertEqual(tm.skipped_stale_count(), 0)

    def test_manga_and_game_never_drop_stale_sentences(self):
        """漫画 / 游戏是顺序阅读的正文，漏一句就是丢内容，永不丢弃。"""
        for mode in ("manga", "game"):
            with self.subTest(mode=mode):
                texts = ["Old line.", "Middle line.", "New line."]
                service = _SlowTranslationService(delay=0.15)
                tm = self._manager(_lag_config(0.05, modes=(mode,)), service)

                for text in texts:
                    self.assertTrue(tm.auto_translate_if_enabled(text, mode))

                results = self._wait_results(tm, count=3, timeout=5.0)
                self.assertEqual([(r.text, r.mode) for r in results],
                                 [(f"译:{text}", mode) for text in texts])
                self.assertEqual(service.calls, texts,
                                 "漫画/游戏模式的排队句子不能被当成过期字幕丢掉")
                self.assertEqual(tm.skipped_stale_count(), 0)

    def test_reset_auto_clears_only_that_mode(self):
        """停止扫描只清本模式的自动待办，手动翻译与其它模式不受影响。"""
        cfg = _lag_config(6.0, modes=("func3", "manga"))
        tm = TranslationManager(cfg, _FakeTTS(),
                                translation_service=_RecordingTranslationService())
        # 不启动工作线程：只验证队列层面的清理
        self.assertTrue(tm.auto_translate_if_enabled("Func3 line", "func3"))
        self.assertTrue(tm.auto_translate_if_enabled("Manga line", "manga"))
        tm.enqueue_manual("Manual text", "auto", "zh")
        tm.result_queue.put(TranslationResult("译:Func3 line", "func3"))
        tm.result_queue.put(TranslationResult("译:Manga line", "manga"))
        tm.result_queue.put(TranslationResult("译:Manual text", MANUAL_MODE))

        dropped = tm.reset_auto("func3")
        self.assertEqual(dropped, 2, "应清掉 1 条请求 + 1 条结果")

        kept = []
        while True:
            try:
                kept.append(tm.request_queue.get_nowait())
            except queue.Empty:
                break
        self.assertEqual([item["text"] for item in kept], ["Manga line", "Manual text"])

        kept_results = tm.drain_results()
        self.assertEqual([(r.text, r.mode) for r in kept_results],
                         [("译:Manga line", "manga"), ("译:Manual text", MANUAL_MODE)])

        # 清空后同一句必须能重新提交（忘掉「连续重复」记录）
        self.assertTrue(tm.auto_translate_if_enabled("Func3 line", "func3"))
        self.assertEqual(tm.request_queue.qsize(), 1,
                         "清空后同一句应重新入队，而不是被当成重复请求吞掉")
        self.assertEqual(tm.request_queue.get_nowait()["text"], "Func3 line")

    def test_reset_auto_ignores_manual_mode(self):
        """手动翻译请求永远不清（翻译页正在等结果）。"""
        tm = TranslationManager(_lag_config(6.0), _FakeTTS(),
                                translation_service=_RecordingTranslationService())
        tm.enqueue_manual("Manual text", "auto", "zh")
        self.assertEqual(tm.reset_auto(MANUAL_MODE), 0)
        self.assertEqual(tm.request_queue.qsize(), 1)


class _SlowTTSManager(TTSManager):
    """把朗读换成可控耗时，测试就不必依赖真实 SAPI。

    跳过的判定发生在 `_worker` 里（`_is_stale`），这里只接管 `_speak`。
    """

    def __init__(self, config, per_sentence=0.2):
        super().__init__(config=config)
        self.per_sentence = per_sentence
        self.spoken = []
        self.lock = threading.Lock()

    def _speak(self, text, seq):
        with self.lock:
            self.spoken.append(text)
        time.sleep(self.per_sentence)

    def spoken_snapshot(self):
        with self.lock:
            return list(self.spoken)


class TTSRealtimeLagBoundTest(unittest.TestCase):
    """播放端同样必须有滞后上界（KB-TR-010）。

    翻译侧的上界只能钳住「译文就绪 - 确认」这半段；一句长译文要念 2.8 秒，
    而字幕 0.8 秒就来一句，积压全堆在播放队列里。实测（probe_bound.py，
    真实 GGUF + SAPI）：6 句长字幕翻译侧零丢弃、滞后仅 2s，但朗读要 17s，
    声音会落后屏幕十几秒——用户听到的就是「卡住」。

    契约与翻译侧一致：只有「还在排队的更新句子」+「超过 max_lag_seconds」
    两个条件同时成立才跳过；只剩这一句时必须读完。
    """

    def _manager(self, cfg, per_sentence=0.2):
        mgr = _SlowTTSManager(cfg, per_sentence=per_sentence)
        mgr.start()
        self.addCleanup(mgr.stop)
        return mgr

    @staticmethod
    def _wait_until(mgr, predicate, timeout=4.0):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if predicate(mgr):
                return True
            time.sleep(0.01)
        return False

    def test_backlogged_realtime_sentences_are_skipped(self):
        """积压的实时字幕只留最早一句与最新一句，中间过期句跳过。"""
        texts = [f"Line {i}." for i in range(1, 7)]
        mgr = self._manager(_lag_config(0.05), per_sentence=0.2)
        for text in texts:
            mgr.add(text, realtime=True)

        self.assertTrue(
            self._wait_until(
                mgr,
                lambda m: m.queue.size() == 0 and len(m.spoken_snapshot()) >= 2,
            ),
            "过期句应被跳过，队列应尽快排空",
        )
        self.assertEqual(mgr.spoken_snapshot(), ["Line 1.", "Line 6."],
                         "最早一句已开口，最新一句必须念完；中间过期句跳过")
        self.assertEqual(mgr.skipped_stale_count(), 4)

    def test_non_realtime_sentences_are_never_skipped(self):
        """漫画 / 游戏走默认 realtime=False：顺序阅读的正文一句都不能丢。"""
        texts = [f"Page {i}." for i in range(1, 7)]
        mgr = self._manager(_lag_config(0.05), per_sentence=0.05)
        for text in texts:
            mgr.add(text)

        self.assertTrue(
            self._wait_until(mgr, lambda m: len(m.spoken_snapshot()) >= len(texts)),
            "非实时内容即使排队很久也必须全部朗读",
        )
        self.assertEqual(mgr.spoken_snapshot(), texts)
        self.assertEqual(mgr.skipped_stale_count(), 0)

    def test_last_queued_realtime_sentence_is_never_skipped(self):
        """只剩这一句时（静态文档 / 最后一句字幕）再慢也必须读完。"""
        mgr = self._manager(_lag_config(0.05), per_sentence=0.2)
        mgr.add("First line.", realtime=True)
        time.sleep(0.05)  # 保证第一句已经开口、正在念
        mgr.add("Second line.", realtime=True)

        self.assertTrue(
            self._wait_until(mgr, lambda m: len(m.spoken_snapshot()) >= 2),
            "后面没有更新句子时，排队再久也不能跳过",
        )
        self.assertEqual(mgr.spoken_snapshot(), ["First line.", "Second line."])
        self.assertEqual(mgr.skipped_stale_count(), 0)

    def test_zero_budget_never_skips_realtime_sentences(self):
        """max_lag_seconds=0 = 宁可滞后也把每一句都念完。"""
        texts = [f"Line {i}." for i in range(1, 5)]
        mgr = self._manager(_lag_config(0), per_sentence=0.05)
        for text in texts:
            mgr.add(text, realtime=True)

        self.assertTrue(
            self._wait_until(mgr, lambda m: len(m.spoken_snapshot()) >= len(texts)),
            "预算为 0 时不允许跳过任何一句",
        )
        self.assertEqual(mgr.spoken_snapshot(), texts)
        self.assertEqual(mgr.skipped_stale_count(), 0)


class TranslationDeliveryTest(unittest.TestCase):
    """翻译结果必须真正送到界面；单条出错不能丢光整轮（2026-12-23 事故）。

    事故现场：`qt_web/main.py` 在结果循环**内部**执行
    `from controllers.translation_manager import STALE_DROP_MODES`，而该常量当时
    是类属性 → 每次轮询都抛 ImportError。异常发生在 `drain_results()` 之后，
    这一轮取出的结果（含手动翻译）全部丢失，界面一直停在「翻译中」。
    """

    class _Api:
        def __init__(self):
            self.translated = []
            self.translate_errors = []
            self.results = []
            self.statuses = []
            self.fail_on = None

        def push_translate_result(self, text, error=""):
            self.translated.append(text)
            self.translate_errors.append(error)

        def push_result(self, text, append=True):
            if self.fail_on and self.fail_on in text:
                raise RuntimeError("模拟界面推送失败")
            self.results.append(text)

        def push_status(self, text, level="info"):
            self.statuses.append((text, level))

    class _Tts:
        def __init__(self):
            self.spoken = []

        def speak(self, text, interrupt=False, dedup=True, realtime=False):
            self.spoken.append((text, realtime))

    class _Manager:
        def __init__(self, results):
            self._results = results

        def drain_results(self):
            out, self._results = self._results, []
            return out

    def _window(self, results, enabled=True):
        from qt_web.main import WebMainWindow

        win = types.SimpleNamespace(
            _closing=False,
            api=self._Api(),
            app=types.SimpleNamespace(tts_service=self._Tts()),
            config=_Config({"translation": {"func3_enabled": enabled,
                                            "manga_enabled": True}}),
            translation_manager=self._Manager(results),
        )
        win._deliver_translation = types.MethodType(
            WebMainWindow._deliver_translation, win)
        return win

    def test_results_are_delivered_after_the_drain(self):
        """正常路径：手动译文进译文框，自动译文进结果区并按模式朗读。"""
        win = self._window([
            TranslationResult("手动译文", MANUAL_MODE),
            TranslationResult("自动译文", "func3"),
            TranslationResult("漫画译文", "manga"),
        ])
        from qt_web.main import WebMainWindow
        WebMainWindow._drain_translations(win)

        self.assertEqual(win.api.translated, ["手动译文"])
        self.assertEqual(win.api.translate_errors, [""])
        self.assertEqual(win.api.results, ["翻译: 自动译文", "翻译: 漫画译文"])
        self.assertEqual(win.app.tts_service.spoken,
                         [("自动译文", True), ("漫画译文", False)],
                         "只有实时字幕（func3）带 realtime，漫画必须一句不丢")

    def test_one_bad_result_does_not_lose_the_rest(self):
        """单条推送失败只丢它自己；其余结果照常送达（不能卡住整轮）。"""
        win = self._window([
            TranslationResult("正常一", "func3"),
            TranslationResult("坏掉的", "func3"),
            TranslationResult("正常二", MANUAL_MODE),
        ])
        win.api.fail_on = "坏掉的"

        from qt_web.main import WebMainWindow
        WebMainWindow._drain_translations(win)

        self.assertEqual(win.api.results, ["翻译: 正常一"])
        self.assertEqual(win.api.translated, ["正常二"],
                         "坏掉的那条之后的结果仍必须送达")

    def test_manual_failure_reaches_the_page_with_the_reason(self):
        """手动翻译失败要送到译文框并带原因，绝不进结果区、不朗读。"""
        win = self._window([
            TranslationResult("", MANUAL_MODE, ok=False, error="翻译失败：模型无响应"),
        ])
        from qt_web.main import WebMainWindow
        WebMainWindow._drain_translations(win)

        self.assertEqual(win.api.translated, [""])
        self.assertEqual(win.api.translate_errors, ["翻译失败：模型无响应"])
        self.assertEqual(win.api.results, [], "失败不能当译文塞进结果区")
        self.assertEqual(win.app.tts_service.spoken, [], "失败不能朗读")

    def test_failed_auto_result_is_not_spoken(self):
        """自动翻译结果若标了 ok=False，同样不能当译文念出来。"""
        win = self._window([
            TranslationResult("", "func3", ok=False, error="模型无响应"),
        ])
        from qt_web.main import WebMainWindow
        WebMainWindow._drain_translations(win)

        self.assertEqual(win.api.results, [])
        self.assertEqual(win.app.tts_service.spoken, [])

    def test_stale_drop_modes_is_a_module_level_constant(self):
        """UI 层用 `from ... import STALE_DROP_MODES` 导入，必须是模块级。

        2026-12-23 之前 ``qt_ui.bridge`` 也导入它，但那边「翻译结果落地」链路
        已删除（无调用点），现在只有 ``qt_web.main`` 这一处消费者。
        这里顺便钉死：bridge 不得再把那条死路径或那份 import 加回来。
        """
        import qt_ui.bridge
        import qt_web.main
        from controllers.translation_manager import STALE_DROP_MODES

        self.assertEqual(STALE_DROP_MODES, ("func3",))
        self.assertIs(qt_web.main.STALE_DROP_MODES, STALE_DROP_MODES)
        self.assertFalse(
            hasattr(qt_ui.bridge, "STALE_DROP_MODES"),
            "qt_ui.bridge 不再走翻译结果落地，不应导入 STALE_DROP_MODES",
        )

    def test_bridge_has_no_dead_translation_landing(self):
        """``QtResultRouter`` 不再保留没有任何调用点的翻译落地方法。

        历史：这里曾有 ``handle_translation_results`` / ``_display_translation_result``
        / ``_show_manual_result`` / ``_should_read_aloud`` / ``_TRANSLATION_TARGETS``，
        Web 版从不调用（结果由 ``qt_web.main._drain_translations`` 直接处理），
        留着只会让「改译文朗读逻辑」有两个地方要改（KB-PERF-044 C 项）。
        """
        from qt_ui.bridge import QtResultRouter

        for attr in ("handle_translation_results", "_display_translation_result",
                     "_show_manual_result", "_should_read_aloud",
                     "_TRANSLATION_TARGETS"):
            self.assertFalse(
                hasattr(QtResultRouter, attr),
                f"QtResultRouter.{attr} 是死代码（翻译结果统一走 qt_web/main.py）",
            )

    def test_disabled_mode_does_not_speak(self):
        """自动翻译关闭时不朗读，但译文仍要显示。"""
        win = self._window([TranslationResult("自动译文", "func3")], enabled=False)
        from qt_web.main import WebMainWindow
        WebMainWindow._drain_translations(win)

        self.assertEqual(win.api.results, ["翻译: 自动译文"])
        self.assertEqual(win.app.tts_service.spoken, [])


class _SequenceOCR:
    """按顺序返回预设 OCR 结果（用完后返回空字符串）。"""

    def __init__(self, outputs):
        self.outputs = list(outputs)
        self.calls = 0

    def recognize(self, image):
        self.calls += 1
        return self.outputs.pop(0) if self.outputs else ""


class _ChangingScreenshot:
    """每次截图返回不同像素，保证画面指纹判定为「有变化」。"""

    def __init__(self):
        self.calls = 0

    def capture_region(self, region):
        self.calls += 1
        v = self.calls % 200
        return Image.new("RGB", (32, 16), (v, v, v))


class StaticFrameScanTest(unittest.TestCase):
    """画面不变时跳过 OCR，但确认状态机必须继续推进。"""

    def test_static_text_confirms_without_repeated_ocr(self):
        cfg = _func3_config()
        image = Image.new("RGB", (32, 16), (0, 0, 0))
        screenshot = _FakeScreenshot(image)
        ocr = _FakeOCR("Static subtitle")
        tts = _FakeTTS()
        ctrl = Func3Controller(
            ocr, tts, screenshot,
            DeduplicationService(repeat_cooldown=3.0, similarity_threshold=0.85),
        )
        ctrl.region = (0, 0, 32, 16)
        stop_event = threading.Event()
        with _patch_config(cfg):
            thread = threading.Thread(target=ctrl._scan_loop, args=(stop_event,), daemon=True)
            thread.start()
            deadline = time.time() + 2.0
            while not tts.spoken and time.time() < deadline:
                time.sleep(0.01)
            # 再多跑几轮，确认不会重复朗读
            time.sleep(0.05)
            stop_event.set()
            thread.join(timeout=1.0)

        self.assertEqual(ocr.calls, 1, "静态画面不应重复跑 OCR")
        self.assertEqual(tts.spoken, ["Static subtitle"],
                         "静态文字也必须完成 stable_frames 确认并只读一次")

    def test_blank_frame_resets_candidate_in_scan_loop(self):
        """OCR 返回空也必须通知控制器，空白帧不能被当成「画面没变」。"""
        cfg = _func3_config()
        ocr = _SequenceOCR(["Fragment", "", "Fragment"])
        tts = _FakeTTS()
        ctrl = Func3Controller(
            ocr, tts, _ChangingScreenshot(),
            DeduplicationService(repeat_cooldown=3.0, similarity_threshold=0.85),
        )
        ctrl.region = (0, 0, 32, 16)
        stop_event = threading.Event()
        with _patch_config(cfg):
            thread = threading.Thread(target=ctrl._scan_loop, args=(stop_event,), daemon=True)
            thread.start()
            deadline = time.time() + 2.0
            while ocr.calls < 4 and time.time() < deadline:
                time.sleep(0.01)
            stop_event.set()
            thread.join(timeout=1.0)

        self.assertEqual(tts.spoken, [],
                         "片段-空白-片段不构成连续两帧，不能确认朗读")


class OCRBlockFilterTest(unittest.TestCase):
    """背景色块被识别成 "_" / "■" 时不能混进正文。"""

    def test_symbol_only_blocks_are_filtered(self):
        engine = object.__new__(OCREngine)
        engine.min_text_length = 1
        kept = engine._filter_texts(["_", "■", "。", "一", "The quick brown fox", "  "])
        self.assertEqual(kept, ["一", "The quick brown fox"])


if __name__ == "__main__":
    unittest.main()
