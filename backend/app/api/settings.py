"""网页「设置」：AI 接入（MCP）、云端 LLM、生成与质检、备份、访问口令。

修改保存在数据库 app_settings 表，立即生效，优先于 backend/.env。
"""

from __future__ import annotations

import secrets
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.auth import require_auth, session_value
from app.core.config import get_settings
from app.core.db import get_session
from app.engines.registry import get_manager
from app.mcp_tools.server import MCP_PATH, call_log, snippet_for, token_cache
from app.services import app_settings
from app.services.qc import asr
from app.services.text import llm

router = APIRouter(prefix="/settings", tags=["settings"], dependencies=[Depends(require_auth)])

CLIENTS = [
    ("claude-code", "Claude Code"),
    ("codex", "Codex CLI"),
    ("opencode", "opencode"),
    ("generic", "其他客户端（Cherry Studio、Cursor 等）"),
]


class McpSnippet(BaseModel):
    client: str
    label: str
    format: str
    text: str


class McpCall(BaseModel):
    time: str
    tool: str
    ok: bool
    message: str


class McpTool(BaseModel):
    name: str
    title: str
    description: str
    read_only: bool


class McpSettings(BaseModel):
    enabled: bool
    url: str
    token: str
    snippets: list[McpSnippet]
    tools: list[McpTool]
    recent_calls: list[McpCall]


class McpPatch(BaseModel):
    enabled: bool


def _mcp_out(request: Request, session: Session) -> McpSettings:
    url = str(request.base_url).rstrip("/") + MCP_PATH
    token = app_settings.mcp_token(session)
    tools: list[dict[str, Any]] = []
    for t in request.app.state.mcp._tool_manager.list_tools():
        ann = t.annotations
        tools.append({"name": t.name, "title": t.title or t.name, "description": (t.description or "").split("\n")[0],
                      "read_only": bool(ann and ann.read_only_hint)})
    return McpSettings(
        enabled=app_settings.mcp_enabled(session), url=url, token=token,
        snippets=[McpSnippet(client=c, label=label, **snippet_for(c, url, token)) for c, label in CLIENTS],
        tools=[McpTool(**t) for t in tools],
        recent_calls=[McpCall(**c) for c in call_log.items()],
    )


@router.get("/mcp", response_model=McpSettings)
def get_mcp(request: Request, session: Session = Depends(get_session)) -> McpSettings:
    return _mcp_out(request, session)


@router.patch("/mcp", response_model=McpSettings)
def patch_mcp(body: McpPatch, request: Request, session: Session = Depends(get_session)) -> McpSettings:
    app_settings.put(session, app_settings.MCP_ENABLED, body.enabled)
    token_cache.invalidate()
    return _mcp_out(request, session)


@router.post("/mcp/token", response_model=McpSettings)
def regenerate_token(request: Request, session: Session = Depends(get_session)) -> McpSettings:
    """重新生成 MCP 令牌：旧令牌立即失效，各 AI 客户端需要更新配置。"""
    app_settings.put(session, app_settings.MCP_TOKEN, app_settings.new_token())
    token_cache.invalidate()
    return _mcp_out(request, session)


# ---- 运行配置 ---------------------------------------------------------------


class LlmProvider(BaseModel):
    id: str
    name: str
    base_url: str
    doc: str


class GeneralSettings(BaseModel):
    default_engine: str
    engines: list[dict[str, Any]]
    llm_enabled: bool
    llm_provider: str
    llm_base_url: str
    llm_api_key_set: bool
    llm_api_key_hint: str
    llm_model: str
    llm_timeout: float
    llm_chunk_chars: int
    llm_mask_sensitive: bool
    llm_configured: bool
    providers: list[LlmProvider]
    asr_enabled: bool
    asr_installed: bool
    asr_reason: str
    qc_auto_retry: bool
    qc_max_retries: int
    qc_speaker_check: bool
    engine_idle_unload_minutes: int
    backup_interval_hours: int
    backup_keep: int
    backup_include_audio: bool
    access_token_set: bool


class GeneralPatch(BaseModel):
    default_engine: str | None = None
    llm_enabled: bool | None = None
    llm_provider: str | None = None
    llm_base_url: str | None = Field(None, max_length=500)
    llm_api_key: str | None = Field(None, max_length=500, description="空字符串表示清除")
    llm_model: str | None = Field(None, max_length=200)
    llm_timeout: float | None = Field(None, ge=5, le=600)
    llm_chunk_chars: int | None = Field(None, ge=200, le=20000)
    llm_mask_sensitive: bool | None = None
    asr_enabled: bool | None = None
    qc_auto_retry: bool | None = None
    qc_max_retries: int | None = Field(None, ge=1, le=5)
    qc_speaker_check: bool | None = None
    engine_idle_unload_minutes: int | None = Field(None, ge=0, le=1440)
    backup_interval_hours: int | None = Field(None, ge=0, le=720)
    backup_keep: int | None = Field(None, ge=1, le=100)
    backup_include_audio: bool | None = None


class TokenChange(BaseModel):
    current: str = ""
    new: str = Field(min_length=6, max_length=200)


