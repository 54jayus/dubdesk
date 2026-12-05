"""测试用宿主进程：模拟模型日志刷屏、加载与合成。"""

from __future__ import annotations

import sys
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine_hosts"))
from protocol import serve  # noqa: E402


def load() -> dict:
    print("一些模型日志会打印到 stdout，不能干扰协议")
    if "--fail" in sys.argv:
        raise RuntimeError("权重缺失")
    return {"device": "fake"}


def synthesize(req: dict) -> dict:
    print("合成中……", req["text"])
    if req["text"] == "boom":
        raise ValueError("模拟推理失败")
    with wave.open(req["out"], "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\x00\x10" * 16000)
    return {"elapsed": 0.01}


serve(load, {"synthesize": synthesize})
