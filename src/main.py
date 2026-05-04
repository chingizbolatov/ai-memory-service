from __future__ import annotations

import sys
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from loguru import logger

from src.config import settings
from src.db import run_migrations, close_pool
from src.routes import turns, recall, search, users, sessions

# --- Logging setup ---
logger.remove()
logger.configure(extra={"request_id": "system"})
logger.add(
    sys.stderr,
    format="<green>{time:HH:mm:ss}</green> | <level>{level:<7}</level> | {extra[request_id]} | {message}",
    level="INFO",
)


# --- Lifespan ---
@asynccontextmanager
async def lifespan(app: FastAPI):
    await run_migrations()
    logger.info("App started", request_id="startup")
    yield
    await close_pool()
    logger.info("App stopped", request_id="shutdown")


app = FastAPI(title="Memory Service", lifespan=lifespan)

# --- Include routers ---
app.include_router(turns.router)
app.include_router(recall.router)
app.include_router(search.router)
app.include_router(users.router)
app.include_router(sessions.router)


# --- Middleware: request_id + logging + body size + auth ---
@app.middleware("http")
async def request_middleware(request: Request, call_next):
    request_id = str(uuid.uuid4())[:8]

    # Body size check
    content_length = request.headers.get("content-length")
    if content_length and int(content_length) > settings.max_body_bytes:
        return JSONResponse(status_code=413, content={"detail": "Request body too large"})

    # Auth check
    if settings.memory_auth_token:
        auth = request.headers.get("authorization", "")
        expected = f"Bearer {settings.memory_auth_token}"
        if auth != expected and request.url.path != "/health":
            return JSONResponse(status_code=401, content={"detail": "Unauthorized"})

    start = time.monotonic()
    with logger.contextualize(request_id=request_id):
        response: Response = await call_next(request)
        duration_ms = round((time.monotonic() - start) * 1000)
        logger.info(
            f"{request.method} {request.url.path} -> {response.status_code} ({duration_ms}ms)"
        )
    return response


# --- Health endpoint ---
@app.get("/health")
async def health():
    from src.db import get_pool

    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute("SELECT 1")
    return {"status": "ok"}


# --- Global exception handlers ---
@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    logger.error(f"Unhandled error: {exc}", request_id="error")
    return JSONResponse(status_code=500, content={"detail": "Internal server error"})
