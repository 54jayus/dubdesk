"""MCP 接入：鉴权、工具列表、分段写回的内容校验、删除音频前的确认、撤销。"""

from __future__ import annotations

import json

from tests.conftest import wait_job
from tests.test_ops import _voice

HEADERS = {"Accept": "application/json, text/event-stream", "MCP-Protocol-Version": "2025-06-18"}
TEXT = "同学们好。方程x²-2x+1=0有两个相等的实根。\n这就是重根。"


def _token(client) -> str:
    return client.get("/api/v1/settings/mcp").json()["token"]


def _rpc(client, method: str, params: dict | None = None, token: str | None = None, **headers):
    h = {**HEADERS, "Authorization": f"Bearer {token or _token(client)}", **headers}
    body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
    return client.post("/mcp", json=body, headers=h)


def _call(client, tool: str, /, **arguments):
    r = _rpc(client, "tools/call", {"name": tool, "arguments": arguments})
    assert r.status_code == 200, r.text
    result = r.json()["result"]
    text = result["content"][0]["text"]
    return result["isError"], (text if result["isError"] else json.loads(text))


def test_auth_required(client):
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
    assert client.post("/mcp", json=body, headers={**HEADERS, "Authorization": "Bearer wrong"}).status_code == 401
    # 网页口令不能当 MCP 令牌用
    assert client.post("/mcp", json=body, headers=HEADERS).status_code == 401
    # 浏览器发起的请求一律拒绝
    assert _rpc(client, "tools/list", Origin="http://evil.example").status_code == 403


def test_initialize_and_list(client):
    r = _rpc(client, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                    "clientInfo": {"name": "t", "version": "1"}})
    assert r.status_code == 200
    assert "DubDesk" in r.json()["result"]["instructions"]
    tools = {t["name"] for t in _rpc(client, "tools/list").json()["result"]["tools"]}
    assert {"get_guide", "get_project", "set_segments", "generate", "preview_reading"} <= tools
    # 设置页能看到工具和客户端配置
    s = client.get("/api/v1/settings/mcp").json()
    assert s["url"].endswith("/mcp") and len(s["tools"]) == len(tools)
    assert any(x["client"] == "opencode" and s["token"] in x["text"] for x in s["snippets"])


def test_disable_and_regenerate(client):
    old = _token(client)
    client.patch("/api/v1/settings/mcp", json={"enabled": False})
    assert _rpc(client, "tools/list", token=old).status_code == 503
    client.patch("/api/v1/settings/mcp", json={"enabled": True})
    new = client.post("/api/v1/settings/mcp/token").json()["token"]
    assert new != old
    assert _rpc(client, "tools/list", token=old).status_code == 401
    assert _rpc(client, "tools/list", token=new).status_code == 200


