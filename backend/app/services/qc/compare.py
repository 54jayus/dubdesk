"""第 2 层：把 ASR 转写与合成文本按读音对齐，找出读得不一样的位置。

比较前双方都转成不带声调的拼音，过滤同音字和写法差异：
「U B E」与「UBE」、「二」与「2」、「欧」与「殴」都算一致。
声调和多音字 ASR 查不出来，交给第 3 层风险提示。
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass
from typing import Any

from app.services.text.numbers import number_to_cn

_TOKEN_RE = re.compile(r"[一-鿿]|[A-Za-z]|\d+(?:\.\d+)?")


@dataclass
class Token:
    sound: str
    start: int  # 在原文中的字符区间
    end: int


def _cjk_sounds(chars: str) -> list[str]:
    from pypinyin import Style, lazy_pinyin

    return lazy_pinyin(chars, style=Style.NORMAL, errors=lambda s: list(s))


def tokenize(text: str) -> list[Token]:
    tokens: list[Token] = []
    for m in _TOKEN_RE.finditer(text):
        piece = m.group(0)
        if piece.isdigit() or piece.replace(".", "", 1).isdigit():
            spoken = number_to_cn(piece)
            for s in _cjk_sounds(spoken):
                tokens.append(Token(s, m.start(), m.end()))
        elif piece.isascii():
            tokens.append(Token(piece.lower(), m.start(), m.end()))
        else:
            tokens.append(Token("", m.start(), m.end()))
    # 汉字整句一起转拼音，让 pypinyin 按词选读音
    cjk = [t for t in tokens if t.sound == ""]
    if cjk:
        sounds = _cjk_sounds("".join(text[t.start] for t in cjk))
        for t, s in zip(cjk, sounds, strict=True):
            t.sound = s.replace("ü", "v")
    for t in tokens:
        # 「两」与「二」同义，ASR 常把「两」写成 2，不算读错
        if t.sound == "liang" and text[t.start] in "两2":
            t.sound = "er"
    return tokens


@dataclass
class Comparison:
    status: str  # pass / minor / fail
    error_rate: float
    diffs: list[dict[str, Any]]


def compare(expected: str, heard: str) -> Comparison:
    exp = tokenize(expected)
    got = tokenize(heard)
    if not exp:
        return Comparison("pass", 0.0, [])
    matcher = difflib.SequenceMatcher(None, [t.sound for t in exp], [t.sound for t in got], autojunk=False)
    diffs: list[dict[str, Any]] = []
    errors = 0
    severe = False
    for op, i1, i2, j1, j2 in matcher.get_opcodes():
        if op == "equal":
            continue
        errors += max(i2 - i1, j2 - j1)
        start = exp[i1].start if i1 < len(exp) else len(expected)
        end = exp[i2 - 1].end if i2 > i1 else start
        heard_text = heard[got[j1].start:got[j2 - 1].end] if j2 > j1 else ""
        kind = {"delete": "missing", "insert": "extra", "replace": "changed"}[op]
        letters = any(t.sound.isascii() and len(t.sound) == 1 for t in exp[i1:i2] + got[j1:j2])
        if max(i2 - i1, j2 - j1) >= 2 or letters:
            severe = True
        diffs.append({
            "type": kind, "start": start, "end": end,
            "expected": expected[start:end], "heard": heard_text,
        })
    rate = errors / len(exp)
    if not diffs:
        status = "pass"
    elif severe or rate > 0.1:
        status = "fail"
    else:
        status = "minor"
    return Comparison(status, round(rate, 3), diffs)
