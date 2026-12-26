"""Web 快捷键值规范化与冲突校验工具。键盘捕获由原有网页逻辑负责。

**单一来源**（KB-PERF-038）：6 个热键的键名清单原来散落在
`qt_web/main.py`（两处：冲突校验的 `current` 字典、`apply_hotkeys` 的 `mapping`）
和 `qt_web/api.py`（`_hotkeys()` 的 `keys` 列表）共 **4 份**。
新增一个热键要改 4 处，漏一处就会出现「设置页能改、实际不生效」。
现在统一放在这里。
"""

# 所有可配置热键的键名（顺序即设置页展示顺序）
HOTKEY_KEYS = (
    "func1_trigger",
    "func2_select",
    "func2_read",
    "func3_toggle",
    "func3_reselect",
    "stop_speak",
)

_MODIFIERS = ("ctrl", "alt", "shift", "windows")


def normalize_hotkey(value):
    value = str(value or "").strip().lower()
    if not value or value.startswith("mouse:"):
        return value
    aliases = {"control": "ctrl", "win": "windows", "meta": "windows"}
    parts = [aliases.get(part.strip(), part.strip()) for part in value.split("+")]
    if any(not part for part in parts):
        raise ValueError("组合键格式不正确")
    base = [part for part in parts if part not in _MODIFIERS]
    if len(base) != 1:
        raise ValueError("请使用修饰键加一个主键")
    return "+".join([part for part in _MODIFIERS if part in parts] + base)


def safe_normalize(value) -> str:
    """规范化；格式非法时退回「小写去空白」而不抛异常。

    冲突校验要对**用户已有配置**做比较，那里的值可能本来就写坏了，
    不能因为一条坏数据让整个设置页报错。
    """
    text = str(value or "").strip()
    if not text:
        return ""
    try:
        return normalize_hotkey(text)
    except ValueError:
        return text.lower()


def conflicts(mapping: dict, key: str, value: str) -> str:
    """检查 `value` 是否与 `mapping` 里**其它**热键冲突。

    Args:
        mapping: {键名: 热键值}（通常就是当前配置的 hotkeys 段）
        key: 正在设置的热键名（与自己比较不算冲突）
        value: 待设置的值

    Returns:
        冲突时返回**占用的那个键名**，否则返回空字符串。
        鼠标热键（`mouse:...`）不参与冲突判断。
    """
    target = safe_normalize(value)
    if not target or target.startswith("mouse:"):
        return ""
    for other_key, other_value in (mapping or {}).items():
        if other_key == key:
            continue
        if safe_normalize(other_value) == target:
            return str(other_key)
    return ""