def test_preprocess_flow(client):
    err, created = _call(client, "create_project", title="测试", text=TEXT, subject="math")
    assert not err and created["segment_count"] >= 2
    pid = created["id"]

    # 改了内容：拒绝，并指出差异位置
    err, msg = _call(client, "set_segments", project_id=pid, segments=[
        {"text": "同学们好。"}, {"text": "方程x²-2x+1=0有两个相等的实数根。"}, {"text": "这就是重根。"}])
    assert err and "差异位置" in msg and "【多出：数】" in msg
    last = client.get("/api/v1/settings/mcp").json()["recent_calls"][0]
    assert last["tool"] == "set_segments" and not last["ok"]

    # 读音标注有误：分段照常写入，只跳过那几条标注，交回单独修正（不必重发全部分段）
    err, out = _call(client, "set_segments", project_id=pid, segments=[
        {"text": "同学们好。", "pronunciations": [{"word": "重根", "pinyin": "chong2 gen1"}]},
        {"text": "方程x²-2x+1=0有两个相等的实根。这就是重根。", "pronunciations": [
            {"word": "重根", "pinyin": "chong2"}, {"word": "实根", "pinyin": "shi2 gen1"}]}])
    assert not err and out["segment_count"] == 2
    skipped = out["skipped_pronunciations"]
    assert [x["index"] for x in skipped] == [0, 1, 1]
    assert "不在这一段的朗读文本里" in skipped[0]["problem"] and "重根" in skipped[1]["problem"]
    assert "实根" in skipped[2]["problem"] and "confirm_unhinted" in skipped[2]["problem"]  # 没有提示的锁定默认不采用
    seg = client.get(f"/api/v1/projects/{pid}").json()["segments"][1]
    assert seg["id"] == skipped[1]["segment_id"]
    assert all(p["word"] != "实根" and p["pinyin"] != "chong2" for p in seg["pronunciations"])
    err, msg = _call(client, "update_segment", segment_id=seg["id"], pronunciations=[{"word": "重根", "pinyin": "chong2"}])
    assert err and "重根" in msg  # 单独修改时仍然直接报错

    err, out = _call(client, "set_segments", project_id=pid, segments=[
        {"text": "同学们好。", "style": "explanation", "pause_after_ms": 600},
        {"text": "方程x²-2x+1=0有两个相等的实根。", "style": "reasoning", "notes": ["注意平方读法"]},
        {"text": "这就是重根。", "style": "emphasis", "speed": 0.9,
         "pronunciations": [{"word": "重根", "pinyin": "chong2 gen1"}]}])
    assert not err and out["segment_count"] == 3
    p = client.get(f"/api/v1/projects/{pid}").json()
    assert p["segments"][1]["text"] == "方程x的平方减二x加一等于零有两个相等的实根。"
    assert p["segments"][1]["warnings"][0] == "AI 提示：注意平方读法"
    assert p["segments"][2]["pronunciations"] == [{"word": "重根", "pinyin": "chong2 gen1"}]
    assert [x["source"] for x in p["snapshots"]] == ["ai", "ai"]  # 每次写回前都存快照

    # 撤销：恢复为上一次写回前的分段（第一次写回的两段）
    restored = client.post(f"/api/v1/projects/{pid}/segments/restore").json()
    assert len(restored["segments"]) == 2


def test_set_segments_may_omit_slide_headings(client):
    text = "\n".join(["【第 1 页】", "封面", "同学们好。", "【第 2 页】", "一、认识可控硅", "先看实物。"])
    err, created = _call(client, "create_project", title="讲稿", text=text)
    assert not err
    err, out = _call(client, "set_segments", project_id=created["id"], segments=[
        {"text": "同学们好。"}, {"text": "先看实物。"}])
    assert not err and out["segment_count"] == 2
    err, msg = _call(client, "set_segments", project_id=created["id"], segments=[{"text": "同学们好。"}])
    assert err and "【缺少：先看实物】" in msg


def test_discard_audio_needs_consent(client):
    voice = _voice(client)
    _err, created = _call(client, "create_project", title="生成", text="第一句。第二句。", voice_id=voice["id"])
    pid = created["id"]
    err, job = _call(client, "generate", project_id=pid)
    assert not err
    wait_job(client, job["job_id"])
    err, status = _call(client, "get_job", job_id=job["job_id"])
    assert status["status"] == "completed"

    segs = [{"text": "第一句。"}, {"text": "第二句。"}]
    err, msg = _call(client, "set_segments", project_id=pid, segments=segs)
    assert err and "征得用户同意" in msg
    err, out = _call(client, "set_segments", project_id=pid, segments=segs, discard_audio=True)
    assert not err and out["segment_count"] == 2


