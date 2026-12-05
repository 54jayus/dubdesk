"""从 CPP 多音字数据集生成多音字提示表 config/text_rules/polyphones.tsv。

CPP（Chinese Polyphones with Pinyin）来自 g2pM 项目，Apache-2.0：
https://github.com/kakaobrain/g2pM/tree/master/data
每个多音字约 200 句人工标注例句。这里只保留「第二常见读音至少占 5%」的字，
即两种读音都常见、模型容易读错的字；只有极少见异读的字（如「的」「会」）不提示。

用法：
    python scripts/build_polyphones.py <CPP data 目录>
"""

from __future__ import annotations

import collections
import sys
from pathlib import Path

MIN_SAMPLES = 20
MIN_SECOND_SHARE = 0.05
OUT = Path(__file__).resolve().parents[1] / "config" / "text_rules" / "polyphones.tsv"


def main(data_dir: Path) -> None:
    dist: dict[str, collections.Counter[str]] = collections.defaultdict(collections.Counter)
    for split in ("train", "dev", "test"):
        sents = (data_dir / f"{split}.sent").read_text(encoding="utf-8").splitlines()
        labels = (data_dir / f"{split}.lb").read_text(encoding="utf-8").splitlines()
        for sent, label in zip(sents, labels, strict=True):
            i = sent.index("\u2581")  # 目标字前后各有一个 ▁
            dist[sent[i + 1]][label.strip().replace("u:", "v")] += 1

    rows = []
    for ch, counter in dist.items():
        total = sum(counter.values())
        top = counter.most_common()
        if total >= MIN_SAMPLES and len(top) > 1 and top[1][1] / total >= MIN_SECOND_SHARE:
            readings = " ".join(f"{p}:{n / total:.0%}" for p, n in top if n / total >= 0.01)
            rows.append((ch, readings))
    rows.sort(key=lambda r: r[0])
    header = (
        "# 多音字提示表：两种以上读音都常见的字。由 scripts/build_polyphones.py 生成，不要手改。\n"
        "# 来源：CPP 数据集（g2pM，Apache-2.0，Copyright Kakao Brain，https://github.com/kakaobrain/g2pM）。本文件是派生数据：各读音在标注例句中的占比，不含原始例句。见 THIRD_PARTY_NOTICES.md。\n"
        f"# 条件：例句不少于 {MIN_SAMPLES} 句，第二常见读音不少于 {MIN_SECOND_SHARE:.0%}。\n"
        "字\t读音分布\n"
    )
    OUT.write_text(header + "".join(f"{c}\t{r}\n" for c, r in rows), encoding="utf-8")
    print(f"写入 {OUT}（{len(rows)} 字）")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
