"""A small, runnable single-application Cron and Persistent Streams example."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Annotated

from tori_py import NestApplication, ValueProvider, controller, injectable, module
from tori_py_cron import (
    CRON_EVENT_STREAM,
    CRON_REQUEST_STREAM,
    CronModule,
    Interval,
    TaskRunEvent,
    TaskRunRequested,
    TaskRunState,
    cron_stream_bindings,
)
from tori_py_persistent_streams import (
    PersistentStreamsModule,
    PersistentStreamsOptions,
    StreamPayload,
    stream_handler,
)
from tori_py_persistent_streams.testing import InMemoryPersistentStreamsModule


@dataclass(slots=True)
class LocalDemoState:
    """Process-local observations collected by the task and stream handlers."""

    task_calls: int = 0
    requests: list[TaskRunRequested] = field(default_factory=list)
    events: list[TaskRunEvent] = field(default_factory=list)
    completed: asyncio.Event = field(default_factory=asyncio.Event)


@injectable()
class HousekeepingTasks:
    def __init__(self, state: LocalDemoState) -> None:
        self._state = state

    @Interval(0.1)
    async def refresh_cache(self) -> None:
        """Run often enough for the demo; use Cron for calendar schedules."""

        self._state.task_calls += 1


@controller()
class LocalCronProjection:
    def __init__(self, state: LocalDemoState) -> None:
        self._state = state

    @stream_handler(stream=CRON_REQUEST_STREAM, consumer_group="cron-demo-requests")
    async def capture_request(
        self,
        request: Annotated[TaskRunRequested, StreamPayload()],
    ) -> None:
        self._state.requests.append(request)

    @stream_handler(stream=CRON_EVENT_STREAM, consumer_group="cron-demo-history-v1")
    async def capture_event(
        self,
        event: Annotated[TaskRunEvent, StreamPayload()],
    ) -> None:
        self._state.events.append(event)
        if event.state is TaskRunState.SUCCEEDED:
            self._state.completed.set()


def application_module(state: LocalDemoState) -> type[object]:
    """Build one app with one streams root, Cron runtime, and demo projection."""

    streams = PersistentStreamsModule.for_root(
        PersistentStreamsOptions(bindings=cron_stream_bindings(partition_count=1)),
        imports=(InMemoryPersistentStreamsModule.for_root(),),
    )
    cron = CronModule.for_root(imports=(streams,))

    @module(
        imports=(cron,),
        providers=(ValueProvider(LocalDemoState, state), HousekeepingTasks),
        controllers=(LocalCronProjection,),
    )
    class LocalDemoModule:
        pass

    return LocalDemoModule


async def run_local_demo(*, timeout: float = 3.0) -> LocalDemoState:
    """Run until one scheduled task publishes a successful lifecycle event."""

    state = LocalDemoState()
    application = await NestApplication.create(application_module(state))
    try:
        await application.start()
        async with asyncio.timeout(timeout):
            await state.completed.wait()
    finally:
        await application.shutdown()
    return state


async def main() -> None:
    state = await run_local_demo()
    print(f"task calls: {state.task_calls}")
    print(f"run requests: {len(state.requests)}")
    print(f"lifecycle events: {[event.state.value for event in state.events]}")


if __name__ == "__main__":
    asyncio.run(main())
