from __future__ import annotations

from datetime import datetime, timezone


def ensure_aware(dt: datetime | None) -> datetime | None:
    """SQLite returns naive datetimes; normalize everything to UTC-aware."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def seconds_between(start: datetime | None, end: datetime | None) -> int:
    start = ensure_aware(start)
    end = ensure_aware(end) or now_utc()
    if start is None:
        return 0
    return max(1, int((end - start).total_seconds()))
