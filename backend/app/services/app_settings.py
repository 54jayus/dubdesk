"""网页可修改的设置：存数据库 app_settings 表，读取时优先于 .env。"""

from __future__ import annotations

import secrets
from typing import Any

from sqlalchemy.orm import Session

from app.models import AppSetting

MCP_TOKEN = "mcp_token"
MCP_ENABLED = "mcp_enabled"


def get(session: Session, key: str, default: Any = None) -> Any:
    row = session.get(AppSetting, key)
    return default if row is None else row.value


def put(session: Session, key: str, value: Any) -> None:
    row = session.get(AppSetting, key)
    if row is None:
        session.add(AppSetting(key=key, value=value))
    else:
        row.value = value
    session.commit()


def new_token() -> str:
    return "dd_" + secrets.token_urlsafe(24)


def mcp_token(session: Session) -> str:
    """MCP 访问令牌：与网页口令分开，可单独重新生成；首次读取时自动生成。"""
    token = get(session, MCP_TOKEN)
    if not token:
        token = new_token()
        put(session, MCP_TOKEN, token)
    return token


def mcp_enabled(session: Session) -> bool:
    return bool(get(session, MCP_ENABLED, True))


# ---- 可在网页上修改的运行配置 ------------------------------------------------
# 键与 Settings 字段同名；保存在数据库中，启动时和修改后覆盖到运行中的 Settings 上（优先于 .env）。
EDITABLE: dict[str, type] = {
    "app_access_token": str,
    "default_engine": str,
    "llm_enabled": bool,
    "llm_provider": str,
    "llm_base_url": str,
    "llm_api_key": str,
    "llm_model": str,
    "llm_timeout": float,
    "llm_chunk_chars": int,
    "llm_mask_sensitive": bool,
    "asr_enabled": bool,
    "qc_auto_retry": bool,
    "qc_max_retries": int,
    "qc_speaker_check": bool,
    "engine_idle_unload_minutes": int,
    "backup_interval_hours": int,
    "backup_keep": int,
    "backup_include_audio": bool,
}


def overrides(session: Session) -> dict[str, Any]:
    rows = session.query(AppSetting).filter(AppSetting.key.in_(list(EDITABLE))).all()
    return {r.key: r.value for r in rows}


def apply_overrides(settings: Any, session: Session) -> None:
    for key, value in overrides(session).items():
        if value is None:
            continue
        try:
            setattr(settings, key, EDITABLE[key](value))
        except (TypeError, ValueError):
            continue


def save(session: Session, settings: Any, values: dict[str, Any]) -> None:
    for key, value in values.items():
        if key not in EDITABLE:
            raise KeyError(key)
        put(session, key, value)
        setattr(settings, key, EDITABLE[key](value))
