from __future__ import annotations

import logging
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api import audio, dictionary, group_resources, groups, projects, system, text, voices
from app.api import settings as settings_api
from app.core.config import APP_VERSION, get_settings
from app.core.db import init_engine, session_scope
from app.engines.registry import get_manager, init_manager
from app.mcp_tools import build_mcp
from app.mcp_tools.server import exports_route, token_cache, uploads_route
from app.services import app_settings
from app.services.dictionary import seed_if_empty
from app.services.maintenance import Maintenance
from app.services.monitor import recent_errors
from app.services.qc import asr
from app.workers.generation import init_worker

log = logging.getLogger("app")


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    settings.ensure_dirs()
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[
            logging.StreamHandler(),
            logging.FileHandler(settings.storage_dir / "logs" / "server.log", encoding="utf-8"),
        ],
    )
    if recent_errors not in logging.getLogger().handlers:
        logging.getLogger().addHandler(recent_errors)
    init_engine(settings.db_path)
    with session_scope() as s:
        seed_if_empty(s, settings.pronunciation_seed)
        app_settings.apply_overrides(settings, s)  # 网页上改过的设置优先于 .env
    manager = init_manager(settings.engine_ids)
    if settings.default_engine not in manager.ids():
        log.warning("默认引擎 %s 未启用", settings.default_engine)
    worker = init_worker(settings)
    maintenance = Maintenance(settings)
    if settings.start_worker:
        worker.start()
        maintenance.start()
    if settings.preload_engine and settings.default_engine in manager.ids():

        def _preload() -> None:
            try:
                manager.acquire(settings.default_engine)
            except Exception:  # noqa: BLE001
                log.exception("预加载引擎 %s 失败", settings.default_engine)

        threading.Thread(target=_preload, name="engine-preload", daemon=True).start()
    if settings.dev_no_auth:
        log.warning("已开启 DEV_NO_AUTH 调试模式：仅本机回环地址（127.0.0.1 / ::1）免口令访问")
    elif not settings.app_access_token:
        log.warning("未设置 APP_ACCESS_TOKEN，接口不鉴权，仅适合本机开发")
    token_cache.invalidate()
    async with app.state.mcp.session_manager.run():
        yield
    maintenance.stop()
    worker.stop()
    get_manager().unload_all()  # 结束模型子进程，释放显存
    asr.shutdown()


class WebFiles(StaticFiles):
    """网页静态文件。assets/ 下的文件名带内容哈希，可长期缓存；index.html 等每次都向服务器确认，
    否则升级后浏览器可能还在用旧的 index.html，加载旧版界面。"""

    async def get_response(self, path: str, scope):  # noqa: ANN001
        response = await super().get_response(path, scope)
        if path.replace("\\", "/").startswith("assets/"):  # Windows 上 path 是反斜杠分隔
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        else:
            response.headers["Cache-Control"] = "no-cache"
        return response


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title="DubDesk", version=APP_VERSION, lifespan=lifespan)

    # MCP（AI 客户端接入）：路由须在网页静态文件之前注册
    app.state.mcp, mcp_route = build_mcp()
    app.router.routes.append(mcp_route)
    app.router.routes.append(exports_route())
    app.router.routes.append(uploads_route())

    api_prefix = "/api/v1"
    for module in (system, voices, text, groups, group_resources, projects, dictionary, audio, settings_api):
        app.include_router(module.router, prefix=api_prefix)

    @app.exception_handler(RuntimeError)
    async def runtime_error(_request, exc: RuntimeError):  # noqa: ANN001
        log.exception("未处理的错误")
        return JSONResponse(status_code=500, content={"detail": str(exc)})

    if settings.frontend_dist.is_dir():
        app.mount("/", WebFiles(directory=settings.frontend_dist, html=True), name="web")
    else:

        @app.get("/", include_in_schema=False)
        def index() -> JSONResponse:
            return JSONResponse(
                {"message": "Web 客户端尚未构建：在 frontend 目录运行 npm run build。API 文档见 /docs"}
            )

    return app


app = create_app()
