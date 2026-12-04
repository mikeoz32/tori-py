"""Three app roots showing Cron -> typed RPC -> worker and event projection.

This harness shares process-local in-memory transports and a log. It demonstrates
composition and event projection behavior, not process or broker durability.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Annotated, Protocol
from uuid import UUID

import msgspec
from tori_py import (
    NestApplication,
    ValueProvider,
    controller,
    injectable,
    module,
)
from tori_py_cron import (
    CRON_EVENT_STREAM,
    CronModule,
    Interval,
    TaskRunEvent,
    TaskRunState,
    cron_stream_bindings,
)
from tori_py_microservices import (
    ClientsModule,
    InMemoryBroker,
    InMemoryClientTransport,
    InMemoryServerTransport,
    MicroservicesModule,
    MicroservicesOptions,
    Payload,
    ServerTransport,
    ServerTransportFactory,
    ServiceIdentity,
    rpc,
    rpc_call,
    service_contract,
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
from tori_py_persistent_streams_core import InMemoryPersistentLog

WORKER_IDENTITY = ServiceIdentity("examples", "cron-worker", 1)


class ReconcileIndex(msgspec.Struct, frozen=True):
    """Convergent business operation independent of Cron's run_id."""

    index_name: str


@service_contract(WORKER_IDENTITY)
class IndexWorker(Protocol):
    @rpc_call("reconcile-index", payload=ReconcileIndex, timeout=2)
    async def reconcile_current_index(self, index_name: str) -> str: ...


@dataclass(slots=True)
class DemoState:
    """Volatile state shared only inside the in-memory demonstration process."""

    reconciled_indexes: set[str] = field(default_factory=set)
    projected_events: dict[UUID, TaskRunEvent] = field(default_factory=dict)
    completed: asyncio.Event = field(default_factory=asyncio.Event)

    def record(self, event: TaskRunEvent) -> None:
        """Deduplicate redelivered lifecycle records by their stable event ID."""

        self.projected_events.setdefault(event.event_id, event)
        if event.state is TaskRunState.SUCCEEDED:
            self.completed.set()


class InMemoryServerFactory(ServerTransportFactory):
    """Create one independent in-memory RPC server endpoint for the worker app."""

    def __init__(self, broker: InMemoryBroker) -> None:
        self._broker = broker

    def create(
        self,
        identity: ServiceIdentity,
        options: MicroservicesOptions,
    ) -> ServerTransport:
        del options
        return InMemoryServerTransport(self._broker, identity)


@injectable()
class ScheduledIndexRefresh:
    def __init__(self, worker: IndexWorker) -> None:
        self._worker = worker

    @Interval(0.05)
    async def refresh(self) -> None:
        """Reconcile desired state; Cron does not pass the run_id here."""

        await self._worker.reconcile_current_index("search")


@controller()
class IndexWorkerController:
    def __init__(self, state: DemoState) -> None:
        self._state = state

    @rpc(IndexWorker.reconcile_current_index)
    async def reconcile_current_index(
        self,
        payload: Annotated[ReconcileIndex, Payload()],
    ) -> str:
        # Repeating this desired-state operation has the same business effect.
        self._state.reconciled_indexes.add(payload.index_name)
        return f"reconciled:{payload.index_name}"


@controller()
class RunHistoryProjection:
    def __init__(self, state: DemoState) -> None:
        self._state = state

    @stream_handler(
        stream=CRON_EVENT_STREAM,
        consumer_group="cron-history-demo-v1",
    )
    async def apply(
        self,
        event: Annotated[TaskRunEvent, StreamPayload()],
    ) -> None:
        self._state.record(event)


def worker_application(broker: InMemoryBroker, state: DemoState) -> type[object]:
    """Create the separately composed RPC worker application root."""

    service = MicroservicesModule.for_root(
        WORKER_IDENTITY,
        transport=InMemoryServerFactory(broker),
    )

    @module(
        imports=(service,),
        providers=(ValueProvider(DemoState, state),),
        controllers=(IndexWorkerController,),
    )
    class WorkerModule:
        pass

    return WorkerModule


def scheduler_application(
    broker: InMemoryBroker,
    stream_factory: InMemoryStreamAdapterFactory,
) -> type[object]:
    """Create the singleton scheduler with streams and the typed RPC client."""

    streams = PersistentStreamsModule.for_root(
        PersistentStreamsOptions(bindings=cron_stream_bindings(partition_count=1)),
        imports=(InMemoryPersistentStreamsModule.for_root(stream_factory),),
    )
    cron = CronModule.for_root(imports=(streams,))
    clients = ClientsModule.register_cluster(
        InMemoryClientTransport(broker),
        contracts=(IndexWorker,),
    )

    @module(imports=(cron, clients), providers=(ScheduledIndexRefresh,))
    class SchedulerModule:
        pass

    return SchedulerModule


def projector_application(
    stream_factory: InMemoryStreamAdapterFactory,
    state: DemoState,
) -> type[object]:
    """Create an independent consumer root with its own group and projection."""

    _, event_binding = cron_stream_bindings(partition_count=1)
    streams = PersistentStreamsModule.for_root(
        PersistentStreamsOptions(bindings=(event_binding,)),
        imports=(InMemoryPersistentStreamsModule.for_root(stream_factory),),
    )

    @module(
        imports=(streams,),
        providers=(ValueProvider(DemoState, state),),
        controllers=(RunHistoryProjection,),
    )
    class ProjectorModule:
        pass

    return ProjectorModule


async def run_distributed_demo(*, timeout: float = 3.0) -> DemoState:
    """Run scheduler, worker, and projector as three distinct app roots."""

    broker = InMemoryBroker()
    log = InMemoryPersistentLog()
    stream_factory = InMemoryStreamAdapterFactory(log=log)
    state = DemoState()
    worker = await NestApplication.create(worker_application(broker, state))
    projector = await NestApplication.create(
        projector_application(stream_factory, state)
    )
    scheduler = await NestApplication.create(
        scheduler_application(broker, stream_factory)
    )
    try:
        await worker.start()
        await projector.start()
        await scheduler.start()
        async with asyncio.timeout(timeout):
            await state.completed.wait()
    finally:
        await asyncio.gather(
            scheduler.shutdown(),
            projector.shutdown(),
            worker.shutdown(),
        )
        await broker.close()
    return state


async def main() -> None:
    state = await run_distributed_demo()
    print(f"reconciled indexes: {sorted(state.reconciled_indexes)}")
    for event in state.projected_events.values():
        print(f"{event.run_id} {event.state.value}")


if __name__ == "__main__":
    asyncio.run(main())
