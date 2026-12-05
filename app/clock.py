"""Single clock seam so tests can move time without touching business code."""

from datetime import datetime, timezone

_override: datetime | None = None


def now() -> datetime:
    if _override is not None:
        return _override
    return datetime.now(timezone.utc)


def set_now(value: datetime) -> None:
    """Pin the clock. Naive values are treated as UTC."""
    global _override
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    _override = value


def reset() -> None:
    global _override
    _override = None


def as_utc(value: datetime | None) -> datetime | None:
    """SQLite drops tzinfo on read; normalise every stored instant to UTC."""
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)