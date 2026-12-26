"""
自动翻译管理器

职责：
- 管理本地 GGUF 翻译模型的加载（懒加载，只加载一次）
- 维护翻译请求队列和结果队列
- 在后台线程中依次执行翻译，避免阻塞 UI
- 判断各功能是否启用自动翻译

注意：本模块只负责翻译，不直接操作 UI。
结果通过 result_queue 交给 UI 层显示。
"""
import queue
import threading
import time
import logging
from typing import List, NamedTuple, Optional
from core.tts import realtime_max_lag_seconds

logger = logging.getLogger(__name__)


# 手动翻译（翻译页）的伪模式名，用于把结果和自动翻译区分开
MANUAL_MODE = "__manual__"


class TranslationResult(NamedTuple):
    """一条翻译结果（``result_queue`` 的元素）。

    ``ok=False`` 表示这次翻译**失败**：没有可翻译的文本、模型加载失败、
    推理抛异常或模型无响应。以前失败是往队列里塞 ``("", mode)`` 空串占位，
    调用方只能靠「文本为空」反推失败——而空串本身也可能是合法的空译文，
    两种含义挤在一个字段里（KB-PERF-044 A）。

    ``error`` 只在 ``ok=False`` 时有意义，直接给界面显示。

    自动翻译失败不入队（同一帧反复失败会刷屏），所以 ``ok=False`` 的条目
    实际只来自手动翻译；界面侧仍按通用结果处理，不依赖这条约定。
    """

    text: str
    mode: str
    ok: bool = True
    error: str = ""


# 模式 -> 翻译开关配置键
_MODE_CONFIG_KEY = {
    "func1": "func1_enabled",
    "func2": "func2_enabled",
    "func3": "func3_enabled",
    "manga": "manga_enabled",
    "game": "game_enabled",
}


# 允许「过期即丢」的模式：只有实时字幕（功能3）需要。
# 漫画 / 游戏是顺序阅读的正文，漏一句就是丢内容，因此永不丢弃。
#
# 定义在模块级而不是类里：UI 层（qt_web/main.py、qt_ui/bridge.py）是
# `from controllers.translation_manager import STALE_DROP_MODES` 这样导入的，
# 做成类属性会在运行时抛 ImportError，把整个结果轮询打断（2026-12-23 事故）。
STALE_DROP_MODES = ("func3",)

# 工作线程停止哨兵（Q4b，KB-PERF-043）：唤醒阻塞在
# `request_queue.get(timeout=1.0)` 的工作线程，别让关闭链白等 1 秒轮询
# （实测 stop_worker 848~884 ms，全是这段空转）。
_WORKER_STOP = object()


