"""阶段 0 模型评测脚本。

每个候选模型在自己的独立环境中运行本脚本。模型接入写在 scripts/eval/backends/<model>.py，
需提供 load(args) 和 synthesize(text, ref_wav, ref_text, out_path)。

用法（以 IndexTTS 为例，在 IndexTTS 的环境中运行）：
    uv run --project D:/tts-models/index-tts python scripts/eval/run_eval.py \
        --model indextts --ref <参考音频.wav> --ref-text "逐字稿" --variant all

--variant：
    raw      原文直接送入模型（使用模型自带的文本规范化）
    norm     先用项目规则规范化
    pinyin   规范化 + 按发音词典加拼音标注（仅支持拼音标注的模型）
    all      三种都跑，便于对比
"""

from __future__ import annotations

import argparse
import csv
import importlib
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parent))


def load_texts(path: Path) -> list[str]:
    lines = [ln.strip() for ln in path.read_text(encoding="utf-8").splitlines()]
    return [ln for ln in lines if ln and not ln.startswith("#")]


def load_dictionary(path: Path | None):
    """读音词典：网页「发音词典」导出的 JSON；不给则只做规范化、不标注拼音。"""
    from app.services.text.pronunciation import PronunciationDict, normalize_pinyin

    items = json.loads(path.read_text(encoding="utf-8")) if path else []
    return PronunciationDict({i["word"]: normalize_pinyin(i["pinyin"]) for i in items if i.get("pinyin")})


def prepare(text: str, variant: str, backend, dictionary) -> str:
    if variant == "raw":
        return text
    from app.services.text.normalizer import normalize

    out = normalize(text).text
    if variant == "pinyin":
        out = backend.apply_pronunciations(out, dictionary.find(out))
    return out


def gpu_memory_mb() -> float | None:
    try:
        import torch

        if torch.cuda.is_available():
            return round(torch.cuda.max_memory_allocated() / 1024**2)
    except ImportError:
        pass
    return None


def audio_seconds(path: Path) -> float:
    import soundfile as sf

    info = sf.info(str(path))
    return info.frames / info.samplerate


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True, help="scripts/eval/backends 下的模块名")
    ap.add_argument("--ref", type=Path, help="参考音频；不填则使用模型自带示例")
    ap.add_argument("--ref-text", default="")
    ap.add_argument("--texts", type=Path, default=ROOT / "scripts" / "eval" / "texts.txt")
    ap.add_argument("--variant", default="all", choices=["raw", "norm", "pinyin", "all"])
    ap.add_argument("--out", type=Path, default=ROOT / "storage" / "eval" / "out")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--dict", type=Path, help="发音词典 JSON（网页「发音词典」导出）")
    args, extra = ap.parse_known_args()
    # 模型加载时可能切换工作目录，先把路径都转成绝对路径
    args.ref = args.ref.resolve() if args.ref else None
    args.texts, args.out = args.texts.resolve(), args.out.resolve()

    backend = importlib.import_module(f"backends.{args.model}")
    t0 = time.perf_counter()
    backend.load(extra)
    load_s = time.perf_counter() - t0
    print(f"模型加载耗时 {load_s:.1f} 秒")

    ref = args.ref or backend.default_reference()
    texts = load_texts(args.texts)
    if args.limit:
        texts = texts[: args.limit]
    variants = ["raw", "norm", "pinyin"] if args.variant == "all" else [args.variant]
    if "pinyin" in variants and not getattr(backend, "SUPPORTS_PINYIN", False):
        variants.remove("pinyin")
    dictionary = load_dictionary(args.dict)

    out_dir = args.out / args.model
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = []
    for variant in variants:
        prepared = [prepare(t, variant, backend, dictionary) for t in texts]
        for i, (src, text) in enumerate(zip(texts, prepared, strict=True), 1):
            out =out_dir / f"{i:02d}_{variant}.wav"
            t1 = time.perf_counter()
            backend.synthesize(text, ref, args.ref_text, out)
            elapsed = time.perf_counter() - t1
            dur = audio_seconds(out)
            rows.append({
                "idx": i, "variant": variant, "source": src, "input": text,
                "seconds": f"{dur:.2f}", "elapsed": f"{elapsed:.2f}",
                "rtf": f"{elapsed / dur:.3f}" if dur else "", "peak_vram_mb": gpu_memory_mb() or "",
            })
            print(f"[{variant} {i:02d}] RTF={rows[-1]['rtf']} {dur:.1f}s  {text}")

    with (out_dir / "report.csv").open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    rtfs = [float(r["rtf"]) for r in rows if r["rtf"]]
    print(f"模型加载 {load_s:.1f}s；平均 RTF {sum(rtfs) / len(rtfs):.3f}；显存峰值 {gpu_memory_mb()} MB")
    print(f"结果已写入 {out_dir}")


if __name__ == "__main__":
    main()