class LlmProbe(BaseModel):
    base_url: str = Field(min_length=1, max_length=500)
    api_key: str | None = Field(None, max_length=500, description="不填则用已保存的密钥")
    model: str = Field("", max_length=200)


class LlmProbeResult(BaseModel):
    ok: bool
    message: str
    models: list[str] = Field(default_factory=list)


def _key_hint(key: str) -> str:
    return f"{key[:3]}…{key[-4:]}" if len(key) > 10 else ("已设置" if key else "")


def _asr_status() -> tuple[bool, str]:
    s = get_settings()
    if s.asr_dir is None:
        return False, "未安装 ASR 回检环境：运行安装脚本时加 -WithAsr（Linux 为 --with-asr）"
    ok, reason = asr.ASRProcess(s.asr_dir, s.asr_device).available()
    return ok, reason or ""


def _general_out() -> GeneralSettings:
    s = get_settings()
    asr_ok, asr_reason = _asr_status()
    engines = [{"id": e, "name": get_manager().get(e).name or e} for e in get_manager().ids()]
    return GeneralSettings(
        default_engine=s.default_engine, engines=engines,
        llm_enabled=s.llm_enabled, llm_provider=s.llm_provider, llm_base_url=s.llm_base_url,
        llm_api_key_set=bool(s.llm_api_key), llm_api_key_hint=_key_hint(s.llm_api_key), llm_model=s.llm_model,
        llm_timeout=s.llm_timeout, llm_chunk_chars=s.llm_chunk_chars, llm_mask_sensitive=s.llm_mask_sensitive,
        llm_configured=llm.LLMClient(s).configured, providers=[LlmProvider(**p) for p in llm.PROVIDERS],
        asr_enabled=s.asr_enabled, asr_installed=asr_ok, asr_reason=asr_reason, qc_auto_retry=s.qc_auto_retry,
        qc_max_retries=s.qc_max_retries, qc_speaker_check=s.qc_speaker_check,
        engine_idle_unload_minutes=s.engine_idle_unload_minutes, backup_interval_hours=s.backup_interval_hours,
        backup_keep=s.backup_keep, backup_include_audio=s.backup_include_audio,
        access_token_set=bool(s.app_access_token),
    )


@router.get("/general", response_model=GeneralSettings)
def get_general() -> GeneralSettings:
    return _general_out()


@router.patch("/general", response_model=GeneralSettings)
def patch_general(body: GeneralPatch, session: Session = Depends(get_session)) -> GeneralSettings:
    values = body.model_dump(exclude_unset=True)
    if "default_engine" in values and values["default_engine"] not in get_manager().ids():
        raise HTTPException(400, f"引擎未启用：{values['default_engine']}")
    if values.get("asr_enabled"):
        ok, reason = _asr_status()
        if not ok:
            raise HTTPException(400, f"ASR 回检不可用：{reason}")
    if "llm_provider" in values and values["llm_provider"] not in {p["id"] for p in llm.PROVIDERS}:
        raise HTTPException(400, "未知的服务商")
    if "llm_base_url" in values:
        values["llm_base_url"] = values["llm_base_url"].strip().rstrip("/")
    app_settings.save(session, get_settings(), values)
    if values.get("asr_enabled") is False:
        asr.shutdown()
    return _general_out()


@router.post("/access-token", status_code=204)
def change_access_token(
    body: TokenChange,
    request: Request,
    response: Response,
    session: Session = Depends(get_session),
) -> None:
    """修改网页访问口令：之后其他设备都要用新口令重新登录；当前通过 Cookie 登录的浏览器自动续签。"""
    s = get_settings()
    if s.app_access_token and not secrets.compare_digest(body.current.encode(), s.app_access_token.encode()):
        raise HTTPException(400, "当前口令不正确")
    new_token = body.new.strip()
    if len(new_token) < 6:
        raise HTTPException(422, "新口令去掉首尾空白后至少 6 位")
    app_settings.save(session, s, {"app_access_token": new_token})
    if request.cookies.get(s.cookie_name):
        response.set_cookie(
            s.cookie_name,
            session_value(new_token),
            httponly=True,
            samesite="lax",
            max_age=60 * 60 * 24 * 30,
        )


@router.post("/llm/models", response_model=LlmProbeResult)
def llm_models(body: LlmProbe) -> LlmProbeResult:
    key = get_settings().llm_api_key if body.api_key is None else body.api_key
    try:
        models = llm.list_models(body.base_url, key)
    except llm.LLMError as e:
        return LlmProbeResult(ok=False, message=str(e))
    return LlmProbeResult(ok=True, message=f"共 {len(models)} 个模型", models=models)


@router.post("/llm/test", response_model=LlmProbeResult)
def llm_test(body: LlmProbe) -> LlmProbeResult:
    if not body.model:
        raise HTTPException(400, "请先选择或填写模型")
    key = get_settings().llm_api_key if body.api_key is None else body.api_key
    try:
        reply = llm.ping(body.base_url, key, body.model)
    except llm.LLMError as e:
        return LlmProbeResult(ok=False, message=str(e))
    return LlmProbeResult(ok=True, message=f"连接成功，模型回复：{reply[:50]}")
