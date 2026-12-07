"""Runnable example of Tori pipelines on LiveView callbacks."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from string.templatelib import Template
from typing import Literal, TypedDict

from tori_py import (
    ArgumentMetadata,
    ClassProvider,
    ExecutionContext,
    NestApplication,
    PipelineOptions,
    PipelineResult,
    module,
    use_filters,
    use_guards,
    use_pipes,
)
from tori_py.starlette import StarletteAdapter, asgi
from tori_py_liveview import (
    LiveComponent,
    LiveView,
    LiveViewCallContext,
    LiveViewModule,
    LiveViewOptions,
    UnknownEventError,
    live_view,
)


class PipelineTraceEntry(TypedDict):
    call_kind: Literal["handle_event", "handle_params"]
    call_origin: str
    transport: Literal["http", "websocket"]
    metadata_transport: object
    connection_id: object
    route: str | None
    action: str | None
    event: str | None
    params: dict[str, str]
    target: int | None
    component_type: type[object] | None
    component_id: str | None


PIPELINE_TRACE: list[PipelineTraceEntry] = []
PIPELINE_STAGES: list[str] = []


class PipelineDemoError(Exception):
    """One deliberately recoverable event error for the filter example."""


class PipelineTraceMiddleware:
    """Record the outer middleware boundary for LiveView callback calls."""

    async def handle(
        self,
        context: ExecutionContext,
        next: Callable[[], Awaitable[PipelineResult]],
    ) -> PipelineResult:
        if isinstance(context, LiveViewCallContext):
            PIPELINE_STAGES.append(f"middleware:before:{context.call_kind}")
        result = await next()
        if isinstance(context, LiveViewCallContext):
            PIPELINE_STAGES.append(f"middleware:after:{context.call_kind}")
        return result


class PipelineTraceInterceptor:
    """Record typed LiveView call metadata around the shared Tori pipeline."""

    async def intercept(
        self,
        context: ExecutionContext,
        next: Callable[[], Awaitable[PipelineResult]],
    ) -> PipelineResult:
        if isinstance(context, LiveViewCallContext):
            PIPELINE_STAGES.append(f"interceptor:before:{context.call_kind}")
            PIPELINE_TRACE.append(
                {
                    "call_kind": context.call_kind,
                    "call_origin": context.call_origin,
                    "transport": context.transport,
                    "metadata_transport": context.metadata.get("transport"),
                    "connection_id": context.metadata.get("connection_id"),
                    "route": context.route,
                    "action": context.action,
                    "event": context.event,
                    "params": dict(context.params or {}),
                    "target": context.target,
                    "component_type": context.component_type,
                    "component_id": context.component_id,
                }
            )
        result = await next()
        if isinstance(context, LiveViewCallContext):
            PIPELINE_STAGES.append(f"interceptor:after:{context.call_kind}")
        return result


class PipelineDemoExceptionFilter:
    """Recover from the one named demo exception on the matching event."""

    async def catch(
        self,
        error: Exception,
        context: ExecutionContext,
    ) -> PipelineResult:
        if (
            isinstance(error, PipelineDemoError)
            and isinstance(context, LiveViewCallContext)
            and context.call_kind == "handle_event"
            and context.event == "filtered-error"
        ):
            PIPELINE_STAGES.append("filter:handled:filtered-error")
            return PipelineResult.from_value({"filtered": True})
        raise error


class EventAuthorizationGuard:
    async def can_activate(self, context: ExecutionContext) -> bool:
        if not isinstance(context, LiveViewCallContext):
            return True
        if context.call_kind == "handle_event":
            return context.event != "admin-action"
        return True


class ParamsAuthorizationGuard:
    async def can_activate(self, context: ExecutionContext) -> bool:
        if not isinstance(context, LiveViewCallContext):
            return True
        if context.call_kind != "handle_params":
            return True
        return (
            context.params is None or context.params.get("deny") != context.call_origin
        )


class ParamsPipe:
    async def transform(self, value: object, metadata: ArgumentMetadata) -> object:
        if metadata.parameter_name != "params" or not isinstance(value, Mapping):
            return value
        params = {str(key): str(item) for key, item in value.items()}
        query = params.get("q")
        if query is not None:
            params["q"] = query.strip().upper()
        params["_pipeline"] = "params-piped"
        return params


class PageEventPipe:
    async def transform(self, value: object, metadata: ArgumentMetadata) -> object:
        if metadata.parameter_name != "value" or not isinstance(value, Mapping):
            return value
        note = value.get("note")
        if not isinstance(note, str):
            return value
        return {**value, "note": f"{note.strip().lower()}-event-piped"}


class ComponentEventPipe:
    async def transform(self, value: object, metadata: ArgumentMetadata) -> object:
        if metadata.parameter_name != "value" or not isinstance(value, Mapping):
            return value
        text = value.get("text")
        if not isinstance(text, str):
            return value
        return {**value, "text": f"{text.strip().lower()}-component-piped"}


class LabelComponent(LiveComponent):
    def __init__(self) -> None:
        self.label = "unchanged"

    @use_pipes(ComponentEventPipe)
    async def handle_event(self, event: str, value: object) -> None:
        if event != "set-label" or not isinstance(value, Mapping):
            raise UnknownEventError(event)
        label = value.get("text")
        if not isinstance(label, str):
            raise UnknownEventError(event)
        self.label = label

    def render(self) -> Template:
        return (
            t'<section><button phx-click="set-label" phx-target="{self.myself}" '
            t'phx-value-text="  COMPONENT  ">Pipe component value</button>'
            t'<output data-testid="component-label">{self.label}</output></section>'
        )


@module(
    providers=[ClassProvider(ComponentEventPipe)],
    exports=[ComponentEventPipe],
)
class PipelineProvidersModule:
    """Make component enhancer classes visible to the LiveView page scope."""


@live_view("/pipeline", action="show")
@live_view("/pipeline/edit", action="edit")
class PipelineLive(LiveView):
    def __init__(self) -> None:
        self.count = 0
        self.last_event_action = "none"
        self.note = "none"
        self.query = "none"
        self.params_pipeline = "not-run"

    @use_guards(ParamsAuthorizationGuard)
    @use_pipes(ParamsPipe)
    async def handle_params(self, params: dict[str, str], uri: str) -> None:
        del uri
        self.query = params.get("q", "none")
        self.params_pipeline = params.get("_pipeline", "missing")

    @use_guards(EventAuthorizationGuard)
    @use_filters(PipelineDemoExceptionFilter())
    @use_pipes(PageEventPipe)
    async def handle_event(self, event: str, value: object) -> None:
        if event == "increment":
            self.count += 1
            self.last_event_action = self.live_action or "none"
        elif event == "set-note" and isinstance(value, Mapping):
            note = value.get("note")
            if not isinstance(note, str):
                raise UnknownEventError(event)
            self.note = note
        elif event == "server-patch":
            self.push_patch("/pipeline/edit?q=server")
        elif event == "server-patch-denied":
            self.push_patch("/pipeline?q=server-denied&deny=server_patch")
        elif event == "filtered-error":
            raise PipelineDemoError("the demo filter handles this event only")
        else:
            raise UnknownEventError(event)

    def render(self) -> Template:
        component = self.live_component(LabelComponent, "example")
        return (
            t'<main id="pipeline-example" data-live-action="{self.live_action}">'
            t"<h1>LiveView callback pipelines</h1>"
            t'<output data-testid="params">'
            t"{self.live_action}|{self.query}|{self.params_pipeline}</output>"
            t'<output data-testid="count">{self.count}</output>'
            t'<output data-testid="last-action">{self.last_event_action}</output>'
            t'<output data-testid="note">{self.note}</output>'
            t"{component}"
            t'<button phx-click="admin-action">Denied admin action</button>'
            t'<button phx-click="increment">Increment</button>'
            t'<button phx-click="set-note" phx-value-note="  HELLO  ">'
            t"Pipe event value</button>"
            t'<a href="/pipeline/edit?q=client" data-phx-link="patch" '
            t'data-phx-link-state="push">Client patch to edit</a>'
            t'<a href="/pipeline?q=denied&deny=live_patch" '
            t'data-phx-link="patch" data-phx-link-state="push">'
            t"Denied client patch</a>"
            t'<button phx-click="server-patch">Server patch to edit</button>'
            t'<button phx-click="server-patch-denied">'
            t"Denied server patch</button>"
            t'<button phx-click="filtered-error">Filtered demo error</button>'
            t"</main>"
        )


liveview_module = LiveViewModule.for_root(
    LiveViewOptions(secret="development-pipeline-secret-change-me-000"),
    pages=[PipelineLive],
    imports=[PipelineProvidersModule],
)


@module(
    imports=[liveview_module],
    providers=[ClassProvider(PipelineTraceMiddleware)],
)
class PipelineExampleModule:
    pass


async def create_application() -> NestApplication:
    PIPELINE_TRACE.clear()
    PIPELINE_STAGES.clear()
    return await NestApplication.create(
        PipelineExampleModule,
        adapter=StarletteAdapter(),
        pipeline=PipelineOptions(
            middleware=(PipelineTraceMiddleware,),
            interceptors=(PipelineTraceInterceptor(),),
        ),
    )


application = asgi(create_application)
