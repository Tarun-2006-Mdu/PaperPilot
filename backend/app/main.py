from __future__ import annotations

import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.v1 import api_router
from app.core.config import get_settings
from app.core.logging import configure_logging, get_logger
from app.core.redis_client import check_redis_health, close_redis, get_redis
from app.database.database import check_database_health
from app.rag.vector_store import QdrantVectorStore

settings = get_settings()
configure_logging(settings.log_level)
logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings.ensure_storage_dirs()
    logger.info("paperpilot_startup", env=settings.app_env)
    yield
    await close_redis()
    logger.info("paperpilot_shutdown")


app = FastAPI(
    title="PaperPilot AI API",
    description="AI-Powered Research Paper Discovery, Analysis, RAG and Recommendation Platform.",
    version="0.1.0",
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url="/openapi.json",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)


@app.middleware("http")
async def security_headers_and_rate_limit(request: Request, call_next) -> Response:
    start = time.monotonic()

    # Basic Redis-backed per-IP API rate limit (skips health endpoints)
    if request.url.path.startswith("/api/"):
        redis = await get_redis()
        if redis is not None:
            client_ip = request.client.host if request.client else "unknown"
            bucket_key = f"api_rl:{client_ip}:{int(time.time() // 60)}"
            try:
                count = await redis.incr(bucket_key)
                if count == 1:
                    await redis.expire(bucket_key, 65)
                if count > settings.api_rate_limit_per_minute:
                    return JSONResponse(
                        status_code=429,
                        content={"detail": "API rate limit exceeded. Please wait a minute."},
                    )
            except Exception:
                pass

    response = await call_next(request)
    elapsed_ms = round((time.monotonic() - start) * 1000, 2)

    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=()"

    if request.url.path.startswith("/api/"):
        logger.info(
            "http_request",
            method=request.method,
            path=request.url.path,
            status_code=response.status_code,
            duration_ms=elapsed_ms,
        )
    return response


@app.get("/health", tags=["Health"])
async def health_check() -> dict:
    return {"status": "healthy", "service": "paperpilot-backend"}


@app.get("/ready", tags=["Health"])
async def readiness_check() -> JSONResponse:
    db_ok, db_msg = await check_database_health()
    redis_ok, redis_msg = await check_redis_health()
    qdrant_ok, qdrant_msg = QdrantVectorStore().check_health()

    ready = db_ok
    status_code = 200 if ready else 503
    return JSONResponse(
        status_code=status_code,
        content={
            "status": "ready" if ready else "degraded",
            "dependencies": {
                "postgresql": {"ok": db_ok, "detail": db_msg},
                "redis": {"ok": redis_ok, "detail": redis_msg},
                "qdrant": {"ok": qdrant_ok, "detail": qdrant_msg},
            },
        },
    )


app.include_router(api_router, prefix=settings.api_v1_prefix)