def test_tool_errors_are_readable(client):
    err, msg = _call(client, "get_project", project_id=9999)
    assert err and "文稿不存在" in msg
    _e, created = _call(client, "create_project", title="无音色", text="一句话。")
    err, msg = _call(client, "generate", project_id=created["id"])
    assert err and "音色" in msg
    err, out = _call(client, "preview_reading", text="电阻 R1 两端电压为 5 V")
    assert not err and out["text"] == "电阻 R一两端电压为五伏"
    # 全文一次预览：每条提示带上下文，便于定位
    long_text = "同学们好。" * 500 + "今天我们学习交流调压电路"
    err, out = _call(client, "preview_reading", text=long_text, subject="electrical")
    assert not err
    [hint] = [h for h in out["hints"] if h["text"] == "调"]
    assert hint["context"].endswith("学习交流调压电路") and hint["locks"]
    err, msg = _call(client, "dictionary_add", word="曲率", pinyin="qu1", note="教材")
    assert err and "音节数" in msg
    err, out = _call(client, "dictionary_add", word="曲率", pinyin="qu1 lv4", note="《高等数学》")
    assert not err and out["pinyin"] == "qu1 lü4"


def test_set_segments_flags_unhinted_locks(client):
    text = "三个量确定了输出特性曲线上的一个点。今天我们学习交流调压电路。"
    err, created = _call(client, "create_project", title="锁定", text=text, subject="electrical")
    assert not err
    err, out = _call(client, "set_segments", project_id=created["id"], segments=[
        {"text": "三个量确定了输出特性曲线上的一个点。", "pronunciations": [{"word": "曲线", "pinyin": "qu3 xian4"}]},
        {"text": "今天我们学习交流调压电路。", "pronunciations": [{"word": "调压", "pinyin": "tiao2 ya1"}]}],
        confirm_unhinted=True)
    assert not err
    # 「调压」有系统提示，锁定正常；「曲线」没有提示，确认后才采用，列出来、标为需要试听
    assert [(x["index"], x["word"]) for x in out["unhinted_locks"]] == [(0, "曲线")]
    assert "unhinted_locks" in out["next"]
    # 写回结果直接带上每段的朗读文本和读音，不必再查
    assert [s["text"] for s in out["segments"]] == ["三个量确定了输出特性曲线上的一个点。", "今天我们学习交流调压电路。"]
    assert out["segments"][1]["pronunciations"] == [{"word": "调压", "pinyin": "tiao2 ya1"}]
    seg = client.get(f"/api/v1/projects/{created['id']}").json()["segments"][0]
    assert any(w.startswith("试听：") and "曲线" in w for w in seg["warnings"])
    # 网页上去掉这个锁定后，对应的试听提醒也去掉
    seg = client.patch(f"/api/v1/segments/{seg['id']}", json={"pronunciations": []}).json()
    assert not any(w.startswith("试听：") for w in seg["warnings"])
    assert not any(w.startswith("试听：") for w in out["warnings"])


def test_unhinted_and_neutral_locks_are_screened(client):
    text = "为了更好地理解，我们都有必要转回去看。"
    err, created = _call(client, "create_project", title="锁定规则", text=text)
    assert not err
    locks = [{"word": "为了", "pinyin": "wei4 le5"}, {"word": "更好", "pinyin": "geng4 hao3"}]
    # 默认：没有提示的锁定一律不采用，逐条说明原因
    err, out = _call(client, "set_segments", project_id=created["id"], segments=[{"text": text, "pronunciations": locks}])
    assert not err and "unhinted_locks" not in out
    problems = [x["problem"] for x in out["skipped_pronunciations"]]
    assert "轻声" in problems[0] and "为了" in problems[0]
    assert "更好" in problems[1] and "confirm_unhinted" in problems[1]
    seg = out["segments"][0]
    assert "pronunciations" not in seg
    # confirm_unhinted：普通锁定采用并标为需要试听，轻声锁定仍不采用
    err, out = _call(client, "update_segment", segment_id=seg["id"], pronunciations=locks, confirm_unhinted=True)
    assert not err
    assert out["pronunciations"] == [{"word": "更好", "pinyin": "geng4 hao3"}]
    assert any("轻声" in x for x in out["skipped_pronunciations"])
    assert any(w.startswith("试听：") and "更好" in w for w in out["warnings"])
    # 「的」的轻声可以锁（不在提示位置也要 confirm）
    err, out = _call(client, "update_segment", segment_id=seg["id"], text="这是我的书。",
                     pronunciations=[{"word": "我的", "pinyin": "wo3 de5"}], confirm_unhinted=True)
    assert not err and out["pronunciations"] == [{"word": "我的", "pinyin": "wo3 de5"}]


