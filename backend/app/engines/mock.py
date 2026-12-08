"""开发与测试用的模拟引擎：不需要 GPU，按字生成可区分的提示音。

用途：前后端联调、自动化测试、在没有真实模型时演示完整流程。
"""

from __future__ import annotations

import numpy as np

from app.engines.base import EngineCapabilities, SynthesisRequest, SynthesisResult, TTSEngine, emo_weight

_PUNCT_PAUSE = {
    "，": 0.18, ",": 0.18, "、": 0.12, "：": 0.18, ":": 0.18, "；": 0.25, ";": 0.25,
    "。": 0.3, "！": 0.3, "!": 0.3, "？": 0.3, "?": 0.3, " ": 0.05,
}


class MockEngine(TTSEngine):
    id = "mock"
    name = "模拟引擎"
    version = "1"
    description = "生成提示音代替语音，用于联调和测试，不需要 GPU。"

    SR = 24000

    def capabilities(self) -> EngineCapabilities:
        return EngineCapabilities(
            emotion_control="reference",
            emo_modes=("style", "vector", "text"),
            speed_control=True,
            pinyin_input=False,
            requires_reference=False,
            sample_rate=self.SR,
            max_chars=300,
        )

    def synthesize(self, req: SynthesisRequest) -> SynthesisResult:
        rng = np.random.default_rng(req.seed)
        syllable = 0.2 / max(req.speed, 0.1)
        base = 180.0 if req.style != "emphasis" else 240.0
        chunks: list[np.ndarray] = []
        for ch in req.text:
            if ch in _PUNCT_PAUSE:
                chunks.append(np.zeros(int(self.SR * _PUNCT_PAUSE[ch] / req.speed), np.float32))
                continue
            n = int(self.SR * syllable)
            t = np.arange(n) / self.SR
            freq = base + (ord(ch) % 24) * 12 + rng.uniform(-3, 3)
            env = np.sin(np.pi * np.arange(n) / n) ** 2
            tone = 0.3 * env * np.sin(2 * np.pi * freq * t)
            chunks.append(tone.astype(np.float32))
        audio = np.concatenate(chunks) if chunks else np.zeros(self.SR // 4, np.float32)
        return SynthesisResult(
            audio=audio.astype(np.float32),
            sample_rate=self.SR,
            applied={"speed": True, "pinyin": False, "emotion": False},
            synth_text=req.text,
            # 文字描述方式：模拟「模型理解出的向量」，固定为平静
            emo_vector=(req.emo_vector if req.emo_mode == "vector"
                        else [0.0] * 7 + [emo_weight(req)] if req.emo_mode == "text" else None),
        )
