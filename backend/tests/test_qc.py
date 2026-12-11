from app.services.qc.compare import compare
from app.services.qc.risk import polyphones, risk_hints
from tests.conftest import wait_job


def test_compare_ignores_spelling_and_homophones():
    assert compare("发射结电压U B E下降约两毫伏", "发射结电压UBE下降约2毫伏").status == "pass"
    assert compare("电阻五欧", "电阻五殴").status == "pass"
    assert compare("按hold键", "按 HOLD 键").status == "pass"


def test_compare_reports_problems():
    letters = compare("发射结电压U B E下降", "发射结电压右臂下降")
    assert letters.status == "fail"
    assert letters.diffs == [{"type": "changed", "start": 5, "end": 10, "expected": "U B E", "heard": "右臂"}]
    missing = compare("今天我们学习交流调压电路", "今天学习交流调压电路")
    assert missing.status == "fail" and missing.diffs[0]["type"] == "missing"
    assert missing.diffs[0]["expected"] == "我们"
    repeated = compare("今天我们学习交流调压电路", "今天我们学习交流调压电路电路")
    assert repeated.status == "fail" and repeated.diffs[0]["type"] == "extra"
    # 长句里单个字不同：同音字（的/得）不算差异，多出的「了」是 minor
    minor = compare("同学们好，今天我们一起来学习放大电路的静态分析", "同学们好，今天我们一起来学习放大电路得静态分析了")
    assert minor.status == "minor" and [d["heard"] for d in minor.diffs] == ["了"]


def test_compare_minor_cases_from_real_runs():
    # 实战里被当成 minor 放行的真错：句尾多字、非同音替换
    assert compare("医生把病人推到了门外等候区", "医生把病人推到了门卫等候区").status == "minor"
    assert compare("这一点需要家属们格外注意", "这一点需要家属们格外注意他").status == "minor"
    # 多出的填充音（啊、嗯）不计入，但留在差异里
    filler = compare("这一点需要家属们格外注意", "这一点需要家属们格外注意啊")
    assert filler.status == "pass" and filler.diffs[0]["ignored"] is True
    # 字母不算填充音
    assert compare("这一点需要家属们格外注意", "这一点需要家属们格外注意A").status != "pass"


def test_risk_hints():
    assert "调" in polyphones() and "的" not in polyphones()
    hints = risk_hints("可控硅交流调压，方程有重根，I C B O 与U B E", [{"word": "重根", "pinyin": "chong2 gen1"}])
    kinds = [(h["kind"], h["text"]) for h in hints]
    assert not any(k == "dictionary" for k, _ in kinds)  # 已锁定的读音不再提示「请确认」
    assert ("polyphone", "重") not in kinds  # 已锁定，也不当多音字提示
    assert ("letters", "I C B O") in kinds
    assert not risk_hints("我们一起学习电路")  # 「一」「不」和词里的多音字不提示
    assert not risk_hints("长度为零")  # 「长度」是词，读音由词决定
    assert not risk_hints("同学们好，有几个实数根呢？")  # 按上下文应读最常见读音：不提示
    assert not risk_hints("左边的电路变成了右边的直流通路")  # 只差轻声：不提示，也不给轻声锁定


def test_polyphone_hint_says_what_to_listen_for():
    # 两种预测一致：明确说应读什么，给一个锁定选项（多音字和相邻的字组成词，只锁这一处）
    [h] = [x for x in risk_hints("倒 T 型电阻网络") if x["kind"] == "polyphone"]
    assert h["text"] == "倒" and h["pinyin"] == "dao4" and "这里应读 dào" in h["note"]
    assert h["locks"] == [{"word": "倒", "pinyin": "dao4"}]
    # 两种预测不一致：列出两种读音，各给一个锁定选项
    [h] = [x for x in risk_hints("方程有两个相等的实数根，也就是重根") if x["kind"] == "polyphone"]
    assert "chóng 或 zhòng" in h["note"]
    assert h["locks"] == [{"word": "重根", "pinyin": "chong2 gen1"}, {"word": "重根", "pinyin": "zhong4 gen1"}]