def test_segment_readings(client):
    """生僻词换同音字朗读：合成和回检用朗读文本，字幕、清单仍是原文。"""
    text = "病人出现了谵妄症状。"
    err, created = _call(client, "create_project", title="读法", text=text)
    assert not err
    err, out = _call(client, "set_segments", project_id=created["id"], segments=[
        {"text": text, "readings": [{"word": "谵妄", "reading": "沾旺"}]}])
    assert not err and out["segments"][0]["text"] == "病人出现了沾旺症状。"
    assert out["segments"][0]["readings"] == [{"word": "谵妄", "reading": "沾旺"}]
    sid = out["segments"][0]["id"]
    seg = client.get(f"/api/v1/projects/{created['id']}").json()["segments"][0]
    assert seg["source_text"] == text and seg["readings"] == [{"word": "谵妄", "reading": "沾旺"}]

    # 改原文：读法替换保留
    err, out = _call(client, "update_segment", segment_id=sid, text="谵妄是一种急性脑功能障碍。")
    assert not err and out["text"].startswith("沾旺是")
    # 只改读法：按原文重新规范化，AI 提示保留
    err, out = _call(client, "update_segment", segment_id=sid, readings=[])
    assert not err and out["text"] == "谵妄是一种急性脑功能障碍。" and "readings" not in out
    err, msg = _call(client, "update_segment", segment_id=sid, readings=[{"word": "不存在", "reading": "布存在"}])
    assert err and "不在这一段原文里" in msg

    err, out = _call(client, "preview_reading", text="谵妄", readings=[{"word": "谵妄", "reading": "沾旺"}])
    assert not err and out["text"] == "沾旺"

    # 网页接口同样可改，撤销快照里也带着
    seg = client.patch(f"/api/v1/segments/{sid}", json={"readings": [{"word": "谵妄", "reading": "沾旺"}]}).json()
    assert seg["text"].startswith("沾旺是") and seg["source_text"].startswith("谵妄是")
    err, _ = _call(client, "set_segments", project_id=created["id"], segments=[{"text": text}])
    assert not err
    restored = client.post(f"/api/v1/projects/{created['id']}/segments/restore").json()
    assert restored["segments"][0]["readings"] == [{"word": "谵妄", "reading": "沾旺"}]


