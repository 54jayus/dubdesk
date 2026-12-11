"""交付包：片段对应页码、时间轴清单、字幕，以及清单符合 shared/export.schema.json。"""

from __future__ import annotations

import io
import json
import wave
import zipfile
from pathlib import Path

import jsonschema

from app.services.export import _cue_lines, _srt_time
from app.services.text.sections import assign_sections, source_check
from tests.conftest import wait_job
from tests.test_ops import _voice

SCHEMA = json.loads((Path(__file__).resolve().parents[2] / "shared" / "export.schema.json").read_text(encoding="utf-8"))

SCRIPT = "\n".join([
    "《共射静态分析》",
    "【第 1 页】", "同学们好。今天学习静态分析。",
    "【第 2 页】", "所谓静态，就是ui等于零的时候。",
    "【第 3 页】", "IBQ约等于Vcc除以Rb。", "ICQ=β倍的IBQ。",
])


def test_assign_sections():
    segs = ["同学们好。", "今天学习静态分析。所谓静态，", "就是ui等于零的时候。", "IBQ约等于Vcc除以Rb。", "ICQ=β倍的IBQ。"]
    sections, owners = assign_sections(SCRIPT, segs)
    assert [s.label for s in sections] == ["第 1 页", "第 2 页", "第 3 页"]
    assert owners == [1, 1, 2, 3, 3]  # 跨页的片段按开头所在的页
    # 自然口语模式改写过、对不上的片段沿用前一段的页
    _s, owners = assign_sections(SCRIPT, ["同学们好。", "完全不同的一句话", "ICQ=β倍的IBQ。"])
    assert owners == [1, 1, 3]
    assert assign_sections("没有页码标记的文稿。", ["没有页码标记的文稿。"]) == ([], [None])


def test_source_check():
    segs = ("同学们好。今天学习静态分析。", "所谓静态，就是ui等于零的时候。", "IBQ约等于Vcc除以Rb。", "ICQ=β倍的IBQ。")
    pages, coverage, inline = source_check(SCRIPT, segs)
    assert pages == 3 and coverage is not None and coverage > 0.85 and inline == ()
    # 原文后来加了一大段，片段没跟上：覆盖率明显下降
    _p, low, _i = source_check(SCRIPT + "\n" + "后面又加了很长的一段新内容，还没有重新预处理过，所以片段里完全没有。" * 2, segs)
    assert low is not None and low < 0.7
    # 页码标记写在句子里：不会分页，单独列出来提醒
    _p, _c, inline = source_check("开场白。【第 2 页】接着讲。\n【第 3 页】\n结尾。", ())
    assert inline == ("【第 2 页】",)
    assert source_check("", ())[1] is None


def test_subtitle_lines():
    assert _cue_lines("同学们好。") == ["同学们好"]
    long = "判断工作区要找一个参照：临界饱和时的最大集电极电流ICS等于Vcc除以Rc，等于2毫安。"
    lines = _cue_lines(long)
    assert len(lines) > 1 and all(len(x) <= 28 for x in lines)
    assert "".join(lines).replace("：", "").replace("，", "") == long.rstrip("。").replace("：", "").replace("，", "")
    assert _srt_time(3725.5) == "01:02:05,500"


def _project_with_audio(client):
    voice = _voice(client)
    segs = ["同学们好。", "今天学习静态分析。", "所谓静态，就是ui等于零的时候。", "IBQ约等于Vcc除以Rb。", "ICQ=β倍的IBQ。"]
    project = client.post("/api/v1/projects", json={
        "title": "共射/静态", "original_text": SCRIPT, "voice_id": voice["id"], "subject": "electrical",
        "segments": [{"text": t, "pause_after_ms": 400} for t in segs],
    }).json()
    job = client.post(f"/api/v1/projects/{project['id']}/generate", json={}).json()
    assert wait_job(client, job["id"])["status"] == "completed"
    return project


