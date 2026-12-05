"""忠实度校验：检查 LLM 处理后的文本没有丢失或篡改原文内容。"""

from __future__ import annotations

import re
from collections import Counter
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


def check(original: str, processed_segments: list[str], mode: str) -> list[str]:
    """返回问题列表；空列表表示通过。"""
    problems: list[str] = []
    joined = "".join(processed_segments)

    orig_tokens = math_tokens(original)
    new_tokens = math_tokens(joined)
    missing = orig_tokens - new_tokens
    added = new_tokens - orig_tokens
    if missing:
        problems.append("缺少原文中的数字/符号：" + " ".join(sorted(missing.elements())))
    if added:
        problems.append("出现原文没有的数字/符号：" + " ".join(sorted(added.elements())))

    a, b = strip_punct(original), strip_punct(joined)
    if mode == "conservative":
        if a != b:
            problems.append("保守模式下正文被改动（除标点外应逐字保留）")
    else:
        ratio = SequenceMatcher(None, a, b, autojunk=False).ratio()
        if ratio < 0.6:
            problems.append(f"改写幅度过大（相似度 {ratio:.0%}），请核对是否遗漏内容")
    return problems


def segment_diff(original: str, processed: str) -> bool:
    """单段是否与原文（去标点后）不同。"""
    return strip_punct(original) != strip_punct(processed)
