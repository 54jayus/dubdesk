import re

import pytest

from tests.conftest import TOKEN, make_wav, wait_job


def test_auth(client):
    client.headers.pop("Authorization")
    assert client.get("/api/v1/health").status_code == 200
    assert client.get("/api/v1/voices").status_code == 401
    assert client.post("/api/v1/auth/login", json={"token": "wrong"}).status_code == 401
    r = client.post("/api/v1/auth/login", json={"token": TOKEN})
    assert r.status_code == 200
    assert client.get("/api/v1/voices").status_code == 200  # Cookie 生效
    client.post("/api/v1/auth/logout")
    client.cookies.clear()
    assert client.get("/api/v1/voices").status_code == 401


def test_engines(client):
    engines = client.get("/api/v1/engines").json()
    assert engines[0]["id"] == "mock"
    assert engines[0]["capabilities"]["speed_control"] is True


def test_dictionary_seed_and_crud(client):
    entries = client.get("/api/v1/dictionary").json()
    assert any(e["word"] == "重根" for e in entries)
    r = client.post("/api/v1/dictionary", json={"word": "曲率", "pinyin": "qu1 lv4", "category": "数学"})
    assert r.status_code == 201
    assert r.json()["pinyin"] == "qu1 lü4"
    assert client.post("/api/v1/dictionary", json={"word": "曲率", "pinyin": "qu1 lv4"}).status_code == 409
    assert client.post("/api/v1/dictionary", json={"word": "曲面", "pinyin": "qu"}).status_code == 400
    eid = r.json()["id"]
    assert client.patch(f"/api/v1/dictionary/{eid}", json={"enabled": False}).json()["enabled"] is False
    assert client.delete(f"/api/v1/dictionary/{eid}").status_code == 204


def test_voice_reference_upload(client):
    voice = client.post("/api/v1/voices", json={"name": "王老师", "consent_note": "本人授权"}).json()
    r = client.post(
        f"/api/v1/voices/{voice['id']}/references",
        files={"file": ("ref.wav", make_wav(10), "audio/wav")},
        data={"transcript": "同学们好", "style": "explanation"},
    )
    assert r.status_code == 201, r.text
    ref = r.json()
    assert ref["is_default"] is True
    assert 9.5 < ref["duration"] < 10.5
    audio = client.get(f"/api/v1/voices/{voice['id']}/references/{ref['id']}/audio")
    assert audio.status_code == 200
    short = client.post(
        f"/api/v1/voices/{voice['id']}/references",
        files={"file": ("s.wav", make_wav(1), "audio/wav")},
    )
    assert short.status_code == 400
    bad = client.post(
        f"/api/v1/voices/{voice['id']}/references",
        files={"file": ("x.txt", b"hello", "text/plain")},
    )
    assert bad.status_code == 400


