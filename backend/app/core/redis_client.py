from __future__ import annotations

import asyncio

import redis.asyncio as aioredis

from app.core.config import get_settings
from app.core.logging import get_logger

logger = get_logger(__name__)

_redis_client: aioredis.Redis | None = None
_redis_loop: asyncio.AbstractEventLoop | None = None
_redis_override: bool = False


async def get_redis() -> aioredis.Redis | None:
    """Return shared async Redis client, safely re-initializing if the event loop changed."""
    global _redis_client, _redis_loop
    if _redis_override:
        return _redis_client

    try:
        current_loop = asyncio.get_running_loop()
    except RuntimeError:
        current_loop = None

    if _redis_client is not None and (
        _redis_loop is not current_loop or (_redis_loop is not None and _redis_loop.is_closed())
    ):
        _redis_client = None
        _redis_loop = None

    if _redis_client is None:
        settings = get_settings()
        try:
            _redis_client = aioredis.from_url(
                settings.redis_url,
                encoding="utf-8",
                decode_responses=True,
                socket_connect_timeout=2,
                socket_timeout=4,
            )
            _redis_loop = current_loop
        except Exception as exc:
            logger.warning("redis_init_failed", error=str(exc))
            return None
    return _redis_client


def set_redis_client(client: aioredis.Redis | None) -> None:
    """Allow dependency/test override of the global Redis client."""
    global _redis_client, _redis_loop, _redis_override
    _redis_client = client
    _redis_override = client is not None
    _redis_loop = None


async def close_redis() -> None:
    """Close shared Redis connection pool."""
    global _redis_client, _redis_loop, _redis_override
    if _redis_client is not None:
        await _redis_client.aclose()
        _redis_client = None
    _redis_loop = None
    _redis_override = False


async def check_redis_health() -> tuple[bool, str]:
    """Ping Redis to verify connectivity."""
    try:
        client = await get_redis()
        if client is None:
            return False, "Redis client unavailable"
        pong = await client.ping()
        return bool(pong), "connected" if pong else "ping failed"
    except Exception as exc:
        return False, str(exc)
