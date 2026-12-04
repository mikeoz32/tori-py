from __future__ import annotations

from datetime import UTC, datetime
from math import inf, nan

import pytest
from tori_py import (
    DiscoveryService,
    Reflector,
    compile_graph,
    injectable,
    module,
)
from tori_py.core.compiler import ProviderRef
from tori_py.core.discovery import RuntimeDiscoveryService, RuntimeModulesContainer
from tori_py_cron import Cron, CronCompilationError, Interval, OverlapPolicy
from tori_py_cron.compiler import compile_scheduled_methods, next_occurrence
from tori_py_cron.decorators import CronMetadata, IntervalMetadata


async def _discovery_for(*providers: type[object]) -> DiscoveryService:
    @module(providers=providers)
    class CronTestModule:
        pass

    graph = await compile_graph(CronTestModule)

    def no_instance(ref: ProviderRef) -> tuple[bool, object | None]:
        del ref
        return False, None

    modules = RuntimeModulesContainer(graph, no_instance)
    return RuntimeDiscoveryService(modules, Reflector())


@pytest.mark.asyncio
async def test_compiler_uses_only_explicitly_discovered_provider_methods() -> None:
    @injectable()
    class RegisteredTasks:
        @Cron("0 * * * *")
        async def compact(self) -> None:
            pass

    @injectable()
    class UnregisteredTasks:
        @Cron("0 * * * *")
        async def cleanup(self) -> None:
            pass

    discovery = await _discovery_for(RegisteredTasks)

    plans = compile_scheduled_methods(discovery)

    assert len(plans) == 1
    assert plans[0].provider_ref.token is RegisteredTasks
    assert plans[0].method_name == "compact"
    assert plans[0].metadata == CronMetadata("0 * * * *", OverlapPolicy.SKIP)
    assert "RegisteredTasks" in plans[0].task_id
    assert plans[0].task_id.endswith(".compact")


@pytest.mark.asyncio
async def test_compiler_returns_stable_task_id_for_same_compiled_provider() -> None:
    @injectable()
    class DailyTasks:
        @Cron("15 3 * * *")
        async def archive(self) -> None:
            pass

    discovery = await _discovery_for(DailyTasks)

    first = compile_scheduled_methods(discovery)
    second = compile_scheduled_methods(discovery)

    assert first[0].task_id == second[0].task_id
    assert first[0].provider_ref == second[0].provider_ref


@pytest.mark.parametrize("expression", ["", "61 * * * *", "not a cron"])
@pytest.mark.asyncio
async def test_compiler_rejects_invalid_cron_expressions(expression: str) -> None:
    @injectable()
    class InvalidCronTask:
        @Cron(expression)
        async def run(self) -> None:
            pass

    discovery = await _discovery_for(InvalidCronTask)

    with pytest.raises(CronCompilationError, match="invalid cron expression"):
        compile_scheduled_methods(discovery)


@pytest.mark.parametrize("seconds", [0.0, -1.0, nan, inf])
@pytest.mark.asyncio
async def test_compiler_rejects_non_positive_or_non_finite_intervals(
    seconds: float,
) -> None:
    @injectable()
    class InvalidIntervalTask:
        @Interval(seconds)
        async def run(self) -> None:
            pass

    discovery = await _discovery_for(InvalidIntervalTask)

    with pytest.raises(
        CronCompilationError, match="interval must be finite and positive"
    ):
        compile_scheduled_methods(discovery)


@pytest.mark.asyncio
async def test_compiler_rejects_synchronous_scheduled_methods() -> None:
    @injectable()
    class SynchronousTask:
        @Cron("0 * * * *")
        def run(self) -> None:
            pass

    discovery = await _discovery_for(SynchronousTask)

    with pytest.raises(CronCompilationError, match="must be an async instance method"):
        compile_scheduled_methods(discovery)


@pytest.mark.asyncio
async def test_compiler_rejects_static_methods() -> None:
    @injectable()
    class StaticTasks:
        @staticmethod
        @Cron("0 * * * *")
        async def static_run() -> None:
            pass

    discovery = await _discovery_for(StaticTasks)

    with pytest.raises(CronCompilationError, match="must be an async instance method"):
        compile_scheduled_methods(discovery)


@pytest.mark.asyncio
async def test_compiler_rejects_class_methods() -> None:
    @injectable()
    class ClassTasks:
        @classmethod
        @Cron("0 * * * *")
        async def class_run(cls) -> None:
            del cls

    discovery = await _discovery_for(ClassTasks)

    with pytest.raises(CronCompilationError, match="must be an async instance method"):
        compile_scheduled_methods(discovery)


@pytest.mark.parametrize("signature", ["extra-positional", "keyword-only"])
@pytest.mark.asyncio
async def test_compiler_requires_scheduled_methods_to_accept_only_self(
    signature: str,
) -> None:
    if signature == "extra-positional":

        @injectable()
        class InvalidSignature:
            @Cron("0 * * * *")
            async def run(self, value: str) -> None:
                del value

    else:

        @injectable()
        class InvalidSignature:
            @Cron("0 * * * *")
            async def run(self, *, value: str) -> None:
                del value

    discovery = await _discovery_for(InvalidSignature)

    with pytest.raises(CronCompilationError, match="must accept only self"):
        compile_scheduled_methods(discovery)


def test_cron_next_occurrence_uses_the_next_matching_minute() -> None:
    now = datetime(2026, 12, 4, 12, 3, tzinfo=UTC)

    next_at = next_occurrence(CronMetadata("*/5 * * * *", OverlapPolicy.SKIP), now)

    assert next_at == datetime(2026, 12, 4, 12, 5, tzinfo=UTC)


def test_interval_next_occurrence_adds_exact_elapsed_seconds() -> None:
    now = datetime(2026, 12, 4, 12, 3, 0, 125000, tzinfo=UTC)

    next_at = next_occurrence(IntervalMetadata(2.5, OverlapPolicy.ALLOW), now)

    assert next_at == datetime(2026, 12, 4, 12, 3, 2, 625000, tzinfo=UTC)
