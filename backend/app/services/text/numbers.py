"""阿拉伯数字 → 中文读法。"""

from __future__ import annotations

import re

DIGITS = "零一二三四五六七八九"
_SMALL_UNITS = ["", "十", "百", "千"]
_BIG_UNITS = ["", "万", "亿", "万亿"]


def _section(n: int) -> str:
    """0 < n < 10000"""
    out = ""
    zero = False
    for pos in (3, 2, 1, 0):
        d = n // 10**pos % 10
        if d == 0:
            if out:
                zero = True
            continue
        if zero:
            out += "零"
            zero = False
        out += DIGITS[d] + _SMALL_UNITS[pos]
    return out


def int_to_cn(n: int) -> str:
    if n == 0:
        return "零"
    if n < 0:
        return "负" + int_to_cn(-n)
    groups: list[int] = []
    while n:
        groups.append(n % 10000)
        n //= 10000
    if len(groups) > len(_BIG_UNITS):
        return digits_to_cn(str(sum(g * 10000**i for i, g in enumerate(groups))))
    out = ""
    need_zero = False
    for i in reversed(range(len(groups))):
        g = groups[i]
        if g == 0:
            if out:
                need_zero = True
            continue
        if out and (need_zero or g < 1000):
            out += "零"
        out += _section(g) + _BIG_UNITS[i]
        need_zero = False
    if out.startswith("一十"):
        out = out[1:]
    return out


def digits_to_cn(s: str) -> str:
    """逐位读：2024 → 二零二四。"""
    return "".join(DIGITS[int(c)] if c.isdigit() else c for c in s)


def number_to_cn(int_part: str, frac_part: str | None = None) -> str:
    """读一个非负数，int_part 为数字串，frac_part 为小数部分数字串。"""
    if len(int_part) > 1 and int_part.startswith("0"):
        head = digits_to_cn(int_part)
    elif len(int_part) > 16:
        head = digits_to_cn(int_part)
    else:
        head = int_to_cn(int(int_part))
        # 整百、整千、整万读「两」：200 → 两百、2000 → 两千；带零头仍读「二」：220 → 二百二十
        if re.fullmatch(r"2(?:00|000|0000|00000000)", int_part) and not frac_part:
            head = "两" + head[1:]
    if frac_part:
        return head + "点" + digits_to_cn(frac_part)
    return head