def test_full_flow(client):
    pre = client.post(
        "/api/v1/text/preprocess",
        json={"text": "同学们好。方程x²-2x+1=0有重根吗？\n总之，判别式等于0时有重根。", "use_llm": False},
    ).json()
    assert len(pre["segments"]) == 3
    assert pre["segments"][1]["text"] == "方程x的平方减二x加一等于零有重根吗？"
    assert pre["segments"][1]["pronunciations"][0]["word"] == "重根"

    project = client.post(
        "/api/v1/projects",
        json={"title": "一元二次方程", "original_text": "…", "segments": pre["segments"]},
    ).json()
    pid = project["id"]
    assert len(project["segments"]) == 3

    job = client.post(f"/api/v1/projects/{pid}/generate", json={}).json()
    job = wait_job(client, job["id"])
    assert job["status"] == "completed" and job["done"] == 3, job

    project = client.get(f"/api/v1/projects/{pid}").json()
    seg = project["segments"][1]
    assert seg["status"] == "done" and seg["current_audio"]["duration"] > 0
    assert any("读音" in w for w in seg["current_audio"]["warnings"])  # mock 不支持拼音
    first_audio = seg["current_audio_id"]
    assert client.get(f"/api/v1/audio/{first_audio}").status_code == 200

    # 未改动时再次生成走缓存，不产生新版本
    job2 = wait_job(client, client.post(f"/api/v1/projects/{pid}/generate", json={}).json()["id"])
    assert job2["status"] == "completed"
    assert len(client.get(f"/api/v1/segments/{seg['id']}/versions").json()) == 1

    # 单段重生成产生新版本，可切回旧版本
    job3 = wait_job(client, client.post(f"/api/v1/segments/{seg['id']}/regenerate").json()["id"])
    assert job3["status"] == "completed"
    versions = client.get(f"/api/v1/segments/{seg['id']}/versions").json()
    assert len(versions) == 2
    selected = client.post(f"/api/v1/segments/{seg['id']}/versions/{first_audio}/select").json()
    assert selected["current_audio_id"] == first_audio
    assert not selected["audio_stale"]

    # 手选的旧版本、已确认听过：再点「生成全部」不换版本、不清确认
    client.patch(f"/api/v1/segments/{seg['id']}", json={"qc_ack": True})
    wait_job(client, client.post(f"/api/v1/projects/{pid}/generate", json={}).json()["id"])
    kept = next(s for s in client.get(f"/api/v1/projects/{pid}").json()["segments"] if s["id"] == seg["id"])
    assert kept["current_audio_id"] == first_audio and kept["qc_ack"]

    # 改了读音还没重新生成：标为过时；改回去就不过时
    prons = kept["pronunciations"]
    stale = client.patch(f"/api/v1/segments/{seg['id']}", json={"pronunciations": []}).json()
    assert stale["audio_stale"]
    listed = next(x for x in client.get("/api/v1/projects").json() if x["id"] == pid)
    assert listed["stale_count"] == 1 and listed["listen_count"] == sum(
        1 for x in client.get(f"/api/v1/projects/{pid}").json()["segments"]
        if x["current_audio_id"] and not x["qc_ack"] and not x["audio_stale"]
        and (x["qc_state"] in ("review", "unchecked") or x["hints"]))
    assert not client.patch(f"/api/v1/segments/{seg['id']}", json={"pronunciations": prons}).json()["audio_stale"]

    # 修改文本后重新规范化
    patched = client.patch(
        f"/api/v1/segments/{seg['id']}", json={"text": "x=1是重根。", "renormalize": True}
    ).json()
    assert patched["text"] == "x等于一是重根。"
    assert patched["source_text"] == "x=1是重根。"

    # 改语速后生成新版本
    client.patch(f"/api/v1/segments/{project['segments'][0]['id']}", json={"speed": 1.2})
    wait_job(client, client.post(f"/api/v1/projects/{pid}/generate", json={}).json()["id"])

    for fmt, ctype in (("wav", "audio/wav"), ("mp3", "audio/mpeg"), ("zip", "application/zip")):
        r = client.post(f"/api/v1/projects/{pid}/export?format={fmt}")
        assert r.status_code == 200, r.text
        assert r.headers["content-type"].startswith(ctype)
        assert len(r.content) > 1000


def test_export_requires_audio(client):
    project = client.post(
        "/api/v1/projects", json={"title": "t", "segments": [{"text": "你好。"}]}
    ).json()
    r = client.post(f"/api/v1/projects/{project['id']}/export")
    assert r.status_code == 400


def test_cancel_queued_job(client):
    from app.workers.generation import get_worker

    worker = get_worker()
    worker.stop()  # 停掉工作线程，让任务停在排队状态
    project = client.post(
        "/api/v1/projects", json={"title": "t", "segments": [{"text": "你好。"}, {"text": "再见。"}]}
    ).json()
    job = client.post(f"/api/v1/projects/{project['id']}/generate", json={}).json()
    assert client.post(f"/api/v1/projects/{project['id']}/generate", json={}).status_code == 409
    cancelled = client.post(f"/api/v1/jobs/{job['id']}/cancel").json()
    assert cancelled["status"] == "cancelled"
    assert all(i["status"] == "cancelled" for i in cancelled["items"])
    segs = client.get(f"/api/v1/projects/{project['id']}").json()["segments"]
    assert all(s["status"] == "pending" for s in segs)


def test_queue_other_segments_while_busy(client):
    from app.workers.generation import get_worker

    get_worker().stop()  # 任务停在排队状态
    project = client.post(
        "/api/v1/projects",
        json={"title": "t", "segments": [{"text": "一。"}, {"text": "二。"}, {"text": "三。"}]},
    ).json()
    a, b, c = (s["id"] for s in project["segments"])
    first = client.post(f"/api/v1/segments/{a}/regenerate")
    assert first.status_code == 202
    # 别的片段可以排队；同一片段、整篇都不行
    assert client.post(f"/api/v1/segments/{b}/regenerate").status_code == 202
    gen = f"/api/v1/projects/{project['id']}/generate"
    assert client.post(f"/api/v1/segments/{a}/regenerate").status_code == 409
    assert client.post(gen, json={"segment_ids": [a, c]}).status_code == 409
    assert client.post(gen, json={}).status_code == 409
    assert client.post(gen, json={"segment_ids": [c]}).status_code == 202
    # 取消后这一段又可以生成；删除文稿仍要等全部任务结束
    client.post(f"/api/v1/jobs/{first.json()['id']}/cancel")
    assert client.post(f"/api/v1/segments/{a}/regenerate").status_code == 202
    assert client.delete(f"/api/v1/projects/{project['id']}").status_code == 409


