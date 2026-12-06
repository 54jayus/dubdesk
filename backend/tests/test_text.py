import json

import httpx

from app.core.config import Settings
from app.services.text import fidelity
from app.services.text.llm import LLMClient
from app.services.text.masking import mask, unmask
from app.services.text.pipeline import preprocess
from app.services.text.pronunciation import PronunciationDict, validate_pinyin
from app.services.text.segmenter import guess_style, rule_segments


def test_dictionary_longest_match():
    d = PronunciationDict({"重": "zhong4", "重根": "chong2 gen1", "根": "gen1"})
    matches = d.find("方程有重根，重要")
    assert [(m.word, m.pinyin) for m in matches] == [("重根", "chong2 gen1"), ("重", "zhong4")]


def test_validate_pinyin():
    assert validate_pinyin("重根", "chong2 gen1") is None
    assert validate_pinyin("重根", "chong gen") is not None
    assert validate_pinyin("重根", "chong2") is not None
    assert validate_pinyin("概率", "gai4 lv4") is None


def test_rule_segments_style_and_pause():
    segs = rule_segments("同学们好。这个方程有几个根？注意，判别式非常关键。\n总之，判别式决定根的个数。")
    assert [s.style for s in segs] == ["explanation", "question", "emphasis", "summary"]
    assert segs[1].pause_after_ms == 700
    assert segs[2].pause_after_ms == 900  # 段落结尾
    assert guess_style("例如，x=1时") == "example"


def test_long_sentence_split():
    text = "，".join(["这是一个很长的分句"] * 30) + "。"
    segs = rule_segments(text, max_chars=50)
    assert all(len(s.text) <= 50 for s in segs)
    assert "".join(s.text for s in segs) == text


def test_fidelity_detects_changed_number():
    assert fidelity.check("x=3时成立。", ["x=3时成立。"], "conservative") == []
    problems = fidelity.check("x=3时成立。", ["x=4时成立。"], "conservative")
    assert any("缺少" in p for p in problems)
    assert fidelity.check("今天学习函数", ["今天我们来学习函数"], "conservative")
    assert fidelity.check("今天学习函数", ["今天我们来学习函数"], "natural") == []


def test_mask_roundtrip():
    text = "家长电话13800138000，邮箱a.b@example.com"
    masked, mapping = mask(text)
    assert "13800138000" not in masked and "example.com" not in masked
    assert unmask(masked, mapping) == text


def _fake_llm(segments_by_call):
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert "messages" in body
        segs = segments_by_call[min(calls["n"], len(segments_by_call) - 1)]
        calls["n"] += 1
        content = json.dumps({"segments": segs}, ensure_ascii=False)
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    return httpx.MockTransport(handler), calls


def _settings(tmp_path):
    return Settings(
        storage_dir=tmp_path, llm_enabled=True, llm_api_key="k", llm_model="m", _env_file=None
    )


def test_preprocess_with_llm(tmp_path):
    good = [
        {"text": "同学们，今天学习2x+1=5。", "style": "explanation", "speed": 1.0, "pause_after_ms": 600},
        {"text": "x等于几？", "style": "question", "speed": 1.0, "pause_after_ms": 700},
    ]
    transport, calls = _fake_llm([good])
    settings = _settings(tmp_path)
    result = preprocess(
        "同学们，今天学习2x+1=5。x等于几？", "conservative", True, settings,
        PronunciationDict({}), LLMClient(settings, transport),
    )
    assert result.used_llm and calls["n"] == 1
    assert result.segments[0].text == "同学们，今天学习二x加一等于五。"
    assert result.segments[0].source_text == "同学们，今天学习2x+1=5。"
    assert result.segments[1].style == "question"


def test_preprocess_llm_tampering_falls_back(tmp_path):
    bad = [{"text": "同学们，今天学习2x+1=6。", "style": "explanation"}]
    transport, calls = _fake_llm([bad])
    settings = _settings(tmp_path)
    result = preprocess(
        "同学们，今天学习2x+1=5。", "conservative", True, settings,
        PronunciationDict({}), LLMClient(settings, transport),
    )
    assert calls["n"] == 3  # 重试 3 次
    assert not result.used_llm
    assert result.warnings
    assert result.segments[0].source_text == "同学们，今天学习2x+1=5。"


def test_preprocess_without_llm_annotates_dictionary(tmp_path):
    settings = Settings(storage_dir=tmp_path, _env_file=None)
    result = preprocess("这个方程有重根。", "conservative", False, settings, PronunciationDict({"重根": "chong2 gen1"}))
    assert result.segments[0].pronunciations == [{"word": "重根", "pinyin": "chong2 gen1"}]


def test_strip_markers_and_clean(tmp_path):
    from app.services.text.pipeline import clean, strip_markers

    text, removed = strip_markers("【第 1 页】\n同学们好。\n《标题》\n输出平滑过渡.由于偏置很小")
    assert removed == ["【第 1 页】", "《标题》"]
    assert clean(text) == "同学们好。\n\n输出平滑过渡。由于偏置很小"

    settings = Settings(storage_dir=tmp_path, _env_file=None)
    result = preprocess("【第 1 页】\n同学们好。", "conservative", False, settings, PronunciationDict({}))
    assert [s.text for s in result.segments] == ["同学们好。"]
    assert "结构标记" in result.warnings[0]


SLIDE_SCRIPT = "\n".join([
    "【第 1 页】", "封面", "同学们好。", "", "【第 4 页】", "一、认识可控硅", "先看实物。", "【第 14 页】", "结束页", "同学们再见。",
])


def test_headings_in_slide_scripts(tmp_path):
    from app.services.text.pipeline import find_headings, strip_page_names

    assert find_headings(SLIDE_SCRIPT) == [("封面", "page"), ("一、认识可控硅", "title"), ("结束页", "page")]
    # 不紧跟页码标记、没有编号的短行，或带句读的行，不当标题
    assert find_headings("\n".join(["同学们好", "【第 2 页】", "台灯旋钮一转，亮度连续变化"])) == []
    assert find_headings("1. 阳极加正向电压") == []
    _text, removed = strip_page_names(SLIDE_SCRIPT)
    assert removed == ["封面", "结束页"]

    settings = Settings(storage_dir=tmp_path, _env_file=None)
    result = preprocess(SLIDE_SCRIPT, "conservative", False, settings, PronunciationDict({}))
    spoken = "".join(s.source_text for s in result.segments)
    assert "封面" not in spoken and "结束页" not in spoken and "认识可控硅" in spoken
    assert any("页面名称" in w for w in result.warnings)


def test_fidelity_allows_omitting_headings():
    original = "\n".join(["封面", "同学们好。", "一、认识可控硅", "先看实物，A 正 K 负。"])
    optional = ["封面", "一、认识可控硅"]
    assert fidelity.check(original, ["同学们好。", "认识可控硅。先看实物，A 正 K 负。"], "conservative", optional) == []
    assert fidelity.check(original, ["同学们好。先看实物，A 正 K 负。"], "conservative", optional) == []
    # 不在可省略范围内的改动照样拒绝
    assert fidelity.check(original, ["同学们好。先看实物。"], "conservative", optional)
    assert fidelity.check(original, ["同学们好。先看实物，A 正 K 负。"], "conservative") != []
