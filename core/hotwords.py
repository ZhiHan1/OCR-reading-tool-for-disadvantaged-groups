"""识别后热词纠错（L1 文本层）

职责：
- 把模型识别错的专有名词（人名、产品名、术语）按拼音相似度纠回正确写法。
- 只作用于**已清理过的纯文本**，不碰模型、不换权重、不增加推理耗时。

为什么是「文本层」而不是「声学层」：
- 声学热词（ContextualParaformer / SeACo）需要换模型权重，工程量大；
- 文本层用拼音模糊匹配，通用、零模型依赖，对专有名词这类
  「听音相似、用字不同」的错误最有效（如 纸朴青言 -> 智谱清言）。

**顺序很重要（踩过的坑）**：
FunASR 的 `generate()` 返回的 `text` 是**带空格的分字形式**
（`用 纸 朴 青 言 帮 我`），而拼音匹配器按连续字符串匹配，
直接套会把本该纠正的句子全部漏掉。所以必须：
    先 `asr_service._clean_text()` 合并空格 -> 再应用热词。
本项目在 `qt_web/voice_pipeline.py` 的 `_recognize` 里按这个顺序调用。

配置（`config.yaml` 的 `asr` 段）：
    hotwords:
      - 昆仑万象
      - 智谱清言
      - 欧拉玛=Ollama      # 显式：把「欧拉玛」替换为「Ollama」
    hotword_threshold: 0.85  # 可选，拼音相似度阈值，默认 0.85
    hotword_fuzzy: true      # 可选，false 则只做显式替换

依赖缺失（pypinyin / rapidfuzz 未装）时**静默降级为不纠错**，
不让热词把整条识别链路带崩。
"""
from __future__ import annotations

import re
import sys
import threading
from typing import List, Sequence, Tuple

_LOCK = threading.Lock()
_CACHE: dict = {}          # 配置指纹 -> matcher（或 False 表示不可用）
_WARNED = False


def _hotword_cfg() -> dict:
    """从全局配置读出热词相关字段。

    注意：`get_config()` 返回的是 `Config` 对象，不是 dict，
    必须用 `Config.get("asr", "键", default=...)` 这种分段取值。
    """
    try:
        from core.config_manager import get_config

        cfg = get_config()
        return {
            "hotwords": cfg.get("asr", "hotwords", default=None),
            "hotword_threshold": cfg.get("asr", "hotword_threshold", default=0.80),
            "hotword_fuzzy": cfg.get("asr", "hotword_fuzzy", default=True),
        }
    except Exception:
        return {}


# funasr 只认这三种显式分隔符
_FUNASR_SEPS = ("=>", "->", "→")
# 用户更习惯写等号，这里统一转成 funasr 认识的写法
_USER_SEPS = ("=", "＝")


def _normalize_entry(entry: str) -> str:
    """把用户写的 `错=对` 转成 funasr 认识的 `错->对`。

    funasr 的 `_EXPLICIT_SEPARATORS` 只有 `=>` `->` `→`，不认等号；
    不转换的话整行会被当成一个「模糊目标词」，显式替换静默失效。
    """
    text = entry.strip()
    if not text:
        return text
    # 注释行与 Markdown 说明（`#`、`>`）不是词，直接丢弃。
    # 曾经踩过：从词表文件整段导入时把 `>` 开头的说明行也当成了热词。
    if text.startswith(("#", ">", "//")):
        return ""
    if any(sep in text for sep in _FUNASR_SEPS):
        return text
    for sep in _USER_SEPS:
        if sep in text:
            wrong, _, right = text.partition(sep)
            wrong, right = wrong.strip(), right.strip()
            if wrong and right:
                return f"{wrong}->{right}"
    return text


def _norm_hotwords(raw) -> Tuple[str, ...]:
    """把配置里的热词统一成字符串元组（用于缓存指纹）。"""
    if not raw:
        return ()
    if isinstance(raw, str):
        items = [ln for ln in raw.splitlines()]
    elif isinstance(raw, dict):
        items = [f"{k}={v}" if k != v else str(k) for k, v in raw.items()]
    else:
        try:
            items = [str(x) for x in raw]
        except TypeError:
            return ()
    return tuple(x for x in (_normalize_entry(s) for s in items) if x)


