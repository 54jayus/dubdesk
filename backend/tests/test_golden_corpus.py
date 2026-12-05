"""文本规范化回归集。

- tests/data/golden_public.tsv：公开回归集，自编例句，随仓库提供。
- tests/data/golden_local*.tsv：本地回归集（不入库，存在时自动加入）。可放自己真实文稿中含数字、符号、
  字母的片段，期望读法人工审核后写入，用来防止规则改动影响已校对过的读法。

文件格式：每行「原文<TAB>期望读法」，# 开头为注释。
规则改动导致这里失败时，先确认新读法确实更好，再逐条更新对应行的期望值，不要整体重新生成覆盖。
"""

from pathlib import Path

import pytest

from app.services.text.normalizer import normalize

DATA = Path(__file__).parent / "data"
FILES = [DATA / "golden_public.tsv", *sorted(DATA.glob("golden_local*.tsv"))]


def _cases():
    for path in FILES:
        for line in path.read_text(encoding="utf-8").splitlines():
            if line and not line.startswith("#"):
                src, expected = line.split("\t")
                yield pytest.param(src, expected, id=f"{path.stem}:{src[:30]}")


@pytest.mark.parametrize(("src", "expected"), list(_cases()))
def test_golden(src, expected):
    assert normalize(src).text == expected
