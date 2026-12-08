"""TTS 引擎统一接口。

适配器只负责「把一段文本按给定参考音频合成出来」。语速、停顿、风格等控制项
如果模型不支持，由 services.generation 统一降级处理，适配器不需要模拟。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

import numpy as np

EmotionControl = Literal["none", "text", "vector", "reference"]
# 片段的情绪控制方式：style 按风格挑参考录音 / vector 8 维情绪向量 / text 文字描述
EmoMode = Literal["style", "vector", "text"]
# 情绪向量各维的顺序（与 IndexTTS2 一致）
EMOTION_KEYS = ("happy", "angry", "sad", "afraid", "disgusted", "melancholic", "surprised", "calm")
# 片段没设强度时按方式取默认值：参考录音沿用原来的 0.8；向量、文字与 IndexTTS 官方界面一致取 0.65
DEFAULT_EMO_WEIGHT: dict[str, float] = {"style": 0.8, "vector": 0.65, "text": 0.65}


@dataclass
class EngineCapabilities:
    # 情绪/风格控制方式；"reference" 表示只能靠选择不同参考音频
    emotion_control: EmotionControl = "reference"
    # 音色与情绪可分别指定参考音频（音色用默认片段，情绪用风格匹配的片段）
    separate_emotion_reference: bool = False
    # 引擎能否原生控制语速
    speed_control: bool = False
    # 能否接受拼音标注来纠正读音
    pinyin_input: bool = False
    # 能否原生控制句尾停顿（通常为否，用后处理插静音）
    native_pause: bool = False
    # 是否需要参考音频（克隆模型为是）
    requires_reference: bool = True
    # 是否需要参考音频的逐字稿
    requires_reference_text: bool = False
    sample_rate: int = 24000
    reference_seconds: tuple[float, float] = (5.0, 15.0)
    max_chars: int = 200
    emotions: list[str] = field(default_factory=list)
    # 片段可选的情绪控制方式（style 始终可用：没有匹配的参考录音时就只用音色参考）
    emo_modes: tuple[str, ...] = ("style",)


@dataclass
class Pronunciation:
    word: str
    pinyin: str


@dataclass
class SynthesisRequest:
    text: str
    reference_audio: Path | None = None
    reference_text: str | None = None
    # 情绪参考（仅 separate_emotion_reference 的引擎使用）
    emotion_reference_audio: Path | None = None
    speed: float = 1.0
    style: str = "explanation"
    emotion: str | None = None
    pronunciations: list[Pronunciation] = field(default_factory=list)
    seed: int = 0
    emo_mode: str = "style"
    emo_weight: float | None = None  # 空 = DEFAULT_EMO_WEIGHT[emo_mode]
    emo_vector: list[float] | None = None
    emo_text: str = ""  # 文字描述；空则让模型从朗读文本推断


def emo_weight(req: SynthesisRequest) -> float:
    return req.emo_weight if req.emo_weight is not None else DEFAULT_EMO_WEIGHT.get(req.emo_mode, 0.8)


@dataclass
class SynthesisResult:
    audio: np.ndarray  # float32 单声道，范围 [-1, 1]
    sample_rate: int
    # 实际在引擎内生效的控制项，例如 {"speed": True, "pinyin": False}
    applied: dict[str, bool] = field(default_factory=dict)
    synth_text: str = ""
    # 实际用的情绪向量（向量 / 文字描述方式），记在音频版本上给人看
    emo_vector: list[float] | None = None


class TTSEngine(ABC):
    id: str = ""
    name: str = ""
    version: str = ""
    description: str = ""

    def __init__(self) -> None:
        self._loaded = False

    @property
    def loaded(self) -> bool:
        return self._loaded

    @abstractmethod
    def capabilities(self) -> EngineCapabilities: ...

    def available(self) -> tuple[bool, str]:
        """依赖、权重是否齐备。返回 (是否可用, 原因)。"""
        return True, ""

    def load(self) -> None:
        self._loaded = True

    def unload(self) -> None:
        self._loaded = False

    @abstractmethod
    def synthesize(self, req: SynthesisRequest) -> SynthesisResult: ...
