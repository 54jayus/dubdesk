"""情景剧多角色：剧本识别、角色接口、按角色选音色生成、MCP 写回、导出说话人、删除项目时保留角色。"""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

import jsonschema

from app.services.text.speakers import parse_script, removable_parts
from tests.conftest import wait_job
from tests.test_mcp import _call, _rpc
from tests.test_ops import _voice

SCHEMA = json.loads((Path(__file__).resolve().parents[2] / "shared" / "export.schema.json").read_text(encoding="utf-8"))
SCRIPT = "张三：你怎么才来？\n李四（小声）：路上堵车了。\n（门响）\n两人走进会议室。\n旁白：会议开始了。"


def test_parse_script():
    r = parse_script(SCRIPT)
    assert [(x.role, x.text, x.direction) for x in r.lines] == [
        ("张三", "你怎么才来？", None), ("李四", "路上堵车了。", "小声"),
        (None, "两人走进会议室。", None), (None, "会议开始了。", None),
    ]
    assert r.speakers == ["张三", "李四"]
    assert "（门响）" in r.removed and "张三：" in removable_parts(SCRIPT)
    # 普通句子里的冒号不当成说话人
    for line in ("注意：这道题有两个解。", "他低声说：快走。", "妈妈问道：吃了吗？"):
        assert parse_script(line).lines[0].role is None
    assert parse_script("小明：好的。").lines[0].role == "小明"
    assert parse_script("他说：好的。").lines[0].role is None


def test_drama_preprocess(client):
    pre = client.post("/api/v1/text/preprocess", json={"text": SCRIPT, "use_llm": False, "kind": "drama"}).json()
    segs = pre["segments"]
    assert [s["role_name"] for s in segs] == ["张三", "李四", None, None]
    assert segs[0]["source_text"] == "你怎么才来？" and "张三" not in segs[0]["text"]
    assert segs[1]["emo_mode"] == "text" and "小声" in segs[1]["emo_text"]
    # 讲课模式不拆说话人
    lecture = client.post("/api/v1/text/preprocess", json={"text": SCRIPT, "use_llm": False}).json()
    assert all(s.get("role_name") is None for s in lecture["segments"])


def _drama(client, **extra):
    pre = client.post("/api/v1/text/preprocess", json={"text": SCRIPT, "use_llm": False, "kind": "drama"}).json()
    return client.post("/api/v1/projects", json={
        "title": "第 1 集", "original_text": SCRIPT, "kind": "drama", "segments": pre["segments"], **extra,
    }).json()


def test_roles_api_and_generation(client):
    narrator, a, b = _voice(client, "旁白"), _voice(client, "男声"), _voice(client, "女声")
    p = _drama(client, voice_id=narrator["id"])
    pid = p["id"]
    assert p["kind"] == "drama"
    roles = {r["name"]: r for r in p["roles"]}
    assert set(roles) == {"张三", "李四"} and roles["张三"]["segment_count"] == 1 and roles["张三"]["voice_id"] is None
    assert [s["role_id"] for s in p["segments"]] == [roles["张三"]["id"], roles["李四"]["id"], None, None]

    # 角色没有音色：不能生成（否则会用旁白的声音念台词）
    r = client.post(f"/api/v1/projects/{pid}/generate", json={})
    assert r.status_code == 400 and "张三" in r.json()["detail"] and "李四" in r.json()["detail"]

    assert client.patch(f"/api/v1/projects/{pid}/roles/{roles['张三']['id']}", json={"voice_id": a["id"]}).status_code == 200
    assert client.patch(f"/api/v1/projects/{pid}/roles/{roles['李四']['id']}",
                        json={"voice_id": b["id"], "name": "张三"}).status_code == 409
    assert client.patch(f"/api/v1/projects/{pid}/roles/{roles['李四']['id']}", json={"voice_id": b["id"]}).status_code == 200
    assert client.post(f"/api/v1/projects/{pid}/roles", json={"name": "张三"}).status_code == 409
    wang = client.post(f"/api/v1/projects/{pid}/roles", json={"name": "王五"}).json()
    assert wang["segment_count"] == 0

    job = client.post(f"/api/v1/projects/{pid}/generate", json={}).json()
    assert wait_job(client, job["id"])["status"] == "completed"

    # 改说话人：换成王五（没音色）后片段待重新生成；改成旁白用 null
    seg = p["segments"][0]
    out = client.patch(f"/api/v1/segments/{seg['id']}", json={"role_id": wang["id"]}).json()
    assert out["role_id"] == wang["id"]
    assert client.patch(f"/api/v1/segments/{seg['id']}", json={"role_id": 99999}).status_code == 400
    assert client.patch(f"/api/v1/segments/{seg['id']}", json={"role_id": None}).json()["role_id"] is None
    client.patch(f"/api/v1/segments/{seg['id']}", json={"role_id": roles["张三"]["id"]})

    # 删除角色：片段改为旁白
    assert client.delete(f"/api/v1/projects/{pid}/roles/{wang['id']}").status_code == 204
    assert {r["name"] for r in client.get(f"/api/v1/projects/{pid}/roles").json()} == {"张三", "李四"}


