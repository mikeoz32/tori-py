from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

import pytest
from tori_py_cron import (
    CRON_EVENT_STREAM,
    CRON_REQUEST_STREAM,
    OverlapPolicy,
    TaskRunEvent,
    TaskRunRequested,
    TaskRunState,
    cron_stream_bindings,
)
from tori_py_cron.events import (
    CronJsonCodec,
    _EventPartitionKey,
    _RequestPartitionKey,
)


def test_stream_bindings_define_separate_request_and_lifecycle_contracts() -> None:
    request_binding, event_binding = cron_stream_bindings(partition_count=3)

    assert request_binding.alias == CRON_REQUEST_STREAM
    assert request_binding.definition.name == "tori-cron-requests-v1"
    assert request_binding.definition.partition_count == 3
    assert request_binding.payload_type is TaskRunRequested
    assert request_binding.producer_name is None
    assert event_binding.alias == CRON_EVENT_STREAM
    assert event_binding.definition.name == "tori-cron-events-v1"
    assert event_binding.definition.partition_count == 3
    assert event_binding.payload_type is TaskRunEvent
    assert event_binding.producer_name is None


@pytest.mark.parametrize("partition_count", [0, -1])
def test_stream_bindings_require_a_positive_partition_count(
    partition_count: int,
) -> None:
    with pytest.raises(ValueError, match="partition_count must be positive"):
        cron_stream_bindings(partition_count=partition_count)


def test_request_codec_round_trips_overlap_policy_and_occurrence_fields() -> None:
    run_id = UUID("5a00cc94-b263-4d1a-9f29-171a14dbd5ca")
    request = TaskRunRequested(
        task_id="example.Housekeeping.compact",
        run_id=run_id,
        scheduled_for=datetime(2026, 12, 4, 12, 0, tzinfo=UTC),
        overlap=OverlapPolicy.ALLOW,
    )
    codec: CronJsonCodec[TaskRunRequested] = CronJsonCodec()

    decoded = codec.decode(codec.encode(request), TaskRunRequested)

    assert decoded == request


def test_lifecycle_codec_round_trips_terminal_event_fields() -> None:
    event_id = UUID("62f58873-cfdc-4305-8fa5-2a1fd6507180")
    run_id = UUID("a3c9ad87-4e0f-4a6d-af57-daa05a1b0d48")
    event = TaskRunEvent(
        event_id=event_id,
        task_id="example.Housekeeping.compact",
        run_id=run_id,
        state=TaskRunState.FAILED,
        scheduled_for=datetime(2026, 12, 4, 12, 0, tzinfo=UTC),
        occurred_at=datetime(2026, 12, 4, 12, 0, 2, tzinfo=UTC),
        error_type="builtins.ValueError",
    )
    codec: CronJsonCodec[TaskRunEvent] = CronJsonCodec()

    decoded = codec.decode(codec.encode(event), TaskRunEvent)

    assert decoded == event


def test_stream_partition_keys_follow_run_and_task_identity() -> None:
    run_id = UUID("5a00cc94-b263-4d1a-9f29-171a14dbd5ca")
    request = TaskRunRequested(
        task_id="example.Housekeeping.compact",
        run_id=run_id,
        scheduled_for=datetime(2026, 12, 4, 12, 0, tzinfo=UTC),
        overlap=OverlapPolicy.SKIP,
    )
    event = TaskRunEvent(
        event_id=UUID("62f58873-cfdc-4305-8fa5-2a1fd6507180"),
        task_id=request.task_id,
        run_id=run_id,
        state=TaskRunState.SUCCEEDED,
        scheduled_for=request.scheduled_for,
        occurred_at=datetime(2026, 12, 4, 12, 0, 2, tzinfo=UTC),
    )
    request_resolver = _RequestPartitionKey()
    event_resolver = _EventPartitionKey()

    assert request_resolver.resolve(request) == run_id.bytes
    assert event_resolver.resolve(event) == request.task_id.encode("utf-8")
