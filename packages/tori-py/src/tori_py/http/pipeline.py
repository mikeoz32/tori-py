"""Framework-owned HTTP pipeline execution independent of a transport."""

from __future__ import annotations

import inspect
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import replace
from typing import Protocol, cast

from tori_py.core.compiler import CompiledGraph, ModuleId
from tori_py.core.errors import BootstrapError
from tori_py.core.options import PipelineOptions
from tori_py.core.pipeline import InvocationPipelineRunner, PipelineBindings
from tori_py.core.protocols import (
    ArgumentMetadata,
    PipelineResult,
)
from tori_py.core.runtime import RequestScope
from tori_py.http._observability import log_http_emergency
from tori_py.http.context import HttpContext
from tori_py.http.errors import HttpException
from tori_py.http.routes import RoutePlan
from tori_py.logging import get_logger

logger = get_logger("tori_py.http.pipeline")


class HttpPipelineAdapter(Protocol):
    """Transport operations needed by framework-owned pipeline execution."""

    def is_abort_exception(self, error: BaseException) -> bool:
        """Return whether an error must bypass filters and rendering."""

    def normalize_result(self, value: object) -> PipelineResult:
        """Normalize values and native responses returned by pipeline stages."""

    def native_response_result(self, value: object) -> PipelineResult | None:
        """Return an opaque response result for a native response value."""

    def render_exception(
        self,
        error: Exception,
        context: HttpContext,
    ) -> PipelineResult:
        """Render the framework default HTTP error response."""

    def render_emergency(self, context: HttpContext) -> object:
        """Return a final response when normal error rendering fails."""


