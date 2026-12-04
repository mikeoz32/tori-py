from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import timedelta
from typing import Annotated

import pytest
from tori_py import (
    BootstrapError,
    DeferredModule,
    NestApplication,
    controller,
    injectable,
    module,
)
from tori_py_cron import (
    CRON_EVENT_STREAM,
    CRON_REQUEST_STREAM,
    CronConfigurationError,
    CronModule,
    Interval,
    TaskRunEvent,
    TaskRunRequested,
    TaskRunState,
    UtcClock,
    cron_stream_bindings,
)
from tori_py_persistent_streams import (
    PersistentStreamsModule,
    PersistentStreamsOptions,
    StreamPayload,
    stream_handler,
)
from tori_py_persistent_streams.testing import (
    InMemoryPersistentStreamsModule,
    InMemoryStreamAdapterFactory,
)


async def _wait_until(predicate: Callable[[], bool]) -> None:
    async with asyncio.timeout(1.0):
        while not predicate():
            await asyncio.sleep(0.005)


def _streams_root(
    factory: InMemoryStreamAdapterFactory | None = None,
) -> DeferredModule:
    return PersistentStreamsModule.for_root(
        PersistentStreamsOptions(bindings=cron_stream_bindings(partition_count=1)),
        imports=[InMemoryPersistentStreamsModule.for_root(factory)],
    )


@pytest.mark.asyncio
async def test_composes_with_streams_and_runs_discovered_provider() -> None:
    calls: list[str] = []
    requests: list[TaskRunRequested] = []
    events: list[TaskRunEvent] = []
    streams = _streams_root()
    cron = CronModule.for_root(imports=[streams])

    @injectable()
    class ScheduledTasks:
        @Interval(0.01)
        async def run(self) -> None:
            calls.append("run")

    @controller()
    class Projection:
        @stream_handler(stream=CRON_REQUEST_STREAM, consumer_group="cron-request-tests")
        async def capture_request(
            self,
            request: Annotated[TaskRunRequested, StreamPayload()],
        ) -> None:
            requests.append(request)

        @stream_handler(stream=CRON_EVENT_STREAM, consumer_group="cron-tests-v1")
        async def capture(
            self,
            event: Annotated[TaskRunEvent, StreamPayload()],
        ) -> None:
            events.append(event)

    @module(imports=[cron], providers=[ScheduledTasks], controllers=[Projection])
    class AppModule:
        pass

    application = await NestApplication.create(AppModule)
    assert (
        sum(
            plan.module is PersistentStreamsModule for plan in application.graph.modules
        )
        == 1
    )

    await application.start()
    try:
        await _wait_until(
            lambda: (
                any(event.state is TaskRunState.SUCCEEDED for event in events)
                and bool(requests)
            )
        )
        assert calls
        completed = next(
            event for event in events if event.state is TaskRunState.SUCCEEDED
        )
        assert any(
            event.run_id == completed.run_id and event.state is TaskRunState.STARTED
            for event in events
        )
        assert any(request.run_id == completed.run_id for request in requests)
    finally:
        await application.shutdown()


@pytest.mark.asyncio
async def test_compiled_graph_rejects_two_distinct_cron_roots() -> None:
    streams = _streams_root()
    first_cron = CronModule.for_root(imports=[streams])
    second_cron = CronModule.for_root(imports=[streams])

    @module(imports=[first_cron, second_cron])
    class AppModule:
        pass

    with pytest.raises(BootstrapError) as failure:
        await NestApplication.create(AppModule)

    assert failure.value.diagnostic_code == "module.dynamic_conflict"


@pytest.mark.asyncio
async def test_no_schedules_start_without_creating_a_scheduler_loop() -> None:
    cron = CronModule.for_root(imports=[_streams_root()])

    @module(imports=[cron])
    class AppModule:
        pass

    application = await NestApplication.create(AppModule)
    await application.start()
    try:
        await asyncio.sleep(0.01)
        assert not any(
            task.get_name() == "tori-py-cron-scheduler"
            for task in asyncio.all_tasks()
            if task is not asyncio.current_task()
        )
    finally:
        await application.shutdown()


def test_default_clock_returns_utc_and_invalid_root_limit_is_rejected() -> None:
    assert UtcClock().now().utcoffset() == timedelta(0)

    with pytest.raises(
        CronConfigurationError, match="max_concurrency must be positive"
    ):
        CronModule.for_root(max_concurrency=0)
