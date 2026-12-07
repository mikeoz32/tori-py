from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import Awaitable, Callable, Iterable, Mapping
from contextlib import AbstractAsyncContextManager
from datetime import UTC, datetime, timedelta
from types import TracebackType
from uuid import UUID, uuid4

import pytest
from tori_py import (
    ClassProvider,
    MetadataDecorator,
    MetadataKey,
    ModuleId,
    ProviderRef,
    ProviderView,
    QualifiedWorkScope,
    Scope,
    ScopedResolver,
)
from tori_py.core.providers import Token
from tori_py_cron import Cron, Interval, OverlapPolicy
from tori_py_cron.clock import Clock
from tori_py_cron.compiler import ScheduledMethodPlan, compile_scheduled_methods
from tori_py_cron.errors import CronConfigurationError, CronExecutionError
from tori_py_cron.events import TaskRunEvent, TaskRunRequested, TaskRunState
from tori_py_cron.runtime import CronRuntime
from tori_py_persistent_streams import PublishOutcome, PublishReceipt


class _ProviderModule:
    pass


class _FixedClock:
    def __init__(self, value: datetime) -> None:
        self.value = value

    def now(self) -> datetime:
        return self.value

    def advance(self, seconds: float) -> None:
        self.value += timedelta(seconds=seconds)


class _TestDiscovery:
    def __init__(self, providers: tuple[ProviderView, ...]) -> None:
        self._providers = providers

    def get_providers[ResultT](
        self,
        *,
        include: Iterable[type[object]] | None = None,
        metadata: MetadataKey[ResultT] | MetadataDecorator[ResultT] | None = None,
    ) -> tuple[ProviderView, ...]:
        del include, metadata
        return self._providers

    def get_controllers[ResultT](
        self,
        *,
        include: Iterable[type[object]] | None = None,
        metadata: MetadataKey[ResultT] | MetadataDecorator[ResultT] | None = None,
    ) -> tuple[ProviderView, ...]:
        del include, metadata
        return ()

    def get_metadata_by_decorator[ResultT](
        self,
        decorator: MetadataDecorator[ResultT],
        provider: ProviderView,
    ) -> ResultT | None:
        del decorator, provider
        return None


class _Resolver:
    def __init__(self, providers: Mapping[Token, object]) -> None:
        self._providers = providers

    async def resolve(self, token: Token) -> object:
        return self._providers[token]


class _TestWorkScopes:
    def __init__(
        self,
        module_id: ModuleId,
        providers: Mapping[Token, object],
    ) -> None:
        self._module_id = module_id
        self._providers = providers
        self.opened_modules: list[ModuleId] = []

    @property
    def application_id(self) -> str:
        return "cron-runtime-tests"

    @property
    def module_id(self) -> ModuleId:
        return self._module_id

    def open(self) -> QualifiedWorkScope:
        return _TestWorkScope(_Resolver(self._providers), self._providers)

    async def run[ResultT](
        self,
        operation: Callable[[ScopedResolver], Awaitable[ResultT]],
    ) -> ResultT:
        return await self.run_in(self._module_id, operation)

    async def run_in[ResultT](
        self,
        module_id: ModuleId,
        operation: Callable[[ScopedResolver], Awaitable[ResultT]],
    ) -> ResultT:
        self.opened_modules.append(module_id)
        return await operation(_Resolver(self._providers))


class _TestWorkScope(AbstractAsyncContextManager[ScopedResolver]):
    def __init__(
        self,
        resolver: ScopedResolver,
        providers: Mapping[Token, object],
    ) -> None:
        self._resolver = resolver
        self._providers = providers

    async def __aenter__(self) -> ScopedResolver:
        return self._resolver

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        del exc_type, exc, tb

    async def resolve_ref(self, ref: ProviderRef) -> object:
        return self._providers[ref.token]


