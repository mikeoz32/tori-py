"""Compile direct schedule metadata from explicitly registered providers."""

from __future__ import annotations

import inspect
import math
from dataclasses import dataclass
from datetime import datetime, timedelta

from croniter import croniter
from tori_py import DiscoveryService, ProviderRef

from tori_py_cron.decorators import (
    CronMetadata,
    IntervalMetadata,
    ScheduleMetadata,
    get_schedule_metadata,
)
from tori_py_cron.errors import CronCompilationError


@dataclass(frozen=True, slots=True)
class ScheduledMethodPlan:
    """One validated static method and its schedule declaration."""

    task_id: str
    provider_ref: ProviderRef
    method_name: str
    metadata: ScheduleMetadata


def compile_scheduled_methods(
    discovery: DiscoveryService,
) -> tuple[ScheduledMethodPlan, ...]:
    """Compile schedules declared directly on discovered provider methods."""

    plans: list[ScheduledMethodPlan] = []
    task_ids: set[str] = set()
    for provider in discovery.get_providers():
        implementation = provider.implementation
        if implementation is None:
            continue
        for method_name, candidate in implementation.__dict__.items():
            is_descriptor = isinstance(candidate, (staticmethod, classmethod))
            target = candidate.__func__ if is_descriptor else candidate
            metadata = get_schedule_metadata(target)
            if metadata is None:
                continue
            if (
                is_descriptor
                or not inspect.isfunction(target)
                or not inspect.iscoroutinefunction(target)
            ):
                raise CronCompilationError(
                    f"scheduled method {implementation.__qualname__}.{method_name} "
                    "must be an async instance method"
                )
            _validate_metadata(implementation, method_name, metadata)
            parameters = tuple(inspect.signature(target).parameters.values())
            if (
                len(parameters) != 1
                or parameters[0].name != "self"
                or parameters[0].kind
                not in {
                    inspect.Parameter.POSITIONAL_ONLY,
                    inspect.Parameter.POSITIONAL_OR_KEYWORD,
                }
            ):
                raise CronCompilationError(
                    f"scheduled method {implementation.__qualname__}.{method_name} "
                    "must accept only self"
                )
            task_id = _task_id(provider.ref, method_name)
            if task_id in task_ids:
                raise CronCompilationError(f"duplicate scheduled task {task_id!r}")
            task_ids.add(task_id)
            plans.append(
                ScheduledMethodPlan(
                    task_id,
                    provider.ref,
                    method_name,
                    metadata,
                )
            )
    return tuple(plans)


def _validate_metadata(
    implementation: type[object],
    method_name: str,
    metadata: ScheduleMetadata,
) -> None:
    label = f"{implementation.__qualname__}.{method_name}"
    if isinstance(metadata, CronMetadata):
        if not metadata.expression or not croniter.is_valid(
            metadata.expression, strict=True
        ):
            raise CronCompilationError(
                f"scheduled method {label} has an invalid cron expression"
            )
    elif isinstance(metadata, IntervalMetadata):
        if not math.isfinite(metadata.seconds) or metadata.seconds <= 0:
            raise CronCompilationError(
                f"scheduled method {label} interval must be finite and positive"
            )


def next_occurrence(metadata: ScheduleMetadata, now: datetime) -> datetime:
    """Return the next cron or fixed-interval wall-clock occurrence."""

    if isinstance(metadata, CronMetadata):
        return croniter(metadata.expression, now).get_next(datetime)
    return now + timedelta(seconds=metadata.seconds)


def _task_id(provider_ref: ProviderRef, method_name: str) -> str:
    module = provider_ref.module_id
    module_name = f"{module.module.__module__}.{module.module.__qualname__}"
    if module.key is not None:
        module_name = f"{module_name}:{module.key}"
    return f"{module_name}/{provider_ref.token!r}.{method_name}"


__all__ = ["ScheduledMethodPlan", "compile_scheduled_methods", "next_occurrence"]