def test_reading_entries_and_subject(client):
    # 读法替换词条：不需要拼音，按整词替换
    r = client.post("/api/v1/dictionary", json={"word": "PLC", "kind": "reading", "reading": "P L C"})
    assert r.status_code == 201 and r.json()["pinyin"] == ""
    assert client.post("/api/v1/dictionary", json={"word": "ABC", "kind": "reading"}).status_code == 400
    assert client.post("/api/v1/dictionary", json={"word": "X", "kind": "reading", "reading": "X"}).status_code == 400
    out = client.post("/api/v1/text/normalize", json={"text": "用PLCX控制，PLC编程"}).json()
    assert out["text"] == "用P L C X控制，P L C编程"
    # 改成拼音类型时必须给拼音
    eid = r.json()["id"]
    assert client.patch(f"/api/v1/dictionary/{eid}", json={"kind": "pinyin"}).status_code == 400
    exported = client.get("/api/v1/dictionary/export").json()
    assert {"word": "PLC", "kind": "reading", "reading": "P L C"}.items() <= next(
        e for e in exported if e["word"] == "PLC"
    ).items()

    # 学科：同一个符号按学科读
    assert client.post("/api/v1/text/normalize", json={"text": "R1∥R2"}).json()["text"] == "R一平行于R二"
    elec = client.post("/api/v1/text/normalize", json={"text": "R1∥R2", "subject": "electrical"}).json()
    assert elec["text"] == "R一并R二"
    assert client.post("/api/v1/text/normalize", json={"text": "x", "subject": "chem"}).status_code == 422

    project = client.post(
        "/api/v1/projects",
        json={"title": "电路", "subject": "electrical", "segments": [{"text": "R1∥R2", "source_text": "R1∥R2"}]},
    ).json()
    assert project["subject"] == "electrical"
    seg = project["segments"][0]
    patched = client.patch(f"/api/v1/segments/{seg['id']}", json={"text": "5Ω", "renormalize": True}).json()
    assert patched["text"] == "五欧"
    project = client.patch(f"/api/v1/projects/{project['id']}", json={"subject": "math"}).json()
    assert project["subject"] == "math"


def test_add_missing_columns(tmp_path):
    import sqlite3

    from app.core.db import init_engine

    db = tmp_path / "old.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE pronunciation_entries (id INTEGER PRIMARY KEY, word VARCHAR(50) UNIQUE, "
                "pinyin VARCHAR(200), category VARCHAR(50), note TEXT, enabled BOOLEAN, priority INTEGER)")
    con.execute("INSERT INTO pronunciation_entries VALUES (1, '重根', 'chong2 gen1', '数学', '', 1, 0)")
    con.commit()
    con.close()
    engine = init_engine(db)
    with engine.connect() as conn:
        row = conn.exec_driver_sql("SELECT kind, reading FROM pronunciation_entries").one()
    assert tuple(row) == ("pinyin", "")


def test_web_index_not_cached(client):
    """升级后浏览器要拿到新的 index.html；带哈希的 assets 可长期缓存。"""
    r = client.get("/")
    if r.headers.get("content-type", "").startswith("application/json"):
        return  # 未构建网页
    assert r.headers["cache-control"] == "no-cache"
    asset = next(iter(re.findall(r"(assets/[^\"]+\.js)", r.text)), None)
    assert asset and "immutable" in client.get("/" + asset).headers["cache-control"]


def test_old_audio_rows_without_qc(client):
    """早期数据库里 qc 等列是后来加的，旧音频记录为 NULL，不能让文稿打不开。"""
    from sqlalchemy import update

    from app.core.db import session_scope
    from app.models import SegmentAudio

    project = client.post("/api/v1/projects", json={"title": "旧", "segments": [{"text": "你好。"}]}).json()
    wait_job(client, client.post(f"/api/v1/projects/{project['id']}/generate", json={}).json()["id"])
    with session_scope() as s:
        s.execute(update(SegmentAudio).values(qc=None, warnings=None))
        s.commit()
    assert client.get(f"/api/v1/projects/{project['id']}").status_code == 200
    assert client.get("/api/v1/projects").status_code == 200


