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


def is_authenticated(request: Request) -> bool:
    settings = get_settings()
    token = settings.app_access_token
    if not token:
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