def _explicit_pairs() -> frozenset:
    """当前配置里的显式映射对 `(错写, 正写)`。

    供 `_guard_matches` 判断「这条替换是用户写死的，必须放行」。

    缓存由 `_matcher()` 在重建时一并写入（同一个配置指纹），
    这里只做兜底：若尚未写入（例如一次识别都没跑过），就地算一次。
    """
    cached = _CACHE.get('__explicit__')
    if isinstance(cached, frozenset):
        return cached
    pairs = set()
    try:
        asr = _hotword_cfg()
        for entry in _norm_hotwords(asr.get("hotwords")):
            norm = _normalize_entry(entry)
            for sep in ("=>", "->", "→"):
                if sep in norm:
                    wrong, _, right = norm.partition(sep)
                    wrong, right = wrong.strip(), right.strip()
                    if wrong and right:
                        pairs.add((wrong, right))
                    break
    except Exception:  # noqa: BLE001
        return frozenset()
    return frozenset(pairs)


def _guard_matches(text: str, matches: list) -> List[dict]:
    """过滤掉「窗口对齐错误」造成的误伤。

    funasr 的模糊匹配会在整条文本上滑窗，窗口长度取目标词长 ±1。
    「质朴清颜」既能让 4 字窗口得 0.8462，也能让错位的 3 字窗口
    「朴清颜」得 0.8571 ——后者分数更高被选中，替换后变成
    「质智谱清言」，**把本该保留的「质」吃进了替换范围**。

    单靠长度判断挡不住（3 字原文 vs 4 字目标，长度规则会放行），
    所以这里用更本质的判据：**替换片段的首字必须和目标词首字读音接近**。
    错位窗口的首字（朴 pu）和目标首字（智 zhi）读音不符，直接丢弃。

    跨语言替换（`欧拉玛 -> Ollama`）不比较长度：中英文词长本就不可比。

    **显式映射（`错=对`）必须无条件放行**（KB-ASR-021）：
    用户已经明确写了「这个错就该改成那个」，拼音判据只适用于
    **自动发现**的模糊匹配。而且 `GPE->TP1` 这种纯字母映射，
    拼音比对必然失败（`_to_pinyin_key('GPE')` 原样返回），
    若也过守卫就永远纠不了。

    **重叠替换必须剔除**：`细胞线->漆包线` 与模糊池的
    `包线->绕包线` 会在同一位置重叠，两个都应用会拼出乱码
    （`漆绕包线`）。规则：按区间去重，保留**先出现的（显式优先）长匹配**。
    """
    kept = []
    for m in matches:
        original = str(m.get("original", ""))
        replacement = str(m.get("replacement", ""))
        if not original or not replacement:
            continue

        # 显式映射：用户写死的「错->对」，无条件信任。
        # matcher 的 as_dict() 不告诉你这条是不是显式的（实测字段只有
        # original/replacement/score/start/end），所以用配置里的显式表反查。
        if (original, replacement) in _explicit_pairs():
            kept.append(m)
            continue

        same_script_len_ok = True
        if _is_cjk(original[0]) and _is_cjk(replacement[0]):
            # 中文词必须**等长**：窗口比目标词短/长都说明是错位匹配。
            # 例：「铜线已经」中窗口「已经」比「铜线坯」短，靠这条挡住。
            if len(original) != len(replacement):
                same_script_len_ok = False
        if not same_script_len_ok:
            continue
        # 纯 ASCII 的模糊替换同样不可信（牌号已排除出模糊池，这里兜底）
        if not _is_cjk(original[0]) and not _is_cjk(replacement[0]):
            continue
        try:
            head_ok = _similar_head(original[0], replacement[0])
            # 逐字对齐校验：挡住「已经→阴极铜」这类错位窗口。
            typo_ok = _is_plausible_typo(original, replacement)
        except Exception:
            head_ok, typo_ok = True, True
        if head_ok and typo_ok:
            kept.append(m)

    return _drop_overlaps(kept)


def _drop_overlaps(matches: List[dict]) -> List[dict]:
    """剔除互相重叠的替换（KB-ASR-021）。

    同一段文本上两个替换区间重叠时，只能应用一个，否则会拼出乱码。
    优先级：区间更长的先赢（`细胞线` 胜 `包线`）；
    等长时显式的先赢；再相同则按出现位置靠前的赢。
    """
    ordered = sorted(
        matches,
        key=lambda m: (
            -int(m.get("end", 0) - m.get("start", 0)),          # 长的优先
            0 if (str(m.get("kind", "")) == "explicit" or m.get("explicit")) else 1,
            int(m.get("start", 0)),
        ),
    )
    kept: List[dict] = []
    for m in ordered:
        s, e = int(m.get("start", 0)), int(m.get("end", 0))
        if any(not (e <= int(k.get("start", 0)) or s >= int(k.get("end", 0)))
               for k in kept):
            continue          # 与已保留项重叠，丢弃
        kept.append(m)
    return kept