class PipelineExecutor:
    """Resolve qualified providers and execute one framework HTTP pipeline."""

    def __init__(
        self,
        graph: CompiledGraph,
        *,
        global_tokens: PipelineOptions,
        transport: HttpPipelineAdapter,
    ) -> None:
        self.graph = graph
        self.root = graph.root
        self.transport = transport
        self.global_tokens = global_tokens
        self.global_pipeline = self._qualify_global(global_tokens)
        self.invocation_pipeline = InvocationPipelineRunner(self.global_pipeline)

    def configure_global(self, global_tokens: PipelineOptions) -> None:
        """Replace global registrations before transport binding."""

        self.global_tokens = global_tokens
        self.global_pipeline = self._qualify_global(global_tokens)
        self.invocation_pipeline.configure_global(self.global_pipeline)

    def _qualify_global(self, global_tokens: PipelineOptions) -> PipelineBindings:
        return self._qualify_bindings(
            global_tokens.middleware,
            global_tokens.guards,
            global_tokens.pipes,
            global_tokens.interceptors,
            global_tokens.filters,
            self.root,
        )

    def qualify(self, plans: Sequence[RoutePlan]) -> tuple[RoutePlan, ...]:
        self.configure_global(self.global_tokens)
        qualified: list[RoutePlan] = []
        for plan in plans:
            controller_pipeline = self._qualify_pipeline(
                plan.controller_pipeline, plan.module_id
            )
            route_pipeline = self._qualify_pipeline(plan.route_pipeline, plan.module_id)
            qualified.append(
                replace(
                    plan,
                    controller_pipeline=controller_pipeline,
                    route_pipeline=route_pipeline,
                    has_execution_pipeline=_has_execution_pipeline(
                        self.global_pipeline,
                        controller_pipeline,
                        route_pipeline,
                    ),
                )
            )
        return tuple(qualified)

    async def run(
        self,
        plan: RoutePlan,
        context: HttpContext,
        scope: RequestScope,
        *,
        bind_arguments: Callable[[], Awaitable[dict[str, object]]],
        encode_result: Callable[[object], Awaitable[object]],
        validate_result: Callable[[], Awaitable[None]] | None = None,
    ) -> object:
        try:
            result = (
                await self._run_middleware(
                    plan,
                    context,
                    scope,
                    bind_arguments=bind_arguments,
                )
                if plan.has_execution_pipeline
                else await self._run_handler(plan, bind_arguments)
            )
            if validate_result is not None:
                await validate_result()
        except BaseException as error:
            if self.transport.is_abort_exception(error):
                raise
            if not isinstance(error, Exception):
                raise
            return await self._render_exception(
                error, plan, context, scope, encode_result
            )
        try:
            return await encode_result(result)
        except BaseException as error:
            if self.transport.is_abort_exception(error):
                raise
            if not isinstance(error, Exception):
                raise
            return await self._render_exception(
                error, plan, context, scope, encode_result
            )

    async def _run_handler(
        self,
        plan: RoutePlan,
        bind_arguments: Callable[[], Awaitable[dict[str, object]]],
    ) -> PipelineResult:
        with self.invocation_pipeline.activate():
            return await _handler_result(plan, await bind_arguments())

    async def handle_routing_error(
        self,
        error: Exception,
        context: HttpContext,
        scope: RequestScope,
        *,
        encode_result: Callable[[object], Awaitable[object]],
    ) -> object:
        if self.transport.is_abort_exception(error):
            raise error
        try:
            result = await self._handle_exception(error, None, context, scope)
            return await encode_result(result)
        except BaseException as render_error:
            if self.transport.is_abort_exception(render_error):
                raise
            if not isinstance(render_error, Exception):
                raise
            log_http_emergency(
                logger,
                "tori_py.http.routing_response_failed",
            )
            return self._render_emergency(context)

    async def _run_middleware(
        self,
        plan: RoutePlan,
        context: HttpContext,
        scope: RequestScope,
        *,
        bind_arguments: Callable[[], Awaitable[dict[str, object]]],
    ) -> PipelineResult:
        pipe_arguments = tuple(
            ArgumentMetadata(
                parameter_name=parameter.name,
                binding_kind=parameter.kind,
                source_name=parameter.source,
                annotation=parameter.annotation,
                route_id=plan.route_id,
                module_id=_module_label(plan.module_id),
            )
            for parameter in plan.parameters
            if parameter.kind not in {"context", "inject"}
        )
        return await self.invocation_pipeline.run(
            context,
            (plan.controller_pipeline, plan.route_pipeline),
            bind_arguments=bind_arguments,
            pipe_arguments=pipe_arguments,
            handler=lambda arguments: _handler_result(plan, arguments),
            normalize_result=self.transport.normalize_result,
            guard_denied=lambda: HttpException(403, "Forbidden."),
            resolve_provider_ref=scope.resolve_ref,
        )

    async def _handle_exception(
        self,
        error: Exception,
        plan: RoutePlan | None,
        context: HttpContext,
        scope: RequestScope,
    ) -> PipelineResult:
        def normalize_filter_result(value: object) -> PipelineResult | None:
            if isinstance(value, PipelineResult):
                return value
            return self.transport.native_response_result(value)

        def log_filter_failure(stage: str) -> None:
            suffix = "resolution_failed" if stage == "resolution" else "failed"
            log_http_emergency(
                logger,
                f"tori_py.http.exception_filter_{suffix}",
            )

        groups = (
            (plan.route_pipeline, plan.controller_pipeline) if plan is not None else ()
        )
        filtered = await self.invocation_pipeline.catch_exception(
            error,
            context,
            groups,
            is_abort_exception=self.transport.is_abort_exception,
            normalize_filter_result=normalize_filter_result,
            on_filter_failure=log_filter_failure,
            resolve_provider_ref=scope.resolve_ref,
        )
        return (
            self.transport.render_exception(error, context)
            if filtered is None
            else filtered
        )

    async def _render_exception(
        self,
        error: Exception,
        plan: RoutePlan,
        context: HttpContext,
        scope: RequestScope,
        encode_result: Callable[[object], Awaitable[object]],
    ) -> object:
        try:
            result = await self._handle_exception(error, plan, context, scope)
            return await encode_result(result)
        except BaseException as render_error:
            if self.transport.is_abort_exception(render_error):
                raise
            if not isinstance(render_error, Exception):
                raise
            log_http_emergency(
                logger,
                "tori_py.http.exception_response_failed",
            )
            return self._render_emergency(context)

    def _render_emergency(self, context: HttpContext) -> object:
        try:
            return self.transport.render_emergency(context)
        except BaseException as error:
            if self.transport.is_abort_exception(error):
                raise
            if not isinstance(error, Exception):
                raise
            log_http_emergency(
                logger,
                "tori_py.http.emergency_response_failed",
            )
            raise

    def _qualify_bindings(
        self,
        middleware: Sequence[object],
        guards: Sequence[object],
        pipes: Sequence[object],
        interceptors: Sequence[object],
        filters: Sequence[object],
        module_id: ModuleId,
    ) -> PipelineBindings:
        return PipelineBindings(
            middleware=self._qualify_bindings_for_kind(
                middleware, module_id, "middleware"
            ),
            guards=self._qualify_bindings_for_kind(guards, module_id, "guards"),
            pipes=self._qualify_bindings_for_kind(pipes, module_id, "pipes"),
            interceptors=self._qualify_bindings_for_kind(
                interceptors, module_id, "interceptors"
            ),
            filters=self._qualify_bindings_for_kind(filters, module_id, "filters"),
        )

    def _qualify_pipeline(
        self,
        pipeline: PipelineBindings,
        module_id: ModuleId,
    ) -> PipelineBindings:
        return self._qualify_bindings(
            pipeline.middleware,
            pipeline.guards,
            pipeline.pipes,
            pipeline.interceptors,
            pipeline.filters,
            module_id,
        )

    def _qualify_bindings_for_kind(
        self,
        bindings: Sequence[object],
        module_id: ModuleId,
        kind: str,
    ) -> tuple[object, ...]:
        qualified: list[object] = []
        for binding in bindings:
            if not isinstance(binding, str | type):
                qualified.append(binding)
                continue
            ref = self.graph.visibility.get((module_id, binding))
            if ref is None:
                raise BootstrapError(
                    "pipeline provider is not visible from its owning module",
                    code="provider.unresolved",
                    details={"kind": kind, "token": repr(binding)},
                )
            qualified.append(ref)
        return tuple(qualified)


async def _handler_result(
    plan: RoutePlan,
    arguments: dict[str, object],
) -> PipelineResult:
    result = plan.handler(**arguments) if arguments else plan.handler()
    if plan.handler_is_async:
        result = await cast(Awaitable[object], result)
    elif inspect.isawaitable(result):
        result = await result
    return PipelineResult.from_value(result)


def _module_label(module_id: ModuleId) -> str:
    label = module_id.module.__qualname__
    return label if module_id.key is None else f"{label}[{module_id.key}]"


def _has_execution_pipeline(*groups: PipelineBindings) -> bool:
    return any(
        group.middleware or group.guards or group.pipes or group.interceptors
        for group in groups
    )


__all__ = ["HttpPipelineAdapter", "PipelineExecutor"]
