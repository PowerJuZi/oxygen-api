"""FastAPI 应用入口：API 路由、网关中间件与静态前端。"""
from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from . import bootstrap, config, video_tools
from .manager_client import manager
from .routers import admin, auth, gateway, pool, tools, user

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)
log = logging.getLogger("relay")


async def _startup_auto_connect() -> None:
    try:
        res = await bootstrap.auto_connect_manager(force=False)
        if res.get("ok") and not res.get("skipped"):
            log.info("上游自动连接：%s", res.get("message"))
        elif not res.get("ok"):
            log.info("上游自动连接未完成：%s", res.get("message"))
    except Exception as exc:  # noqa: BLE001
        log.warning("联动自动连接异常：%s", exc)


@asynccontextmanager
async def lifespan(_: FastAPI):
    bootstrap.init()
    video_tools.warmup()
    task = asyncio.create_task(_startup_auto_connect())
    try:
        yield
    finally:
        task.cancel()
        await gateway.close_http_client()
        await manager.close()


app = FastAPI(
    title=config.SITE_NAME,
    version=config.VERSION,
    lifespan=lifespan,
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)


@app.middleware("http")
async def relay_middleware(request: Request, call_next):
    path = request.url.path
    # 网关 /v1/*：允许任意浏览器来源直接调用（Bearer 令牌鉴权，不依赖 cookie）
    if path == "/v1" or path.startswith("/v1/"):
        if request.method == "OPTIONS":
            return Response(
                status_code=204,
                headers={
                    "Access-Control-Allow-Origin": "*",
                    "Access-Control-Allow-Methods": "GET, POST, PUT, PATCH, DELETE, OPTIONS",
                    "Access-Control-Allow-Headers": request.headers.get("access-control-request-headers")
                    or "Authorization, Content-Type, X-API-Key",
                    "Access-Control-Max-Age": "86400",
                },
            )
        resp = await call_next(request)
        resp.headers.setdefault("Access-Control-Allow-Origin", "*")
        return resp

    # 管理/用户接口：拒绝跨站写请求（SameSite=Lax 之外再加一层）
    if path.startswith("/api/") and request.method not in ("GET", "HEAD", "OPTIONS"):
        if (request.headers.get("sec-fetch-site") or "").lower() == "cross-site":
            return JSONResponse({"detail": "跨站请求被拒绝"}, status_code=403)

    resp = await call_next(request)
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("Referrer-Policy", "no-referrer")
    return resp


app.include_router(auth.router)
app.include_router(user.router)
app.include_router(admin.router)
app.include_router(pool.router)
app.include_router(tools.router)
app.include_router(gateway.router)


@app.get("/api/healthz")
def healthz() -> dict:
    return {"ok": True, "service": "oxygen-api", "version": config.VERSION}


app.mount("/static", StaticFiles(directory=str(config.STATIC_DIR)), name="static")


@app.get("/")
def index() -> FileResponse:
    resp = FileResponse(config.STATIC_DIR / "index.html")
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.get("/favicon.ico")
def favicon() -> Response:
    return Response(status_code=204)