def test_export_package(client):
    """AI 导出交付包：生成后导出，凭 MCP 令牌下载；改过没重新生成的要先确认。"""
    import io
    import zipfile

    from tests.test_export import _project_with_audio

    project = _project_with_audio(client)
    err, out = _call(client, "export_package", project_id=project["id"])
    assert not err, out
    assert out["segments"] == 5 and [s["label"] for s in out["sections"]] == ["第 1 页", "第 2 页", "第 3 页"]
    assert out["download_url"].startswith("http://testserver/mcp/exports/p")
    path = out["download_url"].removeprefix("http://testserver")
    # 一次性链接：不需要令牌（AI 模型看不到客户端配置里的令牌），也可以发给用户在浏览器里打开
    r = client.get(path)
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
    m = json.loads(zipfile.ZipFile(io.BytesIO(r.content)).read("manifest.json"))
    assert m["format"] == "dubdesk.export" and len(m["segments"]) == 5
    # 猜不到：去掉或改动密钥都不行；不能借路径读别的文件
    assert client.get(path.rsplit("_", 1)[0] + ".zip").status_code == 404
    assert client.get(path[:-6] + "00.zip").status_code == 404
    assert client.get("/mcp/exports/..%2F..%2Fapp.db").status_code == 404
    # 过期失效
    import os
    import time

    from app.core.config import get_settings
    f = get_settings().storage_dir / "exports" / path.rsplit("/", 1)[1]
    old = time.time() - 25 * 3600
    os.utime(f, (old, old))
    assert client.get(path).status_code == 404

    # 改过没重新生成：默认拒绝，用户同意后 allow_stale 才导出
    seg = project["segments"][0]
    client.patch(f"/api/v1/segments/{seg['id']}", json={"speed": 1.2})
    err, msg = _call(client, "export_package", project_id=project["id"])
    assert err and "第 1 段" in msg and "allow_stale" in msg
    err, out = _call(client, "export_package", project_id=project["id"], allow_stale=True)
    assert not err and out["stale_segments"] == [1]

    # 每篇只保留最近 3 个
    for _ in range(3):
        _call(client, "export_package", project_id=project["id"], allow_stale=True)
    assert len(list((get_settings().storage_dir / "exports").glob(f"p{project['id']}_*.zip"))) <= 3


def test_voice_tools(client, tmp_path):
    """AI 新建音色并添加参考录音：服务器路径、base64、一次性上传地址三种方式。"""
    import base64

    from tests.conftest import make_wav

    # 授权说明必填，不能让 AI 跳过
    err, msg = _call(client, "create_voice", name="李老师")
    assert err
    err, v = _call(client, "create_voice", name="李老师", consent_note="李老师本人 2026-12 书面同意用于课程配音")
    assert not err and v["reference_count"] == 0 and "add_voice_reference" in v["note"]
    vid = v["id"]
    err, msg = _call(client, "create_voice", name="李老师", consent_note="重复")
    assert err and "同名" in msg
    assert client.get(f"/api/v1/voices/{vid}").json()["consent_note"].startswith("李老师本人")

    # 服务器上的文件
    f = tmp_path / "ref.wav"
    f.write_bytes(make_wav(10))
    err, out = _call(client, "add_voice_reference", voice_id=vid, server_path=str(f), transcript="同学们好")
    assert not err, out
    assert out["added"]["is_default"] and out["added"]["duration"] == 10.0 and out["voice"]["reference_count"] == 1
    err, msg = _call(client, "add_voice_reference", voice_id=vid, server_path="ref.wav")
    assert err and "绝对路径" in msg
    err, msg = _call(client, "add_voice_reference", voice_id=vid, server_path=str(tmp_path / "missing.wav"))
    assert err and "找不到" in msg
    err, msg = _call(client, "add_voice_reference", voice_id=vid, server_path=str(tmp_path / "a.txt"))
    assert err and "不支持的音频格式" in msg
    # 两种来源都给或都不给
    err, msg = _call(client, "add_voice_reference", voice_id=vid)
    assert err and "只给一个" in msg

    # base64
    b64 = base64.b64encode(make_wav(4)).decode()
    err, out = _call(client, "add_voice_reference", voice_id=vid, audio_base64=b64, filename="q.wav", style="question")
    assert not err and out["added"]["style"] == "question" and not out["added"]["is_default"]
    assert any("8–15" in w for w in out["added"]["warnings"])
    err, msg = _call(client, "add_voice_reference", voice_id=vid, audio_base64="不是base64", filename="q.wav")
    assert err and "base64" in msg
    err, msg = _call(client, "add_voice_reference", voice_id=vid, audio_base64=base64.b64encode(make_wav(1)).decode(),
                     filename="s.wav")
    assert err and "太短" in msg

    # 一次性上传地址：不需要令牌，只能用一次
    err, up = _call(client, "get_reference_upload_url", voice_id=vid, style="emphasis", is_default=True)
    assert not err and up["upload_url"].startswith("http://testserver/mcp/uploads/")
    path = up["upload_url"].removeprefix("http://testserver")
    r = client.post(path, files={"file": ("e.wav", make_wav(9), "audio/wav")})
    assert r.status_code == 201, r.text
    assert r.json()["added"]["is_default"] and r.json()["voice"]["reference_count"] == 3
    assert client.post(path, files={"file": ("e.wav", make_wav(9), "audio/wav")}).status_code == 404
    assert client.post("/mcp/uploads/" + "0" * 32, files={"file": ("e.wav", b"x", "audio/wav")}).status_code == 404
    refs = client.get(f"/api/v1/voices/{vid}").json()["references"]
    assert [r["is_default"] for r in refs] == [False, False, True]

    r = _rpc(client, "tools/call", {"name": "list_voices", "arguments": {}}).json()["result"]
    voices = r["structuredContent"]["result"]
    assert voices[0]["reference_styles"] == ["emphasis", "explanation", "question"]
    err, msg = _call(client, "get_reference_upload_url", voice_id=999)
    assert err and "音色不存在" in msg


