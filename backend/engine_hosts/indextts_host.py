"""IndexTTS-2.5 宿主进程。用 IndexTTS 自己的环境运行：

    <INDEXTTS_DIR>/.venv/Scripts/python.exe backend/engine_hosts/indextts_host.py --model-dir <INDEXTTS_DIR>
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from protocol import serve  # noqa: E402

EMOTION_ORDER = ["happy", "angry", "sad", "afraid", "disgusted", "melancholic", "surprised", "calm"]

_tts = None
_model_dir: Path


def load() -> dict:
    global _tts
    sys.path.insert(0, str(_model_dir))
    os.chdir(_model_dir)  # 模型内部使用相对路径
    import torch
    from indextts.infer_v2_5 import IndexTTS2

    t0 = time.perf_counter()
    _tts = IndexTTS2(
        cfg_path=str(_model_dir / "checkpoints" / "config.yaml"),
        model_dir=str(_model_dir / "checkpoints"),
        use_bf16=True,
    )
    return {
        "load_seconds": round(time.perf_counter() - t0, 1),
        "torch": torch.__version__,
        "device": getattr(_tts, "device", ""),
    }


def synthesize(req: dict) -> dict:
    import torch

    seed = int(req.get("seed", 0))
    torch.manual_seed(seed)
    emo_vector = req.get("emo_vector")
    kwargs = {}
    if req.get("emo_audio"):
        kwargs["emo_audio_prompt"] = req["emo_audio"]
        kwargs["emo_alpha"] = float(req.get("emo_alpha", 0.8))
    elif emo_vector:
        kwargs["emo_vector"] = [float(x) for x in emo_vector]
    t0 = time.perf_counter()
    _tts.infer(
        spk_audio_prompt=req["spk_audio"],
        text=req["text"],
        output_path=req["out"],
        lang=req.get("lang", "ZH"),
        duration_factor=float(req.get("duration_factor", 1.0)),
        verbose=False,
        **kwargs,
    )
    return {"elapsed": round(time.perf_counter() - t0, 3)}


def main() -> None:
    global _model_dir
    ap = argparse.ArgumentParser()
    ap.add_argument("--model-dir", required=True, type=Path)
    args = ap.parse_args()
    _model_dir = args.model_dir.resolve()
    serve(load, {"synthesize": synthesize})


if __name__ == "__main__":
    main()
