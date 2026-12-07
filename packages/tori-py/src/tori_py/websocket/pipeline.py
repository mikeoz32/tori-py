"""Framework-owned WebSocket connection pipeline execution."""

from __future__ import annotations

import inspect
from collections.abc import Sequence
from dataclasses import replace
from typing import Protocol

from tori_py.core.compiler import CompiledGraph, ModuleId
from tori_py.core.errors import BootstrapError
from tori_py.core.options import PipelineOptions
from tori_py.core.pipeline import InvocationPipelineRunner, PipelineBindings
from tori_py.core.protocols import (
    ArgumentMetadata,
    PipelineResult,
)
from tori_py.core.runtime import RequestScope
from tori_py.websocket.context import WebSocketContext
from tori_py.websocket.errors import WebSocketForbidden
from tori_py.websocket.routes import WebSocketPlan


class WebSocketPipelineAdapter(Protocol):
    """Transport policy needed by the WebSocket pipeline."""

    def is_abort_exception(self, error: BaseException) -> bool:
        """Return whether an error must bypass exception filters."""


class WebSocketPipelineExecutor:
    """Resolve qualified providers and execute one connection pipeline."""

    def __init__(
        self,
        graph: CompiledGraph,
        *,
        global_tokens: PipelineOptions,
        transport: WebSocketPipelineAdapter,
    ) -> None:
        self.graph = graph
        self.root = graph.root
        self.transport = transport
        self.global_tokens = global_tokens
        self.global_pipeline = self._qualify_global(global_tokens)
        self.invocation_pipeline = InvocationPipelineRunner(self.global_pipeline)

    def configure_global(self, global_tokens: PipelineOptions) -> None:
        self.global_tokens = global_tokens
        self.global_pipeline = self._qualify_global(global_tokens)
        self.invocation_pipeline.configure_global(self.global_pipeline)

    def qualify(self, plans: Sequence[WebSocketPlan]) -> tuple[WebSocketPlan, ...]:
        self.configure_global(self.global_tokens)
        return tuple(
            replace(
                plan,
                gateway_pipeline=self._qualify_pipeline(
                    plan.gateway_pipeline, plan.module_id
                ),
                handler_pipeline=self._qualify_pipeline(
                    plan.handler_pipeline, plan.module_id
                ),
            )
            for plan in plans
        )

    async def run(
        self,
        plan: WebSocketPlan,
        context: WebSocketContext,
        scope: RequestScope,
        *,
        bind_arguments,
    ) -> PipelineResult:
        try:
            return await self._run_middleware(
                plan,
                context,
                scope,
                bind_arguments=bind_arguments,
            )
        except BaseException as error:
            if self.transport.is_abort_exception(error):
                raise
            if not isinstance(error, Exception):
                raise
            handled = await self._handle_exception(error, plan, context, scope)
            if handled is None:
                raise
            return handled

    async def _run_middleware(
        self,
        plan: WebSocketPlan,
        context: WebSocketContext,
        scope: RequestScope,
        *,
        bind_arguments,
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
            if parameter.kind not in {"socket", "context", "inject"}
        )
        return await self.invocation_pipeline.run(
            context,
            (plan.gateway_pipeline, plan.handler_pipeline),
            bind_arguments=bind_arguments,
            pipe_arguments=pipe_arguments,
            handler=lambda arguments: _handler_result(plan, arguments),
            normalize_result=_normalize,
            guard_denied=lambda: WebSocketForbidden("WebSocket connection was denied"),
            resolve_provider_ref=scope.resolve_ref,
        )

    async def _handle_exception(
        self,
        error: Exception,
        plan: WebSocketPlan,
        context: WebSocketContext,
        scope: RequestScope,
    ) -> PipelineResult | None:
        def normalize_filter_result(value: object) -> PipelineResult | None:
            if not isinstance(value, PipelineResult):
                raise TypeError("exception filter must return PipelineResult")
            return value

        return await self.invocation_pipeline.catch_exception(
            error,
            context,
            (plan.handler_pipeline, plan.gateway_pipeline),
            is_abort_exception=self.transport.is_abort_exception,
            normalize_filter_result=normalize_filter_result,
            on_filter_failure=lambda _stage: None,
            resolve_provider_ref=scope.resolve_ref,
        )

    def _qualify_global(self, options: PipelineOptions) -> PipelineBindings:
        return self._qualify_bindings(
            options.middleware,
            options.guards,
            options.pipes,
            options.interceptors,
            options.filters,
            self.root,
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
            middleware=self._qualify_kind(middleware, module_id, "middleware"),
            guards=self._qualify_kind(guards, module_id, "guards"),
            pipes=self._qualify_kind(pipes, module_id, "pipes"),
            interceptors=self._qualify_kind(interceptors, module_id, "interceptors"),
            filters=self._qualify_kind(filters, module_id, "filters"),
        )

    def _qualify_kind(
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


def _normalize(value: object) -> PipelineResult:
    if isinstance(value, PipelineResult):
        return value
    return PipelineResult.from_value(value)


async def _handler_result(
    plan: WebSocketPlan,
    arguments: dict[str, object],
) -> PipelineResult:
    result = plan.handler(**arguments)
    if inspect.isawaitable(result):
        result = await result
    return PipelineResult.from_value(result)


def _module_label(module_id: ModuleId) -> str:
    label = module_id.module.__qualname__
    return label if module_id.key is None else f"{label}[{module_id.key}]"


__all__ = ["WebSocketPipelineAdapter", "WebSocketPipelineExecutor"]
