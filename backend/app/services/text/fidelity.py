"""忠实度校验：检查 LLM 处理后的文本没有丢失或篡改原文内容。"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable
from difflib import SequenceMatcher

# 数字、字母变量、数学符号——这些在任何模式下都必须原样保留
_TOKEN_RE = re.compile(
    r"\d+(?:[.,]\d+)*%?|[A-Za-z]+|[+\-−×÷=≠≈≤≥<>±√π²³^/%°℃∠△⊥∥]"
)
_STRIP_RE = re.compile(r"[\s　，。！？、；：,.!?;:“”‘’\"'（）()《》【】\[\]…—\-~～·]")


def math_tokens(text: str) -> Counter[str]:
    return Counter(t.replace("−", "-") for t in _TOKEN_RE.findall(text))


def strip_punct(text: str) -> str:
    return _STRIP_RE.sub("", text)


def _optional_spans(a: str, optional: Iterable[str]) -> set[int]:
    """可省略的内容（讲稿里单独成行的标题）在去标点原文 a 中占的位置，按出现顺序逐个定位。"""
    covered: set[int] = set()
    pos = 0
    for item in optional:
        key = strip_punct(item)
        if not key:
            continue
        i = a.find(key, pos)
        if i < 0:
            i = a.find(key)
        if i < 0:
            continue
        covered.update(range(i, i + len(key)))
        pos = i + len(key)
    return covered


def _real_changes(a: str, b: str, covered: set[int]):
    """a→b 的差异，去掉「只删了可省略内容」的部分。"""
    for op in SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        tag, i1, i2, _j1, _j2 = op
        if tag == "equal":
            continue
        if tag == "delete" and covered.issuperset(range(i1, i2)):
            continue
        yield op


def check(original: str, processed_segments: list[str], mode: str, optional: Iterable[str] = ()) -> list[str]:
    """返回问题列表；空列表表示通过。optional：可以省略的原文（单独成行的标题），省略不算缺失。"""
    problems: list[str] = []
    joined = "".join(processed_segments)
    optional = list(optional)

    orig_tokens = math_tokens(original)
    new_tokens = math_tokens(joined)
    optional_tokens = math_tokens("".join(optional))
    missing = orig_tokens - new_tokens - optional_tokens
    added = new_tokens - orig_tokens
    if missing:
        problems.append("缺少原文中的数字/符号：" + " ".join(sorted(missing.elements())))
    if added:
        problems.append("出现原文没有的数字/符号：" + " ".join(sorted(added.elements())))

    a, b = strip_punct(original), strip_punct(joined)
    if mode == "conservative":
        if a != b and next(_real_changes(a, b, _optional_spans(a, optional)), None):
            problems.append("保守模式下正文被改动（除标点外应逐字保留）")
    else:
        ratio = SequenceMatcher(None, a, b, autojunk=False).ratio()
        if optional:
            covered = _optional_spans(a, optional)
            without = "".join(c for i, c in enumerate(a) if i not in covered)
            ratio = max(ratio, SequenceMatcher(None, without, b, autojunk=False).ratio())
        if ratio < 0.6:
            problems.append(f"改写幅度过大（相似度 {ratio:.0%}），请核对是否遗漏内容")
    return problems


def segment_diff(original: str, processed: str) -> bool:
    """单段是否与原文（去标点后）不同。"""
    return strip_punct(original) != strip_punct(processed)


def describe_differences(
    original: str, processed: str, limit: int = 3, context: int = 8, optional: Iterable[str] = ()
) -> list[str]:
    """去标点后逐字对比，列出前几处差异（带上下文），帮助定位改动。省略可省略的标题不算差异。"""
    a, b = strip_punct(original), strip_punct(processed)
    out: list[str] = []
    covered = _optional_spans(a, optional)
    for tag, i1, i2, j1, j2 in _real_changes(a, b, covered):
        before = a[max(0, i1 - context):i1]
        after = a[i2:i2 + context]
        old, new = a[i1:i2], b[j1:j2]
        if tag == "delete":  # 缺少的部分里可省略的标题不算，只列真正缺的
            old = "".join(a[i] for i in range(i1, i2) if i not in covered)
        if tag == "delete":
            out.append(f"…{before}【缺少：{old}】{after}…")
        elif tag == "insert":
            out.append(f"…{before}【多出：{new}】{after}…")
        else:
            out.append(f"…{before}【原文：{old} → 现在：{new}】{after}…")
        if len(out) >= limit:
            break
    return out