def test_project_groups(client):
    """项目：把文稿分组；批量移动不改修改时间；按标题前缀建议分组；删除项目文稿保留。"""
    titles = ["金丝猴乐乐·试配·果果", "金丝猴乐乐·试配·甜甜", "物理-第1讲", "物理-第2讲", "单独一篇", "数学：函数"]
    ids = [client.post("/api/v1/projects", json={"title": t}).json()["id"] for t in titles]
    before = {p["id"]: p["updated_at"] for p in client.get("/api/v1/projects").json()}

    sug = client.get("/api/v1/groups/suggestions").json()
    assert [(s["name"], s["project_ids"]) for s in sug] == [("物理", ids[2:4]), ("金丝猴乐乐", ids[:2])]

    g = client.post("/api/v1/groups", json={"name": " 金丝猴乐乐 "}).json()
    assert g["name"] == "金丝猴乐乐" and g["project_count"] == 0
    assert client.post("/api/v1/groups", json={"name": "金丝猴乐乐"}).status_code == 409
    # 已有同名项目：建议直接归进去
    assert next(s for s in client.get("/api/v1/groups/suggestions").json() if s["name"] == "金丝猴乐乐")["group_id"] == g["id"]

    groups = client.post("/api/v1/projects/move", json={"project_ids": ids[:2], "group_id": g["id"]}).json()
    assert groups[0]["project_count"] == 2
    listed = client.get("/api/v1/projects").json()
    assert {p["id"]: p["updated_at"] for p in listed} == before  # 只是整理，不改修改时间，列表顺序不变
    assert [p["id"] for p in client.get(f"/api/v1/projects?group_id={g['id']}").json()] == sorted(ids[:2], reverse=True)
    assert {p["id"] for p in client.get("/api/v1/projects?ungrouped=true").json()} == set(ids[2:])
    assert client.post("/api/v1/projects/move", json={"project_ids": [99999], "group_id": g["id"]}).status_code == 404
    assert client.post("/api/v1/projects/move", json={"project_ids": ids[:1], "group_id": 999}).status_code == 404

    # 新建时直接归到项目；不存在的项目拒绝
    p = client.post("/api/v1/projects", json={"title": "第 3 集", "group_id": g["id"]}).json()
    assert p["group_id"] == g["id"]
    assert client.post("/api/v1/projects", json={"title": "x", "group_id": 999}).status_code == 400
    assert client.patch(f"/api/v1/projects/{p['id']}", json={"group_id": None}).json()["group_id"] is None

    # 改名、删除：文稿保留，变为未分组
    assert client.patch(f"/api/v1/groups/{g['id']}", json={"name": "乐乐剧场"}).json()["name"] == "乐乐剧场"
    assert client.delete(f"/api/v1/groups/{g['id']}").status_code == 204
    assert client.get("/api/v1/groups").json() == []
    assert all(x["group_id"] is None for x in client.get("/api/v1/projects").json())


