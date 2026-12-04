"""Injectable wall clock used by cron schedules and event timestamps."""

from datetime import UTC, datetime
from typing import Protocol, runtime_checkable


@runtime_checkable
class Clock(Protocol):
    """Return the current timezone-aware instant."""

    def now(self) -> datetime: ...


class UtcClock:
    """System clock that returns aware UTC datetimes."""

    def now(self) -> datetime:
        return datetime.now(UTC)


__all__ = ["Clock", "UtcClock"]