def test_reading_prediction():
    from app.services.qc.reading import normalize, predict, tone_mark

    r = predict("银行的行长")
    assert [x.best for x in r] == ["yin2", "hang2", "de5", "hang2", "zhang3"]
    assert r[1].in_phrase and predict("x的平方")[0].best is None
    assert normalize("lu:4") == "lü4" and normalize("lv4") == "lü4" and normalize("ne") == "ne5"
    assert tone_mark("chong2") == "chóng" and tone_mark("lü4") == "lǜ"


class _FakeASR:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = 0

    def transcribe(self, _path):
        self.calls += 1
        return self.replies.pop(0) if self.replies else ""


def _project(client, text, voice_id=None):
    voice = client.get("/api/v1/voices").json()
    project = client.post(
        "/api/v1/projects",
        json={"title": "质检", "voice_id": voice_id or (voice[0]["id"] if voice else None),
              "segments": [{"text": text, "source_text": text}]},
    ).json()
    return project


def test_generation_retries_failed_qc(client, monkeypatch):
    from app.services.qc import asr

    fake = _FakeASR(["今天学习", "今天我们学习交流调压电路"])
    monkeypatch.setattr(asr, "get_asr", lambda: fake)
    project = _project(client, "今天我们学习交流调压电路")
    job = client.post(f"/api/v1/projects/{project['id']}/generate", json={}).json()
    assert wait_job(client, job["id"])["status"] == "completed"
    project = client.get(f"/api/v1/projects/{project['id']}").json()
    seg = project["segments"][0]
    assert fake.calls == 2
    assert seg["qc_state"] == "retried"
    assert seg["current_audio"]["qc"]["asr"]["status"] == "pass"
    assert len(client.get(f"/api/v1/segments/{seg['id']}/versions").json()) == 2  # 两个版本都保留
    assert project["qc_summary"]["retried"] == 1
    [hint] = seg["hints"]  # 「调压」应读较少见的 tiáo
    assert hint["text"] == "调" and hint["pinyin"] == "tiao2" and hint["locks"][0] == {"word": "调压", "pinyin": "tiao2 ya1"}


def test_generation_retries_until_pass_or_limit(client, monkeypatch):
    from app.core.config import get_settings
    from app.services.qc import asr

    # 第 3 次才读对：重试到通过为止，不再多试
    fake = _FakeASR(["电阻 R R 给电容充电", "电阻 R R 给电容充电", "电阻 R 给电容充电", "电阻 R 给电容充电"])
    monkeypatch.setattr(asr, "get_asr", lambda: fake)
    project = _project(client, "电阻 R 给电容充电")
    job = client.post(f"/api/v1/projects/{project['id']}/generate", json={}).json()
    assert wait_job(client, job["id"])["status"] == "completed"
    seg = client.get(f"/api/v1/projects/{project['id']}").json()["segments"][0]
    assert fake.calls == 3 and seg["qc_state"] == "retried"
    assert seg["current_audio"]["qc"]["attempts"] == 3

    # 每次都不通过：用完次数后交给人工
    monkeypatch.setattr(get_settings(), "qc_max_retries", 2)
    fake = _FakeASR(["双向触发二极管 D I A C C"] * 5)
    monkeypatch.setattr(asr, "get_asr", lambda: fake)
    project = _project(client, "双向触发二极管 D I A C")
    job = client.post(f"/api/v1/projects/{project['id']}/generate", json={}).json()
    assert wait_job(client, job["id"])["status"] == "completed"
    seg = client.get(f"/api/v1/projects/{project['id']}").json()["segments"][0]
    assert fake.calls == 3 and seg["qc_state"] == "review"
    assert len(client.get(f"/api/v1/segments/{seg['id']}/versions").json()) == 3


