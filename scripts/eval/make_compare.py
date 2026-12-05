"""根据 report.csv 生成试听对比页 compare.html（每句一行，三种输入并排）。

用法：python scripts/eval/make_compare.py indextts [输出根目录] [参考音频]
输出目录下若有 NN_orig.wav（同一句的真人原声），会多出「原声」一列。
"""

from __future__ import annotations

import csv
import html
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LABELS = {"raw": "原文（模型自带规范化）", "norm": "项目规则规范化", "pinyin": "规范化 + 词典拼音"}
STYLE = (
    'body{font-family:-apple-system,"PingFang SC","Microsoft YaHei",sans-serif;max-width:1100px;margin:24px auto;'
    "padding:0 16px;color:#222;background:#f6f5f1}h1{font-size:20px}.n{color:#666;font-size:13px}"
    "table{border-collapse:collapse;width:100%;background:#fff}td,th{border-bottom:1px solid #ddd;padding:8px;"
    "vertical-align:top;font-size:13px;text-align:left}th{color:#666;font-weight:500}audio{height:30px;width:220px}"
    ".in{color:#2f5d50;font-size:12px;word-break:break-all}"
)


def main() -> None:
    model = sys.argv[1] if len(sys.argv) > 1 else "indextts"
    base = Path(sys.argv[2]) if len(sys.argv) > 2 else ROOT / "storage" / "eval" / "out"
    ref = Path(sys.argv[3]) if len(sys.argv) > 3 else None
    d = base / model
    rows = list(csv.DictReader((d / "report.csv").open(encoding="utf-8-sig")))
    by: dict[int, dict[str, dict[str, str]]] = {}
    for r in rows:
        by.setdefault(int(r["idx"]), {})[r["variant"]] = r
    out = [
        f'<!DOCTYPE html><html lang="zh-CN"><meta charset="utf-8"><title>{model} 试听对比</title><style>{STYLE}</style>',
        f"<h1>{model} 试听对比</h1>",
        (
            '<p class="n">每句三种输入：原文直接送模型 / 先用项目规则规范化 / 再加词典拼音标注。'
            "重点听公式读法、多音字、长句是否吞字或重复。</p>"
        ),
    ]
    if ref:
        rel = Path(os.path.relpath(ref, d)).as_posix()
        out.append(f'<p class="n">参考音频：{html.escape(ref.name)} <audio controls preload="none" src="{rel}"></audio></p>')
    has_orig = any((d / f"{i:02d}_orig.wav").exists() for i in by)
    heads = (["原声"] if has_orig else []) + list(LABELS.values())
    out.append("<table><tr><th>#</th><th>原句</th>" + "".join(f"<th>{h}</th>" for h in heads) + "</tr>")
    for i in sorted(by):
        first = next(iter(by[i].values()))
        cells = []
        if has_orig:
            orig = d / f"{i:02d}_orig.wav"
            cells.append(f'<td><audio controls preload="none" src="{orig.name}"></audio></td>' if orig.exists() else "<td></td>")
        for v in LABELS:
            r = by[i].get(v)
            if r is None:
                cells.append("<td></td>")
                continue
            cells.append(
                f'<td><audio controls preload="none" src="{i:02d}_{v}.wav"></audio>'
                f'<div class="in">{html.escape(r["input"])}</div>'
                f'<div class="n">{r["seconds"]}s · RTF {r["rtf"]}</div></td>'
            )
        out.append(f"<tr><td>{i}</td><td>{html.escape(first['source'])}</td>{''.join(cells)}</tr>")
    out.append("</table></html>")
    (d / "compare.html").write_text("\n".join(out), encoding="utf-8")
    print(d / "compare.html")


if __name__ == "__main__":
    main()