def test_package(client):
    project = _project_with_audio(client)
    r = client.post(f"/api/v1/projects/{project['id']}/export?format=package")
    assert r.status_code == 200, r.text
    zf = zipfile.ZipFile(io.BytesIO(r.content))
    names = set(zf.namelist())
    assert {"manifest.json", "subtitles.srt", "audio.wav"} <= names
    m = json.loads(zf.read("manifest.json"))
    jsonschema.validate(m, SCHEMA)
    assert m["format"] == "dubdesk.export" and m["version"] == 1
    assert m["project"]["title"] == "共射/静态" and m["project"]["voice"]["name"] == "王老师"

    segs = m["segments"]
    assert [s["file"] for s in segs] == [f"segments/{i:03d}.wav" for i in range(1, 6)]
    assert all(s["file"] in names for s in segs)
    assert [s["section"] for s in segs] == [1, 1, 2, 3, 3]
    assert segs[3]["text"] == "IBQ约等于Vcc除以Rb。" and segs[3]["spoken_text"] == project["segments"][3]["text"]
    detail = segs[3]["qc_detail"]  # 质检详情：测试环境没有 ASR
    assert detail["asr"] is None and detail["attempts"] == 1 and isinstance(detail["warnings"], list)
    # 时间：段与段之间正好隔开 pause_after，最后一段没有停顿、结束在音频末尾
    for a, b in zip(segs, segs[1:], strict=False):
        assert a["end"] > a["start"] and abs(b["start"] - (a["end"] + a["pause_after"])) < 0.002
    assert segs[-1]["pause_after"] == 0 and abs(segs[-1]["end"] - m["audio"]["duration"]) < 0.002
    with wave.open(io.BytesIO(zf.read("audio.wav"))) as w:
        assert abs(w.getnframes() / w.getframerate() - m["audio"]["duration"]) < 0.002
        assert w.getframerate() == m["audio"]["sample_rate"]

    # 各节首尾相接、覆盖整段音频，可直接用来切换课件页
    sec = m["sections"]
    assert [(s["label"], s["segments"]) for s in sec] == [("第 1 页", [1, 2]), ("第 2 页", [3]), ("第 3 页", [4, 5])]
    assert sec[0]["start"] == 0 and sec[-1]["end"] == m["audio"]["duration"]
    assert all(a["end"] == b["start"] for a, b in zip(sec, sec[1:], strict=False))
    assert sec[1]["start"] == segs[2]["start"]

    srt = zf.read("subtitles.srt").decode("utf-8")
    assert srt.startswith("1\n00:00:00,000 --> ") and "IBQ约等于Vcc除以Rb" in srt

    # 文稿接口的分页（网页按页显示用）与交付包一致
    p = client.get(f"/api/v1/projects/{project['id']}").json()
    by_index = {s["index"]: s["id"] for s in segs}
    assert [(s["index"], s["label"], s["segment_ids"]) for s in p["sections"]] == [
        (s["index"], s["label"], [by_index[i] for i in s["segments"]]) for s in sec
    ]
    # 导出后列表显示已导出；导出不算修改文稿
    assert p["exported_at"] and p["updated_at"] == project["updated_at"]
    assert p["source_check"]["pages"] == 3 and p["source_check"]["coverage"] > 0.85
    item = next(x for x in client.get("/api/v1/projects").json() if x["id"] == project["id"])
    assert item["exported_at"] and item["stale_count"] == 0 and item["done_count"] == 5


    # 时间轴接口返回同一份清单（不打包音频）
    t = client.get(f"/api/v1/projects/{project['id']}/timeline").json()
    assert {k: v for k, v in t.items() if k != "generated_at"} == {k: v for k, v in m.items() if k != "generated_at"}


def test_package_without_section_markers(client):
    """原文没有【第 N 页】标记：照常导出，sections 为空、每段 section 为 null（曾因此报错）。"""
    voice = _voice(client)
    project = client.post("/api/v1/projects", json={
        "title": "无分页", "original_text": "同学们好。今天学习静态分析。", "voice_id": voice["id"],
        "segments": [{"text": "同学们好。"}, {"text": "今天学习静态分析。"}],
    }).json()
    job = client.post(f"/api/v1/projects/{project['id']}/generate", json={}).json()
    assert wait_job(client, job["id"])["status"] == "completed"
    r = client.post(f"/api/v1/projects/{project['id']}/export?format=package")
    assert r.status_code == 200, r.text
    m = json.loads(zipfile.ZipFile(io.BytesIO(r.content)).read("manifest.json"))
    jsonschema.validate(m, SCHEMA)
    assert m["sections"] == [] and [s["section"] for s in m["segments"]] == [None, None]