def test_generation_minor_is_retried_then_reviewed(client, monkeypatch):
    from app.services.qc import asr

    # 单字差异也换种子重试，重试后消除就算 retried
    fake = _FakeASR(["医生把病人推到了门卫等候区", "医生把病人推到了门外等候区"])
    monkeypatch.setattr(asr, "get_asr", lambda: fake)
    project = _project(client, "医生把病人推到了门外等候区")
    job = client.post(f"/api/v1/projects/{project['id']}/generate", json={}).json()
    wait_job(client, job["id"])
    seg = client.get(f"/api/v1/projects/{project['id']}").json()["segments"][0]
    assert fake.calls == 2 and seg["qc_state"] == "retried"

    # 一直有单字差异：不放行，交给人工确认；清单里带上识别结果和差异
    fake = _FakeASR(["医生把病人推到了门卫等候区"] * 5)
    monkeypatch.setattr(asr, "get_asr", lambda: fake)
    project = _project(client, "医生把病人推到了门外等候区")
    job = client.post(f"/api/v1/projects/{project['id']}/generate", json={}).json()
    wait_job(client, job["id"])
    seg = client.get(f"/api/v1/projects/{project['id']}").json()["segments"][0]
    assert fake.calls > 1 and seg["qc_state"] == "review"
    assert seg["current_audio"]["qc"]["asr"]["status"] == "minor"
    m = client.get(f"/api/v1/projects/{project['id']}/timeline").json()
    detail = m["segments"][0]["qc_detail"]
    assert m["segments"][0]["qc"] == "review"
    assert detail["asr"]["heard"] == "医生把病人推到了门卫等候区"
    assert detail["asr"]["diffs"][0]["expected"] == "外" and detail["asr"]["diffs"][0]["heard"] == "卫"
    assert detail["attempts"] == fake.calls


def test_generation_needs_review_and_ack(client, monkeypatch):
    from app.services.qc import asr

    fake = _FakeASR(["今天学习", "今天学"])
    monkeypatch.setattr(asr, "get_asr", lambda: fake)
    project = _project(client, "今天我们学习交流调压电路")
    job = client.post(f"/api/v1/projects/{project['id']}/generate", json={}).json()
    wait_job(client, job["id"])
    project = client.get(f"/api/v1/projects/{project['id']}").json()
    seg = project["segments"][0]
    assert seg["qc_state"] == "review"
    assert seg["current_audio"]["qc"]["asr"]["text"] == "今天学习"  # 两次都没过，留差异较小的
    assert project["qc_summary"]["review"] == 1
    seg = client.patch(f"/api/v1/segments/{seg['id']}", json={"qc_ack": True}).json()
    assert seg["qc_state"] == "confirmed"


def test_generation_without_asr_is_unchecked(client):
    project = _project(client, "今天我们学习电路")
    job = client.post(f"/api/v1/projects/{project['id']}/generate", json={}).json()
    wait_job(client, job["id"])
    project = client.get(f"/api/v1/projects/{project['id']}").json()
    assert project["segments"][0]["qc_state"] == "unchecked"
    assert project["qc_summary"]["unchecked"] == 1


def test_text_variants_for_letter_boundaries():
    from app.services.qc.retry import advice, next_attempt, text_variants

    text = "病人被送进I C U观察"
    missing = {"type": "missing", "start": 4, "end": 5, "expected": "进", "heard": ""}
    assert text_variants(text, [missing]) == [
        ("space", "病人被送进 I C U 观察"), ("hyphen", "病人被送进I-C-U观察"), ("pause", "病人被送进，I C U观察")]
    # 汉字读错与字母无关：换写法帮不上，只换种子
    assert text_variants("医生把病人推到了门外", [{"type": "changed", "start": 9, "end": 10}]) == []
    # 第 1 次重试只换种子，之后依次换写法，写法用完再只换种子
    history = [{"status": "minor", "asr": {"diffs": [missing]}}]
    assert next_attempt(text, history, 1) == (text, None)
    assert next_attempt(text, history, 2) == ("病人被送进 I C U 观察", "space")
    assert next_attempt(text, history, 5) == (text, None)
    # 交给人工时的建议
    tips = advice("医生把病人推到了门外", {"asr": {"diffs": [
        {"type": "changed", "start": 9, "end": 10, "expected": "外", "heard": "卫"}]}})
    assert "readings" in tips[0]
    assert "送进了ICU" in advice(text, history[0])[-1]