def _is_cjk(ch: str) -> bool:
    return "\u3400" <= ch <= "\u4dbf" or "\u4e00" <= ch <= "\u9fff"


def _per_char_scores(original: str, replacement: str):
    """按字对齐逐字比拼音，返回每个位置 0~1 的相似度；长度不同返回 None。"""
    if len(original) != len(replacement):
        return None
    from pypinyin import lazy_pinyin
    from rapidfuzz import fuzz

    pa, pb = lazy_pinyin(original), lazy_pinyin(replacement)
    if len(pa) != len(pb) or not pa:
        return None
    return [fuzz.ratio(x, y) / 100.0 for x, y in zip(pa, pb)]


def _is_plausible_typo(original: str, replacement: str) -> bool:
    """原文窗口是否可信地就是目标词的「错写」。

    背景（实测踩坑）：热词表从 2 条扩到 300+ 条后，拼音整串相似度 0.80
    几乎能被任何句子撞上，14 句日常话里 13 句被误改，例如
    「已经」→「阴极铜」、「个功」→「铬锆铜」、「银价」→「阴极板」。

    这些**错位窗口**的共同点是：窗口比目标词短，或与目标词只对上开头一两个字。
    而真正会出现的错写（`电解同→电解铜`、`库纳万象→昆仑万象`）特征是：
    **除个别字读音不同，其余每个字都完全同音**。

    判据：长度必须相同，且逐字拼音比对时**最多只有 1 个字对不上**。
    宁可漏纠，不可误纠——漏纠用户自己能看出来，误纠会改坏正常文本。
    """
    scores = _per_char_scores(original, replacement)
    if scores is None:
        return False
    return sum(1 for s in scores if s < 0.6) <= 1


# 模糊匹配只用于这个长度及以上的词。
# 原因：两字词贡献了绝大部分误伤（实测 16/17），且两字同音词在读音层
# 无法与正常用词区分（`件已` 与 `金银` 逐字同音，但都不是彼此）。
# 两字词仍可写成 `错=对` 做**显式**替换，那条路径不受此限制。
FUZZY_MIN_CHARS = 3

# 牌号（纯字母数字，如 TP1 / QSn6.5-0.1 / BFe10-1-1）不进模糊池。
#
# 为什么（实测 bug）：pypinyin 对纯字母数字**原样返回**，
#   lazy_pinyin("BFe10-1-1") -> ["BFe10-1-1"]     （只有一个"字"）
# 于是 `_per_char_scores` 逐字比对时永远通过，模糊匹配退化成字面相似度：
#   BFe10-1-1  <->  BFe30-1-1   只差一个数字，被判为"听错"而互相篡改。
# 实测 27 条牌号里 BFe10-1-1 / BFe30-1-1 会来回误改，比不写更糟。
#
# 牌号想纠错请写显式映射：`达不溜西=WC1`、`替屁一=TP1`。
# 显式路径不经过这里。
_CODE_LIKE = re.compile(r"^[0-9A-Za-z.\-]+$")


def _is_code_like(word: str) -> bool:
    """是否像牌号/型号（纯 ASCII 字母数字与连接符，无中文）。"""
    return bool(word) and bool(_CODE_LIKE.match(word))


def _split_for_fuzzy(hotwords: Sequence[str]):
    """把热词拆成「显式替换项」与「可用于模糊匹配的长词」。"""
    explicit, fuzzy = [], []
    for word in hotwords:
        # 先归一化，否则用户写的 `错=对` 认不出是显式项，
        # 会被当成长词塞进模糊池（两字词进模糊池会误伤）。
        norm = _normalize_entry(word)
        if not norm:
            continue
        if any(sep in norm for sep in ("=>", "->", "→")):
            explicit.append(norm)
            continue
        # 牌号不进模糊池：纯字母数字没有拼音，模糊匹配会退化成
        # 字面比对，导致 BFe10-1-1 与 BFe30-1-1 互相误改。
        if _is_code_like(norm):
            continue
        if len(norm) >= FUZZY_MIN_CHARS:
            fuzzy.append(norm)
    return explicit, fuzzy


