"""IndexTTS-2.5 评测接入。需在 IndexTTS 的独立环境中运行。

模型目录由环境变量 INDEXTTS_DIR 指定，默认 D:/tts-models/index-tts。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

SUPPORTS_PINYIN = True

MODEL_DIR = Path(os.environ.get("INDEXTTS_DIR", "D:/tts-models/index-tts"))
_tts = None


def load(_extra: list[str]) -> None:
    global _tts
    sys.path.insert(0, str(MODEL_DIR))
    os.chdir(MODEL_DIR)  # 模型内部有相对路径
    from indextts.infer_v2_5 import IndexTTS2

    _tts = IndexTTS2(
        cfg_path=str(MODEL_DIR / "checkpoints" / "config.yaml"),
        model_dir=str(MODEL_DIR / "checkpoints"),
        use_bf16=True,
    )


def default_reference() -> Path:
    sys.path.insert(0, str(MODEL_DIR))
    from indextts.utils.examples_downloader import download_test_sample

    return Path(download_test_sample())


def apply_pronunciations(text: str, matches) -> str:
    """按字标注：<重|CHONG2>。「一」「不」保留原字（变调）。

    服务端（backend/app/engines/indextts.py）还会跳过单音字；评测环境没有 pypinyin，这里只做简化版。
    """
    out: list[str] = []
    pos = 0
    for m in matches:
        out.append(text[pos:m.start])
        syllables = m.pinyin.upper().replace("Ü", "V").split()
        chars = list(m.word)
        if len(chars) == len(syllables):
            out.extend(c if c in "一不" else f"<{c}|{s}>" for c, s in zip(chars, syllables, strict=True))
        else:
            out.append(m.word)
        pos = m.end
    out.append(text[pos:])
    return "".join(out)


def synthesize(text: str, ref_wav: Path, ref_text: str, out_path: Path) -> None:
    assert _tts is not None, "模型未加载"
    _tts.infer(
        spk_audio_prompt=str(ref_wav),
        text=text,
        output_path=str(out_path),
        lang="ZH",
        verbose=False,
    )
