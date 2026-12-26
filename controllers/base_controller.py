"""控制器公共骨架

`func1`（框选朗读）与 `func2`（固定区域朗读）是「用户手动触发的一次性朗读」，
两者除了「怎么拿到截图 / 截图区域」之外，其余流程完全一致：

- 回调注册：`on_status_update` / `on_result`（+ func2 的 `on_region_changed`）
- 状态栏、结果路由（决定是否交给翻译链路）
- 「翻译接管就跳过原文朗读」的决策
- 朗读开关：`recognition.<section>_read`

历史上这几段在 func1 / func2 里各写了一份逐字相同的实现，改其中一处很容易漏掉
另一处（`dedup=False` 的注释就重复了四遍）。本基类把它们收拢到一处。

扫描类（func3 / 漫画 / 游戏）的骨架在 `scan_mode_controller.py`，两者互不相干：
扫描类有后台线程与去重，这里没有。
"""
from typing import Callable, Optional

from core.config_manager import get_config

import logging

logger = logging.getLogger(__name__)


class BaseController:
    """一次性朗读类控制器的公共骨架"""

    # 结果路由标识（与 qt_ui/bridge.py 的 `_RESULT_TARGETS` 对应）
    MODE = ""
    # 显示用名称，用于拼接 "[功能1] ..." 这类提示
    LABEL = ""
    # 朗读开关所在的配置节：`<section>.<MODE>_read`（E，KB-PERF-044）。
    # None = 该模式没有朗读开关，始终朗读原文（扫描模式当前就是这种形态；
    # 若要给扫描模式加开关，只需在 `controllers/modes.py` 表里加一行键名）。
    READ_SWITCH_SECTION = None

    def __init__(self, ocr_service, tts_service, screenshot_service, config=None):
        self.ocr = ocr_service
        self.tts = tts_service
        self.screenshot = screenshot_service
        self.config = config

        self.on_status_update: Optional[Callable[[str], None]] = None
        self.on_result: Optional[Callable[..., bool]] = None

    # ===== 回调 =====

    def _update_status(self, status: str):
        """更新状态栏"""
        if self.on_status_update:
            self.on_status_update(status)

    def _show_result(self, text: str, status: bool = False, display: str = None) -> bool:
        """显示结果（status=True 表示状态消息，不参与翻译）

        Returns:
            bool: True 表示已交给翻译链路，调用方不要再朗读原文
        """
        if self.on_result:
            return bool(self.on_result(self.MODE, text, status, display))
        return False

    def _report_error(self, error):
        """报告异常：显示错误信息并更新状态栏"""
        self._show_result(str(error), status=True, display=f"[{self.LABEL}错误] {error}")
        self._update_status("错误")

    # ===== 朗读决策 =====

    def _should_read(self) -> bool:
        """本模式的「朗读原文」开关是否开启（默认开）

        E（KB-PERF-044）：开关位置由类属性 ``READ_SWITCH_SECTION`` 声明，
        键为 ``<section>.<MODE>_read``（func1/func2 是 ``recognition``）。
        ``None`` = 该模式没有开关，恒为开——扫描模式（func3/漫画/游戏）
        一直绕开 `_should_read` 直接 speak，这里把差异显式化，不新增产品开关。
        """
        section = self.READ_SWITCH_SECTION
        if section is None:
            return True
        config = self.config if self.config is not None else get_config()
        return bool(config.get(section, f"{self.MODE}_read", default=True))

    def _speak(self, text: str, *, interrupt_mode: bool = False,
               dedup: bool = True, realtime: bool = False,
               display: Optional[str] = None) -> bool:
        """显示结果，并按「翻译接管 / 朗读开关」决定是否朗读原文。

        所有控制器（一次性 + 扫描）的唯一朗读出口（E，KB-PERF-044）。
        过去 func3 / 漫画 / 游戏各自写「`_show_result` 返回 False 就
        `self.tts.speak(...)`」，绕开了朗读开关；现在统一在这里判断。

        Returns:
            bool: True 表示翻译已接管，调用方不要再朗读原文
        """
        if self._show_result(text, display=display):
            logger.debug("[%s控制器] 翻译已启用，跳过原文朗读", self.LABEL)
            return True
        if not self._should_read():
            logger.debug("[%s控制器] 朗读开关已关闭，跳过原文朗读", self.LABEL)
            return False
        logger.debug("[%s控制器] 翻译未启用，朗读原文", self.LABEL)
        self.tts.speak(text, interrupt=interrupt_mode, dedup=dedup,
                       realtime=realtime)
        return False

    def _speak_or_translate(self, text: str, interrupt_mode: bool = False):
        """显示 OCR 结果；翻译未接管且朗读开关打开时朗读原文

        这是 func1 / func2 共用的核心决策，两处顺序必须一致：
        1. 先 `_show_result`，返回 True 表示翻译已接管 → 不读原文；
        2. 否则看朗读开关；
        3. 朗读时一律 `dedup=False`——手动触发，同一句重复点也要立刻重读。

        **输出纪律（KB-GOT-016）**：
        下面三条是**每次触发的内部决策过程**，不是事件日志。
        过去用 `print` 输出，扫描模式下每帧都会刷一行
        「翻译未启用，朗读原文」把控制台淹掉（用户反馈的直接来源）。
        内部决策一律 `logger.debug`；控制台只保留**扫描结果**本身。
        """
        self._speak(text, interrupt_mode=interrupt_mode, dedup=False,
                    display=f"[{self.LABEL}] {text}")


class ReadOnceController(BaseController):
    """手动触发、每次只读一次（func1 / func2 的共同点）

    E（KB-PERF-044）：两者的「朗读原文」开关都读 ``recognition.<MODE>_read``，
    在这里声明一次，子类不再各自决定读不读。
    """

    READ_SWITCH_SECTION = "recognition"
