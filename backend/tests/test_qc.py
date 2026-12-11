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


def _project(client, text):
    voice = client.get("/api/v1/voices").json()
    project = client.post(
        "/api/v1/projects",
        json={"title": "质检", "voice_id": voice[0]["id"] if voice else None,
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
