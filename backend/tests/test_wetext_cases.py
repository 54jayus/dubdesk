"""WeTextProcessing 公开测试用例（tests/data/wetext/，取自 wenet-e2e/WeTextProcessing@03dd854，Apache-2.0）。

通用写法的回归测试。KNOWN_DIFF 是有意与 WeTextProcessing 不同的约定，附原因。
"""

from pathlib import Path

import pytest

from app.services.text.normalizer import normalize

DATA = Path(__file__).parent / "data" / "wetext"

KNOWN_DIFF = {
    # 月-年、月-日缩写在课堂文本里与小数、范围、分数无法区分，不按日期读
    "08-2008", "08/2008", "08.2008", "08-08", "08/08", "08.08",
    # 项目约定 km 读「千米」、速度按书写顺序读
    "10km/h",
}


def _cases():
    for f in sorted(DATA.glob("*.txt")):
        for line in f.read_text(encoding="utf-8").splitlines():
            if "=>" in line:
                src, expected = (x.strip() for x in line.split("=>", 1))
                yield pytest.param(src, expected, id=f"{f.stem}:{src}")


@pytest.mark.parametrize(("src", "expected"), list(_cases()))
def test_wetext_case(src, expected):
    if src in KNOWN_DIFF:
        pytest.skip("有意不同的约定")
    assert normalize(src).text == expected
