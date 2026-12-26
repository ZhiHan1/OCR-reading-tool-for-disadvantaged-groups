"""功能3控制器：实时扫描朗读

职责：管理后台扫描线程，持续识别、去重后显示并朗读（原文显示与翻译按 func3 开关）。
公共骨架见 controllers/scan_mode_controller.py。
"""
from controllers.scan_mode_controller import ScanModeController
from core.config_manager import get_config
from core.deduplication_service import DeduplicationService
from core.ocr_service import OCRService
from core.screenshot_service import ScreenshotService
from core.tts_service import TTSService


class Func3Controller(ScanModeController):
    """功能3：实时扫描朗读控制器"""

    MODE = "func3"
    LABEL = "功能3"
    CONFIG_SECTION = "func3"
    DEFAULT_SCAN_INTERVAL = 0.4
    RUNNING_STATUS = "实时识别运行中"

    # 确认帧数：候选文本连续多少帧相同即确认朗读（过滤 OCR 单帧噪声）
    # 默认 2 帧 ≈ 0.8 秒，能兼顾快字幕响应与慢字幕稳定。
    DEFAULT_STABLE_FRAMES = 2
    # 短句阈值：字数 <= 此值视为「短句」，出现 1 帧即朗读（短字幕停留时间短，等不起多帧确认）
    DEFAULT_SHORT_TEXT_MAX_LEN = 2
    # OCR 抖动容忍度：视频背景变化会让同一句字幕多/少一个空格、标点或漏掉一个词。
    # 相邻帧相似度达到该值仍视为同一候选，不要求逐字完全一致。
    CANDIDATE_SIMILARITY = 0.8

    def __init__(self,
                 ocr_service: OCRService,
                 tts_service: TTSService,
                 screenshot_service: ScreenshotService,
                 dedup_service: DeduplicationService):
        """初始化控制器"""
        super().__init__(ocr_service, tts_service, screenshot_service)
        self.dedup = dedup_service

        # 时间自适应确认状态：
        # _candidate      当前正在确认的候选文本
        # _candidate_count 候选已连续出现的帧数
        # _candidate_read  候选是否已经朗读过（防止同一句反复确认）
        self._candidate = ""
        self._candidate_count = 0
        self._candidate_read = False

    def _read_short_text_max_len(self):
        """从配置读取短句阈值（非法值回退默认）

        字数 <= 此值的短句出现 1 帧即朗读；越长越保守。
        """
        value = get_config().get(
            "ocr", self.CONFIG_SECTION, "short_text_max_len", default=self.DEFAULT_SHORT_TEXT_MAX_LEN
        )
        try:
            max_len = int(value)
        except (TypeError, ValueError):
            return self.DEFAULT_SHORT_TEXT_MAX_LEN
        # 0 表示禁用「短句即读」（所有句子都走多帧确认），上限 10 字
        return max(0, min(10, max_len))

    def _prepare_start(self):
        """每次启动都清空确认状态，避免沿用上一次的候选"""
        self._candidate = ""
        self._candidate_count = 0
        self._candidate_read = False

    def _on_region_selected(self):
        self._prepare_start()

    def _on_region_cleared(self):
        self._prepare_start()

    def _same_candidate(self, text: str, candidate: str, already_read: bool = False) -> bool:
        """判断两帧 OCR 文本是否仍指向同一句字幕（容忍轻微抖动）

        候选还没读时放宽到 CANDIDATE_SIMILARITY，让背景抖动中的同一句能
        攒满确认帧；已经读过的候选则至少要求达到去重阈值，否则一句相似但
        真正不同的新字幕（相似度 0.8~0.85）会被当成旧候选永远吞掉。
        """
        if text == candidate:
            return True
        threshold = self.CANDIDATE_SIMILARITY
        if already_read:
            threshold = max(threshold, self.dedup.similarity_threshold)
        return self.dedup.similarity(text, candidate) >= threshold

    @staticmethod
    def _candidate_quality(text: str):
        """候选质量：优先保留信息更完整的识别结果。

        背景变化常让 OCR 漏掉句首/句尾词，或把两个英文单词粘在一起：
        - 含拉丁字母时按空格数判断分词完整度（overthe 比 over the 少一个空格）；
          空格数相同视为同等质量，保留先出现的那版（避免把偶发多一个字母的
          rwork 当成比 work 更完整）；
        - 纯中文没有分词空格，按有效字数比较，漏字更短。
        """
        has_latin = any(("a" <= ch.lower() <= "z") for ch in text)
        if has_latin:
            return (text.count(" "), 0)
        return (0, sum(1 for ch in text if ch.isalnum()))

    def _on_text(self, text: str):
        """稳定确认：同一句字幕连续多帧相似才朗读，并选取其中最完整的版本

        视频字幕的 OCR 结果会随背景变化而抖动（多一个符号、少一个词、空格
        粘连）。旧逻辑要求逐字完全一致，导致候选永远攒不满窗口；为了补读
        快字幕又在切换时朗读未确认候选，结果把半句/乱码当成一句翻译，
        并触发翻译请求打断上一句译文。

        现在的契约：
        1. 相邻帧文本相似（CANDIDATE_SIMILARITY）即视为同一候选；
        2. 确认前持续保留质量更高的版本，确认时只朗读/翻译最完整的那一版；
        3. 未确认的候选在切换或消失时直接丢弃，绝不补读（中间态不可信）；
        4. 朗读后靠去重冷却 + 相似度去重防重复。
        """
        text = (text or "").strip()
        stable_frames = self._read_stable_frames()
        short_text_max_len = self._read_short_text_max_len()

        # ---- 情况1：画面里没文字 ----
        if not text:
            # 未确认候选直接丢弃：它可能是淡入/背景抖动产生的半句。
            self._prepare_start()
            return

        # ---- 情况2：与当前候选相似（字幕仍在停留，或只是 OCR 抖动）----
        if self._candidate and self._same_candidate(text, self._candidate, self._candidate_read):
            self._candidate_count += 1
            if not self._candidate_read and self._candidate_quality(text) > self._candidate_quality(self._candidate):
                self._candidate = text

            # 短句（<=short_text_max_len 字）出现即读，不等多帧；长句需连续 stable_frames 帧确认
            required = 1 if len(self._candidate) <= short_text_max_len else stable_frames
            if self._candidate_count >= required and not self._candidate_read:
                self._candidate_read = True
                self._speak_confirmed(self._candidate)
            return

        # ---- 情况3：字幕切换（或差异过大，旧候选不再可信）----
        # 旧候选若尚未确认，直接丢弃，不补读。
        self._candidate = text
        self._candidate_count = 1
        self._candidate_read = False

        # 新候选若是短句，立即朗读（不等下一帧）
        if len(text) <= short_text_max_len:
            self._candidate_read = True
            self._speak_confirmed(text)

    def _speak_confirmed(self, text: str):
        """确认朗读一段字幕：先经过去重，再走统一朗读出口

        注意与基类的 `BaseController._speak` 分工：本方法是 func3 特有的
        「去重 + 控制台输出」前置步骤（KB-GOT-016），真正决定读不读、
        是否翻译接管统一在 `_speak`（E/KB-PERF-044）。
        """
        if self.dedup.should_skip(text):
            return
        # 控制台输出扫描结果（KB-GOT-016）。放在去重之后：
        # 去重跳过的重复字幕不打，否则慢字幕会刷屏。
        print(f"[{self.LABEL}] 扫描结果: {text}", flush=True)
        # 功能3 与功能1/2 共用结果框：显示原文，并按 func3 的翻译开关决定是否翻译。
        # 翻译未接管时由基类 `_speak` 统一朗读（实时字幕：播放队列积压过久允许
        # 跳过，KB-TR-010）。
        self._speak(text, realtime=True, display=f"[{self.LABEL}] {text}")