class _RecordingPublisher[PayloadT]:
    def __init__(
        self,
        outcomes: Iterable[PublishOutcome] = (),
        *,
        on_publish: Callable[[PayloadT], None] | None = None,
    ) -> None:
        self._outcomes = deque(outcomes)
        self._on_publish = on_publish
        self.records: list[tuple[PayloadT, UUID | None]] = []

    async def publish(
        self,
        payload: PayloadT,
        *,
        record_id: UUID | None = None,
        headers: Mapping[str, bytes] | None = None,
    ) -> PublishReceipt:
        del headers
        self.records.append((payload, record_id))
        if self._on_publish is not None:
            self._on_publish(payload)
        outcome = (
            self._outcomes.popleft() if self._outcomes else PublishOutcome.CONFIRMED
        )
        return PublishReceipt(
            record_id if record_id is not None else uuid4(), 0, outcome
        )


class _Shutdown:
    def remaining(self) -> float | None:
        return 1.0


class _CountingTask:
    def __init__(self) -> None:
        self.calls = 0

    @Interval(60)
    async def run(self) -> None:
        self.calls += 1


class _FastTask:
    @Interval(0.005)
    async def run(self) -> None:
        pass


class _FailingTask:
    def __init__(self) -> None:
        self.calls = 0

    @Interval(60)
    async def run(self) -> None:
        self.calls += 1
        raise ValueError("task failure")


class _BlockingTask:
    def __init__(self, target_active: int) -> None:
        self.calls = 0
        self.active = 0
        self.maximum_active = 0
        self.target_active = target_active
        self.entered_target = asyncio.Event()
        self.release = asyncio.Event()

    @Interval(60, overlap=OverlapPolicy.ALLOW)
    async def run(self) -> None:
        self.calls += 1
        self.active += 1
        self.maximum_active = max(self.maximum_active, self.active)
        if self.active >= self.target_active:
            self.entered_target.set()
        try:
            await self.release.wait()
        finally:
            self.active -= 1


class _SkipBlockingTask:
    def __init__(self) -> None:
        self.calls = 0
        self.entered = asyncio.Event()
        self.release = asyncio.Event()

    @Interval(0.005, overlap=OverlapPolicy.SKIP)
    async def run(self) -> None:
        self.calls += 1
        self.entered.set()
        await self.release.wait()


class _CronTask:
    @Cron("* * * * *")
    async def run(self) -> None:
        pass


def _provider_view(provider_type: type[object]) -> ProviderView:
    module_id = ModuleId(_ProviderModule)
    ref = ProviderRef(module_id, provider_type)
    return ProviderView(
        ref=ref,
        canonical=ref,
        token=provider_type,
        declaration=ClassProvider(provider_type),
        scope=Scope.SINGLETON,
        implementation=provider_type,
        instance=None,
        instance_created=False,
    )


def _runtime_for(
    provider: object,
    *,
    clock: Clock | None = None,
    request_outcomes: Iterable[PublishOutcome] = (),
    event_outcomes: Iterable[PublishOutcome] = (),
    on_request: Callable[[TaskRunRequested], None] | None = None,
    on_event: Callable[[TaskRunEvent], None] | None = None,
    max_concurrency: int = 2,
) -> tuple[
    CronRuntime,
    _TestWorkScopes,
    _RecordingPublisher[TaskRunRequested],
    _RecordingPublisher[TaskRunEvent],
    ScheduledMethodPlan,
]:
    provider_type = type(provider)
    view = _provider_view(provider_type)
    discovery = _TestDiscovery((view,))
    module_id = view.ref.module_id
    scopes = _TestWorkScopes(module_id, {provider_type: provider})
    request_publisher = _RecordingPublisher(request_outcomes, on_publish=on_request)
    event_publisher = _RecordingPublisher(event_outcomes, on_publish=on_event)
    runtime = CronRuntime(
        discovery,
        scopes,
        clock or _FixedClock(datetime(2026, 12, 4, 12, 0, tzinfo=UTC)),
        request_publisher,
        event_publisher,
        max_concurrency=max_concurrency,
    )
    plan = compile_scheduled_methods(discovery)[0]
    return runtime, scopes, request_publisher, event_publisher, plan


