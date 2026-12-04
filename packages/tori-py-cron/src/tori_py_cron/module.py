"""Dynamic module composition for scheduled methods."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Annotated, cast

from tori_py import (
    CompiledGraph,
    DeferredModule,
    DiscoveryService,
    FactoryProvider,
    GraphValidator,
    Inject,
    ModuleImport,
    ModuleProvider,
    ModuleSpec,
    ValueProvider,
    WorkScopeFactory,
    controller,
)
from tori_py_persistent_streams import (
    ConfiguredStreamPublisher,
    StreamPayload,
    stream_handler,
    stream_publisher_token,
)

from tori_py_cron.clock import Clock, UtcClock
from tori_py_cron.errors import CronConfigurationError
from tori_py_cron.events import (
    CRON_EVENT_STREAM,
    CRON_REQUEST_GROUP,
    CRON_REQUEST_STREAM,
    TaskRunEvent,
    TaskRunRequested,
)
from tori_py_cron.runtime import CronRuntime


class _CronRootMarker:
    pass


@dataclass(frozen=True, slots=True)
class _CronRoot:
    clock: Clock
    max_concurrency: int


class CronModule(GraphValidator):
    """Configure one lifecycle-owned cron runtime over the app's stream root."""

    @classmethod
    def for_root(
        cls,
        *,
        clock: Clock | None = None,
        max_concurrency: int = 8,
        imports: Iterable[ModuleImport] = (),
    ) -> DeferredModule:
        if max_concurrency <= 0:
            raise CronConfigurationError("max_concurrency must be positive")
        root = _CronRoot(clock if clock is not None else UtcClock(), max_concurrency)
        captured_imports = tuple(imports)

        def create_runtime(
            configured: _CronRoot,
            discovery: DiscoveryService,
            work_scopes: WorkScopeFactory,
            request_publisher: object,
            event_publisher: object,
        ) -> CronRuntime:
            return CronRuntime(
                discovery,
                work_scopes,
                configured.clock,
                cast(ConfiguredStreamPublisher[TaskRunRequested], request_publisher),
                cast(ConfiguredStreamPublisher[TaskRunEvent], event_publisher),
                max_concurrency=configured.max_concurrency,
            )

        create_runtime.__annotations__["request_publisher"] = Annotated[
            object,
            Inject(stream_publisher_token(CRON_REQUEST_STREAM)),
        ]
        create_runtime.__annotations__["event_publisher"] = Annotated[
            object,
            Inject(stream_publisher_token(CRON_EVENT_STREAM)),
        ]

        def materialize() -> ModuleSpec:
            providers: tuple[ModuleProvider, ...] = (
                ValueProvider(_CronRootMarker, object()),
                ValueProvider(_CronRoot, root),
                FactoryProvider(CronRuntime, create_runtime),
            )
            return ModuleSpec(
                imports=captured_imports,
                providers=providers,
                controllers=(_CronRunConsumer,),
            )

        return DeferredModule(cls, "default", materialize)

    def validate_graph(self, graph: CompiledGraph) -> None:
        roots = sum(
            provider.key.token is _CronRootMarker
            for module in graph.modules
            for provider in module.providers
        )
        if roots != 1:
            raise CronConfigurationError(
                "an application must configure exactly one CronModule root"
            )


@controller()
class _CronRunConsumer:
    """Execute durable run requests; outcome records go to a separate stream."""

    def __init__(self, runtime: CronRuntime) -> None:
        self._runtime = runtime

    @stream_handler(
        stream=CRON_REQUEST_STREAM,
        consumer_group=CRON_REQUEST_GROUP,
    )
    async def handle(
        self,
        request: Annotated[TaskRunRequested, StreamPayload()],
    ) -> None:
        await self._runtime.execute_request(request)


__all__ = ["CronModule"]
