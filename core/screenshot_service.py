"""
截图服务 - 独立模块
职责：提供屏幕截图功能
"""
from typing import Tuple, Optional
from PIL import Image
from utils.screenshot import grab_region


class ScreenshotService:
    """截图服务

    选区实现通过 ``selector`` 注入（Web/Qt 版用 QtSelectorAdapter）。
    未注入时直接返回 None 并提示，不再回退到旧的 tkinter 选区器
    （``legacy/`` 已删除，见 KNOWLEDGE/performance.md 的代码精简记录）。
    """

    def __init__(self):
        """初始化截图服务（selector 由调用方注入）"""
        self.selector = None

    def _get_selector(self):
        if self.selector is None:
            print("[截图服务] 未注入选区实现，请通过 selector 参数传入 QtSelectorAdapter")
            return None
        return self.selector

    def select_region(self) -> Optional[Tuple[int, int, int, int]]:
        """
        让用户框选屏幕区域

        Returns:
            区域坐标 (x, y, width, height)，如果取消则返回None
        """
        selector = self._get_selector()
        if selector is None:
            print("[截图服务] Web/Qt 版请通过 QtSelectorAdapter 注入选区实现")
            return None
        try:
            region = selector.select()
            return region
        except Exception as e:
            print(f"[截图服务] 选择区域错误: {e}")
            return None

    def capture_region(self, region: Tuple[int, int, int, int]) -> Optional[Image.Image]:
        """
        截取指定区域的图像

        Args:
            region: 区域坐标 (x, y, width, height)

        Returns:
            PIL图像对象，失败则返回None
        """
        try:
            image = grab_region(region)
            return image
        except Exception as e:
            print(f"[截图服务] 截图错误: {e}")
            return None

    def capture_and_select(self) -> Tuple[Optional[Tuple[int, int, int, int]], Optional[Image.Image]]:
        """选择区域并返回框选期间抓到的画面。

        **为什么不是「松手后再截屏」（KB-SEL-007）**

        旧实现是 `select_region()` → `capture_region()`：
        用户松手的那一刻才去截屏。但选择器在**进入框选时**就已经把整屏抓下来了
        （`QScreen.grabWindow(0)`），用户框选时看到的就是那张图。

        两者之差正好是「用户操作所需的时间」，于是：
        - 下拉框、弹出菜单、tooltip 在松手瞬间已经消失 → 永远选不中；
        - 用户框的明明是展开的内容，识别到的却是收起后的画面。

        所以优先复用**框选期间那张图**，保证「看到什么就识别什么」。
        选择器不支持（未实现 take_capture）时才回退到实时截图。

        Returns:
            (区域坐标, 图像对象)
        """
        region = self.select_region()
        if not region:
            return None, None

        # 1) 优先：框选期间的画面
        selector = self.selector
        take = getattr(selector, 'take_capture', None)
        if callable(take):
            try:
                caught = take()
            except Exception as e:  # noqa: BLE001
                print(f"[截图服务] 取框选画面失败: {e}")
                caught = None
            if caught is not None:
                return region, caught

        # 2) 回退：实时截图（选择器不支持复用时的老行为）
        image = self.capture_region(region)
        return region, image
