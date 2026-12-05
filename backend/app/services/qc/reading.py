"""按上下文预测每个汉字的读音，用于多音字提示「这里应读什么」。

- 在 pypinyin 词库里的词（银行、调和、行长）：用词库读音，基本可靠；
- 其余位置：用 g2pM（Apache-2.0，Kakao Brain，在 CPP 数据集上训练的轻量多音字模型，只依赖 numpy）。

两者都会错（g2pM 在 CPP 测试集上约 97%），所以结果只用来提示人工试听，不直接改变合成。
"""

from __future__ import annotations

import re
import threading
from functools import lru_cache
from typing import NamedTuple

_HANZI_RUN_RE = re.compile(r"[一-鿿]+")
_lock = threading.Lock()


@lru_cache(maxsize=1)
def _g2pm():
    from g2pM import G2pM

    return G2pM()


def normalize(syllable: str) -> str:
    """统一成项目的写法：小写、带声调数字、ü（g2pM 写作 u:，pypinyin 写作 v）。"""
    s = syllable.lower().replace("u:", "ü").replace("v", "ü")
    return s if s[-1:].isdigit() else s + "5"


@lru_cache(maxsize=1)
def _phrase_dict() -> dict[str, list[list[str]]]:
    from pypinyin.constants import PHRASES_DICT

    return PHRASES_DICT


def phrase_spans(run: str) -> list[tuple[int, int]]:
    """pypinyin 词库里的多字词在这段汉字中的区间。"""
    from pypinyin.seg.mmseg import seg

    spans = []
    pos = 0
    for word in seg.cut(run):
        start = run.find(word, pos)
        if start < 0:
            continue
        pos = start + len(word)
        if len(word) > 1 and word in _phrase_dict():
            spans.append((start, pos))
    return spans


class CharReading(NamedTuple):
    model: str | None  # g2pM 按上下文预测的读音
    lexicon: str | None  # pypinyin 的读音（词库词按词，否则按单字默认读音）
    in_phrase: bool  # 是否在 pypinyin 词库的多字词里

    @property
    def best(self) -> str | None:
        """在词库词里以词库为准，否则以 g2pM 为准。"""
        return self.lexicon if self.in_phrase else (self.model or self.lexicon)


@lru_cache(maxsize=8192)
def predict(text: str) -> tuple[CharReading, ...]:
    """逐字返回两种预测。非汉字为空。"""
    from pypinyin import Style, lazy_pinyin

    empty = CharReading(None, None, False)
    out: list[CharReading] = [empty] * len(text)
    for m in _HANZI_RUN_RE.finditer(text):
        run = m.group(0)
        with _lock:  # g2pM 内部有状态，串行调用
            model = _g2pm()(run, tone=True, char_split=False)
        lexicon = lazy_pinyin(run, style=Style.TONE3, neutral_tone_with_five=True)
        in_phrase = [False] * len(run)
        for a, b in phrase_spans(run):
            for i in range(a, b):
                in_phrase[i] = True
        for i in range(len(run)):
            a = model[i] if i < len(model) else None
            b = lexicon[i] if i < len(lexicon) else None
            out[m.start() + i] = CharReading(normalize(a) if a else None, normalize(b) if b else None, in_phrase[i])
    return tuple(out)


def tone_mark(syllable: str) -> str:
    """chong2 → chóng，用于界面显示。"""
    from pypinyin.contrib.tone_convert import to_tone

    return to_tone(syllable.replace("ü", "v"))
