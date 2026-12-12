from __future__ import annotations

import asyncio
import time

from app.core.logging import get_logger
from app.core.redis_client import get_redis

logger = get_logger(__name__)

# Atomic Lua script to reserve the next available slot across all workers/processes.
# KEYS[1]: key storing next_allowed_timestamp (float seconds)
# ARGV[1]: minimum interval in seconds (e.g. 1.25)
# Returns string wait_seconds that the caller must sleep before executing the HTTP request.
_RESERVE_SLOT_LUA = """
local key = KEYS[1]
local min_interval = tonumber(ARGV[1])
local now_parts = redis.call('TIME')
local now = tonumber(now_parts[1]) + (tonumber(now_parts[2]) / 1000000.0)
local next_allowed = tonumber(redis.call('GET', key))
local scheduled = now
if next_allowed ~= nil and next_allowed > now then
    scheduled = next_allowed
end
local new_next = scheduled + min_interval
redis.call('SET', key, string.format('%.6f', new_next), 'EX', 60)
local wait_time = scheduled - now
if wait_time < 0 then
    wait_time = 0
end
return string.format('%.6f', wait_time)
"""


class GlobalRateLimiter:
    """
    Redis-backed distributed rate limiter with in-process asyncio lock fallback.
    Enforces a strict minimum interval across all endpoints and workers.
    """

    def __init__(self, name: str, min_interval_seconds: float = 1.25) -> None:
        self.name = name
        self.min_interval_seconds = max(min_interval_seconds, 1.25)
        self._redis_key = f"ratelimit:{name}:next_allowed_at"
        self._local_lock = asyncio.Lock()
        self._local_next_allowed: float = 0.0

    async def acquire(self, redis_client: object | None = None) -> float:
        """
        Wait until a global rate-limit slot is available.
        Returns the number of seconds slept.
        """
        client = redis_client if redis_client is not None else await get_redis()

        async with self._local_lock:
            now = time.monotonic()
            local_scheduled = max(now, self._local_next_allowed)
            local_wait = max(0.0, local_scheduled - now)

            redis_wait: float | None = None
            if client is not None:
                try:
                    wait_str = await client.eval(  # type: ignore[attr-defined]
                        _RESERVE_SLOT_LUA,
                        1,
                        self._redis_key,
                        str(self.min_interval_seconds),
                    )
                    redis_wait = max(0.0, float(wait_str))
                except Exception as exc:
                    logger.warning(
                        "rate_limiter_redis_fallback",
                        limiter=self.name,
                        error=str(exc),
                    )

            wait_seconds = max(local_wait, redis_wait if redis_wait is not None else 0.0)
            self._local_next_allowed = now + wait_seconds + self.min_interval_seconds

        if wait_seconds > 0:
            await asyncio.sleep(wait_seconds)
        return wait_seconds

    async def push_back(self, delay_seconds: float, redis_client: object | None = None) -> None:
        """Push the global next-allowed timestamp forward (e.g., after HTTP 429 Retry-After)."""
        delay = max(delay_seconds, self.min_interval_seconds)
        client = redis_client if redis_client is not None else await get_redis()
        if client is not None:
            try:
                now_sec = time.time()
                await client.set(self._redis_key, f"{now_sec + delay:.6f}", ex=120)  # type: ignore[attr-defined]
                return
            except Exception:
                pass
        async with self._local_lock:
            self._local_next_allowed = max(self._local_next_allowed, time.monotonic() + delay)


# Single shared global limiter instance for all Semantic Scholar endpoints.
semantic_scholar_rate_limiter = GlobalRateLimiter(
    name="semantic_scholar",
    min_interval_seconds=1.25,
)
