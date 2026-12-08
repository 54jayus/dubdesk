"""情绪控制：按风格参考录音（默认）/ 情绪向量 / 文字描述，以及强度。"""

from __future__ import annotations

import json
from pathlib import Path

from app.engines.base import DEFAULT_EMO_WEIGHT, SynthesisRequest
from app.engines.indextts import emotion_params
from tests.conftest import wait_job
from tests.test_mcp import _call, _rpc
from tests.test_ops import _voice

ANGRY = [0, 0.7, 0, 0, 0, 0, 0.2, 0]


def _project(client, texts=("你给我站住！", "我再说一遍。")):
    voice = _voice(client)
    return client.post("/api/v1/projects", json={
        "title": "情景剧", "original_text": "".join(texts), "voice_id": voice["id"],
        "segments": [{"text": t} for t in texts],
    }).json()


def _generate(client, pid, ids=None):
    body = {"segment_ids": ids} if ids else {}
    job = client.post(f"/api/v1/projects/{pid}/generate", json=body).json()
    return wait_job(client, job["id"])


def _seg(client, pid, idx=0):
    return client.get(f"/api/v1/projects/{pid}").json()["segments"][idx]


def test_defaults_and_validation(client):
    p = _project(client)
    seg = p["segments"][0]
    assert (seg["emo_mode"], seg["emo_weight"], seg["emo_vector"], seg["emo_text"]) == ("style", None, None, "")
    url = f"/api/v1/segments/{seg['id']}"
    # 向量方式必须给向量，且至少一项大于 0
    r = client.patch(url, json={"emo_mode": "vector"})
    assert r.status_code == 400 and "情绪向量" in r.json()["detail"]
    assert client.patch(url, json={"emo_mode": "vector", "emo_vector": [0] * 8}).status_code == 400
    assert client.patch(url, json={"emo_mode": "vector", "emo_vector": [0.5] * 7}).status_code == 422
    assert client.patch(url, json={"emo_mode": "vector", "emo_vector": [1.5] + [0] * 7}).status_code == 422
    assert client.patch(url, json={"emo_weight": 1.2}).status_code == 422
    r = client.patch(url, json={"emo_mode": "vector", "emo_vector": ANGRY, "emo_weight": 0.8})
    assert r.status_code == 200 and r.json()["emo_vector"] == ANGRY
    # 已是向量方式：只改强度、改向量都可以；null 恢复默认强度
    assert client.patch(url, json={"emo_weight": None}).json()["emo_weight"] is None
    r = client.patch(url, json={"emo_mode": "text", "emo_text": "  压着火气  "})
    assert r.json()["emo_mode"] == "text" and r.json()["emo_text"] == "压着火气"
    # 创建时也校验
    r = client.post("/api/v1/projects", json={"title": "x", "segments": [{"text": "好", "emo_mode": "vector"}]})
    assert r.status_code == 422


def test_cache_key_and_generation(client):
    p = _project(client)
    pid, (a, b) = p["id"], p["segments"]
    assert _generate(client, pid)["status"] == "completed"
    assert not _seg(client, pid)["audio_stale"]

    # 改情绪 → 当前音频过时；改回默认 → 又对上原来的音频（旧数据的缓存键不受新字段影响）
    url = f"/api/v1/segments/{a['id']}"
    assert client.patch(url, json={"emo_weight": 0.5}).json()["audio_stale"]
    assert not client.patch(url, json={"emo_weight": None}).json()["audio_stale"]
    assert client.patch(url, json={"emo_mode": "vector", "emo_vector": ANGRY}).json()["audio_stale"]

    client.patch(f"/api/v1/segments/{b['id']}", json={"emo_mode": "text", "emo_text": "无奈"})
    assert _generate(client, pid)["status"] == "completed"
    sa, sb = _seg(client, pid, 0), _seg(client, pid, 1)
    assert not sa["audio_stale"] and sa["current_audio"]["emo_vector"] == ANGRY
    # 文字描述：记下模型理解出的向量（模拟引擎固定为平静 × 默认强度）
    assert sb["current_audio"]["emo_vector"] == [0] * 7 + [DEFAULT_EMO_WEIGHT["text"]]
    # 换一个描述就要重新生成
    assert client.patch(f"/api/v1/segments/{b['id']}", json={"emo_text": "开心"}).json()["audio_stale"]


def test_unsupported_engine_mode(client, monkeypatch):
    from app.engines.base import EngineCapabilities
    from app.engines.mock import MockEngine

    monkeypatch.setattr(MockEngine, "capabilities", lambda self: EngineCapabilities(requires_reference=False))
    p = _project(client, ("你给我站住！",))
    seg = p["segments"][0]
    client.patch(f"/api/v1/segments/{seg['id']}", json={"emo_mode": "vector", "emo_vector": ANGRY})
    job = _generate(client, p["id"])
    items = client.get(f"/api/v1/jobs/{job['id']}").json()
    assert job["failed"] == 1, items
    assert "不支持「情绪向量」" in json.dumps(items, ensure_ascii=False)


