"""FastAPI application entry point and static dashboard host."""

from __future__ import annotations

import json
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from .api.routes import router
from .config import FRONTEND_DIST, HANDOVER_REF, ensure_dirs
from .database import connect, init_schema
from .ingestion.bootstrap import bootstrap_reference_data

OPENAPI_TAGS = [{"name": "noc", "description": "Network operations console data"}]


@asynccontextmanager
async def lifespan(app: FastAPI):
    ensure_dirs()
    conn = connect()
    try:
        init_schema(conn)
        bootstrap_reference_data(conn)
    finally:
        conn.close()
    yield


app = FastAPI(
    title="Digiplus NOC Console API",
    version="1.0.0",
    description="480-cell KPI pipeline, incident detection and sleeping-cell evidence.",
    openapi_tags=OPENAPI_TAGS,
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def handover_envelope(request: Request, call_next):
    """Guarantee the contract field on every JSON document.

    The addendum says *every* JSON document, so this also covers errors and
    /openapi.json rather than relying on each handler to remember.
    """
    response = await call_next(request)
    content_type = response.headers.get("content-type", "")
    if "application/json" not in content_type.lower():
        return response
    body = b"".join([chunk async for chunk in response.body_iterator])
    try:
        payload = json.loads(body) if body else None
    except ValueError:
        payload = None
    if isinstance(payload, dict):
        payload.setdefault("handover_ref", HANDOVER_REF)
    else:
        payload = {"handover_ref": HANDOVER_REF, "data": payload}
    encoded = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    headers = {
        key: value
        for key, value in response.headers.items()
        if key.lower() not in {"content-length", "content-encoding"}
    }
    headers["content-length"] = str(len(encoded))
    return Response(
        content=encoded,
        status_code=response.status_code,
        headers=headers,
        media_type=response.headers.get("content-type", "application/json"),
        background=response.background,
    )


@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException):
    return JSONResponse(
        status_code=exc.status_code,
        content={"handover_ref": HANDOVER_REF, "detail": exc.detail},
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    return JSONResponse(
        status_code=500,
        content={"handover_ref": HANDOVER_REF, "detail": "internal server error", "error": str(exc)},
    )


app.include_router(router)


if FRONTEND_DIST.exists():
    assets = FRONTEND_DIST / "assets"
    if assets.exists():
        app.mount("/assets", StaticFiles(directory=assets), name="assets")


@app.get("/", include_in_schema=False)
def index():
    target = FRONTEND_DIST / "index.html"
    if target.exists():
        return FileResponse(target)
    return JSONResponse(
        {
            "handover_ref": HANDOVER_REF,
            "message": "Dashboard not built. Run: cd frontend && npm install && npm run build",
        }
    )


@app.get("/{path:path}", include_in_schema=False)
def spa_or_static(path: str):
    if path.startswith("api/"):
        raise HTTPException(status_code=404, detail="not found")
    target = (FRONTEND_DIST / path).resolve()
    dist = FRONTEND_DIST.resolve()
    if FRONTEND_DIST.exists() and str(target).startswith(str(dist)) and target.is_file():
        return FileResponse(target)
    index_file = FRONTEND_DIST / "index.html"
    if index_file.exists():
        return FileResponse(index_file)
    raise HTTPException(status_code=404, detail="dashboard not built")


if __name__ == "__main__":
    uvicorn.run("backend.app.main:app", host="127.0.0.1", port=8000, reload=False)
