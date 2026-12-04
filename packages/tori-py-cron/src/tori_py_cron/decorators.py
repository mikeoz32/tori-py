"""Typed metadata decorators for static cron and interval declarations."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum

from tori_py import MetadataKey, Reflector, metadata


class OverlapPolicy(StrEnum):
    """Policy for a schedule that fires while its previous run is active."""

    SKIP = "skip"
    ALLOW = "allow"


@dataclass(frozen=True, slots=True)
class CronMetadata:
    expression: str
    overlap: OverlapPolicy


@dataclass(frozen=True, slots=True)
class IntervalMetadata:
    seconds: float
    overlap: OverlapPolicy


type ScheduleMetadata = CronMetadata | IntervalMetadata

_SCHEDULE_KEY: MetadataKey[ScheduleMetadata] = MetadataKey("tori_py_cron.schedule")
_REFLECTOR = Reflector()


def Cron[TargetT](
    expression: str,
    *,
    overlap: OverlapPolicy = OverlapPolicy.SKIP,
) -> Callable[[TargetT], TargetT]:
    """Declare a croniter expression on one async provider method."""

    return metadata(_SCHEDULE_KEY, CronMetadata(expression, overlap))


def Interval[TargetT](
    seconds: float,
    *,
    overlap: OverlapPolicy = OverlapPolicy.SKIP,
) -> Callable[[TargetT], TargetT]:
    """Declare a fixed elapsed interval on one async provider method."""

    return metadata(_SCHEDULE_KEY, IntervalMetadata(seconds, overlap))


def get_schedule_metadata(target: object) -> ScheduleMetadata | None:
    """Return direct scheduling metadata from one method function."""

    return _REFLECTOR.get_own(_SCHEDULE_KEY, target)


__all__ = [
    "Cron",
    "CronMetadata",
    "Interval",
    "IntervalMetadata",
    "OverlapPolicy",
    "ScheduleMetadata",
    "get_schedule_metadata",
]