def test_group_tools(client):
    err, g = _call(client, "create_group", name="乐乐剧场")
    assert not err
    err, created = _call(client, "create_project", title="第 1 集", text="你好。", group_id=g["id"])
    assert not err
    other = client.post("/api/v1/projects", json={"title": "别的"}).json()
    err, out = _call(client, "move_projects", project_ids=[other["id"]], group_id=g["id"])
    assert not err and out == {"moved": 1, "group": "乐乐剧场"}
    r = _rpc(client, "tools/call", {"name": "list_groups", "arguments": {}}).json()["result"]
    assert r["structuredContent"]["result"] == [{"id": g["id"], "name": "乐乐剧场", "project_count": 2}]
    r = _rpc(client, "tools/call", {"name": "list_projects", "arguments": {"group_id": g["id"]}}).json()["result"]
    rows = r["structuredContent"]["result"]
    assert {x["id"] for x in rows} == {created["id"], other["id"]} and rows[0]["group"] == "乐乐剧场"
    _call(client, "move_projects", project_ids=[other["id"]])
    r = _rpc(client, "tools/call", {"name": "list_projects", "arguments": {"ungrouped": True}}).json()["result"]
    assert [x["id"] for x in r["structuredContent"]["result"]] == [other["id"]]
    err, msg = _call(client, "create_group", name="乐乐剧场")
    assert err and "同名" in msg


def test_slow_speed(client):
    _err, created = _call(client, "create_project", title="慢速", text="一句话。")
    pid = created["id"]
    err, out = _call(client, "set_segments", project_id=pid, segments=[{"text": "一句话。", "speed": 0.7}])
    assert not err
    err, seg = _call(client, "update_segment", segment_id=out["segments"][0]["id"], speed=0.5)
    assert not err and seg["speed"] == 0.5
    err, _msg = _call(client, "update_segment", segment_id=seg["id"], speed=0.4)
    assert err


def test_update_and_delete(client):
    voice = _voice(client)
    err, out = _call(client, "update_voice", voice_id=voice["id"], description="男孩", consent_note="家长同意用于配音")
    assert not err and out["description"] == "男孩" and out["consent_note"] == "家长同意用于配音"
    assert out["name"] == voice["name"] and out["reference_count"] == 1

    _err, created = _call(client, "create_project", title="试配", text="一句话。", voice_id=voice["id"])
    pid = created["id"]
    err, msg = _call(client, "delete_voices", voice_ids=[voice["id"]])
    assert err and "试配" in msg and "confirm" in msg
    err, msg = _call(client, "delete_projects", project_ids=[pid])
    assert err and "试配" in msg and "confirm" in msg
    # 有一个不存在时整批不删
    err, _msg = _call(client, "delete_projects", project_ids=[pid, 9999], confirm=True)
    assert err and client.get(f"/api/v1/projects/{pid}").status_code == 200

    err, out = _call(client, "delete_voices", voice_ids=[voice["id"]], confirm=True)
    assert not err and out["deleted"][0]["used_by_projects"] == [{"id": pid, "title": "试配"}]
    assert client.get(f"/api/v1/projects/{pid}").json()["voice_id"] is None
    err, out = _call(client, "delete_projects", project_ids=[pid], confirm=True)
    assert not err and client.get(f"/api/v1/projects/{pid}").status_code == 404


