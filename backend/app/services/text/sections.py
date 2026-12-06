"""把片段对应回原文的结构标记（【第 1 页】这类独占一行的标记），用于导出按页时间轴。

预处理时这些标记被去掉、不朗读，片段里也不记录页码；导出时把片段文本与原文逐字对齐，
看每段落在哪个标记之后。对齐忽略标点和空白，自然口语模式改写过的片段也能大致对上；
对不上的片段沿用前一段的页。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from functools import lru_cache

from app.services.text.fidelity import strip_punct

MIN_RUN = 3
_SECTION_LINE_RE = re.compile(r"^\s*【([^】\n]*)】\s*$")


@dataclass(frozen=True)
class Section:
    index: int  # 从 1 开始
    label: str  # 标记里的文字，如「第 1 页」


def find_sections(original: str) -> tuple[list[Section], str, list[int]]:
    """返回 (结构标记, 去标点后的正文, 正文每个字所在的标记序号；标记之前的字为 0)。"""
    sections: list[Section] = []
    chars: list[str] = []
    owner: list[int] = []
    for line in original.replace("\r\n", "\n").split("\n"):
        m = _SECTION_LINE_RE.match(line)
        if m:
            sections.append(Section(len(sections) + 1, m.group(1).strip()))
            continue
        body = strip_punct(line)
        chars.append(body)
        owner.extend([len(sections)] * len(body))
    return sections, "".join(chars), owner


def assign_sections(original: str, segment_texts: list[str]) -> tuple[list[Section], list[int | None]]:
    """每个片段所在的结构标记序号（从 1 开始）。原文没有结构标记时全部为 None。"""
    sections, a, owner = find_sections(original)
    if not sections:
        return [], [None] * len(segment_texts)
    keys = [strip_punct(t) for t in segment_texts]
    b = "".join(keys)
    to_a: dict[int, int] = {}
    for blk in SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks():
        if blk.size < MIN_RUN:  # 零星一两个字碰巧相同（「的」「是」）不算对上
            continue
        for k in range(blk.size):
            to_a[blk.b + k] = blk.a + k
    out: list[int | None] = []
    pos = 0
    prev = sections[0].index
    for key in keys:
        hit = next((to_a[j] for j in range(pos, pos + len(key)) if j in to_a), None)
        pos += len(key)
        if hit is not None:
            prev = max(owner[hit], 1)  # 第一个标记之前的开场白算第一页
        out.append(prev)
    return sections, out


@lru_cache(maxsize=64)
def _assign_cached(original: str, segment_texts: tuple[str, ...]) -> tuple[tuple[Section, ...], tuple[int | None, ...]]:
    sections, owners = assign_sections(original, list(segment_texts))
    return tuple(sections), tuple(owners)


def group_sections(original: str, segment_texts: list[str]) -> list[tuple[Section, list[int]]]:
    """按页分组：[(标记, 落在这一页的片段下标)]，没有片段的标记不列出。

    网页每隔几秒就会重新读取文稿，按「原文 + 片段文本」缓存，内容没变就不重新对齐。
    """
    sections, owners = _assign_cached(original, tuple(segment_texts))
    groups: dict[int, list[int]] = {}
    for i, owner in enumerate(owners):
        if owner is not None:
            groups.setdefault(owner, []).append(i)
    return [(s, groups[s.index]) for s in sections if s.index in groups]


# 写在句子里、没有独占一行的页码标记：不会被当作分页，也会被当成正文朗读
_INLINE_MARKER_RE = re.compile(r"【\s*第\s*[0-9一二三四五六七八九十百]+\s*页\s*】")


@lru_cache(maxsize=64)
def source_check(original: str, segment_texts: tuple[str, ...]) -> tuple[int, float | None, tuple[str, ...]]:
    """(分页标记数, 原文正文被片段覆盖的比例, 没有独占一行的页码标记)。

    覆盖率按忽略标点后的逐字对齐算：保守模式应接近 100%；明显偏低说明原文改过还没重新预处理，
    或者片段被大段删改过。
    """
    sections, a, _owner = find_sections(original)
    inline = tuple(
        m.group(0)
        for line in original.replace("\r\n", "\n").split("\n")
        if not _SECTION_LINE_RE.match(line)
        for m in _INLINE_MARKER_RE.finditer(line)
    )
    if not segment_texts or not a:
        return len(sections), None, inline
    b = "".join(strip_punct(t) for t in segment_texts)
    matched = sum(
        blk.size for blk in SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks() if blk.size >= MIN_RUN
    )
    return len(sections), round(matched / len(a), 3), inline