def test_restore_keeps_emotion(client):
    p = _project(client)
    seg = p["segments"][0]
    client.patch(f"/api/v1/segments/{seg['id']}", json={"emo_mode": "vector", "emo_vector": ANGRY, "emo_weight": 0.7})
    client.put(f"/api/v1/projects/{p['id']}/segments", json={"segments": [{"text": "换掉。"}]})
    restored = client.post(f"/api/v1/projects/{p['id']}/segments/restore").json()["segments"][0]
    assert (restored["emo_mode"], restored["emo_vector"], restored["emo_weight"]) == ("vector", ANGRY, 0.7)


def test_indextts_params():
    ref, emo = Path("spk.wav"), Path("emo.wav")
    req = SynthesisRequest(text="你好", reference_audio=ref, emotion_reference_audio=emo)
    assert emotion_params(req) == {"emo_audio": str(emo.resolve()), "emo_alpha": 0.8}
    req.emo_weight = 0.5
    assert emotion_params(req)["emo_alpha"] == 0.5
    # 没有单独的情绪参考：只用音色参考
    assert emotion_params(SynthesisRequest(text="你好", reference_audio=ref)) == {}
    # 向量 / 文字描述：不再用情绪参考录音
    req = SynthesisRequest(text="你好", reference_audio=ref, emotion_reference_audio=emo, emo_mode="vector", emo_vector=ANGRY)
    assert emotion_params(req) == {"emo_vector": ANGRY, "emo_alpha": 0.65}
    req = SynthesisRequest(text="你给我站住", emo_mode="text", emo_weight=0.9)
    assert emotion_params(req) == {"emo_text": "你给我站住", "emo_alpha": 0.9}
    req.emo_text = "咬牙切齿"
    assert emotion_params(req)["emo_text"] == "咬牙切齿"


def test_mcp_emotion(client):
    voice = _voice(client)
    err, created = _call(client, "create_project", title="剧", text="你给我站住！我再说一遍。")
    assert not err
    pid = created["id"]
    _call(client, "update_project", project_id=pid, voice_id=voice["id"])
    err, out = _call(client, "set_segments", project_id=pid, segments=[
        {"text": "你给我站住！", "emotion": {"angry": 0.7, "surprised": 0.2}, "emotion_weight": 0.8},
        {"text": "我再说一遍。", "emotion_text": "压着火气"},
    ])
    assert not err, out
    err, proj = _call(client, "get_project", project_id=pid, include_text=False)
    a, b = proj["segments"]
    assert a["emotion"] == {"mode": "vector", "weight": 0.8, "vector": {"angry": 0.7, "surprised": 0.2}}
    assert b["emotion"] == {"mode": "text", "text": "压着火气"}
    assert _seg(client, pid)["emo_vector"] == ANGRY

    # 两种都给：拒绝；空向量：拒绝
    err, msg = _call(client, "update_segment", segment_id=a["id"], emotion={"angry": 0.5}, emotion_text="生气")
    assert err and "只能给一个" in msg
    err, msg = _call(client, "update_segment", segment_id=a["id"], emotion={"angry": 0})
    assert err and "大于 0" in msg
    err, msg = _call(client, "update_segment", segment_id=a["id"], emotion={"furious": 0.5})
    assert err
    # 只改强度、恢复默认
    err, out = _call(client, "update_segment", segment_id=b["id"], emotion_weight=0.4)
    assert not err and out["emotion"] == {"mode": "text", "weight": 0.4, "text": "压着火气"}
    err, out = _call(client, "update_segment", segment_id=b["id"], reset_emotion=True)
    assert not err and "emotion" not in out
    # 工具说明里有情绪参数
    tools = {t["name"]: t for t in _rpc(client, "tools/list").json()["result"]["tools"]}
    assert "emotion_text" in tools["update_segment"]["inputSchema"]["properties"]


def test_indextts_host_emotion(monkeypatch):
    """宿主进程：向量先按官方方式归一化，文字描述交给 Qwen 情绪模型；返回乘上强度后的向量。"""
    import importlib.util
    import sys
    from types import SimpleNamespace

    path = Path(__file__).resolve().parents[1] / "engine_hosts" / "indextts_host.py"
    monkeypatch.syspath_prepend(str(path.parent))
    spec = importlib.util.spec_from_file_location("indextts_host_test", path)
    host = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(host)
    calls = []
    qwen = SimpleNamespace(inference=lambda t: calls.append(t) or {"高兴": 0.0, "愤怒": 0.5, **{k: 0.0 for k in "abcdef"}})
    host._tts = SimpleNamespace(normalize_emo_vec=lambda v, apply_bias: [x / 2 for x in v], qwen_emo=qwen)

    kw, used = host.emotion_kwargs({"emo_vector": ANGRY, "emo_alpha": 0.5})
    assert kw == {"emo_vector": [x / 2 for x in ANGRY], "emo_alpha": 0.5}
    assert used == [round(x / 4, 4) for x in ANGRY]
    kw, used = host.emotion_kwargs({"emo_text": "生气", "emo_alpha": 1.0})
    assert calls == ["生气"] and kw["emo_vector"][1] == 0.5 and used[1] == 0.5
    kw, used = host.emotion_kwargs({"emo_audio": "e.wav", "emo_alpha": 0.8})
    assert kw == {"emo_audio_prompt": "e.wav", "emo_alpha": 0.8} and used is None
    assert host.emotion_kwargs({}) == ({}, None)
    sys.modules.pop("protocol", None)
