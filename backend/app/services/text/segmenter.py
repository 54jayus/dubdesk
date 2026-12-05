"""规则断句与语气推断（LLM 关闭或失败时使用）。"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

STYLES = ["explanation", "question", "emphasis", "example", "reasoning", "summary"]

STYLE_EMOTION = {
    "explanation": "calm",
    "question": "curious",
    "emphasis": "emphatic",
    "example": "friendly",
    "reasoning": "steady",
    "summary": "confident",
}

_PAUSE_BY_END = {
    "。": 600, "！": 600, "!": 600, "？": 700, "?": 700, "；": 450, ";": 450,
    "，": 300, ",": 300, "、": 200, "：": 350, ":": 350, "…": 600,
}
PARAGRAPH_PAUSE = 900

_SENT_END = re.compile(r"(.+?(?:[。！？!?；;…]+[”’」』）)]*|$))", re.S)
_SOFT_BREAK = re.compile(r"(?<=[，,、：:])")


@dataclass
class DraftSegment:
    text: str
    style: str = "explanation"
    emotion: str = "calm"
    speed: float = 1.0
    pause_after_ms: int = 500
    warnings: list[str] = field(default_factory=list)


def guess_style(sentence: str) -> str:
    s = sentence.strip()
    if re.search(r"[？?][”’」』）)]*$", s) or re.search(r"(吗|呢|么)[。.]?$", s):
        return "question"
    if re.match(r"^(例如|比如|举个例子|举例|譬如|我们来看一个例子)", s):
        return "example"
    if re.match(r"^(总之|综上|总结|归纳|最后我们|这节课我们)", s) or "总结一下" in s:
        return "summary"
    if re.search(r"(注意|重点|一定要|关键|千万|特别|务必|易错)", s):
        return "emphasis"
    if re.match(r"^(所以|因此|于是|由此|可得|则|那么|因为|根据)", s):
        return "reasoning"
    return "explanation"


def pause_for(sentence: str, paragraph_end: bool) -> int:
    if paragraph_end:
        return PARAGRAPH_PAUSE
    tail = sentence.rstrip("”’」』）) ")
    return _PAUSE_BY_END.get(tail[-1:] if tail else "", 400)


def _split_long(sentence: str, max_chars: int) -> list[str]:
    if len(sentence) <= max_chars:
        return [sentence]
    parts = [p for p in _SOFT_BREAK.split(sentence) if p]
    out: list[str] = []
    buf = ""
    for p in parts:
        if buf and len(buf) + len(p) > max_chars:
            out.append(buf)
            buf = ""
        buf += p
        while len(buf) > max_chars:  # 没有逗号的超长句，硬切
            out.append(buf[:max_chars])
            buf = buf[max_chars:]
    if buf:
        out.append(buf)
    return out


def split_sentences(text: str, max_chars: int = 120) -> list[tuple[str, bool]]:
    """返回 [(句子, 是否段落末句)]。"""
    result: list[tuple[str, bool]] = []
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n|\r?\n", text) if p.strip()]
    for para in paragraphs:
        sentences = [m.group(1).strip() for m in _SENT_END.finditer(para) if m.group(1).strip()]
        pieces: list[str] = []
        for s in sentences:
            pieces.extend(_split_long(s, max_chars))
        for i, piece in enumerate(pieces):
            result.append((piece, i == len(pieces) - 1))
    return result


def rule_segments(text: str, max_chars: int = 120) -> list[DraftSegment]:
    segs: list[DraftSegment] = []
    for sentence, para_end in split_sentences(text, max_chars):
        style = guess_style(sentence)
        segs.append(
            DraftSegment(
                text=sentence,
                style=style,
                emotion=STYLE_EMOTION[style],
                speed=0.95 if style in ("emphasis", "summary") else 1.0,
                pause_after_ms=pause_for(sentence, para_end),
            )
        )
    return segs
