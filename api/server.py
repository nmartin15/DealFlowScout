"""
FastAPI application – thin API layer over the existing DealFlow Scout pipeline.

Start with:
    uvicorn api.server:app --reload --port 8000

The frontend is served as static files from frontend/dist/ (after `npm run build`).
During development, run the Vite dev server separately on port 5173.
"""
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import uuid4

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from api.auth import (
    api_key_length,
    is_api_key_auth_enabled,
    is_health_protection_enabled,
    require_api_key,
    require_api_key_for_health,
)
from api.routes import dashboard, companies, enrichment, runs

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    auth_enabled = is_api_key_auth_enabled()
    health_protected = is_health_protection_enabled()
    key_len = api_key_length()
    logger.info(
        "API auth mode: api_key_enabled=%s, health_protected=%s, api_key_len=%d",
        auth_enabled,
        health_protected,
        key_len,
    )
    try:
        yield
    finally:
        finished = runs.wait_for_active_run(timeout_seconds=10.0)
        if finished:
            logger.info("Run worker shutdown: no active run thread")
        else:
            logger.warning("Run worker shutdown: active run thread still running after timeout")


app = FastAPI(
    title="DealFlow Scout",
    description="Dashboard API for the DealFlow Scout pipeline",
    version="0.1.0",
    lifespan=lifespan,
)


@app.middleware("http")
async def request_id_middleware(request: Request, call_next):
    request_id = request.headers.get("X-Request-ID") or str(uuid4())
    request.state.request_id = request_id
    response = await call_next(request)
    response.headers["X-Request-ID"] = request_id
    return response

# CORS – allow Vite dev server and the production origin
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",   # Vite dev
        "http://localhost:8000",   # Same-origin production
        "http://127.0.0.1:5173",
        "http://127.0.0.1:8000",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ── API routes (registered first, take priority) ──────────────────
@app.get("/api/health")
def health_check(_: None = Depends(require_api_key_for_health)):
    return {"status": "ok", "service": "dealflow-scout-api"}


app.include_router(dashboard.router, dependencies=[Depends(require_api_key)])
app.include_router(companies.router, dependencies=[Depends(require_api_key)])
app.include_router(enrichment.router, dependencies=[Depends(require_api_key)])
app.include_router(runs.router, dependencies=[Depends(require_api_key)])


@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException):
    request_id = getattr(request.state, "request_id", str(uuid4()))
    return JSONResponse(
        status_code=exc.status_code,
        headers=exc.headers or None,
        content={"detail": exc.detail, "request_id": request_id},
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    request_id = getattr(request.state, "request_id", str(uuid4()))
    logger.exception("Unhandled API exception request_id=%s: %s", request_id, exc)
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error", "request_id": request_id},
    )


# ── Serve built frontend (SPA catch-all) ──────────────────────────
_frontend_dist = Path(__file__).resolve().parent.parent / "frontend" / "dist"

if _frontend_dist.is_dir():
    # Mount static assets (JS, CSS, images) at /assets
    _assets_dir = _frontend_dist / "assets"
    if _assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=str(_assets_dir)), name="assets")

    # Serve favicon and other root-level static files
    @app.get("/favicon.svg")
    async def favicon():
        return FileResponse(str(_frontend_dist / "favicon.svg"))

    # SPA catch-all: any non-API route serves index.html
    @app.get("/{full_path:path}")
    async def serve_spa(request: Request, full_path: str):
        # Don't catch API routes
        if full_path.startswith("api/"):
            return JSONResponse({"detail": "Not Found"}, status_code=404)
        index = _frontend_dist / "index.html"
        if index.is_file():
            return FileResponse(str(index))
        return JSONResponse({"detail": "Frontend not built"}, status_code=404)