def _load_matcher_module():
    """按**文件路径**加载 funasr 的热词匹配模块，绕过包的 `__init__`（KB-PERF-022）。

    **为什么必须绕过**（实测数据，本机 2026-11-17）：

        from funasr.utils.postprocess_hotwords import ...      9.41 s  torch✓ funasr✓ 4470 模块
        按路径 spec_from_file_location 加载同一文件            0.03 s  torch✗ funasr✗   102 模块

    原因不在这个文件本身（它只 import os/re/dataclasses/typing，
    pypinyin/rapidfuzz 还是函数内懒导入），而是 `funasr/__init__.py` 里有
    `import_submodules(__name__)`，**递归导入整个包 → torch**。

    这条路径的严重性：`apply_hotwords` 在 `_transcribe()` 里被**三档引擎共用**，
    所以哪怕用 SenseVoice/Paraformer-ONNX（本意是不碰 torch），
    **第一次真正识别时仍会把 funasr+torch 拉回来**，多花约 9 秒、多占几百 MB。
    KB-PERF-016 把 start 从 11.75 s 压到 1.86 s，但那只覆盖了「开麦」，
    没覆盖「第一次识别」——本条正是补上这个缺口。

    已验证：按路径加载与包内导入的**匹配结果完全一致**（四句测试逐字相同）。
    """
    import importlib.util
    import site
    from pathlib import Path

    for base in site.getsitepackages():
        target = Path(base) / "funasr" / "utils" / "postprocess_hotwords.py"
        if not target.is_file():
            continue
        spec = importlib.util.spec_from_file_location(
            "_ocr_hotword_matcher", str(target))
        if spec is None or spec.loader is None:
            continue
        module = importlib.util.module_from_spec(spec)
        # 先放进 sys.modules，避免模块内部自引用时重复执行
        sys.modules.setdefault("_ocr_hotword_matcher", module)
        spec.loader.exec_module(module)
        return module
    return None


_MATCHER_MODULE = None
_MATCHER_TRIED = False


def _matcher_module():
    """取热词匹配模块（懒加载，只试一次）。"""
    global _MATCHER_MODULE, _MATCHER_TRIED
    if _MATCHER_TRIED:
        return _MATCHER_MODULE
    _MATCHER_TRIED = True
    try:
        _MATCHER_MODULE = _load_matcher_module()
    except Exception as exc:  # noqa: BLE001
        print(f"[热词] 加载匹配模块失败: {exc}")
        _MATCHER_MODULE = None
    return _MATCHER_MODULE


def _similar_head(a: str, b: str) -> bool:
    """两个字读音是否足够接近（按整字拼音做模糊比）。"""
    if a == b:
        return True
    # 同上：按路径加载，避免把 funasr 整包（含 torch）拉进来
    module = _matcher_module()
    if module is None:
        return True
    _to_pinyin_key = getattr(module, '_to_pinyin_key', None)
    if _to_pinyin_key is None:
        return True

    pa, pb = _to_pinyin_key(a), _to_pinyin_key(b)
    if not pa or not pb:
        return True
    if pa == pb:
        return True
    # 首字母必须相同（zh/ch/sh 这类卷舌音已在拼音串里体现）
    if pa[0] != pb[0]:
        return False
    # 整字拼音的编辑相似度 >= 0.5 才认为是同一个音的误写
    from rapidfuzz import fuzz

    return fuzz.ratio(pa, pb) / 100.0 >= 0.5


def _build(hotwords: Sequence[str], threshold: float, fuzzy: bool):
    """构建匹配器；依赖缺失返回 None（降级）。"""
    global _WARNED
    # 按路径加载，绕过 funasr 包的 __init__（否则会 import 整个包 → torch，
    # 首次调用多花约 9 秒，见 _load_matcher_module 的说明）
    module = _matcher_module()
    if module is None:
        return None
    build_postprocess_hotword_matcher = getattr(
        module, 'build_postprocess_hotword_matcher', None)
    if build_postprocess_hotword_matcher is None:
        return None
    try:
        return build_postprocess_hotword_matcher(
            postprocess_hotwords=list(hotwords),
            postprocess_hotword_threshold=threshold,
            enable_fuzzy=fuzzy,
        )
    except ImportError:
        # pypinyin / rapidfuzz 未安装：模糊匹配不可用。
        if not _WARNED:
            print("[热词] 缺少 pypinyin 或 rapidfuzz，热词纠错已跳过；"
                  "安装后可启用：py -3.14 -m pip install pypinyin rapidfuzz")
            _WARNED = True
        if not fuzzy:
            return None
        # 退化：只用显式替换（不需要 pypinyin）
        try:
            return build_postprocess_hotword_matcher(
                postprocess_hotwords=list(hotwords),
                postprocess_hotword_threshold=threshold,
                enable_fuzzy=False,
            )
        except Exception:
            return None
    except Exception:
        return None