def _request(
    plan: ScheduledMethodPlan,
    *,
    overlap: OverlapPolicy = OverlapPolicy.SKIP,
    run_id: UUID | None = None,
) -> TaskRunRequested:
    return TaskRunRequested(
        task_id=plan.task_id,
        run_id=uuid4() if run_id is None else run_id,
        scheduled_for=datetime(2026, 12, 4, 12, 0, tzinfo=UTC),
        overlap=overlap,
    )


async def _wait_until(predicate: Callable[[], bool]) -> None:
    async with asyncio.timeout(1.0):
        while not predicate():
            await asyncio.sleep(0.001)


@pytest.mark.asyncio
async def test_execute_request_publishes_success_and_uses_the_owner_work_scope() -> (
    None
):
    task = _CountingTask()
    runtime, scopes, _, events, plan = _runtime_for(task)
    await runtime.on_module_init()

    await runtime.execute_request(_request(plan))

    assert task.calls == 1
    assert scopes.opened_modules == [plan.provider_ref.module_id]
    assert [payload.state for payload, _ in events.records] == [
        TaskRunState.STARTED,
        TaskRunState.SUCCEEDED,
    ]


@pytest.mark.asyncio
async def test_ordinary_task_failure_publishes_failure_without_automatic_retry() -> (
    None
):
    task = _FailingTask()
    runtime, _, _, events, plan = _runtime_for(task)
    await runtime.on_module_init()

    await runtime.execute_request(_request(plan))

    assert task.calls == 1
    assert [payload.state for payload, _ in events.records] == [
        TaskRunState.STARTED,
        TaskRunState.FAILED,
    ]
    assert events.records[-1][0].error_type == "builtins.ValueError"


@pytest.mark.asyncio
async def test_redelivered_request_reexecutes_and_reuses_lifecycle_event_ids() -> None:
    task = _CountingTask()
    runtime, _, _, events, plan = _runtime_for(task)
    await runtime.on_module_init()
    request = _request(plan, run_id=UUID("35a38ac9-199c-45c6-8909-b794cd47c34d"))

    await runtime.execute_request(request)
    await runtime.execute_request(request)

    assert task.calls == 2
    states = [payload for payload, _ in events.records]
    assert [event.state for event in states] == [
        TaskRunState.STARTED,
        TaskRunState.SUCCEEDED,
        TaskRunState.STARTED,
        TaskRunState.SUCCEEDED,
    ]
    assert states[0].event_id == states[2].event_id
    assert states[1].event_id == states[3].event_id


@pytest.mark.asyncio
async def test_stale_request_publishes_failure_without_invoking_a_task() -> None:
    task = _CountingTask()
    runtime, scopes, _, events, plan = _runtime_for(task)
    await runtime.on_module_init()
    stale = TaskRunRequested(
        task_id="removed.Provider.run",
        run_id=uuid4(),
        scheduled_for=datetime(2026, 12, 4, 12, 0, tzinfo=UTC),
        overlap=OverlapPolicy.SKIP,
    )

    await runtime.execute_request(stale)

    assert task.calls == 0
    assert scopes.opened_modules == []
    assert len(events.records) == 1
    assert events.records[0][0].state is TaskRunState.FAILED
    assert events.records[0][0].error_type == (
        f"{CronExecutionError.__module__}.{CronExecutionError.__qualname__}"
    )
    assert plan.task_id != stale.task_id


