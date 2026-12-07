"""Execution metadata for one LiveView page or component callback."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Literal

from tori_py.core.protocols import ScopedResolver

type LiveViewTransport = Literal["http", "websocket"]


@dataclass(frozen=True, slots=True)
class LiveViewCallContext:
    """Tori execution context scoped to one LiveView callback invocation."""

    application: str
    module: str | None
    route: str | None
    request: str | None
    scoped_resolver: ScopedResolver
    transport: LiveViewTransport
    call_kind: Literal["handle_event", "handle_params"]
    call_origin: str
    action: str | None
    details: Mapping[str, object]
    event: str | None = None
    event_type: str | None = None
    event_value: object = None
    target: int | None = None
    component_type: type[object] | None = None
    component_id: str | None = None
    params: Mapping[str, str] | None = None
    uri: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "details", MappingProxyType(dict(self.details)))
        if self.params is not None:
            object.__setattr__(self, "params", MappingProxyType(dict(self.params)))

    @property
    def application_id(self) -> str:
        return self.application

    @property
    def module_id(self) -> str | None:
        return self.module

    @property
    def route_id(self) -> str | None:
        return self.route

    @property
    def request_id(self) -> str | None:
        return self.request

    @property
    def resolver(self) -> ScopedResolver:
        return self.scoped_resolver

    @property
    def metadata(self) -> Mapping[str, object]:
        return self.details

    @property
    def execution_kind(self) -> str:
        return "liveview"


__all__ = ["LiveViewCallContext", "LiveViewTransport"]
