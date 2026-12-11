"""Driver-neutral protocols shared by later ToriPy phases."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Iterable, Iterator, Mapping
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from types import MappingProxyType, TracebackType
from typing import TYPE_CHECKING, Protocol, runtime_checkable

from tori_py.core.providers import Token

if TYPE_CHECKING:
    from tori_py.core.compiler import CompiledGraph, ModuleId, ProviderRef
    from tori_py.core.discovery import ModuleView, ProviderView
    from tori_py.core.reflection import MetadataDecorator, MetadataKey

type _LoggerExceptionInfo = (
    bool
    | BaseException
    | tuple[type[BaseException], BaseException, TracebackType | None]
    | tuple[None, None, None]
    | None
)


@runtime_checkable
class ScopedResolver(Protocol):
    """Resolve a token in the current application or request scope."""

    async def resolve(self, token: Token) -> object:
        """Resolve one provider token."""


@runtime_checkable
class QualifiedScopedResolver(ScopedResolver, Protocol):
    """Optional exact-reference resolution capability."""

    async def resolve_ref(self, ref: ProviderRef) -> object:
        """Resolve one exact provider reference visible from this module."""


@runtime_checkable
class QualifiedWorkScope(AbstractAsyncContextManager[ScopedResolver], Protocol):
    """One work scope that can resolve compiler-qualified providers."""

    async def resolve_ref(self, ref: ProviderRef) -> object:
        """Resolve an exact provider reference in this scope lease."""


@runtime_checkable
class GraphValidator(Protocol):
    """Validate a complete graph before singleton or resource startup."""

    def validate_graph(self, graph: CompiledGraph) -> None:
        """Raise when the compiled application violates an extension invariant."""


@runtime_checkable
class WorkScopeFactory(Protocol):
    """Open application-tracked DI work scopes from one module identity."""

    @property
    def application_id(self) -> str:
        """Return the driver-neutral application identifier."""

    @property
    def module_id(self) -> ModuleId:
        """Return the module identity used for provider visibility."""

    def open(self) -> QualifiedWorkScope:
        """Return a fresh work scope for one asynchronous invocation."""

    async def run[T](
        self,
        operation: Callable[[ScopedResolver], Awaitable[T]],
    ) -> T:
        """Execute one scoped operation without inherited execution context."""

    async def run_in[T](
        self,
        module_id: ModuleId,
        operation: Callable[[ScopedResolver], Awaitable[T]],
    ) -> T:
        """Execute one scoped operation from an exact compiled module identity."""


@runtime_checkable
class ModulesContainer(Protocol):
    """Read-only application view over every compiled module."""

    def __len__(self) -> int: ...

    def __iter__(self) -> Iterator[ModuleId]: ...

    def __getitem__(self, module_id: ModuleId) -> ModuleView: ...

    def values(self) -> tuple[ModuleView, ...]: ...

    def provider(self, module_id: ModuleId, token: Token) -> ProviderView | None:
        """Return the exact visible declaration and its canonical provider."""


@runtime_checkable
class DiscoveryService(Protocol):
    """Enumerate compiled providers and controllers without constructing them."""

    def get_providers[T](
        self,
        *,
        include: Iterable[type[object]] | None = None,
        metadata: MetadataKey[T] | MetadataDecorator[T] | None = None,
    ) -> tuple[ProviderView, ...]: ...

    def get_controllers[T](
        self,
        *,
        include: Iterable[type[object]] | None = None,
        metadata: MetadataKey[T] | MetadataDecorator[T] | None = None,
    ) -> tuple[ProviderView, ...]: ...

    def get_metadata_by_decorator[T](
        self,
        decorator: MetadataDecorator[T],
        provider: ProviderView,
    ) -> T | None: ...


@runtime_checkable
class ShutdownContext(Protocol):
    """Expose the remaining graceful quiescence budget."""

    def remaining(self) -> float | None:
        """Return remaining seconds, or None when shutdown is unbounded."""


@runtime_checkable
class ExecutionContext(Protocol):
    """Driver-neutral context visible to pipeline components."""

    @property
    def application_id(self) -> str:
        """Return the application identifier."""

    @property
    def module_id(self) -> str | None:
        """Return the owning module identifier."""

    @property
    def route_id(self) -> str | None:
        """Return the route identifier when one matched."""

    @property
    def request_id(self) -> str | None:
        """Return the request correlation identifier."""

    @property
    def resolver(self) -> ScopedResolver:
        """Return the invalidatable scoped resolver."""

    @property
    def metadata(self) -> Mapping[str, object]:
        """Return immutable framework metadata."""

    @property
    def execution_kind(self) -> str:
        """Return a driver-neutral execution kind such as ``http``."""


@dataclass(frozen=True, slots=True)
class MethodInvocationContext:
    """DI and call metadata for one proxied asynchronous provider method."""

    provider_ref: ProviderRef
    method_name: str
    resolver: QualifiedScopedResolver
    arguments: tuple[object, ...]
    keyword_arguments: Mapping[str, object]

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "keyword_arguments",
            MappingProxyType(dict(self.keyword_arguments)),
        )


@runtime_checkable
class MethodInterceptor(Protocol):
    """Wrap one asynchronous provider method call and optionally short-circuit it."""

    async def intercept(
        self,
        context: MethodInvocationContext,
        next: Callable[[], Awaitable[object]],
    ) -> object:
        """Run before and/or after the next interceptor or method body."""


@runtime_checkable
class RouteParameterResolver(Protocol):
    """Resolve one custom route parameter from the current execution context."""

    def resolve(
        self,
        context: ExecutionContext,
    ) -> object | Awaitable[object]:
        """Return the value passed to the route handler."""


@runtime_checkable
class Middleware(Protocol):
    async def handle(
        self,
        context: ExecutionContext,
        next: Callable[[], Awaitable[PipelineResult]],
    ) -> PipelineResult:
        """Execute middleware around the one-shot next callback."""


@runtime_checkable
class Guard(Protocol):
    async def can_activate(self, context: ExecutionContext) -> bool:
        """Return whether execution may continue."""


@runtime_checkable
class Pipe(Protocol):
    async def transform(
        self,
        value: object,
        metadata: ArgumentMetadata,
    ) -> object:
        """Transform one extracted argument."""


@runtime_checkable
class Interceptor(Protocol):
    async def intercept(
        self,
        context: ExecutionContext,
        next: Callable[[], Awaitable[PipelineResult]],
    ) -> PipelineResult:
        """Execute around the one-shot next callback."""


@runtime_checkable
class ExceptionFilter(Protocol):
    async def catch(
        self,
        error: Exception,
        context: ExecutionContext,
    ) -> PipelineResult:
        """Return a replacement result or re-raise the error."""


@runtime_checkable
class Logger(Protocol):
    def bind(self, **fields: object) -> Logger:
        """Return a logger with structured fields attached."""

    def debug(
        self,
        message: str,
        *,
        stacklevel: int = 1,
        extra: Mapping[str, object] | None = None,
        exc_info: _LoggerExceptionInfo = None,
        **fields: object,
    ) -> None:
        """Write a debug record."""

    def info(
        self,
        message: str,
        *,
        stacklevel: int = 1,
        extra: Mapping[str, object] | None = None,
        exc_info: _LoggerExceptionInfo = None,
        **fields: object,
    ) -> None:
        """Write an info record."""

    def warning(
        self,
        message: str,
        *,
        stacklevel: int = 1,
        extra: Mapping[str, object] | None = None,
        exc_info: _LoggerExceptionInfo = None,
        **fields: object,
    ) -> None:
        """Write a warning record."""

    def error(
        self,
        message: str,
        *,
        stacklevel: int = 1,
        extra: Mapping[str, object] | None = None,
        exc_info: _LoggerExceptionInfo = None,
        **fields: object,
    ) -> None:
        """Write an error record."""

    def exception(
        self,
        message: str,
        *,
        stacklevel: int = 1,
        extra: Mapping[str, object] | None = None,
        exc_info: _LoggerExceptionInfo = None,
        **fields: object,
    ) -> None:
        """Write an error record with exception information."""


@runtime_checkable
class Codec(Protocol):
    def decode(
        self,
        value: object,
        target: type[object],
        *,
        path: str = "",
    ) -> object:
        """Decode one value into a declared target type."""

    def encode(self, value: object) -> object:
        """Encode one value into a serializable representation."""


@runtime_checkable
class SettingsDecoder(Protocol):
    def decode(
        self,
        values: Mapping[str, object],
        model: type[object],
        *,
        codec: Codec,
    ) -> object:
        """Decode merged settings values into a model instance."""


@dataclass(frozen=True, slots=True)
class ArgumentMetadata:
    """Metadata passed to one argument pipe."""

    parameter_name: str
    binding_kind: str
    source_name: str | None
    annotation: object
    route_id: str
    module_id: str


@dataclass(frozen=True, slots=True)
class PipelineResult:
    """A driver-neutral value or opaque explicit driver response."""

    value: object
    is_response: bool = False

    @classmethod
    def from_value(cls, value: object) -> PipelineResult:
        return cls(value=value)

    @classmethod
    def from_response(cls, response: object) -> PipelineResult:
        return cls(value=response, is_response=True)


__all__ = [
    "ArgumentMetadata",
    "Codec",
    "DiscoveryService",
    "ExceptionFilter",
    "ExecutionContext",
    "GraphValidator",
    "Guard",
    "Interceptor",
    "Logger",
    "MethodInterceptor",
    "MethodInvocationContext",
    "Middleware",
    "ModulesContainer",
    "Pipe",
    "PipelineResult",
    "QualifiedScopedResolver",
    "QualifiedWorkScope",
    "RouteParameterResolver",
    "ScopedResolver",
    "SettingsDecoder",
    "ShutdownContext",
    "WorkScopeFactory",
]