def test_group_workspace(client):
    """项目工作台：顺序、默认设置、汇总、上一篇/下一篇。"""
    voice = client.post("/api/v1/voices", json={"name": "解说", "consent_note": "本人授权"}).json()
    g = client.post("/api/v1/groups", json={"name": "ICU科普"}).json()

    # 默认设置：没指定的项用项目的，指定了的不变
    r = client.patch(f"/api/v1/groups/{g['id']}", json={
        "description": " 面向家属的 ICU 介绍动画 ", "default_voice_id": voice["id"], "default_kind": "drama",
        "default_subject": "general", "default_engine_id": "mock"})
    assert r.status_code == 200, r.text
    assert r.json()["description"] == "面向家属的 ICU 介绍动画" and r.json()["default_kind"] == "drama"
    assert client.patch(f"/api/v1/groups/{g['id']}", json={"default_voice_id": 999}).status_code == 400
    assert client.patch(f"/api/v1/groups/{g['id']}", json={"default_engine_id": "nope"}).status_code == 400
    assert client.patch(f"/api/v1/groups/{g['id']}", json={"name": None}).status_code == 400

    a = client.post("/api/v1/projects", json={"title": "片头", "group_id": g["id"]}).json()
    assert (a["voice_id"], a["kind"], a["engine_id"]) == (voice["id"], "drama", "mock")
    b = client.post("/api/v1/projects", json={"title": "什么是ICU", "group_id": g["id"], "kind": "lecture"}).json()
    assert b["kind"] == "lecture" and b["voice_id"] == voice["id"]
    loose = client.post("/api/v1/projects", json={"title": "散稿"}).json()
    assert loose["voice_id"] is None and loose["neighbors"] is None and loose["group_name"] is None
    # 移进来的排在最后
    client.post("/api/v1/projects/move", json={"project_ids": [loose["id"]], "group_id": g["id"]})
    detail = client.get(f"/api/v1/groups/{g['id']}").json()
    assert [p["id"] for p in detail["projects"]] == [a["id"], b["id"], loose["id"]]
    assert client.get("/api/v1/groups/999").status_code == 404
    assert client.get("/api/v1/groups/suggestions").status_code == 200  # 不被 /groups/{id} 挡住

    # 上一篇/下一篇
    mid = client.get(f"/api/v1/projects/{b['id']}").json()
    assert mid["group_name"] == "ICU科普"
    assert mid["neighbors"] == {"index": 2, "total": 3, "prev": {"id": a["id"], "title": "片头"},
                                "next": {"id": loose["id"], "title": "散稿"}}

    # 调整顺序：不改修改时间；列表不完整时拒绝
    before = {p["id"]: p["updated_at"] for p in detail["projects"]}
    order = [loose["id"], a["id"], b["id"]]
    detail = client.put(f"/api/v1/groups/{g['id']}/order", json={"project_ids": order}).json()
    assert [p["id"] for p in detail["projects"]] == order
    assert {p["id"]: p["updated_at"] for p in detail["projects"]} == before
    assert client.put(f"/api/v1/groups/{g['id']}/order", json={"project_ids": order[:2]}).status_code == 409
    assert client.put(f"/api/v1/groups/{g['id']}/order", json={"project_ids": [*order[:2], order[0]]}).status_code == 409
    first = client.get(f"/api/v1/projects/{loose['id']}").json()["neighbors"]
    assert first["index"] == 1 and first["prev"] is None and first["next"]["id"] == a["id"]

    # 汇总：生成后有片段数、已生成数和时长
    client.put(f"/api/v1/projects/{b['id']}/segments", json={"segments": [{"text": "这里是重症监护室。"}, {"text": "家属请在外等候。"}]})
    wait_job(client, client.post(f"/api/v1/projects/{b['id']}/generate", json={}).json()["id"])
    card = next(x for x in client.get("/api/v1/groups").json() if x["id"] == g["id"])
    assert (card["project_count"], card["segment_count"], card["done_count"]) == (3, 2, 2)
    assert card["duration"] > 0 and card["updated_at"]
    detail = client.get(f"/api/v1/groups/{g['id']}").json()
    doc = next(p for p in detail["projects"] if p["id"] == b["id"])
    assert doc["duration"] == pytest.approx(card["duration"], abs=0.01)
    assert detail["duration"] == card["duration"]

    # 移出项目再移回：排到最后
    client.patch(f"/api/v1/projects/{loose['id']}", json={"group_id": None})
    client.patch(f"/api/v1/projects/{loose['id']}", json={"group_id": g["id"]})
    assert [p["id"] for p in client.get(f"/api/v1/groups/{g['id']}").json()["projects"]][-1] == loose["id"]


