"""页面模式清单（KB-PERF-044 D）——唯一来源，纯数据、不感知界面。

历史问题：模式名散落在 6 处字面量里：

- ``qt_web/api.py`` 的 ``MODES = ("func1", ..., "game")``、``QUEUE_MODES``、
  ``MODE_TO_ATTR`` / ``MODE_ATTRS``；
- ``qt_web/main.py`` 的 ``("func1", "func2", "func3", "manga", "game")``
  与 ``ATTR_TO_MODE``；
- ``controllers/app_controller.py`` 的 ``SCAN_MODE_ATTRS``。

新增或改名一个模式要改 6 个地方，漏一处就是「某个页面没接线」，而且
`func2` 只出现在部分清单里，容易误以为所有扫描控制器都同构。

现在所有清单只在这里定义；``qt_web/modes.py`` 负责把清单翻成从 config
读出的运行期字典（界面适配）。本模块只依赖 ``core.config_manager``。
"""
from core.config_manager import load_defaults

# 页面模式（顺序与导航一致）
MODES = ("func1", "func2", "func3", "manga", "game")

# 模式 -> AppController 属性名（**同向**：api.py 用它取控制器）
MODE_TO_ATTR = {"func3": "func3", "manga": "manga_mode", "game": "game_mode"}

# 有「区域 / 可清除」的控制器：功能2 也实现扫描控制器接口
MODE_ATTRS = {"func2": "func2", **MODE_TO_ATTR}

# 属性 -> 模式（**反向**：main.py 用它把控制器状态接回界面）
ATTR_TO_MODE = {"func3": "func3", "manga_mode": "manga", "game_mode": "game"}

# 关闭时要等扫描线程退出的属性（与 ATTR_TO_MODE 同集合，func2 不在其中）
SCAN_MODE_ATTRS = tuple(ATTR_TO_MODE)

# 支持「排队 / 打断」选择（``tts.<mode>_queue_mode``）的模式
QUEUE_MODES = ("func1", "func2")

# 一次性识别（主线程占位防并发）的模式
ONE_SHOT_MODES = ("func1", "func2")


def queue_mode_default(mode):
    """``tts.<mode>_queue_mode`` 的默认值，读 defaults.yaml（不写字面量）。"""
    tts = load_defaults().get("tts") or {}
    return bool(tts.get(f"{mode}_queue_mode", False))