class _SegASR:
    """按片段回答的假 ASR：流水线里各段的回检顺序不固定，按音频路径里的片段编号取答案。"""

    def __init__(self, replies: dict[str, list[str]]):
        self.replies = replies
        self.calls: list[str] = []

    def transcribe(self, path):
        import re

        sid = re.search(r"[\\/]s(\d+)[\\/]", str(path)).group(1)
        key = next(k for k in self.replies if k == sid)
        self.calls.append(key)
        queue_ = self.replies[key]
        return queue_.pop(0) if len(queue_) > 1 else queue_[0]


def test_pipeline_retries_with_text_variant_and_keeps_order(client, monkeypatch):
    """多段一起生成：每段各自重试，第 2 次重试起换写法；所有段都有结论后任务才完成。"""
    from app.core.config import get_settings
    from app.services.qc import asr

    monkeypatch.setattr(get_settings(), "qc_max_retries", 3)
    voice = client.get("/api/v1/voices").json()
    texts = ["病人被送进I C U观察", "今天我们学习交流调压电路", "医生把病人推到了门外等候区"]
    project = client.post("/api/v1/projects", json={
        "title": "流水线", "voice_id": voice[0]["id"] if voice else None,
        "segments": [{"text": t, "source_text": t} for t in texts]}).json()
    ids = [str(s["id"]) for s in project["segments"]]
    fake = _SegASR({
        # 第 1 段：前两次吞掉「进」，换成空格写法后读对
        ids[0]: ["病人被送I C U观察", "病人被送I C U观察", "病人被送进I C U观察"],
        ids[1]: ["今天我们学习交流调压电路"],
        # 第 3 段：一直读错，用完次数交给人工，并带上建议
        ids[2]: ["医生把病人推到了门卫等候区"],
    })
    monkeypatch.setattr(asr, "get_asr", lambda: fake)
    job = client.post(f"/api/v1/projects/{project['id']}/generate", json={}).json()
    job = wait_job(client, job["id"])
    assert job["status"] == "completed" and job["done"] == 3

    segs = client.get(f"/api/v1/projects/{project['id']}").json()["segments"]
    assert [s["qc_state"] for s in segs] == ["retried", "pass", "review"]
    first = segs[0]["current_audio"]
    assert first["qc"]["variant"] == "space" and first["synth_text"] == "病人被送进 I C U 观察"
    assert first["qc"]["attempts"] == 3 and "asr_seconds" in first["qc"]
    assert fake.calls.count(ids[2]) == 4  # 首次 + 3 次重试
    assert segs[2]["current_audio"]["qc"]["advice"]
    # 回检时按片段原本的朗读文本比对；所有版本都留在历史里，没有停在「回检中」的
    versions = client.get(f"/api/v1/segments/{segs[0]['id']}/versions").json()
    assert len(versions) == 3 and all(v["qc"]["status"] != "pending" for v in versions)
    m = client.get(f"/api/v1/projects/{project['id']}/timeline").json()
    assert m["segments"][2]["qc_detail"]["advice"]


def test_cancel_during_retries_keeps_finished_attempts(client, monkeypatch):
    """取消时：等着重试的片段不再重试，用已有版本收尾；还没开始的片段取消。"""
    import threading

    from app.core.db import session_scope
    from app.engines.mock import MockEngine
    from app.models import Job
    from app.services.qc import asr

    # 第 2 段等第 1 段回检（并取消任务）后才合成，否则假引擎太快，取消前所有段都已开始
    cancelled = threading.Event()
    synth_calls = []
    orig = MockEngine.synthesize

    def gated(self, req):
        synth_calls.append(1)
        if len(synth_calls) == 2:
            cancelled.wait(5)
        return orig(self, req)

    monkeypatch.setattr(MockEngine, "synthesize", gated)

    class CancelOnFirst:
        def __init__(self):
            self.calls = 0

        def transcribe(self, _path):
            self.calls += 1
            if self.calls == 1:
                with session_scope() as s:
                    s.get(Job, job_id).status = "cancelled"
                cancelled.set()
            return "今天学习"  # 漏字，本来要重试

    voice = client.get("/api/v1/voices").json()
    project = client.post("/api/v1/projects", json={
        "title": "取消", "voice_id": voice[0]["id"] if voice else None,
        "segments": [{"text": t, "source_text": t} for t in ["今天我们学习交流调压电路"] * 4]}).json()
    fake = CancelOnFirst()
    monkeypatch.setattr(asr, "get_asr", lambda: fake)
    job_id = client.post(f"/api/v1/projects/{project['id']}/generate", json={}).json()["id"]
    job = wait_job(client, job_id)
    assert job["status"] == "cancelled"
    statuses = [i["status"] for i in job["items"]]
    assert statuses == ["done", "done", "cancelled", "cancelled"]
    segs = client.get(f"/api/v1/projects/{project['id']}").json()["segments"]
    assert segs[0]["qc_state"] == "review" and segs[0]["status"] == "done"
    assert all(s["status"] in ("done", "pending") for s in segs)


