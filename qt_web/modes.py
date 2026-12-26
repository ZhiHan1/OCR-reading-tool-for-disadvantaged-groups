"""界面侧模式绑定（KB-PERF-044 D）：把模式清单翻成运行期字典。

``controllers/modes.py`` 只有纯数据；从 config 读 ``ui.<mode>_enabled`` /
``tts.<mode>_queue_mode`` 属于「界面看到的开关状态」，放在这里，让
``qt_web/main.py``（启动）与 ``qt_web/api.py``（设置页刷新）用同一个入口，
避免两处各写一份字面量（F 项的 `queue_mode` 默认值分歧就是这么来的）。
不导入 Qt，纯配置读取，可单测。
"""
from controllers.modes import MODES, QUEUE_MODES, queue_mode_default


def enabled_map(config):
    """各模式是否启用（``ui.<mode>_enabled``，缺省 True）"""
    return {mode: bool(config.get("ui", f"{mode}_enabled", default=True))
            for mode in MODES}


def queue_mode_map(config):
    """各队列模式「排队」还是「打断」（``tts.<mode>_queue_mode``，缺省读 defaults.yaml）"""
    return {
        mode: bool(config.get("tts", f"{mode}_queue_mode",
                              default=queue_mode_default(mode)))
        for mode in QUEUE_MODES
    }
