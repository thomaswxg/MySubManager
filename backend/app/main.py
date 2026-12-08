from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api import auth, config, groups, nodes, sub_delivery, subscriptions, system, users, xray
from app.core.config import get_settings
from app.core.logging_utils import redact_sensitive
from app.core.scheduler import scheduler_manager
from app.core.security import hash_password
from app.database.database import SessionLocal, init_db
from app.database.models import User


def _seed_default_admin() -> None:
    settings = get_settings()
    db = SessionLocal()
    try:
        if db.query(User).count() == 0 and settings.default_admin_username and settings.default_admin_password:
            admin = User(
                username=settings.default_admin_username,
                password_hash=hash_password(settings.default_admin_password),
                role="admin",
                is_active=True,
            )
            db.add(admin)
            db.commit()
    finally:
        db.close()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    _seed_default_admin()
    scheduler_manager.start()
    try:
        yield
    finally:
        scheduler_manager.shutdown()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        version="1.0.0",
        description="MySub Manager 网络代理订阅管理系统 REST API",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.exception_handler(HTTPException)
    async def http_exception_handler(_request: Request, exc: HTTPException) -> JSONResponse:
        msg = redact_sensitive(str(exc.detail))
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "success": False,
                "detail": msg,
                "error": {
                    "code": f"HTTP_{exc.status_code}",
                    "message": msg,
                    "details": None,
                },
            },
        )

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(_request: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content={
                "success": False,
                "detail": "Request validation failed",
                "error": {
                    "code": "VALIDATION_ERROR",
                    "message": "Request validation failed",
                    "details": exc.errors(),
                },
            },
        )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(_request: Request, exc: Exception) -> JSONResponse:
        safe_msg = redact_sensitive(str(exc)) if settings.debug else "Internal server error"
        return JSONResponse(
            status_code=500,
            content={
                "success": False,
                "detail": safe_msg,
                "error": {
                    "code": "INTERNAL_ERROR",
                    "message": safe_msg,
                    "details": None,
                },
            },
        )

    @app.get("/health", tags=["Health"])
    def health_check() -> dict[str, Any]:
        return {"status": "ok", "app": settings.app_name, "version": "1.0.0"}

    api_prefix = "/api/v1"
    app.include_router(auth.router, prefix=api_prefix)
    app.include_router(users.router, prefix=api_prefix)
    app.include_router(subscriptions.router, prefix=api_prefix)
    app.include_router(nodes.router, prefix=api_prefix)
    app.include_router(groups.router, prefix=api_prefix)
    app.include_router(config.router, prefix=api_prefix)
    app.include_router(sub_delivery.api_router, prefix=api_prefix)
    app.include_router(sub_delivery.public_router)
    app.include_router(xray.router, prefix=api_prefix)
    app.include_router(xray.public_router)
    app.include_router(system.router, prefix=api_prefix)

    # Serve built frontend assets or built-in fallback web UI
    project_root = Path(__file__).resolve().parents[3]
    frontend_dist = project_root / "frontend" / "dist"
    static_fallback = Path(__file__).resolve().parent / "static"

    ui_dir = frontend_dist if (frontend_dist / "index.html").exists() else static_fallback
    if (ui_dir / "assets").exists():
        app.mount("/assets", StaticFiles(directory=str(ui_dir / "assets")), name="assets")

    if (ui_dir / "index.html").exists():
        index_file = ui_dir / "index.html"

        @app.get("/", include_in_schema=False)
        async def serve_spa_root():
            return FileResponse(str(index_file))

        @app.get("/{full_path:path}", include_in_schema=False)
        async def serve_spa_catchall(full_path: str):
            if full_path.startswith(("api/", "sub/", "docs", "redoc", "openapi.json", "health")):
                raise HTTPException(status_code=404, detail="Not found")
            candidate = ui_dir / full_path
            if candidate.is_file():
                return FileResponse(str(candidate))
            return FileResponse(str(index_file))

    return app


app = create_app()

if __name__ == "__main__":
    import uvicorn

    cfg = get_settings()
    uvicorn.run("app.main:app", host=cfg.host, port=cfg.port, reload=cfg.debug)