def test_group_generate_and_export_tools(client):
    """AI 生成整个项目、导出项目交付包（一次性下载地址）。"""
    import io
    import zipfile

    from tests.conftest import wait_job

    gid = client.post("/api/v1/groups", json={"name": "ICU科普"}).json()["id"]
    a = client.post("/api/v1/projects", json={"title": "片头", "group_id": gid, "segments": [{"text": "这里是ICU。"}]}).json()
    client.post("/api/v1/projects", json={"title": "片尾", "group_id": gid})

    err, out = _call(client, "export_group_package", group_id=gid)
    assert err and "还没全部生成" in out
    err, out = _call(client, "generate_group", group_id=gid)
    assert not err, out
    assert [(j["project_id"], j["title"]) for j in out["jobs"]] == [(a["id"], "片头")]
    assert out["skipped"] == [{"project_id": a["id"] + 1, "title": "片尾", "reason": "还没分段"}]
    wait_job(client, out["jobs"][0]["job_id"])
    client.delete(f"/api/v1/projects/{a['id'] + 1}")

    err, out = _call(client, "export_group_package", group_id=gid, gap_ms=0)
    assert not err, out
    assert out["download_url"].startswith("http://testserver/mcp/exports/g")
    assert [d["title"] for d in out["documents"]] == ["片头"]
    r = client.get(out["download_url"].removeprefix("http://testserver"))
    assert r.status_code == 200 and "ICU" in r.headers["content-disposition"]
    idx = json.loads(zipfile.ZipFile(io.BytesIO(r.content)).read("project.json"))
    assert idx["format"] == "dubdesk.project-export" and idx["full"]["gap"] == 0
    err, out = _call(client, "generate_group", group_id=999)
    assert err


def test_group_overview_and_pronunciation_tools(client):
    """AI 查看项目概览、改默认设置、加项目读音并用到已有片段。"""
    gid = client.post("/api/v1/groups", json={"name": "ICU科普"}).json()["id"]
    voice = client.post("/api/v1/voices", json={"name": "解说", "consent_note": "授权"}).json()
    err, out = _call(client, "update_group", group_id=gid, description="给家属看的", default_voice_id=voice["id"])
    assert not err and out["default_voice_id"] == voice["id"]
    err, out = _call(client, "create_project", title="第1集", text="ECMO是体外膜肺。", group_id=gid)
    assert not err, out
    pid = out["id"]

    err, out = _call(client, "add_group_pronunciation", group_id=gid, word="ECMO", kind="reading",
                     reading="一克膜", note="临床习惯读法")
    assert not err and out["segments_with_word"] == 1
    err, out = _call(client, "apply_group_pronunciations", group_id=gid)
    assert not err and out["updated"] == 1 and out["project_ids"] == [pid]
    err, out = _call(client, "preview_reading", text="ECMO", group_id=gid)
    assert out["text"] == "一克膜"

    err, out = _call(client, "get_group", group_id=gid)
    assert not err, out
    assert out["description"] == "给家属看的" and out["defaults"]["voice"] == "解说"
    assert [d["title"] for d in out["documents"]] == ["第1集"] and out["documents"][0]["voice"] == "解说"
    assert out["next"] == {"project_id": pid, "title": "第1集", "state": "待生成"}
    assert out["pronunciations"][0]["word"] == "ECMO"
    err, _ = _call(client, "update_group", group_id=gid)
    assert err