def test_export_speakers(client):
    narrator, a, b = _voice(client, "旁白"), _voice(client, "男声"), _voice(client, "女声")
    p = _drama(client, voice_id=narrator["id"])
    for r, v in zip(sorted(p["roles"], key=lambda r: r["name"] != "张三"), (a, b), strict=True):
        client.patch(f"/api/v1/projects/{p['id']}/roles/{r['id']}", json={"voice_id": v["id"]})
    job = client.post(f"/api/v1/projects/{p['id']}/generate", json={}).json()
    assert wait_job(client, job["id"])["status"] == "completed"
    r = client.post(f"/api/v1/projects/{p['id']}/export?format=package")
    assert r.status_code == 200, r.text
    m = json.loads(zipfile.ZipFile(io.BytesIO(r.content)).read("manifest.json"))
    jsonschema.validate(m, SCHEMA)
    assert m["project"]["kind"] == "drama" and m["project"]["voice"]["name"] == "旁白"
    assert [s["speaker"] for s in m["segments"]] == ["张三", "李四", None, None]
    assert m["roles"] == [{"name": "张三", "voice": {"id": a["id"], "name": "男声"}, "segments": [1]},
                          {"name": "李四", "voice": {"id": b["id"], "name": "女声"}, "segments": [2]}]


def test_group_roles_shared_and_unshared_on_delete(client):
    g = client.post("/api/v1/groups", json={"name": "乐乐剧场"}).json()
    p1 = _drama(client, group_id=g["id"])
    p2 = _drama(client, group_id=g["id"])
    # 同一项目的各集共用角色：第二集不会再建一个张三
    assert {r["id"] for r in p1["roles"]} == {r["id"] for r in p2["roles"]}
    assert all(r["shared"] for r in p1["roles"])
    v = _voice(client, "男声")
    zs = next(r for r in p1["roles"] if r["name"] == "张三")
    client.patch(f"/api/v1/projects/{p1['id']}/roles/{zs['id']}", json={"voice_id": v["id"]})
    assert next(r for r in client.get(f"/api/v1/projects/{p2['id']}/roles").json() if r["name"] == "张三")["voice_id"] == v["id"]

    # 删除项目：角色复制到各篇文稿上，音色和片段的说话人都保留
    assert client.delete(f"/api/v1/groups/{g['id']}").status_code == 204
    for pid in (p1["id"], p2["id"]):
        p = client.get(f"/api/v1/projects/{pid}").json()
        roles = {r["name"]: r for r in p["roles"]}
        assert set(roles) == {"张三", "李四"} and not roles["张三"]["shared"]
        assert roles["张三"]["voice_id"] == v["id"]
        assert p["segments"][0]["role_id"] == roles["张三"]["id"]
    # 两篇各有一份，不再共用
    ids1 = {r["id"] for r in client.get(f"/api/v1/projects/{p1['id']}/roles").json()}
    ids2 = {r["id"] for r in client.get(f"/api/v1/projects/{p2['id']}/roles").json()}
    assert not ids1 & ids2


def test_snapshot_restore_keeps_roles(client):
    p = _drama(client)
    role_ids = [s["role_id"] for s in p["segments"]]
    client.put(f"/api/v1/projects/{p['id']}/segments", json={"segments": [{"text": "全部改成旁白。"}]})
    restored = client.post(f"/api/v1/projects/{p['id']}/segments/restore").json()
    assert [s["role_id"] for s in restored["segments"]] == role_ids


