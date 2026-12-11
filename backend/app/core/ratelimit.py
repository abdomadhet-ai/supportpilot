"""Fixed-window rate limiting in Redis.

If Redis is unreachable the limiter lets requests through (fail open) and logs it:
ingestion staying up matters more than the limit during a Redis outage.
"""

import logging
import time
from functools import lru_cache
from typing import Protocol

import redis

from app.config import get_settings

log = logging.getLogger(__name__)


class RateLimiter(Protocol):
    def allow(self, key: str, limit: int, window_seconds: int = 60) -> bool: ...


class RedisRateLimiter:
    def __init__(self, client: redis.Redis) -> None:
        self.client = client

    def allow(self, key: str, limit: int, window_seconds: int = 60) -> bool:
        bucket = int(time.time() // window_seconds)
        rkey = f"rl:{key}:{bucket}"
        try:
            pipe = self.client.pipeline()
            pipe.incr(rkey)
            pipe.expire(rkey, window_seconds + 1)
            count, _ = pipe.execute()
        except redis.RedisError:
            log.warning("rate limiter unavailable; allowing request", exc_info=True)
            return True
        return int(count) <= limit


class MemoryRateLimiter:
    """For tests."""

    def __init__(self) -> None:
        self.counts: dict[str, int] = {}

    def allow(self, key: str, limit: int, window_seconds: int = 60) -> bool:
        self.counts[key] = self.counts.get(key, 0) + 1
        return self.counts[key] <= limit


@lru_cache
def get_rate_limiter() -> RateLimiter:
    return RedisRateLimiter(redis.Redis.from_url(get_settings().redis_url, socket_timeout=0.5))
