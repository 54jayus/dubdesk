"""第 3 层：风险提示。标出 ASR 查不出、需要人耳确认的位置。

- 多音字：两种以上读音都常见的字（config/text_rules/polyphones.tsv，来自 CPP 数据集）。
  按上下文预测这里应读什么（reading.py），只在应读较少见的读音时提示，并给出读音和一键锁定的标注；
  在 pypinyin 词库词里的、发音词典已标注的不提示。
- 词典标注：已按词典指定读音，确认模型读对。
- 字母密集：连续多个逐字母读的符号，模型偶尔会漏读或连读。
"""

from __future__ import annotations

import re
from functools import lru_cache
from typing import Any

from app.services.qc import reading
from app.services.text.normalizer import RULES_DIR

_SANDHI_CHARS = set("一不")
_LETTER_RUN_RE = re.compile(r"(?<![A-Za-z])[A-Za-z](?: [A-Za-z]){3,}(?![A-Za-z])")


@lru_cache(maxsize=1)
def polyphones() -> dict[str, str]:
    """字 → 读音分布说明，如 {"长": "zhang3:60% chang2:40%"}。"""
    table: dict[str, str] = {}
    for line in (RULES_DIR / "polyphones.tsv").read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("#") or line.startswith("字\t"):
            continue
        ch, dist = line.split("\t")[:2]
        table[ch] = dist
    return table


def _is_hanzi(ch: str) -> bool:
    return "一" <= ch <= "鿿"


def _lock_word(text: str, i: int, predicted: tuple, reading_at_i: str) -> dict[str, str] | None:
    """一键锁定读音用的标注：多音字和相邻的一个汉字组成词，只锁定这一处，不影响同段其他同字。"""
    if i + 1 < len(text) and _is_hanzi(text[i + 1]) and predicted[i + 1].best:
        a, b = i, i + 2
    elif i > 0 and _is_hanzi(text[i - 1]) and predicted[i - 1].best:
        a, b = i - 1, i + 1
    else:
        a, b = i, i + 1
    syllables = [reading_at_i if k == i else predicted[k].best for k in range(a, b)]
    return {"word": text[a:b], "pinyin": " ".join(syllables)}  # type: ignore[arg-type]


def risk_hints(text: str, pronunciations: list[dict[str, str]] | None = None) -> list[dict[str, Any]]:
    hints: list[dict[str, Any]] = []
    covered: list[tuple[int, int]] = []
    for p in pronunciations or []:
        word = p.get("word", "")
        # 片段上已锁定的读音会按锁定的读，不再逐处提示「请确认」，只把这些位置排除在多音字提示之外
        for m in re.finditer(re.escape(word), text) if word else []:
            covered.append((m.start(), m.end()))

    table = polyphones()
    if any(ch in table for ch in text):
        predicted = reading.predict(text)
        for i, ch in enumerate(text):
            if ch not in table or ch in _SANDHI_CHARS or any(a <= i < b for a, b in covered):
                continue
            r = predicted[i]
            common = reading.normalize(table[ch].split()[0].split(":")[0])
            guess = r.model or r.lexicon
            # 在词库词里的读音由词决定；按上下文应读最常见读音时，TTS 模型一般也会读对。都不提示
            if r.in_phrase or guess is None or guess == common:
                continue
            # 只差轻声（左边 bian5 / biān）：模型按上下文自然会读轻，锁成轻声反而读怪（第13课「左边的」），不提示
            if guess[:-1] == common[:-1] and "5" in (guess[-1], common[-1]):
                continue
            # pypinyin 的单字读音作第二意见：一致就明确提示，不一致就把两种读音都列出来
            options = [x for x in dict.fromkeys([guess, r.lexicon]) if x]
            if len(options) == 1:
                note = f"这里应读 {reading.tone_mark(options[0])}（不是更常见的 {reading.tone_mark(common)}），请听模型是否读对"
            else:
                shown = " 或 ".join(reading.tone_mark(x) for x in options)
                note = f"多音字，这里可能读 {shown}，请听模型读的是哪个"
            hints.append({
                "kind": "polyphone", "start": i, "end": i + 1, "text": ch, "pinyin": options[0],
                "note": note, "locks": [_lock_word(text, i, predicted, x) for x in options],
            })

    for m in _LETTER_RUN_RE.finditer(text):
        hints.append({
            "kind": "letters", "start": m.start(), "end": m.end(), "text": m.group(0),
            "note": "连续多个字母，注意有没有漏读",
        })
    hints.sort(key=lambda h: h["start"])
    return hints
