from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse

from app.core.auth import auth_bypassed, check_token, is_authenticated, require_auth, session_value
from app.core.config import APP_VERSION, get_settings
from app.engines.registry import get_manager
from app.schemas import (
    AuthStatus,
    BackupIn,
    BackupOut,
    EngineCapabilitiesOut,
    EngineOut,
    HealthOut,
    LoginIn,
    SystemStatus,
)
from app.services import backup, monitor
from app.services.audio import ffmpeg
from app.services.qc import asr
from app.services.text.llm import LLMClient
from app.workers.generation import get_worker

router = APIRouter()


@router.get("/health", response_model=HealthOut, tags=["system"])
def health(request: Request) -> HealthOut:
    s = get_settings()
    bypassed = auth_bypassed(request)
    return HealthOut(
        status="ok",
        version=APP_VERSION,
        auth_required=bool(s.app_access_token) and not bypassed,
        dev_no_auth=bypassed,
        llm_configured=LLMClient(s).configured,
        ffmpeg=ffmpeg.available(),
        default_engine=s.default_engine,
        queue_size=get_worker().queue_size,
    )


@router.get("/auth/status", response_model=AuthStatus, tags=["auth"])
def auth_status(request: Request) -> AuthStatus:
    s = get_settings()
    bypassed = auth_bypassed(request)
    return AuthStatus(
        authenticated=is_authenticated(request),
        auth_required=bool(s.app_access_token) and not bypassed,
    )


@router.post("/auth/login", response_model=AuthStatus, tags=["auth"])
def login(body: LoginIn, request: Request, response: Response) -> AuthStatus:
    s = get_settings()
    if not s.app_access_token or auth_bypassed(request):
        return AuthStatus(authenticated=True, auth_required=False)
    if not check_token(body.token):
        raise HTTPException(401, "口令错误")
    response.set_cookie(
        s.cookie_name, session_value(s.app_access_token), httponly=True, samesite="lax",
        max_age=60 * 60 * 24 * 30,
    )
    return AuthStatus(authenticated=True, auth_required=True)


@router.post("/auth/logout", response_model=AuthStatus, tags=["auth"])
def logout(request: Request, response: Response) -> AuthStatus:
    s = get_settings()
    bypassed = auth_bypassed(request)
    response.delete_cookie(s.cookie_name)
    return AuthStatus(
        authenticated=not s.app_access_token or bypassed,
        auth_required=bool(s.app_access_token) and not bypassed,
    )


@router.get("/engines", response_model=list[EngineOut], tags=["system"], dependencies=[Depends(require_auth)])
def engines() -> list[EngineOut]:
    s = get_settings()
    out = []
    for e in get_manager().all():
        ok, reason = e.available()
        out.append(
            EngineOut(
                id=e.id, name=e.name, version=e.version, description=e.description,
                available=ok, unavailable_reason=reason, loaded=e.loaded,
                is_default=e.id == s.default_engine,
                capabilities=EngineCapabilitiesOut(**asdict(e.capabilities())),
            )
        )
    return out


# ---- 运行状态与备份 --------------------------------------------------------
@router.get("/system/status", response_model=SystemStatus, tags=["system"], dependencies=[Depends(require_auth)])
def system_status() -> SystemStatus:
    s = get_settings()
    manager = get_manager()
    worker = get_worker()
    engines = []
    for e in manager.all():
        ok, reason = e.available()
        engines.append({
            "id": e.id, "name": e.name, "available": ok, "reason": reason, "loaded": e.loaded,
            "is_default": e.id == s.default_engine, "idle_seconds": manager.idle_seconds(e.id) if e.loaded else None,
        })
    if not s.asr_enabled:
        asr_status = {"enabled": False, "available": False, "reason": "未启用", "loaded": False}
    elif s.asr_dir is None:
        asr_status = {"enabled": True, "available": False, "reason": "未配置 ASR_DIR", "loaded": False}
    else:
        # 只检查环境是否齐备，不启动进程，也不重复写警告日志
        proc = asr.current() or asr.ASRProcess(s.asr_dir, s.asr_device)
        ok, reason = proc.available()
        asr_status = {"enabled": True, "available": ok, "reason": reason, "loaded": proc.loaded}
    backups = backup.list_backups(s)
    status = {
        "version": APP_VERSION,
        "gpu": monitor.gpu_info(),
        "disk": monitor.disk_info(s),
        "engines": engines,
        "asr": asr_status,
        "queue_size": worker.queue_size,
        "worker_alive": worker.alive or not s.start_worker,
        "worker_busy": worker.busy,
        "ffmpeg": ffmpeg.available(),
        "idle_unload_minutes": s.engine_idle_unload_minutes,
        "backup": {
            "last_at": next((b["created_at"] for b in backups if b["kind"] in ("auto", "manual")), None),
            "interval_hours": s.backup_interval_hours,
            "count": len(backups),
        },
        "recent_errors": list(reversed(monitor.recent_errors.records)),
    }
    status["alerts"] = monitor.alerts(status, s)
    return SystemStatus(**status)


@router.get("/system/backups", response_model=list[BackupOut], tags=["system"], dependencies=[Depends(require_auth)])
def list_backups() -> list[dict]:
    return backup.list_backups(get_settings())


@router.post(
    "/system/backups", response_model=BackupOut, status_code=201, tags=["system"], dependencies=[Depends(require_auth)]
)
async def create_backup(body: BackupIn) -> dict:
    s = get_settings()
    path = await run_in_threadpool(backup.create_backup, s, "manual", body.include_audio)
    return next(b for b in backup.list_backups(s) if b["name"] == path.name)


def _backup_file(name: str):
    try:
        return backup.backup_path(get_settings(), name)
    except backup.BackupError as e:
        raise HTTPException(404, str(e)) from e


@router.get("/system/backups/{name}", tags=["system"], dependencies=[Depends(require_auth)])
def download_backup(name: str) -> FileResponse:
    path = _backup_file(name)
    return FileResponse(path, media_type="application/zip", filename=path.name)


@router.delete("/system/backups/{name}", status_code=204, tags=["system"], dependencies=[Depends(require_auth)])
def delete_backup(name: str) -> None:
    _backup_file(name).unlink()
