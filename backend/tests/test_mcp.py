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


def _call(client, name: str, **arguments):
    r = _rpc(client, "tools/call", {"name": name, "arguments": arguments})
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

    # 读音标注的词不在这一段里：拒绝
    err, msg = _call(client, "set_segments", project_id=pid, segments=[
        {"text": "同学们好。", "pronunciations": [{"word": "重根", "pinyin": "chong2 gen1"}]},
        {"text": "方程x²-2x+1=0有两个相等的实根。这就是重根。"}])
    assert err and "不在这一段原文里" in msg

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
    assert [x["source"] for x in p["snapshots"]] == ["ai"]

    # 撤销：恢复为规则分段
    restored = client.post(f"/api/v1/projects/{pid}/segments/restore").json()
    assert len(restored["segments"]) == created["segment_count"]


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
    err, msg = _call(client, "dictionary_add", word="曲率", pinyin="qu1", note="教材")
    assert err and "音节数" in msg
    err, out = _call(client, "dictionary_add", word="曲率", pinyin="qu1 lv4", note="《高等数学》")
    assert not err and out["pinyin"] == "qu1 lü4"