@pytest.mark.asyncio
async def test_skip_overlap_records_skip_while_the_previous_invocation_is_active() -> (
    None
):
    task = _SkipBlockingTask()
    runtime, _, _, events, plan = _runtime_for(task)
    await runtime.on_module_init()
    first = _request(plan)
    second = _request(plan)

    running = asyncio.create_task(runtime.execute_request(first))
    await asyncio.wait_for(task.entered.wait(), timeout=1.0)
    await runtime.execute_request(second)
    task.release.set()
    await running

    assert task.calls == 1
    assert [payload.state for payload, _ in events.records] == [
        TaskRunState.STARTED,
        TaskRunState.SKIPPED,
        TaskRunState.SUCCEEDED,
    ]


@pytest.mark.asyncio
async def test_allow_overlap_runs_concurrently_within_the_configured_bound() -> None:
    task = _BlockingTask(target_active=2)
    runtime, _, _, events, plan = _runtime_for(task, max_concurrency=2)
    await runtime.on_module_init()
    requests = [_request(plan, overlap=OverlapPolicy.ALLOW) for _ in range(3)]

    running = [
        asyncio.create_task(runtime.execute_request(request)) for request in requests
    ]
    await asyncio.wait_for(task.entered_target.wait(), timeout=1.0)
    await asyncio.sleep(0.01)
    assert task.active == task.maximum_active == 2
    task.release.set()
    await asyncio.gather(*running)

    assert task.calls == 3
    assert task.maximum_active == 2
    assert (
        sum(payload.state is TaskRunState.SUCCEEDED for payload, _ in events.records)
        == 3
    )


@pytest.mark.parametrize(
    "accepted_outcome",
    [PublishOutcome.CONFIRMED, PublishOutcome.DEDUPLICATED],
)
@pytest.mark.asyncio
async def test_scheduler_retries_backpressure_with_the_same_request_identity(
    accepted_outcome: PublishOutcome,
) -> None:
    task = _FastTask()
    runtime, _, requests, _, _ = _runtime_for(
        task,
        request_outcomes=(PublishOutcome.BACKPRESSURED, accepted_outcome),
    )
    await runtime.on_module_init()
    await runtime.on_application_bootstrap()

    await _wait_until(lambda: len(requests.records) == 2)
    await runtime.on_application_quiesce(_Shutdown())

    first, second = requests.records
    assert first == second
    assert first[0].run_id == first[1]
    assert second[0].run_id == second[1]
    assert runtime.scheduler_error is None


@pytest.mark.parametrize(
    "outcome",
    [
        PublishOutcome.TIMED_OUT,
        PublishOutcome.INDETERMINATE,
        PublishOutcome.REJECTED,
        PublishOutcome.CLOSED,
    ],
)
@pytest.mark.asyncio
async def test_scheduler_stops_on_unknown_or_terminal_request_receipts(
    outcome: PublishOutcome,
) -> None:
    task = _FastTask()
    runtime, _, requests, _, _ = _runtime_for(task, request_outcomes=(outcome,))
    await runtime.on_module_init()
    await runtime.on_application_bootstrap()

    await _wait_until(lambda: runtime.scheduler_error is not None)
    await runtime.on_application_quiesce(_Shutdown())

    assert len(requests.records) == 1
    assert isinstance(runtime.scheduler_error, CronExecutionError)
    assert outcome.value in str(runtime.scheduler_error)


@pytest.mark.asyncio
async def test_scheduler_skips_active_task_without_appending_request() -> None:
    task = _SkipBlockingTask()
    skipped = asyncio.Event()
    runtime, _, requests, events, plan = _runtime_for(
        task,
        on_event=lambda event: (
            skipped.set() if event.state is TaskRunState.SKIPPED else None
        ),
    )
    await runtime.on_module_init()
    active = asyncio.create_task(runtime.execute_request(_request(plan)))
    await asyncio.wait_for(task.entered.wait(), timeout=1.0)
    await runtime.on_application_bootstrap()

    await asyncio.wait_for(skipped.wait(), timeout=1.0)
    quiescing = asyncio.create_task(runtime.on_application_quiesce(_Shutdown()))
    await _wait_until(lambda: not runtime._accepting_requests)
    assert not quiescing.done()
    task.release.set()
    await asyncio.gather(active, quiescing)

    assert requests.records == []
    assert task.calls == 1
    assert [event.state for event, _ in events.records] == [
        TaskRunState.STARTED,
        TaskRunState.SKIPPED,
        TaskRunState.SUCCEEDED,
    ]


