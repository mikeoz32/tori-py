"""Lifecycle-owned scheduler and stream-backed task execution."""

from __future__ import annotations

import asyncio
from collections import defaultdict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import partial
from typing import cast
from uuid import UUID, uuid5

from tori_py import DiscoveryService, ScopedResolver, ShutdownContext, WorkScopeFactory
from tori_py.logging import get_logger
from tori_py_persistent_streams import (
    ConfiguredStreamPublisher,
    PublishOutcome,
    PublishReceipt,
)

from tori_py_cron.clock import Clock
from tori_py_cron.compiler import (
    ScheduledMethodPlan,
    compile_scheduled_methods,
    next_occurrence,
)
from tori_py_cron.decorators import IntervalMetadata, OverlapPolicy
from tori_py_cron.errors import CronConfigurationError, CronExecutionError
from tori_py_cron.events import TaskRunEvent, TaskRunRequested, TaskRunState

_LOGGER = get_logger("tori_py_cron")
_RUN_NAMESPACE = UUID("f5886675-02f6-47d4-a886-1ffbc81d7f0c")
_BACKPRESSURE_RETRY_INITIAL_SECONDS = 0.05
_BACKPRESSURE_RETRY_MAX_SECONDS = 1.0


@dataclass(slots=True)
class _ScheduledState:
    plan: ScheduledMethodPlan
    next_at: datetime
    next_monotonic: float | None


