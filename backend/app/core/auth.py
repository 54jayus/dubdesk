from __future__ import annotations

import hashlib
import hmac
import secrets

from fastapi import HTTPException, Request, status

from app.core.config import get_settings


def session_value(token: str) -> str:
    """Cookie 中存放口令的 HMAC，而不是口令本身。"""
    return hmac.new(token.encode(), b"att-session-v1", hashlib.sha256).hexdigest()


def check_token(candidate: str) -> bool:
    token = get_settings().app_access_token
    return bool(token) and secrets.compare_digest(candidate.encode(), token.encode())


LOOPBACK_HOSTS = {"127.0.0.1", "::1", "localhost"}


def is_loopback(request: Request) -> bool:
    host = request.client.host if request.client else ""
    return host in LOOPBACK_HOSTS


def auth_bypassed(request: Request) -> bool:
    """调试免口令模式：仅本机回环请求放行，不影响局域网鉴权。"""
    return get_settings().dev_no_auth and is_loopback(request)


def is_authenticated(request: Request) -> bool:
    settings = get_settings()
    token = settings.app_access_token
    if not token or auth_bypassed(request):
        return True
    cookie = request.cookies.get(settings.cookie_name)
    if cookie and secrets.compare_digest(cookie, session_value(token)):
        return True
    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer ") and check_token(header[7:].strip()):
        return True
    return False


def require_auth(request: Request) -> None:
    if not is_authenticated(request):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "未登录或口令无效")
