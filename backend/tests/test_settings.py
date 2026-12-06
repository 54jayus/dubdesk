"""网页设置：读写运行配置、修改口令、LLM 连接测试。"""

from __future__ import annotations

from app.core.config import get_settings
from app.core.db import session_scope
from app.services import app_settings
from app.services.text import llm


def test_general_roundtrip(client):
    g = client.get("/api/v1/settings/general").json()
    assert g["default_engine"] == "mock" and g["llm_configured"] is False
    assert any(p["id"] == "deepseek" for p in g["providers"])

    r = client.patch("/api/v1/settings/general", json={
        "llm_enabled": True, "llm_provider": "deepseek", "llm_base_url": "https://api.deepseek.com/v1/",
        "llm_api_key": "sk-1234567890abcdef", "llm_model": "deepseek-chat", "backup_keep": 3,
    }).json()
    assert r["llm_configured"] is True and r["llm_base_url"] == "https://api.deepseek.com/v1"
    assert r["llm_api_key_hint"] == "sk-…cdef" and "llm_api_key" not in r  # 密钥不回传
    assert get_settings().backup_keep == 3
    assert client.get("/api/v1/health").json()["llm_configured"] is True

    # 重启后从数据库恢复（覆盖 .env）
    s = get_settings()
    s.backup_keep = 7
    with session_scope() as db:
        app_settings.apply_overrides(s, db)
    assert s.backup_keep == 3


def test_general_validation(client):
    assert client.patch("/api/v1/settings/general", json={"default_engine": "nope"}).status_code == 400
    assert client.patch("/api/v1/settings/general", json={"llm_provider": "nope"}).status_code == 400
    assert client.patch("/api/v1/settings/general", json={"backup_keep": 0}).status_code == 422
    get_settings().asr_dir = None  # 不受本机是否装了 ASR 影响
    r = client.patch("/api/v1/settings/general", json={"asr_enabled": True})
    assert r.status_code == 400 and "ASR" in r.json()["detail"]


def test_local_llm_needs_no_key(client):
    r = client.patch("/api/v1/settings/general", json={
        "llm_enabled": True, "llm_base_url": "http://localhost:11434/v1", "llm_model": "qwen3"}).json()
    assert r["llm_configured"] is True


def test_change_access_token(client):
    assert client.post("/api/v1/settings/access-token", json={"current": "wrong", "new": "newpass1"}).status_code == 400
    assert client.post("/api/v1/settings/access-token", json={"current": "test-token", "new": "newpass1"}).status_code == 204
    assert client.get("/api/v1/projects").status_code == 401  # 旧口令失效
    client.headers["Authorization"] = "Bearer newpass1"
    assert client.get("/api/v1/projects").status_code == 200


def test_change_access_token_refreshes_browser_cookie(client):
    from fastapi.testclient import TestClient

    browser = TestClient(client.app)
    assert browser.post("/api/v1/auth/login", json={"token": "test-token"}).status_code == 200
    old_cookie = browser.cookies.get(get_settings().cookie_name)
    assert browser.post("/api/v1/settings/access-token", json={"current": "test-token", "new": "newpass2"}).status_code == 204
    # 当前浏览器 Cookie 自动续签，不会立刻 401
    assert browser.get("/api/v1/settings/general").status_code == 200
    assert browser.cookies.get(get_settings().cookie_name) != old_cookie
    # 其他持旧 Cookie 的设备失效
    other = TestClient(client.app)
    other.cookies.set(get_settings().cookie_name, old_cookie or "")
    assert other.get("/api/v1/projects").status_code == 401


def test_dev_no_auth_only_loopback(client):
    from fastapi.testclient import TestClient

    s = get_settings()
    s.dev_no_auth = True
    try:
        # 非回环客户端（如局域网 IP）仍必须鉴权
        lan = TestClient(client.app, client=("192.168.1.50", 12345))
        assert lan.get("/api/v1/health").json()["dev_no_auth"] is False
        assert lan.get("/api/v1/auth/status").json() == {"authenticated": False, "auth_required": True}
        assert lan.get("/api/v1/projects").status_code == 401
        # 本机回环地址免口令
        local = TestClient(client.app, client=("127.0.0.1", 12345))
        h = local.get("/api/v1/health").json()
        assert h["dev_no_auth"] is True and h["auth_required"] is False
        assert local.get("/api/v1/auth/status").json() == {"authenticated": True, "auth_required": False}
        assert local.get("/api/v1/projects").status_code == 200
    finally:
        s.dev_no_auth = False


def test_llm_probe(client, monkeypatch):
    seen = {}

    def fake_models(base_url, api_key, timeout=15.0, transport=None):
        seen["key"] = api_key
        return ["m1", "m2"]

    monkeypatch.setattr(llm, "list_models", fake_models)
    client.patch("/api/v1/settings/general", json={"llm_api_key": "saved-key-123456"})
    r = client.post("/api/v1/settings/llm/models", json={"base_url": "https://x/v1"}).json()
    assert r == {"ok": True, "message": "共 2 个模型", "models": ["m1", "m2"]}
    assert seen["key"] == "saved-key-123456"  # 不传密钥时用已保存的

    def fail_ping(*_a, **_k):
        raise llm.LLMError("HTTP 401（密钥无效）")

    monkeypatch.setattr(llm, "ping", fail_ping)
    r = client.post("/api/v1/settings/llm/test", json={"base_url": "https://x/v1", "model": "m1"}).json()
    assert r["ok"] is False and "密钥无效" in r["message"]
    assert client.post("/api/v1/settings/llm/test", json={"base_url": "https://x/v1"}).status_code == 400


def test_llm_helpers_with_transport():
    import httpx

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "b"}, {"id": "a"}]})
        if request.headers.get("authorization") != "Bearer k":
            return httpx.Response(401, text="bad key")
        return httpx.Response(200, json={"choices": [{"message": {"content": "OK"}}]})

    t = httpx.MockTransport(handler)
    assert llm.list_models("https://x/v1", "k", transport=t) == ["a", "b"]
    assert llm.ping("https://x/v1", "k", "a", transport=t) == "OK"
    try:
        llm.ping("https://x/v1", "wrong", "a", transport=t)
    except llm.LLMError as e:
        assert "401" in str(e) and "密钥无效" in str(e)
    else:
        raise AssertionError("应当失败")