def test_mcp_drama(client):
    narrator, a = _voice(client, "旁白"), _voice(client, "男声")
    err, created = _call(client, "create_project", title="短剧", text=SCRIPT, kind="drama", voice_id=narrator["id"])
    assert not err and created["kind"] == "drama" and {r["name"] for r in created["roles"]} == {"张三", "李四"}
    pid = created["id"]
    # AI 分段：台词里不带说话人，「张三：」（门响）省略不算遗漏；新角色自动新建
    err, out = _call(client, "set_segments", project_id=pid, segments=[
        {"text": "你怎么才来？", "role": "张三"},
        {"text": "路上堵车了。", "role": "李四", "emotion_text": "小声地说"},
        {"text": "两人走进会议室。"},
        {"text": "会议开始了。", "role": "王五"},
    ])
    assert not err, out
    assert out["new_roles"][0]["name"] == "王五"
    assert "王五" in out["next"] and "set_role" in out["next"]
    err, msg = _call(client, "generate", project_id=pid)
    assert err and "角色「张三」" in msg

    r = _rpc(client, "tools/call", {"name": "list_roles", "arguments": {"project_id": pid}}).json()["result"]
    roles = r["structuredContent"]["result"]
    assert {r["name"]: r["segment_count"] for r in roles} == {"张三": 1, "李四": 1, "王五": 1}
    err, r = _call(client, "set_role", project_id=pid, name="张三", voice_id=a["id"])
    assert not err and r["voice_id"] == a["id"] and not r["created"]
    err, r = _call(client, "set_role", project_id=pid, name="王五", new_name="老王")
    assert not err and r["name"] == "老王"
    err, msg = _call(client, "set_role", project_id=pid, name="没有的人", new_name="x")
    assert err

    err, proj = _call(client, "get_project", project_id=pid)
    seg_roles = [s.get("role") for s in proj["segments"]]
    assert seg_roles == ["张三", "李四", None, "老王"]
    err, seg = _call(client, "update_segment", segment_id=proj["segments"][3]["id"], role="")
    assert not err and "role" not in seg
    err, seg = _call(client, "update_segment", segment_id=proj["segments"][2]["id"], role="张三")
    assert not err and seg["role"] == "张三"


def test_move_merges_same_name_roles(client):
    """文稿移进已有同名角色的项目：合并成一个角色，不出现两个「张三」。"""
    a, b = _voice(client, "男声"), _voice(client, "女声")
    g = client.post("/api/v1/groups", json={"name": "乐乐剧场"}).json()
    ep1 = _drama(client, group_id=g["id"])
    zs = next(r for r in ep1["roles"] if r["name"] == "张三")
    client.patch(f"/api/v1/projects/{ep1['id']}/roles/{zs['id']}", json={"voice_id": a["id"]})

    # 没归项目的一集：自己的张三（另选了音色）、李四（有音色，项目里的李四没有）、王五（项目里没有）
    solo = _drama(client)
    roles = {r["name"]: r for r in solo["roles"]}
    client.patch(f"/api/v1/projects/{solo['id']}/roles/{roles['张三']['id']}", json={"voice_id": b["id"]})
    client.patch(f"/api/v1/projects/{solo['id']}/roles/{roles['李四']['id']}", json={"voice_id": b["id"]})
    client.post(f"/api/v1/projects/{solo['id']}/roles", json={"name": "王五"})

    assert client.post("/api/v1/projects/move", json={"project_ids": [solo["id"]], "group_id": g["id"]}).status_code == 200
    p = client.get(f"/api/v1/projects/{solo['id']}").json()
    merged = {r["name"]: r for r in p["roles"]}
    assert sorted(r["name"] for r in p["roles"]) == ["张三", "李四", "王五"]
    assert all(r["shared"] for r in p["roles"])
    group_roles = {r["name"]: r for r in client.get(f"/api/v1/projects/{ep1['id']}/roles").json()}
    assert merged["张三"]["id"] == group_roles["张三"]["id"]
    assert merged["张三"]["voice_id"] == a["id"]  # 项目里已选的音色为准
    assert merged["李四"]["voice_id"] == b["id"]  # 项目里还没选，沿用这一集的
    assert "王五" in group_roles  # 新角色挪进项目，其他各集也能用
    assert p["segments"][0]["role_id"] == merged["张三"]["id"]

    # 再移出项目：项目共用的角色复制到这一集上，原项目照常
    client.patch(f"/api/v1/projects/{solo['id']}", json={"group_id": None})
    p = client.get(f"/api/v1/projects/{solo['id']}").json()
    assert sorted(r["name"] for r in p["roles"]) == ["张三", "李四"] and not any(r["shared"] for r in p["roles"])
    assert {r["name"]: r["voice_id"] for r in p["roles"]} == {"张三": a["id"], "李四": b["id"]}
    assert {r["id"] for r in p["roles"]}.isdisjoint(r["id"] for r in group_roles.values())
    assert p["segments"][1]["role_id"] == next(r["id"] for r in p["roles"] if r["name"] == "李四")
    assert len(client.get(f"/api/v1/projects/{ep1['id']}/roles").json()) == 3
