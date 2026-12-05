"""FunASR 语音识别宿主进程，用于合成结果的回检。用 ASR 自己的环境运行：

    <ASR_DIR>/.venv/Scripts/python.exe backend/engine_hosts/funasr_host.py --device cpu

模型：Paraformer-zh（https://github.com/modelscope/FunASR，MIT），首次运行自动下载。
只做识别，不加标点模型：比对时会去掉标点。
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from protocol import serve  # noqa: E402

_model = None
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
    return {"text": text, "elapsed": round(time.perf_counter() - t0, 3)}


def main() -> None:
    global _device
    ap = argparse.ArgumentParser()
    ap.add_argument("--device", default="cpu")
    _device = ap.parse_args().device
    serve(load, {"transcribe": transcribe})


if __name__ == "__main__":
    main()
