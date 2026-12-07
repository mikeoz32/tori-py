"""Driver-neutral pipeline declarations and provider fallback discovery."""

from __future__ import annotations

import contextvars
from collections.abc import Awaitable, Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from typing import cast

from tori_py.core.compiler import CompiledGraph, ProviderRef
from tori_py.core.errors import BootstrapError, PipelineStateError
from tori_py.core.metadata import (
    get_pipeline_metadata,
    get_route_metadata,
    get_websocket_gateway_metadata,
)
from tori_py.core.modules import ModuleSpec
from tori_py.core.options import PipelineOptions
from tori_py.core.protocols import (
    ArgumentMetadata,
    ExceptionFilter,
    ExecutionContext,
    Guard,
    Interceptor,
    Middleware,
    Pipe,
    PipelineResult,
    QualifiedScopedResolver,
)
from tori_py.core.providers import ClassProvider, ProviderDeclaration


@dataclass(frozen=True, slots=True)
class PipelineBindings:
    middleware: tuple[object, ...] = ()
    guards: tuple[object, ...] = ()
    pipes: tuple[object, ...] = ()
    interceptors: tuple[object, ...] = ()
    filters: tuple[object, ...] = ()


type PipelineNormalizer = Callable[[object], PipelineResult]
type PipelineHandler = Callable[[dict[str, object]], Awaitable[PipelineResult]]
type ProviderRefResolver = Callable[[ProviderRef], Awaitable[object]]


class InvocationPipelineRunner:
    """Execute the shared middleware, guard, pipe, and interceptor sequence."""

    def __init__(self, global_pipeline: PipelineBindings) -> None:
        self.global_pipeline = global_pipeline

    def configure_global(self, pipeline: PipelineBindings) -> None:
        self.global_pipeline = pipeline

    @contextmanager
    def activate(self) -> Iterator[None]:
        """Make this runner available to nested framework callbacks."""

        token = _CURRENT_RUNNER.set(self)
        try:
            yield
        finally:
            _CURRENT_RUNNER.reset(token)

    async def run(
        self,
        context: ExecutionContext,
        groups: Sequence[PipelineBindings],
        *,
        bind_arguments: Callable[[], Awaitable[dict[str, object]]],
        pipe_arguments: Sequence[ArgumentMetadata],
        handler: PipelineHandler,
        normalize_result: PipelineNormalizer,
        guard_denied: Callable[[], Exception],
        resolve_provider_ref: ProviderRefResolver | None = None,
    ) -> PipelineResult:
        """Run one call through global, owner, and handler pipeline bindings."""

        bindings = (self.global_pipeline, *groups)
        middleware = [
            cast(Middleware, instance)
            for group in bindings
            for instance in await self.resolve_pipeline(
                group.middleware, context, resolve_provider_ref=resolve_provider_ref
            )
        ]

        async def terminal() -> PipelineResult:
            guards = [
                cast(Guard, instance)
                for group in bindings
                for instance in await self.resolve_pipeline(
                    group.guards, context, resolve_provider_ref=resolve_provider_ref
                )
            ]
            for guard in guards:
                if not await guard.can_activate(context):
                    raise guard_denied()

            arguments = await bind_arguments()
            pipes = [
                cast(Pipe, instance)
                for group in bindings
                for instance in await self.resolve_pipeline(
                    group.pipes, context, resolve_provider_ref=resolve_provider_ref
                )
            ]
            for metadata in pipe_arguments:
                for pipe in pipes:
                    arguments[metadata.parameter_name] = await pipe.transform(
                        arguments[metadata.parameter_name], metadata
                    )

            interceptors = [
                cast(Interceptor, instance)
                for group in bindings
                for instance in await self.resolve_pipeline(
                    group.interceptors,
                    context,
                    resolve_provider_ref=resolve_provider_ref,
                )
            ]

            async def dispatch_interceptor(index: int) -> PipelineResult:
                if index == len(interceptors):
                    return await handler(arguments)
                called = False

                async def next_once() -> PipelineResult:
                    nonlocal called
                    if called:
                        raise PipelineStateError(
                            "pipeline next callback was called twice"
                        )
                    called = True
                    return await dispatch_interceptor(index + 1)

                result = await interceptors[index].intercept(context, next_once)
                return normalize_result(result)

            return await dispatch_interceptor(0)

        async def dispatch_middleware(index: int) -> PipelineResult:
            if index == len(middleware):
                return await terminal()
            called = False

            async def next_once() -> PipelineResult:
                nonlocal called
                if called:
                    raise PipelineStateError("pipeline next callback was called twice")
                called = True
                return await dispatch_middleware(index + 1)

            result = await middleware[index].handle(context, next_once)
            return normalize_result(result)

        with self.activate():
            return await dispatch_middleware(0)

    async def resolve_pipeline(
        self,
        bindings: Sequence[object],
        context: ExecutionContext,
        *,
        resolve_provider_ref: ProviderRefResolver | None = None,
    ) -> list[object]:
        resolver = context.resolver
        resolved: list[object] = []
        for binding in bindings:
            if isinstance(binding, ProviderRef):
                if resolve_provider_ref is not None:
                    resolved.append(await resolve_provider_ref(binding))
                    continue
                if not isinstance(resolver, QualifiedScopedResolver):
                    raise TypeError(
                        "execution context resolver must support qualified providers"
                    )
                resolved.append(await resolver.resolve_ref(binding))
            elif isinstance(binding, str | type):
                resolved.append(await resolver.resolve(binding))
            else:
                resolved.append(binding)
        return resolved

    async def catch_exception(
        self,
        error: Exception,
        context: ExecutionContext,
        groups: Sequence[PipelineBindings],
        *,
        is_abort_exception: Callable[[BaseException], bool],
        normalize_filter_result: Callable[[object], PipelineResult | None],
        on_filter_failure: Callable[[str], None],
        resolve_provider_ref: ProviderRefResolver | None = None,
    ) -> PipelineResult | None:
        """Resolve and try exception filters in the supplied transport order."""

        if is_abort_exception(error):
            raise error
        for group in (*groups, self.global_pipeline):
            for binding in group.filters:
                try:
                    filter_instance = cast(
                        ExceptionFilter,
                        (
                            await self.resolve_pipeline(
                                (binding,),
                                context,
                                resolve_provider_ref=resolve_provider_ref,
                            )
                        )[0],
                    )
                except BaseException as resolution_error:
                    if is_abort_exception(resolution_error):
                        raise
                    if not isinstance(resolution_error, Exception):
                        raise
                    on_filter_failure("resolution")
                    continue
                try:
                    result = await filter_instance.catch(error, context)
                    normalized = normalize_filter_result(result)
                    if normalized is not None:
                        return normalized
                    raise TypeError("exception filter must return PipelineResult")
                except BaseException as filter_error:
                    if is_abort_exception(filter_error):
                        raise
                    if not isinstance(filter_error, Exception):
                        raise
                    on_filter_failure("execution")
        return None