@pytest.mark.asyncio
async def test_quiesce_drains_admitted_execution_through_terminal_publication() -> None:
    task = _BlockingTask(target_active=1)
    runtime, _, _, events, plan = _runtime_for(task)
    await runtime.on_module_init()
    active = asyncio.create_task(
        runtime.execute_request(_request(plan, overlap=OverlapPolicy.ALLOW))
    )
    await asyncio.wait_for(task.entered_target.wait(), timeout=1.0)

    quiescing = asyncio.create_task(runtime.on_application_quiesce(_Shutdown()))
    await _wait_until(lambda: not runtime._accepting_requests)
    quiesce_waited_for_execution = not quiescing.done()
    task.release.set()
    await asyncio.gather(active, quiescing)

    assert quiesce_waited_for_execution
    assert [event.state for event, _ in events.records] == [
        TaskRunState.STARTED,
        TaskRunState.SUCCEEDED,
    ]


@pytest.mark.asyncio
async def test_quiescing_runtime_rejects_new_requests_before_invoking_tasks() -> None:
    task = _CountingTask()
    runtime, _, _, events, plan = _runtime_for(task)
    await runtime.on_module_init()
    await runtime.on_application_quiesce(_Shutdown())

    with pytest.raises(CronExecutionError, match="quiescing"):
        await runtime.execute_request(_request(plan))

    assert task.calls == 0
    assert events.records == []


@pytest.mark.asyncio
async def test_quiesce_cancels_during_backpressure_sleep_without_retry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    task = _FastTask()
    attempted = asyncio.Event()
    waiting_to_retry = asyncio.Event()
    runtime, _, requests, _, _ = _runtime_for(
        task,
        request_outcomes=(PublishOutcome.BACKPRESSURED,),
        on_request=lambda _: attempted.set(),
    )
    delays: list[float] = []
    original_sleep = asyncio.sleep

    async def blocked_sleep(delay: float) -> None:
        if attempted.is_set():
            delays.append(delay)
            waiting_to_retry.set()
            await asyncio.Future()
        else:
            await original_sleep(delay)

    monkeypatch.setattr("tori_py_cron.runtime.asyncio.sleep", blocked_sleep)
    await runtime.on_module_init()
    await runtime.on_application_bootstrap()
    await asyncio.wait_for(attempted.wait(), timeout=1.0)
    await asyncio.wait_for(waiting_to_retry.wait(), timeout=1.0)

    await runtime.on_application_quiesce(_Shutdown())

    assert delays == [pytest.approx(0.05)]
    assert len(requests.records) == 1
    assert requests.records[0][0].run_id == requests.records[0][1]
    assert runtime.scheduler_error is None


@pytest.mark.parametrize(
    "outcome",
    [
        PublishOutcome.TIMED_OUT,
        PublishOutcome.INDETERMINATE,
        PublishOutcome.REJECTED,
        PublishOutcome.CLOSED,
    ],
)
@pytest.mark.asyncio
async def test_nonaccepted_start_event_receipt_fails_before_task_invocation(
    outcome: PublishOutcome,
) -> None:
    task = _CountingTask()
    runtime, _, _, events, plan = _runtime_for(task, event_outcomes=(outcome,))
    await runtime.on_module_init()

    with pytest.raises(CronExecutionError, match=outcome.value):
        await runtime.execute_request(_request(plan))

    assert task.calls == 0
    assert len(events.records) == 1