class TranslationManager:
    """自动翻译管理器"""

    # 实时字幕允许的最大滞后（秒），配置键 translation.max_lag_seconds。
    # 默认值与实测依据统一放在 core/tts.py::realtime_max_lag_seconds（翻译队列
    # 与播放队列共用这一条预算，见 KB-TR-010）。

    def __init__(self, config, tts_service=None, translation_service=None,
                 translation_service_factory=None):
        """
        Args:
            config: 配置管理器
            tts_service: 兼容旧签名保留；当前不参与翻译流程（可为 None）
            translation_service: 现成的多后端翻译服务；为 None 时按需创建
            translation_service_factory: 惰性工厂，首次真正用到翻译时才调用。
                启动期不触碰 ``app.translation_service``，避免强制构造它
                （KB-PERF-043 / KB-PERF-044 S1）。
        """
        self.config = config
        self.tts = tts_service

        # 多后端翻译服务（本地 GGUF / Google / OPUS / 自定义在线服务商）。
        # 构造 TranslationService 会 import_module 四个后端，属启动期可观开销，
        # 因此这里只保存「实例或工厂」，等第一次真正翻译/查询时才解析
        # （见下方 translation_service property）。S1：启动不构造。
        self._translation_service = translation_service
        self._translation_service_factory = translation_service_factory

        # 兼容旧接口：is_model_loaded 等外部可能引用 self.model
        self.model = None

        # 翻译请求队列（待翻译文本）
        self.request_queue: queue.Queue = queue.Queue()

        # 自动翻译请求按 FIFO 顺序处理；同一模式连续相同文本只提交一次。
        self._queue_lock = threading.Lock()
        self._last_auto_request = {}

        # 因「过期」被跳过的实时字幕条数（只统计，供排查/状态提示用）
        self._skipped_stale = 0

        # 翻译结果队列（元素为 TranslationResult）
        self.result_queue: queue.Queue = queue.Queue()

        # 工作线程
        self._worker_running = False
        self._worker_thread: Optional[threading.Thread] = None

    @property
    def translation_service(self):
        """多后端翻译服务（惰性解析：实例 / 工厂 / 默认构造，只解析一次）

        S1（KB-PERF-043）：启动时只保存工厂，不构造 —— 构造
        ``TranslationService`` 会 ``import_module`` 四个后端。
        """
        service = self._translation_service
        if service is None:
            factory = self._translation_service_factory
            if factory is not None:
                service = factory()
            else:
                from core.translation_service import TranslationService
                service = TranslationService(
                    model_name=self.config.get("translation", "model", default="gguf"),
                    source_lang=self.config.get("translation", "source_lang", default="auto"),
                    target_lang=self.config.get("translation", "target_lang", default="zh"),
                )
            self._translation_service = service
        return service

    # ===== 模型管理 =====

    @property
    def is_model_loaded(self) -> bool:
        """当前后端模型是否已加载"""
        return self.translation_service.current_model is not None

    def get_model_key(self) -> str:
        """当前翻译后端 key（gguf / google / opus / custom_openai / 服务商 id）"""
        return self.translation_service.model_name

    def switch_model(self, model_key: str):
        """切换翻译后端（只改配置，加载推迟到下次翻译）"""
        self.translation_service.switch_model(model_key)

    def ensure_model_loaded(self) -> bool:
        """确保当前后端模型已加载（交给 TranslationService 懒加载）"""
        return self.translation_service._ensure_model_loaded()

    def reset_model(self) -> bool:
        """丢弃已加载的模型，下次翻译时按最新后端重新加载

        用户启用/禁用/删除本地模型、或切换服务商后必须调用：
        懒加载过一次后会把模型实例一直留在内存里，不清理就会出现
        「换了模型仍用旧模型」，或者「已删除的模型文件仍被占用」。
        """
        self.translation_service.unload_model()
        return True

    def generate(self, text: str, source_lang: str = "auto", target_lang: str = "zh") -> Optional[str]:
        """
        调用当前后端翻译（同步调用，异常会向上抛出）

        Args:
            text: 原文（不再是预拼好的 prompt，语言参数单独传入）
            source_lang: 源语言代码
            target_lang: 目标语言代码

        Returns:
            翻译结果，失败时返回 None
        """
        result = self.translation_service.translate_with_lang(
            text, source_lang=source_lang, target_lang=target_lang
        )
        return result or None

    # ===== 自动翻译队列 =====

    def auto_translate_if_enabled(self, text: str, mode: str) -> bool:
        """
        自动翻译 OCR 结果（如果启用了翻译功能）

        Args:
            text: OCR识别的文本
            mode: 模式标识 ("func1", "func2", "func3", "manga", "game")

        Returns:
            bool: True=启用了翻译（调用者不要朗读原文），False=未启用翻译
        """
        config_key = _MODE_CONFIG_KEY.get(mode)
        if not config_key:
            print(f"[自动翻译] 未知模式: {mode}")
            return False

        if not self.config.get("translation", config_key, default=False):
            logger.debug("[自动翻译] %s 模式翻译未启用，将朗读原文", mode)
            return False

        if not text or not text.strip():
            return False

        logger.debug("[自动翻译] %s 模式已启用翻译，开始翻译", mode)

        source_lang = self.config.get("translation", "source_lang", default="auto")
        target_lang = self.config.get("translation", "target_lang", default="zh")

        # 同一模式、同一语言方向下，相同文本不重复提交翻译。
        request_key = (mode, source_lang, target_lang, text.strip())
        with self._queue_lock:
            if self._last_auto_request.get(mode) == request_key:
                # 重复请求仍返回 True，避免调用方把原文再次朗读。
                return True
            self._last_auto_request[mode] = request_key
            # 不在这里调用 tts.stop_current()：请求入队时新译文还没准备好，
            # 提前停掉正在朗读的上一句译文会直接把它拦腰截断。是否打断当前
            # 朗读由译文真正送达后的播放策略决定（功能3 固定为排队不打断）。
            #
            # 已确认的句子按 FIFO 顺序处理，不覆盖排队中的旧请求：
            # 视频字幕每隔一两秒就会出现下一句，若新请求把旧请求/旧结果挤掉，
            # 用户就会看到「OCR 扫描到了但没译文」。
            #
            # 但 FIFO 本身没有上界：处理速度低于字幕速度时滞后会一直增长，
            # 表现为「卡住」。因此每条请求带 enqueued_at，由工作线程在
            # 「已有更新请求排队且本句已过期」时丢弃（见 _stale_age()）。
            self.request_queue.put({
                "text": text,
                "source_lang": source_lang,
                "target_lang": target_lang,
                "mode": mode,
                "enqueued_at": time.monotonic(),
            })

        logger.debug("[自动翻译] 源语言: %s, 目标语言: %s", source_lang, target_lang)
        return True

    def enqueue(self, text: str, source_lang: str, target_lang: str, mode: str):
        """将翻译请求加入队列"""
        self.request_queue.put({
            "text": text,
            "source_lang": source_lang,
            "target_lang": target_lang,
            "mode": mode,
            "enqueued_at": time.monotonic(),
        })
        print(f"[自动翻译] 翻译请求已加入队列，队列长度: {self.request_queue.qsize()}")

    def enqueue_manual(self, text: str, source_lang: str, target_lang: str):
        """把「翻译页手动翻译」交给后台工作线程

        UI 线程不能直接跑模型推理（GGUF 一次推理可能几十秒），
        结果通过 result_queue 回到主线程轮询处理。
        """
        print("[翻译] 手动翻译请求已提交给后台线程")
        self.enqueue(text, source_lang, target_lang, MANUAL_MODE)

    def start_worker(self):
        """启动翻译工作线程"""
        if self._worker_running:
            return
        self._worker_running = True
        self._worker_thread = threading.Thread(target=self._worker, daemon=True)
        self._worker_thread.start()
        print("[翻译系统] 翻译工作线程已启动")

    def stop_worker(self):
        """停止翻译工作线程"""
        if not self._worker_running:
            return
        print("[翻译系统] 正在停止翻译工作线程...")
        self._worker_running = False
        # Q4b（KB-PERF-043）：工作线程阻塞在 `get(timeout=1.0)` 上，光置标志
        # 要等轮询到期（实测 848~884 ms）。投一个停止哨兵立刻唤醒它。
        self.request_queue.put(_WORKER_STOP)
        if self._worker_thread:
            self._worker_thread.join(timeout=2.0)
        self._drop_worker_stops()
        print("[翻译系统] 翻译工作线程已停止")

    def _drop_worker_stops(self):
        """清掉没被消费的停止哨兵（不丢真实请求）

        join 超时（工作线程还在推理）时哨兵会留在队列；若不清掉，下次
        ``start_worker`` 后线程会立刻读到哨兵退出。
        """
        retained = []
        while True:
            try:
                item = self.request_queue.get_nowait()
            except queue.Empty:
                break
            if item is not _WORKER_STOP:
                retained.append(item)
        for item in retained:
            self.request_queue.put_nowait(item)

    def drain_results(self) -> List[TranslationResult]:
        """取出当前所有已完成的翻译结果（每条都是 TranslationResult）

        失败条目同样在列表里，用 ``item.ok`` 判别——调用方不必再从
        「文本为空」猜（KB-PERF-044 A）。
        """
        results = []
        while not self.result_queue.empty():
            try:
                results.append(self.result_queue.get_nowait())
            except queue.Empty:
                break
        return results

    # ===== 实时字幕的滞后上界 =====

    def skipped_stale_count(self) -> int:
        """因过期被跳过的实时字幕条数（累计）"""
        return self._skipped_stale

    def _max_lag_seconds(self) -> float:
        """实时字幕允许的最大滞后秒数（0 或非法值 = 不丢弃）

        与播放端共用同一个配置键（`core/tts.realtime_max_lag_seconds`），
        否则用户调了翻译侧、播放侧还是旧值，等于没调。
        """
        return realtime_max_lag_seconds(self.config)

    def _stale_age(self, request) -> Optional[float]:
        """该请求已滞后多少秒；不该丢弃时返回 None

        同时满足两条才丢弃：

        1. 属于实时字幕类模式（``STALE_DROP_MODES``）。漫画 / 游戏是顺序阅读
           的正文，漏一句就是丢内容，永不丢弃。
        2. 队列里**已经有更新的请求**，且这一句已超过 ``max_lag_seconds``。

        第 2 条是这次修复的关键：没有更新内容时（静态文档、只有一句字幕），
        再慢也必须读完，否则用户看到的整段文字会被拦腰截断——那正是上一轮
        「内容没朗读」反馈的翻版。只有当场确实有更新字幕在等着，丢弃旧句
        才能换来「听到的声音追上屏幕」。
        """
        if request.get("mode") not in STALE_DROP_MODES:
            return None
        budget = self._max_lag_seconds()
        if budget <= 0:
            return None
        if self.request_queue.qsize() <= 0:
            return None
        enqueued_at = request.get("enqueued_at")
        if enqueued_at is None:
            return None
        age = time.monotonic() - enqueued_at
        return age if age > budget else None

    def reset_auto(self, mode: str) -> int:
        """清空某个模式的自动翻译待办与待播结果（停止扫描 / 清区域时调用）

        用户点「停止」后不应该再听到几十秒前的旧字幕（表现为「卡住停不下来」）。
        只清这一个模式的**自动**请求：

        - 翻译页的手动翻译（``MANUAL_MODE``）不受影响；
        - 其它模式的排队请求不受影响；
        - 同时忘掉该模式的「连续重复文本」记录，重新启动后同一句还能再翻。

        Returns:
            int: 被清掉的请求 + 结果条数
        """
        dropped = 0

        if mode != MANUAL_MODE:
            retained = []
            while True:
                try:
                    request = self.request_queue.get_nowait()
                except queue.Empty:
                    break
                if request.get("mode") == mode:
                    dropped += 1
                else:
                    retained.append(request)
            for request in retained:
                self.request_queue.put_nowait(request)

            results = []
            while True:
                try:
                    result = self.result_queue.get_nowait()
                except queue.Empty:
                    break
                if result.mode == mode:
                    dropped += 1
                else:
                    results.append(result)
            for result in results:
                self.result_queue.put_nowait(result)

            with self._queue_lock:
                self._last_auto_request.pop(mode, None)

        if dropped:
            print(f"[翻译] 已清空 {mode} 的自动翻译待办（{dropped} 项），不再朗读旧字幕",
                  flush=True)
        return dropped

    def _worker(self):
        """翻译工作线程：一次只处理一个请求"""
        print("[翻译工作线程] 已启动")

        while self._worker_running:
            try:
                request = self.request_queue.get(timeout=1.0)
            except queue.Empty:
                continue
            except Exception as e:
                print(f"[翻译工作线程] 取任务失败: {e}")
                continue

            if request is _WORKER_STOP:
                break

            # 实时字幕：已经有更新句子在排队、且本句已过期 → 直接丢，
            # 不把算力花在播出时早已离屏的文本上（详见 _stale_age）。
            stale_age = self._stale_age(request)
            if stale_age is not None:
                self._skipped_stale += 1
                print(f"[翻译] 跳过过期字幕（已落后 {stale_age:.1f}s）: {request['text'][:24]}",
                      flush=True)
                continue

            try:
                self._translate_and_queue(
                    request["text"],
                    request["source_lang"],
                    request["target_lang"],
                    request["mode"],
                )
            except Exception as e:
                print(f"[翻译工作线程] 处理任务时出错: {e}")

        print("[翻译工作线程] 已停止")

    def _report_manual_failure(self, mode: str, error: str = ""):
        """给界面一个明确的失败结果（只有手动翻译需要）

        自动翻译失败只是这一帧没结果，无需提示；手动翻译如果什么都不回，
        界面会永远停在"正在翻译..."（按钮也一直是禁用状态）。

        结果用 ``ok=False`` 显式标记失败，不再塞 ``("", mode)`` 空串占位
        （KB-PERF-044 A）。
        """
        if mode == MANUAL_MODE:
            self.result_queue.put(TranslationResult(
                "", mode, ok=False,
                error=error or "翻译失败：没有返回结果（请检查翻译模型是否可用）",
            ))

    def _translate_and_queue(self, text: str, source_lang: str, target_lang: str, mode: str):
        """执行翻译并把结果放入结果队列（在工作线程中调用）"""
        logger.debug("[翻译工作线程] 开始处理翻译请求，剩余队列: %s", self.request_queue.qsize())

        if not text or not text.strip():
            self._report_manual_failure(mode)
            return

        if not self.ensure_model_loaded():
            print("[翻译] 模型加载失败，跳过翻译")
            self._report_manual_failure(mode)
            return

        logger.debug("[翻译] 开始翻译")

        try:
            result = self.generate(text, source_lang, target_lang)
        except Exception as e:
            print(f"[翻译] 翻译失败: {e}")
            import traceback
            traceback.print_exc()
            self._report_manual_failure(mode)
            return

        if result:
            # 控制台输出译文（KB-GOT-016）：用户要求「有翻译时，
            # 应该输出扫描结果和翻译结果」，扫描结果由各控制器打印，
            # 译文在这里打印——这是译文产生的唯一位置，不会重复。
            print(f"[翻译] 结果: {result}", flush=True)
            self.result_queue.put(TranslationResult(result, mode, ok=True))
        else:
            print("[翻译] 模型无响应")
            self._report_manual_failure(mode)
