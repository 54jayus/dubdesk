"""发音词典：按词最长匹配，不按单字替换。"""

from __future__ import annotations

import re
from dataclasses import dataclass

_PINYIN_SYLLABLE = re.compile(r"^[a-zü]+[1-5]$")


@dataclass(frozen=True)
class DictMatch:
    word: str
    pinyin: str
    start: int
    end: int


def validate_pinyin(word: str, pinyin: str) -> str | None:
    """返回错误信息；None 表示合法。格式：带声调数字、空格分隔，如 chong2 gen1。"""
    syllables = pinyin.strip().lower().replace("v", "ü").split()
    if not syllables:
        return "读音不能为空"
    bad = [s for s in syllables if not _PINYIN_SYLLABLE.match(s)]
    if bad:
        return f"拼音格式不正确：{' '.join(bad)}（应为 chong2 gen1 这样的带声调数字写法）"
    hanzi = [c for c in word if "一" <= c <= "鿿"]
    if hanzi and len(hanzi) == len(word) and len(syllables) != len(hanzi):
        return f"音节数（{len(syllables)}）与汉字数（{len(hanzi)}）不一致"
    return None


def validate_reading(word: str, reading: str) -> str | None:
    if not word.strip():
        return "词语不能为空"
    if not reading.strip():
        return "读法不能为空"
    if reading.strip() == word.strip():
        return "读法与原词相同，无需添加"
    return None


def reading_error(word: str, reading: str, source: str) -> str | None:
    """片段级读法替换的校验：词必须在这一段原文里。"""
    if err := validate_reading(word, reading):
        return f"读法替换「{word}」：{err}"
    if word.strip() not in source:
        return f"读法替换的词「{word}」不在这一段原文里：{source[:40]}"
    return None


def normalize_pinyin(pinyin: str) -> str:
    return " ".join(pinyin.strip().lower().replace("v", "ü").split())


class PronunciationDict:
    def __init__(self, entries: dict[str, str], readings: dict[str, str] | None = None) -> None:
        # readings：整词读法替换，在规范化之前生效（如 HOLD → hold）
        self.readings = {w: r for w, r in (readings or {}).items() if w and r}
        self.entries = {w: p for w, p in entries.items() if w}
        self._max_len = max((len(w) for w in self.entries), default=0)

    def find(self, text: str) -> list[DictMatch]:
        """从左到右、每个位置取最长词条，结果互不重叠。"""
        matches: list[DictMatch] = []
        i = 0
        n = len(text)
        while i < n:
            hit = None
            for length in range(min(self._max_len, n - i), 0, -1):
                w = text[i:i + length]
                if w in self.entries:
                    hit = DictMatch(w, self.entries[w], i, i + length)
                    break
            if hit:
                matches.append(hit)
                i = hit.end
            else:
                i += 1
        return matches

    def annotate(self, text: str) -> list[dict[str, str]]:
        seen: dict[str, str] = {}
        for m in self.find(text):
            seen.setdefault(m.word, m.pinyin)
        return [{"word": w, "pinyin": p} for w, p in seen.items()]
