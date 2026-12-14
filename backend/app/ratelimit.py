"""In-process sliding-window rate limiter.

Fine for a single backend instance. For several instances behind a load balancer, move the
counters to Redis (same interface) — see docs/SECURITY.md.
"""
from __future__ import annotations

import threading
import time
from collections import defaultdict, deque

from fastapi import Request

from .errors import AppError


class RateLimited(AppError):
    status_code = 429
    code = "rate_limited"


class SlidingWindowLimiter:
    def __init__(self) -> None:
        self._hits: dict[str, deque] = defaultdict(deque)
        self._lock = threading.Lock()

    def hit(self, key: str, limit: int, window_s: int) -> tuple[bool, int]:
        now = time.monotonic()
        with self._lock:
            q = self._hits[key]
            while q and now - q[0] > window_s:
                q.popleft()
            if len(q) >= limit:
                retry = int(window_s - (now - q[0])) + 1
                return False, retry
            q.append(now)
            return True, 0

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


limiter = SlidingWindowLimiter()

# (limit, window seconds)
LIMITS = {
    "global": (600, 60),
    "login": (10, 60),
    "ai": (30, 60),
    "scan": (6, 60),
    "fetch": (30, 60),
}


def client_ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for")
    if fwd:
        return fwd.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def rate_limit(bucket: str):
    """FastAPI dependency: limits per authenticated principal (or IP when anonymous)."""
    limit, window = LIMITS[bucket]

    def dep(request: Request) -> None:
        p = getattr(request.state, "principal", None)
        who = p.email if p else client_ip(request)
        ok, retry = limiter.hit(f"{bucket}:{who}", limit, window)
        if not ok:
            raise RateLimited(f"Too many requests. Try again in {retry}s.", detail={"retry_after": retry})
    return dep
