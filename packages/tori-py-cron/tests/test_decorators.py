from __future__ import annotations

from tori_py_cron import Cron, Interval, OverlapPolicy
from tori_py_cron.decorators import (
    CronMetadata,
    IntervalMetadata,
    get_schedule_metadata,
)


def test_cron_metadata_keeps_expression_and_defaults_to_skip() -> None:
    class Tasks:
        @Cron("*/5 * * * *")
        async def compact(self) -> None:
            pass

    assert get_schedule_metadata(Tasks.compact) == CronMetadata(
        "*/5 * * * *", OverlapPolicy.SKIP
    )


def test_interval_metadata_keeps_seconds_and_configured_overlap() -> None:
    class Tasks:
        @Interval(2.5, overlap=OverlapPolicy.ALLOW)
        async def refresh(self) -> None:
            pass

    assert get_schedule_metadata(Tasks.refresh) == IntervalMetadata(
        2.5, OverlapPolicy.ALLOW
    )
