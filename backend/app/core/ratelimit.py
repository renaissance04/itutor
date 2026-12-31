from __future__ import annotations

import time
from collections import defaultdict, deque

from app.core.config import settings
from app.core.errors import RateLimitError

_buckets: dict[str, deque[float]] = defaultdict(deque)
_WINDOW = 60.0


def check_rate_limit(key: str, limit: int | None = None) -> None:
    """In-memory sliding-window limiter. Replace with Redis in production."""
    limit = limit or settings.rate_limit_per_minute
    now = time.time()
    bucket = _buckets[key]
    while bucket and now - bucket[0] > _WINDOW:
        bucket.popleft()
    if len(bucket) >= limit:
        raise RateLimitError()
    bucket.append(now)


def reset_rate_limits() -> None:
    _buckets.clear()