def test_align_times_maps_asr_words_to_spoken_text():
    from app.services.qc.compare import align_times

    # 实战「送进ICU」：ASR 把 ICU 当一个词、漏了「进」；漏掉的字按前后插值
    times = align_times("我爸刚被送进I C U。", "我 爸 刚 被 送 ICU",
                        [[70, 210], [210, 370], [370, 490], [490, 650], [650, 890], [2090, 2725]])
    assert times[0] == [0, 1, 70, 210]
    assert times[5] == [5, 6, 890, 2090]  # 「进」
    assert [t[:2] for t in times[6:]] == [[6, 7], [8, 9], [10, 11]] and times[-1][3] == 2725
    # 数字按读法比对，「20」两个读音合成一项
    times = align_times("电流是20毫安", "电 流 是 二 十 毫 安", [[i * 100, i * 100 + 100] for i in range(7)])
    assert [3, 5, 300, 500] in times
    assert align_times("电流", "电 流", [[0, 100]]) == []  # 词数和时间对不上


def test_acoustic_measures_noise_in_pauses():
    import numpy as np

    from app.services.qc.acoustic import analyze

    sr = 22050
    rng = np.random.default_rng(0)
    t = np.arange(int(sr * 0.6)) / sr
    voice = (0.3 * np.sin(2 * np.pi * 180 * t) + 0.15 * np.sin(2 * np.pi * 360 * t)).astype(np.float32)
    quiet = np.zeros(int(sr * 0.4), dtype=np.float32)
    clean = np.concatenate([quiet[:800], voice, quiet, voice])
    assert analyze(clean, sr)["breaths"] == []
    # 停顿里加一段嘶嘶的高频噪声（模拟倒吸气）
    hiss = np.diff(rng.normal(0, 0.01, len(quiet) + 1)).astype(np.float32)
    noisy = np.concatenate([quiet[:800], voice, hiss, voice])
    [b] = analyze(noisy, sr)["breaths"]
    assert 0.6 <= b["at"] <= 0.75 and b["seconds"] >= 0.2 and b["level_db"] > -32


class _FullASR:
    """带时间戳和说话人向量的假 ASR。"""

    def __init__(self, text, stamps, sim=0.9):
        self.text, self.stamps, self.sim = text, stamps, sim
        self.embeds = []

    def transcribe_full(self, _path):
        return {"text": self.text, "timestamp": self.stamps}

    def transcribe(self, path):
        return self.transcribe_full(path)["text"]

    def embed(self, path):
        import math

        self.embeds.append(str(path))
        if "voices" in str(path).replace("\\", "/"):
            return [1.0, 0.0]
        return [self.sim, math.sqrt(1 - self.sim ** 2)]


