"""通用写法（日期、时间、金额、电话、IP、编号）交给 wetext 处理。

wetext 是 WeTextProcessing（https://github.com/wenet-e2e/WeTextProcessing，Apache-2.0）的轻量运行时，
IndexTTS 自带的文本规范化也用它。它对这些通用写法很成熟，但处理公式、电学单位、型号不对，
且会把孤立的小数误判成日期，所以只把识别出的片段交给它，其余由项目规则处理。
"""

from __future__ import annotations

import logging
import re
from functools import lru_cache

log = logging.getLogger(__name__)

_PATTERNS = [
    # 日期：2008-08-08、2008/8/8、2008.08.08、2008-08、08-08-2008
    r"(?<![\d.])\d{4}[-/.](?:0?[1-9]|1[0-2])(?:[-/.](?:0?[1-9]|[12]\d|3[01]))?(?![\d.])",
    r"(?<![\d.])(?:0?[1-9]|[12]\d|3[01])[-/.](?:0?[1-9]|1[0-2])[-/.]\d{4}(?![\d.])",
    # 时间：10:30、13:10:36、1:02:36 am
    r"(?<![\d:])(?:[01]?\d|2[0-4])[:：][0-5]\d(?:[:：][0-5]\d)?(?:\s?[ap]m)?(?![\d:])",
    # 金额
    r"[￥¥$€£]\s?\d+(?:\.\d+)?",
    r"(?<![A-Za-z])(?:CNY|RMB|USD|EUR)\s?\d+(?:\.\d+)?",
    # 电话：固话、手机
    r"(?<!\d)0\d{2,3}-\d{7,8}(?!\d)",
    r"(?<!\d)1[3-9]\d{9}(?!\d)",
    # IP 地址
    r"(?<![\d.])\d{1,3}(?:\.\d{1,3}){3}(?![\d.])",
    # 特服号码：120急救 → 幺二零急救
    r"(?<!\d)1[12]\d(?=急救|报警|火警|求助|热线)",
    # 编号类：尾号 1702、学号是 2023001
    r"(?:尾号|号码|编号|学号|工号|房间号|车牌号)(?:是|为)?\s?\d+",
]
_ENTITY_RE = re.compile("|".join(f"(?:{p})" for p in _PATTERNS))


@lru_cache(maxsize=1)
def _normalizer():
    try:
        from wetext import Normalizer
    except ImportError:  # 未安装时退回项目规则
        log.warning("未安装 wetext，日期、时间、金额等通用写法改用项目规则处理")
        return None
    return Normalizer(lang="zh", operator="tn", remove_erhua=False)


def convert(s: str) -> str:
    n = _normalizer()
    if n is None:
        return s
    return _ENTITY_RE.sub(lambda m: n.normalize(m.group(0)), s)
