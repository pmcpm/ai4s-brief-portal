from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from starlette.responses import FileResponse

from .config import ROOT, settings
from .db import init_db
from .routers import admin, public
from .dataip.router import public_router as dataip_public, admin_router as dataip_admin

from .mcp import mcp_router, self_service_router as mcp_self_service, admin_router as mcp_admin

app = FastAPI(title="AI4Science技术动向简报展示平台", version="1.0.0")
app.include_router(public.router)
app.include_router(mcp_router)
app.include_router(mcp_self_service)
app.include_router(mcp_admin)
app.include_router(dataip_public)
app.include_router(dataip_admin)
app.include_router(admin.router)


@app.on_event("startup")
def startup() -> None:
    if len(settings.session_secret) < 32 or settings.session_secret == "change-me":
        raise RuntimeError("必须通过 SESSION_SECRET 配置安全的会话密钥")
    settings.ensure_dirs()
    init_db()


@app.get("/api/health")
def health():
    return {"ok": True}


frontend = ROOT / "frontend" / "dist"
if frontend.exists():
    class SPAStaticFiles(StaticFiles):
        async def get_response(self, path: str, scope):
            try:
                response = await super().get_response(path, scope)
                if response.status_code == 404 and "." not in Path(path).name:
                    return FileResponse(frontend / "index.html")
                return response
            except Exception as exc:
                if getattr(exc, "status_code", None) == 404 and "." not in Path(path).name:
                    return FileResponse(frontend / "index.html")
                raise

    app.mount("/", SPAStaticFiles(directory=frontend, html=True), name="frontend")