_CURRENT_RUNNER: contextvars.ContextVar[InvocationPipelineRunner | None] = (
    contextvars.ContextVar("tori_py_invocation_pipeline_runner", default=None)
)


def current_invocation_pipeline_runner() -> InvocationPipelineRunner | None:
    """Return the active runner for a nested framework callback, if any."""

    return _CURRENT_RUNNER.get()


_ENHANCER_METHODS = {
    "guards": "can_activate",
    "pipes": "transform",
    "interceptors": "intercept",
    "filters": "catch",
}


def pipeline_class_provider_fallbacks(
    spec: ModuleSpec,
    *,
    is_root: bool,
    global_bindings: PipelineOptions,
) -> tuple[ProviderDeclaration, ...]:
    """Return enhancer classes that can back unresolved registrations."""

    bindings: list[tuple[str, object]] = []
    for controller in spec.controllers:
        route_handlers = tuple(
            handler
            for handler in controller.__dict__.values()
            if get_route_metadata(handler) is not None
        )
        if not route_handlers:
            continue
        for kind in _ENHANCER_METHODS:
            bindings.extend(
                (kind, binding) for binding in get_pipeline_metadata(controller, kind)
            )
        for handler in route_handlers:
            for kind in _ENHANCER_METHODS:
                bindings.extend(
                    (kind, binding) for binding in get_pipeline_metadata(handler, kind)
                )
    for declaration in spec.providers:
        if not isinstance(declaration, ClassProvider):
            continue
        gateway = declaration.use_class
        if gateway is None or get_websocket_gateway_metadata(gateway) is None:
            continue
        handler = gateway.__dict__.get("handle")
        for kind in _ENHANCER_METHODS:
            bindings.extend(
                (kind, binding) for binding in get_pipeline_metadata(gateway, kind)
            )
            if handler is not None:
                bindings.extend(
                    (kind, binding) for binding in get_pipeline_metadata(handler, kind)
                )
    if is_root:
        for kind in _ENHANCER_METHODS:
            bindings.extend(
                (kind, binding) for binding in getattr(global_bindings, kind)
            )

    providers: list[ProviderDeclaration] = list(spec.fallback_providers)
    collected: set[type[object]] = {
        provider.token
        for provider in spec.fallback_providers
        if isinstance(provider, ClassProvider) and isinstance(provider.token, type)
    }
    for kind, binding in bindings:
        if (
            isinstance(binding, type)
            and callable(getattr(binding, _ENHANCER_METHODS[kind], None))
            and binding not in collected
        ):
            providers.append(ClassProvider(binding, binding))
            collected.add(binding)
    return tuple(providers)


def validate_pipeline_options(
    graph: CompiledGraph,
    options: PipelineOptions,
) -> None:
    """Validate application-wide provider registrations against root visibility."""

    for kind in (
        "middleware",
        "guards",
        "pipes",
        "interceptors",
        "filters",
    ):
        for binding in getattr(options, kind):
            if not isinstance(binding, str | type):
                continue
            if (graph.root, binding) not in graph.visibility:
                raise BootstrapError(
                    "pipeline provider is not visible from the root module",
                    code="provider.unresolved",
                    details={"kind": kind, "token": repr(binding)},
                )


__all__ = ["PipelineBindings"]
