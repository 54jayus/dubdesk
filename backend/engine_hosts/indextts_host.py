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


def _qwen_emotion():
    """文字描述情绪用的 Qwen 小模型：第一次用到时才加载，只做讲课的人不必多占显存。"""
    if getattr(_tts, "qwen_emo", None) is None:
        from indextts.infer_v2_5 import QwenEmotion

        _tts.qwen_emo = QwenEmotion(os.path.join(_tts.model_dir, _tts.cfg.qwen_emo_path))
    return _tts.qwen_emo


def emotion_kwargs(req: dict) -> tuple[dict, list[float] | None]:
    """返回 (传给 infer 的情绪参数, 实际生效的情绪向量)。

    向量和文字描述都先算成向量再交给 infer：与官方界面一致（向量先 normalize_emo_vec），
    文字描述由 Qwen 情绪模型给出向量；infer 会按 emo_alpha 缩放向量，这里返回缩放后的结果给人看。
    """
    alpha = max(0.0, min(1.0, float(req.get("emo_alpha", 0.8))))
    if req.get("emo_audio"):
        return {"emo_audio_prompt": req["emo_audio"], "emo_alpha": alpha}, None
    vec = None
    if req.get("emo_vector"):
        vec = _tts.normalize_emo_vec([float(x) for x in req["emo_vector"]], apply_bias=True)
    elif req.get("emo_text"):
        vec = [float(x) for x in _qwen_emotion().inference(req["emo_text"]).values()]
    if vec is None:
        return {}, None
    return {"emo_vector": vec, "emo_alpha": alpha}, [round(v * alpha, 4) for v in vec]


def synthesize(req: dict) -> dict:
    import torch

    seed = int(req.get("seed", 0))
    torch.manual_seed(seed)
    kwargs, used = emotion_kwargs(req)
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
    return {"elapsed": round(time.perf_counter() - t0, 3), "emo_vector": used}


def main() -> None:
    global _model_dir
    ap = argparse.ArgumentParser()
    ap.add_argument("--model-dir", required=True, type=Path)
    args = ap.parse_args()
    _model_dir = args.model_dir.resolve()
    serve(load, {"synthesize": synthesize})


if __name__ == "__main__":
    main()
