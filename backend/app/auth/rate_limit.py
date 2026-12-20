"""In-memory sliding-window rate limiter for authentication endpoints."""

from __future__ import annotations

import math
import threading
import time
from collections import deque


class SlidingWindowRateLimiter:
    """Bounded per-key sliding-window rate limiter."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._hits: dict[str, deque[float]] = {}

    def check_and_record(
        self,
        key: str,
        *,
        limit: int,
        window_seconds: int,
    ) -> tuple[bool, int]:
        """Return ``(allowed, retry_after_seconds)``."""

        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            bucket = self._hits.get(key)
            if bucket is None:
                bucket = deque()
                self._hits[key] = bucket
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= limit:
                retry_after = max(1, math.ceil(bucket[0] + window_seconds - now))
                return False, retry_after
            bucket.append(now)
            if len(self._hits) > 10000:
                self._prune_locked(now)
            return True, 0

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()

    def _prune_locked(self, now: float) -> None:
        stale = [k for k, v in self._hits.items() if not v or (now - v[-1]) > 3600]
        for key in stale:
            self._hits.pop(key, None)


auth_rate_limiter = SlidingWindowRateLimiter()
run_create_rate_limiter = SlidingWindowRateLimiter()
