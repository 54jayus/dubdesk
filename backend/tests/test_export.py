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
