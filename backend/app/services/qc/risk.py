"""第 3 层：风险提示。标出 ASR 查不出、需要人耳确认的位置。

- 多音字：两种以上读音都常见的字（config/text_rules/polyphones.tsv，来自 CPP 数据集），
  且不在 pypinyin 词库的词里（在词里的读音由词决定，基本不会错）、也不在发音词典标注里。
- 词典标注：已按词典指定读音，确认模型读对。
- 字母密集：连续多个逐字母读的符号，模型偶尔会漏读或连读。
"""

from __future__ import annotations

import re
from functools import lru_cache
from typing import Any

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


def _phrase_spans(text: str) -> list[tuple[int, int]]:
    """pypinyin 词库里的多字词所在区间。"""
    from pypinyin.constants import PHRASES_DICT
    from pypinyin.seg.mmseg import seg

    spans = []
    pos = 0
    for word in seg.cut(text):
        start = text.find(word, pos)
        if start < 0:
            continue
        pos = start + len(word)
        if len(word) > 1 and word in PHRASES_DICT:
            spans.append((start, pos))
    return spans


def risk_hints(text: str, pronunciations: list[dict[str, str]] | None = None) -> list[dict[str, Any]]:
    hints: list[dict[str, Any]] = []
    covered: list[tuple[int, int]] = []
    for p in pronunciations or []:
        word = p.get("word", "")
        for m in re.finditer(re.escape(word), text) if word else []:
            covered.append((m.start(), m.end()))
            hints.append({
                "kind": "dictionary", "start": m.start(), "end": m.end(), "text": word,
                "note": f"按词典读 {p.get('pinyin', '')}，请确认",
            })

    table = polyphones()
    if any(ch in table for ch in text):
        safe = _phrase_spans(text) + covered
        for i, ch in enumerate(text):
            if ch not in table or ch in _SANDHI_CHARS or any(a <= i < b for a, b in safe):
                continue
            hints.append({
                "kind": "polyphone", "start": i, "end": i + 1, "text": ch,
                "note": f"多音字（{' / '.join(r.split(':')[0] for r in table[ch].split())}），请确认读音；"
                        "读错可在词典里加词条",
            })

    for m in _LETTER_RUN_RE.finditer(text):
        hints.append({
            "kind": "letters", "start": m.start(), "end": m.end(), "text": m.group(0),
            "note": "连续多个字母，注意有没有漏读",
        })
    hints.sort(key=lambda h: h["start"])
    return hints
