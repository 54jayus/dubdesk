"""发送到云端前的脱敏：把手机号、身份证号、邮箱替换为占位符，返回后还原。"""

from __future__ import annotations

import re

_PATTERNS = [
    ("身份证", re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)")),
    ("手机号", re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")),
    ("邮箱", re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")),
]


def mask(text: str) -> tuple[str, dict[str, str]]:
    mapping: dict[str, str] = {}
    counter = 0

    def sub(kind: str):
        def inner(m: re.Match[str]) -> str:
            nonlocal counter
            counter += 1
            key = f"【{kind}{counter}】"
            mapping[key] = m.group(0)
            return key

        return inner

    for kind, pat in _PATTERNS:
        text = pat.sub(sub(kind), text)
    return text, mapping


def unmask(text: str, mapping: dict[str, str]) -> str:
    for key, value in mapping.items():
        text = text.replace(key, value)
    return text