def test_group_dictionary_and_roles(client):
    """项目专用读音（只在本项目生效、优先于全局）、用到已有片段；项目共用的角色。"""
    g = client.post("/api/v1/groups", json={"name": "ICU科普"}).json()
    gid = g["id"]
    base = f"/api/v1/groups/{gid}/dictionary"
    drafts = client.post("/api/v1/text/preprocess", json={"text": "用ECMO求重根。\n家属请等候。", "use_llm": False}).json()
    doc = client.post("/api/v1/projects", json={"title": "第1集", "group_id": gid, "segments": drafts["segments"]}).json()
    seg = doc["segments"][0]
    assert seg["text"] == "用E C M O求重根。"  # 建文稿时还没有项目读音
    assert seg["pronunciations"] == [{"word": "重根", "pinyin": "chong2 gen1"}]  # 全局种子词典

    r = client.post(base, json={"word": "ECMO", "kind": "reading", "reading": "一克膜", "note": "临床习惯读法"})
    assert r.status_code == 201, r.text
    assert r.json()["segment_count"] == 1 and r.json()["global_entry"] is None
    over = client.post(base, json={"word": "重根", "pinyin": "zhong4 gen1", "note": "测试覆盖全局"}).json()
    assert over["global_entry"] == "chong2 gen1"
    assert client.post(base, json={"word": "ECMO", "kind": "reading", "reading": "x"}).status_code == 409
    assert client.post(base, json={"word": "重根", "pinyin": "zz"}).status_code == 400
    assert client.post("/api/v1/groups/999/dictionary", json={"word": "a", "kind": "reading", "reading": "b"}).status_code == 404

    # 预处理、单段规范化：带项目时项目优先，不带时只有全局
    pre = client.post("/api/v1/text/preprocess", json={"text": "用ECMO求重根。", "use_llm": False, "group_id": gid}).json()
    assert pre["segments"][0]["text"] == "用一克膜求重根。"
    assert pre["segments"][0]["pronunciations"] == [{"word": "重根", "pinyin": "zhong4 gen1"}]
    plain = client.post("/api/v1/text/normalize", json={"text": "用ECMO求重根。"}).json()
    assert plain["text"] == "用E C M O求重根。" and plain["pronunciations"][0]["pinyin"] == "chong2 gen1"

    # 生成后用到已有片段：只动含词条的片段，变了的变成待重新生成
    wait_job(client, client.post(f"/api/v1/projects/{doc['id']}/generate", json={}).json()["id"])
    out = client.post(f"{base}/apply").json()
    assert out == {"checked": 1, "updated": 1, "project_ids": [doc["id"]]}
    segs = client.get(f"/api/v1/projects/{doc['id']}").json()["segments"]
    assert segs[0]["text"] == "用一克膜求重根。" and segs[0]["pronunciations"] == [{"word": "重根", "pinyin": "zhong4 gen1"}]
    assert segs[0]["audio_stale"] is True and segs[1]["audio_stale"] is False
    assert client.post(f"{base}/apply").json()["updated"] == 0  # 再用一次没有变化

    # 停用、改、删
    e = client.patch(f"{base}/{over['id']}", json={"enabled": False}).json()
    assert e["enabled"] is False
    assert client.patch(f"{base}/{over['id']}", json={"word": "ECMO"}).status_code == 409
    assert client.delete(f"{base}/{over['id']}").status_code == 204
    assert [x["word"] for x in client.get(base).json()] == ["ECMO"]
    other = client.post("/api/v1/groups", json={"name": "别的项目"}).json()
    assert client.delete(f"/api/v1/groups/{other['id']}/dictionary/{r.json()['id']}").status_code == 404

    # 项目共用的角色：各篇共用、按项目统计段数；删除后台词改为旁白
    voice = client.post("/api/v1/voices", json={"name": "医生音色", "consent_note": "授权"}).json()
    roles = f"/api/v1/groups/{gid}/roles"
    doctor = client.post(roles, json={"name": " 医生 ", "voice_id": voice["id"]}).json()
    assert doctor["name"] == "医生" and doctor["shared"] is True
    assert client.post(roles, json={"name": "医生"}).status_code == 409
    assert client.post(roles, json={"name": "护士", "voice_id": 999}).status_code == 400
    d2 = client.post("/api/v1/projects", json={"title": "第2集", "group_id": gid, "kind": "drama"}).json()
    client.put(f"/api/v1/projects/{d2['id']}/segments", json={"segments": [{"text": "你好。", "role_name": "医生"}]})
    assert {r["name"] for r in client.get(f"/api/v1/projects/{d2['id']}/roles").json()} == {"医生"}  # 文稿里用的就是项目角色
    assert client.get(roles).json()[0]["segment_count"] == 1
    assert client.patch(f"{roles}/{doctor['id']}", json={"name": "主治医生"}).json()["name"] == "主治医生"
    assert client.delete(f"{roles}/{doctor['id']}").status_code == 204
    assert client.get(f"/api/v1/projects/{d2['id']}").json()["segments"][0]["role_id"] is None
    assert client.delete(f"/api/v1/groups/{other['id']}/roles/{doctor['id']}").status_code == 404

    # 删除项目：项目读音一起删掉
    client.delete(f"/api/v1/groups/{gid}")
    from app.core.db import SessionLocal
    from app.models import GroupPronunciation
    with SessionLocal() as s:
        assert s.query(GroupPronunciation).count() == 0