class CronRuntime:
    """Compile schedules, publish due requests, and execute stream requests."""

    def __init__(
        self,
        discovery: DiscoveryService,
        work_scopes: WorkScopeFactory,
        clock: Clock,
        request_publisher: ConfiguredStreamPublisher[TaskRunRequested],
        event_publisher: ConfiguredStreamPublisher[TaskRunEvent],
        *,
        max_concurrency: int,
    ) -> None:
        self._discovery = discovery
        self._work_scopes = work_scopes
        self._clock = clock
        self._request_publisher = request_publisher
        self._event_publisher = event_publisher
        self._capacity = asyncio.Semaphore(max_concurrency)
        self._active_counts: dict[str, int] = defaultdict(int)
        self._pending_skip_runs: dict[str, UUID] = {}
        self._active_lock = asyncio.Lock()
        self._accepting_requests = True
        self._in_flight_requests = 0
        self._requests_drained = asyncio.Event()
        self._requests_drained.set()
        self._states: tuple[_ScheduledState, ...] = ()
        self._plans: tuple[ScheduledMethodPlan, ...] = ()
        self._scheduler_task: asyncio.Task[None] | None = None
        self._scheduler_error: Exception | None = None

    @property
    def scheduler_error(self) -> Exception | None:
        """Return the terminal scheduler-loop failure, if one occurred."""

        return self._scheduler_error

    async def on_module_init(self) -> None:
        self._plans = compile_scheduled_methods(self._discovery)
        now = self._now()
        monotonic_now = asyncio.get_running_loop().time()
        states: list[_ScheduledState] = []
        for plan in self._plans:
            next_at = next_occurrence(plan.metadata, now)
            next_monotonic = (
                monotonic_now + plan.metadata.seconds
                if isinstance(plan.metadata, IntervalMetadata)
                else None
            )
            states.append(_ScheduledState(plan, next_at, next_monotonic))
        self._states = tuple(states)

    async def on_application_bootstrap(self) -> None:
        if self._states:
            self._scheduler_task = asyncio.create_task(
                self._run_scheduler(), name="tori-py-cron-scheduler"
            )

    async def on_application_quiesce(self, context: ShutdownContext) -> None:
        async with self._active_lock:
            self._accepting_requests = False
        task = self._scheduler_task
        if task is not None:
            task.cancel()
            try:
                await asyncio.wait_for(task, timeout=context.remaining())
            except asyncio.CancelledError:
                pass
            except TimeoutError as error:
                raise CronExecutionError(
                    "scheduler loop did not stop before the application deadline"
                ) from error
        if not self._requests_drained.is_set():
            try:
                await asyncio.wait_for(
                    self._requests_drained.wait(), timeout=context.remaining()
                )
            except TimeoutError as error:
                raise CronExecutionError(
                    "scheduled executions did not drain before the application deadline"
                ) from error

    async def execute_request(self, request: TaskRunRequested) -> None:
        async with self._active_lock:
            if not self._accepting_requests:
                raise CronExecutionError(
                    "cannot execute a scheduled run while cron is quiescing"
                )
            self._in_flight_requests += 1
            self._requests_drained.clear()
        try:
            await self._execute_admitted_request(request)
        finally:
            async with self._active_lock:
                self._in_flight_requests -= 1
                if self._in_flight_requests == 0:
                    self._requests_drained.set()

    async def _execute_admitted_request(self, request: TaskRunRequested) -> None:
        plan = next(
            (
                candidate
                for candidate in self._plans
                if candidate.task_id == request.task_id
            ),
            None,
        )
        if plan is None:
            _LOGGER.error(
                "scheduled task request references an unknown task",
                extra={"task_id": request.task_id, "run_id": str(request.run_id)},
            )
            await self._publish_event(
                request,
                TaskRunState.FAILED,
                error_type=(
                    f"{CronExecutionError.__module__}.{CronExecutionError.__qualname__}"
                ),
            )
            return

        async with self._active_lock:
            if self._pending_skip_runs.get(request.task_id) == request.run_id:
                del self._pending_skip_runs[request.task_id]
            if (
                request.overlap is OverlapPolicy.SKIP
                and self._active_counts[request.task_id] > 0
            ):
                skipped = True
            else:
                self._active_counts[request.task_id] += 1
                skipped = False
        if skipped:
            await self._publish_event(request, TaskRunState.SKIPPED)
            return

        try:
            async with self._capacity:
                await self._publish_event(request, TaskRunState.STARTED)
                try:
                    await self._invoke(plan)
                except Exception as error:
                    error_type = f"{type(error).__module__}.{type(error).__qualname__}"
                    _LOGGER.exception(
                        "scheduled task failed",
                        extra={
                            "task_id": request.task_id,
                            "run_id": str(request.run_id),
                        },
                    )
                    await self._publish_event(
                        request,
                        TaskRunState.FAILED,
                        error_type=error_type,
                    )
                    return
                await self._publish_event(request, TaskRunState.SUCCEEDED)
        finally:
            async with self._active_lock:
                self._active_counts[request.task_id] -= 1
                if self._active_counts[request.task_id] == 0:
                    del self._active_counts[request.task_id]

    async def _invoke(self, plan: ScheduledMethodPlan) -> None:
        async def operation(resolver: ScopedResolver) -> None:
            provider = await resolver.resolve(plan.provider_ref.token)
            method = cast(
                Callable[[], Awaitable[object]], getattr(provider, plan.method_name)
            )
            await method()

        await self._work_scopes.run_in(plan.provider_ref.module_id, operation)

    async def _run_scheduler(self) -> None:
        try:
            loop = asyncio.get_running_loop()
            while True:
                now = self._now()
                monotonic_now = loop.time()
                due = [
                    state
                    for state in self._states
                    if (
                        state.next_monotonic is not None
                        and state.next_monotonic <= monotonic_now
                    )
                    or (state.next_monotonic is None and state.next_at <= now)
                ]
                for state in due:
                    scheduled_for = state.next_at
                    run_id = uuid5(
                        _RUN_NAMESPACE,
                        f"{state.plan.task_id}:{scheduled_for.isoformat()}",
                    )
                    request = TaskRunRequested(
                        task_id=state.plan.task_id,
                        run_id=run_id,
                        scheduled_for=scheduled_for,
                        overlap=state.plan.metadata.overlap,
                    )
                    if request.overlap is OverlapPolicy.SKIP:
                        async with self._active_lock:
                            should_skip = (
                                self._active_counts[request.task_id] > 0
                                or request.task_id in self._pending_skip_runs
                            )
                            if not should_skip:
                                self._pending_skip_runs[request.task_id] = run_id
                        if should_skip:
                            await self._publish_event(request, TaskRunState.SKIPPED)
                            if isinstance(state.plan.metadata, IntervalMetadata):
                                seconds = state.plan.metadata.seconds
                                state.next_at = self._now() + timedelta(seconds=seconds)
                                state.next_monotonic = loop.time() + seconds
                            else:
                                state.next_at = next_occurrence(
                                    state.plan.metadata, self._now()
                                )
                            continue
                    await _publish_with_backpressure(
                        partial(
                            self._request_publisher.publish,
                            request,
                            record_id=run_id,
                        ),
                        "run request",
                    )
                    if isinstance(state.plan.metadata, IntervalMetadata):
                        seconds = state.plan.metadata.seconds
                        state.next_at = self._now() + timedelta(seconds=seconds)
                        state.next_monotonic = loop.time() + seconds
                    else:
                        state.next_at = next_occurrence(
                            state.plan.metadata, self._now()
                        )
                now = self._now()
                delays = [
                    (
                        state.next_monotonic - loop.time()
                        if state.next_monotonic is not None
                        else (state.next_at - now).total_seconds()
                    )
                    for state in self._states
                ]
                if not delays:
                    return
                await asyncio.sleep(max(min(delays), 0.001))
        except asyncio.CancelledError:
            raise
        except Exception as error:
            self._scheduler_error = error
            _LOGGER.exception("cron scheduler loop stopped")

    async def _publish_event(
        self,
        request: TaskRunRequested,
        state: TaskRunState,
        *,
        error_type: str | None = None,
    ) -> None:
        event_id = uuid5(request.run_id, state.value)
        event = TaskRunEvent(
            event_id=event_id,
            task_id=request.task_id,
            run_id=request.run_id,
            state=state,
            scheduled_for=request.scheduled_for,
            occurred_at=self._now(),
            error_type=error_type,
        )
        await _publish_with_backpressure(
            partial(
                self._event_publisher.publish,
                event,
                record_id=event_id,
            ),
            "lifecycle event",
        )

    def _now(self) -> datetime:
        value = self._clock.now()
        if value.tzinfo is None or value.utcoffset() is None:
            raise CronConfigurationError("Clock.now() must return an aware datetime")
        return value


async def _publish_with_backpressure(
    publish: Callable[[], Awaitable[PublishReceipt]], operation: str
) -> None:
    retry_delay = _BACKPRESSURE_RETRY_INITIAL_SECONDS
    while True:
        receipt = await publish()
        if receipt.outcome in (PublishOutcome.CONFIRMED, PublishOutcome.DEDUPLICATED):
            return
        if receipt.outcome is PublishOutcome.BACKPRESSURED:
            await asyncio.sleep(retry_delay)
            retry_delay = min(retry_delay * 2, _BACKPRESSURE_RETRY_MAX_SECONDS)
            continue
        raise CronExecutionError(
            f"{operation} publication failed with {receipt.outcome.value} outcome"
        )


__all__ = ["CronRuntime"]