def test_word_times_go_to_manifest_and_subtitles(client, monkeypatch):
    from app.services import export
    from app.services.qc import asr

    text = "今天我们学习，交流调压电路。"
    words = "今 天 我 们 学 习 交 流 调 压 电 路".split()
    # 前半句读得很快（每字 50 ms），后半句很慢（每字 300 ms），中间停顿 1 秒
    stamps, t = [], 0
    for i, _w in enumerate(words):
        d = 50 if i < 6 else 300
        if i == 6:
            t += 1000
        stamps.append([t, t + d])
        t += d
    monkeypatch.setattr(asr, "get_asr", lambda: _FullASR(" ".join(words), stamps))
    monkeypatch.setattr(export, "SUBTITLE_MAX_CHARS", 6)  # 拆成两条字幕
    project = _project(client, text)
    job = client.post(f"/api/v1/projects/{project['id']}/generate", json={}).json()
    wait_job(client, job["id"])
    seg = client.get(f"/api/v1/projects/{project['id']}").json()["segments"][0]
    assert seg["current_audio"]["qc"]["asr"]["times"][0] == [0, 1, 0, 50]
    assert "acoustic" in seg["current_audio"]["qc"]

    m = client.get(f"/api/v1/projects/{project['id']}/timeline").json()
    import jsonschema

    from tests.test_export import SCHEMA

    jsonschema.validate(m, SCHEMA)
    s0 = m["segments"][0]
    assert [w["text"] for w in s0["words"]] == words
    assert s0["words"][6]["start"] == round(s0["start"] + 1.3, 3)
    # 第二条字幕从「交」真正开始读的时刻开始，而不是按字数平分
    srt = export.build_srt(m)
    second = srt.split("\n\n")[1].splitlines()
    assert second[2] == "交流调压电路"
    assert second[1].startswith(export._srt_time(s0["start"] + 1.3))


def test_speaker_similarity(client, monkeypatch):
    from app.core.config import get_settings
    from app.services.qc import asr, check
    from tests.test_ops import _voice

    voice = _voice(client)
    check._ref_embeddings.clear()
    text = "今天我们学习交流调压电路"
    fake = _FullASR(" ".join(text), [[i * 100, i * 100 + 100] for i in range(len(text))], sim=0.3)
    monkeypatch.setattr(asr, "get_asr", lambda: fake)
    # 默认关闭：不算相似度
    project = _project(client, text, voice["id"])
    wait_job(client, client.post(f"/api/v1/projects/{project['id']}/generate", json={}).json()["id"])
    seg = client.get(f"/api/v1/projects/{project['id']}").json()["segments"][0]
    assert "speaker" not in seg["current_audio"]["qc"] and not fake.embeds
    # 开启后：相似度偏低，提醒试听；参考录音的向量只算一次
    monkeypatch.setattr(get_settings(), "qc_speaker_check", True)
    for _ in range(2):
        project = _project(client, text, voice["id"])
        wait_job(client, client.post(f"/api/v1/projects/{project['id']}/generate", json={}).json()["id"])
    seg = client.get(f"/api/v1/projects/{project['id']}").json()["segments"][0]
    assert seg["current_audio"]["qc"]["speaker"]["similarity"] == 0.3
    assert any(w.startswith("试听：") and "相似度" in w for w in seg["current_audio"]["warnings"])
    from app.api.projects import needs_listening
    from app.schemas import SegmentOut

    assert needs_listening(SegmentOut.model_validate(seg))  # 音频上的「试听：」提醒也算需要试听
    assert sum("voices" in p.replace("\\", "/") for p in fake.embeds) == 1
    m = client.get(f"/api/v1/projects/{project['id']}/timeline").json()
    assert m["segments"][0]["qc_detail"]["speaker"]["similarity"] == 0.3


def test_speaker_similarity_skips_short_audio(monkeypatch, tmp_path):
    import numpy as np

    from app.core.config import get_settings
    from app.services.qc import asr, check

    fake = _FullASR("吱", [[0, 300]], sim=0.1)
    monkeypatch.setattr(asr, "get_asr", lambda: fake)
    monkeypatch.setattr(get_settings(), "qc_speaker_check", True)
    sr = 22050
    short = (0.3 * np.sin(2 * np.pi * 200 * np.arange(int(sr * 0.5)) / sr)).astype(np.float32)
    qc, warnings = check.run_checks("吱", short, sr, tmp_path / "a.wav", (1, tmp_path / "ref.wav"))
    assert qc["speaker"]["similarity"] is None and "不足 1 秒" in qc["speaker"]["skipped"]
    assert not fake.embeds and not any("相似度" in w for w in warnings)