@pytest.mark.asyncio
async def test_backpressured_outcome_retries_without_rerunning_task() -> None:
    task = _CountingTask()
    runtime, _, _, events, plan = _runtime_for(
        task,
        event_outcomes=(
            PublishOutcome.CONFIRMED,
            PublishOutcome.BACKPRESSURED,
            PublishOutcome.CONFIRMED,
        ),
    )
    await runtime.on_module_init()

    await runtime.execute_request(_request(plan))

    assert task.calls == 1
    attempted = events.records[1:]
    assert len(attempted) == 2
    assert attempted[0] == attempted[1]
    assert attempted[0][0].state is TaskRunState.SUCCEEDED
    assert attempted[0][0].event_id == attempted[0][1]


@pytest.mark.asyncio
async def test_uncertain_terminal_event_leaves_request_replayable() -> None:
    task = _CountingTask()
    runtime, _, _, events, plan = _runtime_for(
        task,
        event_outcomes=(PublishOutcome.CONFIRMED, PublishOutcome.INDETERMINATE),
    )
    await runtime.on_module_init()
    request = _request(plan)

    with pytest.raises(CronExecutionError, match="indeterminate"):
        await runtime.execute_request(request)
    await runtime.execute_request(request)

    assert task.calls == 2
    assert events.records[1][0].state is TaskRunState.SUCCEEDED
    assert events.records[1][0].event_id == events.records[3][0].event_id


@pytest.mark.asyncio
async def test_interval_scheduler_uses_monotonic_time_and_stops_at_quiescence() -> None:
    task = _FastTask()
    runtime, _, requests, _, _ = _runtime_for(task)
    await runtime.on_module_init()
    await runtime.on_application_bootstrap()
    await _wait_until(lambda: len(requests.records) == 1)
    await runtime.on_application_quiesce(_Shutdown())
    records_at_shutdown = len(requests.records)

    await asyncio.sleep(0.02)

    assert records_at_shutdown == 1
    assert len(requests.records) == records_at_shutdown
    assert runtime.scheduler_error is None


@pytest.mark.asyncio
async def test_scheduler_skips_cron_ticks_before_startup() -> None:
    task = _CronTask()
    runtime, _, requests, _, _ = _runtime_for(
        task,
        clock=_FixedClock(datetime(2026, 12, 4, 12, 5, tzinfo=UTC)),
    )
    await runtime.on_module_init()
    await runtime.on_application_bootstrap()
    await asyncio.sleep(0.01)
    await runtime.on_application_quiesce(_Shutdown())

    assert requests.records == []
    assert runtime.scheduler_error is None


@pytest.mark.asyncio
async def test_clock_must_return_an_aware_datetime() -> None:
    task = _CountingTask()
    runtime, _, _, _, _ = _runtime_for(
        task,
        clock=_FixedClock(datetime(2026, 12, 4, 12, 0)),
    )

    with pytest.raises(CronConfigurationError, match="aware datetime"):
        await runtime.on_module_init()


@pytest.mark.asyncio
async def test_slow_cron_publication_does_not_shift_the_next_sleep(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = _FixedClock(datetime(2026, 12, 4, 12, 0, tzinfo=UTC))
    task = _CronTask()
    runtime, _, _, _, _ = _runtime_for(
        task,
        clock=clock,
        on_request=lambda _: clock.advance(0.25),
    )
    await runtime.on_module_init()
    delays: list[float] = []
    second_sleep = asyncio.Event()

    async def controlled_sleep(delay: float) -> None:
        delays.append(delay)
        if len(delays) == 1:
            clock.advance(delay)
            return
        second_sleep.set()
        await asyncio.Future()

    monkeypatch.setattr("tori_py_cron.runtime.asyncio.sleep", controlled_sleep)
    await runtime.on_application_bootstrap()
    await asyncio.wait_for(second_sleep.wait(), timeout=1.0)

    await runtime.on_application_quiesce(_Shutdown())

    assert delays[0] == pytest.approx(60.0)
    assert delays[1] == pytest.approx(59.75)
