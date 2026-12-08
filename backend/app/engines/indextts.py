"""IndexTTS-2.5 适配器（子进程运行在 IndexTTS 自己的环境中）。

能力：
- 音色与情绪可分离：音色用默认参考片段，情绪用风格匹配的参考片段（emo_audio_prompt）。
- 语速：duration_factor = 1 / 语速，范围 0.5–2.0。
- 读音：文本内逐字标注 <重|CHONG2><根|GEN1>。
"""

from __future__ import annotations

import tempfile
from functools import lru_cache
from pathlib import Path

import numpy as np

from app.core.config import get_settings
from app.engines.base import EngineCapabilities, Pronunciation, SynthesisRequest, SynthesisResult, emo_weight
from app.engines.subprocess_engine import HOSTS_DIR, SubprocessEngine

# 变调字：标注会锁死声调、破坏连读变调，始终交给模型自己读
_SANDHI_CHARS = set("一不")


@lru_cache(maxsize=4096)
def _is_polyphonic(ch: str) -> bool:
    from pypinyin import Style, pinyin

    return len(pinyin(ch, style=Style.TONE3, heteronym=True)[0]) > 1


def apply_pinyin(
    text: str, pronunciations: list[Pronunciation], vocab: set[str] | None = None
) -> tuple[str, bool]:
    """按词匹配，只给词中的多音字加拼音标注；返回 (文本, 是否有标注生效)。

    IndexTTS 会把标注的字整个换成拼音符号，标得越多，模型丢掉的上下文越多，
    所以单音字和「一」「不」保留原字。长词优先，已匹配的部分不再被短词覆盖。
    vocab 为模型支持的音节表；含未知音节的词条整条跳过。
    """
    marks: dict[str, str] = {}
    out = text
    for i, p in enumerate(sorted(pronunciations, key=lambda x: len(x.word), reverse=True)):
        syllables = p.pinyin.upper().replace("Ü", "V").split()
        if len(syllables) != len(p.word) or p.word not in out:
            continue
        if vocab is not None and any(s not in vocab for s in syllables):
            continue
        tagged = "".join(
            f"<{c}|{s}>" if c not in _SANDHI_CHARS and _is_polyphonic(c) else c
            for c, s in zip(p.word, syllables, strict=True)
        )
        if tagged == p.word:
            continue
        key = f"{i}"  # 私用区占位符，不会与正文或拼音中的数字冲突
        marks[key] = tagged
        out = out.replace(p.word, key)
    for key, value in marks.items():
        out = out.replace(key, value)
    return out, bool(marks)


def emotion_params(req: SynthesisRequest) -> dict:
    """片段的情绪设置 → 宿主进程参数。

    - style：有风格匹配的情绪参考录音时传 emo_audio，强度即 emo_alpha；没有就只用音色参考（模型固定 1.0）；
    - vector：8 维向量，宿主按官方界面的做法归一化（压低容易失真的维度、总和不超过 0.8）再乘强度；
    - text：文字描述交给模型自带的 Qwen 情绪模型转成向量；描述为空时用朗读文本本身。
    """
    weight = round(emo_weight(req), 3)
    if req.emo_mode == "vector" and req.emo_vector:
        return {"emo_vector": [float(v) for v in req.emo_vector], "emo_alpha": weight}
    if req.emo_mode == "text":
        return {"emo_text": req.emo_text.strip() or req.text, "emo_alpha": weight}
    if req.emotion_reference_audio and req.emotion_reference_audio != req.reference_audio:
        return {"emo_audio": str(Path(req.emotion_reference_audio).resolve()), "emo_alpha": weight}
    return {}


class IndexTTSEngine(SubprocessEngine):
    id = "indextts"
    name = "IndexTTS-2.5"
    version = "2.5"
    description = "B 站 IndexTTS-2.5 零样本声音克隆，支持拼音标注、语速与情绪参考。许可：bilibili 模型使用协议。"

    @property
    def model_dir(self) -> Path:
        return get_settings().indextts_dir or Path("indextts-not-configured")

    _vocab: set[str] | None = None

    def pinyin_vocab(self) -> set[str] | None:
        if self._vocab is None:
            path = self.model_dir / "checkpoints" / "pinyin.vocab"
            if path.exists():
                self._vocab = {ln.strip() for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()}
        return self._vocab

    @property
    def python(self) -> Path:
        win = self.model_dir / ".venv" / "Scripts" / "python.exe"
        return win if win.exists() else self.model_dir / ".venv" / "bin" / "python"

    def capabilities(self) -> EngineCapabilities:
        return EngineCapabilities(
            emotion_control="reference",
            separate_emotion_reference=True,
            emo_modes=("style", "vector", "text"),
            speed_control=True,
            pinyin_input=True,
            requires_reference=True,
            requires_reference_text=False,
            sample_rate=22050,
            reference_seconds=(5.0, 15.0),
            max_chars=200,
        )

    def available(self) -> tuple[bool, str]:
        if get_settings().indextts_dir is None:
            return False, "未配置 INDEXTTS_DIR"
        if not self.python.exists():
            return False, f"未找到模型环境：{self.python}（在 {self.model_dir} 运行 uv sync）"
        if not (self.model_dir / "checkpoints" / "gpt.pth").exists():
            return False, f"未找到模型权重：{self.model_dir / 'checkpoints'}"
        return True, ""

    def command(self) -> list[str]:
        return [str(self.python), str(HOSTS_DIR / "indextts_host.py"), "--model-dir", str(self.model_dir)]

    def env(self) -> dict[str, str]:
        env = super().env()
        models = self.model_dir.parent
        env.setdefault("HF_HOME", str(models / ".hf"))
        env.setdefault("MODELSCOPE_CACHE", str(models / ".modelscope"))
        env.pop("VIRTUAL_ENV", None)
        return env

    def synthesize(self, req: SynthesisRequest) -> SynthesisResult:
        if req.reference_audio is None:
            raise ValueError("IndexTTS 需要参考音频")
        import soundfile as sf

        text, pinyin_applied = apply_pinyin(req.text, req.pronunciations, self.pinyin_vocab())
        speed = min(max(req.speed, 0.5), 2.0)
        tmp_dir = get_settings().storage_dir / "tmp"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=tmp_dir) as td:
            out = Path(td).resolve() / "out.wav"
            params = {
                "text": text,
                "spk_audio": str(Path(req.reference_audio).resolve()),  # 模型进程会切换工作目录
                "out": str(out),
                "duration_factor": round(1.0 / speed, 4),
                "seed": req.seed,
            }
            params.update(emotion_params(req))
            reply = self.call("synthesize", **params)
            audio, sr = sf.read(str(out), dtype="float32", always_2d=True)
        return SynthesisResult(
            audio=audio.mean(axis=1).astype(np.float32),
            sample_rate=sr,
            applied={
                "speed": True,
                "pinyin": pinyin_applied or not req.pronunciations,
                "emotion": any(k in params for k in ("emo_audio", "emo_vector", "emo_text")),
            },
            synth_text=text,
            emo_vector=reply.get("emo_vector"),
        )
