import sys
import tempfile
from pathlib import Path

import pytest
import soundfile as sf

from app.engines.base import EngineCapabilities, Pronunciation, SynthesisRequest, SynthesisResult
from app.engines.indextts import apply_pinyin
from app.engines.subprocess_engine import EngineProcessError, SubprocessEngine
from app.models import Voice, VoiceReference
from app.services.generation.service import pick_references

FAKE_HOST = Path(__file__).with_name("fake_host.py")


class FakeEngine(SubprocessEngine):
    id = "fake"
    name = "Fake"
    load_timeout = 30
    request_timeout = 30

    def __init__(self, fail: bool = False) -> None:
        super().__init__()
        self.fail = fail

    def capabilities(self) -> EngineCapabilities:
        return EngineCapabilities()

    def command(self) -> list[str]:
        return [sys.executable, str(FAKE_HOST)] + (["--fail"] if self.fail else [])

    def synthesize(self, req: SynthesisRequest) -> SynthesisResult:
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "o.wav"
            self.call("synthesize", text=req.text, out=str(out))
            audio, sr = sf.read(str(out), dtype="float32")
        return SynthesisResult(audio=audio, sample_rate=sr)


def test_subprocess_engine_roundtrip():
    eng = FakeEngine()
    eng.load()
    try:
        assert eng.loaded and eng.host_info == {"device": "fake"}
        res = eng.synthesize(SynthesisRequest(text="你好"))
        assert res.sample_rate == 16000 and len(res.audio) == 16000
        with pytest.raises(EngineProcessError, match="模拟推理失败"):
            eng.synthesize(SynthesisRequest(text="boom"))
        # 出错后进程仍可继续使用
        assert eng.synthesize(SynthesisRequest(text="再来")).sample_rate == 16000
    finally:
        eng.unload()
    assert not eng.loaded


def test_subprocess_engine_load_failure():
    eng = FakeEngine(fail=True)
    with pytest.raises(EngineProcessError, match="权重缺失"):
        eng.load()
    assert not eng.loaded


def test_apply_pinyin():
    # 只标多音字：「根」是单音字，保留原字
    text, applied = apply_pinyin("方程有重根，重要", [Pronunciation("重根", "chong2 gen1")])
    assert applied
    assert text == "方程有<重|CHONG2>根，重要"
    text, applied = apply_pinyin("概率", [Pronunciation("概率", "gai4 lü4")])
    assert text == "<概|GAI4><率|LV4>"
    # 「一」「不」不标注，保留连读变调
    text, _ = apply_pinyin("数一数", [Pronunciation("数一数", "shu3 yi5 shu3")])
    assert text == "<数|SHU3>一<数|SHU3>"
    # 长词优先，且短词不会再次替换已标注内容；多个词条的标注互不干扰
    text, _ = apply_pinyin(
        "行列式的斜率，斜率与行列式",
        [Pronunciation("斜率", "xie2 lv4"), Pronunciation("行列式", "hang2 lie4 shi4"), Pronunciation("列", "lie4")],
    )
    assert text == "<行|HANG2><列|LIE4><式|SHI4>的<斜|XIE2><率|LV4>，<斜|XIE2><率|LV4>与<行|HANG2><列|LIE4><式|SHI4>"
    assert apply_pinyin("你好", [Pronunciation("世界", "shi4 jie4")]) == ("你好", False)
    # 全是单音字的词条不产生标注
    assert apply_pinyin("交点", [Pronunciation("交点", "jiao1 dian3")]) == ("交点", False)
    # 模型音节表中没有的读音整条跳过
    assert apply_pinyin("重根", [Pronunciation("重根", "chong2 gen1")], vocab={"CHONG2"}) == ("重根", False)


def _voice() -> Voice:
    v = Voice(id=1, name="v")
    v.references = [
        VoiceReference(id=1, style="explanation", is_default=True, audio_path="a"),
        VoiceReference(id=2, style="emphasis", is_default=False, audio_path="b"),
    ]
    return v


def test_pick_references():
    v = _voice()
    sep = EngineCapabilities(separate_emotion_reference=True)
    ref, emo = pick_references(v, "emphasis", sep)
    assert (ref.id, emo.id) == (1, 2)
    ref, emo = pick_references(v, "explanation", sep)
    assert (ref.id, emo) == (1, None)
    ref, emo = pick_references(v, "emphasis", EngineCapabilities(emotion_control="reference"))
    assert (ref.id, emo) == (2, None)
    ref, emo = pick_references(v, "question", EngineCapabilities(emotion_control="reference"))
    assert (ref.id, emo) == (1, None)
    assert pick_references(None, "x", sep) == (None, None)
