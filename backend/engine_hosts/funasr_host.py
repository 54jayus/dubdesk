"""FunASR 语音识别宿主进程，用于合成结果的回检。用 ASR 自己的环境运行：

    <ASR_DIR>/.venv/Scripts/python.exe backend/engine_hosts/funasr_host.py --device cpu

模型：Paraformer-zh（https://github.com/modelscope/FunASR，MIT），首次运行自动下载。
只做识别，不加标点模型：比对时会去掉标点。识别结果带每个词的起止时间（毫秒），用于字幕对齐。
说话人相似度（embed）用 CAM++（iic/speech_campplus_sv_zh-cn_16k-common，Apache-2.0），第一次调用时才加载（首次会下载约 28 MB）。
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from protocol import serve  # noqa: E402

_model = None
_spk_model = None
_device = "cpu"


def load() -> dict:
    global _model
    import funasr
    from funasr import AutoModel

    t0 = time.perf_counter()
    _model = AutoModel(model="paraformer-zh", device=_device, disable_update=True, disable_pbar=True)
    return {"load_seconds": round(time.perf_counter() - t0, 1), "funasr": funasr.__version__, "device": _device}


def transcribe(req: dict) -> dict:
    t0 = time.perf_counter()
    res = _model.generate(input=req["audio"])
    text = res[0]["text"] if res else ""
    # 每个词一个 [起, 止]（毫秒），词与 text 里空格分开的词一一对应（如「我 爸 ICU」）
    stamps = res[0].get("timestamp") or [] if res else []
    return {"text": text, "timestamp": [[int(a), int(b)] for a, b in stamps],
            "elapsed": round(time.perf_counter() - t0, 3)}


def embed(req: dict) -> dict:
    """说话人向量（192 维），用来和参考录音比相似度。"""
    global _spk_model
    from funasr import AutoModel

    t0 = time.perf_counter()
    if _spk_model is None:
        _spk_model = AutoModel(model="cam++", device=_device, disable_update=True, disable_pbar=True)
    res = _spk_model.generate(input=req["audio"])
    vec = res[0]["spk_embedding"]
    vec = vec.detach().cpu().numpy().reshape(-1) if hasattr(vec, "detach") else vec
    return {"embedding": [round(float(v), 6) for v in vec], "elapsed": round(time.perf_counter() - t0, 3)}


def main() -> None:
    global _device
    ap = argparse.ArgumentParser()
    ap.add_argument("--device", default="cpu")
    _device = ap.parse_args().device
    serve(load, {"transcribe": transcribe, "embed": embed})


if __name__ == "__main__":
    main()