def test_group_generate_and_package(client):
    """项目一键生成（只生成没生成和待重新生成的，跳过没法生成的）与项目交付包（每篇一个目录 + 整片）。"""
    g = client.post("/api/v1/groups", json={"name": "ICU/科普"}).json()
    gid = g["id"]
    mk = lambda title, segs, **kw: client.post("/api/v1/projects", json={  # noqa: E731
        "title": title, "group_id": gid, "segments": [{"text": t} for t in segs], **kw}).json()
    a = mk("片头", ["重症监护室，也叫ICU。"])
    b = mk("探视:须知", ["探视时间每天下午三点。", "请勿携带鲜花。"])
    empty = mk("片尾", [])
    drama = mk("对话", [], kind="drama")
    client.put(f"/api/v1/projects/{drama['id']}/segments", json={"segments": [{"text": "你好。", "role_name": "医生"}]})

    assert client.post(f"/api/v1/groups/{gid}/export").json()["detail"].startswith("以下文稿还没全部生成：「片头」")

    r = client.post(f"/api/v1/groups/{gid}/generate")
    assert r.status_code == 202, r.text
    out = r.json()
    assert [j["project_id"] for j in out["jobs"]] == [a["id"], b["id"]]
    assert {s["title"]: s["reason"] for s in out["skipped"]} == {"片尾": "还没分段", "对话": "角色「医生」还没有音色，请先在角色面板里选择"}
    for j in out["jobs"]:
        assert wait_job(client, j["id"])["status"] == "completed"
    assert client.get(f"/api/v1/groups/{gid}").json()["busy_project_ids"] == []
    again = client.post(f"/api/v1/groups/{gid}/generate").json()
    assert again["jobs"] == [] and again["up_to_date"] == 2

    # 只剩生成好的两篇：可以导出
    client.delete(f"/api/v1/projects/{empty['id']}")
    client.delete(f"/api/v1/projects/{drama['id']}")
    client.put(f"/api/v1/groups/{gid}/order", json={"project_ids": [b["id"], a["id"]]})
    r = client.post(f"/api/v1/groups/{gid}/export?gap_ms=500")
    assert r.status_code == 200, r.text
    assert "ICU" in r.headers["content-disposition"]
    zf = zipfile.ZipFile(io.BytesIO(r.content))
    names = set(zf.namelist())
    idx = json.loads(zf.read("project.json"))
    assert idx["format"] == "dubdesk.project-export" and idx["version"] == 1
    assert idx["project"]["name"] == "ICU/科普"
    docs = idx["documents"]
    assert [(d["title"], d["dir"]) for d in docs] == [("探视:须知", "01_探视须知/"), ("片头", "02_片头/")]
    for d in docs:  # 每篇目录里就是一份完整的单篇交付包
        m = json.loads(zf.read(d["manifest"]))
        jsonschema.validate(m, SCHEMA)
        assert {f"{d['dir']}audio.wav", f"{d['dir']}subtitles.srt"} <= names
        assert all(f"{d['dir']}{s['file']}" in names for s in m["segments"])
        assert abs(d["end"] - d["start"] - m["audio"]["duration"]) < 0.002
    # 整片：篇与篇之间隔 gap，总长等于 full.wav
    assert abs(docs[1]["start"] - (docs[0]["end"] + 0.5)) < 0.002 and docs[0]["start"] == 0
    full = idx["full"]
    assert full["gap"] == 0.5 and abs(full["duration"] - docs[-1]["end"]) < 0.002
    with wave.open(io.BytesIO(zf.read("full.wav"))) as w:
        assert abs(w.getnframes() / w.getframerate() - full["duration"]) < 0.002
    srt = zf.read("full.srt").decode("utf-8")
    assert srt.index("探视时间") < srt.index("重症监护室")
    assert _srt_time(docs[1]["start"]) in srt  # 第二篇的字幕从它在整片里的起点开始
    assert all(p["exported_at"] for p in client.get(f"/api/v1/groups/{gid}").json()["projects"])
    assert client.post("/api/v1/groups/999/export").status_code == 404