def _matcher():
    """按当前配置取匹配器（带缓存，配置变了自动重建）。"""
    asr = _hotword_cfg()
    hotwords = _norm_hotwords(asr.get("hotwords"))
    if not hotwords:
        return None
    try:
        threshold = float(asr.get("hotword_threshold", 0.80))
    except (TypeError, ValueError):
        threshold = 0.80
    fuzzy = bool(asr.get("hotword_fuzzy", True))

    key = (hotwords, threshold, fuzzy)
    with _LOCK:
        if key in _CACHE:
            return _CACHE[key] or None
        matcher = _build_cached(hotwords, threshold, fuzzy)
        # 显式映射对与 matcher 用同一个配置指纹缓存，一起失效、一起重建。
        # 不能只 `_CACHE.clear()`——那样 __explicit__ 也会被清掉，
        # 而 _guard_matches 每次调用都要用，会退化成每次重新解析配置。
        pairs = set()
        for entry in _norm_hotwords(asr.get("hotwords")):
            norm = _normalize_entry(entry)
            for sep in ("=>", "->", "→"):
                if sep in norm:
                    wrong, _, right = norm.partition(sep)
                    wrong, right = wrong.strip(), right.strip()
                    if wrong and right:
                        pairs.add((wrong, right))
                    break
        _CACHE.clear()          # 只保留最新配置，避免无限增长
        _CACHE[key] = matcher if matcher is not None else False
        _CACHE['__explicit__'] = frozenset(pairs)
    return matcher


def _build_cached(hotwords: Sequence[str], threshold: float, fuzzy: bool):
    """按「显式项 + 长词模糊」构建匹配器。

    两字词不进模糊池（会大量误伤，见 FUZZY_MIN_CHARS 注释）；
    它们若写成 `错=对` 仍会作为显式替换生效。
    funasr 的同一份输入里，显式项先替换、模糊项后跑，互不影响。
    """
    explicit, long_words = _split_for_fuzzy(hotwords)
    pool = list(long_words) + list(explicit)
    if not pool:
        return None
    return _build(pool, threshold, fuzzy)


def apply_hotwords(text: str) -> str:
    """对**已清理**的识别文本应用热词纠错；未配置或不可用时原样返回。"""
    if not text:
        return text
    matcher = _matcher()
    if matcher is None:
        return text
    try:
        fixed, matches = matcher.apply_text(text)
        if not isinstance(fixed, str) or not fixed:
            return text
        # 逐个校验：若存在对齐异常的替换，退回只应用通过校验的那些。
        applied = _guard_matches(text, [m.as_dict() for m in matches])
        if not applied:
            # 没有任何替换通过守卫 → 必须原样返回。
            # （旧实现这里会落到下面的循环，空列表不执行、恰好返回原文；
            #  但一旦守卫只拦掉一部分，坐标问题就暴露了，见下。）
            return text
        if len(applied) == len(matches):
            return fixed
        # ⚠️ 坐标语义（踩过的坑）：
        # `matcher.apply_text` 返回的 start/end 是**相对原文**的偏移。
        # 若按 start 倒序就地替换，前面（更靠前）的替换会让后面替换的
        # end 偏移失效——除非替换与被替换**等长**。
        # 本模块的守卫保证了中文替换等长（`_is_plausible_typo` 要求长度相同），
        # 但跨语言替换（`欧拉玛` → `Ollama`）不等长，倒序仍然安全：
        # 因为倒序处理时，后面（更大的 start）先替换，它左侧的文本还没变，
        # 所以剩余替换的 start/end 依旧有效。
        #
        # 结论：**必须严格倒序**（不能只 reverse=True 依赖稳定排序，
        # 同 start 的多项也要保证从后往前应用）。
        out = text
        for m in sorted(applied, key=lambda x: (x["start"], x["end"]), reverse=True):
            out = out[: m["start"]] + m["replacement"] + out[m["end"]:]
        return out or text
    except Exception:
        return text


def hotword_matches(text: str) -> List[dict]:
    """返回命中的热词明细，供调试/日志用（已过滤对齐异常的项）。"""
    matcher = _matcher()
    if matcher is None or not text:
        return []
    try:
        _fixed, matches = matcher.apply_text(text)
        return _guard_matches(text, [m.as_dict() for m in matches])
    except Exception:
        return []


def reload_hotwords() -> int:
    """清空缓存并重建，返回热词条数（配置页改动后调用）。"""
    with _LOCK:
        _CACHE.clear()
    asr = _hotword_cfg()
    return len(_norm_hotwords(asr.get("hotwords")))
