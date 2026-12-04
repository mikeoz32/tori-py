"""Task request and lifecycle records for Persistent Streams."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from uuid import UUID

import msgspec
from tori_py_persistent_streams import (
    PartitionKeyResolver,
    StreamBinding,
)
from tori_py_persistent_streams_core import StreamDefinition

from tori_py_cron.decorators import OverlapPolicy

CRON_REQUEST_STREAM = "tori-cron-requests"
CRON_EVENT_STREAM = "tori-cron-events"
CRON_REQUEST_GROUP = "tori-cron-workers"


class TaskRunState(StrEnum):
    """Published lifecycle transition for one scheduled occurrence."""

    STARTED = "started"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    SKIPPED = "skipped"


class TaskRunRequested(msgspec.Struct, frozen=True):
    """Durable request to invoke one statically registered scheduled method."""

    task_id: str
    run_id: UUID
    scheduled_for: datetime
    overlap: OverlapPolicy


class TaskRunEvent(msgspec.Struct, frozen=True):
    """Append-only task lifecycle event suitable for application projections."""

    event_id: UUID
    task_id: str
    run_id: UUID
    state: TaskRunState
    scheduled_for: datetime
    occurred_at: datetime
    error_type: str | None = None


class CronJsonCodec[PayloadT: msgspec.Struct]:
    """Small msgspec JSON codec for the package's fixed stream DTOs."""

    def encode(self, payload: PayloadT) -> bytes:
        return msgspec.json.encode(payload)

    def decode(self, payload: bytes, target: type[PayloadT]) -> PayloadT:
        return msgspec.json.decode(payload, type=target)


class _RequestPartitionKey(PartitionKeyResolver[TaskRunRequested]):
    def resolve(self, payload: TaskRunRequested) -> bytes:
        return payload.run_id.bytes


class _EventPartitionKey(PartitionKeyResolver[TaskRunEvent]):
    def resolve(self, payload: TaskRunEvent) -> bytes:
        return payload.task_id.encode("utf-8")


def cron_stream_bindings(
    *, partition_count: int = 8
) -> tuple[StreamBinding[TaskRunRequested], StreamBinding[TaskRunEvent]]:
    """Return the two bindings to add to the application's single stream root."""

    if partition_count <= 0:
        raise ValueError("partition_count must be positive")
    return (
        StreamBinding(
            alias=CRON_REQUEST_STREAM,
            definition=StreamDefinition("tori-cron-requests-v1", partition_count),
            payload_type=TaskRunRequested,
            codec=CronJsonCodec(),
            partition_key_resolver=_RequestPartitionKey(),
        ),
        StreamBinding(
            alias=CRON_EVENT_STREAM,
            definition=StreamDefinition("tori-cron-events-v1", partition_count),
            payload_type=TaskRunEvent,
            codec=CronJsonCodec(),
            partition_key_resolver=_EventPartitionKey(),
        ),
    )


__all__ = [
    "CRON_EVENT_STREAM",
    "CRON_REQUEST_GROUP",
    "CRON_REQUEST_STREAM",
    "CronJsonCodec",
    "TaskRunEvent",
    "TaskRunRequested",
    "TaskRunState",
    "cron_stream_bindings",
]
