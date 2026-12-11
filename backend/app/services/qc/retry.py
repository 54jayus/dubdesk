"""分级重试：回检不通过时先换随机种子，再换写法，最后交给人工并给出改法建议。

换写法只动空格、连字符、逗号：ASR 比对只看汉字、字母、数字的读音，这些改动不影响比对，也不改内容。
目前只处理字母缩写前后的问题（实战「送进ICU」的「进」反复被吞，「DIAC 的」C 读两遍）：
差异落在逐个念的字母串附近时，依次试——
  1. space  字母串和汉字之间加空格：送进 I C U
  2. hyphen 字母用连字符连接：送进I-C-U（语速接近逐个念字母）
  3. pause  字母串前加逗号，留一个短停顿：送进，I C U
汉字读错（门外 → 门卫、谵 → 奇）换写法帮不上，用完种子就交给人工，advice 里写明怎么改。
"""

from __future__ import annotations

import re
from typing import Any

# 逐个念的字母串（规范化后是「I C U」），不含 hold 这类整词
_LETTER_RUN = re.compile(r"(?<![A-Za-z])[A-Za-z](?: [A-Za-z])*(?![A-Za-z])")
_CJK = re.compile(r"[一-鿿]")
NEAR = 2  # 差异与字母串相距几个字以内算「在边界附近」


def real_diffs(qc: dict[str, Any] | None) -> list[dict[str, Any]]:
    asr = (qc or {}).get("asr") or {}
    return [d for d in asr.get("diffs") or [] if not d.get("ignored")]


def _runs_near(text: str, diffs: list[dict[str, Any]]) -> list[re.Match[str]]:
    out = []
    for m in _LETTER_RUN.finditer(text):
        if any(d["start"] - NEAR <= m.end() and m.start() <= d["end"] + NEAR for d in diffs):
            out.append(m)
    return out


def _rewrite(text: str, runs: list[re.Match[str]], fn: Any) -> str:
    parts, last = [], 0
    for m in runs:
        before, after = text[last:m.start()], text[m.end():]
        parts.append(before)
        parts.append(fn(m.group(0), before[-1:] if before else "", after[:1]))
        last = m.end()
    parts.append(text[last:])
    return "".join(parts)


def text_variants(text: str, diffs: list[dict[str, Any]]) -> list[tuple[str, str]]:
    """按顺序返回可以试的写法 [(名称, 文本)]，都与原文不同；差异不在字母串附近时为空。"""
    runs = _runs_near(text, diffs)
    if not runs:
        return []

    def space(run: str, prev: str, nxt: str) -> str:
        return (" " if _CJK.match(prev) else "") + run + (" " if _CJK.match(nxt) else "")

    def hyphen(run: str, _prev: str, _nxt: str) -> str:
        return run.replace(" ", "-")

    def pause(run: str, prev: str, _nxt: str) -> str:
        return ("，" if _CJK.match(prev) else "") + run

    out: list[tuple[str, str]] = []
    for name, fn in (("space", space), ("hyphen", hyphen), ("pause", pause)):
        v = _rewrite(text, runs, fn)
        if v != text and v not in (x for _, x in out):
            out.append((name, v))
    return out


def next_attempt(text: str, history: list[dict[str, Any] | None], n: int) -> tuple[str, str | None]:
    """第 n 次重试（从 1 起）用的 (文本, 写法名称)。第 1 次只换种子；之后差异在字母串附近就依次换写法，
    没有可换的写法就继续只换种子。history 是此前各次的质检结果，差异位置都相对原文，合在一起看。"""
    if n <= 1:
        return text, None
    diffs = [d for qc in history for d in real_diffs(qc)]
    variants = text_variants(text, diffs)
    if n - 2 < len(variants):
        name, v = variants[n - 2]
        return v, name
    return text, None


def advice(text: str, qc: dict[str, Any] | None) -> list[str]:
    """重试用完仍不通过时，按差异给人工的改法建议。"""
    diffs = real_diffs(qc)
    tips: list[str] = []
    near_letters = bool(_runs_near(text, diffs))
    for d in diffs:
        exp, heard = d.get("expected", ""), d.get("heard", "")
        if near_letters and _LETTER_RUN.search(text[max(0, d["start"] - NEAR):d["end"] + NEAR]):
            continue
        if d["type"] == "changed" and _CJK.search(exp):
            tips.append(f"「{exp}」读成了「{heard}」：生僻字用 readings 换同音常用字（谵妄 → 沾旺）；"
                        "多音字可以锁定读音；都不是就试听确认是否 ASR 听错")
        elif d["type"] == "missing":
            tips.append(f"漏读「{exp}」：试听确认后，可改写原文或在前面断句")
        elif d["type"] == "extra":
            tips.append(f"多读了「{heard}」：换种子未能消除，试听后考虑改写或拆成两段")
    if near_letters:
        tips.append("字母缩写附近读错（吞字、重复）：换空格、连字符、停顿都没解决，可在原文加一个字隔开"
                    "（送进ICU → 送进了ICU），或用词典把缩写写成连字符读法")
    return list(dict.fromkeys(tips))
